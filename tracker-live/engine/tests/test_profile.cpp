// SPDX-License-Identifier: GPL-3.0-or-later
// The Tracker+ profile (engine/live/profile.h): dN on track N, one sample a track, no synth budget, 44.1 kHz.
// The timing of follow mode has its own tests; here the runtime keeps its own clock.
#include <stdio.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "profile.h"
#include "runtime.h"

using namespace tc;

namespace {

int *gPassP, *gFailP;

#define PEXPECT(cond, ...)                              \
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

// Two samples and one synth with 8 voices.
struct Host : tl::LiveHost {
    tl::SynthState synths[2] = {};
    Host() {
        synths[0].loaded = true;
        synths[0].voices = 8;
        snprintf(synths[0].name, sizeof synths[0].name, "pad");
    }
    int instrumentCount() const override { return 2; }
    InstrumentInfo instrument(int i) const override {
        return InstrumentInfo{true, InstrKind::OneShot, 0, i == 0 ? "bd.wav" : "sn.wav"};
    }
    uint8_t volumeStep(int, float) const override { return 50; }
    int synthSlots() const override { return 2; }
    int patchCount() const override { return 0; }
    bool patch(int, const char*&, const char*&, int&) const override { return false; }
    const tl::SynthState& synth(int slot) const override { return synths[slot]; }
    void startLoad(int, int, int) override {}
} gHost;

struct Played {
    int slot;
    bool synth;
    int target, note;
    uint32_t id;
};

struct Rec : tl::VoiceSink, tl::RuntimeEvents {
    std::vector<Played> notes;
    std::map<uint32_t, Played> ringing;
    std::string drops;
    struct Warned {
        std::string code, msg;
        int slot;
    };
    std::vector<Warned> warns;

    void start(const tl::NoteStart& n) override {
        const Played p{n.slot, n.synth, n.target, n.e->note, n.id};
        notes.push_back(p);
        ringing[n.id] = p;
    }
    void stop(bool, int, uint32_t id) override { ringing.erase(id); }
    void dropped(int, char reason) override { drops += reason; }
    void slotChanged(int, const tl::SlotStatus&) override {}
    void synthChanged(int, bool, const char*) override {}
    void warn(const char* code, int slot, const char* msg, int) override { warns.push_back({code, msg, slot}); }
    void lit(int, uint32_t, SrcRange, uint32_t, uint32_t) override {}

