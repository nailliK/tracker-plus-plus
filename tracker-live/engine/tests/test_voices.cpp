// SPDX-License-Identifier: GPL-3.0-or-later
// Voice allocation (engine/live/voices.h): one sample a track, synth voices, silent synths, stale noteOffs.
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "voices.h"

using namespace tc;

namespace {

// The synth slots that ran out of voices since the last call.
std::vector<int> outOfVoices(tl::VoicePool& p) {
    bool cut[tl::VoicePool::kMaxSynths];
    p.takeOutOfVoices(cut);
    std::vector<int> v;
    for (int s = 0; s < tl::VoicePool::kMaxSynths; s++)
        if (cut[s]) v.push_back(s);
    return v;
}

int *gPassP, *gFailP;

#define VEXPECT(cond, ...)                              \
    do {                                                \
        if (cond) {                                     \
            (*gPassP)++;                                \
        } else {                                        \
            (*gFailP)++;                                \
            printf("FAIL %s:%d: ", __FILE__, __LINE__); \
            printf(__VA_ARGS__);                        \
            printf("\n");                               \
        }                                               \
    } while (0)

// Records everything, and keeps the set of notes that started and haven't ended.
struct Rec : tl::VoiceSink {
    struct Live {
        int slot;
        bool synth;
        int target;
    };
    std::map<uint32_t, Live> live;
    std::vector<std::string> log;   // "s<id>" start, "x<id>" stop
    std::vector<uint32_t> ids;      // ids in start order
    int starts = 0, stops = 0, bad = 0;

