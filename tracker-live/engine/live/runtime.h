// SPDX-License-Identifier: GPL-3.0-or-later
// The live runtime: takes the text of one block, checks it, plays it, loads synths, and reports
// status, errors, warnings and lit steps. It joins the Tidal engine (engine/core) to the voice pool;
// the serial protocol (docs/protocol.md) goes on top. Portable (host simulator and firmware): no
// heap, no OS, no exceptions.
//
// Two sides, as in the scheduler:
//   audio interrupt: tick(), once per block of tc::kBlockSamples at the profile's rate
//   main loop:       everything else. Not reentrant: a LiveHost, VoiceSink or RuntimeEvents callback
//                    may read (status(), cps(), nowMs()) but not change anything.
//
// Slots, synth slots and tracks are 0-based here, 1-based on the wire. Positions are UTF-8 bytes
// in the body given to eval().
#pragma once
#include <stdint.h>

#include "mapping.h"
#include "profile.h"
#include "scheduler.h"
#include "tree.h"
#include "voices.h"

namespace tl {

// The patch in a synth slot. `name` as tc::patchToken makes it.
struct SynthState {
    bool loaded;
    char engine[24], patch[64], name[16];
    int voices;
};

// The project and the synths. At most VoicePool::kMaxSynths synth slots are used.
class LiveHost : public tc::TrackerHost {
public:
    // Every patch on the card; false = none at `i`. maxVoices: the most its engine allows.
    virtual int patchCount() const = 0;
    virtual bool patch(int i, const char*& engine, const char*& patch, int& maxVoices) const = 0;
    virtual const SynthState& synth(int slot) const = 0;  // 0 <= slot < synthSlots()
    // Returns at once; Runtime::loadDone() follows later from the main loop, not from inside this
    // call. Until then synth(slot) may say anything.
    virtual void startLoad(int slot, int patch, int voices) = 0;
    // Follow mode (`setcps`): sets the project's tempo, and returns the tempo in force.
    virtual float setTempo(float bpm) { return bpm; }
    virtual bool externalClock() const { return false; }  // the tempo isn't the device's to set
    // Off: the server answers nothing but `hello`.
    virtual bool liveOn() const { return true; }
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
    const char* code;  // nullptr = the load started; else "range", "check" or "busy"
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
    virtual void synthChanged(int slot, bool ok, const char* err) = 0;
    // `code`: protocol section 5. `slot`: the pattern slot; for "voices" the synth slot. `synth`: for "nopatch",
    // the synth slot without one; else -1.
    virtual void warn(const char* code, int slot, const char* msg, int synth) = 0;
    // One step that sounded. A sample that plays to its end has no known length: kPlayOutMs.
    virtual void lit(int slot, uint32_t hash, tc::SrcRange r, uint32_t atMs, uint32_t durMs) = 0;
};

// About 1 MB (1,005,480 bytes on a 64-bit host; see the assert below): too big for a device's fast
// memory. Most of it is read on the main loop only, but tick() works in sched_ and pool_ (12 KB)
// in every audio block, and those should be in fast memory; the entries and lit steps it reads once
// per note may be slow. They are members here, so a device that places the whole object in slow
// memory (placement new once that memory is up, then init()) pays for it in tick().
class Runtime {
public:
    static constexpr int kMaxBody = 4096;        // bytes eval() accepts
    static constexpr uint32_t kPlayOutMs = 125;

    // `hooks` keep the interrupt out (device: disable / enable IRQs; they are never nested).
    // tick() may run once this has returned. Synths the host has loaded already are used as they are.
    void init(LiveHost* host, VoiceSink* sink, RuntimeEvents* events, int tracks,
              const Profile& profile = kSimProfile, tc::SchedulerHooks hooks = tc::SchedulerHooks{nullptr, nullptr});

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
    void setSynthBudget(int notes);  // VoicePool::setSynthBudget; nothing if the profile has no budget
    // The project's track count changed. With direct tracks, the slots without a track stop at once,
    // with an error in their status.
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

    // Audio block: the first one, or with Profile::follow the second.
    void tick();
    void tick(const tc::Transport& t);
    // Main loop, every pass: queues notes, then delivers what happened. With a clock, no new query
    // starts after budgetUs: the rest waits for the next pass.
    void update(uint32_t (*clockUs)() = nullptr, uint32_t budgetUs = 0);
    // Main loop. Follow mode: the transport as the last tick() saw it, and cycles since the first bar
    // line, 0 while stopped. Else it always plays.
    bool playing() const { return !profile_.follow || sched_.transportPlaying(); }
    float cyclePos() const;
    bool follows() const { return profile_.follow; }  // the host gives the tempo
    bool loadsSynths() const { return profile_.loadSynths; }

private:
    static constexpr int kVersions = 8;  // per slot; TrackerMapper takes numbers below 8
    static constexpr int kStarts = 8;
    static constexpr int kQueryEvents = 256;
    static constexpr int kWarnings = 64;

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
        bool pending;           // else sent at sentMs, and kept for a second
        uint32_t sentMs;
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
        void commit(int slot, tc::Entry* e, int n) override;
        void restarted(int64_t at) override;
    };
    // Scheduler -> pool, without the notes of synths that can't play.
    struct Gate : tc::Voice {
        Runtime* r;
        uint16_t noteOn(int slot, const tc::Entry& e, uint32_t late) override;
        void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) override;
        void allOff() override;
    };
    // Pool -> the owner's sink, noting the dropped notes for update().
    struct Drops : VoiceSink {
        Runtime* r;
        int lastTarget;                                // of the last stop()
        volatile uint32_t tracks, voices, load;        // bits: pattern slots; synth slots for `voices`
        void start(const NoteStart& n) override;
        void stop(bool synth, int target, uint32_t id) override;
        void dropped(int slot, char reason) override;
    };
    struct Lock {
        tc::SchedulerHooks hooks;
        explicit Lock(const tc::SchedulerHooks& h) : hooks(h) { if (hooks.lock) hooks.lock(); }
        ~Lock() { if (hooks.unlock) hooks.unlock(); }
        Lock(const Lock&) = delete;
        Lock& operator=(const Lock&) = delete;
    };

    uint32_t blockMs(uint32_t block) const;
    int synths() const;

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
    VoiceSink* sink_ = nullptr;
    RuntimeEvents* events_ = nullptr;
    tc::SchedulerHooks hooks_{nullptr, nullptr};
    Profile profile_ = kSimProfile;
    int tracks_ = 0;
    int32_t settledBlocks_ = 0;  // a version whose last note was due longer ago has none left in the rings
    bool lit_ = false;
    uint32_t lastSerial_ = 0;

    tc::Scheduler sched_;
    VoicePool pool_;
    Names names_;
    Mapper mapper_;
    Gate gate_;
    Drops drops_;

    uint32_t loading_ = 0;                // bits: synth slots
    volatile uint32_t silentSynths_ = 0;  // loading or empty; read by tick()
    char loadName_[VoicePool::kMaxSynths][16] = {};
    int loadVoices_[VoicePool::kMaxSynths] = {};

    Slot slot_[tc::kSlots];
    Warning warn_[kWarnings];

    tc::Program live_, edit_;
    tc::SrcRange editRanges_[tc::kMaxNodes];
    tc::Event queryBuf_[kQueryEvents];
    tc::Entry entries_[tc::Scheduler::kStorageEntries];
    uint16_t litSrc_[tc::Scheduler::kLitSrcWords];
    tc::LitRecord litRing_[tc::kLitRing];
};
static_assert(sizeof(Runtime) <= 1024 * 1024, "keep the size in the comment above right");

}  // namespace tl
