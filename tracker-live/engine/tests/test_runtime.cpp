// SPDX-License-Identifier: GPL-3.0-or-later
// The live runtime (engine/live/runtime.h) in time with a fake sequencer: evaluation, status, fallback, synth loads,
// tracks, warnings, lit steps.
#include <math.h>
#include <stdio.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <set>
#include <string>
#include <vector>

#include "fakes.h"

using namespace tc;

namespace {

int *gPassP, *gFailP;

#define REXPECT(cond, ...)                              \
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

uint32_t fnv(const std::string& s) {
    uint32_t h = 2166136261u;
    for (char c : s) h = (h ^ (uint8_t)c) * 16777619u;
    return h;
}

fake::FakeHost gHost;
fake::Sequencer gSeq;
tl::Runtime gR;
fake::Recorder gRec;
using fake::Changed;
using fake::Lit;
using fake::Played;
using fake::Warned;

// The synths the tests load into: the last two of my-settings.h's.
constexpr int kA = tl::VoicePool::kMaxSynths - 1, kB = kA - 1;
static_assert(kB >= 1, "the synth tests use synths 1, kB + 1 and kA + 1");
const std::string kSynA = "syn" + std::to_string(kA + 1), kSynB = "syn" + std::to_string(kB + 1);
std::string synth(int slot, const std::string& rest) { return "synth " + std::to_string(slot + 1) + rest; }

// Three samples, three patches on the card, my-settings.h's synth slots, all empty.
void resetHost() {
    gHost.reset();
    gHost.instruments = {fake::sample("kick.wav"), fake::sample("snare.wav"), fake::sample("hat.wav")};
    gHost.patches = {{"FAT", "Glass Pad", tl::kMyVoicesPerSynth}, {"VAP", "Glass Pad", 2}, {"ACD", "Acid", tl::kMyVoicesPerSynth}};
    gHost.synths.assign(tl::VoicePool::kMaxSynths, tl::SynthState{});
}

uint32_t now() { return gR.nowMs(); }
uint32_t msOf(uint32_t block) { return (uint32_t)((uint64_t)block * tc::kBlockSamples * 1000 / tl::kSampleRate); }

// The sequencer plays from tick 0 at the project's tempo.
void startHost(int tracks = 8) {  // keeps what the host has
    gSeq = fake::Sequencer();
    gSeq.bpm = gHost.bpm;
    gRec = fake::Recorder(&gR, &gSeq);
    gR.init(&gHost, &gRec, &gRec, tracks, fake::hooks(), fake::pools().storage());
}
void start(int tracks = 8) {
    resetHost();
    startHost(tracks);
}

void pass() {
    gR.update();
    gSeq.bpm = gHost.bpm;
    gSeq.tick(gR);
}
void runTo(uint32_t ms) {
    while ((int32_t)(now() - ms) < 0) pass();
}
void run(uint32_t ms) { runTo(now() + ms); }

tl::EvalResult eval(const std::string& t) { return gR.eval(t.c_str(), (int)t.size()); }
// Cycle n starts at n * 1000 ms.
void startOneHz(int tracks = 8) {
    start(tracks);
    REXPECT(eval("setcps 1").ok && gHost.bpm == 240, "setcps 1");
    runTo(200);
}
bool good(const std::string& t) {
    const tl::EvalResult r = eval(t);
    REXPECT(r.ok, "%s: %s %s", t.c_str(), r.code ? r.code : "-", r.msg);
    return r.ok;
}
std::string textAt(const std::string& t, SrcRange r) {
    if (r.start < 0 || r.end <= r.start || r.end > (int)t.size()) return "<bad range>";
    return t.substr((size_t)r.start, (size_t)(r.end - r.start));
}

const char* const kLate = "d1 $ n \"<0 0 0 0 0 0 c'mni7>\" # s \"snare\"";  // fails in cycle 6 mod 7 of its own

// ---- evaluation -------------------------------------------------------------------------

void testEval() {
    start();
    runTo(100);
    const std::string t = "d1 $ s \"kick*2\"";
    const tl::EvalResult r = eval(t);
    REXPECT(r.ok && r.slot == 0 && !r.code && r.hash == fnv(t), "eval: %s", r.msg);
    REXPECT(eval("d3 $ s \"a\"").hash == fnv("d3 $ s \"a\"") && fnv("d1 $ s \"a\"") == 0x58ea5612u, "FNV-1a, as the protocol's example");
    REXPECT(gRec.slots.empty(), "no events before update(): the reply goes first");
    tl::SlotStatus s = gR.status(0);
    REXPECT(s.state == tl::SlotStatus::Queued && s.hash == 0 && s.next == r.hash && !s.muted && !s.err[0], "queued");
    runTo(3900);
    const std::vector<Changed> c = gRec.of(0);
    REXPECT(c.size() == 2 && c[0].s.state == tl::SlotStatus::Queued && c[0].s.next == r.hash && c[0].s.hash == 0,
            "%zu events for one evaluation, want 2", c.size());
    if (c.size() == 2) {
        REXPECT(c[1].s.state == tl::SlotStatus::Playing && c[1].s.hash == r.hash && c[1].s.next == 0, "playing");
        // cycle 1 at 0.5 cycles per second, the project's 120 BPM
        REXPECT(c[1].ms >= 2000 && c[1].ms <= 2006, "playing from %u ms, the cycle starts at 2000", c[1].ms);
    }
    REXPECT(gRec.notes.size() == 2 && gRec.notes[0].slot == 0 && gRec.notes[0].chan == 0, "%zu notes", gRec.notes.size());
}

void testRejected() {
    const std::string old = "d1 $ s \"kick*8\"";
    startOneHz();
    good(old);
    runTo(6000);
    const std::vector<Played> want = gRec.notes;
    const struct {
        const char *text, *code, *at;
    } cases[] = {
        {"d1 $ s \"a", "syntax", "\""},
        {"d1 $ fast \"x\" $ s \"kick\"", "check", nullptr},
        {"d1 $ fats", "check", "fats"},
        {"-- é\nd1 $ fats 2 $ s \"kick\"", "check", "fats"},
        {"d1 $ s \"kick\" é", "syntax", "é"},
        {"d1 $ s \"kick\" # ??", nullptr, nullptr},
        {"d1 $ s \"kick\" # midichan 1", "check", "midichan"},
        {"d1 $ s \"kick\"\n\nd2 $ s \"snare\"", "syntax", "d2 $ s \"snare\""},
        {"d1 $ s \"kick\"\nd2 $ s \"snare\"\nd3 $ s \"hat\"", "syntax", "d2 $ s \"snare\""},
        {"hush", "syntax", "hush"},
        {"d17 $ s \"a\"", "syntax", "d17"},
        {"jumpMod 1 0 $ s \"a\"", "syntax", "jumpMod"},
        {"once $ s \"a\"", "syntax", "once"},
        {"d1 $", "syntax", nullptr},
        {"setcps 0", "check", "0"},
        {"setcps (-1)", "check", nullptr},
        {"setcps 120", "check", "120"},
        {"setcps 0.00001", "check", "0.00001"},
        {"setcps \"~\"", "check", nullptr},
        {"setcps ??", nullptr, nullptr},
        {"setcps \"x\"", "check", nullptr},
    };
    startOneHz();
    good(old);
    runTo(2300);
    for (auto& c : cases) {
        const std::string t = c.text;
        const tl::EvalResult r = eval(t);
        REXPECT(!r.ok && r.code && (!c.code || !strcmp(r.code, c.code)), "[%s]: ok %d code %s, want %s", c.text, r.ok,
                r.code ? r.code : "-", c.code ? c.code : "any");
        REXPECT(r.msg[0] && 0 <= r.pos.start && r.pos.start < r.pos.end && r.pos.end <= (int)t.size(), "[%s]: %d:%d %s", c.text,
                r.pos.start, r.pos.end, r.msg);
        REXPECT(!c.at || textAt(t, r.pos) == c.at, "[%s]: at [%s]", c.text, textAt(t, r.pos).c_str());
        run(100);
    }
    for (const char* t : {"", "  \n\n", "-- only a comment\n"}) {
        const tl::EvalResult r = eval(t);
        REXPECT(!r.ok && r.code && !strcmp(r.code, "syntax") && r.pos.start == -1, "an empty body: %s", r.msg);
    }
    std::string big = "d1 $ s \"kick\" --";
    big.resize(tl::Runtime::kMaxBody, 'x');
    REXPECT(eval(big + "x").code && !strcmp(eval(big + "x").code, "toolong"), "a body over the limit");
    runTo(6000);
    REXPECT(gRec.notes == want, "%zu notes with rejected blocks in between, %zu without", gRec.notes.size(), want.size());
    REXPECT(gRec.of(0).size() == 2, "a rejected block doesn't change the slot: %zu events", gRec.of(0).size());
    REXPECT(good(big), "a body at the limit");
}

void testCps() {
    start();
    const tl::EvalResult r = eval("setcps 0.5");
    REXPECT(r.ok && r.cps == 0.5f && r.slot == -1 && r.hash == 0 && gR.cps() == 0.5f, "cps %f", (double)r.cps);
    const tl::EvalResult t = eval("setcps (135/60/4)");
    REXPECT(!t.ok || fabsf(t.cps - 0.5625f) < 1e-5f, "cps %f", (double)t.cps);
    good("setcps 2");
    good("setcps 0.25");  // while the first change waits
    REXPECT(gR.cps() == 0.25f, "the newest tempo counts");
}

void testClock() {
    start();
    REXPECT(gR.nowMs() == 0, "starts at 0");
    for (int i = 0; i < tl::kSampleRate; i++) pass();  // 128 samples each
    REXPECT(gR.nowMs() == 128000, "%u ms after 128 s of samples at 44.1 kHz", gR.nowMs());
}

// ---- status -----------------------------------------------------------------------------

void testReplace() {
    startOneHz();
    const std::string a = "d1 $ s \"kick*2\"", b = "jumpIn 1 2 $ s \"snare*2\"";
    good(a);
    runTo(1500);
    good(b);  // at cycle 4
    tl::SlotStatus s = gR.status(0);
    REXPECT(s.state == tl::SlotStatus::Playing && s.hash == fnv(a) && s.next == fnv(b), "a plays, b waits");
    runTo(5000);
    const std::vector<Changed> c = gRec.of(0);
    REXPECT(c.size() == 4 && c[2].s.hash == fnv(a) && c[2].s.next == fnv(b) && c[3].s.hash == fnv(b) && c[3].s.next == 0 &&
                c[3].ms >= 4000 && c[3].ms < 4006,
            "%zu events", c.size());
    // the same text again
    gRec.slots.clear();
    good(b);  // at 8
    runTo(8500);
    REXPECT(gRec.slots.size() == 2 && gRec.slots[0].s.next == fnv(b) && gRec.slots[1].s.next == 0, "the same text again: %zu events",
            gRec.slots.size());
    // replaced when the switch is queued already, but not heard yet
    runTo(8900);
    gRec.slots.clear();
    good(a);
    run(20);
    const std::string last = "d1 $ s \"hat\"";
    good(last);
    runTo(9900);
    REXPECT(gRec.slots.size() == 3 && gRec.slots[1].s.next == fnv(last) && gRec.slots[2].s.hash == fnv(last),
            "a text that was never heard never plays: %zu events", gRec.slots.size());
}

void testSilenceMuteHush() {
    startOneHz();
    const std::string a = "d1 $ s \"kick*8\"", b = "d4 $ s \"snare*8\"";
    good(a), good(b);
    runTo(1500);
    gRec.slots.clear();
    gR.mute(3, true);
    gR.mute(3, true);
    gR.mute(7, true);
    gR.update();
    REXPECT(gRec.slots.size() == 2 && gRec.slots[0].slot == 3 && gRec.slots[0].s.muted && gRec.slots[0].s.hash == fnv(b) &&
                gRec.slots[1].slot == 7 && gRec.slots[1].s.state == tl::SlotStatus::Stopped && gRec.slots[1].s.muted,
            "mute: %zu events", gRec.slots.size());
    const size_t before = gRec.notes.size();
    run(300);
    for (size_t i = before; i < gRec.notes.size(); i++) REXPECT(gRec.notes[i].slot == 0, "a muted slot plays");
    gR.unmuteAll();
    gR.update();
    REXPECT(gRec.slots.size() == 4 && !gRec.slots[2].s.muted && !gRec.slots[3].s.muted, "unmute: %zu events", gRec.slots.size());

    gRec.slots.clear();
    gR.silence(3);
    gR.silence(5);  // nothing there
    gR.update();
    REXPECT(gRec.slots.empty() && gR.status(3).hash == fnv(b), "it plays on to the end of the cycle");
    runTo(2100);
    REXPECT(gRec.slots.size() == 1 && gRec.slots[0].s.state == tl::SlotStatus::Stopped && gRec.slots[0].s.hash == 0 &&
                gRec.slots[0].ms >= 2000,
            "silence: %zu events", gRec.slots.size());
    gR.silence(3);
    run(1500);
    REXPECT(gRec.slots.size() == 1, "silence again changes nothing");

    // queued only
    good(b);
    gR.update();
    gR.silence(3);
    gR.update();
    REXPECT(gRec.slots.size() == 3 && gRec.slots[2].s.state == tl::SlotStatus::Stopped, "silence before it starts");

    gRec.slots.clear();
    good(b);
    good("jumpIn 6 9 $ s \"kick\"");
    gR.mute(0, true);
    runTo(3900);  // the switch at 4 is queued
    gRec.slots.clear();
    gR.hush();
    REXPECT(gR.status(3).state == tl::SlotStatus::Stopped && gR.status(3).next == 0, "stopped at once, for a status request too");
    gR.update();
    REXPECT(gRec.slots.size() == 3 && gRec.slots[0].slot == 0 && gRec.slots[0].s.muted && gRec.slots[1].slot == 3 && gRec.slots[2].slot == 5,
            "hush: %zu events", gRec.slots.size());
    const size_t n = gRec.notes.size();
    run(3000);
    REXPECT(gRec.notes.size() == n && gRec.ringing.empty() && gRec.slots.size() == 3, "silent after a hush");
    gR.silence(-1), gR.silence(16), gR.mute(99, true);
    REXPECT(gR.status(16).state == tl::SlotStatus::Stopped, "no such slot");
}

// ---- failures while playing -----------------------------------------------------------------

void testLateFailure() {
    startOneHz();
    const std::string old = "d1 $ s \"kick*4\"";
    good(old);
    runTo(6500);
    good(kLate);  // at 7, fails at 13
    runTo(12990);
    REXPECT(gRec.of(0).size() == 4 && !gR.status(0).err[0] && gR.status(0).hash == fnv(kLate),
            "the new version is heard up to its failure: %zu events", gRec.of(0).size());
    runTo(14990);
    const std::vector<Changed> c = gRec.of(0);
    REXPECT(c.size() == 5, "%zu events, want 5", c.size());
    const tl::SlotStatus& s = c.back().s;
    REXPECT(s.state == tl::SlotStatus::Playing && s.hash == fnv(old) && s.next == 0 && strstr(s.err, "chord") &&
                s.errHash == fnv(kLate) && textAt(kLate, s.errPos) == "c'mni7",
            "err \"%s\" at [%s]", s.err, textAt(kLate, s.errPos).c_str());
    REXPECT(c.back().ms >= 13000 && c.back().ms < 13006, "reported at %u ms", c.back().ms);
    int kicks = 0;
    for (const Played& p : gRec.notes) kicks += p.chan == 0 && msOf(p.at) >= 12990;
    REXPECT(kicks == 8, "%d notes of the old version in two cycles", kicks);

    // a rejected block keeps the error, an accepted one clears it
    eval("d1 $ fats");
    REXPECT(gR.status(0).err[0], "a rejected block cleared the error");
    gRec.slots.clear();
    good("jumpIn 1 8 $ s \"hat\"");
    gR.update();
    REXPECT(gRec.slots.size() == 1 && !gRec.slots[0].s.err[0] && gRec.slots[0].s.errHash == 0 && gRec.slots[0].s.errPos.start == -1 &&
                gRec.slots[0].s.hash == fnv(old),
            "an accepted one clears it");
}

// A block that fails in its first query is taken, as Tidal takes any pattern that type-checks: the slot goes back
// to the pattern before it, with the error in its status.
void testFailsAtOnce() {
    startOneHz();
    const std::string old = "d1 $ s \"kick*4\"", bad = "d1 $ n \"c'mni7 0\" # s \"kick\"";
    good(old);
    runTo(2500);
    const tl::EvalResult r = eval(bad);
    REXPECT(r.ok && r.slot == 0 && r.hash == fnv(bad), "taken: %s %s", r.code ? r.code : "-", r.msg);
    runTo(5000);
    const tl::SlotStatus s = gR.status(0);
    REXPECT(s.state == tl::SlotStatus::Playing && s.hash == fnv(old) && s.next == 0 && strstr(s.err, "chord") &&
                s.errHash == fnv(bad) && textAt(bad, s.errPos) == "c'mni7",
            "err \"%s\" at [%s]", s.err, textAt(bad, s.errPos).c_str());
    int kicks = 0;
    for (const Played& p : gRec.notes) kicks += p.chan == 0 && msOf(p.at) >= 2990 && msOf(p.at) < 4990;
    REXPECT(kicks == 8, "%d notes of the old version in two cycles", kicks);
}

uint32_t gClockUs = 0;
uint32_t clockUs() { return gClockUs++; }  // a microsecond for every look at the clock

// A pattern that would work for hours without a note ends when its notes are due, with the error in its status; the
// one before it plays on.
void testEndlessQuery() {
    resetHost();
    gSeq = fake::Sequencer();
    gSeq.bpm = gHost.bpm;
    gRec = fake::Recorder(&gR, &gSeq);
    tc::SchedulerHooks hooks = fake::hooks();
    hooks.clockUs = clockUs;
    gR.init(&gHost, &gRec, &gRec, 8, hooks, fake::pools().storage());
    good("d1 $ s \"kick*4\"");
    runTo(2500);
    const std::string endless = "d1 $ n \"[~ ~]*1000000000\" # s \"kick\"";
    good(endless);
    const uint32_t before = gClockUs;
    runTo(5000);
    const tl::SlotStatus s = gR.status(0);
    REXPECT(s.state == tl::SlotStatus::Playing && s.hash == fnv("d1 $ s \"kick*4\"") && strstr(s.err, "too much work") &&
                s.errHash == fnv(endless),
            "err \"%s\"", s.err);
    REXPECT(gClockUs - before < 2 * tc::kLookaheadUs, "%u us of queries: no shorter window after time ran out",
            (unsigned)(gClockUs - before));
}

void testFailureWithoutFallback() {
    for (int how = 0; how < 2; how++) {  // silence, hush
        startOneHz();
        good(kLate);  // at 1, fails at 6
        good("d2 $ s \"kick\"");
        runTo(7000);
        const std::vector<Changed> c = gRec.of(0);
        REXPECT(c.size() == 3 && c[2].s.state == tl::SlotStatus::Stopped && c[2].s.hash == 0 && c[2].s.err[0] &&
                    c[2].s.errHash == fnv(kLate) && c[2].ms >= 6000 && c[2].ms < 6006,
                "nothing to go back to: %zu events", c.size());
        how ? gR.hush() : gR.silence(0);
        run(1500);
        REXPECT(gRec.of(0).size() == 4 && !gR.status(0).err[0], "cleared by %s: %zu events", how ? "hush" : "silence", gRec.of(0).size());
    }
}

// ---- synths -----------------------------------------------------------------------------

tl::LoadResult load(int slot, int voices, const std::string& name) { return gR.loadSynth(slot, voices, name.c_str(), (int)name.size()); }
void finishLoad() { gHost.finishLoad(gR); }
std::string codeOf(const tl::LoadResult& r) { return r.code ? r.code : "started"; }

void testLoadChecks() {
    start();
    tl::LoadResult r = load(kA, 0, "glass_pad");
    REXPECT(codeOf(r) == "check" && strstr(r.msg, "fat/glass_pad") && strstr(r.msg, "vap/glass_pad"), "two engines: %s", r.msg);
    for (const char* n : {"", "nothing", "fat/acid", "x/glass_pad", "fat/", "/acid"})
        REXPECT(codeOf(load(kA, 0, n)) == "check", "[%s] isn't a patch", n);
    REXPECT(codeOf(load(kA, 0, std::string(300, 'a'))) == "check", "a long name");
    REXPECT(codeOf(load(-1, 0, "acid")) == "range" && codeOf(load(tl::VoicePool::kMaxSynths, 0, "acid")) == "range", "synth slots");
    REXPECT(codeOf(load(kA, -1, "acid")) == "range" && codeOf(load(kA, tl::kMyVoicesPerSynth + 1, "acid")) == "range", "voices");
    r = load(kA, 3, "vap/glass_pad");
    REXPECT(codeOf(r) == "range" && strstr(r.msg, "2"), "more voices than the patch has: %s", r.msg);
    gHost.perSynth = 2;
    startHost();
    r = load(kA, 3, "acid");
    REXPECT(codeOf(r) == "range" && !strcmp(r.msg, "a synth has 1 to 2 voices"), "more voices than the Tracker's synths: %s", r.msg);
    REXPECT(gHost.loads.empty() && gRec.synths.empty(), "refused, nothing started");
    gHost.canLoad = false;
    r = load(kA, 0, "acid");
    REXPECT(codeOf(r) == "unsupported" && !strcmp(r.msg, "this Tracker loads no patches: set its synths in the project") &&
                gHost.loads.empty(),
            "a host that loads none: %s", r.msg);
    gHost.canLoad = true;
    gHost.perSynth = tl::kMyVoicesPerSynth;
    startHost();

    r = load(kA, 0, "fat/glass_pad");
    REXPECT(codeOf(r) == "range" && r.msg == synth(kA, " has no voices: say how many it gets") && gHost.loads.empty(),
            "0 into a synth without voices: %s", r.msg);
    REXPECT(codeOf(load(kA, 4, "fat/glass_pad")) == "started" && gHost.loads.back().patch == 0 && gHost.loads.back().voices == 4, "4 voices");
    REXPECT(codeOf(load(kA, 0, "acid")) == "busy" && gHost.loads.size() == 1, "loading already");
    REXPECT(codeOf(load(kB, 2, "vap/glass_pad")) == "started" && gHost.loads.back().voices == 2, "2 voices");
    finishLoad();
    gR.loadDone(kB, true, nullptr);  // once more: not expected
    gR.loadDone(-1, true, nullptr), gR.loadDone(50, true, nullptr);
    REXPECT(gRec.synths == std::vector<std::string>{std::to_string(kB) + " ok"}, "one event per load");
    REXPECT(codeOf(load(kB, 0, "ACD/Acid")) == "started" && gHost.loads.back().voices == 2, "0 keeps the count");
    finishLoad();
    REXPECT(codeOf(load(kB, 3, "Glass Pad")) == "check" && codeOf(load(kB, 3, "FAT/Glass Pad")) == "started" &&
                gHost.loads.back().voices == 3,
            "names that aren't shortened");
}

int starts(int synth, size_t from) {
    int n = 0;
    for (size_t i = from; i < gRec.notes.size(); i++) n += gRec.notes[i].synth && gRec.notes[i].target == synth;
    return n;
}
int ringing(int synth) { return gRec.ringingOn(synth); }

void testLoadWhilePlaying() {
    start();
    gHost.put(0, 2, 4);
    gHost.put(1, 2, 4);
    gHost.put(kA, 0, 4);
    startHost();  // used as they are
    good("setcps 1");
    good("d1 $ n \"0*8\" # s \"syn1\"");
    good("d2 $ n \"0*8\" # s \"glass_pad\"");  // bound to slot kA
    good("d3 $ s \"kick*8\"");
    runTo(3030);
    REXPECT(ringing(kA) == 1 && ringing(0) == 1, "both sound");
    REXPECT(codeOf(load(kA, 1, "acid")) == "started", "load");
    REXPECT(ringing(kA) == 0 && ringing(0) == 1 && fake::gUnlocked == 0, "its notes stop, the other's don't");
    size_t from = gRec.notes.size();
    run(2000);
    REXPECT(starts(kA, from) == 0 && starts(0, from) == 16 && gRec.notes.size() == from + 32, "only the loading synth is silent");
    finishLoad();
    from = gRec.notes.size();
    run(1000);
    REXPECT(starts(kA, from) == 8 && gRec.notes[from].chan >= 0, "the pattern goes on with the new patch: %d notes", starts(kA, from));
    REXPECT(gRec.warns.empty(), "no warnings: %s", gRec.warns.empty() ? "" : gRec.warns[0].msg.c_str());
    good("d4 $ n \"[0,1]\" # s \"" + kSynA + "\"");  // one voice now
    run(1500);
    REXPECT(gRec.warned("voices", kA, synth(kA, " ran out of voices (1), so older notes were cut off").c_str()) > 0, "it has the voices it was loaded with");

    // a failed load: the host put the old patch back
    from = gRec.notes.size();
    REXPECT(codeOf(load(kA, 8, "fat/glass_pad")) == "started", "load");
    run(300);
    gHost.synths[kA].loaded = true;
    gR.loadDone(kA, false, "no memory");
    REXPECT(gRec.synths.back() == std::to_string(kA) + " failed no memory" && starts(kA, from) == 0, "%s", gRec.synths.back().c_str());
    run(1000);
    REXPECT(starts(kA, from) > 0 && ringing(kA) <= 1, "the patch before it plays, with its voices");
    // and one that couldn't
    load(kA, 8, "fat/glass_pad");
    gR.loadDone(kA, false, nullptr);
    from = gRec.notes.size();
    run(1000);
    REXPECT(starts(kA, from) == 0 && starts(0, from) > 0 && codeOf(load(kA, 4, "acid")) == "started", "an empty slot stays silent");
}

// A synth without a patch: said as it comes, with the synth's number, until a load has started.
void testNoPatch() {
    startOneHz();
    good("d1 $ n \"0*4\" # s \"" + kSynA + "\"");
    const std::string none = "syn" + std::to_string(tl::VoicePool::kMaxSynths + 1);  // no such synth
    good("d2 $ s \"" + none + "\"");
    run(3000);
    const std::string want = synth(kA, " has no patch loaded: evaluate ") + synth(kA, " \"\xe2\x80\xa6\"");
    REXPECT(gRec.warned("nopatch", 0, want.c_str()) >= 2 && gRec.notes.empty(), "%zu warnings, the first: %s", gRec.warns.size(),
            gRec.warns.empty() ? "" : gRec.warns[0].msg.c_str());
    for (const Warned& w : gRec.warns) REXPECT(w.synth == (w.code == "nopatch" ? kA : -1), "%s: synth %d", w.msg.c_str(), w.synth);
    REXPECT(gRec.warned("name", 1, ("no instrument or synth named '" + none + "'").c_str()) > 0 && !gRec.warned("nopatch", 1, ""),
            "%s", none.c_str());
    good("d2 $ s \"~\"");
    run(2000);
    load(kA, 4, "acid");
    gRec.warns.clear();
    run(2000);
    finishLoad();
    run(1500);
    REXPECT(gRec.warns.empty() && starts(kA, 0) >= 4, "%zu warnings after the load began, %d notes", gRec.warns.size(), starts(kA, 0));

    // a Tracker that loads no patches: the project turns its synths on
    resetHost();
    gHost.canLoad = false;
    gHost.bpm = 240;
    startHost();
    runTo(200);
    good("d1 $ n \"0*4\" # s \"" + kSynA + "\"");
    run(2000);
    REXPECT(gRec.warned("nopatch", 0, synth(kA, " is off: give it voices in the project").c_str()) > 0 && gRec.notes.empty(), "%s",
            gRec.warns.empty() ? "no warning" : gRec.warns[0].msg.c_str());
}

void testNamesWhileLoading() {
    startOneHz();
    load(kB, 4, "acid");  // into an empty slot
    good("d1 $ n \"0*4\" # s \"acid\"");
    good("d2 $ n \"0*4\" # s \"" + kSynB + "\"");
    run(2000);
    REXPECT(gRec.notes.empty() && gRec.warns.empty(), "its names are known, and it is silent");
    finishLoad();
    run(1000);
    REXPECT(starts(kB, 0) == 8, "both play it: %d notes", starts(2, 0));
}

void testBindings() {
    start();
    gHost.instruments.push_back(fake::sample("acid.wav"));
    gHost.patches.push_back({"FAT", "syn1", 8});
    gHost.put(0, 0, 4);
    gHost.put(kB, 2, 4);
    gHost.put(kA, 3, 4);  // a patch called syn1 in another slot
    startHost();
    good("setcps 1");
    runTo(200);
    good("d1 $ s \"Glass_Pad\"");
    good("d2 $ s \"acid\"");
    good("d3 $ s \"syn1\"");
    runTo(1500);
    REXPECT(gRec.notes.size() == 3 && gRec.notes[0].synth && gRec.notes[0].target == 0, "the patch name");
    for (const Played& p : gRec.notes) {
        if (p.slot == 1) REXPECT(!p.synth && p.chan == 3, "the instrument wins");
        if (p.slot == 2) REXPECT(p.synth && p.target == 0, "synN is always the slot");
    }
    REXPECT(gRec.warns.empty(), "an instrument and a synth of one name: the instrument plays, as a sample bank does in SuperDirt; "
                                "%zu warnings", gRec.warns.size());
    load(0, 0, "acid");
    finishLoad();
    size_t from = gRec.notes.size();
    run(1000);
    REXPECT(starts(0, from) == 2, "the pattern keeps its slot");
    good("d1 $ s \"glass_pad\"");
    run(1500);
    from = gRec.notes.size();
    run(1000);
    REXPECT(starts(0, from) == 1 && gRec.warned("name", 0, "glass_pad") > 0, "evaluated again, the old name is unknown");
}

// Fills the live program until eval says busy. `refused`: make the evaluation that is refused too.
// Returns how many were accepted before it.
int fillProgram(bool refused, int accepted) {
    startOneHz(16);
    good("d1 $ s \"kick*8\"");
    runTo(2500);
    std::string rests = "\"kick";
    for (int i = 0; i < 8; i++) {
        rests += " [~";
        for (int k = 0; k < 55; k++) rests += " ~";
        rests += "]";
    }
    rests += "\"";
    for (int i = 0; i < 200; i++) {
        if (i == accepted && !refused) return i;
        const int slot = i % kSlots;
        if (i && slot == 0) run(1500);  // they play: the next texts are kept beside them
        const std::string t = "d" + std::to_string(slot + 1) + " $ s " + rests + " -- " + std::to_string(i);
        const tl::SlotStatus before = gR.status(slot);
        const tl::EvalResult r = eval(t);
        if (r.ok) continue;
        const tl::SlotStatus after = gR.status(slot);
        REXPECT(!strcmp(r.code, "busy") && r.msg[0] && r.pos.start == -1, "%s: %s", r.code, r.msg);
        REXPECT(before.state != tl::SlotStatus::Stopped && after.state == before.state && after.hash == before.hash &&
                    after.next == before.next && !after.err[0],
                "the slot is as it was");
        return i;
    }
    REXPECT(false, "never busy");
    return -1;
}

void testBusy() {
    const int accepted = fillProgram(true, -1);
    runTo(6000);
    const std::vector<Played> notes = gRec.notes;
    const std::vector<Changed> slots = gRec.slots;
    REXPECT(accepted >= kSlots && notes.size() > 40, "%d accepted, %zu notes", accepted, notes.size());
    fillProgram(false, accepted);
    runTo(6000);
    bool same = slots.size() == gRec.slots.size();
    for (size_t i = 0; same && i < slots.size(); i++)
        same = slots[i].ms == gRec.slots[i].ms && slots[i].slot == gRec.slots[i].slot && slots[i].s.hash == gRec.slots[i].s.hash &&
               slots[i].s.next == gRec.slots[i].s.next;
    REXPECT(notes == gRec.notes && same, "notes and events are those without the refused text");
    good("d1 $ s \"snare\"");  // there is room again once the old texts are gone
}

// ---- warnings -----------------------------------------------------------------------------

void testWarnings() {
    start();
    gHost.put(1, 2, 2);
    startHost();
    good("setcps 1");
    good("d1 $ s \"[nope,nada]*16\"");
    good("d2 $ s \"syn2*8\" # cutoff 300");
    good("d3 $ s \"kick*8\" # macro1 1");
    good("d4 $ n \"[0,1,2]*8\" # s \"syn2\"");
    good("d5 $ s \"kick*8\"");
    good("d6 $ n \"0\"");
    runTo(6000);
    REXPECT(gRec.warned("name", 0, "'nope'") && gRec.warned("name", 0, "'nada'"), "every unknown name is reported");
    REXPECT(gRec.warned("ignored", 1, "cutoff") && gRec.warned("ignored", 2, "macro1"), "controls without effect");
    REXPECT(gRec.warned("ignored", 5, "s"), "a note without a sound");
    REXPECT(gRec.warned("voices", 1, "synth 2 ran out of voices (2), so older notes were cut off") && !gRec.warned("voices", 3, ""),
            "voices: the synth slot");
    // as they come, as SuperDirt says it of every note: again whenever they come again, once for what one pass queues
    std::map<std::string, uint32_t> last;
    int twice = 0, again = 0, soon = 0;
    for (const Warned& w : gRec.warns) {
        const std::string key = w.code + "|" + std::to_string(w.slot) + "|" + w.msg;
        if (last.count(key)) again++, twice += w.ms == last[key], soon += w.ms - last[key] < 1000;
        last[key] = w.ms;
    }
    REXPECT(twice == 0 && soon > 0, "%d of %d sent twice at once, %d within a second", twice, again, soon);
}

// ---- samples on tracks --------------------------------------------------------------------

// One cycle of the patterns, on 16 tracks, with syn1 a pad of 8 voices.
void playCycle(std::initializer_list<const char*> patterns, int tracks = 16) {
    resetHost();
    gHost.put(0, 0, 8);
    gHost.bpm = 240;
    startHost(tracks);
    runTo(200);
    for (const char* p : patterns) good(p);
    runTo(1990);
}
void refused(int tracks, const std::string& text, const char* code, const std::string& msg) {
    start(tracks);
    const tl::EvalResult r = eval(text);
    REXPECT(!r.ok && r.code && !strcmp(r.code, code) && msg == r.msg, "%s: %s '%s'", text.c_str(), r.code ? r.code : "ok", r.msg);
    REXPECT(r.pos.start >= 0, "%s: no position", text.c_str());
}

// Pattern N plays on track N; tracks 9 to 16 play synths only.
void testTracks() {
    playCycle({"d3 $ s \"kick*4\"", "d4 $ s \"snare*4\""});
    REXPECT(gRec.count(false) == 8, "%d notes", gRec.count(false));
    for (const Played& p : gRec.notes) REXPECT(p.target == p.slot, "d%d played on track %d", p.slot + 1, p.target + 1);
    REXPECT(gRec.ringing.size() == 2, "%zu ring: one sample a track", gRec.ringing.size());

    playCycle({"d9 $ s \"kick*4\""});
    REXPECT(gRec.notes.empty(), "a sample on track 9");
    REXPECT(gRec.warned("ignored", 8, "track 9 can't play samples: tracks 1 to 8 can"), "no warning");
    playCycle({"d9 $ n \"c'maj\" # s \"syn1\""});
    REXPECT(gRec.count(true) == 3, "%d notes of a chord on track 9", gRec.count(true));
}

// A sample track plays one note at a time: of a chord, the first.
void testChords() {
    playCycle({"d1 $ n \"[0,4,7]\" # s \"kick\""});
    const int first = gRec.notes.empty() ? -1 : gRec.notes[0].note;
    REXPECT(gRec.count(false) == 1, "%d notes of a sample chord", gRec.count(false));
    REXPECT(gRec.warned("ignored", 0, "a sample track plays one note at a time"), "no warning");
    playCycle({"d1 $ n \"0\" # s \"kick\""});
    REXPECT(!gRec.notes.empty() && gRec.notes[0].note == first, "it plays the chord's first note");
    playCycle({"d1 $ n \"0 4 7\" # s \"kick\""});
    REXPECT(gRec.count(false) == 3 && gRec.warns.empty(), "one after the other: all of them play");
    playCycle({"d1 $ n \"c'maj e'min\" # s \"syn1\""});
    REXPECT(gRec.count(true) == 6 && gRec.warns.empty(), "synths keep their chords: %d", gRec.count(true));
    playCycle({"d1 $ stack [n \"[0,4]\" # s \"syn1\", s \"kick\"]"});
    REXPECT(gRec.count(true) == 2 && gRec.count(false) == 1 && gRec.warns.empty(), "a sample with a chord of a synth");
}

void testRefusals() {
    refused(8, "d9 $ s \"kick\"", "range", "the project has 8 tracks: d9 can't play");
    refused(12, "d13 $ s \"syn1\"", "range", "the project has 12 tracks: d13 can't play");
    refused(4, "d5 $ s \"kick\"", "range", "the project has 4 tracks: d5 can't play");
    for (const char* name : {"size", "sz", "delaytime", "delayt", "delayfeedback", "delayfb"})
        refused(16, std::string("d1 $ s \"kick\" # ") + name + " 0.5", "check",
                "'" + std::string(name) + "' changes the project's reverb or delay: not from patterns");
    playCycle({"d1 $ s \"kick\" # room 0.5 # delay 0.5"});
    REXPECT(gRec.count(false) == 1 && gRec.warns.empty(), "the sends are the track's own");
}

void testSetTracks() {
    const std::string hold = " $ n \"0\" # s \"syn1\" # legato 0.95";
    playCycle({});
    for (int d : {1, 9, 16}) good("d" + std::to_string(d) + hold);
    runTo(2500);
    REXPECT(gRec.ringingFrom(0, 0) == 1 && gRec.ringingFrom(8, 15) == 2, "they play");
    const uint32_t hash = gR.status(8).hash;
    gR.setTracks(8);
    REXPECT(gRec.ringingFrom(8, 15) == 0, "%d still ring", gRec.ringingFrom(8, 15));
    REXPECT(gRec.ringingFrom(0, 0) == 1, "d1 plays on");
    const tl::SlotStatus s = gR.status(8);
    REXPECT(s.state == tl::SlotStatus::Stopped && s.errHash == hash && !strcmp(s.err, "the project has 8 tracks now"), "status: '%s'", s.err);
    REXPECT(!gR.status(9).err[0], "a slot that had nothing has no error");
    gRec.notes.clear();
    run(2000);
    REXPECT(gRec.count(true) > 0, "d1 goes on");
    for (const Played& p : gRec.notes) REXPECT(p.slot == 0, "d%d still plays", p.slot + 1);
    const tl::EvalResult r = eval("d9" + hold);
    REXPECT(r.code && !strcmp(r.code, "range"), "later ones follow the new count");

    gR.setTracks(16);
    good("d9" + hold);
    REXPECT(!gR.status(8).err[0], "the error goes with a new text");
    gRec.notes.clear();
    run(2000);
    REXPECT(gRec.ringingFrom(8, 8) == 1, "d9 is back");

    // samples on a sample track, and one that is only queued yet
    playCycle({"d5 $ s \"kick*8\""}, 8);
    good("d6 $ s \"kick*8\"");
    gR.setTracks(4);
    REXPECT(gRec.ringing.empty(), "a sample rings on a hidden track");
    REXPECT(gR.status(5).state == tl::SlotStatus::Stopped && gR.status(5).err[0], "a queued pattern stops too");
}

// The user changes a synth on the Tracker while it plays.
void testSynthsChanged() {
    playCycle({"d1 $ n \"[0,4,7]\" # s \"syn1\" # legato 0.95"});
    runTo(2500);
    REXPECT(gRec.ringing.size() == 3, "%zu ring", gRec.ringing.size());
    gHost.synths[0].voices = 2;
    gR.synthsChanged();
    REXPECT(gRec.ringing.size() == 2, "%zu ring with 2 voices", gRec.ringing.size());
    gHost.synths[0].loaded = false;  // switched off
    gR.synthsChanged();
    REXPECT(gRec.ringing.empty(), "%zu ring of a synth that is off", gRec.ringing.size());
    gRec.notes.clear();
    run(2000);
    REXPECT(gRec.notes.empty(), "%zu notes for a synth that is off", gRec.notes.size());
    gHost.synths[0].loaded = true;
    gHost.synths[0].voices = 8;
    gR.synthsChanged();
    run(2000);
    REXPECT(gRec.count(true) >= 3 && gRec.ringing.size() == 3, "on again: %d notes", gRec.count(true));
    REXPECT(fake::gUnlocked == 0, "the pool used without the lock");
}

void testFinished() {
    startOneHz(1);
    good("d1 $ s \"kick\"");
    runTo(1100);
    REXPECT(gRec.notes.size() == 1 && gRec.ringing.size() == 1, "it plays out by itself");
    gR.finished(gRec.notes[0].id);
    good("d1 $ s \"snare\"");
    runTo(2500);
    REXPECT(gRec.notes.size() == 2 && gRec.stops.empty(), "the next sample on its track has nothing to stop");
}

// ---- lit steps ------------------------------------------------------------------------------

// Every lit step names the text its note came from: at its range is the sound that started then, or its `n`.
void checkLit(const std::map<uint32_t, std::string>& texts, const char* what) {
    std::set<std::pair<uint32_t, std::string>> heard;
    for (const Played& p : gRec.notes) {
        const uint32_t at = msOf(p.at);
        heard.insert({at, std::string(gHost.instruments[(size_t)p.chan].name, 3)});
        heard.insert({at, std::to_string(p.note - 60)});
    }
    int wrong = 0;
    for (const Lit& l : gRec.lits) {
        const auto t = texts.find(l.hash);
        wrong += t == texts.end() || !heard.count({l.at, textAt(t->second, l.r).substr(0, 3)});
    }
    REXPECT(wrong == 0, "%s: %d of %zu lit steps name the wrong text", what, wrong, gRec.lits.size());
}

void testLit() {
#if TC_EVENT_SRC
    startOneHz();
    const std::string a = "d1 $ s \"kick*16\" # legato 0.5", b = "d1 $ s \"~ ~ snare*16\"";
    good(a);
    runTo(1500);
    REXPECT(gRec.lits.empty(), "off after init");
    gR.setLit(true);
    run(100);
    REXPECT(!gRec.lits.empty() && gRec.lits[0].at >= 1490, "no steps from before it was on");
    if (gRec.lits.empty()) return;
    const Lit& l = gRec.lits[0];
    REXPECT(l.slot == 0 && l.hash == fnv(a) && textAt(a, l.r) == "kick" && l.dur >= 31 && l.dur <= 35, "[%s] for %u ms",
            textAt(a, l.r).c_str(), l.dur);
    runTo(1800);
    good(b);  // heard from 2000 on, queued before
    runTo(2990);
    int early = 0, late = 0;
    for (const Lit& x : gRec.lits) {
        REXPECT(x.hash == fnv(x.at < 1999 ? a : b), "a step at %u ms names the wrong version", x.at);
        (x.at < 1999 ? early : late)++;
        // plays out: lit for its event, 1/48 of a cycle (Tidal's delta), rounded up to blocks
        if (x.hash == fnv(b)) REXPECT(x.dur >= 20 && x.dur <= 24, "plays out: %u ms", x.dur);
    }
    REXPECT(early >= 7 && late == 16, "%d steps before the switch, %d after", early, late);
    checkLit({{fnv(a), a}, {fnv(b), b}}, "a switch");
    gR.setLit(false);
    gRec.lits.clear();
    run(500);
    REXPECT(gRec.lits.empty(), "off again");
#endif
}

void testManyEvaluations() {
    const char* const names[] = {"kick", "snare", "hat"};
    std::map<uint32_t, std::string> texts;
    // text i: its steps at a place of their own, and an `n` of its own
    auto text = [&](int i) {
        const std::string t = "d1 $ " + std::string((size_t)(i % 40), ' ') + "s \"" + names[i % 3] + "*16\" # n \"" +
                              std::to_string(i % 50) + "\" -- " + std::to_string(i);
        texts[fnv(t)] = t;
        return t;
    };
    startOneHz();
    gR.setLit(true);
    runTo(1010);
    for (int i = 0; i < 100; i++) {
        good(text(i));
        run(9);
    }
    REXPECT(now() < 2000, "within one cycle");
    runTo(2990);
    REXPECT(gR.status(0).hash == fnv(text(99)) && gR.status(0).next == 0 && gRec.notes.size() == 16 && gRec.notes[0].chan == 99 % 3,
            "the last of 100 plays: %zu notes", gRec.notes.size());
    checkLit(texts, "100 in a cycle");

    // at the fastest tempo, a new text every few blocks: numbers come back while their old notes are still queued
    for (int every : {50, 20}) {
        start();
        good("setcps 3");
        gR.setLit(true);
        runTo(300);
        std::string last;
        for (int i = 0; i < 200; i++) {
            last = text(i);
            good(last);
            run((uint32_t)every);
            checkLit(texts, "fast");
        }
        run(1500);
        REXPECT(gR.status(0).hash == fnv(last) && gR.status(0).next == 0, "every %d ms: the newest text plays", every);
        gRec.lits.clear();
        run(200);
        bool newest = !gRec.lits.empty();
        for (const Lit& l : gRec.lits) newest = newest && l.hash == fnv(last);
        REXPECT(newest, "every %d ms: and lights up", every);
        checkLit(texts, "fast, after");
    }

    // many requests before the next update(): numbers come back before their old steps are delivered
    start();
    good("setcps 3");
    gR.setLit(true);
    runTo(300);
    size_t most = 0;
    for (int i = 0; i < 100; i++) {
        if (i % 3 == 0) good("jumpIn 1 9 $ s \"kick\"");  // replaced at once: numbers and nodes go out of step
        good(text(i));
        for (int b = 0; b < 18; b++) gSeq.tick(gR);  // 52 ms of blocks between passes
        if (i % 12 == 11) gR.update();
        most = std::max(most, gRec.lits.size());
    }
    REXPECT(most > 150, "%zu lit steps", most);
    checkLit(texts, "update() held up");
}

// Many requests before the next update(), with the host's clock past 2^31 and past 2^32 ticks: numbers come back
// before their old steps are delivered, and every lit step still names the text its note came from.
void testFarTicks() {
    const char* const names[] = {"kick", "snare", "hat"};
    for (int64_t from : {((int64_t)1 << 31) + 9216, ((int64_t)1 << 32) + 9216 * 3}) {
        std::map<uint32_t, std::string> texts;
        start();
        gSeq.pos = gSeq.pairs = (double)from;
        good("setcps 3");
        gR.setLit(true);
        runTo(300);
        for (int i = 0; i < 100; i++) {
            if (i % 3 == 0) good("jumpIn 1 9 $ s \"kick\"");
            const std::string t = "d1 $ " + std::string((size_t)(i % 40), ' ') + "s \"" + names[i % 3] + "*16\" # n \"" +
                                  std::to_string(i % 50) + "\" -- " + std::to_string(i);
            texts[fnv(t)] = t;
            good(t);
            for (int b = 0; b < 18; b++) gSeq.tick(gR);
            if (i % 12 == 11) gR.update();
        }
        REXPECT(gRec.lits.size() > 150, "from tick %lld: %zu lit steps", (long long)from, gRec.lits.size());
        checkLit(texts, from < ((int64_t)1 << 32) ? "past 2^31 ticks" : "past 2^32 ticks");
    }
}

void testInitAgain() {
    startOneHz();
    good("d1 $ s \"kick*8\"");
    gR.mute(2, true);
    load(0, 4, "acid");
    runTo(2000);
    start();
    run(3000);
    REXPECT(gRec.notes.empty() && gRec.slots.empty() && gR.status(0).state == tl::SlotStatus::Stopped && !gR.status(2).muted &&
                codeOf(load(0, 4, "acid")) == "started",
            "init starts over");
}

// The checker and the function table are the caller's memory, as the pools are: in these buffers, and in no
// other, a Runtime checks and plays.
void testCallerStorage() {
    alignas(8) static uint8_t checker[tc::kCheckerBytes], fnInfo[tc::kFnInfoBytes];
    tl::PoolStorage s = fake::pools().storage();
    s.checker = checker;
    s.fnInfo = fnInfo;
    memset(checker, 0xA5, sizeof checker);
    memset(fnInfo, 0xA5, sizeof fnInfo);
    resetHost();
    gSeq = fake::Sequencer();
    gSeq.bpm = gHost.bpm;
    gRec = fake::Recorder(&gR, &gSeq);
    gR.init(&gHost, &gRec, &gRec, 8, fake::hooks(), s);
    REXPECT(eval("d1 $ s \"kick*4\" # gain 0.9").ok && !eval("d1 $ s 1").ok, "checks");
    run(2000);
    REXPECT(gRec.count(false) >= 4, "%d notes", gRec.count(false));
    uint8_t untouched[sizeof checker];
    memset(untouched, 0xA5, sizeof untouched);
    REXPECT(memcmp(checker, untouched, sizeof checker) && memcmp(fnInfo, untouched, sizeof fnInfo), "used");
    s.checker = nullptr;
    gR.init(&gHost, &gRec, &gRec, 8, fake::hooks(), s);
    REXPECT(!eval("d1 $ s \"kick\"").ok, "no checker: nothing passes the check");
    fake::useEngineMemory();
}

}  // namespace

void testRuntime(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    fake::gFromTick = fake::gUnlocked = fake::gBadLock = 0;
    testEval();
    testRejected();
    testCps();
    testClock();
    testReplace();
    testSilenceMuteHush();
    testLateFailure();
    testFailsAtOnce();
    testEndlessQuery();
    testFailureWithoutFallback();
    testLoadChecks();
    testLoadWhilePlaying();
    testNoPatch();
    testNamesWhileLoading();
    testBindings();
    testBusy();
    testWarnings();
    testTracks();
    testChords();
    testRefusals();
    testSetTracks();
    testSynthsChanged();
    testFinished();
    testLit();
    testManyEvaluations();
    testInitAgain();
    testFarTicks();
    testCallerStorage();
    REXPECT(fake::gFromTick == 0 && fake::gUnlocked == 0, "events from tick(), or the pool used without the lock");
    REXPECT(fake::gBadLock == 0 && fake::gLocked == 0, "locks nested, left or taken in tick(): %d", fake::gBadLock);
    printf("runtime: %s (%zu bytes)\n", fail == f0 ? "ok" : "FAILED", sizeof(tl::Runtime));
}
