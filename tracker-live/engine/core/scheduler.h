// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Scheduler (plan step 4b, design docs/tidal_scheduler.md): queries each
// slot's pattern on the main loop a little ahead of time into per-slot
// single-producer / single-consumer rings; the audio interrupt (tick())
// only pops due entries and calls the voice interface.
//
// Portable, no heap. Two sides:
//   main loop: evaluate(), hush(), setCps(), update()   (the producer)
//   interrupt: tick()                                     (the consumer)
// Times on the main loop are samples (int64); entries carry a 32-bit block
// index (block = 128 samples) plus a sample offset inside the block.
//
// Follow mode (setFollow, tickFollow() instead of tick()): the host gives the
// position and the tempo. The main loop's times are then ticks of the host's
// sequencer since cycle 0 (kTicksPerCycle a cycle), so a tempo change moves
// nothing that is queued; only the interrupt turns ticks into samples.
#pragma once
#include <stdint.h>

#include "engine.h"
#include "qtime.h"
#include "tree.h"

namespace tc {

constexpr int kBlockSamples = 128;
// Upstream's (Tracker Cycles): notes are queued this far ahead, and a sample later than kLateS is left out.
constexpr float kLookaheadS = 0.25f, kLateS = 0.02f;
// A query has until its notes are due: the lookahead, from when it starts.
constexpr uint32_t kLookaheadUs = (uint32_t)(kLookaheadS * 1000000);
constexpr int kRingSize = 128;           // entries per slot (power of two)
constexpr int kMaxMods = 10;
constexpr int kMaxPendingOffs = 16;      // synth notes per slot (chords)
static_assert(kMaxChordNotes <= kMaxPendingOffs, "the largest chord has room");
// `voices` (Tracker Cycles' own control): notes one sample track lets ring, the new one included; upstream's 3.
constexpr int kMaxVoices = 3;
constexpr int kMaxSampleOffs = kMaxVoices;  // samples per slot, apart from those

// Note: a sample; Synth: a synth note. Any slot can hold both.
enum class EntryKind : uint8_t { Note, Synth };

// The Tracker's sequencer, CE's Sequencer (mtSequencer.h): kTicksInStep and kStepsPerBeat. A cycle is
// Tidal's four beats (bpm = cps * 240).
constexpr int32_t kTicksInStep = 576, kStepsPerBeat = 4, kBeatsPerCycle = 4;
constexpr int32_t kTicksPerCycle = kTicksInStep * kStepsPerBeat * kBeatsPerCycle;
struct Transport {
    bool playing;
    int64_t ticks;  // since the first bar line after Play; negative before it
    float bpm;      // the project's tempo; cps = bpm / 240. Up to 1: not known, the last one stays
    // With an external clock: the ticks of one of its pulses. `ticks` is then where the last pulse began,
    // and stands still until the next one. 0: the ticks run evenly.
    int32_t pulse = 0;
};

// One trigger, 48 bytes. The control mapping (step 4c, mapping.h) fills
// everything but the timing; the interrupt applies it as given.
struct Entry {
    uint32_t block;      // absolute block index of the onset (follow mode: its tick, while queued)
    uint32_t dur;        // samples until the noteOff (0 = none, plays out; follow mode: ticks, while queued)
    uint8_t offset;      // sample within the block (0..127)
    EntryKind kind;
    uint8_t chan;        // Note: instrument; Synth: synth slot, 0-based
    uint8_t note;
    uint8_t vel;         // Note: volume step 0..100, 255 = instrument's; Synth: velocity 0..127
    uint8_t nmods;
    uint8_t modId[kMaxMods];
    uint16_t modVal[kMaxMods];
    uint8_t voices;      // Note: samples the slot lets ring, this one included (1-3; `voices`, default 1)
    uint8_t pad[1];      // pad[0]: the scheduler's own: the version passed to evaluate()
                         // (while queueing, the entry's index before the sort)
    uint16_t whole;      // the scheduler's own: the event's whole in blocks (follow mode: ticks), at most 65535;
                         // what a note that plays out is lit for, as Tidal sends it as `delta`
};
static_assert(sizeof(Entry) == 48, "Entry must stay 48 bytes");

// Event -> entry (step 4c). Called on the main loop for every onset.
// `lenSamples` is the event's whole length in samples (for legato).
// Returns false to skip the event.
// String ids in `p` and the text behind them are only good during the call:
// evaluate() may give an id to another name. Keep a copy of the text.
class Mapper {
public:
    virtual bool map(const Program& p, int slot, const Event& e, float samplesPerCycle, float lenSamples,
                     Entry& out) = 0;
    // Optional (host backends that keep more per entry than 32 bytes):
    // begin() before each query attempt's map() calls, with the version (as
    // passed to evaluate()) of the pattern queried, also when that is the one
    // the slot went back to; commit() with the sorted entries just before they
    // are queued (may rewrite them, or take some out by moving the rest up).
    // Returns how many of them are queued.
    virtual void begin(int slot, uint8_t version) { (void)slot, (void)version; }
    virtual int commit(int slot, Entry* e, int n) { return (void)slot, (void)e, n; }
    // Follow mode, from update(): Stop, or a jump of the song, emptied the
    // rings; every pattern starts again at tick `at`.
    virtual void restarted(int64_t at) { (void)at; }
};

// What the interrupt drives (playerEngine / synths on the device, a recorder
// in tests). Called from tick() only.
class Voice {
public:
    // `late` = blocks after the scheduled block (note-start cap, jitter).
    // Returns a tag the scheduler hands back to this note's noteOff (the
    // device: which of the slot's players, and that player's note number,
    // so a noteOff for a stolen voice is ignored).
    // `e` is only good during the call. Its times are samples in follow mode too.
    virtual uint16_t noteOn(int slot, const Entry& e, uint32_t late) = 0;
    // `chan` = the noteOn entry's chan (instrument or synth slot)
    virtual void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) = 0;
    virtual void allOff() = 0;
};

