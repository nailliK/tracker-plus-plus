// SPDX-License-Identifier: GPL-3.0-or-later
#include "voices.h"

namespace tl {

namespace {
int clamp(int n, int lo, int hi) { return n < lo ? lo : n > hi ? hi : n; }
}  // namespace

void VoicePool::init(int tracks, int synths, int voicesPerSynth, VoiceSink* sink) {
    sink_ = sink;
    tracks_ = clamp(tracks, 0, kMaxTracks);
    synths_ = clamp(synths, 0, kMaxSynths);
    perSynth_ = clamp(voicesPerSynth, 1, kMaxPerTarget);
    seq_ = 0;
    for (int s = 0; s < kMaxSynths; s++) silent_[s] = outOfVoices_[s] = false;
    for (Note& n : note_) {
        const uint8_t gen = n.gen;
        n = Note{};
        n.gen = gen;
    }
    for (int s = 0; s < kMaxSynths; s++) {
        voices_[s] = (uint8_t)perSynth_;
        count_[s] = 0;
    }
}

void VoicePool::setTracks(int tracks) {
    tracks_ = clamp(tracks, 0, kMaxTracks);
    for (int p = 0; p < kPlaces; p++)
        if (note_[p].active && note_[p].slot >= tracks_) stopNote(p);
}

int VoicePool::sounding(int synth) const { return synth >= 0 && synth < synths_ ? count_[synth] : 0; }

void VoicePool::takeOutOfVoices(bool (&out)[kMaxSynths]) {
    for (int s = 0; s < kMaxSynths; s++) {
        out[s] = outOfVoices_[s];
        outOfVoices_[s] = false;
    }
}

void VoicePool::freeNote(int place) {
    note_[place].active = false;
    if (place >= kSampleTracks) count_[targetOf(place)]--;
}

void VoicePool::stopNote(int place) {
    const uint32_t id = note_[place].id;
    freeNote(place);
    sink_->stop(place >= kSampleTracks, targetOf(place), id);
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
    const bool synth = place >= kSampleTracks;
    if (synth) count_[targetOf(place)]++;
    sink_->start(NoteStart{slot, synth, targetOf(place), n.id, &e});
    return (uint16_t)(n.gen << kPlaceBits | (place + 1));
}

uint16_t VoicePool::startSynth(int slot, const tc::Entry& e) {
    const int s = e.chan;
    while (count_[s] >= voices_[s]) {  // the synth's oldest note gives way
        stopNote(oldestOfSynth(s));
        outOfVoices_[s] = true;
    }
    for (int j = 0; j < kMaxPerTarget; j++)
        if (!note_[synthPlace(s, j)].active) return begin(synthPlace(s, j), slot, e);
    return 0;  // not reached: count_ < voices_ <= kMaxPerTarget
}

uint16_t VoicePool::noteOn(int slot, const tc::Entry& e, uint32_t late) {
    (void)late;
    if (!sink_ || slot < 0 || slot >= tracks_) return 0;
    if (e.kind == tc::EntryKind::Note) {
        if (slot >= kSampleTracks) return 0;
        if (note_[slot].active) stopNote(slot);  // a track plays one sample at a time
        return begin(slot, slot, e);
    }
    if (e.kind == tc::EntryKind::Synth && e.chan < synths_ && !silent_[e.chan]) return startSynth(slot, e);
    return 0;
}

void VoicePool::noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) {
    (void)offset;
    const int place = (tag & kPlaceMask) - 1;
    if (place < 0 || place >= kPlaces) return;
    const Note& n = note_[place];
    if (n.active && (uint16_t)(n.gen << kPlaceBits) == (tag & ~kPlaceMask) && n.slot == slot && n.chan == chan && n.note == note) stopNote(place);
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
    voices_[synth] = (uint8_t)clamp(voices, 1, perSynth_);
    while (count_[synth] > voices_[synth]) stopNote(oldestOfSynth(synth));
}

void VoicePool::setSilent(int synth, bool silent) {
    if (synth < 0 || synth >= synths_) return;
    silent_[synth] = silent;
    if (!silent) return;
    for (int j = 0; j < kMaxPerTarget; j++)
        if (note_[synthPlace(synth, j)].active) stopNote(synthPlace(synth, j));
}

void VoicePool::allOff() {
    for (int p = 0; p < kPlaces; p++)
        if (note_[p].active) stopNote(p);
}

}  // namespace tl
