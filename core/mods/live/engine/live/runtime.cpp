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
// Faster than this is a mistake (beats per minute, say), and would take all the processor has.
constexpr float kMaxCps = 50.0f;
// Slower than this, the scheduler's shortest window (1/1024 cycle) takes so long that the next setcps would wait for it.
constexpr float kMinCps = 0.01f;
constexpr tc::SrcRange kNowhere{-1, -1};

static_assert(VoicePool::kTrackNotes == tc::kMaxVoices && VoicePool::kTrackNotes <= tc::kMaxSampleOffs,
              "samples a pattern lets ring: the pool, the mapper and the scheduler have to agree");
static_assert(VoicePool::kMaxSynths <= 32 && tc::kSlots <= 32, "bit masks");
static_assert(Runtime::kMaxBody <= 65535, "NodeRange has 16 bits");

uint32_t hashBody(const char* text, int len) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < len; i++) h = (h ^ (uint8_t)text[i]) * 16777619u;
    return h;
}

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

// Parser errors that are about a name, not the syntax.
bool isUnknownName(const tc::Error& e) {
    static const char kStart[] = "unknown or unsupported";
    return !strncmp(e.msg, kStart, sizeof kStart - 1);
}

void lowerCase(const char* s, char* out, int cap) {
    int n = 0;
    for (; s[n] && n < cap - 1; n++) out[n] = (char)(s[n] >= 'A' && s[n] <= 'Z' ? s[n] + 32 : s[n]);
    out[n] = 0;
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

void Runtime::init(LiveHost* host, VoiceSink* sink, RuntimeEvents* events, int tracks, const Profile& profile,
                   tc::SchedulerHooks hooks) {
    host_ = host;
    sink_ = sink;
    events_ = events;
    hooks_ = hooks;
    profile_ = profile;
    tracks_ = tracks;
    settledBlocks_ = (int32_t)(profile.rateNum / profile.rateDen / 2 / tc::kBlockSamples);  // 500 ms
    lit_ = false;
    lastSerial_ = 0;
    names_.r = mapper_.r = gate_.r = drops_.r = this;
    mapper_.version = 0;
    drops_.lastTarget = 0;
    drops_.tracks = 0;
    drops_.voices = 0;
    drops_.load = 0;
    live_.clear();
    edit_.clear();
    edit_.setRanges(editRanges_);

    mapper_.init(&names_, (float)profile.rateNum / (float)profile.rateDen);
    sched_.init(&live_, queryBuf_, kQueryEvents, &mapper_, entries_, hooks);
    sched_.setSampleRate(profile.rateNum, profile.rateDen);
    if (profile.follow) sched_.setFollow();
    sched_.setSlotPlayers(profile.trackNotes);
    sched_.setLitStorage(litSrc_, litRing_);

    pool_.init(tracks, synths(), &drops_, profile.directTracks, profile.trackNotes);
    loading_ = 0;
    uint32_t silent = 0;
    for (int s = 0; s < synths(); s++) {
        const SynthState& state = host_->synth(s);
        if (state.loaded) pool_.setSynthVoices(s, state.voices);
        else silent |= 1u << s;
    }
    silentSynths_ = silent;

    memset(slot_, 0, sizeof slot_);
    for (int i = 0; i < tc::kSlots; i++) slot_[i].reported = status(i);
    memset(warn_, 0, sizeof warn_);
}

int Runtime::synths() const {
    const int n = host_->synthSlots();
    return n < VoicePool::kMaxSynths ? n : VoicePool::kMaxSynths;
}

uint32_t Runtime::blockMs(uint32_t block) const {
    return (uint32_t)((uint64_t)block * (uint64_t)(tc::kBlockSamples * 1000 * profile_.rateDen) / (uint64_t)profile_.rateNum);
}

float Runtime::cps() const {
    if (profile_.follow) return sched_.followCps();
    const tc::Q c = sched_.cps();
    return (float)c.n / (float)c.d;
}

float Runtime::cyclePos() const {
    if (profile_.follow) return (float)sched_.tick() / (float)tc::kTicksPerCycle;
    const tc::Q c = sched_.cycleAt(sched_.now());
    return (float)c.n / (float)c.d;
}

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
    if (len > kMaxBody) return reject("toolong", kNowhere, "the block is too long");
    tc::BlockSpan span[2];
    const int blocks = tc::splitBlocks(text, len, span, 2);
    if (blocks == 0) return reject("syntax", kNowhere, "nothing to evaluate");
    if (blocks != 1) return reject("syntax", tc::SrcRange{span[1].start, span[1].end}, "one statement at a time");
    const tc::SrcRange statement{span[0].start, span[0].end};

    tc::Error err;
    if (!tc::parseFile(edit_, text, len, err))
        return reject(isUnknownName(err) ? "check" : "syntax", wordAt(text, len, err.pos), err.msg);
    if (!edit_.cpsExpr && edit_.blockCount() == 0)  // the parser skips it
        return reject("syntax", statement, "hush isn't a pattern: expected d1 to d16, jumpMod, jumpIn or setcps");
    if (!tc::checkProgram(edit_, err)) return rejectNode("check", err, statement);
    return edit_.cpsExpr ? evalCps(statement) : evalPattern(text, len, statement);
}