// Single-producer / single-consumer ring of entries, in time order. The
// entries live in caller storage (SDRAM on the device); head / tail sit in
// the Scheduler object (internal RAM on the device: the interrupt reads
// them every block).
struct Ring {
    Entry* e;            // kRingSize entries
    volatile uint32_t head;  // written by the consumer
    volatile uint32_t tail;  // written by the producer
    uint32_t count() const { return tail - head; }
    uint32_t space() const { return kRingSize - count(); }
};

struct SchedulerStats {
    uint32_t dropped;     // entries too late when due (interrupt)
    uint32_t capped;      // note starts moved to a later block by the cap
    uint32_t skips;       // horizon skipped forward after a stall
    uint32_t queries;     // queries run
    uint32_t splits;      // windows halved (too many events / ring space)
    uint32_t superseded;  // samples: due starts skipped for a later due one
    uint32_t muted;       // due starts of muted slots (not played)
    uint32_t idleUpdates; // update() calls that returned at once (nothing due yet)
    // per slot, when update() gets a clock: time in query windows (query,
    // mapping, sort; retries included), windows queued, longest window
    uint32_t slotUs[kSlots];
    uint32_t slotWindows[kSlots];
    uint32_t slotUsMax[kSlots];
};

// Lit steps (editor highlighting on the device, TC_EVENT_SRC): when an entry
// plays, the interrupt records the live program's source steps of its event.
constexpr int kLitSrc = 4;     // steps kept per entry
constexpr int kLitRing = 256;  // records between two takeLit() calls
struct LitRecord {
    uint32_t block;   // onset block
    uint16_t durBlocks;    // the note's, or for one that plays out its event's whole: rounded up, at most 65535
    uint8_t slotAndCount;  // slot << 4 | src used
    uint8_t version;       // of the slot's text, as passed to evaluate()
    uint16_t src[kLitSrc];  // live program node ids
};
static_assert(sizeof(LitRecord) == 16, "LitRecord must stay 16 bytes");
static_assert(kLitSrc == kMaxSrc, "an entry keeps every source step of its event");

// What a slot plays now and from its next switch on, by the versions passed
// to evaluate(). It goes by what update() queues: up to the lookahead before
// it is heard. A queued silence is not `queued`.
struct SlotVersions {
    bool playing, queued;
    uint8_t playingVersion, queuedVersion;  // 0 unless playing / queued
};

// Interrupt hooks (device: disable / enable IRQs; host: none).
struct SchedulerHooks {
    void (*lock)();
    void (*unlock)();
    // The host's clock in microseconds (wrapping): a query ends kLookaheadUs after it started (setQueryDeadline).
    // nullptr: it has no end.
    uint32_t (*clockUs)() = nullptr;
};

class Scheduler {
public:
    using Hooks = SchedulerHooks;
    // Entries of caller storage init() needs: the rings + a sort buffer.
    static constexpr int kStorageEntries = (kSlots + 1) * kRingSize;
    // No constructor work: placement-new it at run time (SDRAM is not
    // ready for static constructors on the device), then call init().
    // `live` is the scheduler's own program (evaluate copies blocks into
    // it); `buf` / `cap` the query output buffer; `storage` holds
    // kStorageEntries entries (main loop + interrupt, may be slow memory).
    // The object itself (~7 KB) holds what the interrupt reads every block.
    void init(Program* live, Event* buf, int cap, Mapper* mapper, Entry* storage,
              Hooks hooks = Hooks{nullptr, nullptr});

