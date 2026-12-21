// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// Live mode on and off, and the engine's main-loop work. The registry descriptor is in modsRegistry.cpp,
// mods::liveOn() in modsSwitches.cpp, the engine's memory in liveMemory.h, its own stack in liveStack.h and
// its view of the project in liveHost.h.

#include "live.h"

#include "fileManager.h"
#include "core/interfaceDefs.h"
#include "interruptsControl.h"
#include "liveClock.h"
#include "liveMemory.h"
#include "livePort.h"
#include "liveStack.h"
#include "mtSequencer.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdio>

// The dev console's log (platforms/imx/source/DevConsole.cpp): queued, sent whole-line by the main loop's USB
// task once /.develop has put the serial port on. In every mods build (the makefiles define ENABLE_DEV_CONSOLE).
extern "C" void DevConsole_Printf(const char* format, ...) __attribute__((format(printf, 1, 2)));
// A build without the console (the lockup recorder's, whose fault handlers the console's would replace) keeps
// this weak do-nothing one: DevConsole.cpp's own takes its place when it is linked.
extern "C" __attribute__((weak)) void DevConsole_Printf(const char*, ...) {}

namespace mods
{
namespace live
{

volatile bool gSilenceSong; // DTCM (.bss), as the two below: 3 bytes in all

namespace
{
volatile State gState; // Live on: the audio interrupt may play the engine
bool checked;          // the start-up check has run since boot
} // namespace

// "live: selftest ok parts=<bytes> stack=<high water> events=<n> sdram=<MT_LIVE_SDRAM_KIB>K" or
// "live: selftest FAILED <reason>", with no line break: plain log text, never an "@" line.
int formatSelfTestLine(char* out, size_t size, const SelfTestReport& r)
{
    if (r.ok)
    {
        return snprintf(out, size, "live: selftest ok parts=%lu stack=%lu events=%lu sdram=%luK",
                        static_cast<unsigned long>(r.partsBytes), static_cast<unsigned long>(r.stackHighWater),
                        static_cast<unsigned long>(r.queryEvents), static_cast<unsigned long>(MT_LIVE_SDRAM_KIB));
    }
    return snprintf(out, size, "live: selftest FAILED %.*s", static_cast<int>(sizeof(r.reason)), r.reason);
}

void init()
{
    memory::reset();
    resetStack();
    checked = false;
    gState = State::off;
    gSilenceSong = false;
    resetClock();
    port::init();
#if defined(MT_LIVE_TEST_HOOKS)
    // The test image's hooks, which only the rig calls: their addresses keep them past --gc-sections.
    asm volatile("" : : "r"(&testDeepCall), "r"(&stackHighWater), "r"(&testBlocks), "r"(&testBadPattern),
                 "r"(&testDeepUpdate), "r"(&testReceive), "r"(&testSend), "r"(&lastUpdateUs), "r"(&port::hostConnected));
#endif
}

namespace
{

// The interrupt that plays the engine, held off while the main loop changes what both use. CE's own mask of
// the audio interrupt only: it nests, and MIDI and USB are not delayed.
const tc::SchedulerHooks kHooks = { disableAudioInterrupt, enableAudioInterrupt };

// A nudged note that waits, an arp and a roll: with the song silent their timers run past their notes, and the song
// would come back with a track that waits for ever, or that plays its first note as the old arp or roll. An export
// plays the song all along (silencesSong's caller): its steps are left alone.
void resetSongSteps()
{
    if (sequencer.isRenderMode())
    {
        return;
    }
    disableAudioInterrupt();
    sequencer.resetStepFxForMods();
    enableAudioInterrupt();
}

// Live mode stops until the next power-on. The engine's state can't be trusted: the host stops the notes.
void fail()
{
    port::serverFailed(gState == State::on);
    gState = State::failed;
    if (Parts* parts = memory::parts())
    {
        parts->host.allNotesOff();
    }
    resetSongSteps();
    gSilenceSong = false;
    DevConsole_Printf("live: stopped: its stack overflowed\n");
}

bool run(void (*fn)(void*), void* arg)
{
    if (callOnStack(fn, arg) == StackResult::ok)
    {
        return true;
    }
    fail();
    return false;
}

constexpr uint32_t kOverloadEveryMs = 1000; // the editor is told of a synth overload no more often

// -- on Live mode's stack (arg: Parts) --

void startRuntime(Parts& p)
{
    p.runtime.init(&p.host, &p.host, &p.server, getProjectMaxTracks(), tl::kTrackerPlusProfile, kHooks);
}

void prepareEngine(void* arg)
{
    Parts& p = *static_cast<Parts*>(arg);
    startRuntime(p);
    p.server.init(&p.runtime, &p.host,
                  tl::DeviceInfo{ "Polyend Tracker+", interfaceGlobals.currentFirmwareVersion,
                                  getProjectMaxTracks(), p.host.voiceTotal() });
}

void turnOn(void* arg)
{
    Parts& p = *static_cast<Parts*>(arg);
    startRuntime(p); // empty: no pattern of the last time
    p.host.forgetSources();
    p.overloadToldMs = p.runtime.nowMs() - kOverloadEveryMs;
    p.exportStopped = false; // Live goes on outside an export only
    p.server.liveChanged(true);
}

void turnOff(void* arg)
{
    Parts& p = *static_cast<Parts*>(arg);
    p.runtime.hush();
    p.server.liveChanged(false);
}

struct Pass
{
    Parts* parts;
    bool changed; // the project, with what it has now
    int tracks, voiceTotal;
    ClockEvents clock;
};

// Every Play and Stop since the last pass, the last one last: a Stop and Play in one pass are two events.
void tellTransport(tl::Server& server, const ClockEvents& e)
{
    if (e.transport & (e.playing ? Clock::kStopped : Clock::kPlayed))
    {
        server.transportChanged(!e.playing);
    }
    if (e.transport)
    {
        server.transportChanged(e.playing);
    }
}

void pass(void* arg)
{
    const Pass& job = *static_cast<Pass*>(arg);
    Parts& p = *job.parts;
    if (job.changed)
    {
        p.runtime.instrumentsChanged();
        p.runtime.synthsChanged();
        p.runtime.setTracks(job.tracks);
        p.server.tracksChanged(job.tracks, job.voiceTotal);
        p.server.libraryChanged();
    }
    port::receive(); // first: a reply goes out before its events
    tellTransport(p.server, job.clock);
    if (job.clock.overload && p.runtime.nowMs() - p.overloadToldMs >= kOverloadEveryMs)
    {
        p.overloadToldMs = p.runtime.nowMs();
        p.server.warn("overload", -1, "the Tracker silenced its synths for a moment: they took too long");
    }
    p.host.pollFinished(p.runtime);
    p.host.warnIgnored(p.server, p.runtime.nowMs());
    p.runtime.update(microsNow, kUpdateBudgetUs);
    port::send();
#if defined(MT_LIVE_TEST_HOOKS)
    if (const uint8_t depth = testDeepUpdate)
    {
        testDeepUpdate = 0;
        testDeep(depth);
    }
#endif
}

// -- main stack --

// The engine made, checked and joined to the project: once per boot, with the switch On. False: it failed.
bool prepare()
{
    if (gState == State::failed)
    {
        return false;
    }
    if (checked)
    {
        return true;
    }
    checked = true;
    SelfTestReport report;
    const bool ok = selfTest(report);
    Parts* parts = memory::construct();
    parts->report = report;
    char line[128];
    formatSelfTestLine(line, sizeof(line), report);
    DevConsole_Printf("%s\n", line); // one write: a whole line
    if (!ok)
    {
        gState = State::failed;
        return false;
    }
    parts->host.init();
    return run(prepareEngine, parts); // afresh: the check left its own host in the runtime
}

// The project's data is being replaced (the file manager's steps run over many passes).
bool projectLoading()
{
    const uint8_t operation = newFileManager.getCurrentOperation();
    return operation == fmOpenProject || operation == fmLoadWorkspaceProject || operation == fmImportModFile;
}

// A file operation that changes instruments one by one, over many passes: the engine and the editor hear of the
// result, once. Meanwhile Host::startSample refuses an instrument that is gone.
bool instrumentsChanging()
{
    switch (newFileManager.getCurrentOperation())
    {
    case fmImportSamplesToWorkspace:
    case fmCopyInstrumentsInWorkspace:
    case fmDeleteInstruments:
    case fmImportSampleFromSampleEditor:
    case fmSaveRecordedSound:
    case fmReloadSamples: return true;
    default: return false;
    }
}

void noteTime(UpdateTimes& t, uint32_t now, uint32_t us)
{
    if (now - t.startedUs >= 1000000)
    {
        t.last = t.current;
        t.current = 0;
        t.startedUs = now;
    }
    t.current = us > t.current ? us : t.current;
}

uint8_t percent(int used, int all)
{
    return static_cast<uint8_t>(used >= all ? 100 : (used * 100 + all - 1) / all); // rounded up: 0 is nothing at all
}

void noteUsage(Parts& p, uint32_t now, uint32_t us)
{
    Usage& u = p.usage;
    u.busyUs += us;
    const uint32_t loadUs = now - u.loadFromUs;
    if (loadUs >= 1000000)
    {
        const uint32_t load = u.busyUs / (loadUs / 100);
        u.load = static_cast<uint8_t>(load < 100 ? load : 100);
        u.loadFromUs = now;
        u.busyUs = 0;
        p.server.setLoad(u.load);
    }
    const uint8_t events = percent(tc::engineHighWater(), tc::kEventArena);
    const uint8_t controls = percent(tc::engineCtlHighWater(), tc::kCtlPool);
    u.memory = events > controls ? events : controls;
    if (now - u.memoryFromUs >= 2000000)
    {
        u.memoryBefore = u.memory;
        u.memoryFromUs = now;
        tc::engineResetStats();
    }
}

} // namespace

bool wantsUpdate()
{
    return liveOn() || port::finishing();
}

void update()
{
    if (!liveOn())
    {
        if (port::finishing())
        {
            run([](void*) { port::finish(); }, nullptr);
        }
        return;
    }
    if (!prepare())
    {
        return;
    }
    const uint32_t started = microsNow();
    if (sequencer.isRenderMode())
    {
        stopForExport();
    }
    else
    {
        exportOver();
    }
    Pass job = { memory::parts(), false, 0, 0, takeClockEvents() };
    if (!projectLoading() && !instrumentsChanging())
    {
        job.changed = job.parts->host.pollProjectChanges(job.tracks, job.voiceTotal);
    }
    if (run(pass, &job))
    {
        const uint32_t now = microsNow();
        noteTime(job.parts->times, now, now - started);
        noteUsage(*job.parts, now, now - started);
    }
    port::afterPass();
}

bool setLive(bool on)
{
    if (!on)
    {
        if (gState == State::on)
        {
            Parts* parts = memory::parts();
            gState = State::off; // first: the interrupt starts no further note
            parts->host.allNotesOff();
            run(turnOff, parts);
            resetSongSteps(); // what an export left meanwhile
            gSilenceSong = false;
        }
        return true;
    }
    if (gState == State::on)
    {
        return true;
    }
    if (!liveOn() || projectLoading() || sequencer.isRenderMode() || !prepare())
    {
        return false;
    }
    // Silent before the open notes stop, so that no step in between leaves one sounding.
    gSilenceSong = true;
    resetSongSteps();
    sequencer.stopAllOpenNotesForMods();
    if (!run(turnOn, memory::parts()))
    {
        return false;
    }
    resetClock();
    gState = State::on; // last: the runtime is ready for the interrupt
    return true;
}

void reset()
{
    setLive(false);
}

State state()
{
    return gState;
}

uint32_t lastUpdateUs()
{
    const Parts* parts = memory::parts();
    if (parts == nullptr)
    {
        return 0;
    }
    return parts->times.last > parts->times.current ? parts->times.last : parts->times.current;
}

#if defined(MT_LIVE_TEST_HOOKS)
namespace
{
struct Bytes
{
    const uint8_t* in;
    uint8_t* out;
    int size, result;
};
} // namespace

int testReceive(const uint8_t* data, int len)
{
    Bytes b = { data, nullptr, len, 0 };
    run([](void* arg) {
        Bytes& job = *static_cast<Bytes*>(arg);
        Parts& p = *memory::parts();
        job.result = p.server.receive(job.in, job.size, p.runtime.nowMs());
    }, &b);
    return b.result;
}

int testSend(uint8_t* out, int cap)
{
    Bytes b = { nullptr, out, cap, 0 };
    run([](void* arg) {
        Bytes& job = *static_cast<Bytes*>(arg);
        job.result = memory::parts()->server.send(job.out, job.size);
    }, &b);
    return b.result;
}
#endif

} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
