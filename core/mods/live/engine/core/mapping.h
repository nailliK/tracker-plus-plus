// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Tidal controls -> Tracker note entries (plan step 4c, design
// docs/tidal_control_mapping.md). Runs on the main loop as the scheduler's
// Mapper: resolves `s` to an instrument or a synth, `n` to a slice or pitch, and
// converts every control to Tracker units, so the interrupt only copies
// values. Portable (host-tested); the device describes its instruments and
// synths through TrackerHost. Any slot plays samples, synths or a mix; there
// is no MIDI output.
#pragma once
#include <stdint.h>

#include "scheduler.h"

namespace tc {

// Per-note overrides carried in Entry::modId / modVal.
enum class TMod : uint8_t {
    None = 0,
    Slice,      // slice index (Slice / Beat Slice instruments)
    FineTune,   // cents, int16 (-50..50 from fractional pitch)
    CutoffLP,   // filter on, low-pass; value 0..65535 = the filter's cutoff 0..1
    CutoffHP,   // high-pass
    CutoffBP,   // band-pass
    Pan,        // 0..100 (50 = centre)
    Begin,      // start point 0..65535 of the sample
    End,        // end point 0..65535
    Reverse,    // 1 = play backwards (speed < 0)
    Resonance,  // 0..65535 = 0..1 of the Tracker's resonance range
    Release,    // amp envelope release, ms
    Attack,     // amp envelope attack, ms
    Overdrive,  // 0..100
    BitDepth,   // 4..16
    Reverb,     // send 0..100
    Delay,      // send 0..100
    Cc,         // unused, as are Bend, Program and Touch (upstream: MIDI);
    Bend,       // they stay so that the numbers match upstream's
    // batch 3 (2026-11-12)
    RevSize,    // global reverb size 0..65535 = 0..1 (the Tracker has one reverb: the last event's wins)
    DelayTime,  // global delay time, ms
    DelayFb,    // global delay feedback 0..99 %
    Program,
    Touch,
    // synths: 0..65535 = 0..1
    Macro1,
    Macro2,
    Macro3,
    Macro4,
    Macro5,
    Macro6,
    Count
};

// `voices` (Tracker Cycles' own control): notes one sample track lets ring,
// the new one included; the device has 3 players per track.
constexpr int kMaxVoices = 3;

enum class InstrKind : uint8_t { OneShot, Loop, Slice, Granular, Wavetable };

struct InstrumentInfo {
    bool active;
    InstrKind kind;
    uint8_t slices;   // Slice kinds: number of slices
    const char* name; // file name, e.g. "BD 01.wav" (matched without extension)
};

// What the mapper needs to know about the project (device: mtProject) and
// the synths.
class TrackerHost {
public:
    virtual int instrumentCount() const = 0;
    virtual InstrumentInfo instrument(int i) const = 0;
    // Volume step 0..100 that plays `ratio` x the amplitude of instrument
    // i's own volume (ratio 1 = the instrument's volume).
    virtual uint8_t volumeStep(int i, float ratio) const = 0;
    // Synth slots, 0-based (a pattern's `syn1` is slot 0), and the sound name
    // (patchToken) of the patch in one; nullptr = empty. Read for every note.
    virtual int synthSlots() const { return 0; }
    virtual const char* synthName(int slot) const {
        (void)slot;
        return nullptr;
    }
    // An `s` name nothing else matches: an instrument to use instead,
    // or -1 to skip the event (default). Test builds use it for aliases.
    virtual int fallbackInstrument(const char* name) const {
        (void)name;
        return -1;
    }
};

// Counters per slot, for the UI (the editor shows them as slot warnings).
struct MapWarnings {
    uint32_t unknownName;   // events skipped: no instrument or synth for `s`
    uint32_t noSound;       // events skipped: no `s`
    uint32_t droppedMods;   // more than kMaxMods overrides: lowest priority dropped
    uint32_t filterClash;   // more than one of cutoff / hcutoff / bandf
    char lastUnknown[24];   // the last unknown `s` name
    uint32_t ignored;       // controls without effect on the sound that played: per note and control
    char lastIgnored[16];   // the last one's name
    uint32_t clash;         // names of both an instrument (played) and a loaded patch: once per name
    char lastClash[16];     // the last one
};

// The synth slots the patch names of a block stood for when it was evaluated.
struct SoundBindings {
    struct {
        char name[16];  // as patchToken makes it
        int8_t synth;   // slot, 0-based
    } item[16];
    int count;
};

// ---- Tracker mode (design section 5) ------------------------------------------
// Can the device play library entry `libId` (a function or control)?
// nullptr if yes, else why not, e.g. "isn't available on the Tracker".
// Host-only functions, controls the Tracker doesn't map, and MIDI controls
// are refused; unknown controls are refused by default. A control that only
// works on the other kind of sound is fine here: map() counts it as ignored.
const char* trackerLibIssue(int libId);
// First issue in block `slot` of `p`: false with err.msg ("tracker mode:
// 'chop' isn't available on the Tracker") and err.node.
// globalFx false: the controls of the one reverb and delay (size, delaytime,
// delayfeedback) are refused too.
bool trackerCheck(const Program& p, int slot, Error& err, bool globalFx = true);

// The `s` name of a sample file: the name without its extension, lower
// case, characters other than letters, digits and - _ . as _ ("BD 01" -> "bd_01")
// as '_', at most 15 characters (the code tree's word limit). The pads
// enter these names and the mapper matches `s` against them.
int sampleToken(const char* file, char* out, int cap);
// The same for a synth patch, which is no file: only a ".patch" ending goes
// ("Lead v1.5" -> "lead_v1.5").
int patchToken(const char* patch, char* out, int cap);
// The N of `synN` (no leading zero; a large number comes out as some large
// number), or 0 for any other name.
int synthNumber(const char* name);

class TrackerMapper : public Mapper {
public:
    void init(const TrackerHost* host, float sampleRate);
    // Units of `lenSamples` a second, for lengths in seconds (follow mode: ticks).
    void setRate(float perSecond) { fs_ = perSecond; }
    // Call when the project's instruments change (load, rename, ...).
    void instrumentsChanged();
    // The bindings of `slot`'s text `version` (below 8), for the notes mapped
    // after begin(slot, version); nullptr = none. Kept, not copied: `b` must
    // stay valid and unchanged until it is replaced here or init() is called.
    void setBindings(int slot, uint8_t version, const SoundBindings* b);
    void begin(int slot, uint8_t version) override;
    // An `s` name is, in this order: a bound name, `synN` (synth slot N from 1;
    // unknown if there is no such slot or it is empty), an instrument, a loaded
    // patch, or what fallbackInstrument() gives.
    bool map(const Program& p, int slot, const Event& e, float samplesPerCycle, float lenSamples,
             Entry& out) override;
    const MapWarnings& warnings(int slot) const { return warn_[slot]; }
    void resetWarnings();

