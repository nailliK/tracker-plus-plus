// SPDX-License-Identifier: GPL-3.0-or-later
// The live runtime: takes the text of one block, checks it, plays it on the project's tracks and
// synths in time with the host's sequencer, and reports status, errors, warnings and lit steps. It
// joins the Tidal engine (engine/core) to the voice pool; the serial protocol (docs/protocol.md) goes
// on top. Portable (host simulator and firmware): no heap, no OS, no exceptions.
//
// Two sides, as in the scheduler:
//   audio interrupt: tick(), once per block of tc::kBlockSamples at kSampleRate
//   main loop:       everything else. Not reentrant: a LiveHost, VoiceSink or RuntimeEvents callback
//                    may read (status(), cps(), nowMs()) but not change anything.
//
// Slots, synth slots and tracks are 0-based here, 1-based on the wire. Positions are UTF-8 bytes
// in the body given to eval().
#pragma once
#include <stdint.h>

#include "mapping.h"
#include "scheduler.h"
#include "tree.h"
#include "voices.h"

namespace tl {

// The error codes of protocol section 4.7 and the warning codes of section 5.
namespace code {
constexpr char kSyntax[] = "syntax", kCheck[] = "check", kPlay[] = "play", kRange[] = "range", kBusy[] = "busy",
               kTimeout[] = "timeout", kTooLong[] = "toolong", kOff[] = "off",
               kUnsupported[] = "unsupported", kUnknown[] = "unknown";
constexpr char kName[] = "name", kNoPatch[] = "nopatch", kIgnored[] = "ignored", kVoices[] = "voices";
}  // namespace code

constexpr int kSampleRate = 44100;  // the Tracker+'s

// The patch in a synth slot. `name` as tc::patchToken makes it.
struct SynthState {
    bool loaded;
    char engine[24], patch[64], name[16];
    int voices;
};

// The project and the synths. At most VoicePool::kMaxSynths synth slots are used.
class LiveHost : public tc::TrackerHost {
public:
    virtual const SynthState& synth(int slot) const = 0;  // 0 <= slot < synthSlots()
    // The most voices one synth can have, 1..VoicePool::kMaxPerTarget.
    virtual int voicesPerSynth() const = 0;
    // `setcps`: sets the project's tempo, and returns the tempo in force.
    virtual float setTempo(float bpm) = 0;
    virtual bool externalClock() const = 0;  // the tempo isn't the device's to set
    // Off: the server answers nothing but `hello`.
    virtual bool liveOn() const = 0;
    // Patterns can load patches into the synths (`synth`); else the project's synths play as they are.
    virtual bool loadsSynths() const = 0;
    // Only with loadsSynths(). Every patch on the card; false = none at `i`. maxVoices: the most its
    // engine allows.
    virtual int patchCount() const = 0;
    virtual bool patch(int i, const char*& engine, const char*& patch, int& maxVoices) const = 0;
    // Only with loadsSynths(). Returns at once; Runtime::loadDone() follows later from the main loop,
    // not from inside this call. Until then synth(slot) may say anything.
    virtual void startLoad(int slot, int patch, int voices) = 0;
    const char* synthName(int slot) const override {
        const SynthState& s = synth(slot);
        return s.loaded ? s.name : nullptr;
    }
};

// ok: a pattern (slot, hash) or setcps (slot -1). Else `code` is an error code of protocol section
// 4.7, and `pos` the place ({-1, -1} = unknown). `cps` is the tempo in force either way.
struct EvalResult {
    bool ok;
    int slot;
    uint32_t hash;
    float cps;
    const char* code;
    tc::SrcRange pos;
    char msg[tc::kMaxMsg];
};

struct LoadResult {
    const char* code;  // nullptr = the load started; else "unsupported", "range", "check" or "busy"
    char msg[96];
};

// What is heard, not what is queued: a version plays from the block its first cycle starts in.
struct SlotStatus {
    enum S : uint8_t { Stopped, Queued, Playing } state;
    uint32_t hash, next;   // the version playing now, and the one waiting to start; 0 = none
    bool muted;
    char err[tc::kMaxMsg]; // the last failure while playing, "" = none
    uint32_t errHash;      // the version that failed
    tc::SrcRange errPos;   // in the body of errHash
};

// Called on the main loop only: synthChanged from loadDone(), the others from update().
class RuntimeEvents {
public:
    virtual void slotChanged(int slot, const SlotStatus&) = 0;
    virtual void synthChanged(int slot, bool ok, const char* err) = 0;  // a load ended
    // `code`: protocol section 5. `slot`: the pattern slot; for "voices" the synth slot. `synth`: for "nopatch",
    // the synth slot without one; else -1.
    virtual void warn(const char* code, int slot, const char* msg, int synth) = 0;
    // One step that sounded, for as long as its note; a sample that plays to its end, for its event's whole.
    virtual void lit(int slot, uint32_t hash, tc::SrcRange r, uint32_t atMs, uint32_t durMs) = 0;
};

// The engine's pools (pools.h): caller storage that Runtime::init() hands out.
struct PoolStorage {
    void* engine;              // tc::engineMemoryBytes(events, ctls, params), 8-byte aligned
    tc::Node *live, *edit;     // `nodes` each
    tc::SrcRange* ranges;      // `nodes`
    uint16_t* terms;           // `nodes`: the checker's
    void* checker;             // tc::kCheckerBytes, 8-byte aligned
    void* fnInfo;              // tc::kFnInfoBytes, 8-byte aligned: the function table
    int nodes, events, ctls, params;
};

// Too big for a device's fast memory. Most of it is read on the main loop only, but tick() works in
// sched_ and pool_ in every audio block; the entries and lit steps it reads once per note may be in
// slow memory, and so may the whole object, at a cost in tick().
class Runtime {
public:
    static constexpr int kMaxBody = 65535;       // bytes eval() accepts: what NodeRange's 16 bits can point into
    static constexpr float kMinBpm = 40, kMaxBpm = 800;  // `setcps`: CE's Sequencer::MIN_TEMPO and MAX_TEMPO

