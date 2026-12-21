// SPDX-License-Identifier: GPL-3.0-or-later
// Voice allocation (engine/live/voices.h): sample tracks, synth voices, the budget, stale noteOffs.
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#include <map>
#include <string>
#include <vector>

#include "voices.h"

using namespace tc;

namespace {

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
    std::vector<std::string> log;   // "s<id>" start, "x<id>" stop, "d<slot><reason>" dropped
    std::vector<uint32_t> ids;      // ids in start order
    int starts = 0, stops = 0, drops = 0, bad = 0;
    std::string lastDrop;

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
    void dropped(int slot, char reason) override {
        drops++;
        lastDrop = std::to_string(slot) + reason;
        log.push_back("d" + lastDrop);
    }
    bool alive(uint32_t id) const { return live.count(id) != 0; }
    int onTarget(bool synth, int target) const {
        int n = 0;
        for (auto& kv : live) n += kv.second.synth == synth && kv.second.target == target;
        return n;
    }
    int targetOf(uint32_t id) const { return live.at(id).target; }
    void clearCounts() { drops = 0; lastDrop.clear(); }
};

Entry sample(int voices = 0, uint32_t dur = 1000) {
    Entry e;
    memset(&e, 0, sizeof e);
    e.kind = EntryKind::Note;
    e.dur = dur;
    e.voices = (uint8_t)voices;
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
    Fix(int tracks, int synths) { pool.init(tracks, synths, &rec); }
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

void testTrackTakeover() {
    Fix f(3, 0);
    const Entry e = sample();
    uint32_t id[4];
    for (int p = 0; p < 3; p++) {
        f.play(p, e);
        id[p] = f.lastId();
    }
    VEXPECT(f.rec.starts == 3 && f.rec.drops == 0, "three patterns on three tracks");
    VEXPECT(f.rec.targetOf(id[0]) != f.rec.targetOf(id[1]) && f.rec.targetOf(id[1]) != f.rec.targetOf(id[2]) &&
                f.rec.targetOf(id[0]) != f.rec.targetOf(id[2]),
            "each on its own track");
    const int taken = f.rec.targetOf(id[0]);
    f.play(3, e);
    id[3] = f.lastId();
    VEXPECT(f.rec.drops == 1 && f.rec.lastDrop == "0t", "dropped(0,'t') once, got %d (%s)", f.rec.drops, f.rec.lastDrop.c_str());
    VEXPECT(!f.rec.alive(id[0]) && f.rec.alive(id[1]) && f.rec.alive(id[2]), "only the oldest pattern's note stopped");
    VEXPECT(f.rec.targetOf(id[3]) == taken, "pattern 3 on the taken track");
    // stop comes before the start that replaces it
    VEXPECT(f.rec.log[f.rec.log.size() - 3] == "x" + std::to_string(id[0]) && f.rec.log.back() == "s" + std::to_string(id[3]),
            "stop, drop report, then start");
}

void testTakeoverStopsAllOfThePattern() {
    Fix f(1, 0);
    f.play(0, sample());
    f.play(0, sample());
    f.play(0, sample());
    VEXPECT(f.rec.onTarget(false, 0) == 3 && f.rec.drops == 0, "three of one pattern ring on one track");
    f.play(1, sample());
    VEXPECT(f.rec.onTarget(false, 0) == 1 && f.rec.drops == 1 && f.rec.lastDrop == "0t",
            "taking over stops all three, one report: %d on track, %d drops", f.rec.onTarget(false, 0), f.rec.drops);
}

void testPreviousTrack() {
    Fix f(2, 0);
    const Entry e = sample();
    const uint16_t t0 = f.play(0, e);  // pattern 0 on track A
    const int a = f.rec.targetOf(f.lastId());
    f.off(0, e, t0);
    f.play(1, e);  // pattern 1: A is free, but pattern 1 has no history: it prefers the unused one
    const int b = f.rec.targetOf(f.lastId());
    VEXPECT(a != b, "pattern 1 doesn't take pattern 0's track while another is unused");
    const uint16_t t2 = f.play(0, e);
    VEXPECT(f.rec.targetOf(f.lastId()) == a, "pattern 0 goes back to its track");
    // lose it: both tracks busy, a third pattern takes pattern 0's
    f.play(2, e);
    VEXPECT(f.rec.lastDrop == "1t", "pattern 2 took pattern 1's track (older note), got %s", f.rec.lastDrop.c_str());
    (void)t2;
}

void testReturnAfterLosingTrack() {
    Fix f(2, 0);
    const Entry e = sample();
    f.play(0, e);
    const int a = f.rec.targetOf(f.lastId());
    f.play(1, e);
    const int b = f.rec.targetOf(f.lastId());
    const uint16_t t2 = f.play(2, e);  // takes pattern 0's track (oldest note)
    VEXPECT(f.rec.targetOf(f.lastId()) == a && f.rec.lastDrop == "0t", "pattern 2 took track %d", a);
    f.off(2, e, t2);  // a is free again
    f.play(0, e);
    VEXPECT(f.rec.targetOf(f.lastId()) == a, "pattern 0 returns to its previous track %d, got %d", a, f.rec.targetOf(f.lastId()));
    (void)b;
}

void testFreeTrackPreference() {
    Fix f(3, 0);
    const Entry e = sample();
    // pattern 0 uses track X then frees it; pattern 1 uses Y then frees it; Z never used
    uint16_t t = f.play(0, e);
    const int x = f.rec.targetOf(f.lastId());
    f.off(0, e, t);
    t = f.play(1, e);
    const int y = f.rec.targetOf(f.lastId());
    f.off(1, e, t);
    VEXPECT(x != y, "second pattern avoids the track the first used last");
    f.play(2, e);
    const int z = f.rec.targetOf(f.lastId());
    VEXPECT(z != x && z != y, "pattern 2 takes the never used track");
}

void testVoicesPerTrack() {
    Fix f(2, 0);
    const Entry two = sample(2);
    f.play(0, two);
    const uint32_t a = f.lastId();
    f.play(0, two);
    const uint32_t b = f.lastId();
    VEXPECT(f.rec.alive(a) && f.rec.alive(b), "two ring with voices 2");
    f.play(0, two);
    VEXPECT(!f.rec.alive(a) && f.rec.alive(b) && f.rec.alive(f.lastId()), "the third stops the oldest");
    VEXPECT(f.rec.drops == 0, "not reported");
    // voices 1 stops everything else; voices 0 means 3
    f.play(0, sample(1));
    VEXPECT(f.rec.onTarget(false, f.rec.targetOf(f.lastId())) == 1, "voices 1 leaves only itself");
    f.play(0, sample(0));
    f.play(0, sample(0));
    VEXPECT(f.rec.onTarget(false, f.rec.targetOf(f.lastId())) == 3, "voices 0 allows three");
    f.play(0, sample(0));
    VEXPECT(f.rec.onTarget(false, f.rec.targetOf(f.lastId())) == 3, "a fourth stops the oldest");
    f.play(0, sample(7));
    VEXPECT(f.rec.onTarget(false, f.rec.targetOf(f.lastId())) == 3, "more than 3 is 3");
}

void testEndedNotesDontCount() {
    Fix f(1, 0);
    const Entry two = sample(2);
    const uint16_t t1 = f.play(0, two);
    const uint32_t a = f.lastId();
    f.play(0, two);
    const uint32_t b = f.lastId();
    f.off(0, two, t1);  // a ended by itself
    VEXPECT(!f.rec.alive(a), "noteOff stops it");
    f.play(0, two);
    VEXPECT(f.rec.alive(b) && f.rec.onTarget(false, 0) == 2, "b still rings: the ended note didn't count");
}

void testSynthVoices() {
    Fix f(0, 2);
    const Entry s0 = synth(0), s1 = synth(1);
    f.play(5, s1);
    const uint32_t other = f.lastId();
    uint32_t id[5];
    for (int i = 0; i < 5; i++) {
        f.play(i, s0);  // different patterns share the synth
        id[i] = f.lastId();
    }
    VEXPECT(!f.rec.alive(id[0]), "oldest stopped");
    VEXPECT(f.rec.drops == 1 && f.rec.lastDrop == "0v", "'v' for the pattern that owned it, got %s", f.rec.lastDrop.c_str());
    VEXPECT(f.pool.sounding(0) == 4 && f.pool.sounding(1) == 1 && f.rec.alive(other), "synth 1 untouched");
    VEXPECT(f.rec.log[f.rec.log.size() - 3].rfind("x", 0) == 0 && f.rec.log.back() == "s" + std::to_string(id[4]), "stop before start");
}

void testSetVoices() {
    Fix f(0, 1);
    VEXPECT(f.pool.sounding(0) == 0, "starts empty");
    for (int i = 0; i < 4; i++) f.play(0, synth(0));
    VEXPECT(f.rec.drops == 0, "default voices is 4");
    const uint32_t first = f.rec.ids[0], last = f.lastId();
    f.pool.setSynthVoices(0, 2);
    VEXPECT(f.pool.sounding(0) == 2 && !f.rec.alive(first) && f.rec.alive(last), "the oldest above the new count stop");
    VEXPECT(f.rec.drops == 0, "requested, not dropped");
    f.pool.setSynthVoices(0, 100);  // clamped to 8
    for (int i = 0; i < 10; i++) f.play(0, synth(0));
    VEXPECT(f.pool.sounding(0) == tl::VoicePool::kMaxPerTarget, "clamped to kMaxPerTarget, got %d", f.pool.sounding(0));
    f.pool.setSynthVoices(0, 0);  // clamped to 1
    VEXPECT(f.pool.sounding(0) == 1, "clamped to 1, got %d", f.pool.sounding(0));
    f.pool.setSynthVoices(9, 3);   // out of range: nothing
    f.pool.setSynthVoices(-1, 3);
}

void testBudget() {
    Fix f(0, 3);
    f.pool.setSynthVoices(1, 8);
    f.pool.setSynthBudget(5);
    f.play(0, synth(0));  // the bass: oldest of all
    const uint32_t bass = f.lastId();
    uint32_t s1[4];
    for (int i = 0; i < 4; i++) {
        f.play(1, synth(1));
        s1[i] = f.lastId();
    }
    VEXPECT(f.rec.drops == 0 && f.pool.sounding(0) + f.pool.sounding(1) == 5, "exactly at the budget");
    f.play(2, synth(1));
    VEXPECT(f.rec.drops == 1 && f.rec.lastDrop == "1l", "'l' for pattern 1, got %s", f.rec.lastDrop.c_str());
    VEXPECT(!f.rec.alive(s1[0]) && f.rec.alive(bass), "synth 1's oldest stopped, the bass sounds");
    VEXPECT(f.pool.sounding(1) == 4 && f.pool.sounding(0) == 1, "counts");
}

void testBudgetTie() {
    Fix f(0, 2);
    f.pool.setSynthBudget(4);
    f.play(0, synth(1));  // oldest overall
    const uint32_t a = f.lastId();
    f.play(1, synth(0));
    const uint32_t b = f.lastId();
    f.play(1, synth(1));
    f.play(1, synth(0));
    // synth 0: 2, synth 1: 2. A new note on synth 0 makes it 3: it loses its oldest (b)
    f.play(2, synth(0));
    VEXPECT(!f.rec.alive(b) && f.rec.alive(a) && f.rec.lastDrop == "1l", "the new note counts: synth 0 gives one up");
    // synth 0: 2, synth 1: 2 again; a note on a third... use synth 1 at 3 vs synth 0 at 2: synth 1 loses
    f.play(2, synth(1));
    VEXPECT(!f.rec.alive(a), "the synth with the most loses its oldest");

    // a real tie: counted with the new note, 2 and 2; the older oldest note goes
    Fix g(0, 3);
    g.pool.setSynthBudget(3);
    g.play(0, synth(0));  // oldest
    const uint32_t x = g.lastId();
    g.play(0, synth(1));
    const uint32_t y = g.lastId();
    g.play(0, synth(1));  // synth 1: 2, synth 0: 1: total 3 = budget
    g.play(0, synth(2));  // new on synth 2: counts 1,2,1: synth 1 loses y
    VEXPECT(!g.rec.alive(y) && g.rec.alive(x), "most sounding loses");
    // now synth 0: 1, synth 1: 1, synth 2: 1 (+ new on synth 0 -> 2 vs 1, 1): synth 0 loses x
    g.play(0, synth(0));
    VEXPECT(!g.rec.alive(x), "the new note counts as sounding");
    // tie with the new note counted: synth 1 holds {older}, synth 0 new -> 1 note + new = 2, synth 1 has 2
    Fix h(0, 2);
    h.pool.setSynthBudget(3);
    h.play(0, synth(1));
    const uint32_t older = h.lastId();
    h.play(0, synth(0));
    const uint32_t newer = h.lastId();
    h.play(0, synth(1));
    // synth 0: 1 (newer), synth 1: 2 (older, ...). new note on synth 0: counts 2 and 2: tie
    h.play(0, synth(0));
    VEXPECT(!h.rec.alive(older) && h.rec.alive(newer), "tie: the synth whose oldest note is older loses it");
}

void testBudgetAfterVoices() {
    Fix f(0, 2);
    f.pool.setSynthVoices(0, 2);
    f.pool.setSynthBudget(3);
    f.play(0, synth(0));
    f.play(0, synth(0));
    f.play(0, synth(1));
    f.rec.clearCounts();
    f.play(0, synth(0));  // voices first: one 'v'; then total is 3 again, +1 over: 'l'?
    // after the voice stop synth 0 has 1 and synth 1 has 1 (total 2); adding makes 3: within budget
    VEXPECT(f.rec.drops == 1 && f.rec.lastDrop == "0v", "only the voice count applies, got %d %s", f.rec.drops, f.rec.lastDrop.c_str());
    VEXPECT(f.pool.sounding(0) + f.pool.sounding(1) == 3, "total 3");
}

void testStaleNoteOff() {
    Fix f(1, 1);
    // a track note replaced
    const Entry e = sample();
    const uint16_t t1 = f.play(0, e);
    const uint32_t a = f.lastId();
    f.play(1, e);  // takes the only track
    const uint32_t b = f.lastId();
    VEXPECT(!f.rec.alive(a) && f.rec.alive(b), "stolen");
    f.off(0, e, t1);
    VEXPECT(f.rec.alive(b) && f.rec.stops == 1, "the late noteOff did nothing to the replacement");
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
    const uint16_t u3 = f.play(3, s);
    f.off(4, s, u3);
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
    Entry kick = sample(1), snare = sample(1);
    snare.chan = 3;
    stale = f.play(0, kick);
    // a track's notes take its three places in turn or not: 256 starts in the same one
    int starts = 0;
    while (starts < 256) {
        tag = f.play(0, snare);
        starts += (tag & 0xff) == (stale & 0xff);
    }
    f.off(0, kick, stale);
    VEXPECT(stale == tag && f.rec.alive(f.lastId()), "a tag 256 starts old stopped another instrument");
}

void testInitKeepsGenerations() {
    Fix f(1, 1);
    const uint16_t sampleTag = f.play(0, sample()), synthTag = f.play(0, synth(0));
    f.pool.init(1, 1, &f.rec);
    f.play(0, sample());
    f.play(0, synth(0));
    const int stops = f.rec.stops;
    f.off(0, sample(), sampleTag);
    f.off(0, synth(0), synthTag);
    VEXPECT(f.rec.stops == stops && f.pool.sounding(0) == 1, "a tag from before init stopped a note");
}

void testBudgetLowered() {
    Fix f(0, 2);
    f.play(0, synth(0));
    const uint32_t bass = f.lastId();
    for (int i = 0; i < 3; i++) f.play(1, synth(1));
    f.pool.setSynthBudget(2);
    VEXPECT(f.pool.sounding(0) == 1 && f.pool.sounding(1) == 1 && f.rec.alive(bass) && f.rec.alive(f.lastId()),
            "a lower budget takes the oldest of the synth with the most at once");
    VEXPECT(f.rec.drops == 2 && f.rec.lastDrop == "1l", "reported as load, got %d %s", f.rec.drops, f.rec.lastDrop.c_str());
}

void testFinished() {
    Fix f(1, 1);
    const Entry e = sample(0, 0);  // plays out
    f.play(0, e);
    const uint32_t a = f.lastId();
    f.finish(a);
    VEXPECT(f.rec.starts == 1 && f.rec.stops == 0 && f.rec.drops == 0, "finished doesn't call stop");
    f.finish(a);        // twice (the sink has forgotten it already; the pool must too)
    f.finish(123456);   // unknown
    f.finish(0);
    VEXPECT(f.rec.stops == 0, "stale and unknown ids do nothing");
    // the freed place is reusable: another pattern gets the track without taking it
    f.play(1, e);
    VEXPECT(f.rec.drops == 0 && f.rec.starts == 2, "the track was free");
    // finished doesn't count toward voices
    const Entry two = sample(2, 0);
    Fix g(1, 0);
    g.play(0, two);
    const uint32_t b = g.lastId();
    g.play(0, two);
    const uint32_t c = g.lastId();
    g.finish(b);
    g.play(0, two);
    VEXPECT(g.rec.alive(c) && g.rec.stops == 0, "an ended note doesn't count for voices");
    // finished synth note
    f.play(0, synth(0, 0));
    const uint32_t s = f.lastId();
    f.finish(s);
    VEXPECT(f.pool.sounding(0) == 0 && f.rec.stops == 0, "a finished synth note frees its voice, no stop");
    // a late noteOff for a finished note does nothing
    Fix h(1, 0);
    const uint16_t tag = h.play(0, e);
    const uint32_t n = h.lastId();
    h.finish(n);
    h.play(1, e);
    h.off(0, e, tag);
    VEXPECT(h.rec.alive(h.lastId()) && h.rec.stops == 0, "noteOff after finished does nothing");
}

void testMixedPattern() {
    Fix f(2, 2);
    f.play(0, sample());
    f.play(0, synth(1));
    f.play(0, sample(2));
    f.play(0, synth(1));
    VEXPECT(f.rec.starts == 4 && f.rec.drops == 0 && f.rec.stops == 0, "a pattern's samples and synths don't disturb each other");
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
        f.play(0, synth(1));
        VEXPECT(f.rec.starts == 1, "synths still play");
    }
    {
        Fix f(2, 0);
        const uint16_t t = f.play(0, synth(0));
        VEXPECT(t == 0 && f.rec.starts == 0, "no synths: a synth note is ignored");
        f.off(0, synth(0), t);
        f.pool.silenceSynth(0);
        VEXPECT(f.pool.sounding(0) == 0, "sounding of nothing");
    }
    {
        Fix f(1, 2);
        VEXPECT(f.play(0, synth(2)) == 0 && f.play(0, synth(200)) == 0 && f.rec.starts == 0, "out of range synth slot ignored");
        VEXPECT(f.play(16, sample()) == 0 && f.play(-1, sample()) == 0 && f.rec.starts == 0, "out of range pattern ignored");
        Entry c = sample();
        c.kind = EntryKind::Control;
        VEXPECT(f.play(0, c) == 0 && f.rec.starts == 0, "control entries ignored");
    }
    {
        Fix f(100, 100);  // clamped
        for (int i = 0; i < 16; i++) f.play(i, sample());
        VEXPECT(f.rec.starts == 16 && f.rec.drops == 0, "16 tracks at most, one each for 16 patterns");
        f.play(0, synth(15));
        VEXPECT(f.rec.starts == 17, "16 synths at most");
        VEXPECT(f.play(0, synth(16)) == 0, "no 17th");
    }
}

