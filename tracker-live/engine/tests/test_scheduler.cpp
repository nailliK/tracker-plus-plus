// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Scheduler tests (docs/tidal_scheduler.md section 9): a fake interrupt
// ticks the block clock, a fake main loop calls update() at irregular
// intervals, a recording voice logs what would play. Expected onsets come
// from querying the engine directly over the whole span, timed with exact
// 128-bit arithmetic.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "check.h"
#include "engine.h"
#include "fakes.h"
#include "parse.h"
#include "scheduler.h"

using namespace tc;

namespace {

int* gPassP;
int* gFailP;

#define SEXPECT(cond, ...)                              \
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

constexpr int64_t kFsNum = 750000, kFsDen = 17;  // MK66 44117.647 Hz

fake::Prog gEdit, gLive;
Event gBuf[1024], gRefBuf[4096];
Entry gStorage[Scheduler::kStorageEntries];
Scheduler gS;

uint8_t hashNote(const char* s, float n) {
    uint32_t h = 2166136261u;
    for (; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u;
    return (uint8_t)((h + (int)n * 7) & 127);
}

// Test mapping: note = hash of (s, n), dur from legato; `s "synth"` is a synth note.
bool mapEvent(const Program& p, int slot, const Event& e, float lenSamples, Entry& out) {
    const char* s = "";
    float n = 0, legato = 0;
    if (e.isMap)
        for (int i = 0; i < e.nctl; i++) {
            const Ctl& c = e.ctl[i];
            const char* name = controlDef(c.key).name;
            if (c.tag == 's' && c.str < kEngineStr) s = p.str(c.str);
            else if (!strcmp(name, "n") || !strcmp(name, "note")) n = c.f;
            else if (!strcmp(name, "legato")) legato = c.f;
            else if (!strcmp(name, "voices")) out.voices = (uint8_t)c.f;
        }
    out.kind = strcmp(s, "synth") ? EntryKind::Note : EntryKind::Synth;
    out.chan = (uint8_t)slot;
    out.note = hashNote(s, n);
    out.vel = 100;
    out.dur = legato > 0 ? (uint32_t)(lenSamples * legato) : 0;
    return true;
}

struct TMapper : Mapper {
    bool map(const Program& p, int slot, const Event& e, float, float lenSamples, Entry& out) override {
        return mapEvent(p, slot, e, lenSamples, out);
    }
} gMapper;

using Rec = fake::VoiceCall;
fake::RecVoice gVoice;

// Exact piecewise-linear cycle -> sample reference.
struct Seg {
    Q c0;
    __int128 sN, sD;  // sample at c0 = sN / sD
    Q cps;
};
std::vector<Seg> gSegs;

int64_t refSample(Q q) {
    const Seg* s = &gSegs[0];
    for (const Seg& g : gSegs)
        if (!(q < g.c0)) s = &g;
    Q d = q - s->c0;
    // s->sN/s->sD + d.n/d.d * fsNum*cps.d / (fsDen*cps.n)
    __int128 n2 = (__int128)d.n * kFsNum * s->cps.d, d2 = (__int128)d.d * kFsDen * s->cps.n;
    __int128 num = s->sN * d2 + n2 * s->sD, den = s->sD * d2;
    __int128 f = num / den;
    if (num % den != 0 && num < 0) f--;
    return (int64_t)f;
}
void refReset(Q cps) {
    gSegs.clear();
    gSegs.push_back(Seg{Q{0, 1}, 0, 1, cps});
}
void refCps(Q at, Q cps) {
    const Seg& s = gSegs.back();
    Q d = at - s.c0;
    __int128 n2 = (__int128)d.n * kFsNum * s.cps.d, d2 = (__int128)d.d * kFsDen * s.cps.n;
    gSegs.push_back(Seg{at, s.sN * d2 + n2 * s.sD, s.sD * d2, cps});
}

void reset(int bufCap = 1024) {
    gLive.clear();
    memset(gStorage, 0xA5, sizeof gStorage);  // the scheduler must not rely on zeroed storage
    gS.init(&gLive, gBuf, bufCap, &gMapper, gStorage);
    gVoice = fake::RecVoice();
    refReset(Q{23, 40});
}

bool load(const char* text) {
    Error e, ce;
    gEdit.clear();
    bool ok = parseFile(gEdit, text, (int)strlen(text), e) && checkProgram(gEdit, ce);
    SEXPECT(ok, "parse %s: %s%s", text, e.msg, ce.msg);
    return ok;
}

bool evalSlot(int slot) {
    Error e;
    bool ok = gS.evaluate(gEdit, slot, e);
    SEXPECT(ok, "evaluate d%d: %s", slot + 1, e.msg);
    return ok;
}

// Run the fake interrupt to block `until`, the fake main loop every 1..maxGap
// blocks (random). `hook(block)` runs on the main loop before update().
template <class F>
void run(uint32_t until, int maxGap, F hook) {
    uint32_t next = gS.block();
    while (gS.block() < until) {
        uint32_t b = gS.block();
        if (b >= next) {
            hook(b);
            gS.update();
            next = b + 1 + (uint32_t)(rand() % maxGap);
        }
        gVoice.now = b;
        gS.tick(gVoice);
    }
}
void run(uint32_t until, int maxGap) {
    run(until, maxGap, [](uint32_t) {});
}

struct Onset {
    int slot;
    int64_t sample;
    uint8_t note;
    bool operator<(const Onset& o) const {
        return slot != o.slot ? slot < o.slot : sample != o.sample ? sample < o.sample : note < o.note;
    }
};

void refOnsetsPart(int slot, Q a, Q b, std::vector<Onset>& out);

// Onsets of slot `slot` of gEdit over [a, b), timed by the reference.
void refOnsets(int slot, Q a, Q b, std::vector<Onset>& out) {
    // quarter-cycle pieces (the arena holds 1024 events)
    for (Q s = a; s < b;) {
        Q e = qmin(b, qint(qfloor(s * qint(4)) + 1) / qint(4));
        refOnsetsPart(slot, s, e, out);
        s = e;
    }
}

void refOnsetsPart(int slot, Q a, Q b, std::vector<Onset>& out) {
    Error err;
    uint16_t expr = gEdit.at(gEdit.block[slot]).first;
    int n = queryPattern(gEdit, expr, Arc{a, b}, gRefBuf, 4096, err);
    SEXPECT(n >= 0, "reference query: %s", err.msg);
    int keyNudge = controlKey("nudge");
    for (int i = 0; i < n; i++) {
        const Event& e = gRefBuf[i];
        if (!e.hasWhole || !(e.whole.s == e.part.s)) continue;
        Entry en;
        memset(&en, 0, sizeof en);
        mapEvent(gEdit, slot, e, 0, en);
        int64_t s = refSample(e.whole.s);
        for (int c = 0; c < e.nctl; c++)
            if (e.ctl[c].key == keyNudge) s += (int64_t)(e.ctl[c].f * kFsNum / kFsDen);
        out.push_back(Onset{slot, s, en.note});
    }
}

// Compare two onset lists (sample within +-1).
bool sameOnsets(std::vector<Onset> got, std::vector<Onset> want, const char* what) {
    std::sort(got.begin(), got.end());
    std::sort(want.begin(), want.end());
    bool ok = got.size() == want.size();
    for (size_t i = 0; ok && i < got.size(); i++)
        ok = got[i].slot == want[i].slot && got[i].note == want[i].note && llabs(got[i].sample - want[i].sample) <= 1;
    if (!ok) {
        printf("  %s: got %zu onsets, want %zu\n", what, got.size(), want.size());
        for (size_t i = 0; i < std::max(got.size(), want.size()) && i < 400; i++) {
            bool g = i < got.size(), w = i < want.size();
            bool same = g && w && got[i].slot == want[i].slot && got[i].note == want[i].note &&
                        llabs(got[i].sample - want[i].sample) <= 1;
            if (same) continue;
            printf("    [%zu] got %d/%lld/%d  want %d/%lld/%d\n", i, g ? got[i].slot : -1,
                   g ? (long long)got[i].sample : -1LL, g ? got[i].note : -1, w ? want[i].slot : -1,
                   w ? (long long)want[i].sample : -1LL, w ? want[i].note : -1);
            break;
        }
    }
    SEXPECT(ok, "%s: onsets differ", what);
    return ok;
}

std::vector<Onset> played(int64_t from, int64_t to) {
    std::vector<Onset> v;
    for (const Rec& r : gVoice.on)
        if (r.sample() >= from && r.sample() < to) v.push_back(Onset{r.slot, r.sample(), r.note});
    return v;
}

// ---- tests ---------------------------------------------------------------------

void testConversion() {
    reset();
    int bad = 0, badInv = 0;
    for (int i = 0; i < 20000; i++) {
        static const int dens[] = {1, 2, 3, 4, 5, 7, 8, 12, 16, 24, 48, 64, 96, 256, 1024};
        int32_t d = dens[rand() % 15];
        Q q = qmake(rand() % (100000 * d), d);  // up to 100k cycles (~2 days)
        int64_t s = gS.sampleAt(q), r = refSample(q);
        if (llabs(s - r) > 1) {
            if (bad++ < 5) printf("  sampleAt %d/%d: %lld want %lld\n", q.n, q.d, (long long)s, (long long)r);
        }
        Q back = gS.cycleAt(r);
        Q err = q - back;  // cycleAt rounds down to 1/4096 cycle (from the exact sample, floored)
        if (err < Q{-1, 4096} || Q{2, 4096} < err) {
            if (badInv++ < 5) printf("  cycleAt(%lld) = %d/%d, want ~%d/%d\n", (long long)r, back.n, back.d, q.n, q.d);
        }
    }
    SEXPECT(bad == 0, "sampleAt off by more than one sample in %d of 20000", bad);
    SEXPECT(badInv == 0, "cycleAt off in %d of 20000", badInv);
    SEXPECT(gS.window() == (Q{1, 16}), "window at cps 0.575 = %d/%d, want 1/16", gS.window().n, gS.window().d);
}

// Several slots, irregular main loop: everything plays exactly as queried.
void testPlayback() {
    reset();
    if (!load("d1 $ s \"bd*4 [sd cp]\" # n \"<0 2>\"\n"
              "d2 $ s \"hh*8\" # pan sine\n"
              "d3 $ every 3 (fast 2) $ s \"arpy*3\" # n \"0 .. 2\"\n"
              "d4 $ s \"bd? sd*3 ~ [~ cp]\" # nudge 0.01\n"
              "d9 $ n \"c'maj e4\" # s \"synth\" # legato 1\n"))
        return;
    const int slots[] = {0, 1, 2, 3, 8};
    for (int s : slots) evalSlot(s);
    const Q from = Q{1, 1}, to = Q{9, 1};
    uint32_t end = (uint32_t)(refSample(to) / kBlockSamples) + 20;
    run(end, 40);
    std::vector<Onset> want;
    for (int s : slots) refOnsets(s, from, to, want);
    sameOnsets(played(refSample(from) - 1, refSample(to) - 1), want, "5 slots, 8 cycles");
    SEXPECT(played(0, refSample(from) - 1).empty(), "notes before the launch cycle");
    int late = 0;
    std::map<int, int64_t> last;
    bool mono = true;
    for (const Rec& r : gVoice.on) {
        late += r.late != 0;
        if (last.count(r.slot) && r.sample() < last[r.slot]) mono = false;
        last[r.slot] = r.sample();
    }
    SEXPECT(late == 0, "%d notes late (4 sample slots never hit the cap)", late);
    SEXPECT(mono, "a slot's notes played out of order");
    SEXPECT(gS.stats().dropped == 0 && gS.stats().skips == 0, "dropped %u skips %u", gS.stats().dropped,
            gS.stats().skips);
    // synth, legato 1: each note gets its noteOff after one event length
    int offs9 = 0;
    for (const Rec& r : gVoice.off) offs9 += r.slot == 8;
    int ons9 = 0;
    for (const Rec& r : gVoice.on) ons9 += r.slot == 8;
    SEXPECT(offs9 >= ons9 - 4 && offs9 <= ons9, "d9: %d noteOns, %d noteOffs", ons9, offs9);
}

// update() every block (like the device main loop): most calls return at
// once, and nothing is lost or late; an evaluate during the idle stretch
// still switches on time.
void testIdleUpdates() {
    reset();
    if (!load("d1 $ s \"bd*4\"\nd2 $ s \"hh*8\"\nd9 $ n \"0 7\" # s \"synth\" # legato 0.5\n")) return;
    evalSlot(0);
    evalSlot(8);
    const uint32_t mid = (uint32_t)(refSample(Q{5, 2}) / kBlockSamples);
    run((uint32_t)(refSample(Q{7, 1}) / kBlockSamples) + 20, 1, [&](uint32_t b) {
        if (b == mid) evalSlot(1);  // d2 joins at cycle 3
    });
    std::vector<Onset> want;
    refOnsets(0, Q{1, 1}, Q{7, 1}, want);
    refOnsets(8, Q{1, 1}, Q{7, 1}, want);
    refOnsets(1, Q{3, 1}, Q{7, 1}, want);
    sameOnsets(played(0, refSample(Q{7, 1}) - 1), want, "update() every block");
    int late = 0;
    for (const Rec& r : gVoice.on) late += r.late != 0;
    SEXPECT(late == 0, "%d notes late", late);
    const SchedulerStats& st = gS.stats();
    uint32_t calls = (uint32_t)(refSample(Q{7, 1}) / kBlockSamples);
    SEXPECT(st.idleUpdates > calls * 9 / 10, "only %u of ~%u update() calls returned at once", st.idleUpdates,
            calls);
}

// Follow mode, update() every block with the host's ticks from `from` on: most calls return at once, and every
// onset of bd*4 plays, at any tick count a 64-bit clock can reach.
void testFollowIdle() {
    for (int64_t from : {(int64_t)0, ((int64_t)1 << 31) + 9216, ((int64_t)1 << 32) + 9216 * 3}) {
        reset();
        gS.setSampleRate(kFsNum, kFsDen);
        gS.setFollow();
        if (!load("d1 $ s \"bd*4\"\n")) return;
        evalSlot(0);
        const float bpm = 120;
        const double step = bpm / 240 * kTicksPerCycle * kBlockSamples * kFsDen / kFsNum;
        const int blocks = (int)(4 * kTicksPerCycle / step);
        double pos = (double)from;
        gS.tickFollow(gVoice, Transport{true, from, bpm});
        gS.resetStats();
        for (int i = 0; i < blocks; i++) {
            gS.update();
            pos += step;
            gVoice.now = gS.block();
            gS.tickFollow(gVoice, Transport{true, (int64_t)pos, bpm});
        }
        const uint32_t idle = gS.stats().idleUpdates;
        SEXPECT(idle > (uint32_t)blocks * 9 / 10, "from tick %lld: only %u of %d update() calls returned at once",
                (long long)from, idle, blocks);
        SEXPECT(gVoice.on.size() >= 15 && gVoice.on.size() <= 17, "from tick %lld: %zu notes in 4 cycles",
                (long long)from, gVoice.on.size());
    }
}

// 8 slots with samples hitting together: at most 4 starts per block, the rest one
// block later, fairly; synth notes never wait.
void testNoteStartCap() {
    reset();
    std::string text;
    for (int i = 1; i <= 12; i++) text += "d" + std::to_string(i) + (i <= 8 ? " $ s \"bd*4\"\n" : " $ s \"synth*4\"\n");
    if (!load(text.c_str())) return;
    for (int i = 0; i < 12; i++) evalSlot(i);
    uint32_t end = (uint32_t)(refSample(Q{17, 1}) / kBlockSamples);
    run(end, 30);
    std::map<uint32_t, int> perBlock;
    int lateCount[16] = {0}, total[16] = {0};
    uint32_t maxLate = 0;
    bool synthLate = false;
    for (const Rec& r : gVoice.on) {
        if (r.slot < 8) {
            perBlock[r.at]++;
            lateCount[r.slot] += r.late > 0;
            total[r.slot]++;
            maxLate = std::max(maxLate, r.late);
        } else if (r.late) {
            synthLate = true;
        }
    }
    int maxPer = 0;
    for (auto& kv : perBlock) maxPer = std::max(maxPer, kv.second);
    SEXPECT(maxPer <= 4, "%d sample note starts in one block", maxPer);
    SEXPECT(maxLate == 1, "max lateness %u blocks, want 1", maxLate);
    SEXPECT(!synthLate, "synth notes were held back");
    SEXPECT(total[0] == 64, "slot 1 played %d notes, want 64", total[0]);
    for (int i = 0; i < 8; i++)
        SEXPECT(lateCount[i] > total[i] / 5 && lateCount[i] < total[i] * 4 / 5,
                "slot %d late %d of %d times (round robin)", i + 1, lateCount[i], total[i]);
}

// Re-evaluating switches exactly at the launch time; nothing lost or doubled.
void testSwitch() {
    struct Mode {
        const char* code;
        int k;  // 0 = d1 $, >0 jumpMod k, <0 jumpIn -k
    } modes[] = {{"d1 $ s \"sd*16\"\n", 0},
                 {"jumpMod 1 4 $ s \"sd*16\"\n", 4},
                 {"jumpIn 1 2 $ s \"sd*16\"\n", -2}};
    for (const Mode& m : modes) {
        for (int rep = 0; rep < 12; rep++) {
            reset();
            if (!load("d1 $ s \"bd*16\"\n")) return;
            evalSlot(0);
            // evaluate at a random time in cycle [2, 4)
            int64_t s0 = refSample(Q{2, 1}), s1 = refSample(Q{4, 1});
            uint32_t evalBlock = (uint32_t)((s0 + rand() % (s1 - s0)) / kBlockSamples);
            if (rep == 0) evalBlock = (uint32_t)(refSample(Q{3, 1}) / kBlockSamples) - 1;  // just before a cycle
            Q sw{0, 1};
            bool done = false;
            run(evalBlock + 1, 25, [&](uint32_t b) {
                if (done || b < evalBlock) return;
                done = true;
                // the launch time, from the exact block time
                Q nowC = gS.cycleAt((int64_t)b * kBlockSamples);
                int64_t f = qfloor(nowC);
                if (m.k == 0) sw = qint(f + 1);
                else if (m.k > 0) sw = qint((f / m.k + 1) * m.k);
                else sw = qint((qint(f) == nowC ? f : f + 1) - m.k);
                load(m.code);
                evalSlot(0);
            });
            if (!done) {  // the main loop skipped past evalBlock
                Q nowC = gS.cycleAt((int64_t)gS.block() * kBlockSamples);
                int64_t f = qfloor(nowC);
                sw = m.k == 0 ? qint(f + 1) : m.k > 0 ? qint((f / m.k + 1) * m.k)
                                                     : qint((qint(f) == nowC ? f : f + 1) - m.k);
                load(m.code);
                evalSlot(0);
            }
            Q endC = sw + qint(2);
            run((uint32_t)(refSample(endC) / kBlockSamples) + 10, 25);
            std::vector<Onset> want;
            if (!load("d1 $ s \"bd*16\"\n")) return;
            refOnsets(0, Q{1, 1}, sw, want);
            load(m.code);
            refOnsets(0, sw, endC, want);
            char what[64];
            snprintf(what, sizeof what, "switch k=%d at %d/%d", m.k, sw.n, sw.d);
            if (!sameOnsets(played(0, refSample(endC) - 1), want, what)) return;
        }
    }
}

// cps change mid-pattern: no gap, no duplicate, new tempo from the anchor.
void testCps() {
    reset();
    if (!load("d1 $ s \"bd*8\"\nd2 $ s \"hh*3\"\n")) return;
    evalSlot(0);
    evalSlot(1);
    uint32_t at = (uint32_t)(refSample(Q{33, 10}) / kBlockSamples);
    run(at, 20);
    gS.setCps(Q{1, 1});
    Q t = gS.anchorCycle();
    SEXPECT(t > gS.cycleAt((int64_t)at * kBlockSamples), "cps change at %d/%d is in the past", t.n, t.d);
    refCps(t, Q{1, 1});
    Q endC{10, 1};
    run((uint32_t)(refSample(endC) / kBlockSamples) + 10, 20);
    std::vector<Onset> want;
    refOnsets(0, Q{1, 1}, endC, want);
    refOnsets(1, Q{1, 1}, endC, want);
    sameOnsets(played(0, refSample(endC) - 1), want, "cps 0.575 -> 1");
    SEXPECT(gS.window() == (Q{1, 8}), "window at cps 1 = %d/%d, want 1/8", gS.window().n, gS.window().d);

    // two quick changes: the second waits for the first
    gS.setCps(Q{1, 2});
    Q t1 = gS.anchorCycle();
    refCps(t1, Q{1, 2});
    gS.setCps(Q{3, 4});
    run((uint32_t)(refSample(t1) / kBlockSamples) + 2, 20);
    gS.update();
    Q t2 = gS.anchorCycle();
    SEXPECT(t1 < t2, "second cps change at %d/%d, first at %d/%d", t2.n, t2.d, t1.n, t1.d);
    refCps(t2, Q{3, 4});
    Q end2 = t2 + qint(3);
    run((uint32_t)(refSample(end2) / kBlockSamples) + 10, 20);
    want.clear();
    refOnsets(0, Q{1, 1}, end2, want);
    refOnsets(1, Q{1, 1}, end2, want);
    sameOnsets(played(0, refSample(end2) - 1), want, "cps 1 -> 0.5 -> 0.75");
}

// Main loop stalls: short ones are covered by the lookahead; long ones drop
// what can't play in time and resume on the grid.
void testStall() {
    reset();
    if (!load("d1 $ s \"hh*16\"\n")) return;
    evalSlot(0);
    const uint32_t blocksPerMs100 = (uint32_t)(0.1 * kFsNum / kFsDen / kBlockSamples);  // ~34
    uint32_t a = (uint32_t)(refSample(Q{2, 1}) / kBlockSamples);
    run(a, 20);
    // 100 ms stall: nothing lost
    for (uint32_t i = 0; i < blocksPerMs100; i++) {
        gVoice.now = gS.block();
        gS.tick(gVoice);
    }
    Q mid{4, 1};
    run((uint32_t)(refSample(mid) / kBlockSamples), 20);
    std::vector<Onset> want;
    refOnsets(0, Q{1, 1}, mid, want);
    sameOnsets(played(0, refSample(mid) - 1), want, "100 ms stall");
    SEXPECT(gS.stats().dropped == 0 && gS.stats().skips == 0, "100 ms stall: dropped %u skips %u",
            gS.stats().dropped, gS.stats().skips);
    // 2 s stall
    uint32_t stallFrom = gS.block();
    for (uint32_t i = 0; i < blocksPerMs100 * 20; i++) {
        gVoice.now = gS.block();
        gS.tick(gVoice);
    }
    uint32_t stallTo = gS.block();
    Q endC{9, 1};
    run((uint32_t)(refSample(endC) / kBlockSamples), 20);
    SEXPECT(gS.stats().skips >= 1, "2 s stall: no horizon skip");
    // every note played is on the grid and on time, once
    std::vector<Onset> grid;
    refOnsets(0, Q{1, 1}, endC, grid);
    std::map<int64_t, int> onGrid;
    for (const Onset& o : grid) onGrid[o.sample] = 0;
    int off = 0, dup = 0, tooLate = 0;
    for (const Rec& r : gVoice.on) {
        auto it = onGrid.lower_bound(r.sample() - 1);
        if (it == onGrid.end() || llabs(it->first - r.sample()) > 1) off++;
        else if (it->second++) dup++;
        if (r.late > 7) tooLate++;
    }
    SEXPECT(off == 0 && dup == 0 && tooLate == 0, "2 s stall: %d off-grid, %d doubled, %d too late", off, dup,
            tooLate);
    // nothing missing outside the stall (+ lookahead + window)
    int missing = 0;
    int64_t gapFrom = (int64_t)stallFrom * kBlockSamples, gapTo = (int64_t)(stallTo + 2) * kBlockSamples;
    for (auto& kv : onGrid)
        if (!kv.second && (kv.first < gapFrom || kv.first >= gapTo)) missing++;
    SEXPECT(missing == 0, "2 s stall: %d notes missing outside the stall", missing);
}

// Denser than a ring holds per window: windows split, the slot waits for
// room, nothing is lost or overwritten.
void testDense() {
    reset();
    if (!load("setcps 1\nd1 $ s \"bd*1024\"\n")) return;
    gS.setCps(Q{1, 1});
    refCps(gS.anchorCycle(), Q{1, 1});
    evalSlot(0);
    Q endC{4, 1};
    run((uint32_t)(refSample(endC) / kBlockSamples) + 10, 5);
    std::vector<Onset> want;
    refOnsets(0, Q{1, 1}, endC, want);
    sameOnsets(played(0, refSample(endC) - 1), want, "bd*1024 at cps 1");
    SEXPECT(gS.stats().splits > 0, "no window splits");
    SEXPECT(gS.stats().dropped == 0, "dense: %u dropped", gS.stats().dropped);
}

// Mono slots: of several starts due in one block only the last sample plays;
// synth notes all play.
void testMono() {
    reset();
    gS.setMonoSlots(true);
    if (!load("d1 $ s \"bd*1024\"\nd9 $ s \"synth*1024\"\n")) return;
    evalSlot(0);
    evalSlot(8);
    Q endC{3, 1};
    run((uint32_t)(refSample(endC) / kBlockSamples) + 10, 5);
    std::vector<Onset> ref;
    refOnsets(0, Q{1, 1}, endC, ref);
    std::sort(ref.begin(), ref.end());
    std::vector<Onset> want;  // last onset per block
    for (size_t i = 0; i < ref.size(); i++)
        if (i + 1 == ref.size() || ref[i + 1].sample / kBlockSamples != ref[i].sample / kBlockSamples)
            want.push_back(ref[i]);
    std::vector<Onset> got, synth;
    for (const Onset& o : played(0, refSample(endC) - 1)) (o.slot == 0 ? got : synth).push_back(o);
    sameOnsets(got, want, "mono bd*1024");
    SEXPECT(want.size() < ref.size() * 3 / 4, "test pattern too sparse (%zu of %zu)", want.size(), ref.size());
    std::vector<Onset> wantSynth;
    refOnsets(8, Q{1, 1}, endC, wantSynth);
    sameOnsets(synth, wantSynth, "synth slot not mono");
    SEXPECT(gS.stats().superseded >= ref.size() - want.size(), "superseded %u, want >= %zu", gS.stats().superseded,
            ref.size() - want.size());
    SEXPECT(gS.stats().dropped == 0 && gS.stats().capped == 0, "mono: dropped %u capped %u", gS.stats().dropped,
            gS.stats().capped);
}

// N players per sample slot: of the starts due in one block the last N play;
// noteOffs of overlapping notes stay pending and come back with their
// noteOn's tag (players 1: a new note cancels them, as before).
void testPlayers() {
    reset();
    gS.setSlotPlayers(3);
    if (!load("d1 $ s \"bd*4096\"\n")) return;  // ~7 starts per block
    evalSlot(0);
    Q endC{3, 1};
    run((uint32_t)(refSample(endC) / kBlockSamples) + 10, 5);
    std::vector<Onset> ref;  // one cycle past the end: starts there supersede in the last block
    refOnsets(0, Q{1, 1}, Q{4, 1}, ref);
    std::sort(ref.begin(), ref.end());
    std::vector<Onset> want;  // last 3 onsets per block
    for (size_t i = 0; i < ref.size(); i++) {
        int later = 0;
        for (size_t j = i + 1; j < ref.size() && ref[j].sample / kBlockSamples == ref[i].sample / kBlockSamples; j++)
            later++;
        if (later < 3 && ref[i].sample < refSample(endC) - 1) want.push_back(ref[i]);
    }
    run((uint32_t)(refSample(Q{4, 1}) / kBlockSamples), 5);
    ref.erase(std::remove_if(ref.begin(), ref.end(), [&](const Onset& o) { return o.sample >= refSample(endC) - 1; }),
              ref.end());
    sameOnsets(played(0, refSample(endC) - 1), want, "3 players bd*4096");
    SEXPECT(want.size() < ref.size() * 3 / 4, "test pattern too sparse (%zu of %zu)", want.size(), ref.size());
    SEXPECT(gS.stats().superseded >= ref.size() - want.size(), "superseded %u, want >= %zu", gS.stats().superseded,
            ref.size() - want.size());

    // each start's own voices: 1 -> only the last per block, 2 -> last 2
    for (int v : {1, 2}) {
        reset();
        gS.setSlotPlayers(3);
        std::string code = "d1 $ s \"bd*1536\" # voices " + std::to_string(v) + "\n";
        if (!load(code.c_str())) return;
        evalSlot(0);
        run((uint32_t)(refSample(Q{4, 1}) / kBlockSamples), 5);
        std::vector<Onset> r2;
        refOnsets(0, Q{1, 1}, Q{4, 1}, r2);
        std::sort(r2.begin(), r2.end());
        std::vector<Onset> w2;
        for (size_t i = 0; i < r2.size(); i++) {
            int later = 0;
            for (size_t j = i + 1; j < r2.size() && r2[j].sample / kBlockSamples == r2[i].sample / kBlockSamples; j++)
                later++;
            if (later < v && r2[i].sample < refSample(endC) - 1) w2.push_back(r2[i]);
        }
        std::vector<Onset> g2 = played(0, refSample(endC) - 1);
        sameOnsets(g2, w2, v == 1 ? "3 players, voices 1" : "3 players, voices 2");
    }

    // overlapping notes: every noteOff, with its own note's tag, once
    for (int players : {3, 1}) {
        reset();
        gS.setSlotPlayers(players);
        if (!load("d1 $ n \"0 1 2 3\" # s \"arpy\" # legato 2.5\n")) return;
        evalSlot(0);
        run((uint32_t)(refSample(Q{6, 1}) / kBlockSamples), 5);
        std::vector<uint16_t> seen;
        int wrong = 0;
        for (const Rec& o : gVoice.off) {
            bool ok = false;
            for (const Rec& n : gVoice.on)
                if (n.tag == o.tag && n.note == o.note && n.slot == o.slot) ok = true;
            if (!ok) wrong++;
            seen.push_back(o.tag);
        }
        std::sort(seen.begin(), seen.end());
        const bool dup = std::adjacent_find(seen.begin(), seen.end()) != seen.end();
        SEXPECT(!wrong && !dup, "players %d: %d noteOffs with a wrong tag, duplicates %d", players, wrong, (int)dup);
        const size_t ons = gVoice.on.size(), offs = gVoice.off.size();
        if (players == 3)
            SEXPECT(ons >= 16 && offs + 3 >= ons, "3 players: %zu notes, only %zu noteOffs", ons, offs);
        else
            SEXPECT(offs <= 1, "1 player: %zu noteOffs (a new note cancels them)", offs);
    }
}

// Mute: a muted slot's notes don't play but its timing goes on (after
// unmuting, notes are exactly where the reference has them); others play.
void testMute() {
    reset();
    if (!load("d1 $ s \"bd*4\"\nd2 $ s \"hh*8\"\n")) return;
    evalSlot(0);
    evalSlot(1);
    const uint32_t c2 = (uint32_t)(refSample(Q{2, 1}) / kBlockSamples);
    const uint32_t c3 = (uint32_t)(refSample(Q{3, 1}) / kBlockSamples);
    run(c2, 5);
    gS.setMuted(0, true);
    SEXPECT(gS.muted(0) && !gS.muted(1), "mute flags");
    run(c3, 5);
    gS.setMuted(0, false);
    run((uint32_t)(refSample(Q{5, 1}) / kBlockSamples), 5);
    std::vector<Onset> want, got, ref;
    refOnsets(0, Q{1, 1}, Q{5, 1}, ref);
    for (const Onset& o : ref) {
        const int64_t blk = o.sample / kBlockSamples;
        if (o.slot == 0 && blk >= c2 && blk < c3) continue;  // muted cycle(s)
        if (o.sample < refSample(Q{5, 1}) - 1) want.push_back(o);
    }
    std::vector<Onset> d2ref;
    refOnsets(1, Q{1, 1}, Q{5, 1}, d2ref);
    for (const Onset& o : d2ref)
        if (o.sample < refSample(Q{5, 1}) - 1) want.push_back(o);
    std::sort(want.begin(), want.end());
    got = played(0, refSample(Q{5, 1}) - 1);
    std::sort(got.begin(), got.end());
    sameOnsets(got, want, "d1 muted for a cycle, d2 throughout");
    SEXPECT(gS.stats().muted >= 3, "muted starts counted: %u", gS.stats().muted);
    gS.unmuteAll();
    SEXPECT(!gS.muted(0) && !gS.muted(1), "unmuteAll");
}

void testHushAndErrors() {
    reset();
    if (!load("d1 $ s \"bd*8\"\nd9 $ n \"0 3\" # s \"synth\" # legato 2\n")) return;
    evalSlot(0);
    evalSlot(8);
    uint32_t h = (uint32_t)(refSample(Q{5, 2}) / kBlockSamples);
    run(h, 10);
    gS.hush();
    size_t before = gVoice.on.size();
    run(h + 2000, 10);
    SEXPECT(gVoice.on.size() == before, "%zu notes after hush", gVoice.on.size() - before);
    SEXPECT(gVoice.allOffs == 1, "allOff called %d times", gVoice.allOffs);
    SEXPECT(!gS.playing(0) && !gS.playing(8), "slots still playing after hush");

    // silence switches like an evaluation: notes until the next cycle
    reset();
    if (!load("d1 $ s \"bd*8\"\n")) return;
    evalSlot(0);
    uint32_t sb = (uint32_t)(refSample(Q{21, 10}) / kBlockSamples);
    run(sb, 10);
    gS.silence(0);
    run(sb + 3000, 10);
    std::vector<Onset> want;
    refOnsets(0, Q{1, 1}, Q{3, 1}, want);
    sameOnsets(played(0, 1LL << 40), want, "silence at 2.1");

    // a query that can't fit even the smallest window fails the slot only
    reset(8);
    if (!load("d1 $ s \"bd*16384\"\nd2 $ s \"sd\"\n")) return;
    evalSlot(0);
    evalSlot(1);
    run((uint32_t)(refSample(Q{3, 1}) / kBlockSamples), 10);
    SEXPECT(gS.error(0) != nullptr, "dense slot with a tiny buffer did not fail");
    SEXPECT(gS.error(1) == nullptr, "d2 failed too");
    int sd = 0;
    for (const Rec& r : gVoice.on) sd += r.slot == 1;
    SEXPECT(sd == 2, "d2 played %d notes, want 2", sd);
}

}  // namespace

// Lit steps (device highlighting): every played entry leaves a record of
// its event's source steps (live node ids), in play order; the ring keeps
// the latest kLitRing when nobody takes them.
void testLit() {
#if TC_EVENT_SRC
    reset();
    static uint16_t litSrc[Scheduler::kLitSrcWords];
    static LitRecord litRing[kLitRing];
    memset(litSrc, 0x5A, sizeof litSrc);  // must not rely on zeroed storage
    gS.setLitStorage(litSrc, litRing);
    // d3's layers come out of the query out of time order (1 1 5 -> 1 5 1):
    // the sort must carry each entry's steps along
    if (!load("d1 $ s \"bd sd\" # n \"0 1\"\n"
              "d2 $ s \"hh*4\"\n"
              "d3 $ n \"[1*2, 5]\" # s \"arpy\"\n"))
        return;
    uint16_t root[3] = {0, 0, 0};
    Error e;
    SEXPECT(gS.evaluate(gEdit, 0, e, &root[0]) && gS.evaluate(gEdit, 1, e, &root[1]) &&
                gS.evaluate(gEdit, 2, e, &root[2]),
            "evaluate: %s", e.msg);
    uint16_t atoms[3][16];
    int na[3];
    for (int s = 0; s < 3; s++) na[s] = atomOrder(gLive, root[s], atoms[s], 16);
    SEXPECT(na[0] == 4 && na[1] == 2, "atoms: d1 %d (want 4), d2 %d (want 2: hh, 4)", na[0], na[1]);
    auto idx = [&](int s, uint16_t node) {
        for (int k = 0; k < na[s]; k++)
            if (atoms[s][k] == node) return k;
        return -1;
    };
    std::vector<LitRecord> got;
    const uint32_t end = (uint32_t)(refSample(Q{6, 1}) / kBlockSamples);
    run(end, 30, [&](uint32_t) {
        LitRecord buf[64];
        int n;
        while ((n = gS.takeLit(buf, 64)) > 0) got.insert(got.end(), buf, buf + n);
    });
    LitRecord buf[64];
    int n;
    while ((n = gS.takeLit(buf, 64)) > 0) got.insert(got.end(), buf, buf + n);
    SEXPECT(got.size() == gVoice.on.size(), "%zu lit records for %zu notes", got.size(), gVoice.on.size());
    int bad = 0, k1 = 0;
    std::map<int, int> noteOf;
    for (size_t i = 0; i < got.size() && i < gVoice.on.size(); i++) {
        const LitRecord& l = got[i];
        const Rec& r = gVoice.on[i];
        const int slot = l.slotAndCount >> 4, n = l.slotAndCount & 15;
        bool ok = slot == r.slot && l.block == r.block;
        if (slot == 0) {  // bd / sd with 0 / 1, alternating
            ok = ok && n == 2 && idx(0, l.src[0]) == k1 % 2 && idx(0, l.src[1]) == 2 + k1 % 2;
            k1++;
        } else if (slot == 1) {
            ok = ok && n == 1 && idx(1, l.src[0]) == 0;
        } else {  // d3: a step's number always plays the same note
            ok = ok && slot == 2 && n >= 1 && gLive.at(l.src[0]).kind == Kind::MNum;
            const int v = ok ? (int32_t)gLive.at(l.src[0]).a : 0;
            if (ok && noteOf.count(v)) ok = noteOf[v] == r.note;
            if (ok) noteOf[v] = r.note;
        }
        if (!ok && bad++ < 3)
            printf("  lit %zu: slot %d block %u n %d src %d (%s %d) %d (%s %d) (note: slot %d block %u note %d)\n", i,
                   slot, l.block, n, l.src[0], kindName(gLive.at(l.src[0]).kind), (int32_t)gLive.at(l.src[0]).a,
                   l.src[1], kindName(gLive.at(l.src[1]).kind), (int32_t)gLive.at(l.src[1]).a, r.slot, r.block, r.note);
    }
    SEXPECT(bad == 0, "%d lit records don't match their notes", bad);
    // nobody takes them: the latest kLitRing stay
    gVoice.on.clear();
    run((uint32_t)(refSample(Q{60, 1}) / kBlockSamples), 30);
    got.clear();
    while ((n = gS.takeLit(buf, 64)) > 0) got.insert(got.end(), buf, buf + n);
    SEXPECT(gVoice.on.size() > (size_t)kLitRing, "only %zu notes for the overrun test", gVoice.on.size());
    SEXPECT(got.size() == (size_t)kLitRing && got.back().block == gVoice.on.back().block,
            "overrun: %zu records (want %d), last block %u (want %u)", got.size(), kLitRing,
            got.empty() ? 0 : got.back().block, gVoice.on.empty() ? 0 : gVoice.on.back().block);
#endif
}

void testScheduler(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    int f0 = fail;
    srand(1234);
    testConversion();
    testPlayback();
    testNoteStartCap();
    testSwitch();
    testCps();
    testStall();
    testDense();
    testMono();
    testPlayers();
    testMute();
    testIdleUpdates();
    testFollowIdle();
    testHushAndErrors();
    testLit();
    printf("scheduler: %s\n", fail == f0 ? "ok" : "FAILED");
}
