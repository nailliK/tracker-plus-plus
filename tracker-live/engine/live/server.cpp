// SPDX-License-Identifier: GPL-3.0-or-later
#include "server.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "library.h"
#include "numfmt.h"

namespace tl {

namespace {

// A float in the g format with 6 digits, without the heap: Num(x).s lasts to the end of the statement.
struct Num {
    char s[24];
    explicit Num(float v) { tc::formatG(s, (int)sizeof s, v, 6); }
};

constexpr uint32_t kBodyMs = 1000;   // a body may stop for this long
constexpr uint32_t kQuietMs = 200;   // silence that ends SkipAll; a host waits for 250
constexpr uint32_t kHeldUpMs = 10;   // since the last poll(): longer, and input may have waited meanwhile
constexpr uint32_t kLitEveryMs = 52; // 18 blocks of audio: just under 20 lines a second
constexpr uint32_t kLitLateMs = 1000;  // a step that is over, and older than this, isn't sent any more
constexpr int64_t kMaxId = 2147483647;
constexpr int kListText = 440;       // longest name in a list item, as sent: two fit in a line with the rest

const char* kindName(tc::InstrKind k) {
    switch (k) {
        case tc::InstrKind::OneShot: return "oneshot";
        case tc::InstrKind::Loop: return "loop";
        case tc::InstrKind::Slice: return "slice";
        case tc::InstrKind::Granular: return "granular";
        case tc::InstrKind::Wavetable: return "wavetable";
    }
    return "oneshot";
}

// Bytes of the UTF-8 character at `s`; 1 for a byte that isn't part of one, 0 if the text ends inside it.
int characterSize(const uint8_t* s) {
    const int size = *s >= 0xF0 && *s < 0xF8 ? 4 : *s >= 0xE0 && *s < 0xF0 ? 3 : *s >= 0xC0 && *s < 0xE0 ? 2 : 1;
    for (int i = 1; i < size; i++) {
        if (!s[i]) return 0;
        if ((s[i] & 0xC0) != 0x80) return 1;
    }
    return size;
}

const char kBye[] = "@! bye\n";

float cycle(const Runtime& r) {  // before the first bar line it is 0
    const float c = r.cyclePos();
    return c > 0 ? c : 0;
}

bool isEmpty(const SlotStatus& s) { return s.state == SlotStatus::Stopped && !s.hash && !s.next && !s.muted && !s.err[0]; }

}  // namespace

// ---- lines and queues ---------------------------------------------------------------------

void Server::Line::add(const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    const int space = kMaxLine - len_;  // vsnprintf's closing 0 takes the place of the LF
    const int n = vsnprintf(buf_ + len_, (size_t)space, fmt, ap);
    va_end(ap);
    if (n > 0) len_ += n < space ? n : space - 1;
}

void Server::Line::text(const char* key, const char* value, int most) {
    add(" %s=\"", key);
    int left = room() - 1;  // without the closing quote
    if (left > most) left = most;
    const uint8_t* s = (const uint8_t*)value;
    while (*s) {
        const uint8_t c = *s;
        char escape[5] = "";
        int from = 1;
        if (c == '"' || c == '\\') snprintf(escape, sizeof escape, "\\%c", c);
        else if (c == '\n') snprintf(escape, sizeof escape, "\\n");
        else if (c < 0x20 || c == 0x7F) snprintf(escape, sizeof escape, "\\x%02x", c);
        else from = characterSize(s);
        const int size = escape[0] ? (int)strlen(escape) : from;
        if (!size || size > left) break;
        memcpy(buf_ + len_, escape[0] ? escape : (const char*)s, (size_t)size);
        len_ += size;
        left -= size;
        s += from;
    }
    add("\"");
}

template <int kSize>
bool Server::Queue<kSize>::push(const Line& line) {
    if (line.size() > room()) return false;
    for (int i = 0; i < line.size(); i++) buf_[(head_ + count_ + i) % kSize] = line.data()[i];
    count_ += line.size();
    return true;
}

template <int kSize>
int Server::Queue<kSize>::pop(uint8_t* out, int cap, bool& ended) {
    int n = 0;
    ended = false;
    while (n < cap && count_ && !ended) {
        const char c = buf_[head_];
        head_ = (head_ + 1) % kSize;
        count_--;
        out[n++] = (uint8_t)c;
        ended = c == '\n';
    }
    return n;
}

template <int kSize>
void Server::Queue<kSize>::keepFirstLine() {
    int n = 0;
    while (n < count_ && buf_[(head_ + n) % kSize] != '\n') n++;
    if (n < count_) count_ = n + 1;
}

bool Server::Word::is(const char* text) const { return (int)strlen(text) == len && !memcmp(s, text, (size_t)len); }

// ---- set up ----------------------------------------------------------------------------------

void Server::init(Runtime* runtime, LiveHost* host, const DeviceInfo& info) {
    runtime_ = runtime;
    host_ = host;
    info_ = info;
    load_ = 0;
    lastPollMs_ = 0;
    lastTempoMs_ = runtime_->nowMs() - kTempoEveryMs;
    lit_ = false;
    nsteps_ = firstStep_ = 0;
    lastLitMs_ = runtime_->nowMs() - kLitEveryMs;
    connected();
}

void Server::connected() {
    input_ = Input::Request;
    requestLen_ = bodyLen_ = bodyWanted_ = 0;
    replies_.clear();
    list_ = List::None;
    events_.clear();
    sending_ = Sending::None;
    bye_ = false;
    byeSent_ = 0;
    startSession();
}

// No events from before, but the line being sent goes out whole.
void Server::startSession() {
    if (sending_ == Sending::Event) events_.keepFirstLine();
    else events_.clear();
    missedSlots_ = missedSynths_ = failedSynths_ = 0;
    missedLibrary_ = missedTracks_ = missedTransport_ = missedLive_ = false;
    toldCps_ = runtime_->cps();
    setLit(false);
}

void Server::setLit(bool on) {
    if (on != lit_) nsteps_ = firstStep_ = 0;
    lit_ = on;
    runtime_->setLit(on);
}

int Server::synths() const {
    const int n = host_->synthSlots();
    return n < VoicePool::kMaxSynths ? n : VoicePool::kMaxSynths;
}

// ---- input -------------------------------------------------------------------------------------

int Server::receive(const uint8_t* data, int len, uint32_t nowMs) {
    int i = 0;
    if (nowMs - lastPollMs_ <= kHeldUpMs) endQuiet(nowMs);
    while (i < len) {
        if (input_ == Input::SkipAll) i = len;
        // Every reply has room before its request is read. Nothing fills the queue while a body comes
        // in, so a body never waits here.
        if (i == len || !ready()) break;
        const char c = (char)data[i++];
        switch (input_) {
            case Input::Request:
                if (c == '\n') takeLine();
                else if (requestLen_ == kMaxLine - 1) lineTooLong();
                else request_[requestLen_++] = c;
                break;
            case Input::Body:
                body_[bodyLen_++] = c;
                if (bodyLen_ == bodyWanted_) takeBody();
                break;
            case Input::SkipLine:
                if (c == '\n') input_ = Input::Request;
                break;
            case Input::SkipAll: break;
        }
    }
    if (i > 0) lastInputMs_ = nowMs;
    return i;
}

void Server::endQuiet(uint32_t nowMs) {
    if (input_ == Input::SkipAll && nowMs - lastInputMs_ >= kQuietMs) input_ = Input::Request;
}

// After a pass that took long, what came in meanwhile counts first: receive() comes before this, and
// doesn't take the time until now for quiet or for a body that stopped.
void Server::poll(uint32_t nowMs) {
    lastPollMs_ = nowMs;
    checkTempo(nowMs);
    endQuiet(nowMs);
    if (input_ == Input::Body && nowMs - lastInputMs_ >= kBodyMs) {
        error("timeout", "the rest of the text didn't arrive");
        discardInput();
        lastInputMs_ = nowMs;
    }
}

// Decimal digits only; -1 for anything else. Large numbers come out as some large number.
int64_t Server::number(const Word& w) {
    int64_t n = 0;
    for (int i = 0; i < w.len; i++) {
        if (w.s[i] < '0' || w.s[i] > '9') return -1;
        n = n * 10 + (w.s[i] - '0');
        if (n > kMaxId) n = kMaxId + 1;
    }
    return w.len ? n : -1;
}

// 0 if it isn't a valid id.
uint32_t Server::idOf(const Word& w) {
    const int64_t n = number(w);
    return n >= 1 && n <= kMaxId ? (uint32_t)n : 0;
}

int Server::words(Word* w, int most) const {
    int n = 0;
    for (int i = 0; i < requestLen_;) {
        if (request_[i] == ' ') {
            i++;
            continue;
        }
        const int from = i;
        while (i < requestLen_ && request_[i] != ' ') i++;
        if (n == most) return most + 1;
        w[n++] = Word{request_ + from, i - from};
    }
    return n;
}

void Server::lineTooLong() {
    Word w[1];
    const bool any = words(w, 1) > 0;
    requestLen_ = 0;
    id_ = any ? idOf(w[0]) : 0;
    if (!id_) {
        input_ = Input::SkipLine;
        return;
    }
    error("toolong", "the line is too long");
    discardInput();
}

void Server::takeLine() {
    if (requestLen_ && request_[requestLen_ - 1] == '\r') requestLen_--;
    Word w[kMaxWords];
    const int n = words(w, kMaxWords);
    requestLen_ = 0;  // the words stay where they are until the next byte
    id_ = n ? idOf(w[0]) : 0;
    if (id_) takeRequest(w + 1, n - 1);
}

// n words: the command and its arguments. More than fit count as one too many.
void Server::takeRequest(const Word* w, int n) {
    const auto is = [&](const char* command, int args) { return n == args + 1 && w[0].is(command); };
    int slot;
    if (is("hello", 1)) return hello(w[1]);
    if (is("eval", 1)) {
        bodyIsSynth_ = false;
        return startBody(w[1]);
    }
    if (is("synth", 3)) {
        bodyIsSynth_ = true;
        synthArg_ = number(w[1]);
        voicesArg_ = number(w[2]);
        return startBody(w[3]);
    }
    if (!host_->liveOn()) return error("off", "Live mode is off on the Tracker");
    if (is("silence", 1)) {
        if (!patternSlot(w[1], slot)) return;
        runtime_->silence(slot);
        return ok();
    }
    if (is("mute", 2) && (w[2].is("on") || w[2].is("off"))) {
        if (!patternSlot(w[1], slot)) return;
        runtime_->mute(slot, w[2].is("on"));
        return ok();
    }
    if (is("unmute", 0)) {
        runtime_->unmuteAll();
        return ok();
    }
    if (is("hush", 0)) {
        runtime_->hush();
        return ok();
    }
    if (is("lit", 1) && (w[1].is("on") || w[1].is("off"))) {
        setLit(w[1].is("on"));
        return ok();
    }
    if (is("status", 0)) return startList(List::Status);
    if (is("list", 1)) {
        if (w[1].is("instruments")) return startList(List::Instruments);
        if (w[1].is("synths")) return startList(List::Synths);
        if (w[1].is("patches")) return startList(List::Patches);
        if (w[1].is("functions")) return startList(List::Functions);
    }
    error("unknown", "unknown command, or not its arguments");
}

void Server::hello(const Word& version) {
    const int64_t v = number(version);
    if (v < 0) return error("range", "the version isn't a number");
    if (v != info_.proto) {
        line_.start();
        line_.add("@%u err code=version proto=%d msg=\"protocol %d only\"", (unsigned)id_, info_.proto, info_.proto);
        return reply();
    }
    startSession();
    line_.start();
    line_.add("@%u ok proto=%d", (unsigned)id_, info_.proto);
    line_.text("device", info_.device, kListText);
    line_.text("firmware", info_.firmware, kListText);
    line_.add(" patterns=%d tracks=%d synths=%d voices=%d body=%d voicetotal=%d live=%s", tc::kSlots, info_.tracks, synths(),
              VoicePool::kMaxPerTarget, Runtime::kMaxBody, info_.voiceTotal, host_->liveOn() ? "on" : "off");
    reply();
}

bool Server::patternSlot(const Word& w, int& slot) {
    const int64_t n = number(w);
    if (n < 1 || n > tc::kSlots) {
        char msg[48];
        snprintf(msg, sizeof msg, "a pattern is a number from 1 to %d", tc::kSlots);
        error("range", msg);
        return false;
    }
    slot = (int)n - 1;
    return true;
}

void Server::startBody(const Word& length) {
    const int64_t n = number(length);
    if (n < 0 || n > Runtime::kMaxBody) {
        if (n < 0) error("range", "the length isn't a number");
        else error("toolong", "the text is too long");
        return discardInput();
    }
    bodyLen_ = 0;
    bodyWanted_ = (int)n;
    if (n) input_ = Input::Body;
    else takeBody();
}

void Server::takeBody() {
    input_ = Input::Request;
    if (!host_->liveOn()) return error("off", "Live mode is off on the Tracker");
    if (!bodyIsSynth_) {
        const EvalResult r = runtime_->eval(body_, bodyWanted_);
        if (!r.ok) return error(r.code, r.msg, r.pos);
        line_.start();
        line_.add("@%u ok", (unsigned)id_);
        if (r.slot >= 0) line_.add(" slot=%d hash=%08x", r.slot + 1, (unsigned)r.hash);
        else line_.add(" cps=%s", Num(r.cps).s);
        return reply();
    }
    if (!runtime_->loadsSynths()) return error("unsupported", "the project's synths play: none can be loaded");
    if (synthArg_ < 1 || synthArg_ > synths()) {
        char msg[48];
        snprintf(msg, sizeof msg, "a synth is a number from 1 to %d", synths());
        return error("range", msg);
    }
    if (voicesArg_ < 0 || voicesArg_ > VoicePool::kMaxPerTarget) {
        char msg[48];
        snprintf(msg, sizeof msg, "voices is a number up to %d", VoicePool::kMaxPerTarget);
        return error("range", msg);
    }
    const LoadResult r = runtime_->loadSynth((int)synthArg_ - 1, (int)voicesArg_, body_, bodyWanted_);
    if (r.code) return error(r.code, r.msg);
    ok();
}

// ---- replies -------------------------------------------------------------------------------------

// line_ is the last line of a reply. There is room: see ready().
void Server::reply() {
    line_.end();
    replies_.push(line_);
}

void Server::ok() {
    line_.start();
    line_.add("@%u ok", (unsigned)id_);
    reply();
}

void Server::error(const char* code, const char* msg, tc::SrcRange pos) {
    line_.start();
    line_.add("@%u err code=%s", (unsigned)id_, code);
    if (pos.start >= 0) line_.add(" pos=%d:%d", pos.start, pos.end);
    line_.text("msg", msg);
    reply();
}

void Server::startList(List list) {
    list_ = list;
    listIndex_ = 0;
    fillReplies();
}

// A list is made line by line as there is room, and holds up further requests until its `ok`.
void Server::fillReplies() {
    while (list_ != List::None && replies_.room() >= kMaxLine) {
        if (listIndex_ < listSize()) {
            line_.start();
            line_.add("@%u item", (unsigned)id_);
            if (listItem(listIndex_++)) reply();
            continue;
        }
        line_.start();
        line_.add("@%u ok", (unsigned)id_);
        if (list_ == List::Status)
            line_.add(" cps=%s load=%d now=%u play=%d cycle=%s", Num(runtime_->cps()).s, load_, (unsigned)runtime_->nowMs(),
                      runtime_->playing(), Num(cycle(*runtime_)).s);
        list_ = List::None;
        reply();
    }
}

int Server::listSize() const {
    switch (list_) {
        case List::None: break;
        case List::Instruments: return host_->instrumentCount();
        case List::Synths: return synths();
        case List::Patches: return host_->patchCount();
        case List::Functions: return tc::libCount();
        case List::Status: return tc::kSlots;
    }
    return 0;
}

bool Server::listItem(int i) {
    char name[16];
    switch (list_) {
        case List::None: return false;
        case List::Instruments: {
            const tc::InstrumentInfo info = host_->instrument(i);
            if (!info.active) return false;
            tc::sampleToken(info.name, name, sizeof name);
            line_.add(" i=%d kind=%s slices=%d", i, kindName(info.kind), info.kind == tc::InstrKind::Slice ? info.slices : 0);
            line_.text("name", name);
            return true;
        }
        case List::Synths: {
            const SynthState& s = host_->synth(i);
            if (!s.loaded) return false;
            line_.add(" slot=%d", i + 1);
            synthFields(s);
            return true;
        }
        case List::Patches: {
            const char *engine, *patch;
            int voices;
            if (!host_->patch(i, engine, patch, voices)) return false;
            tc::patchToken(patch, name, sizeof name);
            line_.text("engine", engine, kListText);
            line_.text("patch", patch, kListText);
            line_.text("name", name);
            line_.add(" voices=%d", voices < VoicePool::kMaxPerTarget ? voices : VoicePool::kMaxPerTarget);
            return true;
        }
        case List::Functions: {
            if (tc::trackerLibIssue(i)) return false;  // eval refuses it
            const tc::LibEntry& e = tc::lib(i);
            line_.text("name", e.name, kListText);
            line_.add(" kind=%s", tc::libIsOp(i) ? "op" : e.cat == tc::Cat::Control ? "ctl" : "fn");
            line_.text("sig", e.sig);
            return true;
        }
        case List::Status: {
            const SlotStatus s = runtime_->status(i);
            if (isEmpty(s)) return false;
            slotFields(i, s);
            return true;
        }
    }
    return false;
}

void Server::slotFields(int slot, const SlotStatus& s) {
    static const char* const kStates[] = {"stopped", "queued", "playing"};
    line_.add(" slot=%d state=%s hash=%08x next=%08x muted=%d", slot + 1, kStates[s.state], (unsigned)s.hash, (unsigned)s.next, s.muted);
    if (!s.err[0]) return;
    line_.text("err", s.err);
    line_.add(" errhash=%08x", (unsigned)s.errHash);
    if (s.errPos.start >= 0) line_.add(" pos=%d:%d", s.errPos.start, s.errPos.end);
}

void Server::synthFields(const SynthState& s) {
    line_.text("engine", s.engine);
    line_.text("patch", s.patch);
    line_.text("name", s.name);
    line_.add(" voices=%d", s.voices);
}

// ---- events -----------------------------------------------------------------------------------------
// One that doesn't fit is remembered in a bit, and made again from how things are once there is room;
// warnings are lost. After that, later events of the same slot wait for it, so the last one is right.

bool Server::pushEvent() {
    line_.end();
    return events_.push(line_);
}

bool Server::pushSlot(int slot, const SlotStatus& s) {
    line_.start();
    line_.add("@! slot");
    slotFields(slot, s);
    return pushEvent();
}

bool Server::pushSynth(int slot, bool loaded, const char* err) {
    line_.start();
    line_.add("@! synth slot=%d ok=%d", slot + 1, loaded);
    if (loaded) synthFields(host_->synth(slot));
    else line_.text("err", err);
    return pushEvent();
}

bool Server::pushLibrary() {
    line_.start();
    line_.add("@! library");
    return pushEvent();
}

bool Server::pushTracks() {
    line_.start();
    line_.add("@! tracks tracks=%d voicetotal=%d", info_.tracks, info_.voiceTotal);
    return pushEvent();
}

bool Server::pushTransport() {
    line_.start();
    toldCps_ = runtime_->cps();
    line_.add("@! transport play=%d cycle=%s cps=%s", playing_, Num(playing_ ? cycle(*runtime_) : 0.0f).s, Num(toldCps_).s);
    return pushEvent();
}

// Follow mode: the tempo is turned on the device, or comes from its clock input.
void Server::checkTempo(uint32_t nowMs) {
    if (!runtime_->follows() || !host_->liveOn() || missedTransport_ || nowMs - lastTempoMs_ < kTempoEveryMs) return;
    const float off = runtime_->cps() - toldCps_;
    if (off < kLeastCps && off > -kLeastCps) return;
    lastTempoMs_ = nowMs;
    if (!pushTransport()) missedTransport_ = true;
}

bool Server::pushLive() {
    line_.start();
    line_.add("@! live on=%d", liveOn_);
    return pushEvent();
}

void Server::tracksChanged(int tracks, int voiceTotal) {
    info_.tracks = tracks;
    info_.voiceTotal = voiceTotal;
    if (missedTracks_ || !pushTracks()) missedTracks_ = true;
}

void Server::libraryChanged() {
    if (missedLibrary_ || !pushLibrary()) missedLibrary_ = true;
}

void Server::transportChanged(bool playing) {
    playing_ = playing;
    if (missedTransport_ || !pushTransport()) missedTransport_ = true;
}

void Server::liveChanged(bool on) {
    liveOn_ = on;
    if (missedLive_ || !pushLive()) missedLive_ = true;
}

void Server::bye() { bye_ = true; }

void Server::slotChanged(int slot, const SlotStatus& s) {
    if ((missedSlots_ >> slot & 1) || !pushSlot(slot, s)) missedSlots_ |= 1u << slot;
}

void Server::synthChanged(int slot, bool loaded, const char* err) {
    const uint32_t bit = 1u << slot;
    if ((missedSynths_ & bit) || !pushSynth(slot, loaded, err)) {
        missedSynths_ |= bit;
        failedSynths_ = loaded ? failedSynths_ & ~bit : failedSynths_ | bit;
    }
    if (loaded && (missedSynths_ || missedLibrary_ || !pushLibrary())) missedLibrary_ = true;
}

void Server::warn(const char* code, int slot, const char* msg, int synth) {
    line_.start();
    line_.add("@! warn code=%s", code);
    if (slot >= 0) line_.add(" slot=%d", slot + 1);
    if (synth >= 0) line_.add(" synth=%d", synth + 1);
    line_.text("msg", msg);
    pushEvent();
}

void Server::fillEvents() {
    for (int i = 0; i < tc::kSlots && missedSlots_; i++)
        if ((missedSlots_ >> i & 1) && pushSlot(i, runtime_->status(i))) missedSlots_ &= ~(1u << i);
    for (int i = 0; i < VoicePool::kMaxSynths && missedSynths_; i++)
        if ((missedSynths_ >> i & 1) && pushSynth(i, !(failedSynths_ >> i & 1), "the patch didn't load")) missedSynths_ &= ~(1u << i);
    if (missedLibrary_ && !missedSynths_ && pushLibrary()) missedLibrary_ = false;
    if (missedTracks_ && pushTracks()) missedTracks_ = false;
    if (missedTransport_ && pushTransport()) missedTransport_ = false;
    if (missedLive_ && pushLive()) missedLive_ = false;
}

void Server::lit(int slot, uint32_t hash, tc::SrcRange r, uint32_t atMs, uint32_t durMs) {
    if (!lit_) return;
    if (nsteps_ == kSteps) {  // the oldest goes
        firstStep_ = (firstStep_ + 1) % kSteps;
        nsteps_--;
    }
    steps_[(firstStep_ + nsteps_++) % kSteps] = Step{slot, hash, r, atMs, durMs};
}

// One line with the steps that wait, if it is time. Only when nothing else does, so `now` is right.
void Server::pushLit() {
    const uint32_t now = runtime_->nowMs();
    if (!nsteps_ || now - lastLitMs_ < kLitEveryMs) return;
    line_.start();
    line_.add("@! lit now=%u steps=", (unsigned)now);
    bool any = false;
    while (nsteps_) {
        const Step& s = steps_[firstStep_];
        const int32_t age = (int32_t)(now - s.at);
        if (age <= (int32_t)kLitLateMs || (uint32_t)age < s.dur) {
            char text[64];
            const int n = snprintf(text, sizeof text, "%s%d:%08x:%d-%d:%u:%u", any ? "," : "", s.slot + 1, (unsigned)s.hash,
                                   s.range.start, s.range.end, (unsigned)s.at, (unsigned)s.dur);
            if (n > line_.room()) break;
            line_.add("%s", text);
            any = true;
        }
        firstStep_ = (firstStep_ + 1) % kSteps;
        nsteps_--;
    }
    if (!any) return;
    lastLitMs_ = now;
    pushEvent();
}

// ---- sending ------------------------------------------------------------------------------------------

int Server::send(uint8_t* out, int cap) {
    int n = 0;
    while (n < cap) {
        if (sending_ == Sending::None) {
            fillReplies();
            if (bye_) {
                sending_ = Sending::Bye;
                bye_ = false;
                byeSent_ = 0;
            } else if (replies_.used()) {
                sending_ = Sending::Reply;
            } else {
                fillEvents();
                if (!events_.used()) pushLit();
                if (!events_.used()) break;
                sending_ = Sending::Event;
            }
        }
        bool ended;
        if (sending_ == Sending::Bye) {
            out[n++] = (uint8_t)kBye[byeSent_++];
            ended = !kBye[byeSent_];
        } else n += sending_ == Sending::Reply ? replies_.pop(out + n, cap - n, ended) : events_.pop(out + n, cap - n, ended);
        if (ended) sending_ = Sending::None;
    }
    return n;
}

}  // namespace tl