    // Conversions (exposed for tests).
    static uint16_t cutoffValue(float hz);  // Hz -> the Tracker filter's 0..1 as 0..65535
    int findInstrument(const char* name);   // -1 if none (fallbackInstrument() isn't asked)

private:
    struct Sound {
        bool synth;
        int index;  // instrument or synth slot, -1 = unknown
    };
    // Instrument lookups, -1 (none) included. Synths aren't cached.
    struct CacheSlot {
        char name[24];
        int8_t instr;    // -2 = empty
        uint32_t used;   // cacheClock_ at the last use
    };
    static constexpr int kCache = 64;
    static constexpr int kCacheProbe = 8;  // places a name can be in; the one unused for longest goes
    static constexpr int kVersions = 8;
    // Clashing names already counted; a full list forgets the oldest, so more
    // than this many at once would be counted again.
    static constexpr int kClashes = 32;
    struct Clash {
        char name[16];
        uint16_t slots;  // bit per pattern slot that counted it
    };

    int boundSynth(int slot, const char* name) const;
    int loadedSynth(const char* name) const;
    Sound findSound(int slot, const char* name);
    void countClash(int slot, const char* name);

    const TrackerHost* host_ = nullptr;
    float fs_ = 44100.0f;
    CacheSlot cache_[kCache] = {};
    uint32_t cacheClock_ = 0;
    MapWarnings warn_[kSlots] = {};
    Clash clashes_[kClashes] = {};
    int nextClash_ = 0;
    const SoundBindings* bindings_[kSlots][kVersions] = {};
    uint8_t version_ = 0;  // from begin()
    // controls (bit = key) that do something on one kind of sound only
    uint64_t sampleOnly_ = 0, synthOnly_ = 0;
    // control keys (engine.h controlKey), resolved once
    // (all initialised: a static TrackerMapper is constant-initialised, no
    // static constructor; CLAUDE.md SDRAM gotcha)
    int kS_ = -1, kN_ = -1, kNote_ = -1, kSpeed_ = -1, kGain_ = -1, kAmp_ = -1, kVelocity_ = -1, kPan_ = -1,
        kCutoff_ = -1, kHcutoff_ = -1, kBandf_ = -1, kRes_ = -1, kHres_ = -1, kShape_ = -1, kDistort_ = -1,
        kCrush_ = -1, kRoom_ = -1, kDelay_ = -1, kBegin_ = -1, kEnd_ = -1, kAttack_ = -1, kRelease_ = -1,
        kLegato_ = -1, kSustain_ = -1, kVoices_ = -1, kSize_ = -1, kDelayTime_ = -1, kDelayFb_ = -1, kDjf_ = -1,
        kMacro1_ = -1;  // macro2..6 follow it
};

}  // namespace tc