    // Sample rate as an exact fraction (MK66: 750000/17 = 44117.647 Hz).
    void setSampleRate(int64_t num, int64_t den);
    void setLookahead(uint32_t samples) {
        lookahead_ = samples;
        idleValid_ = false;
    }
    void setLateLimit(uint32_t blocks) { lateBlocks_ = blocks; }
    // At most n sample starts per block over all slots; the rest wait for the
    // next block, and are dropped past the late limit. Synth notes don't
    // count. One behind a waiting sample of its own slot waits with it and
    // starts late, but the cap never drops it: only a synth note queued too
    // late (update() stalled) is dropped.
    void setNoteStartCap(int n) { cap_ = n; }
    // A slot plays at most n samples at a time (the device: n players
    // per track, docs/tidal_voices.md), and a start keeps at most its
    // Entry::voices - 1 others ringing (0 = n). Starts due in the same
    // block that a later one would cut at once are skipped (counted in
    // `superseded`, not by the cap): with voices 1 only the last plays.
    // n = 1: one note at a time, and a new note also cancels the slot's
    // pending noteOffs (as does n = 0, the default: no skipping). n >= 2:
    // noteOffs stay pending, each goes back with its noteOn's tag.
    // All of this is about samples only: synth notes in the same slot are
    // never skipped or cut here, and don't cut samples. n is at most
    // kMaxSampleOffs, or samples still playing can get their noteOff early.
    void setSlotPlayers(int n) { players_ = n; }
    // The host gives the transport from now on: right after init() and
    // setSampleRate(), before the first update().
    void setFollow();
    // Mute (Tidal's mute / solo, editor v2 Play + pad): a muted slot keeps
    // being queried and keeps its timing, but its notes don't play.
    void setMuted(int slot, bool on) {
        const uint16_t b = (uint16_t)(1u << slot);
        muted_ = (uint16_t)(on ? (muted_ | b) : (muted_ & ~b));
    }
    bool muted(int slot) const { return (muted_ >> slot) & 1; }
    void unmuteAll() { muted_ = 0; }
    void setMonoSlots(bool on) { players_ = on ? 1 : 0; }
    // Lit steps (optional; caller storage, may be slow memory): `src` holds
    // kLitSrcWords, `ring` kLitRing records. Without it nothing is kept.
    static constexpr int kLitSrcWords = (kSlots + 1) * kRingSize * kLitSrc;
    void setLitStorage(uint16_t* src, LitRecord* ring) {
        litSrc_ = src;
        litRing_ = ring;
        litHead_ = 0;
        litTail_ = 0;
    }
    // Main loop: the records since the last call, oldest first (if more than
    // kLitRing came, the oldest are gone). Returns how many were written.
    int takeLit(LitRecord* out, int cap);

    // ---- main loop ----------------------------------------------------------
    // Evaluate block `slot` of `edit` (a checked program): copies its tree
    // into the live program, switching at the time its launch mode gives.
    // False (and `err`) if the live program is full: the slot plays on as if
    // nothing had been evaluated. `liveRoot` (optional)
    // gets the copy's root in the live program (0 for an empty block): the
    // copy has the same shape, so a backend can map its node ids (e.g. the
    // events' source steps) back to `edit`. `version` (the caller's small
    // number for this text) comes back in the LitRecords of its notes.
    // The pattern it replaces is kept (if any of it was queued): when the new
    // one fails in a query, the old one goes on from that window, in its own
    // cycles. That works once; a slot with nothing to go back to stops.
    bool evaluate(const Program& edit, int slot, Error& err, uint16_t* liveRoot = nullptr, uint8_t version = 0);
    // After silence (or evaluating an empty block) and hush nothing from
    // before comes back, whatever fails later.
    void silence(int slot);           // `dN silence`, switching like evaluate
    // This slot stops now, and forgets its patterns; no note of it starts after
    // this. Its sounding notes get no noteOff: the caller ends them.
    void stop(int slot);
    void hush();                      // stop everything now; no note from before it starts after it
    // Cycles per second (exact). Takes effect at the window boundary after
    // everything already queued (<= lookahead + one window from now).
    void setCps(Q cps);
    Q cps() const { return pendingCps_ ? nextCps_ : cur_.cps; }
    // Fill the rings. `clockUs` / `budgetUs` time-box the work (nullptr =
    // until every slot is queued `lookahead` ahead). Returns queries run.
    // Cheap to call every main-loop pass: after a call that ran out of work
    // it returns at once until the first block at which a slot needs a
    // query (or a cps change takes effect); evaluate / silence / hush /
    // setCps end that early.
    int update(uint32_t (*clockUs)() = nullptr, uint32_t budgetUs = 0);