EvalResult Runtime::evalCps(tc::SrcRange statement) {
    tc::SrcRange pos = edit_.range(edit_.cpsExpr);
    if (pos.start < 0) pos = statement;
    tc::Error err;
    const int n = tc::queryPattern(edit_, edit_.cpsExpr, tc::Arc{tc::Q{0, 1}, tc::Q{1, 1}}, queryBuf_, kQueryEvents, err);
    if (n < 0) return rejectNode("play", err, pos);
    if (n == 0 || queryBuf_[0].v.t != tc::VT::Num) return reject("check", pos, "setcps needs a number");
    const tc::Val& v = queryBuf_[0].v;
    const float f = tc::num(v);
    const tc::Q q = !(f >= kMinCps && f <= kMaxCps) ? tc::Q{0, 1} : v.exact ? v.q : tc::qmake(llroundf(f * 100000.0f), 100000);
    if (q.n <= 0) return reject("check", pos, "setcps takes 0.01 to 50 cycles per second");
    if (profile_.follow && host_->externalClock()) return reject("unsupported", pos, "the tempo comes from an external clock");
    if (profile_.follow) {
        sched_.expectTempo(host_->setTempo((float)q.n / (float)q.d * 240.0f));
        return EvalResult{true, -1, 0, cps(), nullptr, kNowhere, {0}};
    }
    sched_.setCps(q);
    return EvalResult{true, -1, 0, cps(), nullptr, kNowhere, {0}};
}

EvalResult Runtime::evalPattern(const char* text, int len, tc::SrcRange statement) {
    const int slot = edit_.blockSlot(edit_.blockAt(0));
    if (profile_.directTracks && slot >= tracks_) {
        char msg[64];
        snprintf(msg, sizeof msg, "the project has %d tracks: d%d can't play", tracks_, slot + 1);
        return reject("range", statement, msg);
    }
    tc::Error err;
    if (!tc::trackerCheck(edit_, slot, err, profile_.globalFx)) return rejectNode("check", err, statement);
    queue();  // a trial takes a while: what plays needs its notes first
    if (!sched_.trial(edit_, slot, err)) return rejectNode("play", err, statement);

    const int number = freeVersion(slot);
    uint16_t liveRoot = 0;
    if (!sched_.evaluate(edit_, slot, err, &liveRoot, (uint8_t)number)) return reject("busy", kNowhere, err.msg);

    // before the next queue(): a tree that fails is freed there
    Slot& s = slot_[slot];
    Version& v = s.versions[number];
    v.serial = ++lastSerial_;
    v.hash = hashBody(text, len);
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
        if ((int32_t)(sched_.block() - v[i].lastOnset) <= settledBlocks_ || (profile_.follow && sched_.queued(slot, (uint8_t)i))) continue;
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
            char word[tc::kMaxStringLen + 1];
            lowerCase(edit_.str((int)node.a), word, sizeof word);
            wanted = !strcmp(word, patch);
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

void Runtime::Mapper::commit(int slot, tc::Entry* e, int n) {
    if (r->profile_.trackNotes == 1) {  // of samples that start together the first one plays
        const tc::Entry* last = nullptr;
        for (int i = 0; i < n; i++) {
            if (e[i].kind != tc::EntryKind::Note) continue;
            if (last && last->block == e[i].block && last->offset == e[i].offset) {
                e[i].kind = tc::EntryKind::Control;
                r->note("ignored", slot, "a sample track plays one note at a time");
            } else {
                last = &e[i];
            }
        }
    }
    Version& v = r->slot_[slot].versions[version];
    if (n == 0) return;
    uint32_t last = e[n - 1].block;
    if (r->profile_.follow) {  // a tick
        const float ahead = (float)((int32_t)last - r->sched_.now()) / r->sched_.unitsPerSecond();
        const float blocks = ahead * (float)r->profile_.rateNum / (float)r->profile_.rateDen / tc::kBlockSamples;
        last = r->sched_.block() + (blocks > 0 ? (uint32_t)blocks + 1 : 0);
    }
    if ((int32_t)(last - v.lastOnset) > 0) v.lastOnset = last;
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
    if (profile_.follow) mapper_.setRate(sched_.unitsPerSecond());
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
    if (!profile_.loadSynths) return refuse("unsupported", "the project's synths play: none can be loaded");
    if (slot < 0 || slot >= synths()) return refuse("range", "there is no synth %d", slot + 1);
    if (voices < 0 || voices > VoicePool::kMaxPerTarget)
        return refuse("range", "a synth has 1 to %d voices", VoicePool::kMaxPerTarget);
    if (loading_ >> slot & 1) return refuse("busy", "synth %d is still loading", slot + 1);

    char text[96], engine[16] = "", patch[16];
    if (len < 0 || len >= (int)sizeof text) return refuse("check", "no patch has such a long name");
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
            most = max < 1 ? 1 : max > VoicePool::kMaxPerTarget ? VoicePool::kMaxPerTarget : max;
            memcpy(foundEngine, engineName, sizeof foundEngine);
        } else if (strcmp(foundEngine, engineName)) {
            return refuse("check", "two engines have it: use %s/%s or %s/%s", foundEngine, patch, engineName, patch);
        }
    }
    if (found < 0) return refuse("check", "no patch '%s%s%s'", engine, slash ? "/" : "", patch);
    if (voices > most) return refuse("range", "'%s' has at most %d voices", patch, most);
    if (voices == 0) {
        const SynthState& now = host_->synth(slot);
        voices = now.loaded && now.voices > 0 ? now.voices : VoicePool::kDefaultSynthVoices;
        if (voices > most) voices = most;
    }

    loading_ |= 1u << slot;
    memcpy(loadName_[slot], patch, sizeof patch);
    loadVoices_[slot] = voices;
    {
        Lock lock(hooks_);
        silentSynths_ = silentSynths_ | 1u << slot;
        pool_.silenceSynth(slot);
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
        silentSynths_ = silentSynths_ & ~(1u << slot);
    }
    events_->synthChanged(slot, ok, ok ? nullptr : err ? err : "the patch didn't load");
}

