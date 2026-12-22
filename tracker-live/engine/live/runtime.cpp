// SPDX-License-Identifier: GPL-3.0-or-later
#include "runtime.h"

#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "check.h"
#include "parse.h"

namespace tl {

namespace {

constexpr uint32_t kWarnEveryMs = 1000;
constexpr tc::SrcRange kNowhere{-1, -1};

static_assert(VoicePool::kMaxSynths <= 32 && tc::kSlots <= 32, "bit masks");
static_assert(Runtime::kMaxBody <= 65535, "NodeRange has 16 bits");

// An error position of the parser as a range: the word there, or else one character.
tc::SrcRange wordAt(const char* text, int len, int pos) {
    if (pos < 0 || len <= 0) return kNowhere;
    int a = pos < len ? pos : len - 1;
    auto inside = [&](int i) { return ((uint8_t)text[i] & 0xC0) == 0x80; };  // not the first byte of a character
    auto word = [&](int i) { return (uint8_t)text[i] < 0x80 && (isalnum((uint8_t)text[i]) || text[i] == '_'); };
    while (a > 0 && inside(a)) a--;
    int b = a + 1;
    if (word(a)) {
        while (b < len && word(b)) b++;
    } else {
        while (b < len && inside(b)) b++;
    }
    return tc::SrcRange{a, b};
}

bool sameStatus(const SlotStatus& a, const SlotStatus& b) {
    return a.state == b.state && a.hash == b.hash && a.next == b.next && a.muted == b.muted && a.errHash == b.errHash &&
           a.errPos.start == b.errPos.start && a.errPos.end == b.errPos.end && !strcmp(a.err, b.err);
}

__attribute__((format(printf, 2, 3))) LoadResult refuse(const char* code, const char* fmt, ...) {
    LoadResult r{code, {0}};
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(r.msg, sizeof r.msg, fmt, ap);
    va_end(ap);
    return r;
}

}  // namespace

// ---- set up ----------------------------------------------------------------------------

void Runtime::init(LiveHost* host, VoiceSink* sink, RuntimeEvents* events, int tracks, tc::SchedulerHooks hooks,
                   const PoolStorage& pools) {
    host_ = host;
    events_ = events;
    hooks_ = hooks;
    tracks_ = tracks;
    settledBlocks_ = kSampleRate / 2 / tc::kBlockSamples;  // 500 ms
    lit_ = false;
    lastSerial_ = 0;
    names_.r = mapper_.r = this;
    mapper_.version = 0;
    live_.setNodes(pools.live, pools.nodes);
    edit_.setNodes(pools.edit, pools.nodes);
    edit_.setRanges(pools.ranges);
    tc::checkUseMemory(pools.terms, pools.nodes);
    tc::engineUseMemory(pools.engine, pools.events, pools.ctls, pools.params);

    mapper_.init(&names_, (float)kSampleRate);
    sched_.init(&live_, queryBuf_, kQueryEvents, &mapper_, entries_, hooks);
    sched_.setSampleRate(kSampleRate, 1);
    sched_.setFollow();
    sched_.setSlotPlayers(1);
    sched_.setLitStorage(litSrc_, litRing_);

    pool_.init(tracks, synths(), host_->voicesPerSynth(), sink);
    loading_ = 0;
    for (int s = 0; s < synths(); s++) {
        const SynthState& state = host_->synth(s);
        if (state.loaded) pool_.setSynthVoices(s, state.voices);
        else pool_.setSilent(s, true);
    }

    memset(slot_, 0, sizeof slot_);
    for (int i = 0; i < tc::kSlots; i++) slot_[i].reported = status(i);
    memset(warn_, 0, sizeof warn_);
}

int Runtime::synths() const {
    const int n = host_->synthSlots();
    return n < VoicePool::kMaxSynths ? n : VoicePool::kMaxSynths;
}

uint32_t Runtime::blockMs(uint32_t block) { return (uint32_t)((uint64_t)block * (tc::kBlockSamples * 1000) / kSampleRate); }

float Runtime::cps() const { return sched_.followCps(); }


void Runtime::instrumentsChanged() { mapper_.instrumentsChanged(); }

// ---- evaluation --------------------------------------------------------------------------

EvalResult Runtime::reject(const char* code, tc::SrcRange pos, const char* msg) const {
    EvalResult r{false, -1, 0, cps(), code, pos, {0}};
    snprintf(r.msg, sizeof r.msg, "%s", msg);
    return r;
}

// At the node of `edit_` the error names, or the nearest one around it with a range.
EvalResult Runtime::rejectNode(const char* code, const tc::Error& err, tc::SrcRange statement) const {
    for (uint16_t n = err.node; n; n = edit_.parentOf(n)) {
        const tc::SrcRange r = edit_.range(n);
        if (r.start >= 0) return reject(code, r, err.msg);
    }
    return reject(code, statement, err.msg);
}

EvalResult Runtime::eval(const char* text, int len) {
    if (len > kMaxBody) return reject(code::kTooLong, kNowhere, "the block is too long");
    tc::BlockSpan span[2];
    const int blocks = tc::splitBlocks(text, len, span, 2);
    if (blocks == 0) return reject(code::kSyntax, kNowhere, "nothing to evaluate");
    if (blocks != 1) return reject(code::kSyntax, tc::SrcRange{span[1].start, span[1].end}, "one statement at a time");
    const tc::SrcRange statement{span[0].start, span[0].end};

    tc::Error err;
    if (!tc::parseFile(edit_, text, len, err))
        return reject(err.unknownName ? code::kCheck : code::kSyntax, wordAt(text, len, err.pos), err.msg);
    if (!edit_.cpsExpr && edit_.blockCount() == 0)  // the parser skips it
        return reject(code::kSyntax, statement, "hush isn't a pattern: expected d1 to d16, jumpMod, jumpIn or setcps");
    if (!tc::checkProgram(edit_, err)) return rejectNode(code::kCheck, err, statement);
    return edit_.cpsExpr ? evalCps(statement) : evalPattern(text, len, statement);
}

EvalResult Runtime::evalCps(tc::SrcRange statement) {
    tc::SrcRange pos = edit_.range(edit_.cpsExpr);
    if (pos.start < 0) pos = statement;
    tc::Error err;
    if (hooks_.clockUs) tc::setQueryDeadline(hooks_.clockUs, hooks_.clockUs() + tc::kLookaheadUs);
    const int n = tc::queryPattern(edit_, edit_.cpsExpr, tc::Arc{tc::Q{0, 1}, tc::Q{1, 1}}, queryBuf_, kQueryEvents, err);
    tc::setQueryDeadline(nullptr, 0);
    if (n < 0) return rejectNode(code::kPlay, err, pos);
    if (n == 0 || queryBuf_[0].v.t != tc::VT::Num) return reject(code::kCheck, pos, "setcps needs a number");
    const tc::Val& v = queryBuf_[0].v;
    const float bpm = tc::num(v) * 240.0f;  // a cycle is 4 beats
    if (!(bpm >= kMinBpm && bpm <= kMaxBpm))
        return reject(code::kCheck, pos, "setcps takes 0.1667 to 3.3333 cycles per second (40 to 800 BPM)");
    if (host_->externalClock()) return reject(code::kUnsupported, pos, "the tempo comes from an external clock");
    sched_.expectTempo(host_->setTempo(bpm));
    return EvalResult{true, -1, 0, cps(), nullptr, kNowhere, {0}};
}

EvalResult Runtime::evalPattern(const char* text, int len, tc::SrcRange statement) {
    const int slot = edit_.blockSlot(edit_.blockAt(0));
    if (slot >= tracks_) {
        char msg[64];
        snprintf(msg, sizeof msg, "the project has %d tracks: d%d can't play", tracks_, slot + 1);
        return reject(code::kRange, statement, msg);
    }
    tc::Error err;
    if (!tc::trackerCheck(edit_, slot, err)) return rejectNode(code::kCheck, err, statement);
    for (int n = 1; n < edit_.nodeEnd(); n++)  // as GHC refuses a typed hole
        if (edit_.at((uint16_t)n).kind == tc::Kind::Hole) {
            err.node = (uint16_t)n;
            snprintf(err.msg, sizeof err.msg, "a ?? hole: put a pattern in its place");
            return rejectNode(code::kCheck, err, statement);
        }

    const int number = freeVersion(slot);
    uint16_t liveRoot = 0;
    if (!sched_.evaluate(edit_, slot, err, &liveRoot, (uint8_t)number)) return reject(code::kBusy, kNowhere, err.msg);

    // before the next queue(): a tree that fails is freed there
    Slot& s = slot_[slot];
    Version& v = s.versions[number];
    v.serial = ++lastSerial_;
    v.hash = tc::fnv1a(text, len);
    v.litAfter = v.lastOnset;
    v.nnodes = 0;
    pairNodes(v, edit_.at(edit_.block[slot]).first, liveRoot, statement);
    bindSounds(v.bindings);
    mapper_.setBindings(slot, (uint8_t)number, &v.bindings);
    clearErrors(s);
    queue();
    return EvalResult{true, slot, v.hash, cps(), nullptr, kNowhere, {0}};
}

// The number for a new text: the oldest one the scheduler is done with, if possible one whose notes
// have all been played. The scheduler uses at most three, so there always is one.
int Runtime::freeVersion(int slot) const {
    const Version* v = slot_[slot].versions;
    int settled = -1, unused = -1;
    for (int i = 0; i < kVersions; i++) {
        if (sched_.usesVersion(slot, (uint8_t)i)) continue;
        if (unused < 0 || v[i].serial < v[unused].serial) unused = i;
        if ((int32_t)(sched_.block() - v[i].lastOnset) <= settledBlocks_ || sched_.queued(slot, (uint8_t)i)) continue;
        if (settled < 0 || v[i].serial < v[settled].serial) settled = i;
    }
    return settled >= 0 ? settled : unused;
}

// The text of every node of the live copy. Nodes without one get that of the node around them.
void Runtime::pairNodes(Version& v, uint16_t edit, uint16_t live, tc::SrcRange outer) const {
    if (v.nnodes == tc::kMaxBlockNodes) return;
    tc::SrcRange r = edit_.range(edit);
    if (r.start < 0) r = outer;
    v.nodes[v.nnodes++] = NodeRange{live, (uint16_t)r.start, (uint16_t)r.end};
    uint16_t a = edit_.at(edit).first, b = live_.at(live).first;
    for (; a && b; a = edit_.at(a).next, b = live_.at(b).next) pairNodes(v, a, b, r);
}

// Patch names keep meaning their synth slot, whatever is loaded there later. Any word counts: only
// those in `s` are ever looked up. synN and the names of instruments stay free, as a binding wins.
void Runtime::bindSounds(tc::SoundBindings& b) {
    constexpr int kItems = sizeof b.item / sizeof b.item[0];
    b.count = 0;
    for (int i = 0; i < synths() && b.count < kItems; i++) {
        const char* patch = names_.synthName(i);
        if (!patch || tc::synthNumber(patch) || mapper_.findInstrument(patch) >= 0) continue;
        bool wanted = false, taken = false;
        for (int n = 1; n < edit_.nodeEnd() && !wanted; n++) {
            const tc::Node& node = edit_.at((uint16_t)n);
            if (node.kind != tc::Kind::MWord) continue;
            wanted = tc::nameIs(edit_.str((int)node.a), patch);
        }
        for (int k = 0; k < b.count; k++) taken = taken || !strcmp(b.item[k].name, patch);  // the first slot with it
        if (!wanted || taken) continue;
        snprintf(b.item[b.count].name, sizeof b.item[0].name, "%s", patch);
        b.item[b.count++].synth = (int8_t)i;
    }
}

// ---- pattern slots -------------------------------------------------------------------------

void Runtime::clearErrors(Slot& s) {
    s.fail.set = false;
    for (int i = 0; i < s.nstarts; i++) s.starts[i].fail.set = false;
}

void Runtime::silence(int slot) {
    if (slot < 0 || slot >= tc::kSlots) return;
    sched_.silence(slot);
    clearErrors(slot_[slot]);
    queue();
}

void Runtime::mute(int slot, bool on) {
    if (slot >= 0 && slot < tc::kSlots) sched_.setMuted(slot, on);
}

void Runtime::unmuteAll() { sched_.unmuteAll(); }

void Runtime::hush() {
    sched_.hush();
    for (Slot& s : slot_) {
        s.serial = s.hash = 0;
        s.nstarts = 0;
        s.fail.set = false;
    }
}

SlotStatus Runtime::status(int slot) const {
    SlotStatus out{SlotStatus::Stopped, 0, 0, false, {0}, 0, kNowhere};
    if (slot < 0 || slot >= tc::kSlots) return out;
    const Slot& s = slot_[slot];
    const tc::SlotVersions v = sched_.versions(slot);
    uint32_t next = 0;  // serial of the newest text still to be heard; one that was heard before is a fallback
    if (v.queued) {
        next = s.versions[v.queuedVersion].serial;
        out.next = s.versions[v.queuedVersion].hash;
    }
    for (int i = 0; i < s.nstarts && !v.queued; i++)
        if (s.starts[i].serial > s.serial && s.starts[i].serial > next) {
            next = s.starts[i].serial;
            out.next = s.starts[i].hash;
        }
    out.hash = s.hash;
    out.state = s.serial ? SlotStatus::Playing : next ? SlotStatus::Queued : SlotStatus::Stopped;
    out.muted = sched_.muted(slot);
    if (s.fail.set) {
        snprintf(out.err, sizeof out.err, "%s", s.fail.msg);
        out.errHash = s.fail.hash;
        out.errPos = s.fail.pos;
    }
    return out;
}

// ---- what is heard when ----------------------------------------------------------------------
// The scheduler works up to 250 ms ahead. It tells the mapper before each window which version it
// queries, so every change of version is noted there, with the time it will be heard.

uint32_t Runtime::lastSerial(const Slot& s) { return s.nstarts ? s.starts[s.nstarts - 1].serial : s.serial; }

void Runtime::addStart(int slot, int64_t sample, uint32_t serial, uint32_t hash, const Failure& fail) {
    Slot& s = slot_[slot];
    while (s.nstarts && s.starts[s.nstarts - 1].sample >= sample) s.nstarts--;  // replaced before it was heard
    if (s.nstarts == kStarts) {  // more changes than fit in the lookahead: the first one is shown early
        s.serial = s.starts[0].serial;
        s.hash = s.starts[0].hash;
        memmove(s.starts, s.starts + 1, sizeof s.starts[0] * (kStarts - 1));
        s.nstarts--;
    }
    s.starts[s.nstarts++] = Start{sample, serial, hash, fail};
}

// The scheduler's last failure of the slot, if it is a new one.
bool Runtime::takeFailure(int slot, Failure& out) {
    out.set = false;
    Slot& s = slot_[slot];
    const tc::Error* e = sched_.error(slot);
    if (!e) return false;
    const Version& v = s.versions[sched_.errorVersion(slot)];
    if (v.serial == s.failSeen) return false;
    s.failSeen = v.serial;
    out.set = true;
    out.hash = v.hash;
    out.pos = tc::SrcRange{v.nodes[0].start, v.nodes[0].end};  // the whole pattern
    for (int i = 0; i < v.nnodes; i++)
        if (v.nodes[i].node == e->node) out.pos = tc::SrcRange{v.nodes[i].start, v.nodes[i].end};
    snprintf(out.msg, sizeof out.msg, "%s", e->msg);
    return true;
}

void Runtime::Mapper::begin(int slot, uint8_t number) {
    tc::TrackerMapper::begin(slot, number);
    version = number;
    Slot& s = r->slot_[slot];
    const Version& v = s.versions[number];
    const int64_t at = r->sched_.sampleAt(r->sched_.horizon(slot));
    Failure fail;
    if (r->takeFailure(slot, fail) && at > s.window) {  // nothing played between the failure and this version
        r->addStart(slot, s.window, 0, 0, fail);
        fail.set = false;
    }
    s.window = at;
    if (v.serial != lastSerial(s)) r->addStart(slot, at, v.serial, v.hash, fail);
}

// Of samples that start together the first one plays.
int Runtime::Mapper::commit(int slot, tc::Entry* e, int n) {
    int kept = 0;
    const tc::Entry* sample = nullptr;  // the last one kept
    for (int i = 0; i < n; i++) {
        if (e[i].kind == tc::EntryKind::Note && sample && sample->block == e[i].block && sample->offset == e[i].offset) {
            r->note(code::kIgnored, slot, "a sample track plays one note at a time");
            continue;
        }
        e[kept] = e[i];
        if (e[kept].kind == tc::EntryKind::Note) sample = &e[kept];
        kept++;
    }
    if (kept == 0) return 0;
    // the block of the last onset, at the tempo now: its entry's time is a tick
    Version& v = r->slot_[slot].versions[version];
    const float ahead = (float)((int32_t)e[kept - 1].block - r->sched_.now()) / r->sched_.unitsPerSecond();
    const float blocks = ahead * kSampleRate / tc::kBlockSamples;
    const uint32_t last = r->sched_.block() + (blocks > 0 ? (uint32_t)blocks + 1 : 0);
    if ((int32_t)(last - v.lastOnset) > 0) v.lastOnset = last;
    return kept;
}

// What was to be heard later never is; begin() notes the new starts. A slot without a pattern is silent now.
void Runtime::Mapper::restarted(int64_t at) {
    for (int i = 0; i < tc::kSlots; i++) {
        Slot& s = r->slot_[i];
        for (int k = 0; k < s.nstarts; k++)
            if (s.starts[k].fail.set) s.fail = s.starts[k].fail;
        s.nstarts = 0;
        s.window = at;
        if (!r->sched_.playing(i)) s.serial = s.hash = 0;
    }
}

void Runtime::queue(uint32_t (*clockUs)(), uint32_t budgetUs) {
    mapper_.setRate(sched_.unitsPerSecond());
    sched_.update(clockUs, budgetUs);
    for (int i = 0; i < tc::kSlots; i++) {
        Slot& s = slot_[i];
        Failure fail;
        const bool failed = takeFailure(i, fail);
        if (!sched_.versions(i).playing && lastSerial(s) != 0)  // silenced, or failed with nothing to go back to
            addStart(i, failed ? s.window : sched_.sampleAt(sched_.horizon(i)), 0, 0, fail);
        if (s.nstarts && !lastSerial(s) && !playing()) {  // while stopped it is silent already
            if (s.starts[s.nstarts - 1].fail.set) s.fail = s.starts[s.nstarts - 1].fail;
            s.nstarts = 0;
            s.serial = s.hash = 0;
        }
    }
}

// ---- synths ------------------------------------------------------------------------------------

LoadResult Runtime::loadSynth(int slot, int voices, const char* name, int len) {
    if (!host_->loadsSynths()) return refuse(code::kUnsupported, "this Tracker loads no patches: set its synths in the project");
    if (slot < 0 || slot >= synths()) return refuse(code::kRange, "there is no synth %d", slot + 1);
    if (voices < 0 || voices > pool_.voicesPerSynth()) return refuse(code::kRange, "a synth has 1 to %d voices", pool_.voicesPerSynth());
    if (loading_ >> slot & 1) return refuse(code::kBusy, "synth %d is still loading", slot + 1);

    char text[96], engine[16] = "", patch[16];
    if (len < 0 || len >= (int)sizeof text) return refuse(code::kCheck, "no patch has such a long name");
    memcpy(text, name, (size_t)len);
    text[len] = 0;
    char* slash = strchr(text, '/');
    if (slash) {
        *slash = 0;
        tc::patchToken(text, engine, sizeof engine);
    }
    tc::patchToken(slash ? slash + 1 : text, patch, sizeof patch);

    int found = -1, most = 0;
    char foundEngine[16] = "";
    for (int i = 0; i < host_->patchCount(); i++) {
        const char *e, *p;
        int max;
        if (!host_->patch(i, e, p, max)) continue;
        char engineName[16], patchName[16];
        tc::patchToken(e, engineName, sizeof engineName);
        tc::patchToken(p, patchName, sizeof patchName);
        if (strcmp(patchName, patch) || (slash && strcmp(engineName, engine))) continue;
        if (found < 0) {
            found = i;
            most = max < 1 ? 1 : max > pool_.voicesPerSynth() ? pool_.voicesPerSynth() : max;
            memcpy(foundEngine, engineName, sizeof foundEngine);
        } else if (strcmp(foundEngine, engineName)) {
            return refuse(code::kCheck, "two engines have it: use %s/%s or %s/%s", foundEngine, patch, engineName, patch);
        }
    }
    if (found < 0) return refuse(code::kCheck, "no patch '%s%s%s'", engine, slash ? "/" : "", patch);
    if (voices > most) return refuse(code::kRange, "'%s' has at most %d voices", patch, most);
    if (voices == 0) {  // the synth keeps its voices
        const SynthState& now = host_->synth(slot);
        if (!now.loaded || now.voices < 1) return refuse(code::kRange, "synth %d has no voices: say how many it gets", slot + 1);
        voices = now.voices > most ? most : now.voices;
    }

    loading_ |= 1u << slot;
    memcpy(loadName_[slot], patch, sizeof patch);
    loadVoices_[slot] = voices;
    {
        Lock lock(hooks_);
        pool_.setSilent(slot, true);
    }
    host_->startLoad(slot, found, voices);
    return LoadResult{nullptr, {0}};
}

void Runtime::loadDone(int slot, bool ok, const char* err) {
    if (slot < 0 || slot >= synths() || !(loading_ >> slot & 1)) return;
    loading_ &= ~(1u << slot);
    if (ok || host_->synth(slot).loaded) {  // the new patch, or the one before
        Lock lock(hooks_);
        if (ok) pool_.setSynthVoices(slot, loadVoices_[slot]);
        pool_.setSilent(slot, false);
    }
    events_->synthChanged(slot, ok, ok ? nullptr : err ? err : "the patch didn't load");
}

void Runtime::setTracks(int tracks) {
    tracks_ = tracks;
    for (int i = tracks < 0 ? 0 : tracks; i < tc::kSlots; i++) {
        const SlotStatus was = status(i);
        if (was.state == SlotStatus::Stopped) continue;
        sched_.stop(i);
        Slot& s = slot_[i];
        s.serial = s.hash = 0;
        s.nstarts = 0;
        s.fail.set = true;
        s.fail.hash = was.hash ? was.hash : was.next;
        s.fail.pos = kNowhere;
        snprintf(s.fail.msg, sizeof s.fail.msg, "the project has %d tracks now", tracks);
    }
    Lock lock(hooks_);
    pool_.setTracks(tracks);
}

void Runtime::synthsChanged() {
    for (int s = 0; s < synths(); s++) {
        if (loading_ >> s & 1) continue;
        const SynthState& state = host_->synth(s);
        Lock lock(hooks_);
        if (state.loaded) pool_.setSynthVoices(s, state.voices);
        pool_.setSilent(s, !state.loaded);
    }
}

void Runtime::finished(uint32_t id) {
    Lock lock(hooks_);
    pool_.finished(id);
}

int Runtime::Names::instrumentCount() const { return r->host_->instrumentCount(); }
tc::InstrumentInfo Runtime::Names::instrument(int i) const { return r->host_->instrument(i); }
uint8_t Runtime::Names::volumeStep(int i, float ratio) const { return r->host_->volumeStep(i, ratio); }
int Runtime::Names::synthSlots() const { return r->synths(); }
const char* Runtime::Names::synthName(int slot) const {
    return r->loading_ >> slot & 1 ? r->loadName_[slot] : r->host_->synthName(slot);
}
int Runtime::Names::fallbackInstrument(const char* name) const { return r->host_->fallbackInstrument(name); }

// ---- audio interrupt ---------------------------------------------------------------------------

void Runtime::tick(const tc::Transport& t) { sched_.tickFollow(pool_, t); }

// ---- delivery ----------------------------------------------------------------------------------

void Runtime::update(uint32_t (*clockUs)(), uint32_t budgetUs) {
    queue(clockUs, budgetUs);
    reportSlots();
    reportWarnings();
    reportLit();
}

void Runtime::reportSlots() {
    const int64_t now = sched_.now();
    for (int i = 0; i < tc::kSlots; i++) {
        Slot& s = slot_[i];
        while (s.nstarts && s.starts[0].sample < now) {
            const Start& first = s.starts[0];
            s.serial = first.serial;
            s.hash = first.hash;
            if (first.fail.set) s.fail = first.fail;
            s.nstarts--;
            memmove(s.starts, s.starts + 1, sizeof s.starts[0] * (size_t)s.nstarts);
        }
        const SlotStatus st = status(i);
        if (sameStatus(st, s.reported)) continue;
        s.reported = st;
        events_->slotChanged(i, st);
    }
}

bool Runtime::Mapper::map(const tc::Program& p, int slot, const tc::Event& e, float samplesPerCycle, float lenSamples,
                          tc::Entry& out) {
    const tc::MapWarnings& w = warnings(slot);  // it only keeps the last name: look after every note
    const uint32_t unknown = w.unknownName, noSound = w.noSound, mods = w.droppedMods, filters = w.filterClash,
                   ignored = w.ignored, clash = w.clash;
    const bool plays = tc::TrackerMapper::map(p, slot, e, samplesPerCycle, lenSamples, out);
    if (w.unknownName != unknown) {
        const int n = tc::synthNumber(w.lastUnknown);
        if (n && n <= r->synths()) {
            Warning* place = r->host_->loadsSynths()
                                 ? r->note(code::kNoPatch, slot, "synth %d has no patch loaded: evaluate synth %d \"\u2026\"", n, n)
                                 : r->note(code::kNoPatch, slot, "synth %d is off: give it voices in the project", n);
            if (place) place->synth = n - 1;
        } else {
            r->note(code::kName, slot, "no instrument or synth named '%s'", w.lastUnknown);
        }
    }
    if (w.clash != clash) r->note(code::kName, slot, "'%s' is an instrument and a synth: playing the instrument", w.lastClash);
    if (w.ignored != ignored) r->note(code::kIgnored, slot, "'%s' does nothing on this sound", w.lastIgnored);
    if (w.noSound != noSound) r->note(code::kIgnored, slot, "a note without a sound: add s");
    if (w.droppedMods != mods) r->note(code::kIgnored, slot, "too many controls on one note");
    if (w.filterClash != filters) r->note(code::kIgnored, slot, "more than one filter on a note");
    if (plays && out.kind == tc::EntryKind::Note && slot >= VoicePool::kSampleTracks) {
        r->note(code::kIgnored, slot, "track %d can't play samples: tracks 1 to %d can", slot + 1, VoicePool::kSampleTracks);
        return false;
    }
    return plays;
}

// Queues a warning, unless it waits already or was sent less than a second ago: then nullptr.
Runtime::Warning* Runtime::note(const char* code, int slot, const char* fmt, ...) {
    char msg[sizeof warn_[0].msg];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    Warning* place = nullptr;
    for (Warning& w : warn_) {
        if (!w.code) {
            if (!place) place = &w;
        } else if (w.slot == slot && !strcmp(w.code, code) && !strcmp(w.msg, msg)) {
            return nullptr;
        }
    }
    if (!place) return nullptr;  // over kWarnings different ones in a second
    place->code = code;
    place->slot = slot;
    place->synth = -1;
    place->pending = true;
    memcpy(place->msg, msg, sizeof msg);
    return place;
}

void Runtime::reportWarnings() {
    uint32_t voices;
    {
        Lock lock(hooks_);
        voices = pool_.takeOutOfVoices();
    }
    const uint32_t now = nowMs();
    for (Warning& w : warn_)
        if (w.code && !w.pending && now - w.sentMs >= kWarnEveryMs) w.code = nullptr;
    for (int i = 0; i < VoicePool::kMaxSynths && voices >> i; i++)
        if (voices >> i & 1) note(code::kVoices, i, "synth %d ran out of voices (%d), so older notes were cut off", i + 1, pool_.synthVoices(i));
    for (Warning& w : warn_) {
        if (!w.code || !w.pending) continue;
        w.pending = false;
        w.sentMs = now;
        if (w.synth >= 0 && names_.synthName(w.synth)) continue;  // it has got one since
        events_->warn(w.code, w.slot, w.msg, w.synth);
    }
}

void Runtime::reportLit() {
    tc::LitRecord records[16];
    while (const int n = sched_.takeLit(records, 16)) {
        for (int k = 0; k < n && lit_; k++) {
            const tc::LitRecord& l = records[k];
            const int slot = l.slotAndCount >> 4, steps = l.slotAndCount & 15;
            const Version& v = slot_[slot].versions[l.version];
            if ((int32_t)(l.block - v.litAfter) <= 0) continue;  // can be a note of the text that had the number before
            const uint32_t ms = blockMs(l.durBlocks);
            for (int j = 0; j < steps; j++)
                for (int i = 0; i < v.nnodes; i++)
                    if (v.nodes[i].node == l.src[j]) {
                        events_->lit(slot, v.hash, tc::SrcRange{v.nodes[i].start, v.nodes[i].end}, blockMs(l.block),
                                     l.durBlocks ? ms : kPlayOutMs);
                        break;
                    }
        }
    }
}

}  // namespace tl
