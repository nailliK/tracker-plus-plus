// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// See lockupRecorder.h. mtLockupTick and the fault handlers run where nothing else can be trusted:
// no SD, heap, or anything that waits. Only update(), in the main loop, touches the card.

#include "lockupRecorder.h"

#if MT_LOCKUP_RECORDER

#include "AudioStream.h"
#include "Platform.h"
#include "Profiler.h"
#include "TrackerImpl.h"
#include "modsTime.h"
#include "arpfill.h"
#include "fileManager.h"
#include "masterfx.h"
#include "masterfx/masterfxPlugins.h"
#include "masterfxDsp.h"
#include "mods.h"
#include "modsRegistry.h"
#include "mtSequencer.h"
#include "mtStructs.h" // FW_EDITION_NAME
#include "modsSwitches.h"

#include <cr_section_macros.h>
#include "modsSdram.h"

#include <cstdio>
#include <cstring>
#include <malloc.h>

extern strMtProject mtProject;

extern "C"
{
    void _vStackTop(void);

    // platforms/imx/source/TimeControl.cpp
    uint32_t mtLockupCycles();
    uint32_t mtLockupAudioActive();
    uint32_t mtLockupAudioPending();
    uint32_t mtLockupSavedRead(uint32_t index);
    void mtLockupSavedWrite(uint32_t index, uint32_t value);
    void mtLockupFaultRegisters(uint32_t* out);
    void mtLockupAudioHardware(uint32_t* out);
    uint32_t mtLockupAudioDisableCount(); // interruptsControl.cpp
    uint32_t mtSaiTxFifoErrors();         // AudioHardware.cpp
    uint32_t mtSaiRxFifoErrors();
    void mtLockupForceSaiStall(uint32_t* out); // TimeControl.cpp
    [[noreturn]] void mtLockupCleanAndReset();
}