void testAllOffAndSilence() {
    Fix f(2, 2);
    f.play(0, sample());
    f.play(1, sample());
    f.play(0, synth(0));
    f.play(0, synth(1));
    f.play(0, synth(1));
    f.pool.silenceSynth(1);
    VEXPECT(f.pool.sounding(1) == 0 && f.pool.sounding(0) == 1 && f.rec.stops == 2 && f.rec.drops == 0,
            "silenceSynth stops that synth's notes, not reported");
    f.pool.silenceSynth(7);  // out of range
    f.pool.allOff();
    VEXPECT(f.rec.live.empty() && f.rec.stops == 5 && f.rec.drops == 0, "allOff stops everything: %zu left", f.rec.live.size());
    f.pool.allOff();
    VEXPECT(f.rec.stops == 5, "again does nothing");
    f.play(2, sample());
    VEXPECT(f.rec.drops == 0, "usable after allOff");
}

void testRandom() {
    uint32_t rng = 12345;
    auto next = [&](uint32_t n) {
        rng = rng * 1664525u + 1013904223u;
        return (rng >> 8) % n;
    };
    Fix f(5, 4);
    // the limits in force
    int budget = 9, voices[4], trackVoices[5] = {3, 3, 3, 3, 3};
    for (int& v : voices) v = tl::VoicePool::kDefaultSynthVoices;
    f.pool.setSynthBudget(budget);
    struct Note { int slot; Entry e; uint16_t tag; uint32_t id; };
    std::vector<Note> notes;
    for (int i = 0; i < 10000; i++) {
        const uint32_t op = next(100);
        if (op < 45) {
            const int slot = (int)next(16);
            Entry e = (next(2) ? sample((int)next(5), next(4) ? 100 : 0) : synth((int)next(5), next(4) ? 100 : 0));
            const size_t before = f.rec.ids.size();
            const uint16_t tag = f.play(slot, e);
            const bool valid = e.kind == EntryKind::Note ? true : e.chan < 4;
            VEXPECT((tag != 0) == valid && (f.rec.ids.size() > before) == valid, "start iff accepted");
            if (tag) notes.push_back({slot, e, tag, f.lastId()});
            if (tag && e.kind == EntryKind::Note)
                trackVoices[f.rec.targetOf(f.lastId())] = e.voices == 0 || e.voices > 3 ? 3 : e.voices;
        } else if (op < 70 && !notes.empty()) {
            const size_t k = next((uint32_t)notes.size());
            f.off(notes[k].slot, notes[k].e, notes[k].tag);  // may be stale
            if (next(2)) notes.erase(notes.begin() + (long)k);
        } else if (op < 82 && !notes.empty()) {
            const size_t k = next((uint32_t)notes.size());
            f.finish(notes[k].id);
            if (next(2)) notes.erase(notes.begin() + (long)k);
        } else if (op < 86) {
            const int s = (int)next(5), n = (int)next(10);
            f.pool.setSynthVoices(s, n);
            if (s < 4) voices[s] = n < 1 ? 1 : n > tl::VoicePool::kMaxPerTarget ? tl::VoicePool::kMaxPerTarget : n;
        } else if (op < 88) {
            budget = (int)next(12);
            f.pool.setSynthBudget(budget);
        } else if (op < 90) {
            f.pool.silenceSynth((int)next(5));
        } else if (op < 91) {
            f.pool.allOff();
        } else if (op < 92) {
            f.finish((uint32_t)next(100000));  // mostly unknown
        }
        // limits, after every call
        int total = 0;
        for (int s = 0; s < 4; s++) {
            total += f.pool.sounding(s);
            VEXPECT(f.pool.sounding(s) == f.rec.onTarget(true, s), "pool and sink agree on synth %d", s);
            VEXPECT(f.pool.sounding(s) <= voices[s], "synth %d: %d notes, %d voices", s, f.pool.sounding(s), voices[s]);
        }
        VEXPECT(f.pool.sounding(4) == 0, "no synth 4");
        for (int t = 0; t < 5; t++) {
            const int n = f.rec.onTarget(false, t);
            VEXPECT(n <= trackVoices[t], "track %d holds %d, its last start allows %d", t, n, trackVoices[t]);
            int owner = -1, other = 0;
            for (auto& kv : f.rec.live)
                if (!kv.second.synth && kv.second.target == t) {
                    if (owner < 0) owner = kv.second.slot;
                    other += kv.second.slot != owner;
                }
            VEXPECT(other == 0, "track %d holds two patterns", t);
        }
        VEXPECT(budget == 0 || total <= budget, "%d synth notes, budget %d", total, budget);
        VEXPECT(f.rec.bad == 0, "sink saw a bad start or stop");
        if (*gFailP > 20) return;
    }
    VEXPECT(f.rec.starts > 2000 && f.rec.drops > 100, "the run exercised stealing: %d starts, %d drops", f.rec.starts, f.rec.drops);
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
    testTrackTakeover();
    testTakeoverStopsAllOfThePattern();
    testPreviousTrack();
    testReturnAfterLosingTrack();
    testFreeTrackPreference();
    testVoicesPerTrack();
    testEndedNotesDontCount();
    testSynthVoices();
    testSetVoices();
    testBudget();
    testBudgetTie();
    testBudgetAfterVoices();
    testStaleNoteOff();
    testTagWraps();
    testInitKeepsGenerations();
    testBudgetLowered();
    testFinished();
    testMixedPattern();
    testNothingToPlayOn();
    testAllOffAndSilence();
    testRandom();
    if (fail == f0) printf("voices: ok\n");
}