    int count(bool synth) const {
        return (int)std::count_if(notes.begin(), notes.end(), [&](const Played& p) { return p.synth == synth; });
    }
    int ringingFrom(int first, int last) const {
        int n = 0;
        for (const auto& r : ringing) n += r.second.slot >= first && r.second.slot <= last;
        return n;
    }
    bool warned(const char* code, int slot, const char* msg) const {
        for (const Warned& w : warns)
            if (w.code == code && w.slot == slot && w.msg == msg) return true;
        return false;
    }
} gRec;

tl::Runtime gR;

void start(int tracks = 16) {
    tl::Profile p = tl::kTrackerPlusProfile;
    p.follow = false;
    gRec = Rec();
    gR.init(&gHost, &gRec, &gRec, tracks, p);
}
void run(uint32_t ms) {
    const uint32_t end = gR.nowMs() + ms;
    while ((int32_t)(gR.nowMs() - end) < 0) {
        gR.update();
        gR.tick();
    }
    gR.update();
}
tl::EvalResult eval(const std::string& t) { return gR.eval(t.c_str(), (int)t.size()); }
void good(const std::string& t) {
    const tl::EvalResult r = eval(t);
    PEXPECT(r.ok, "%s: %s %s", t.c_str(), r.code ? r.code : "-", r.msg);
}
// From the start until one cycle of the patterns has played (0.575 cycles a second, from cycle 1 on).
void play(std::initializer_list<const char*> patterns) {
    start();
    for (const char* p : patterns) good(p);
    run(3400);
}
void refused(int tracks, const char* text, const char* code, const char* msg) {
    start(tracks);
    const tl::EvalResult r = eval(text);
    PEXPECT(!r.ok && r.code && !strcmp(r.code, code) && !strcmp(r.msg, msg), "%s: %s '%s'", text, r.code ? r.code : "ok", r.msg);
    PEXPECT(r.pos.start >= 0, "%s: no position", text);
}

void testTracks() {
    play({"d3 $ s \"bd*4\"", "d4 $ s \"sn*4\""});
    PEXPECT(gRec.count(false) == 8, "%d notes", gRec.count(false));
    for (const Played& p : gRec.notes) PEXPECT(p.target == p.slot, "d%d played on track %d", p.slot + 1, p.target + 1);
    PEXPECT(gRec.drops.empty(), "drops %s", gRec.drops.c_str());
    PEXPECT(gRec.ringing.size() == 2, "%zu ring: one sample a track", gRec.ringing.size());

    play({"d9 $ s \"bd*4\""});
    PEXPECT(gRec.notes.empty(), "a sample on a MIDI track");
    PEXPECT(gRec.warned("ignored", 8, "track 9 is a MIDI track: it can't play samples"), "no warning");
    play({"d9 $ n \"c'maj\" # s \"syn1\""});
    PEXPECT(gRec.count(true) == 3, "%d notes of a chord on a MIDI track", gRec.count(true));
}

void testChords() {
    play({"d1 $ n \"[0,4,7]\" # s \"bd\""});
    const int first = gRec.notes.empty() ? -1 : gRec.notes[0].note;
    PEXPECT(gRec.count(false) == 1, "%d notes of a sample chord", gRec.count(false));
    PEXPECT(gRec.warned("ignored", 0, "a sample track plays one note at a time"), "no warning");
    play({"d1 $ n \"0\" # s \"bd\""});
    PEXPECT(!gRec.notes.empty() && gRec.notes[0].note == first, "it plays the chord's first note");
    play({"d1 $ n \"0 4 7\" # s \"bd\""});
    PEXPECT(gRec.count(false) == 3 && gRec.warns.empty(), "one after the other: all of them play");
    play({"d1 $ n \"c'maj e'min\" # s \"syn1\""});
    PEXPECT(gRec.count(true) == 6 && gRec.warns.empty(), "synths keep their chords: %d", gRec.count(true));
    play({"d1 $ stack [n \"[0,4]\" # s \"syn1\", s \"bd\"]"});
    PEXPECT(gRec.count(true) == 2 && gRec.count(false) == 1 && gRec.warns.empty(), "a sample with a chord of a synth");
}

void testRefusals() {
    refused(8, "d9 $ s \"bd\"", "range", "the project has 8 tracks: d9 can't play");
    refused(12, "d13 $ s \"syn1\"", "range", "the project has 12 tracks: d13 can't play");
    refused(4, "d5 $ s \"bd\"", "range", "the project has 4 tracks: d5 can't play");
    for (const char* name : {"size", "sz", "delaytime", "delayt", "delayfeedback", "delayfb"}) {
        const std::string t = std::string("d1 $ s \"bd\" # ") + name + " 0.5";
        refused(16, t.c_str(), "check", (std::string(name) + " changes the project's reverb or delay: not from patterns").c_str());
    }
    play({"d1 $ s \"bd\" # room 0.5 # delay 0.5"});
    PEXPECT(gRec.count(false) == 1, "the sends are the track's own");
}

void testBudget() {
    start();
    gR.setSynthBudget(1);
    for (int d = 1; d <= 16; d++) good("d" + std::to_string(d) + " $ n \"[0,4,7]\" # s \"syn1\"");
    run(3000);
    PEXPECT(gRec.count(true) == 48, "%d notes", gRec.count(true));
    PEXPECT(gRec.ringing.size() == 8, "%zu ring: the synth's own voices", gRec.ringing.size());
    PEXPECT(gRec.drops.find('l') == std::string::npos, "dropped for the load");
}

void testRate() {
    start();
    for (int i = 0; i < 44100; i++) gR.tick();  // 128 samples each
    PEXPECT(gR.nowMs() == 128000, "%u ms after 128 s of samples", gR.nowMs());
}

void testSetTracks() {
    start();
    const std::string hold = " $ n \"0\" # s \"syn1\" # legato 0.95";
    for (int d : {1, 9, 16}) good("d" + std::to_string(d) + hold);
    run(2500);
    PEXPECT(gRec.ringingFrom(0, 0) == 1 && gRec.ringingFrom(8, 15) == 2, "they play");
    const uint32_t hash = gR.status(8).hash;
    gR.setTracks(8);
    PEXPECT(gRec.ringingFrom(8, 15) == 0, "%d still ring", gRec.ringingFrom(8, 15));
    PEXPECT(gRec.ringingFrom(0, 0) == 1, "d1 plays on");
    const tl::SlotStatus s = gR.status(8);
    PEXPECT(s.state == tl::SlotStatus::Stopped && s.errHash == hash && !strcmp(s.err, "the project has 8 tracks now"), "status: '%s'", s.err);
    PEXPECT(!gR.status(9).err[0], "a slot that had nothing has no error");
    gRec.notes.clear();
    run(4000);
    PEXPECT(gRec.count(true) > 0, "d1 goes on");
    for (const Played& p : gRec.notes) PEXPECT(p.slot == 0, "d%d still plays", p.slot + 1);
    PEXPECT(!strcmp(eval("d9" + hold).code ? eval("d9" + hold).code : "", "range"), "later ones follow the new count");

    gR.setTracks(16);
    good("d9" + hold);
    PEXPECT(!gR.status(8).err[0], "the error goes with a new text");
    gRec.notes.clear();
    run(4000);
    PEXPECT(gRec.ringingFrom(8, 8) == 1 || gRec.count(true) > 2, "d9 is back");

    // samples on a sample track, and one that is only queued yet
    start(8);
    good("d5 $ s \"bd*8\"");
    run(3000);
    good("d6 $ s \"bd*8\"");
    gR.setTracks(4);
    PEXPECT(gRec.ringing.empty(), "a sample rings on a hidden track");
    PEXPECT(gR.status(5).state == tl::SlotStatus::Stopped && gR.status(5).err[0], "a queued pattern stops too");
}

// The user changes a synth on the Tracker while it plays.
void testSynthsChanged() {
    start();
    good("d1 $ n \"[0,4,7]\" # s \"syn1\" # legato 0.95");
    run(2500);
    PEXPECT(gRec.ringing.size() == 3, "%zu ring", gRec.ringing.size());
    gHost.synths[0].voices = 2;
    gR.synthsChanged();
    PEXPECT(gRec.ringing.size() == 2, "%zu ring with 2 voices", gRec.ringing.size());
    gHost.synths[0].loaded = false;  // switched off
    gR.synthsChanged();
    PEXPECT(gRec.ringing.empty(), "%zu ring of a synth that is off", gRec.ringing.size());
    gRec.notes.clear();
    run(4000);
    PEXPECT(gRec.notes.empty(), "%zu notes for a synth that is off", gRec.notes.size());
    gHost.synths[0].loaded = true;
    gHost.synths[0].voices = 8;
    gR.synthsChanged();
    run(4000);
    PEXPECT(gRec.count(true) >= 3 && gRec.ringing.size() == 3, "on again: %d notes", gRec.count(true));
}

}  // namespace

void testProfile(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    testTracks();
    testChords();
    testRefusals();
    testBudget();
    testRate();
    testSetTracks();
    testSynthsChanged();
    printf("profile: %s\n", fail == f0 ? "ok" : "FAILED");
}
