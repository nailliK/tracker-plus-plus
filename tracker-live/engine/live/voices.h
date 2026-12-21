// SPDX-License-Identifier: GPL-3.0-or-later
// Voice allocation: where each note the scheduler starts goes. A sample goes to a sample track, a
// synth note to one voice of its synth slot; when there is no room, the oldest note gives way.
// Portable (host simulator and firmware): fixed arrays, no heap, no OS, every call does a small
// bounded amount of work. Rules: docs/superpowers/specs/2026-12-18-tracker-live-editor-design.md,
// "Samples and synths in patterns".
#pragma once
#include <stdint.h>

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
    virtual void dropped(int slot, char reason) = 0;  // 't' track taken, 'v' synth voices, 'l' load
};

class VoicePool : public tc::Voice {
public:
    static constexpr int kMaxTracks = 16, kMaxSynths = 16, kMaxPerTarget = 8;
    static constexpr int kTrackNotes = 3;   // samples of one pattern that ring on a track
    static constexpr int kDefaultSynthVoices = 4;

    // Counts are clamped to the maximums. Forgets every note without stopping it; tags from before
    // don't work afterwards. directTracks: a sample of pattern s plays on track s and nowhere else, and
    // patterns at or above the track count don't play. trackNotes: samples that ring on a track.
    void init(int tracks, int synths, VoiceSink* sink, bool directTracks = false, int trackNotes = kTrackNotes);
    // The track count changed. Notes on tracks that are gone stop (not reported); with directTracks
    // the synth notes of their patterns too.
    void setTracks(int tracks);
    // Voices of a synth slot, 1..kMaxPerTarget. The oldest notes above it are stopped (not reported).
    void setSynthVoices(int synth, int voices);
    int synthVoices(int synth) const { return synth >= 0 && synth < kMaxSynths ? voices_[synth] : 0; }
    // Synth notes sounding at once over all synths; the device's load limit. 0 = none. Notes above
    // a new limit stop at once, as when a note starts (reported, 'l').
    void setSynthBudget(int notes);
    void silenceSynth(int synth);   // stops its notes (not reported)
    int sounding(int synth) const;

    // A sample that played out by itself (dur 0): frees its place without stop(). Unknown or
    // already ended ids do nothing.
    void finished(uint32_t id);

    // tc::Voice. noteOn returns 0 if the note is ignored (no tracks or synths, a synth slot out of
    // range, a pattern out of range, a control entry). A tag only works for the note it was given
    // for and its pattern.
    uint16_t noteOn(int slot, const tc::Entry& e, uint32_t late) override;
    void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) override;
    void allOff() override;

private:
    static constexpr int kTrackPlaces = kMaxTracks * kTrackNotes;
    static constexpr int kPlaces = kTrackPlaces + kMaxSynths * kMaxPerTarget;  // < 256: the tag holds place + 1

    struct Note {
        bool active;
        uint8_t gen;      // bumped at every start in this place; wraps, so noteOff checks chan and note too
        uint8_t slot;     // the pattern
        uint8_t chan, note;  // of its entry
        uint32_t id;
        uint64_t seq;     // when it started: smaller = older
    };
    struct Track {
        int8_t owner;     // pattern with notes here, -1 = free
        int8_t lastOwner; // pattern that used it last, -1 = never
        uint64_t lastUse; // seq_ when a note last started or ended here
    };

    static int clampTracks(int n) { return n < 0 ? 0 : n > kMaxTracks ? kMaxTracks : n; }
    static int trackPlace(int t, int j) { return t * kTrackNotes + j; }
    static int synthPlace(int s, int j) { return kTrackPlaces + s * kMaxPerTarget + j; }
    void stopNote(int place);                  // ends the note in `place` (no report); calls stop()
    void freeNote(int place);                  // ends it without stop(): bookkeeping only
    int oldestOnTrack(int t) const;            // place of its oldest ringing note, -1 = none
    int oldestOfSynth(int s) const;
    void keepBudget(int starting);             // drops notes until there is room; starting: synth of the new note, -1 = none
    int chooseTrack(int slot) const;
    uint16_t startSample(int slot, const tc::Entry& e);
    uint16_t startSynth(int slot, const tc::Entry& e);
    uint16_t begin(int place, int slot, const tc::Entry& e);

    VoiceSink* sink_ = nullptr;
    int tracks_ = 0, synths_ = 0, budget_ = 0;
    int trackNotes_ = kTrackNotes;
    bool direct_ = false;
    uint64_t seq_ = 0;
    uint32_t nextId_ = 1;
    Note note_[kPlaces] = {};
    Track track_[kMaxTracks] = {};
    int8_t last_[tc::kSlots] = {};          // track each pattern used last, -1 = none
    uint8_t voices_[kMaxSynths] = {};
    uint8_t count_[kMaxSynths] = {};
};

}  // namespace tl