namespace
{

constexpr char kLogPath[] = "/mfx_log.txt";
constexpr uint32_t kMagic = 0x4D464C4B;
constexpr uint32_t kStallWhilePlayingMs = 3000;
constexpr uint32_t kStallWhileStoppedMs = 20000; // no main-loop job of CE's takes this long in one go
constexpr uint32_t kBlockUs = 2902;              // 128 samples at 44,100 Hz
constexpr uint32_t kWindowTicks = 1024;
constexpr uint32_t kPcSamples = 8;
constexpr uint32_t kStackWords = 16;

enum Kind : uint32_t
{
    kStall = 1,
    kHardFault = 2,
    kMemManage = 3,
    kBusFault = 4,
    kUsageFault = 5,
};

constexpr const char* kKindNames[] = { "?",         "main loop stalled", "hard fault",
                                       "MPU fault", "bus fault",         "usage fault" };

// SNVS's general-purpose registers survive a reset whatever the boot does to RAM, so the essentials
// go there too.
enum Saved : uint32_t
{
    kSavedMagic,
    kSavedKind,
    kSavedPc,
    kSavedLr,
    kSavedCfsr,
    kSavedAddress,
    kSavedLoad,
    kSavedCount,
};

struct Record
{
    uint32_t magic;
    uint32_t kind;
    uint32_t pc;
    uint32_t lr;
    uint32_t psr;
    uint32_t cfsr;
    uint32_t hfsr;
    uint32_t bfar;
    uint32_t mmfar;
    uint32_t sp;
    uint32_t audioActive;
    uint32_t audioPending;
    uint32_t audioTicksInWindow; // of kWindowTicks: the share of time inside the audio interrupt
    uint32_t stalledMs;
    uint32_t playing;
    uint32_t blocks;
    uint32_t peakUs;
    uint32_t lastUs;
    uint32_t overBlocks;
    uint32_t reverb;
    uint32_t delay;
    uint32_t dynamics;
    uint32_t pcSamples[kPcSamples];
    uint32_t stack[kStackWords];
    uint32_t sum;
};

MT_SDRAM(Record) record;

volatile uint32_t beats = 0;
uint32_t lastBeat = 0;
uint32_t stalled = 0;
uint32_t longestStall = 0;
uint32_t windowTicks = 0;
uint32_t windowAudio = 0;
uint32_t lastWindowAudio = 0;
uint32_t pcSamples[kPcSamples] = {};
bool armed = false;
bool saving = false;

uint32_t cyclesPerUs = 0;
uint32_t audioStartCycles = 0;
uint32_t lastUs = 0;
uint32_t peakUs = 0;
uint32_t sumUs = 0;
uint32_t blocks = 0;
uint32_t overBlocks = 0;
uint32_t backToBack = 0;
uint32_t synthOverBudgetCount = 0; // CE's synth over its time limit: each one silences it for 32 blocks
uint32_t blocksSinceBoot = 0;      // audio interrupts since the start, armed or not
uint32_t playsSinceBoot = 0;

// The audio catcher: when the audio interrupt stops with nothing meant to hold it off, the moment and
// what led to it go in the log (an Arp Fill test image sometimes started, or went, silent). Main loop
// only, so SDRAM; watchAudio() sets it up on its first call.
constexpr uint32_t kTrail = 12;
constexpr uint32_t kSilentMs = 300;          // about 100 blocks missing while nothing holds them off
constexpr uint32_t kHeldOffSilentMs = 10000; // CE holds them off while it opens a project

struct TrailEntry
{
    uint32_t ms;
    uint32_t blocks;
    uint32_t status;    // cFileManager::getStatus
    uint32_t operation; // cFileManager::getCurrentOperation
    uint32_t seq;       // Sequencer::getSeqState
    uint32_t heldOff;   // interruptsControl.cpp's count
    uint32_t arpFill;   // its popup open
};

struct Watch
{
    uint32_t lastBlocks;
    uint32_t lastBlockMs;
    uint32_t stoppedAtMs;
    uint32_t backAfterMs;
    uint32_t next;
    uint32_t count;
    TrailEntry last;
    bool stopped;
    bool stopLogged;
    bool backLogged;
    bool stopWaiting;
    bool backWaiting;
    bool errorWaiting; // the first SAI FIFO error the CE fix cleared (AudioHardware.cpp)
    bool errorLogged;
    uint32_t errorSeenMs;
    TrailEntry trail[kTrail];
};

MT_SDRAM(Watch) watch;
bool watchStarted = false; // zeroed at startup

// The forced stall test (mtLockupForceSaiStall): once per start, this long after it, while stopped.
// Volatile, so it stays in RAM where the emulator test can choose when.
volatile uint32_t forceStallAtMs = 8000;
bool forceStallDone = false;
uint32_t forcedTxErrors = 0; // the test's own, kept out of the natural count

uint32_t sumOf(const Record& r)
{
    uint32_t sum = 0;
    const uint32_t* word = reinterpret_cast<const uint32_t*>(&r);
    for (uint32_t i = 0; i < offsetof(Record, sum) / sizeof(uint32_t); i++)
    {
        sum = sum * 31 + word[i];
    }
    return sum;
}

bool isCode(uint32_t value)
{
    return (value & 1) != 0 && ((value >= 0x100 && value < 0x20000) || (value >= 0x60000000 && value < 0x61000000));
}

[[noreturn]] void saveAndRestart(uint32_t kind, const uint32_t* frame)
{
    if (saving)
    {
        mtLockupCleanAndReset(); // a fault in here: what's saved so far will have to do
    }
    saving = true;

    const uint32_t stackTop = reinterpret_cast<uint32_t>(&_vStackTop);
    const uint32_t at = reinterpret_cast<uint32_t>(frame);
    const bool frameIsGood = (at & 3) == 0 && at >= 0x20000000 && at + 32 <= stackTop;

    Record& r = record;
    r.magic = kMagic;
    r.kind = kind;
    r.pc = frameIsGood ? frame[6] : 0;
    r.lr = frameIsGood ? frame[5] : 0;
    r.psr = frameIsGood ? frame[7] : 0;
    uint32_t faultRegisters[4];
    mtLockupFaultRegisters(faultRegisters);
    r.cfsr = faultRegisters[0];
    r.hfsr = faultRegisters[1];
    r.bfar = faultRegisters[2];
    r.mmfar = faultRegisters[3];
    r.sp = at;
    r.audioActive = mtLockupAudioActive();
    r.audioPending = mtLockupAudioPending();
    r.audioTicksInWindow = lastWindowAudio;
    r.stalledMs = stalled;
    r.playing = sequencer.getSeqState() != Sequencer::SEQ_STATE_STOP;
    r.blocks = blocks;
    r.peakUs = peakUs;
    r.lastUs = lastUs;
    r.overBlocks = overBlocks;
    r.reverb = mods::masterfx::activeReverb;
    r.delay = mods::masterfx::activeDelay;
    r.dynamics = mods::masterfx::activeDynamics;
    for (uint32_t i = 0; i < kPcSamples; i++)
    {
        r.pcSamples[i] = pcSamples[i];
    }
    uint32_t found = 0;
    if (frameIsGood)
    {
        for (const uint32_t* word = frame + 8; reinterpret_cast<uint32_t>(word) < stackTop && found < kStackWords; word++)
        {
            if (isCode(*word))
            {
                r.stack[found++] = *word;
            }
        }
    }
    while (found < kStackWords)
    {
        r.stack[found++] = 0;
    }
    r.sum = sumOf(r);

    mtLockupSavedWrite(kSavedKind, kind);
    mtLockupSavedWrite(kSavedPc, r.pc);
    mtLockupSavedWrite(kSavedLr, r.lr);
    mtLockupSavedWrite(kSavedCfsr, r.cfsr);
    mtLockupSavedWrite(kSavedAddress, r.bfar);
    mtLockupSavedWrite(kSavedLoad, lastWindowAudio | (peakUs << 16));
    mtLockupSavedWrite(kSavedMagic, kMagic);

    mtLockupCleanAndReset();
}

MT_SDRAM(char) text[2048]; // main loop only, written before each use (textWaiting says when)
bool textWaiting = false;
bool lookedForRecord = false;
Sequencer::enSeqState lastState = Sequencer::SEQ_STATE_STOP;
uint32_t playStartedMs = 0;

// A record keeps whether a slot ran a plugin (masterfxDsp.h); which one is only known now
const char* reverbName(uint32_t active)
{
    return active ? "a plugin" : "Stock";
}

const char* delayName(uint32_t active)
{
    return active ? "a plugin" : "Stock";
}

const char* dynamicsName(uint32_t active)
{
    return active == 1 ? "a plugin" : (active != 0 ? "changing" : "Stock");
}

const char* slotFile(mods::masterfx::plugins::Slot slot, uint32_t active)
{
    return active ? mods::masterfx::plugins::file(slot) : "Stock";
}

void describeRecord()
{
    const Record& r = record;
    const bool ramGood = r.magic == kMagic && r.sum == sumOf(r);
    const bool snvsGood = mtLockupSavedRead(kSavedMagic) == kMagic;
    if (!ramGood && !snvsGood)
    {
        return;
    }

    int used = 0;
    if (ramGood)
    {
        used = snprintf(text,
                        sizeof(text),
                        "LOCKUP: %s, %s. Main loop stopped for %lu ms. Inside the audio interrupt then: %s (next one "
                        "waiting: %s), %lu of the last %lu ms. Master FX %s + %s + %s. %lu blocks, slowest %lu us, last %lu "
                        "us, %lu over the %lu us a block has.\n  pc %08lx lr %08lx psr %08lx sp %08lx cfsr %08lx hfsr "
                        "%08lx bfar %08lx mmfar %08lx\n  pc samples",
                        r.kind < 6 ? kKindNames[r.kind] : "?",
                        r.playing ? "playing" : "stopped",
                        static_cast<unsigned long>(r.stalledMs),
                        r.audioActive ? "yes" : "no",
                        r.audioPending ? "yes" : "no",
                        static_cast<unsigned long>(r.audioTicksInWindow),
                        static_cast<unsigned long>(kWindowTicks),
                        reverbName(r.reverb),
                        delayName(r.delay),
                        dynamicsName(r.dynamics),
                        static_cast<unsigned long>(r.blocks),
                        static_cast<unsigned long>(r.peakUs),
                        static_cast<unsigned long>(r.lastUs),
                        static_cast<unsigned long>(r.overBlocks),
                        static_cast<unsigned long>(kBlockUs),
                        static_cast<unsigned long>(r.pc),
                        static_cast<unsigned long>(r.lr),
                        static_cast<unsigned long>(r.psr),
                        static_cast<unsigned long>(r.sp),
                        static_cast<unsigned long>(r.cfsr),
                        static_cast<unsigned long>(r.hfsr),
                        static_cast<unsigned long>(r.bfar),
                        static_cast<unsigned long>(r.mmfar));
        for (uint32_t i = 0; i < kPcSamples && used > 0 && static_cast<size_t>(used) < sizeof(text) - 12; i++)
        {
            used += snprintf(text + used, sizeof(text) - used, " %08lx", static_cast<unsigned long>(r.pcSamples[i]));
        }
        used += snprintf(text + used, sizeof(text) - used, "\n  stack");
        for (uint32_t i = 0; i < kStackWords && static_cast<size_t>(used) < sizeof(text) - 12; i++)
        {
            used += snprintf(text + used, sizeof(text) - used, " %08lx", static_cast<unsigned long>(r.stack[i]));
        }
        used += snprintf(text + used, sizeof(text) - used, "\n");
    }
    else
    {
        const uint32_t kind = mtLockupSavedRead(kSavedKind);
        used = snprintf(text,
                        sizeof(text),
                        "LOCKUP (the short copy): %s. pc %08lx lr %08lx cfsr %08lx bfar %08lx load %08lx\n",
                        kind < 6 ? kKindNames[kind] : "?",
                        static_cast<unsigned long>(mtLockupSavedRead(kSavedPc)),
                        static_cast<unsigned long>(mtLockupSavedRead(kSavedLr)),
                        static_cast<unsigned long>(mtLockupSavedRead(kSavedCfsr)),
                        static_cast<unsigned long>(mtLockupSavedRead(kSavedAddress)),
                        static_cast<unsigned long>(mtLockupSavedRead(kSavedLoad)));
    }

    record.magic = 0;
    mtLockupSavedWrite(kSavedMagic, 0);
    textWaiting = used > 0;
}

// The mods that are On, by the names Config shows, e.g. "Master FX, Synths", or "none". Templates and
// PNEM QoL are device-wide, so their Config -> Mods switch counts rather than the project's (modsSwitches.cpp,
// templatesOn; pnemqol.cpp, on).
void modsOnText(char* out, size_t size)
{
    size_t used = 0;
    out[0] = 0;
    for (const mods::ModDescriptor& mod : mods::registry::kMods)
    {
        const size_t id = static_cast<size_t>(mod.id);
        const bool deviceWide = mod.id == mods::Mod::templates || mod.id == mods::Mod::pnemqol;
        const bool on = deviceWide ? mods::defaults[id] != 0 : mods::switches[id] != 0;
        if (!on)
        {
            continue;
        }
        const int added = snprintf(out + used, size - used, "%s%s", used > 0 ? ", " : "", mod.name);
        if (added < 0 || used + static_cast<size_t>(added) >= size)
        {
            out[used] = 0; // what fits, without a name cut in half
            break;
        }
        used += static_cast<size_t>(added);
    }
    if (used == 0)
    {
        snprintf(out, size, "none");
    }
}

// Which image this is, and what the audio output's chain is doing, for a log that spans several
// flashed images (an Arp Fill test image once came up with no audio interrupt at all).
int describeFirmwareAndAudio(char* out, size_t size)
{
    uint32_t hw[14];
    mtLockupAudioHardware(hw);
    const char* build = TrackerImpl::getInstance()->getPlatform()->getSystemInfo()->buildId;
    return snprintf(out,
                    size,
                    "Firmware %s (build %s), play %lu since the start. Audio hardware: interrupt %s%s (held off "
                    "%lu), %lu blocks since the start, export render %s, DMA request %s, DMA moving %s, DMA "
                    "error %08lx, channel %08lx, SAI transmit %s, SAI FIFO error %s, SAI %08lx, audio clock %s "
                    "(%08lx). Input: SAI receive %s, FIFO error %s, SAI %08lx, DMA request %s, DMA moving %s. "
                    "FIFO errors cleared: transmit %lu, receive %lu.",
                    FW_EDITION_NAME,
                    build != nullptr ? build : "?",
                    static_cast<unsigned long>(playsSinceBoot),
                    hw[0] ? "on" : "OFF",
                    hw[1] ? ", one due" : "",
                    static_cast<unsigned long>(hw[2]),
                    static_cast<unsigned long>(blocksSinceBoot),
                    AudioStream::renderMode ? "ON" : "off",
                    hw[3] ? "on" : "OFF",
                    hw[6] ? "yes" : "NO",
                    static_cast<unsigned long>(hw[4]),
                    static_cast<unsigned long>(hw[5]),
                    (hw[7] & (1u << 31)) ? "on" : "OFF",
                    (hw[7] & (1u << 18)) ? "YES" : "no",
                    static_cast<unsigned long>(hw[7]),
                    (hw[8] & (1u << 31)) ? "locked" : "NOT LOCKED",
                    static_cast<unsigned long>(hw[8]),
                    (hw[9] & (1u << 31)) ? "on" : "OFF",
                    (hw[9] & (1u << 18)) ? "YES" : "no",
                    static_cast<unsigned long>(hw[9]),
                    hw[10] ? "on" : "OFF",
                    hw[11] ? "yes" : "NO",
                    static_cast<unsigned long>(hw[12]),
                    static_cast<unsigned long>(hw[13]));
}

// The text always ends in one newline, even when snprintf had to cut it short.
void endLine()
{
    size_t end = strlen(text);
    if (end > sizeof(text) - 2)
    {
        end = sizeof(text) - 2;
    }
    text[end] = '\n';
    text[end + 1] = 0;
}

// Once per start, when nothing older is waiting: marks where each image's lines begin.
void describeStart()
{
    const int used = snprintf(text, sizeof(text), "start. ");
    describeFirmwareAndAudio(text + used, sizeof(text) - used);
    endLine();
    textWaiting = true;
}

// Every main-loop pass from the first, armed or not: a trail entry when the file manager, the
// sequencer, the hold-off count or Arp Fill's popup changes, and the check for missing blocks.
void watchAudio(uint32_t nowMs)
{
    if (!watchStarted)
    {
        memset(&watch, 0, sizeof(watch));
        watch.lastBlockMs = nowMs;
        watch.last.status = 0xFFFFFFFFu; // so the first pass makes an entry
        watchStarted = true;
    }

    TrailEntry now;
    now.ms = nowMs;
    now.blocks = blocksSinceBoot;
    now.status = newFileManager.getStatus();
    now.operation = newFileManager.getCurrentOperation();
    now.seq = sequencer.getSeqState();
    now.heldOff = mtLockupAudioDisableCount();
#if MT_HAS_ARPFILL
    now.arpFill = mods::arpfill::isOpen() ? 1 : 0;
#else
    now.arpFill = 0;
#endif
    if (now.status != watch.last.status || now.operation != watch.last.operation || now.seq != watch.last.seq
        || now.heldOff != watch.last.heldOff || now.arpFill != watch.last.arpFill)
    {
        watch.trail[watch.next] = now;
        watch.next = (watch.next + 1) % kTrail;
        if (watch.count < kTrail)
        {
            watch.count++;
        }
        watch.last = now;
    }

    if (!watch.errorLogged && (mtSaiTxFifoErrors() != forcedTxErrors || mtSaiRxFifoErrors() != 0))
    {
        watch.errorLogged = true;
        watch.errorWaiting = true;
        watch.errorSeenMs = nowMs;
    }

    if (now.blocks != watch.lastBlocks)
    {
        watch.lastBlocks = now.blocks;
        watch.lastBlockMs = nowMs;
        if (watch.stopped)
        {
            watch.stopped = false;
            if (!watch.backLogged)
            {
                watch.backLogged = true;
                watch.backWaiting = true;
                watch.backAfterMs = nowMs - watch.stoppedAtMs;
            }
        }
        return;
    }
    if (!watch.stopped && nowMs - watch.lastBlockMs >= (now.heldOff ? kHeldOffSilentMs : kSilentMs))
    {
        watch.stopped = true;
        watch.stoppedAtMs = watch.lastBlockMs;
        if (!watch.stopLogged)
        {
            watch.stopLogged = true;
            watch.stopWaiting = true;
        }
    }
}

void describeWatch(uint32_t nowMs)
{
    const TrailEntry& n = watch.last;
    int used;
    if (watch.errorWaiting)
    {
        used = snprintf(text,
                        sizeof(text),
                        "SAI FIFO ERROR CLEARED: first seen by the main loop %lu ms after the start, with %lu blocks "
                        "since the start then. ",
                        static_cast<unsigned long>(watch.errorSeenMs),
                        static_cast<unsigned long>(blocksSinceBoot));
        watch.errorWaiting = false;
    }
    else if (watch.stopWaiting)
    {
        used = snprintf(text,
                        sizeof(text),
                        "AUDIO STOPPED: the last block came %lu ms after the start, %lu ms ago. Now: file manager %lu "
                        "operation %lu, sequencer %lu, held off %lu, Arp Fill %s. ",
                        static_cast<unsigned long>(watch.stoppedAtMs),
                        static_cast<unsigned long>(nowMs - watch.stoppedAtMs),
                        static_cast<unsigned long>(n.status),
                        static_cast<unsigned long>(n.operation),
                        static_cast<unsigned long>(n.seq),
                        static_cast<unsigned long>(mtLockupAudioDisableCount()),
                        n.arpFill ? "open" : "closed");
        watch.stopWaiting = false;
    }
    else
    {
        used = snprintf(text,
                        sizeof(text),
                        "AUDIO BACK after %lu ms without blocks, %lu ms after the start. ",
                        static_cast<unsigned long>(watch.backAfterMs),
                        static_cast<unsigned long>(nowMs));
        watch.backWaiting = false;
    }
    if (used > 0 && static_cast<size_t>(used) < sizeof(text))
    {
        used += describeFirmwareAndAudio(text + used, sizeof(text) - used);
    }
    if (used > 0 && static_cast<size_t>(used) < sizeof(text))
    {
        used += snprintf(text + used,
                         sizeof(text) - used,
                         "\n  before it (ms after the start: blocks, file manager, operation, sequencer, held off, "
                         "Arp Fill):");
    }
    for (uint32_t i = 0; i < watch.count && used > 0 && static_cast<size_t>(used) < sizeof(text) - 48; i++)
    {
        const TrailEntry& e = watch.trail[(watch.next + kTrail - watch.count + i) % kTrail];
        used += snprintf(text + used,
                         sizeof(text) - used,
                         " %lu: %lu %lu %lu %lu %lu %lu;",
                         static_cast<unsigned long>(e.ms),
                         static_cast<unsigned long>(e.blocks),
                         static_cast<unsigned long>(e.status),
                         static_cast<unsigned long>(e.operation),
                         static_cast<unsigned long>(e.seq),
                         static_cast<unsigned long>(e.heldOff),
                         static_cast<unsigned long>(e.arpFill));
    }
    endLine();
    textWaiting = true;
}

// Once per start: the forced stall test and what it found.
void forceStall(uint32_t nowMs)
{
    uint32_t r[10];
    const uint32_t before = mtSaiTxFifoErrors();
    mtLockupForceSaiStall(r);
    forcedTxErrors += mtSaiTxFifoErrors() - before;
    const char* result;
    if (!r[0])
    {
        result = "SKIPPED: the audio wasn't running";
    }
    else if (!r[1])
    {
        result = "NO RESULT: starving it raised no FIFO error";
    }
    else if (r[3])
    {
        result = "UNEXPECTED: the DMA moved with the FIFO error set, so the error isn't what stops it";
    }
    else if (r[4] && r[6] != 0)
    {
        result = "PASS: the FIFO error stopped the DMA, and the fix brought it back";
    }
    else if (r[4])
    {
        result = "UNEXPECTED: the DMA moved again without the fix's interrupt";
    }
    else if (r[8])
    {
        result = "FIX FAILED: the error stopped the DMA and the fix didn't bring it back; restarting the "
                 "transmitter did";
    }
    else
    {
        result = "FIX FAILED: the error stopped the DMA, and neither the fix nor a transmitter restart brought "
                 "it back";
    }
    int used = snprintf(text,
                        sizeof(text),
                        "FORCED STALL TEST %lu ms after the start: %s. DMA moving before %s; FIFO error after "
                        "starving %s; error set, DMA request on: SAI %08lx, DMA moving %s; after the fix's "
                        "interrupt: errors cleared %lu, DMA moving %s, SAI %08lx; transmitter restart %s, DMA moving "
                        "%s; SAI now %08lx. ",
                        static_cast<unsigned long>(nowMs),
                        result,
                        r[0] ? "yes" : "NO",
                        r[1] ? "yes" : "NO",
                        static_cast<unsigned long>(r[2]),
                        r[3] ? "YES" : "no",
                        static_cast<unsigned long>(r[6]),
                        r[4] ? "yes" : "NO",
                        static_cast<unsigned long>(r[5]),
                        r[7] ? "tried" : "not needed",
                        r[8] ? "yes" : "no",
                        static_cast<unsigned long>(r[9]));
    if (used > 0 && static_cast<size_t>(used) < sizeof(text))
    {
        describeFirmwareAndAudio(text + used, sizeof(text) - used);
    }
    endLine();
    textWaiting = true;
}

// Main loop only (update): the project's name, the switches and the settings are all in RAM.
void describePlay(uint32_t nowMs)
{
    Synth& synth = TrackerImpl::getInstance()->getSynth();
    struct mallinfo info = mallinfo();
    const uint32_t count = blocks > 0 ? blocks : 1;
    char modsOn[256];
    modsOnText(modsOn, sizeof(modsOn));
    const char* project = newFileManager.getCurrentProjectName();
    // "voices" is getMaxVoiceCount, the most each part could be set to now (the patch's limit, and what
    // the other parts leave of the 8), as older logs have it; "Polyphony" is what each part is set to.
    const int used = snprintf(text,
                              sizeof(text),
                              "play %lu s, project \"%.*s\", mods on: %s. Master FX %s, %s + %s + %s, voices %d %d %d "
                              "(the most each part could have), Polyphony %d %d %d. Audio interrupt: average %lu%%, "
                              "slowest %lu%%, %lu of %lu blocks over time, %lu back to back. Synth over its limit %lu "
                              "times. Longest main loop gap %lu ms. Pool peak %d of %d. Free heap %d, max stack "
                              "%d. ",
                              static_cast<unsigned long>((nowMs - playStartedMs) / 1000),
                              static_cast<int>(PROJECT_NAME_SIZE - 1),
                              project,
                              modsOn,
                              mods::on(mods::Mod::masterfx) ? "On" : "Off",
                              slotFile(mods::masterfx::plugins::kReverb, mods::masterfx::activeReverb),
                              slotFile(mods::masterfx::plugins::kDelay, mods::masterfx::activeDelay),
                              slotFile(mods::masterfx::plugins::kDynamics, mods::masterfx::activeDynamics),
                              synth.getMaxVoiceCount(0),
                              synth.getMaxVoiceCount(1),
                              synth.getMaxVoiceCount(2),
                              static_cast<int>(mtProject.values.synthPart[0].voiceCount),
                              static_cast<int>(mtProject.values.synthPart[1].voiceCount),
                              static_cast<int>(mtProject.values.synthPart[2].voiceCount),
                              static_cast<unsigned long>((sumUs / count) * 100 / kBlockUs),
                              static_cast<unsigned long>(peakUs * 100 / kBlockUs),
                              static_cast<unsigned long>(overBlocks),
                              static_cast<unsigned long>(blocks),
                              static_cast<unsigned long>(backToBack),
                              static_cast<unsigned long>(synthOverBudgetCount),
                              static_cast<unsigned long>(longestStall),
                              static_cast<int>(AudioMemoryUsageMax()),
                              80,
                              static_cast<int>(info.fordblks),
                              static_cast<int>(Profiler::getInstance()->maxStackBytes()));
    if (used > 0 && static_cast<size_t>(used) < sizeof(text))
    {
        describeFirmwareAndAudio(text + used, sizeof(text) - used);
    }
    endLine();
    textWaiting = used > 0;
}

void startPlayStats()
{
    AudioMemoryUsageMaxReset();
    peakUs = 0;
    sumUs = 0;
    blocks = 0;
    overBlocks = 0;
    backToBack = 0;
    synthOverBudgetCount = 0;
    longestStall = 0;
}

void writeText(FileSystem* fileSystem)
{
    auto [isOpen, file] = fileSystem->openFile(kLogPath,
                                               fileSystem->exists(kLogPath) ? FileSystem::FileOpenMode::kWriteAppend
                                                                            : FileSystem::FileOpenMode::kWriteCreateNew);
    if (isOpen)
    {
        fileSystem->writeFile(text, strlen(text), file);
        fileSystem->closeFile(file);
    }
    textWaiting = false;
}

} // namespace