    // Slot state for the UI.
    bool playing(int slot) const { return slot_[slot].expr || slot_[slot].next; }
    // The slot's last failure while playing, until the next evaluate() or
    // silence(); the slot may play its old pattern again, or a queued one.
    // `err.node` is a node of the live program, in the copy made for
    // errorVersion(slot) (its root if the error has no place). That copy is
    // freed and its ids get reused: to find the source, pair the nodes of
    // `edit` with those under `liveRoot` right after evaluate() (same shape)
    // and look `err.node` up in the pairs kept for that version.
    const Error* error(int slot) const { return slot_[slot].failed ? &slot_[slot].err : nullptr; }
    uint8_t errorVersion(int slot) const { return slot_[slot].errVersion; }  // while error(slot)
    SlotVersions versions(int slot) const;
    // Is the version playing, queued or kept to go back to? Notes of a version
    // that failed can still be in the ring for up to the lookahead, so prefer
    // the version unused for longest.
    bool usesVersion(int slot, uint8_t version) const;
    Q horizon(int slot) const { return slot_[slot].h; }
    const SchedulerStats& stats() const { return stats_; }
    void resetStats();  // main loop; the interrupt's counters may lose a tick

    // Follow mode: as the last tickFollow() saw them.
    bool transportPlaying() const { return tick_ != kStopped; }
    int64_t tick() const {
        const int64_t t = tickNow();
        return t != kStopped ? t : 0;
    }
    float followCps() const { return followCps_; }
    // Main loop: the host has just changed its tempo. The next tickFollow() brings it too.
    void expectTempo(float bpm) { followCps_ = bpm / 240.0f; }
    // Is a note of this version still queued? (Notes of a version nothing uses can be.)
    bool queued(int slot, uint8_t version) const;
    // The main loop's clock: samples since the start (follow mode: ticks; just before 0 while stopped).
    int64_t now() const {
        if (!follow_) return (int64_t)block_ * kBlockSamples;
        const int64_t t = tickNow();
        return t != kStopped ? t : -1;
    }
    float unitsPerSecond() const { return follow_ ? followCps_ * (float)kTicksPerCycle : (float)fsNum_ / (float)fsDen_; }

    // Time conversion (main loop; samples are ticks in follow mode). Cycle -> absolute sample (floor).
    int64_t sampleAt(Q cycle) const;
    // Sample -> cycle, rounded down to 1/kNowGrid of a cycle.
    Q cycleAt(int64_t sample) const;
    static constexpr int kNowGrid = 4096;
    Q window() const;  // current query window W (cycles)
    // Cycle the latest cps change takes effect at (0 if none yet).
    Q anchorCycle() const { return cur_.c0; }

    // ---- interrupt -----------------------------------------------------------
    // Called once per audio block: plays due entries, then advances the
    // block clock.
    void tick(Voice& v);
    // The same in follow mode. Its own position runs evenly with the tempo and
    // is set by the host's at every bar line only, so swing doesn't move notes. With an external clock it
    // is set at every pulse, and waits for the next one.
    void tickFollow(Voice& v, const Transport& t);
    uint32_t block() const { return block_; }

private:
    struct Anchor {
        Q c0;          // cycle
        int64_t s0;    // sample (integer part) at c0
        float s0f;     // fractional sample at c0, [0, 1)
        Q cps;
        int64_t num;   // samples per cycle = num / den
        int64_t den;
    };
    struct Slot {
        uint16_t expr;     // live program root playing now (0 = none)
        uint16_t next;     // pending root from `at` on (0 = silence)
        uint8_t version;      // of `expr`
        uint8_t nextVersion;  // of `next`
        uint16_t fallback;    // root to go back to when `expr` fails (0 = none)
        uint8_t fallbackVersion;
        uint8_t errVersion;   // of the pattern `err` is about
        bool playedOk;     // a window of `expr` was queued: it may become the fallback
        bool heard;        // some of `expr` was heard before a Stop or a jump
        bool silenced;     // silence() since `expr` started: it may not
        bool pending;      // a switch at `at` is pending
        Q at;              // switch cycle
        Q h;               // horizon: everything before h is queued
        Q trig;            // the cycle `expr` took effect at (qtrigger / trigger)
        Q fallbackTrig;    // of `fallback`
        bool failed;
        Error err;
    };
    struct Off {
        uint32_t block;
        uint8_t offset;
        uint8_t note;
        uint8_t chan;
        bool active;
        uint16_t tag;  // what the noteOn returned
    };

