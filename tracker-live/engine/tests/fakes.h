// SPDX-License-Identifier: GPL-3.0-or-later
// What the runtime and server tests put around tl::Runtime: a project (FakeHost), a sequencer that
// plays it, and a Recorder of what comes out. Each test file sets up its own instruments and synths.
#pragma once
#include <math.h>
#include <stdio.h>
#include <string.h>

#include <map>
#include <string>
#include <vector>

#include "check.h"
#include "pools.h"
#include "runtime.h"

namespace fake {

// The interrupt lock (SchedulerHooks): never nested, never taken inside tick().
inline bool gInTick = false;
inline int gLocked = 0, gBadLock = 0;
inline int gFromTick = 0;  // events while in tick()
inline int gUnlocked = 0;  // stop() from the main loop without the lock: the interrupt could come in between
inline void lock() { gBadLock += gLocked++ != 0 || gInTick; }
inline void unlock() { gBadLock += --gLocked != 0; }
inline tc::SchedulerHooks hooks() { return tc::SchedulerHooks{lock, unlock}; }

// The engine's pools, the simulator's size, for every test.
inline tl::SimPools& pools() {
    static tl::SimPools p;
    return p;
}
// Queries and checks outside a Runtime (Runtime::init() does the same): from main(), before the tests.
inline void useEngineMemory() {
    const tl::PoolStorage s = pools().storage();
    tc::checkUseMemory(s.checker, s.terms, s.nodes);
    tc::engineUseMemory(s.engine, s.events, s.ctls, s.params, s.fnInfo);
}
// A program with its own nodes, as many as the simulator's programs have.
struct Prog : tc::Program {
    Prog() { setNodes(storage, tl::SimPools::kNodes); }
    Prog& operator=(const tc::Program& o) {
        tc::Program::operator=(o);
        return *this;
    }
    Prog& operator=(const Prog& o) { return *this = static_cast<const tc::Program&>(o); }

private:
    tc::Node storage[tl::SimPools::kNodes];
};

inline tc::InstrumentInfo sample(const char* file) { return tc::InstrumentInfo{true, tc::InstrKind::OneShot, 0, file}; }

struct Patch {
    std::string engine, name;
    int max;  // voices its engine allows
};

struct FakeHost : tl::LiveHost {
    struct Load {
        int slot, patch, voices;
    };
    std::vector<tc::InstrumentInfo> instruments;  // names must outlive them: literals
    std::vector<Patch> patches;
    std::vector<tl::SynthState> synths;
    std::vector<Load> loads;  // startLoad()s
    float bpm = 120;          // the project's tempo
    float asked = 0;          // the last setTempo()
    float most = tl::Runtime::kMaxBpm;
    bool canLoad = true;      // loadsSynths()
    bool freesOnLoad = true;  // a host that frees the old patch first
    int perSynth = tl::kMyVoicesPerSynth;  // voicesPerSynth()
    bool external = false, live = true;
    void (*mapping)() = nullptr;  // called once when a note is mapped, in the middle of update()

    void reset() { *this = FakeHost(); }
    // Patch p is in the slot now.
    void put(int slot, int p, int voices) {
        tl::SynthState& s = synths.at((size_t)slot);
        s.loaded = true;
        snprintf(s.engine, sizeof s.engine, "%s", patches.at((size_t)p).engine.c_str());
        snprintf(s.patch, sizeof s.patch, "%s", patches[(size_t)p].name.c_str());
        tc::patchToken(s.patch, s.name, sizeof s.name);
        s.voices = voices;
    }
    // A synth the project has, by its sound name.
    void own(int slot, const char* name, int voices) {
        tl::SynthState& s = synths.at((size_t)slot);
        s = tl::SynthState{};
        s.loaded = true;
        snprintf(s.name, sizeof s.name, "%s", name);
        s.voices = voices;
    }
    // The last load ends well.
    void finishLoad(tl::Runtime& r) {
        const Load l = loads.back();
        put(l.slot, l.patch, l.voices);
        r.loadDone(l.slot, true, nullptr);
    }

