// SPDX-License-Identifier: GPL-3.0-or-later
#include "voices.h"

namespace tl {

namespace {
constexpr int kNoteMask = 0xFF;
}

void VoicePool::init(int tracks, int synths, VoiceSink* sink, bool directTracks, int trackNotes) {
    sink_ = sink;
    tracks_ = clampTracks(tracks);
    direct_ = directTracks;
    trackNotes_ = trackNotes < 1 ? 1 : trackNotes > kTrackNotes ? kTrackNotes : trackNotes;
    synths_ = synths < 0 ? 0 : synths > kMaxSynths ? kMaxSynths : synths;
    budget_ = 0;
    seq_ = 0;
    for (Note& n : note_) {
        const uint8_t gen = n.gen;
        n = Note{};
        n.gen = gen;
    }
    for (Track& t : track_) t = Track{-1, -1, 0};
    for (int8_t& l : last_) l = -1;
    for (int s = 0; s < kMaxSynths; s++) {
        voices_[s] = kDefaultSynthVoices < kMaxPerTarget ? kDefaultSynthVoices : kMaxPerTarget;
        count_[s] = 0;
    }
}

void VoicePool::setTracks(int tracks) {
    tracks_ = clampTracks(tracks);
    for (int p = 0; p < kPlaces; p++) {
        if (!note_[p].active) continue;
        const bool gone = p < kTrackPlaces ? p / kTrackNotes >= tracks_ : direct_ && note_[p].slot >= tracks_;
        if (gone) stopNote(p);
    }
}

int VoicePool::sounding(int synth) const { return synth >= 0 && synth < synths_ ? count_[synth] : 0; }

void VoicePool::freeNote(int place) {
    note_[place].active = false;
    if (place < kTrackPlaces) {
        const int t = place / kTrackNotes;
        track_[t].lastUse = seq_++;
        if (oldestOnTrack(t) < 0) track_[t].owner = -1;
    } else {
        count_[(place - kTrackPlaces) / kMaxPerTarget]--;
    }
}

void VoicePool::stopNote(int place) {
    const uint32_t id = note_[place].id;
    const bool synth = place >= kTrackPlaces;
    const int target = synth ? (place - kTrackPlaces) / kMaxPerTarget : place / kTrackNotes;
    freeNote(place);
    sink_->stop(synth, target, id);
}

int VoicePool::oldestOnTrack(int t) const {
    int best = -1;
    for (int j = 0; j < kTrackNotes; j++) {
        const int p = trackPlace(t, j);
        if (note_[p].active && (best < 0 || note_[p].seq < note_[best].seq)) best = p;
    }
    return best;
}

int VoicePool::oldestOfSynth(int s) const {
    int best = -1;
    for (int j = 0; j < kMaxPerTarget; j++) {
        const int p = synthPlace(s, j);
        if (note_[p].active && (best < 0 || note_[p].seq < note_[best].seq)) best = p;
    }
    return best;
}

uint16_t VoicePool::begin(int place, int slot, const tc::Entry& e) {
    Note& n = note_[place];
    n.active = true;
    n.gen++;
    n.slot = (uint8_t)slot;
    n.chan = e.chan;
    n.note = e.note;
    n.id = nextId_++;
    if (nextId_ == 0) nextId_ = 1;
    n.seq = seq_++;
    const bool synth = place >= kTrackPlaces;
    const int target = synth ? (place - kTrackPlaces) / kMaxPerTarget : place / kTrackNotes;
    if (synth) {
        count_[target]++;
    } else {
        track_[target].owner = (int8_t)slot;
        track_[target].lastOwner = (int8_t)slot;
        track_[target].lastUse = n.seq;
        last_[slot] = (int8_t)target;
    }
    sink_->start(NoteStart{slot, synth, target, n.id, &e});
    return (uint16_t)(n.gen << 8 | (place + 1));
}

// With direct tracks, track N of pattern N. Else the pattern's own track; else the one it used last if free; else a free track, preferring one
// that no other pattern used last, then the one unused for longest; else -1.
int VoicePool::chooseTrack(int slot) const {
    if (direct_) return slot;
    for (int t = 0; t < tracks_; t++)
        if (track_[t].owner == slot) return t;
    const int prev = last_[slot];
    if (prev >= 0 && prev < tracks_ && track_[prev].owner < 0) return prev;
    int best = -1;
    for (int t = 0; t < tracks_; t++) {
        if (track_[t].owner >= 0) continue;
        if (best < 0) {
            best = t;
            continue;
        }
        const bool otherT = track_[t].lastOwner >= 0 && track_[t].lastOwner != slot;
        const bool otherB = track_[best].lastOwner >= 0 && track_[best].lastOwner != slot;
        if (otherT != otherB ? !otherT : track_[t].lastUse < track_[best].lastUse) best = t;
    }
    return best;
}

uint16_t VoicePool::startSample(int slot, const tc::Entry& e) {
    int t = chooseTrack(slot);
    if (t < 0) {  // every track is busy with another pattern: take the one with the oldest note
        for (int u = 0; u < tracks_; u++)
            if (t < 0 || note_[oldestOnTrack(u)].seq < note_[oldestOnTrack(t)].seq) t = u;
        const int loser = track_[t].owner;
        for (int j = 0; j < kTrackNotes; j++)
            if (note_[trackPlace(t, j)].active) stopNote(trackPlace(t, j));
        sink_->dropped(loser, 't');
    }
    // this start keeps at most voices - 1 others ringing, the oldest go first
    const int keep = (e.voices == 0 || e.voices > trackNotes_ ? trackNotes_ : e.voices) - 1;
    for (;;) {
        int ringing = 0;
        for (int j = 0; j < kTrackNotes; j++) ringing += note_[trackPlace(t, j)].active;
        if (ringing <= keep) break;
        stopNote(oldestOnTrack(t));
    }
    for (int j = 0; j < kTrackNotes; j++)
        if (!note_[trackPlace(t, j)].active) return begin(trackPlace(t, j), slot, e);
    return 0;  // not reached: at most kTrackNotes - 1 ring
}

// The synth with the most sounding (the new note counted) gives up its oldest.
void VoicePool::keepBudget(int starting) {
    while (budget_ > 0) {
        int total = starting >= 0, victim = -1, most = 0;
        for (int u = 0; u < synths_; u++) total += count_[u];
        if (total <= budget_) break;
        for (int u = 0; u < synths_; u++) {
            if (count_[u] == 0) continue;
            const int n = count_[u] + (u == starting);
            if (victim < 0 || n > most || (n == most && note_[oldestOfSynth(u)].seq < note_[oldestOfSynth(victim)].seq)) {
                victim = u;
                most = n;
            }
        }
        if (victim < 0) break;
        const int p = oldestOfSynth(victim);
        const int owner = note_[p].slot;
        stopNote(p);
        sink_->dropped(owner, 'l');
    }
}

void VoicePool::setSynthBudget(int notes) {
    budget_ = notes < 0 ? 0 : notes;
    keepBudget(-1);
}

uint16_t VoicePool::startSynth(int slot, const tc::Entry& e) {
    const int s = e.chan;
    // the slot's own voice count first
    while (count_[s] >= voices_[s]) {
        const int p = oldestOfSynth(s);
        const int owner = note_[p].slot;
        stopNote(p);
        sink_->dropped(owner, 'v');
    }
    keepBudget(s);  // then the device's load
    for (int j = 0; j < kMaxPerTarget; j++)
        if (!note_[synthPlace(s, j)].active) return begin(synthPlace(s, j), slot, e);
    return 0;  // not reached: count_ < voices_ <= kMaxPerTarget
}

uint16_t VoicePool::noteOn(int slot, const tc::Entry& e, uint32_t late) {
    (void)late;
    if (!sink_ || slot < 0 || slot >= tc::kSlots) return 0;
    if (direct_ && slot >= tracks_) return 0;
    if (e.kind == tc::EntryKind::Note) return tracks_ > 0 ? startSample(slot, e) : 0;
    if (e.kind == tc::EntryKind::Synth) return e.chan < synths_ ? startSynth(slot, e) : 0;
    return 0;
}

void VoicePool::noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) {
    (void)offset;
    const int place = (tag & kNoteMask) - 1;
    if (place < 0 || place >= kPlaces) return;
    const Note& n = note_[place];
    if (n.active && n.gen == tag >> 8 && n.slot == slot && n.chan == chan && n.note == note) stopNote(place);
}

void VoicePool::finished(uint32_t id) {
    if (id == 0) return;
    for (int p = 0; p < kPlaces; p++)
        if (note_[p].active && note_[p].id == id) {
            freeNote(p);
            return;
        }
}

void VoicePool::setSynthVoices(int synth, int voices) {
    if (synth < 0 || synth >= synths_) return;
    voices_[synth] = (uint8_t)(voices < 1 ? 1 : voices > kMaxPerTarget ? kMaxPerTarget : voices);
    while (count_[synth] > voices_[synth]) stopNote(oldestOfSynth(synth));
}

void VoicePool::silenceSynth(int synth) {
    if (synth < 0 || synth >= synths_) return;
    for (int j = 0; j < kMaxPerTarget; j++)
        if (note_[synthPlace(synth, j)].active) stopNote(synthPlace(synth, j));
}

void VoicePool::allOff() {
    for (int p = 0; p < kPlaces; p++)
        if (note_[p].active) stopNote(p);
}

}  // namespace tl