    void start(const tl::NoteStart& n) override {
        starts++;
        if (live.count(n.id) || !n.e) bad++;
        live[n.id] = {n.slot, n.synth, n.target};
        ids.push_back(n.id);
        log.push_back("s" + std::to_string(n.id));
    }
    void stop(bool synth, int target, uint32_t id) override {
        stops++;
        auto it = live.find(id);
        if (it == live.end() || it->second.synth != synth || it->second.target != target) bad++;
        else live.erase(it);
        log.push_back("x" + std::to_string(id));
    }
    bool alive(uint32_t id) const { return live.count(id) != 0; }
    int onTarget(bool synth, int target) const {
        int n = 0;
        for (auto& kv : live) n += kv.second.synth == synth && kv.second.target == target;
        return n;
    }
    int targetOf(uint32_t id) const { return live.at(id).target; }
};

Entry sample(uint32_t dur = 1000) {
    Entry e;
    memset(&e, 0, sizeof e);
    e.kind = EntryKind::Note;
    e.dur = dur;
    return e;
}
Entry synth(int slot, uint32_t dur = 1000) {
    Entry e;
    memset(&e, 0, sizeof e);
    e.kind = EntryKind::Synth;
    e.chan = (uint8_t)slot;
    e.dur = dur;
    return e;
}

struct Fix {
    Rec rec;
    tl::VoicePool pool;
    Fix(int tracks, int synths, int perSynth = 4) { pool.init(tracks, synths, perSynth, &rec); }
    // Plays a note of pattern `slot`; returns its tag. The id is rec.ids.back() if it started.
    uint16_t play(int slot, const Entry& e) { return pool.noteOn(slot, e, 0); }
    uint32_t lastId() const { return rec.ids.empty() ? 0 : rec.ids.back(); }
    void off(int slot, const Entry& e, uint16_t tag) { pool.noteOff(slot, e.chan, e.note, 0, tag); }
    // The owner's side of a sample that played out: it forgets the note, then tells the pool.
    int finishes = 0;
    void finish(uint32_t id) {
        finishes += (int)rec.live.erase(id);
        pool.finished(id);
    }
};

void testSampleTracks() {
    Fix f(16, 0);
    for (int p = 0; p < 8; p++) {
        f.play(p, sample());
        VEXPECT(f.rec.targetOf(f.lastId()) == p, "pattern %d on track %d", p + 1, f.rec.targetOf(f.lastId()) + 1);
    }
    const uint32_t first = f.rec.ids[0];
    f.play(0, sample());
    VEXPECT(!f.rec.alive(first) && f.rec.onTarget(false, 0) == 1 && f.rec.stops == 1, "a new sample replaces the one ringing");
    VEXPECT(f.rec.log[f.rec.log.size() - 2] == "x" + std::to_string(first) && f.rec.log.back() == "s" + std::to_string(f.lastId()),
            "stop, then start");
    VEXPECT(f.rec.onTarget(false, 1) == 1, "the other tracks ring on");
    for (int p = 8; p < 16; p++) VEXPECT(f.play(p, sample()) == 0, "a sample on track %d", p + 1);
    VEXPECT(f.rec.starts == 9, "tracks 9 to 16 play no samples");
    VEXPECT(f.rec.bad == 0, "bad start or stop");
}

void testSynthVoices() {
    Fix f(16, 2);
    const Entry s0 = synth(0), s1 = synth(1);
    f.play(5, s1);
    const uint32_t other = f.lastId();
    VEXPECT(outOfVoices(f.pool).empty(), "nothing cut yet");
    uint32_t id[5];
    for (int i = 0; i < 5; i++) {
        f.play(i, s0);  // different patterns share the synth
        id[i] = f.lastId();
    }
    VEXPECT(!f.rec.alive(id[0]) && f.rec.alive(id[1]), "the oldest stopped");
    VEXPECT(outOfVoices(f.pool) == std::vector<int>{0} && outOfVoices(f.pool).empty(), "synth 1 ran out of voices, once");
    VEXPECT(f.pool.sounding(0) == 4 && f.pool.sounding(1) == 1 && f.rec.alive(other), "synth 2 untouched");
    VEXPECT(f.rec.log[f.rec.log.size() - 2].rfind("x", 0) == 0 && f.rec.log.back() == "s" + std::to_string(id[4]), "stop before start");
    VEXPECT(f.pool.synthVoices(0) == 4 && f.pool.voicesPerSynth() == 4, "every synth starts with the most it can have");
}

void testSetVoices() {
    const int most = tl::VoicePool::kMaxPerTarget;
    Fix f(1, 1, most);
    VEXPECT(f.pool.sounding(0) == 0, "starts empty");
    for (int i = 0; i < most; i++) f.play(0, synth(0));
    VEXPECT(f.pool.sounding(0) == most && outOfVoices(f.pool).empty(), "%d voices", most);
    const uint32_t first = f.rec.ids[0], last = f.lastId();
    f.pool.setSynthVoices(0, 2);
    VEXPECT(f.pool.sounding(0) == 2 && !f.rec.alive(first) && f.rec.alive(last), "the oldest above the new count stop");
    VEXPECT(outOfVoices(f.pool).empty(), "asked for, not cut off");
    f.pool.setSynthVoices(0, 100);
    for (int i = 0; i < 10; i++) f.play(0, synth(0));
    VEXPECT(f.pool.sounding(0) == most && f.pool.synthVoices(0) == most, "clamped to voicesPerSynth, got %d", f.pool.sounding(0));
    f.pool.setSynthVoices(0, 0);
    VEXPECT(f.pool.sounding(0) == 1 && f.pool.synthVoices(0) == 1, "clamped to 1, got %d", f.pool.sounding(0));
    f.pool.setSynthVoices(tl::VoicePool::kMaxSynths, 3);  // out of range: nothing
    f.pool.setSynthVoices(-1, 3);
    VEXPECT(f.pool.synthVoices(tl::VoicePool::kMaxSynths) == 0 && f.pool.synthVoices(-1) == 0, "no such synth");
    Fix g(1, 1, 99);
    VEXPECT(g.pool.voicesPerSynth() == tl::VoicePool::kMaxPerTarget, "at most kMaxPerTarget: %d", g.pool.voicesPerSynth());
}

void testStaleNoteOff() {
    Fix f(2, 1);
    // a track's sample replaced
    const Entry e = sample();
    const uint16_t t1 = f.play(0, e);
    const uint32_t a = f.lastId();
    f.play(0, e);
    const uint32_t b = f.lastId();
    VEXPECT(!f.rec.alive(a) && f.rec.alive(b), "replaced");
    f.off(0, e, t1);
    VEXPECT(f.rec.alive(b) && f.rec.stops == 1, "the late noteOff did nothing to the new one");
    // a synth note replaced at the same place
    f.pool.setSynthVoices(0, 1);
    const Entry s = synth(0);
    const uint16_t u1 = f.play(0, s);
    const uint16_t u2 = f.play(0, s);
    VEXPECT(u1 != u2 && u1 && u2, "different tags for the same place");
    const int stops = f.rec.stops;
    f.off(0, s, u1);
    VEXPECT(f.rec.stops == stops && f.rec.alive(f.lastId()), "stale synth noteOff ignored");
    f.off(0, s, u2);
    VEXPECT(f.rec.stops == stops + 1 && f.pool.sounding(0) == 0, "the right one stops");
    f.off(0, s, u2);  // twice
    f.off(0, s, 0);
    f.off(0, s, 0xffff);
    VEXPECT(f.rec.stops == stops + 1, "repeated and nonsense tags do nothing");
    // another pattern's tag: same place, wrong slot
    const uint16_t u3 = f.play(1, s);
    f.off(0, s, u3);
    VEXPECT(f.pool.sounding(0) == 1, "a tag only works for its own pattern");
}

// The tag's generation counter has 8 bits: after 256 starts in one place it is the same again.
void testTagWraps() {
    Fix f(1, 1);
    f.pool.setSynthVoices(0, 1);
    Entry old = synth(0), other = synth(0);
    old.note = 60;
    other.note = 61;
    uint16_t stale = f.play(0, old), tag = 0;
    for (int i = 0; i < 256; i++) tag = f.play(0, other);
    f.off(0, old, stale);
    VEXPECT(stale == tag && f.pool.sounding(0) == 1, "a tag 256 starts old stopped another note");
    f.off(0, other, tag);
    VEXPECT(f.pool.sounding(0) == 0, "its own noteOff stops it");
    Entry kick = sample(), snare = sample();
    snare.chan = 3;
    stale = f.play(0, kick);
    for (int i = 0; i < 256; i++) tag = f.play(0, snare);  // a track has one place
    f.off(0, kick, stale);
    VEXPECT(stale == tag && f.rec.alive(f.lastId()), "a tag 256 starts old stopped another instrument");
}

void testInitKeepsGenerations() {
    Fix f(1, 1);
    const uint16_t sampleTag = f.play(0, sample()), synthTag = f.play(0, synth(0));
    f.pool.init(1, 1, 4, &f.rec);
    f.play(0, sample());
    f.play(0, synth(0));
    const int stops = f.rec.stops;
    f.off(0, sample(), sampleTag);
    f.off(0, synth(0), synthTag);
    VEXPECT(f.rec.stops == stops && f.pool.sounding(0) == 1 && f.rec.onTarget(false, 0) == 2, "a tag from before init stopped a note");
}

void testFinished() {
    Fix f(2, 1);
    const Entry e = sample(0);  // plays out
    f.play(0, e);
    const uint32_t a = f.lastId();
    f.finish(a);
    VEXPECT(f.rec.starts == 1 && f.rec.stops == 0, "finished doesn't call stop");
    f.finish(a);        // twice (the sink has forgotten it already; the pool must too)
    f.finish(123456);   // unknown
    f.finish(0);
    VEXPECT(f.rec.stops == 0, "stale and unknown ids do nothing");
    f.play(0, e);
    VEXPECT(f.rec.stops == 0 && f.rec.starts == 2, "the track was free: nothing to replace");
    // finished synth note
    f.play(0, synth(0, 0));
    const uint32_t s = f.lastId();
    f.finish(s);
    VEXPECT(f.pool.sounding(0) == 0 && f.rec.stops == 0, "a finished synth note frees its voice, no stop");
    // a late noteOff for a finished note does nothing
    Fix h(1, 0);
    const uint16_t tag = h.play(0, e);
    h.finish(h.lastId());
    h.play(0, e);
    h.off(0, e, tag);
    VEXPECT(h.rec.alive(h.lastId()) && h.rec.stops == 0, "noteOff after finished does nothing");
}

void testMixedPattern() {
    Fix f(2, 2);
    f.play(0, sample());
    f.play(0, synth(1));
    f.play(1, sample());
    f.play(0, synth(1));
    VEXPECT(f.rec.starts == 4 && f.rec.stops == 0, "a pattern's samples and synths don't disturb each other");
    VEXPECT(f.pool.sounding(1) == 2 && f.rec.onTarget(false, 0) + f.rec.onTarget(false, 1) == 2, "two of each");
}

void testNothingToPlayOn() {
    {
        Fix f(0, 2);
        const uint16_t t = f.play(0, sample());
        VEXPECT(t == 0 && f.rec.starts == 0, "no tracks: a sample is ignored");
        f.off(0, sample(), t);
        f.off(0, sample(), 1);
        VEXPECT(f.rec.stops == 0 && f.rec.bad == 0, "and its noteOff does nothing");
        VEXPECT(f.play(0, synth(1)) == 0 && f.rec.starts == 0, "nor a synth note: the pattern has no track");
    }
    {
        Fix f(2, 0);
        const uint16_t t = f.play(0, synth(0));
        VEXPECT(t == 0 && f.rec.starts == 0, "no synths: a synth note is ignored");
        f.off(0, synth(0), t);
        f.pool.setSilent(0, true);
        VEXPECT(f.pool.sounding(0) == 0, "sounding of nothing");
    }
    {
        Fix f(1, 2);
        VEXPECT(f.play(0, synth(2)) == 0 && f.play(0, synth(200)) == 0 && f.rec.starts == 0, "out of range synth slot ignored");
        VEXPECT(f.play(16, sample()) == 0 && f.play(1, sample()) == 0 && f.play(-1, sample()) == 0 && f.rec.starts == 0,
                "out of range pattern ignored");
    }
    {
        Fix f(100, 100);  // clamped
        const int most = std::min(tl::VoicePool::kMaxTracks, tl::VoicePool::kMaxSynths);
        for (int i = 0; i < most; i++) f.play(i, synth(i));
        VEXPECT(f.rec.starts == most, "as many tracks as CE has and synths as my-settings.h has, at most");
        VEXPECT(f.play(0, synth(tl::VoicePool::kMaxSynths)) == 0 && f.play(tl::VoicePool::kMaxTracks, synth(0)) == 0,
                "none past them");
    }
}

void testSilent() {
    Fix f(2, 2);
    f.play(0, synth(0));
    f.play(0, synth(1));
    f.play(1, synth(1));
    f.pool.setSilent(1, true);
    VEXPECT(f.pool.sounding(1) == 0 && f.pool.sounding(0) == 1 && f.rec.stops == 2, "its notes stop");
    VEXPECT(f.play(0, synth(1)) == 0 && f.rec.starts == 3, "and new ones are ignored");
    VEXPECT(outOfVoices(f.pool).empty(), "that isn't running out of voices");
    f.pool.setSilent(7, true);  // out of range
    f.pool.setSilent(1, false);
    VEXPECT(f.play(0, synth(1)) != 0 && f.pool.sounding(1) == 1, "on again");
}

void testSetTracks() {
    Fix f(16, 2);
    for (int p = 0; p < 8; p++) f.play(p, sample());
    for (int p = 8; p < 16; p++) f.play(p, synth(p & 1));
    f.pool.setTracks(4);
    VEXPECT(f.rec.live.size() == 4 && f.rec.stops == 12 && f.pool.sounding(0) + f.pool.sounding(1) == 0, "%zu still ring",
            f.rec.live.size());
    for (const auto& kv : f.rec.live) VEXPECT(kv.second.slot < 4, "pattern %d rings", kv.second.slot + 1);
    VEXPECT(f.play(4, sample()) == 0 && f.play(4, synth(0)) == 0, "later ones follow the new count");
    f.pool.setTracks(16);
    VEXPECT(f.play(4, sample()) != 0 && f.play(12, synth(0)) != 0, "back");
    VEXPECT(f.rec.bad == 0, "bad start or stop");
}

void testAllOff() {
    Fix f(2, 2);
    f.play(0, sample());
    f.play(1, sample());
    f.play(0, synth(0));
    f.play(0, synth(1));
    f.play(0, synth(1));
    f.pool.allOff();
    VEXPECT(f.rec.live.empty() && f.rec.stops == 5, "allOff stops everything: %zu left", f.rec.live.size());
    f.pool.allOff();
    VEXPECT(f.rec.stops == 5, "again does nothing");
    f.play(1, sample());
    VEXPECT(f.rec.starts == 6, "usable after allOff");
}

void testRandom() {
    uint32_t rng = 12345;
    auto next = [&](uint32_t n) {
        rng = rng * 1664525u + 1013904223u;
        return (rng >> 8) % n;
    };
    constexpr int S = std::min(4, tl::VoicePool::kMaxSynths), V = std::min(6, tl::VoicePool::kMaxPerTarget);
    Fix f(12, S, V);
    int tracks = 12, voices[S];  // the limits in force
    for (int& v : voices) v = V;
    bool silent[S] = {};
    struct Note { int slot; Entry e; uint16_t tag; uint32_t id; };
    std::vector<Note> notes;
    int cuts = 0;
    for (int i = 0; i < 10000; i++) {
        const uint32_t op = next(100);
        if (op < 45) {
            const int slot = (int)next(16);
            Entry e = (next(2) ? sample(next(4) ? 100 : 0) : synth((int)next(S + 1), next(4) ? 100 : 0));
            const size_t before = f.rec.ids.size();
            const uint16_t tag = f.play(slot, e);
            const bool valid = slot < tracks && (e.kind == EntryKind::Note ? slot < tl::VoicePool::kSampleTracks : e.chan < S && !silent[e.chan]);
            VEXPECT((tag != 0) == valid && (f.rec.ids.size() > before) == valid, "start iff accepted");
            if (tag) notes.push_back({slot, e, tag, f.lastId()});
            if (tag && e.kind == EntryKind::Note) VEXPECT(f.rec.targetOf(f.lastId()) == slot, "pattern %d on its own track", slot + 1);
        } else if (op < 70 && !notes.empty()) {
            const size_t k = next((uint32_t)notes.size());
            f.off(notes[k].slot, notes[k].e, notes[k].tag);  // may be stale
            if (next(2)) notes.erase(notes.begin() + (long)k);
        } else if (op < 82 && !notes.empty()) {
            const size_t k = next((uint32_t)notes.size());
            f.finish(notes[k].id);
            if (next(2)) notes.erase(notes.begin() + (long)k);
        } else if (op < 86) {
            const int s = (int)next(S + 1), n = (int)next(10);
            f.pool.setSynthVoices(s, n);
            if (s < S) voices[s] = n < 1 ? 1 : n > V ? V : n;
        } else if (op < 88) {
            const int s = (int)next(S + 1);
            const bool on = next(2);
            f.pool.setSilent(s, on);
            if (s < S) silent[s] = on;
        } else if (op < 90) {
            tracks = (int)next(17);
            f.pool.setTracks(tracks);
        } else if (op < 91) {
            f.pool.allOff();
        } else if (op < 92) {
            f.finish((uint32_t)next(100000));  // mostly unknown
        }
        cuts += !outOfVoices(f.pool).empty();
        // limits, after every call
        for (int s = 0; s < S; s++) {
            VEXPECT(f.pool.sounding(s) == f.rec.onTarget(true, s), "pool and sink agree on synth %d", s);
            VEXPECT(f.pool.sounding(s) <= voices[s], "synth %d: %d notes, %d voices", s, f.pool.sounding(s), voices[s]);
            VEXPECT(!silent[s] || f.pool.sounding(s) == 0, "silent synth %d sounds", s);
        }
        VEXPECT(f.pool.sounding(S) == 0, "no synth %d", S + 1);
        for (int t = 0; t < tl::VoicePool::kSampleTracks; t++) VEXPECT(f.rec.onTarget(false, t) <= 1, "track %d holds two samples", t + 1);
        for (const auto& kv : f.rec.live) VEXPECT(kv.second.slot < tracks, "pattern %d rings without a track", kv.second.slot + 1);
        VEXPECT(f.rec.bad == 0, "sink saw a bad start or stop");
        if (*gFailP > 20) return;
    }
    VEXPECT(f.rec.starts > 1000 && cuts > 20, "the run exercised stealing: %d starts, %d cuts", f.rec.starts, cuts);
    f.pool.allOff();
    // every start ended exactly once: by one stop or one finished
    VEXPECT(f.rec.live.empty() && f.rec.starts == f.rec.stops + f.finishes, "%d starts, %d stops, %d finished",
            f.rec.starts, f.rec.stops, f.finishes);
    VEXPECT(f.rec.bad == 0, "no double stop or stop of an unknown id");
}

}  // namespace

void testVoices(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    testSampleTracks();
    testSynthVoices();
    testSetVoices();
    testStaleNoteOff();
    testTagWraps();
    testInitKeepsGenerations();
    testFinished();
    testMixedPattern();
    testNothingToPlayOn();
    testSilent();
    testSetTracks();
    testAllOff();
    testRandom();
    if (fail == f0) printf("voices: ok\n");
}