extern "C" void mtLockupBeat()
{
    beats = beats + 1;
}

extern "C" void mtLockupTick(uint32_t* frame)
{
    if (mtLockupAudioActive())
    {
        windowAudio++;
    }
    if (++windowTicks == kWindowTicks)
    {
        lastWindowAudio = windowAudio;
        windowAudio = 0;
        windowTicks = 0;
    }

    const uint32_t beat = beats;
    if (beat != lastBeat)
    {
        lastBeat = beat;
        stalled = 0;
        return;
    }
    stalled++;
    if (stalled > longestStall)
    {
        longestStall = stalled;
    }
    if (!armed)
    {
        return;
    }
    if ((stalled & 255) == 0)
    {
        pcSamples[(stalled >> 8) % kPcSamples] = frame[6];
    }
    if (stalled >= kStallWhilePlayingMs
        && (stalled >= kStallWhileStoppedMs || sequencer.getSeqState() != Sequencer::SEQ_STATE_STOP))
    {
        saveAndRestart(kStall, frame);
    }
}

extern "C" void mtLockupFault(uint32_t kind, uint32_t* frame)
{
    saveAndRestart(kind, frame);
}

namespace mods
{
namespace lockup
{

void audioStart()
{
    blocksSinceBoot++;
    audioStartCycles = mtLockupCycles();
}

void audioStop()
{
    if (cyclesPerUs == 0)
    {
        return;
    }
    const uint32_t us = (mtLockupCycles() - audioStartCycles) / cyclesPerUs;
    lastUs = us;
    sumUs += us;
    blocks++;
    if (us > peakUs)
    {
        peakUs = us;
    }
    if (us > kBlockUs)
    {
        overBlocks++;
    }
    if (mtLockupAudioPending())
    {
        backToBack++; // the next block is already due, so the main loop gets nothing in between
    }
}

void synthOverBudget()
{
    synthOverBudgetCount++;
}

void arm()
{
    cyclesPerUs = TrackerImpl::getInstance()->getPlatform()->getTimer()->clockCyclesPerUs();
    armed = true;
}

void update()
{
    const uint32_t nowMs = mods::nowMs();
    watchAudio(nowMs);

    if (!armed)
    {
        return;
    }

    if (!lookedForRecord)
    {
        lookedForRecord = true;
        describeRecord();
        if (!textWaiting)
        {
            describeStart();
        }
    }

    if (!textWaiting && (watch.errorWaiting || watch.stopWaiting || watch.backWaiting))
    {
        describeWatch(nowMs);
    }

    if (!forceStallDone && !textWaiting && nowMs >= forceStallAtMs
        && sequencer.getSeqState() == Sequencer::SEQ_STATE_STOP && newFileManager.getStatus() == fmIdle
        && newFileManager.getCurrentOperation() == fmNoOperation)
    {
        forceStallDone = true;
        forceStall(nowMs);
    }

    const Sequencer::enSeqState state = sequencer.getSeqState();
    if (state != lastState)
    {
        if (lastState == Sequencer::SEQ_STATE_STOP)
        {
            startPlayStats();
            playStartedMs = nowMs;
        }
        else if (state == Sequencer::SEQ_STATE_STOP && !textWaiting)
        {
            playsSinceBoot++;
            describePlay(nowMs);
        }
        lastState = state;
    }

    // not in USB storage mode: the computer has the card
    if (textWaiting && !cardIsLent() && newFileManager.getStatus() == fmIdle &&
        newFileManager.getCurrentOperation() == fmNoOperation)
    {
        FileSystem* fileSystem = TrackerImpl::getInstance()->getPlatform()->getFileSystem();
        if (fileSystem->isSdCardInserted())
        {
            writeText(fileSystem);
        }
    }
}

} // namespace lockup
} // namespace mods

#endif // MT_LOCKUP_RECORDER
