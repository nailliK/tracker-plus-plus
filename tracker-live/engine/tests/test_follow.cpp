// SPDX-License-Identifier: GPL-3.0-or-later
// Follow mode: the engine in time with the Tracker's sequencer (engine/core/scheduler.h, Transport). A fake
// sequencer gives ticks from a tempo; onsets are taken in its true, unswung ticks since the bar line.
#include <math.h>
#include <stdio.h>
#include <string.h>

#include <map>
#include <string>
#include <vector>

#include "profile.h"
#include "runtime.h"

using namespace tc;

namespace {

int *gPassP, *gFailP;

#define FEXPECT(cond, ...)                              \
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

struct Host : tl::LiveHost {
    tl::SynthState pad = {};
    float asked = 0;    // the last setTempo()
    float most = 400;   // tempo limit of the project
    void (*mapping)() = nullptr;  // called once when a note is mapped, in the middle of update()
    Host() {
        pad.loaded = true;
        pad.voices = 8;
        snprintf(pad.name, sizeof pad.name, "pad");
    }
    int instrumentCount() const override { return 1; }
    InstrumentInfo instrument(int) const override { return InstrumentInfo{true, InstrKind::OneShot, 0, "bd.wav"}; }
    uint8_t volumeStep(int, float) const override;
    int synthSlots() const override { return 1; }
    int patchCount() const override { return 0; }
    bool patch(int, const char*&, const char*&, int&) const override { return false; }
    const tl::SynthState& synth(int) const override { return pad; }
    void startLoad(int, int, int) override {}
    float setTempo(float bpm) override {
        asked = bpm;
        return bpm > most ? most : bpm;
    }
} gHost;

// The Tracker's sequencer: `pos` runs evenly; what it reports has the swing in it.
struct Sequencer {
    bool playing = false;
    double pos = 0;   // ticks since the first bar line after Play
    double bpm = 120;
    double swing = 0.5;  // share of two steps that the first one takes
    double pairs = 0;    // where a pair of steps starts: at Play
    double drift = 1;    // of its real speed, against its tempo
    double step() const { return bpm / 240 * kTicksPerCycle * kBlockSamples / 44100 * drift; }
    int32_t reported() const {
        const double pair = pairs + floor((pos - pairs) / 1152) * 1152, in = (pos - pair) / 1152;
        const double warped = in < swing ? in / swing * 0.5 : 0.5 + (in - swing) / (1 - swing) * 0.5;
        return (int32_t)floor(pair + warped * 1152);
    }
    Transport transport() const { return Transport{playing, playing ? reported() : 0, (float)bpm}; }
} gSeq;

struct Played {
    double tick;
    int slot, note;
    uint32_t dur;   // samples
    uint32_t id;
};
struct Lit {
    uint32_t hash, at, dur;
};

struct Rec : tl::VoiceSink, tl::RuntimeEvents {
    std::vector<Played> notes;
    std::map<uint32_t, double> ringing;
    std::vector<double> ends;   // tick of each stop()
    std::vector<Lit> lits;
    static double at(int offset) { return gSeq.pos + offset * gSeq.step() / kBlockSamples; }
    void start(const tl::NoteStart& n) override {
        notes.push_back({at(n.e->offset), n.slot, n.e->note, n.e->dur, n.id});
        ringing[n.id] = gSeq.pos;
    }
    void stop(bool, int, uint32_t id) override {
        ringing.erase(id);
        ends.push_back(gSeq.pos);
    }
    void dropped(int, char) override {}
    void slotChanged(int, const tl::SlotStatus&) override {}
    void synthChanged(int, bool, const char*) override {}
    void warn(const char*, int, const char*, int) override {}
    void lit(int, uint32_t hash, SrcRange, uint32_t at, uint32_t dur) override { lits.push_back({hash, at, dur}); }
} gRec;

tl::Runtime gR;

int gLocks = 0, gNested = 0;  // the interrupt lock is never taken twice
void lock() { gNested += ++gLocks > 1; }
void unlock() { gLocks--; }

void start(double bpm = 120) {
    gRec = Rec();
    gSeq = Sequencer();
    gSeq.bpm = bpm;
    gHost.asked = 0;
    gR.init(&gHost, &gRec, &gRec, 16, tl::kTrackerPlusProfile, SchedulerHooks{lock, unlock});
    gR.tick(gSeq.transport());  // stopped, but the tempo is known
}
void block(bool mainLoop = true) {
    if (mainLoop) gR.update();
    gR.tick(gSeq.transport());
    if (gSeq.playing) gSeq.pos += gSeq.step();
}
void blocks(int n) {
    for (int i = 0; i < n; i++) block();
}
void playTo(double tick) {
    while (gSeq.pos < tick) block();
}
void play(double from = 0) {
    gSeq.playing = true;
    gSeq.pos = gSeq.pairs = from;
}
void stop() { gSeq.playing = false; }
tl::EvalResult eval(const std::string& t) { return gR.eval(t.c_str(), (int)t.size()); }
void good(const std::string& t) {
    const tl::EvalResult r = eval(t);
    FEXPECT(r.ok, "%s: %s %s", t.c_str(), r.code ? r.code : "-", r.msg);
}
// The notes are on every `every`th tick from `first` on, none missing or doubled. The sequencer's own ticks are
// whole numbers, so they are up to `slack` ticks off.
void onGrid(const char* what, double first, double every, double end, double slack = 2) {
    const size_t want = (size_t)ceil((end - first) / every - 1e-6);
    FEXPECT(gRec.notes.size() == want, "%s: %zu notes, want %zu", what, gRec.notes.size(), want);
    for (size_t i = 0; i < gRec.notes.size() && i < want; i++) {
        const double at = first + (double)i * every;
        FEXPECT(fabs(gRec.notes[i].tick - at) <= slack, "%s: note %zu at %.1f, want %.1f", what, i, gRec.notes[i].tick, at);
    }
}

uint8_t Host::volumeStep(int, float) const {
    void (*f)() = gHost.mapping;
    gHost.mapping = nullptr;
    if (f) f();
    return 50;
}

// ---- time ----------------------------------------------------------------------------------

void testGrid() {
    for (double bpm : {40.0, 120.0, 174.5, 400.0}) {
        start(bpm);
        good("d1 $ s \"bd*4\"");
        blocks(20);
        FEXPECT(gRec.notes.empty(), "stopped: nothing plays");
        play();
        playTo(4 * 9216 - 100);
        onGrid("bd*4", 0, 2304, 4 * 9216 - 100);
    }
    start();
    gSeq.swing = 0.66;
    good("d1 $ s \"bd*16\"");
    play();
    playTo(4 * 9216 - 100);
    // the first block of a bar can be up to 13 ticks into it, which swing shows as up to 4 fewer: 0.9 ms
    onGrid("swing", 0, 576, 4 * 9216 - 100, 4.5);

    // a sequencer whose speed isn't quite its tempo: every bar line puts it right
    start();
    gSeq.drift = 1.002;
    good("d1 $ s \"bd*4\"");
    play();
    playTo(12 * 9216 - 100);
    onGrid("drift", 0, 2304, 12 * 9216 - 100, 9216 * 0.002 + 2);

    // after more than an hour
    start();
    good("d1 $ s \"bd*4\"");
    play(3000.0 * 9216);
    playTo(3002.0 * 9216 - 100);
    gRec.notes.clear();
    playTo(3004.0 * 9216 - 100);
    onGrid("late in a set", 3002.0 * 9216, 2304, 3004.0 * 9216 - 100);
}

void testTempoChange() {
    const struct { double from, to; } cases[] = {{120, 180}, {180, 40}, {800, 40}, {40, 800}, {120, 121}};
    for (const auto& c : cases) {
        start(c.from);
        good("d1 $ s \"bd*16\"");
        play();
        playTo(9216 + 3000);
        gSeq.bpm = c.to;
        playTo(4 * 9216 - 100);
        char what[32];
        snprintf(what, sizeof what, "%.0f to %.0f", c.from, c.to);
        onGrid(what, 0, 576, 4 * 9216 - 100);
    }
}

void testLengths() {
    start();
    good("d1 $ n \"c\" # s \"pad\" # legato 0.5");  // half a cycle: 1 s
    play();
    playTo(9000);
    FEXPECT(gRec.notes.size() == 1 && labs((long)gRec.notes[0].dur - 44100) < 10, "the voice gets samples");
    FEXPECT(gRec.ends.size() == 1 && fabs(gRec.ends[0] - 4608) < 16, "a note lasts as long as its part of the cycle");
    start(60);
    good("d1 $ n \"c\" # s \"pad\" # sustain 0.5");  // seconds, at any tempo: 0.5 s = 1152 ticks
    play();
    playTo(9000);
    FEXPECT(gRec.ends.size() == 1 && fabs(gRec.ends[0] - 1152) < 16, "sustain is in seconds");
}

// ---- transport -----------------------------------------------------------------------------

void testStop() {
    start();
    good("d1 $ n \"c\" # s \"pad\" # legato 4");
    play();
    playTo(3000);
    FEXPECT(gRec.ringing.size() == 1, "it rings");
    stop();
    blocks(1);
    FEXPECT(gRec.ringing.empty() && gRec.ends.size() == 1, "one stop at once: %zu", gRec.ends.size());
    blocks(2000);
    FEXPECT(gRec.notes.size() == 1 && gRec.ends.size() == 1, "nothing after Stop");
    FEXPECT(!gR.playing() && gR.status(0).hash != 0, "the pattern stays");
}

void testPlayAgain() {
    start();
    good("d1 $ n \"<0 1 2 3>\" # s \"pad\"");
    play();
    playTo(2 * 9216 + 5000);
    FEXPECT(gRec.notes.size() == 3 && gRec.notes[2].note == 62, "cycles 0 to 2");
    stop();
    blocks(5);
    gRec.notes.clear();
    play();
    playTo(9216 + 100);
    FEXPECT(gRec.notes.size() == 2 && gRec.notes[0].note == 60 && fabs(gRec.notes[0].tick) < 2, "from cycle 0 again");
    FEXPECT(gR.status(0).state == tl::SlotStatus::Playing, "playing");
    // Stop and Play before the main loop has seen either: nothing of the old position plays
    stop();
    block(false);
    gRec.notes.clear();
    play();
    block(false);
    block(false);
    FEXPECT(gRec.notes.empty(), "notes queued for the old position");
    playTo(9216 + 100);
    FEXPECT(gRec.notes.size() == 2 && gRec.notes[0].note == 60 && gRec.notes[1].note == 61, "cycle 0, a little late");

    // the same for longer: a note of the old position becomes due
    start();
    good("d1 $ s \"bd*16\"");
    play();
    playTo(100);
    stop();
    block(false);
    gRec.notes.clear();
    play();
    while (gSeq.pos < 700) block(false);
    FEXPECT(gRec.notes.empty(), "%zu notes queued for the old position", gRec.notes.size());

    // Play again without a Stop that the engine sees, in the same bar and just after a bar line
    for (double from : {5000.0, 9216.0 + 300, 2 * 9216.0 + 5000}) {
        start();
        good("d1 $ s \"bd*4\"");
        good("d9 $ n \"c\" # s \"pad\" # legato 0.9");
        play();
        playTo(from);
        uint32_t old = 0;
        for (const Played& n : gRec.notes)
            if (n.slot == 8) old = n.id;
        FEXPECT(gRec.ringing.count(old), "the long note rings");
        gRec.notes.clear();
        play();
        block();
        FEXPECT(!gRec.ringing.count(old), "the note of the old position ends");
        playTo(9216 - 100);
        std::vector<Played> drums;
        for (const Played& n : gRec.notes)
            if (n.slot == 0) drums.push_back(n);
        gRec.notes = drums;
        onGrid("Play while playing", 0, 2304, 9216 - 100, 14);  // the first one can be a block late
    }
}

void testBarLine() {
    start();
    good("d1 $ s \"bd*4\"");
    play(5 * 576 - 9216);  // Play from step 5: the host counts up to the next bar line
    playTo(-50);
    FEXPECT(gRec.notes.empty(), "silent up to the bar line");
    playTo(9216 - 100);
    onGrid("from the bar line", 0, 2304, 9216 - 100);

    // with swing the steps up to the bar line take longer: 11 of them, long and short from Play on
    for (double bpm : {40.0, 120.0}) {
        start(bpm);
        gSeq.swing = 0.75;
        good("d1 $ s \"bd*4\"");
        play(5 * 576 - 9216);
        const double bar = 5 * 576 - 9216 + 5 * 1152 + 0.75 * 1152;  // when the host is at 0
        playTo(bar + 2 * 9216 - 100);
        onGrid("swing from step 5", bar, 2304, bar + 2 * 9216 - 100, gSeq.step() + 2);
    }

    // Live switched on in the middle of a song
    start();
    good("d1 $ n \"<0 1 2 3 4 5 6 7>\" # s \"pad\"");
    play(5 * 9216 + 4000);
    playTo(7 * 9216 + 100);
    FEXPECT(gRec.notes.size() == 2 && gRec.notes[0].note == 66 && gRec.notes[1].note == 67, "it goes by the song's cycles");

    // a new position far away while playing
    gRec.notes.clear();
    gSeq.pos = 2 * 9216 - 2000;
    playTo(3 * 9216 - 100);
    FEXPECT(gRec.notes.size() == 1 && gRec.notes[0].note == 62, "a jump of the song: %zu notes", gRec.notes.size());
}

// An external clock: 24 pulses a beat, each counted at once. What the engine gets is where the last pulse is,
// and a tempo that CE measures over two beats, 0 until it can. The notes are to be where the pulses are.
struct Master {
    double bpm = 120, next = 0;   // seconds to the next pulse
    int pulses = 0;
    std::vector<double> gaps;     // the last 48
    double measured() const {
        if (gaps.size() < 2) return 0;
        double sum = 0;
        for (double g : gaps) sum += g;
        return 2.5 * (double)gaps.size() / sum;
    }
    // One audio block. The note of tick 0 is due with the first pulse.
    void block(bool sends, bool mainLoop = true) {
        const double length = kBlockSamples / 44100.0;
        if (sends)
            for (next -= length; next < 0; next += 2.5 / bpm) {
                pulses++;
                gaps.push_back(2.5 / bpm);
                if (gaps.size() > 48) gaps.erase(gaps.begin());
            }
        if (mainLoop) gR.update();
        gSeq.pos = 96.0 * (pulses - 1);  // for the notes' times: the song is here
        gR.tick(Transport{true, 96 * (pulses - 1), (float)measured(), 96});
    }
};

// Every note of a 16th comes with its own pulse: `late` and `early` in ticks.
void onPulses(const char* what, size_t least) {
    double worst = 0;
    size_t want = 0;
    for (const Played& n : gRec.notes) {
        const double off = n.tick - 576.0 * (double)want++;
        if (fabs(off) > fabs(worst)) worst = off;
    }
    // Rec adds the place in the block, at the sequencer's nominal tempo: under one block
    FEXPECT(gRec.notes.size() >= least && worst > -1 && worst < 40, "%s: %zu notes, up to %.0f ticks off", what, gRec.notes.size(), worst);
}

void testExternalClock() {
    const auto begin = [] {
        start();
        gR.tick(Transport{false, 0, 0, 96});  // no clock yet
        good("d1 $ s \"bd*16\"");
        blocks(1);
    };
    {
        begin();
        Master m;
        for (int i = 0; i < 40; i++) m.block(false);
        FEXPECT(gRec.notes.empty(), "nothing before the first pulse");
        while (m.pulses < 96 * 3) m.block(true);
        onPulses("from the first pulse on", 48);
    }
    for (double to : {100.0, 130.0, 60.0, 240.0}) {
        begin();
        Master m;
        while (m.pulses < 96) m.block(true);
        m.bpm = to;
        while (m.pulses < 96 * 4) m.block(true);
        char what[40];
        snprintf(what, sizeof what, "120 to %.0f", to);
        onPulses(what, 64);
    }
    {
        begin();
        Master m;
        while (m.pulses < 96) m.block(true);
        while (m.pulses < 96 * 5) {
            m.bpm = 120 - 20.0 * (m.pulses - 96) / (96 * 4);
            m.block(true);
        }
        onPulses("a ramp", 80);
    }
    {
        begin();
        Master m;
        while (m.pulses < 100) m.block(true);
        const size_t before = gRec.notes.size();
        for (int i = 0; i < 700; i++) m.block(false);  // 2 s without a pulse
        FEXPECT(gRec.notes.size() == before, "the clock stands still: %zu notes more", gRec.notes.size() - before);
        while (m.pulses < 96 * 3) m.block(true);
        onPulses("after a pause", 48);
    }
    {  // between the pulses the notes go by the tempo: five in a beat
        begin();
        good("d1 $ s \"bd*20\"");
        Master m;
        while (m.pulses < 96 * 2) m.block(true);
        size_t inside = 0;
        for (const Played& n : gRec.notes) inside += fabs(n.tick - 460.8 * (double)(&n - gRec.notes.data())) < 100;
        FEXPECT(gRec.notes.size() == 40 && inside == 40, "%zu of %zu within a pulse", inside, gRec.notes.size());
    }
    start();
    gR.tick(Transport{false, 0, 90, 96});
    gR.tick(Transport{false, 0, 0, 96});
    FEXPECT(gR.cps() == 0.375f, "the last known tempo: %f", (double)gR.cps());
}

// ---- evaluating ------------------------------------------------------------------------------

void testEval() {
    start();
    good("d1 $ s \"bd\"");
    blocks(400);
    tl::SlotStatus s = gR.status(0);
    FEXPECT(s.state == tl::SlotStatus::Queued && s.next && !s.hash, "queued while stopped");
    good("d1 $ s \"bd*2\"");  // replaced before it ever played
    const uint32_t second = gR.status(0).next;
    play();
    playTo(9216 - 100);
    onGrid("the newer text", 0, 4608, 9216 - 100);
    s = gR.status(0);
    FEXPECT(s.state == tl::SlotStatus::Playing && s.hash == second && !s.next, "playing");

    good("d1 $ s \"bd*8\"");  // while playing: from the next cycle on
    const uint32_t third = gR.status(0).next;
    gRec.notes.clear();
    playTo(2 * 9216 - 100);
    playTo(3 * 9216 - 100);
    onGrid("evaluated while playing", 2 * 9216 - 9216, 1152, 3 * 9216 - 100);
    FEXPECT(gR.status(0).hash == third, "its hash");
    gR.silence(0);
    playTo(3 * 9216 + 50);
    gRec.notes.clear();
    playTo(5 * 9216);
    FEXPECT(gRec.notes.empty() && gR.status(0).state == tl::SlotStatus::Stopped, "silence");

    // changed, then stopped before the change was heard: the new text plays at the next Play
    start();
    good("d1 $ s \"bd\"");
    play();
    playTo(9216 - 500);
    good("d1 $ s \"bd*2\"");
    const uint32_t next = gR.status(0).next;
    playTo(9216 - 200);
    stop();
    blocks(5);
    gRec.notes.clear();
    play();
    playTo(9216 - 100);
    onGrid("the change after Stop", 0, 4608, 9216 - 100);
    FEXPECT(gR.status(0).hash == next && !gR.status(0).next, "and it is the one shown");

    // a text that fails later, evaluated while stopped: the one that was heard before comes back
    start();
    good("d1 $ s \"bd\"");
    play();
    playTo(9216 + 100);
    const uint32_t heard = gR.status(0).hash;
    stop();
    blocks(5);
    good("d1 $ n \"<[0 1] [0 1] [0 1] [0 1] [0 1] c'mni7>\" # s \"pad\"");
    const uint32_t fails = gR.status(0).next;
    play();
    playTo(9216);
    FEXPECT(gR.status(0).hash == fails, "the new text plays first");
    playTo(8 * 9216);
    FEXPECT(gR.status(0).hash == heard && gR.status(0).err[0], "then the one before it");

    // silenced while stopped: silent at once
    start();
    good("d1 $ s \"bd\"");
    play();
    playTo(1000);
    stop();
    blocks(5);
    gR.silence(0);
    blocks(1);
    FEXPECT(gR.status(0).state == tl::SlotStatus::Stopped && !gR.status(0).hash, "silence while stopped");
    start();
    good("d1 $ s \"bd\"");
    play();
    playTo(1000);
    gR.silence(0);
    stop();
    blocks(5);
    FEXPECT(gR.status(0).state == tl::SlotStatus::Stopped && !gR.status(0).hash, "silence, then Stop");

    start();
    good("d1 $ n \"c\" # s \"pad\"");
    play();
    playTo(1000);
    gR.hush();
    blocks(1);
    FEXPECT(gRec.ringing.empty() && gR.status(0).state == tl::SlotStatus::Stopped, "hush");
}

// A text that fails in its ninth cycle goes back to the one heard last, never to one that nobody heard.
void testGoingBack() {
    const std::string heard = "d1 $ s \"bd\" # gain 0.9", other = "d1 $ s \"bd*2\"",
                      fails = "d1 $ n \"<0 1 2 3 4 5 6 7 c'mni7>\" # s \"pad\"";
    uint32_t hash = 0;
    const auto begin = [&](double until) {
        start();
        good(heard);
        play();
        playTo(until);
        hash = gR.status(0).hash;
    };
    const auto check = [&](const char* what) {
        playTo(11 * 9216);
        const tl::SlotStatus s = gR.status(0);
        FEXPECT(hash && s.hash == hash && s.err[0], "%s: %08x, want %08x", what, s.hash, hash);
    };
    begin(2 * 9216 + 100);
    stop();
    blocks(2);
    good(other);
    blocks(2);
    good(fails);
    play();
    check("another text while stopped");

    begin(2 * 9216 + 8000);
    good(other);
    playTo(3 * 9216 - 300);  // it is queued
    play(-9000);
    block();
    good(fails);
    check("Play again before the other text began");

    begin(2 * 9216 + 100);
    play(500);
    block();
    good(fails);
    check("after Play while playing");

    begin(2 * 9216 + 100);
    stop();
    blocks(5);
    play(-6000);
    playTo(-3000);
    stop();
    blocks(5);
    good(fails);
    play();
    check("Stop again before the first bar line");

    begin(2 * 9216 + 100);
    for (int i = 0; i < 640; i++) block(false);  // eval() has a note to queue
    gHost.mapping = [] {
        stop();
        block(false);
    };
    good(fails);
    FEXPECT(!gHost.mapping, "stopped in the middle of it");
    blocks(5);
    play();
    check("Stop during eval()");
}

// What the host's position can do while it plays.
void testJumps() {
    start();
    good("d1 $ n \"c\" # s \"pad\" # legato 0.9");
    play();
    playTo(2000);
    gR.tick(Transport{true, (int32_t)gSeq.pos - 20, 120});
    FEXPECT(gRec.ringing.size() == 1, "a few ticks back is no new start");
    gSeq.pos += 3 * 9216;
    block();
    FEXPECT(gRec.ringing.empty(), "bars ahead: what rang ends");
}

void testSetcps() {
    start();
    tl::EvalResult r = eval("setcps 0.75");
    FEXPECT(r.ok && gHost.asked == 180.0f && r.cps == 0.75f, "asked %f, cps %f", (double)gHost.asked, (double)r.cps);
    FEXPECT(gR.cps() == 0.75f, "cps() at once: %f", (double)gR.cps());
    r = eval("setcps 2");
    FEXPECT(r.ok && gHost.asked == 480.0f && fabsf(r.cps - 400.0f / 240) < 1e-6f, "the tempo in force: %f", (double)r.cps);
    gSeq.bpm = 90;
    blocks(1);
    FEXPECT(gR.cps() == 0.375f, "cps() is the project's tempo: %f", (double)gR.cps());
    play();
    playTo(2 * 9216 + 4608);
    FEXPECT(gR.playing() && fabsf(gR.cyclePos() - 2.5f) < 0.01f, "cyclePos %f", (double)gR.cyclePos());
}

void testLit() {
    start();
    gR.setLit(true);
    good("d1 $ n \"0 1\" # s \"pad\"");
    const uint32_t hash = gR.status(0).next;
    blocks(1000);  // the clock of the lit steps goes on while stopped
    const uint32_t zero = gR.nowMs();
    play();
    playTo(9216 - 100);
    gR.update();
    FEXPECT(gRec.lits.size() >= 2, "%zu lit steps", gRec.lits.size());
    for (const Lit& l : gRec.lits) {
        const uint32_t at = l.at - zero;
        FEXPECT(l.hash == hash && (at <= 4 || (at >= 996 && at <= 1004)), "lit at %u ms", at);
        FEXPECT(l.dur >= 990 && l.dur <= 1010, "for %u ms", l.dur);
    }
}

// ---- time limit --------------------------------------------------------------------------------

uint32_t gClock = 0;
uint32_t clockUs() { return gClock += 100; }  // every look at the clock takes 100 us

void testBudget() {
    start();
    for (int d = 1; d <= 16; d++) good("d" + std::to_string(d) + " $ n \"0*16\" # s \"pad\"");
    play();
    playTo(2 * 9216 - 100);
    const size_t want = gRec.notes.size();
    FEXPECT(want == 512, "%zu notes", want);

    start();
    for (int d = 1; d <= 16; d++) good("d" + std::to_string(d) + " $ n \"0*16\" # s \"pad\"");
    play();
    uint32_t most = 0;
    while (gSeq.pos < 2 * 9216 - 100) {
        const uint32_t t0 = gClock;
        gR.update(clockUs, 1000);
        most = gClock - t0 > most ? gClock - t0 : most;
        gR.tick(gSeq.transport());
        gSeq.pos += gSeq.step();
    }
    FEXPECT(most >= 1000 && most <= 1400, "%u us in one call", most);
    FEXPECT(gRec.notes.size() == want, "%zu notes with a time limit, want %zu", gRec.notes.size(), want);
}

}  // namespace

void testFollow(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    testGrid();
    testTempoChange();
    testLengths();
    testStop();
    testPlayAgain();
    testBarLine();
    testEval();
    testExternalClock();
    testGoingBack();
    testJumps();
    testSetcps();
    testLit();
    testBudget();
    FEXPECT(gNested == 0 && gLocks == 0, "%d nested locks", gNested);
    printf("follow: %s\n", fail == f0 ? "ok" : "FAILED");
}