    // `hooks` keep the interrupt out (device: disable / enable IRQs; they are never nested), and give the
    // host's clock. The pools are the engine's from now on (one Runtime at a time).
    // tick() may run once this has returned. Synths the host has loaded already are used as they are.
    void init(LiveHost* host, VoiceSink* sink, RuntimeEvents* events, int tracks, tc::SchedulerHooks hooks,
              const PoolStorage& pools);

    // Exactly one statement. A rejected one changes nothing.
    EvalResult eval(const char* text, int len);
    void silence(int slot);  // from the next cycle on, like `dN silence`
    void mute(int slot, bool on);
    void unmuteAll();
    void hush();             // now

    // voices 0: as many as the slot has, 4 if it has none, at most what the patch allows.
    // `name`: a patch name, or engine/name, shortened or not.
    LoadResult loadSynth(int slot, int voices, const char* name, int len);
    void loadDone(int slot, bool ok, const char* err);
    // The project's track count changed. The slots without a track stop at once, with an error in
    // their status.
    void setTracks(int tracks);
    // The host's synths changed by themselves (not by a load): other voices, or one is there or gone.
    // Notes above the new voices stop, and those of a synth that is gone.
    void synthsChanged();
    void finished(uint32_t id);      // VoicePool::finished; main loop

    void instrumentsChanged();
    void setLit(bool on) { lit_ = on; }  // off after init()
    SlotStatus status(int slot) const;
    float cps() const;
    uint32_t nowMs() const { return blockMs(sched_.block()); }  // wraps at 2^32

    // Audio block, with the host's transport as it is now.
    void tick(const tc::Transport& t);
    // Main loop, every pass: queues notes, then delivers what happened. With a clock, no new query
    // starts after budgetUs: the rest waits for the next pass.
    void update(uint32_t (*clockUs)() = nullptr, uint32_t budgetUs = 0);
    bool playing() const { return sched_.transportPlaying(); }  // main loop: as the last tick() saw it
    int synths() const;  // the host's synth slots, at most VoicePool::kMaxSynths

private:
    static constexpr int kVersions = tc::TrackerMapper::kVersions;  // per slot
    static constexpr int kStarts = kVersions;  // each is a switch to one of the slot's versions
    // Kept, no source: bounds one query's event buffer. A query with more events halves its window and asks again.
    static constexpr int kQueryEvents = 256;
    // What one pass can queue: the six kinds Mapper::map() says, for each slot, and each synth's voices.
    static constexpr int kWarnings = tc::kSlots * 6 + VoicePool::kMaxSynths;