    int instrumentCount() const override { return (int)instruments.size(); }
    tc::InstrumentInfo instrument(int i) const override { return instruments.at((size_t)i); }
    uint8_t volumeStep(int, float) const override {
        void (*f)() = mapping;
        const_cast<FakeHost*>(this)->mapping = nullptr;
        if (f) f();
        return 50;
    }
    int synthSlots() const override { return (int)synths.size(); }
    const tl::SynthState& synth(int slot) const override { return synths.at((size_t)slot); }
    int voicesPerSynth() const override { return perSynth; }
    float setTempo(float b) override {
        asked = b;
        bpm = b > most ? most : b;
        return bpm;
    }
    bool externalClock() const override { return external; }
    bool liveOn() const override { return live; }
    bool loadsSynths() const override { return canLoad; }
    int patchCount() const override { return (int)patches.size(); }
    bool patch(int i, const char*& engine, const char*& name, int& maxVoices) const override {
        if (i < 0 || i >= patchCount()) return false;
        engine = patches[(size_t)i].engine.c_str(), name = patches[(size_t)i].name.c_str(), maxVoices = patches[(size_t)i].max;
        return true;
    }
    void startLoad(int slot, int p, int voices) override {
        loads.push_back({slot, p, voices});
        if (freesOnLoad) synths.at((size_t)slot).loaded = false;
    }
};

// The Tracker's sequencer: `pos` runs evenly from Play on; what it reports has the swing in it.
struct Sequencer {
    bool playing = true;
    double pos = 0;      // ticks since the first bar line after Play
    double bpm = 120;
    double swing = 0.5;  // share of two steps that the first one takes
    double pairs = 0;    // where a pair of steps starts: at Play
    double drift = 1;    // of its real speed, against its tempo
    double step() const { return bpm / 240 * tc::kTicksPerCycle * tc::kBlockSamples / tl::kSampleRate * drift; }
    int64_t reported() const {
        const double pair = pairs + floor((pos - pairs) / 1152) * 1152, in = (pos - pair) / 1152;
        const double warped = in < swing ? in / swing * 0.5 : 0.5 + (in - swing) / (1 - swing) * 0.5;
        return (int64_t)floor(pair + warped * 1152);
    }
    tc::Transport transport() const { return tc::Transport{playing, playing ? reported() : 0, (float)bpm}; }
    // One audio block.
    void tick(tl::Runtime& r) {
        gInTick = true;
        r.tick(transport());
        gInTick = false;
        if (playing) pos += step();
    }
};

struct Played {
    uint32_t at;  // block of the onset
    uint8_t offset;
    int slot;
    bool synth;
    int target, chan, note;
    uint32_t dur;  // samples
    uint32_t id;
    double tick;   // the sequencer's, at the onset
    bool operator==(const Played& o) const {
        return at == o.at && offset == o.offset && slot == o.slot && synth == o.synth && chan == o.chan && note == o.note;
    }
};
struct Stopped {
    uint32_t id;
    double tick;
};
struct Lit {
    int slot;
    uint32_t hash;
    tc::SrcRange r;
    uint32_t at, dur;
};
struct Changed {
    uint32_t ms;
    int slot;
    tl::SlotStatus s;
};
struct Warned {
    uint32_t ms;
    std::string code;
    int slot;
    std::string msg;
    int synth;
};

struct Recorder : tl::VoiceSink, tl::RuntimeEvents {
    const tl::Runtime* runtime = nullptr;  // for the time of events
    const Sequencer* seq = nullptr;        // for the ticks of notes
    std::vector<Played> notes;
    std::map<uint32_t, Played> ringing;
    std::vector<Stopped> stops;
    std::vector<Lit> lits;
    std::vector<Changed> slots;
    std::vector<Warned> warns;
    std::vector<std::string> synths;  // "slot ok", "slot failed err"

    Recorder() = default;
    Recorder(const tl::Runtime* r, const Sequencer* s) : runtime(r), seq(s) {}
    uint32_t ms() const { return runtime ? runtime->nowMs() : 0; }
    double tick() const { return seq ? seq->pos : 0; }

    void start(const tl::NoteStart& n) override {
        const double at = seq ? seq->pos + n.e->offset * seq->step() / tc::kBlockSamples : 0;
        const Played p{n.e->block, n.e->offset, n.slot, n.synth, n.target, n.e->chan, n.e->note, n.e->dur, n.id, at};
        notes.push_back(p);
        ringing[n.id] = p;
    }
    void stop(bool, int, uint32_t id) override {
        gUnlocked += !gInTick && !gLocked;
        ringing.erase(id);
        stops.push_back({id, tick()});
    }
    void slotChanged(int slot, const tl::SlotStatus& s) override {
        gFromTick += gInTick;
        slots.push_back({ms(), slot, s});
    }
    void synthChanged(int slot, bool ok, const char* err) override {
        gFromTick += gInTick;
        synths.push_back(std::to_string(slot) + (ok ? " ok" : " failed ") + (err ? err : ""));
    }
    void warn(const char* code, int slot, const char* msg, int synth) override {
        gFromTick += gInTick;
        warns.push_back({ms(), code, slot, msg, synth});
    }
    void lit(int slot, uint32_t hash, tc::SrcRange r, uint32_t at, uint32_t dur) override {
        gFromTick += gInTick;
        lits.push_back({slot, hash, r, at, dur});
    }

    std::vector<Changed> of(int slot) const {
        std::vector<Changed> out;
        for (const Changed& c : slots)
            if (c.slot == slot) out.push_back(c);
        return out;
    }
    // Warnings with this code and slot whose text has `part` in it.
    int warned(const char* code, int slot, const char* part) const {
        int n = 0;
        for (const Warned& w : warns) n += w.code == code && w.slot == slot && strstr(w.msg.c_str(), part);
        return n;
    }
    int count(bool synth) const {
        int n = 0;
        for (const Played& p : notes) n += p.synth == synth;
        return n;
    }
    // Notes ringing now of patterns first..last.
    int ringingFrom(int first, int last) const {
        int n = 0;
        for (const auto& r : ringing) n += r.second.slot >= first && r.second.slot <= last;
        return n;
    }
    // Synth notes ringing now on this synth slot.
    int ringingOn(int synth) const {
        int n = 0;
        for (const auto& r : ringing) n += r.second.synth && r.second.target == synth;
        return n;
    }
};

// What the scheduler gives a voice, for the tests below the runtime.
struct VoiceCall {
    uint32_t at;  // block it played in
    int slot;
    uint32_t block;
    uint8_t offset, note;
    uint32_t late;
    uint16_t tag;   // noteOn: what it returned; noteOff: what came back
    uint8_t chan;
    tc::Entry e;    // noteOn: the whole entry
    int64_t sample() const { return (int64_t)block * tc::kBlockSamples + offset; }
};
struct RecVoice : tc::Voice {
    std::vector<VoiceCall> on, off;
    int allOffs = 0;
    uint32_t now = 0;  // the block: the caller counts
    uint16_t nextTag = 1;
    uint16_t noteOn(int slot, const tc::Entry& e, uint32_t late) override {
        on.push_back(VoiceCall{now, slot, e.block, e.offset, e.note, late, nextTag, e.chan, e});
        return nextTag++;
    }
    void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) override {
        off.push_back(VoiceCall{now, slot, now, offset, note, 0, tag, chan, tc::Entry{}});
    }
    void allOff() override { allOffs++; }
};

}  // namespace fake
