// SPDX-License-Identifier: GPL-3.0-or-later
// Voice allocation: where each note the scheduler starts goes. A sample of pattern N goes to track N, a
// synth note to one voice of its synth slot; when there is no room, the oldest note gives way.
// Portable (host simulator and firmware): fixed arrays, no heap, no OS, every call does a small
// bounded amount of work.
#pragma once
#include <stdint.h>

#include "mysettings.h"
#include "scheduler.h"

namespace tl {

// What the pool tells its owner (the runtime: playerEngine and the synths on the device, a recorder
// in tests). `e` is only good during start(). Every start() ends with exactly one stop() or one
// VoicePool::finished(); a stop() comes before the start() that replaces it.
struct NoteStart {
    int slot;           // the pattern
    bool synth;
    int target;         // sample track, or synth slot
    uint32_t id;        // unique per start; given back to stop() and finished()
    const tc::Entry* e;
};

class VoiceSink {
public:
    virtual void start(const NoteStart& n) = 0;
    virtual void stop(bool synth, int target, uint32_t id) = 0;
};

constexpr int bitsFor(int n) { return n ? 1 + bitsFor(n >> 1) : 0; }  // that hold 0..n

class VoicePool : public tc::Voice {
public:
    static constexpr int kMaxTracks = tc::kSlots;  // of a project; pattern N plays on track N
    static constexpr int kSampleTracks = 8;        // CE's kSampleTracks (mtStructs.h): tracks above play synths only
    static constexpr int kMaxSynths = kMySynthCount;          // my-settings.h's
    static constexpr int kMaxPerTarget = kMyVoicesPerSynth;   // voices of one synth: my-settings.h's

    // Counts are clamped to my-settings.h's. Forgets every note without stopping it; tags from before
    // don't work afterwards. voicesPerSynth: the most a synth slot can have, 1..kMaxPerTarget.
    void init(int tracks, int synths, int voicesPerSynth, VoiceSink* sink);
    // The track count changed. The notes of patterns at or above it stop (not reported).
    void setTracks(int tracks);
    // Voices of a synth slot, 1..voicesPerSynth. The oldest notes above it are stopped (not reported).
    void setSynthVoices(int synth, int voices);
    int synthVoices(int synth) const { return synth >= 0 && synth < kMaxSynths ? voices_[synth] : 0; }
    int voicesPerSynth() const { return perSynth_; }
    // A silent synth gets no notes: its notes stop (not reported), and new ones are ignored.
    void setSilent(int synth, bool silent);
    int sounding(int synth) const;
    // Synth slots that cut a note off since the last call, as they had no voice left.
    void takeOutOfVoices(bool (&out)[kMaxSynths]);

    // A sample that played out by itself (dur 0): frees its place without stop(). Unknown or
    // already ended ids do nothing.
    void finished(uint32_t id);

    // tc::Voice. noteOn returns 0 if the note is ignored (a pattern without a track, a sample on a
    // track above kSampleTracks, a synth slot out of range or silent). A tag only
    // works for the note it was given for and its pattern.
    uint16_t noteOn(int slot, const tc::Entry& e, uint32_t late) override;
    void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) override;
    void allOff() override;

private:
    static constexpr int kPlaces = kSampleTracks + kMaxSynths * kMaxPerTarget;
    // A tag is place + 1 in its low bits and the place's gen in the rest.
    static constexpr int kPlaceBits = bitsFor(kPlaces);
    static_assert(kPlaceBits < 16, "a tag has 16 bits");
    static constexpr uint16_t kPlaceMask = (uint16_t)((1u << kPlaceBits) - 1);

    struct Note {
        bool active;
        uint8_t gen;      // bumped at every start in this place; as many bits of it as the tag has room for,
                          // which wrap, so noteOff checks chan and note too
        uint8_t slot;     // the pattern
        uint8_t chan, note;  // of its entry
        uint32_t id;
        uint64_t seq;     // when it started: smaller = older
    };

    static int synthPlace(int s, int j) { return kSampleTracks + s * kMaxPerTarget + j; }
    static int targetOf(int place) { return place < kSampleTracks ? place : (place - kSampleTracks) / kMaxPerTarget; }
    void stopNote(int place);                  // ends the note in `place` (no report); calls stop()
    void freeNote(int place);                  // ends it without stop(): bookkeeping only
    int oldestOfSynth(int s) const;
    uint16_t startSynth(int slot, const tc::Entry& e);
    uint16_t begin(int place, int slot, const tc::Entry& e);

    VoiceSink* sink_ = nullptr;
    int tracks_ = 0, synths_ = 0, perSynth_ = kMaxPerTarget;
    uint64_t seq_ = 0;
    uint32_t nextId_ = 1;
    volatile bool silent_[kMaxSynths] = {};       // read by noteOn()
    volatile bool outOfVoices_[kMaxSynths] = {};
    Note note_[kPlaces] = {};
    uint8_t voices_[kMaxSynths] = {};
    uint8_t count_[kMaxSynths] = {};
};

}  // namespace tl