    struct NodeRange {
        uint16_t node;        // in live_
        uint16_t start, end;
    };
    // A text of a slot that was accepted. Its number is what the scheduler calls its version; the
    // number is given to a newer text once the scheduler is done with it.
    struct Version {
        uint32_t serial;      // of all evaluations, from 1; 0 = number never used
        uint32_t hash;
        uint32_t lastOnset;   // block of the last note queued under this number, by any text (follow mode: at the tempo then)
        uint32_t litAfter;    // notes up to this block can be an older text's: not lit
        int nnodes;
        tc::SoundBindings bindings;
        NodeRange nodes[tc::kMaxBlockNodes];
    };
    struct Failure {
        bool set;
        uint32_t hash;
        tc::SrcRange pos;
        char msg[tc::kMaxMsg];
    };
    // Queued but not heard yet: from `sample` on the slot plays this version.
    struct Start {
        int64_t sample;         // Scheduler::now()'s clock
        uint32_t serial, hash;  // 0 = silence
        Failure fail;           // why, if the version before it failed
    };
    struct Slot {
        uint32_t serial, hash;  // heard now, 0 = none
        Start starts[kStarts];  // in time order
        int nstarts;
        Failure fail;           // shown in the status
        uint32_t failSeen;      // serial of the last failure taken from the scheduler
        int64_t window;         // where the last query window began
        SlotStatus reported;
        Version versions[kVersions];
    };
    struct Warning {
        const char* code;       // nullptr = free
        int slot;
        int synth;              // without a patch; -1 = it isn't about that
        char msg[96];
    };

    // The host as the mapper sees it: a synth that is loading has its new name already.
    struct Names : tc::TrackerHost {
        Runtime* r;
        int instrumentCount() const override;
        tc::InstrumentInfo instrument(int i) const override;
        uint8_t volumeStep(int i, float ratio) const override;
        int synthSlots() const override;
        const char* synthName(int slot) const override;
        int fallbackInstrument(const char* name) const override;
    };
    // Sees every window and note the scheduler queues.
    struct Mapper : tc::TrackerMapper {
        Runtime* r;
        uint8_t version;
        void begin(int slot, uint8_t version) override;
        bool map(const tc::Program& p, int slot, const tc::Event& e, float samplesPerCycle, float lenSamples,
                 tc::Entry& out) override;
        int commit(int slot, tc::Entry* e, int n) override;
        void restarted(int64_t at) override;
    };
    struct Lock {
        tc::SchedulerHooks hooks;
        explicit Lock(const tc::SchedulerHooks& h) : hooks(h) { if (hooks.lock) hooks.lock(); }
        ~Lock() { if (hooks.unlock) hooks.unlock(); }
        Lock(const Lock&) = delete;
        Lock& operator=(const Lock&) = delete;
    };

    static uint32_t blockMs(uint32_t block);

    // eval
    EvalResult reject(const char* code, tc::SrcRange pos, const char* msg) const;
    EvalResult rejectNode(const char* code, const tc::Error& err, tc::SrcRange statement) const;
    EvalResult evalCps(tc::SrcRange statement);
    EvalResult evalPattern(const char* text, int len, tc::SrcRange statement);
    int freeVersion(int slot) const;
    void pairNodes(Version& v, uint16_t edit, uint16_t live, tc::SrcRange outer) const;
    void bindSounds(tc::SoundBindings& b);

    // what is heard when
    void queue(uint32_t (*clockUs)() = nullptr, uint32_t budgetUs = 0);  // runs the scheduler, and notes what it did
    bool takeFailure(int slot, Failure& out);
    void addStart(int slot, int64_t sample, uint32_t serial, uint32_t hash, const Failure& fail);
    static uint32_t lastSerial(const Slot& s);  // what plays after everything in starts
    static void clearErrors(Slot& s);

    // delivery
    void reportSlots();
    Warning* note(const char* code, int slot, const char* fmt, ...) __attribute__((format(printf, 4, 5)));
    void reportWarnings();
    void reportLit();

    LiveHost* host_ = nullptr;
    RuntimeEvents* events_ = nullptr;
    tc::SchedulerHooks hooks_{nullptr, nullptr};
    int tracks_ = 0;
    bool lit_ = false;
    uint32_t lastSerial_ = 0;

    tc::Scheduler sched_;
    VoicePool pool_;
    Names names_;
    Mapper mapper_;

    bool loading_[VoicePool::kMaxSynths] = {};
    char loadName_[VoicePool::kMaxSynths][16] = {};
    int loadVoices_[VoicePool::kMaxSynths] = {};

    Slot slot_[tc::kSlots];
    Warning warn_[kWarnings];

    tc::Program live_, edit_;
    tc::Event queryBuf_[kQueryEvents];
    tc::Entry entries_[tc::Scheduler::kStorageEntries];
    uint16_t litSrc_[tc::Scheduler::kLitSrcWords];
    tc::LitRecord litRing_[tc::kLitRing];
};

}  // namespace tl