    // The time of one audio block, for play().
    struct Now {
        uint32_t block;
        int64_t tick;       // follow mode: the position at its start
        float frac, step;   // of `tick`; ticks in a block at this tempo
        float span;         // ticks that this block plays: `step`, but with an external clock other ones
    };
    static constexpr int64_t kStopped = INT64_MIN;
    // Main loop: a 64-bit value the interrupt writes, as one. It is two words, which the interrupt can write
    // between; the interrupt itself runs to its end, so two reads that agree are one value.
    static int64_t readWhole(const volatile int64_t& v) {
        int64_t a, b;
        do a = v, b = v;
        while (a != b);
        return a;
    }
    int64_t tickNow() const { return readWhole(tick_); }

    void play(Voice& v, const Now& n);
    int32_t lateBy(const Now& n, uint32_t at) const;
    static uint8_t offsetIn(const Now& n, uint32_t tick);
    int64_t entryTime(const Entry& e) const;
    void restart();
    uint32_t lookahead() const;
    int64_t lateLimit() const;
    Anchor makeAnchor(Q c0, int64_t s0, float s0f, Q cps) const;
    const Anchor& anchorFor(Q cycle) const;
    int64_t sampleAtAnchor(const Anchor& a, Q cycle, float* frac) const;
    Q nowCycle() const;
    void retireAnchor();
    void truncate(int slot, int64_t fromSample);
    void switchTo(int slot, uint16_t root, uint8_t version, Q at);
    void startNext(int slot);
    void freeRoot(uint16_t& root);
    uint16_t copyBlock(const Program& edit, uint16_t root);
    int query(const Program& p, uint16_t expr, Q trig, Arc arc, Error& err);
    bool halveWindow(Q s, Q& e) const;
    bool queryWindow(int slot, Q s, Q e);
    void fail(int slot, const Error& err);
    void clearSlot(int slot, Q now);
    void setIdle();

    Program* live_;
    Event* buf_;
    int bufCap_;
    Mapper* mapper_;
    Hooks hooks_;
    int64_t fsNum_, fsDen_;
    uint32_t lookahead_;
    uint32_t lateBlocks_;
    int cap_;
    int players_;
    volatile uint16_t muted_;  // slot bits; written on the main loop, read by tick()
    bool idleValid_;       // update() may return at once before idleUntil_
    int64_t idleUntil_;    // block (follow mode: tick)

    Anchor cur_;           // valid from cur_.c0 on
    Anchor prev_;          // valid before cur_.c0 while hasPrev_
    bool hasPrev_;
    bool pendingCps_;      // a cps request waiting for prev_ to retire
    Q nextCps_;

    Slot slot_[kSlots];
    Entry* tmp_;           // kRingSize entries of the caller's storage
    SchedulerStats stats_;

    // interrupt side
    Ring ring_[kSlots];
    volatile uint32_t block_;
    bool follow_;
    float frac_;                  // of tick_
    int64_t bar_, host_;          // the host's last position, and the tick its bar starts at
    float stepPerBpm_;            // ticks a block at 1 bpm
    volatile int64_t tick_;       // follow mode: the position, kStopped while stopped
    volatile float followCps_;
    volatile int64_t startTick_;  // where the patterns start in this epoch: a multiple of kTicksPerCycle
    volatile int64_t endTick_;    // the position that the last epoch ended at
    volatile uint32_t epoch_;     // counts Stops and jumps (interrupt)
    volatile uint32_t ready_;     // the epoch the rings are for (main loop): no other one plays them
    volatile uint32_t hushReq_;   // incremented by hush()
    uint32_t hushSeen_;
    uint8_t rr_;                  // round-robin start among the slots
    Off off_[kSlots][kMaxPendingOffs + kMaxSampleOffs];  // synth notes, then samples (oldest first)
    uint8_t nOff_[kSlots];        // active entries per off_ row
    uint32_t capTail_[kSlots];    // ring tail when the cap last held the slot back: what is before
                                  // it was queued in time (truncate() lowers it with the tail)

    // lit steps (setLitStorage)
    uint16_t* litSrc_;            // per slot ring position, then the sort buffer's row
    LitRecord* litRing_;
    volatile uint32_t litHead_;   // written by the main loop
    volatile uint32_t litTail_;   // written by the interrupt
};

}  // namespace tc