void Runtime::setTracks(int tracks) {
    tracks_ = tracks;
    for (int i = tracks < 0 ? 0 : tracks; profile_.directTracks && i < tc::kSlots; i++) {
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
        const uint32_t bit = 1u << s;
        Lock lock(hooks_);
        if (state.loaded) {
            pool_.setSynthVoices(s, state.voices);
            silentSynths_ = silentSynths_ & ~bit;
        } else {
            silentSynths_ = silentSynths_ | bit;
            pool_.silenceSynth(s);
        }
    }
}

void Runtime::setSynthBudget(int notes) {
    if (!profile_.synthBudget) return;
    Lock lock(hooks_);
    pool_.setSynthBudget(notes);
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

void Runtime::tick() { sched_.tick(gate_); }
void Runtime::tick(const tc::Transport& t) { sched_.tickFollow(gate_, t); }

uint16_t Runtime::Gate::noteOn(int slot, const tc::Entry& e, uint32_t late) {
    if (e.kind == tc::EntryKind::Synth && e.chan < VoicePool::kMaxSynths && (r->silentSynths_ >> e.chan & 1)) return 0;
    return r->pool_.noteOn(slot, e, late);
}
void Runtime::Gate::noteOff(int slot, uint8_t chan, uint8_t note, uint8_t offset, uint16_t tag) {
    r->pool_.noteOff(slot, chan, note, offset, tag);
}
void Runtime::Gate::allOff() { r->pool_.allOff(); }

void Runtime::Drops::start(const NoteStart& n) { r->sink_->start(n); }
void Runtime::Drops::stop(bool synth, int target, uint32_t id) {
    lastTarget = target;
    r->sink_->stop(synth, target, id);
}
void Runtime::Drops::dropped(int slot, char reason) {
    if (reason == 't') tracks = tracks | 1u << slot;
    if (reason == 'v') voices = voices | 1u << lastTarget;  // the pool has just stopped the note
    if (reason == 'l') load = load | 1u << slot;
    r->sink_->dropped(slot, reason);
}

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
            Warning* place = r->note("nopatch", slot, "synth %d has no patch loaded: evaluate synth %d \"\u2026\"", n, n);
            if (place) place->synth = n - 1;
        } else {
            r->note("name", slot, "no instrument or synth named '%s'", w.lastUnknown);
        }
    }
    if (w.clash != clash) r->note("name", slot, "'%s' is an instrument and a synth: playing the instrument", w.lastClash);
    if (w.ignored != ignored) r->note("ignored", slot, "'%s' does nothing on this sound", w.lastIgnored);
    if (w.noSound != noSound) r->note("ignored", slot, "a note without a sound: add s");
    if (w.droppedMods != mods) r->note("ignored", slot, "too many controls on one note");
    if (w.filterClash != filters) r->note("ignored", slot, "more than one filter on a note");
    if (plays && out.kind == tc::EntryKind::Note && r->profile_.directTracks && slot >= r->profile_.sampleTracks) {
        r->note("ignored", slot, "track %d is a MIDI track: it can't play samples", slot + 1);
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
    uint32_t tracks, voices, load;
    {
        Lock lock(hooks_);
        tracks = drops_.tracks, voices = drops_.voices, load = drops_.load;
        drops_.tracks = 0;
        drops_.voices = 0;
        drops_.load = 0;
    }
    const uint32_t now = nowMs();
    for (Warning& w : warn_)
        if (w.code && !w.pending && now - w.sentMs >= kWarnEveryMs) w.code = nullptr;
    for (int i = 0; i < 32 && (tracks | voices | load) >> i; i++) {
        if (tracks >> i & 1) note("tracks", i, "no free sample track: another pattern took its track");
        if (voices >> i & 1) note("voices", i, "synth %d ran out of voices (%d), so older notes were cut off", i + 1, pool_.synthVoices(i));
        if (load >> i & 1) note("load", i, "too many synth notes: dropped oldest note");
    }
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
