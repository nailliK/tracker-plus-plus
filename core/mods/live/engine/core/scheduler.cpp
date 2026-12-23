// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Scheduler, see scheduler.h and docs/tidal_scheduler.md.
#include "scheduler.h"

#include <string.h>

namespace tc {

namespace {

inline int64_t floorDiv(int64_t a, int64_t b) {  // b > 0
    int64_t q = a / b;
    return (a % b != 0 && a < 0) ? q - 1 : q;
}

inline void fence() { __atomic_thread_fence(__ATOMIC_SEQ_CST); }

// Smallest multiple of w = 1/2^j that is > c.
Q gridAfter(Q c, Q w) {
    int64_t m = qfloor(c / w);
    return qint(m + 1) * w;
}

Q launchTime(Launch l, uint32_t k, Q now) {
    switch (l) {
        case Launch::JumpMod: {
            Q kq = qint(k ? k : 1);
            return qint(qfloor(now / kq) + 1) * kq;
        }
        case Launch::JumpIn: {
            int64_t c = qfloor(now);
            if (!(qint(c) == now)) c++;
            return qint(c + k);
        }
        default: return qint(qfloor(now) + 1);
    }
}

inline bool isOnset(const Event& e) { return e.hasWhole && e.whole.s == e.part.s; }

// The error of a window that can't be queried or queued: `err` as the query
// left it, or too many events; somewhere in `expr` if it has no node.
void windowError(Error& err, uint16_t expr) {
    err.set(-1, "too many events in one window");  // keeps an error already set
    if (!err.node) err.node = expr;
}

// Keep cps denominators small so samples-per-cycle stays exact in 64 bits.
Q tameCps(Q c) {
    if (c.d <= 65536) return qnorm(c);
    int64_t n = ((int64_t)c.n * 65536 + c.d / 2) / c.d;
    return qmake(n > 0 ? n : 1, 65536);
}

}  // namespace

void Scheduler::init(Program* live, Event* buf, int cap, Mapper* mapper, Entry* storage, Hooks hooks) {
    live_ = live;
    buf_ = buf;
    bufCap_ = cap;
    mapper_ = mapper;
    hooks_ = hooks;
    cap_ = 4;  // upstream's (Tracker Cycles)
    players_ = 0;
    muted_ = 0;
    idleValid_ = false;
    idleUntil_ = 0;
    tmp_ = storage + kSlots * kRingSize;
    hasPrev_ = false;
    pendingCps_ = false;
    nextCps_ = Q{0, 1};
    memset(&stats_, 0, sizeof stats_);
    for (int i = 0; i < kSlots; i++) {
        Slot& s = slot_[i];
        s.expr = s.next = 0;
        s.version = s.nextVersion = 0;
        s.fallback = 0;
        s.fallbackVersion = s.errVersion = 0;
        s.playedOk = s.heard = s.silenced = false;
        s.pending = false;
        s.at = s.h = s.trig = s.fallbackTrig = Q{0, 1};
        s.failed = false;
        s.err = Error();
        ring_[i].e = storage + i * kRingSize;
        ring_[i].head = 0;
        ring_[i].tail = 0;
    }
    memset(off_, 0, sizeof off_);
    memset(nOff_, 0, sizeof nOff_);
    memset(capTail_, 0, sizeof capTail_);
    litSrc_ = nullptr;
    litRing_ = nullptr;
    litHead_ = 0;
    litTail_ = 0;
    block_ = 0;
    follow_ = false;
    frac_ = stepPerBpm_ = 0;
    bar_ = 0;
    tick_ = kStopped;
    followCps_ = 0.5f;  // 120 bpm
    startTick_ = 0;
    host_ = 0;
    endTick_ = 0;
    epoch_ = 0;
    ready_ = 0;
    hushReq_ = 0;
    hushSeen_ = 0;
    rr_ = 0;
    setSampleRate(750000, 17);
}

void Scheduler::resetStats() { memset(&stats_, 0, sizeof stats_); }

void Scheduler::setSampleRate(int64_t num, int64_t den) {
    fsNum_ = num;
    fsDen_ = den;
    idleValid_ = false;
    float fs = (float)num / (float)den;
    lookahead_ = (uint32_t)(fs * kLookaheadS);
    lateBlocks_ = (uint32_t)(fs * kLateS / kBlockSamples + 0.5f);
    cur_ = makeAnchor(Q{0, 1}, 0, 0.0f, Q{23, 40});  // Tidal 1.10's default 0.575
    hasPrev_ = false;
}

// One cycle is kTicksPerCycle "samples", for good: the tempo is only in the lengths of time below.
void Scheduler::setFollow() {
    stepPerBpm_ = (float)kTicksPerCycle * kBlockSamples / 240.0f * (float)fsDen_ / (float)fsNum_;
    follow_ = true;
    fsNum_ = kTicksPerCycle;
    fsDen_ = 1;
    cur_ = makeAnchor(Q{0, 1}, 0, 0.0f, Q{1, 1});
    idleValid_ = false;
}

uint32_t Scheduler::lookahead() const {
    return follow_ ? (uint32_t)(kLookaheadS * unitsPerSecond()) : lookahead_;
}
int64_t Scheduler::lateLimit() const {
    return follow_ ? (int64_t)(kLateS * unitsPerSecond()) : (int64_t)lateBlocks_ * kBlockSamples;
}
int64_t Scheduler::entryTime(const Entry& e) const {
    if (!follow_) return (int64_t)e.block * kBlockSamples + e.offset;
    const int64_t now = this->now();  // the entry is the low 32 bits of a tick near now
    return now + (int32_t)(e.block - (uint32_t)now);
}

bool Scheduler::queued(int i, uint8_t version) const {
    const Ring& r = ring_[i];
    for (uint32_t h = r.head; h != r.tail; h++)
        if (r.e[h & (kRingSize - 1)].pad[0] == version) return true;
    return false;
}

// Follow mode: Stop, or the song is elsewhere. What was queued is for the old
// position; every pattern starts again with the cycle at startTick_.
void Scheduler::restart() {
    const uint32_t epoch = epoch_;
    fence();
    const int64_t start = readWhole(startTick_), end = readWhole(endTick_);
    const Q at = qint(start / kTicksPerCycle);
    for (int i = 0; i < kSlots; i++) {
        truncate(i, INT64_MIN);
        Slot& s = slot_[i];
        s.heard = s.heard || sampleAt(s.trig) < end;
        if (!s.heard) s.playedOk = false;  // it was queued only
        s.h = s.trig = s.fallbackTrig = at;
        if (s.pending) s.at = at;
    }
    mapper_->restarted(start);
    idleValid_ = false;
    fence();  // empty rings before they count as the new epoch's
    ready_ = epoch;
}

Scheduler::Anchor Scheduler::makeAnchor(Q c0, int64_t s0, float s0f, Q cps) const {
    Anchor a;
    a.c0 = c0;
    a.s0 = s0;
    a.s0f = s0f;
    a.cps = cps;
    a.num = fsNum_ * cps.d;
    a.den = fsDen_ * cps.n;
    return a;
}

const Scheduler::Anchor& Scheduler::anchorFor(Q cycle) const {
    return hasPrev_ && cycle < cur_.c0 ? prev_ : cur_;
}

int64_t Scheduler::sampleAtAnchor(const Anchor& a, Q cycle, float* frac) const {
    Q d = cycle - a.c0;
    int64_t k = qfloor(d);
    Q f = d - qint(k);
    // integer cycles exactly, the fraction of a cycle in float
    int64_t kn = k * a.num;
    int64_t whole = floorDiv(kn, a.den);
    int64_t rem = kn - whole * a.den;
    float x = a.s0f + (float)rem / (float)a.den + ((float)f.n / (float)f.d) * ((float)a.num / (float)a.den);
    int64_t ix = (int64_t)x;
    if ((float)ix > x) ix--;
    if (frac) *frac = x - (float)ix;
    return a.s0 + whole + ix;
}

int64_t Scheduler::sampleAt(Q cycle) const { return sampleAtAnchor(anchorFor(cycle), cycle, nullptr); }

Q Scheduler::cycleAt(int64_t sample) const {
    const Anchor& a = hasPrev_ && sample < cur_.s0 ? prev_ : cur_;
    int64_t ds = (sample - a.s0) * a.den;
    int64_t k = floorDiv(ds, a.num);
    int64_t rem = ds - k * a.num;
    int64_t g = (int64_t)((float)rem / (float)a.num * kNowGrid);
    if (g >= kNowGrid) g = kNowGrid - 1;
    return a.c0 + qint(k) + qmake(g, kNowGrid);
}

Q Scheduler::window() const {
    // largest 1/2^j cycle that lasts <= 125 ms
    const Anchor& a = cur_;
    float maxCycles = 0.125f * (follow_ ? followCps_ : (float)a.cps.n / (float)a.cps.d);
    int32_t den = 1;
    while ((float)1 / (float)den > maxCycles && den < 1024) den *= 2;
    return Q{1, den};
}

Q Scheduler::nowCycle() const { return cycleAt(now()); }

// ---- main loop ---------------------------------------------------------------

void Scheduler::truncate(int slot, int64_t fromSample) {
    Ring& r = ring_[slot];
    if (hooks_.lock) hooks_.lock();
    uint32_t t = r.tail;
    while (t != r.head) {
        const Entry& e = r.e[(t - 1) & (kRingSize - 1)];
        if (entryTime(e) < fromSample) break;
        t--;
    }
    r.tail = t;
    if ((int32_t)(capTail_[slot] - t) > 0) capTail_[slot] = t;
    if (hooks_.unlock) hooks_.unlock();
}

void Scheduler::freeRoot(uint16_t& root) {
    live_->freeTree(root);
    root = 0;
}

void Scheduler::switchTo(int i, uint16_t root, uint8_t version, Q at) {
    idleValid_ = false;
    Slot& s = slot_[i];
    freeRoot(s.next);
    if (!root) {  // silence: nothing from before it comes back
        freeRoot(s.fallback);
        s.silenced = true;
    }
    if (!s.expr && !s.pending) s.h = at;  // idle slot: starts at `at`
    if (s.h > at) {
        truncate(i, sampleAt(at));
        s.h = at;
        if (at <= s.trig && !s.heard) s.playedOk = false;  // `expr` was queued, but none of it is left
    }
    s.next = root;
    s.nextVersion = version;
    s.pending = true;
    s.at = at;
    s.failed = false;
}

// The pending switch takes effect. The outgoing pattern is kept to go back to
// if it played; else what it would have gone back to stays.
void Scheduler::startNext(int i) {
    Slot& s = slot_[i];
    if (s.playedOk && !s.silenced) {
        freeRoot(s.fallback);
        s.fallback = s.expr;
        s.fallbackVersion = s.version;
        s.fallbackTrig = s.trig;
    } else {
        freeRoot(s.expr);
    }
    s.expr = s.next;
    s.version = s.nextVersion;
    s.next = 0;
    s.pending = false;
    s.trig = s.at;
    s.playedOk = s.heard = s.silenced = false;
}

// A copy of a tree of `edit` in the live program. If it doesn't fit, names
// no pattern uses any more make room. 0 if it still doesn't.
uint16_t Scheduler::copyBlock(const Program& edit, uint16_t root) {
    const uint16_t copy = live_->copyTree(edit, root);
    if (copy) return copy;
    uint16_t roots[3 * kSlots];
    int n = 0;
    for (const Slot& s : slot_) {
        roots[n++] = s.expr;
        roots[n++] = s.next;
        roots[n++] = s.fallback;
    }
    live_->reclaimStrings(roots, n);
    return live_->copyTree(edit, root);
}

bool Scheduler::evaluate(const Program& edit, int i, Error& err, uint16_t* liveRoot, uint8_t version) {
    uint16_t b = edit.block[i];
    uint16_t root = b ? edit.at(b).first : 0;
    Launch l = b ? blockLaunch(edit.at(b)) : Launch::Now;
    uint32_t k = b ? edit.at(b).b : 0;
    uint16_t copy = 0;
    if (root) {
        copy = copyBlock(edit, root);
        if (!copy) {
            err.set(-1, "live program full (too many nodes or strings)");
            return false;
        }
    }
    if (liveRoot) *liveRoot = copy;
    if (epoch_ != ready_) restart();  // a Stop since the last update(): the slot as it is now
    switchTo(i, copy, version, launchTime(l, k, nowCycle()));
    return true;
}

SlotVersions Scheduler::versions(int i) const {
    const Slot& s = slot_[i];
    return SlotVersions{s.expr != 0, s.next != 0, s.expr ? s.version : (uint8_t)0, s.next ? s.nextVersion : (uint8_t)0};
}

bool Scheduler::usesVersion(int i, uint8_t v) const {
    const Slot& s = slot_[i];
    return (s.expr && s.version == v) || (s.next && s.nextVersion == v) || (s.fallback && s.fallbackVersion == v);
}

void Scheduler::silence(int i) {
    if (epoch_ != ready_) restart();
    switchTo(i, 0, 0, launchTime(Launch::Now, 0, nowCycle()));
}

void Scheduler::clearSlot(int i, Q now) {
    Slot& s = slot_[i];
    truncate(i, INT64_MIN);  // all of it: what is due already may be waiting for the start cap
    freeRoot(s.expr);
    freeRoot(s.next);
    freeRoot(s.fallback);
    s.pending = s.playedOk = s.heard = s.silenced = false;
    s.h = now;
}

void Scheduler::stop(int i) {
    idleValid_ = false;
    clearSlot(i, nowCycle());
    if (hooks_.lock) hooks_.lock();
    memset(off_[i], 0, sizeof off_[i]);
    nOff_[i] = 0;
    if (hooks_.unlock) hooks_.unlock();
}

void Scheduler::hush() {
    idleValid_ = false;
    const Q nowC = nowCycle();
    for (int i = 0; i < kSlots; i++) clearSlot(i, nowC);
    hushReq_ = hushReq_ + 1;
}

void Scheduler::setCps(Q c) {
    if (c.n <= 0 || c.d <= 0) return;
    idleValid_ = false;
    c = tameCps(c);
    if (hasPrev_) {  // one change at a time: apply after the pending one
        pendingCps_ = true;
        nextCps_ = c;
        return;
    }
    // Switch at the first window boundary after everything already queued,
    // so nothing in the rings has to be re-timed.
    Q t = nowCycle();
    for (int i = 0; i < kSlots; i++)
        if ((slot_[i].expr || slot_[i].pending) && slot_[i].h > t) t = slot_[i].h;
    t = gridAfter(t, window());
    float f;
    int64_t s = sampleAtAnchor(cur_, t, &f);
    prev_ = cur_;
    cur_ = makeAnchor(t, s, f, c);
    hasPrev_ = true;
}

void Scheduler::retireAnchor() {
    if (!hasPrev_ || (int64_t)block_ * kBlockSamples < cur_.s0) return;
    hasPrev_ = false;
    if (pendingCps_) {
        pendingCps_ = false;
        setCps(nextCps_);
    }
}

// After update() queued every slot up to the lookahead: the first block at
// which one needs a query again (its horizon - lookahead; cycleAt() rounds
// down, so update() might still find nothing then, never miss work), or a
// cps anchor retires.
void Scheduler::setIdle() {
    if (follow_) {  // the tempo can change: keep the horizon, not a time
        int64_t until = INT32_MAX;
        for (const Slot& s : slot_)
            if ((s.expr || s.pending) && sampleAt(s.h) < until) until = sampleAt(s.h);
        idleUntil_ = (uint32_t)until;
        idleValid_ = true;
        return;
    }
    const int64_t now = (int64_t)block_ * kBlockSamples;
    int64_t until = now + (int64_t)lookahead_ + (int64_t)kBlockSamples * 4096;  // re-check now and then
    for (int i = 0; i < kSlots; i++) {
        const Slot& s = slot_[i];
        if (!s.expr && !s.pending) continue;
        int64_t need = sampleAt(s.h) - (int64_t)lookahead_;
        if (need < until) until = need;
    }
    if (hasPrev_ && cur_.s0 < until) until = cur_.s0;
    if (until <= now) return;
    idleUntil_ = (uint32_t)(until / kBlockSamples);
    idleValid_ = true;
}

// `expr` can't play on: the fallback takes its place, as it was (it worked, so
// it may become a fallback again at the next switch). Without one the slot stops.
void Scheduler::fail(int i, const Error& err) {
    Slot& s = slot_[i];
    s.err = err;
    s.errVersion = s.version;
    s.failed = true;
    freeRoot(s.expr);
    s.expr = s.fallback;
    s.version = s.fallbackVersion;
    s.trig = s.fallbackTrig;
    s.playedOk = s.heard = s.expr != 0;
    s.fallback = 0;
}

// Query into buf_, with the cycle `expr` took effect at.
int Scheduler::query(const Program& p, uint16_t expr, Q trig, Arc arc, Error& err) {
    setQueryTrigger(trig);
    if (hooks_.clockUs) setQueryDeadline(hooks_.clockUs, hooks_.clockUs() + kLookaheadUs);
    const int n = queryPattern(p, expr, arc, buf_, bufCap_, err);
    setQueryDeadline(nullptr, 0);
    setQueryTrigger(Q{0, 1});
    return n;
}

// A window with too much in it: try [s, e) at half the length. False if it is
// as short as they get.
bool Scheduler::halveWindow(Q s, Q& e) const {
    const Q half = (e - s) / qint(2);
    if (half < window() / qint(64)) return false;
    e = s + half;
    return true;
}

// Query [s, e) of slot i into its ring. False: the ring has no room yet
// (try later) or the pattern failed (`expr` is then another one, or 0).
bool Scheduler::queryWindow(int i, Q s, Q e) {
    Slot& sl = slot_[i];
    Ring& r = ring_[i];
    int keyNudge = controlKey("nudge");
    float fs = unitsPerSecond();
    for (;;) {
        Error err;
        stats_.queries++;
        mapper_->begin(i, sl.version);
        const uint32_t started = hooks_.clockUs ? hooks_.clockUs() : 0;
        int n = query(*live_, sl.expr, sl.trig, Arc{s, e}, err);
        bool tooMany = n < 0;
        // out of time: a shorter window would get its time again, and its notes would only be later
        const bool late = n < 0 && hooks_.clockUs && hooks_.clockUs() - started >= kLookaheadUs;
        int cnt = 0;
        const Anchor& a = anchorFor(s);
        float spc = (float)a.num / (float)a.den;
        for (int j = 0; j < n && !tooMany; j++) {
            const Event& ev = buf_[j];
            if (!isOnset(ev)) continue;
            if (cnt == kRingSize) {
                tooMany = true;
                break;
            }
            float frac;
            int64_t smp = sampleAtAnchor(a, ev.whole.s, &frac);
            if (ev.isMap)
                for (int c = 0; c < ev.nctl; c++)
                    if (ev.ctl[c].key == keyNudge) {
                        float sh = frac + ev.ctl[c].f * fs;
                        int64_t ish = (int64_t)sh;
                        if ((float)ish > sh) ish--;
                        smp += ish;
                    }
            Q len = ev.whole.e - ev.whole.s;
            Entry& out = tmp_[cnt];
            memset(&out, 0, sizeof out);
            if (!mapper_->map(*live_, i, ev, spc, (float)len.n / (float)len.d * spc, out)) continue;
            out.block = (uint32_t)(follow_ ? smp : smp / kBlockSamples);
            const float units = (float)len.n / (float)len.d * spc / (follow_ ? 1.0f : (float)kBlockSamples);
            const uint32_t whole = units < 65535.0f ? (uint32_t)units : 65535;
            out.whole = (uint16_t)(whole + (whole < 65535 && (float)whole < units));  // rounded up
            out.offset = (uint8_t)(follow_ ? 0 : smp % kBlockSamples);
            if (litSrc_) {  // its source steps, by its index before the sort (pad[0])
                uint16_t* row = litSrc_ + (kSlots * kRingSize + cnt) * kLitSrc;
                out.pad[0] = (uint8_t)cnt;
                for (int k = 0; k < kLitSrc; k++) row[k] = 0;
#if TC_EVENT_SRC
                for (int k = 0; k < ev.nsrc && k < kLitSrc; k++) row[k] = ev.src[k];
#endif
            }
            // stable insertion sort by time (pattern order for ties)
            int p = cnt++;
            Entry tmp = out;
            while (p > 0 && (tmp_[p - 1].block > tmp.block ||
                             (tmp_[p - 1].block == tmp.block && tmp_[p - 1].offset > tmp.offset))) {
                tmp_[p] = tmp_[p - 1];
                p--;
            }
            tmp_[p] = tmp;
        }
        if (tooMany || (uint32_t)cnt > r.space()) {
            if (tooMany || cnt > kRingSize / 2) {
                if (!late && halveWindow(s, e)) {
                    stats_.splits++;
                    continue;
                }
                windowError(err, sl.expr);
                fail(i, err);
                return false;
            }
            return false;  // wait for the interrupt to drain the ring
        }
        cnt = mapper_->commit(i, tmp_, cnt);
        uint32_t t = r.tail;
        for (int j = 0; j < cnt; j++) {
            Entry& q = r.e[(t + j) & (kRingSize - 1)];
            q = tmp_[j];
            q.pad[0] = sl.version;  // tmp_ keeps the sort index for the lit steps below
        }
        if (litSrc_)
            for (int j = 0; j < cnt; j++) {
                const uint16_t* from = litSrc_ + (kSlots * kRingSize + tmp_[j].pad[0]) * kLitSrc;
                uint16_t* to = litSrc_ + (i * kRingSize + ((t + j) & (kRingSize - 1))) * kLitSrc;
                for (int k = 0; k < kLitSrc; k++) to[k] = from[k];
            }
        fence();  // entries before the new tail
        r.tail = t + cnt;
        sl.h = e;
        sl.playedOk = true;
        return true;
    }
}

int Scheduler::takeLit(LitRecord* out, int cap) {
    if (!litRing_) return 0;
    const uint32_t t = litTail_;
    fence();  // records before the tail
    uint32_t h = litHead_;
    if (t - h > (uint32_t)kLitRing) h = t - kLitRing;  // overrun: the oldest are gone
    int n = 0;
    while (h != t && n < cap) out[n++] = litRing_[h++ & (kLitRing - 1)];
    // the interrupt may have overwritten what was read meanwhile: keep only
    // records it can't have reached (at most kLitRing behind its tail)
    const uint32_t t2 = litTail_;
    if (t2 - (h - (uint32_t)n) > (uint32_t)kLitRing) {
        const int lost = (int)(t2 - (h - (uint32_t)n) - kLitRing);
        if (lost >= n) n = 0;
        else {
            for (int k = 0; k + lost < n; k++) out[k] = out[k + lost];
            n -= lost;
        }
    }
    litHead_ = h;
    return n;
}

int Scheduler::update(uint32_t (*clockUs)(), uint32_t budgetUs) {
    if (epoch_ != ready_) restart();
    if (idleValid_ && (follow_ ? now() + (int64_t)lookahead() <= (int64_t)idleUntil_ : (int32_t)(block_ - idleUntil_) < 0)) {
        stats_.idleUpdates++;
        return 0;
    }
    idleValid_ = false;
    retireAnchor();
    const int64_t now = this->now();
    Q nowC = cycleAt(now);
    Q target = cycleAt(now + lookahead());
    uint32_t t0 = clockUs ? clockUs() : 0;
    uint32_t waiting = 0;  // slots whose ring is full this round
    int queries = 0;
    for (;;) {
        if (clockUs && clockUs() - t0 >= budgetUs) break;
        int i = -1;
        for (int j = 0; j < kSlots; j++) {
            const Slot& s = slot_[j];
            if ((!s.expr && !s.pending) || (waiting >> j & 1) || !(s.h < target)) continue;
            if (i < 0 || s.h < slot_[i].h) i = j;
        }
        if (i < 0) {
            if (!waiting) setIdle();  // all queued: nothing to do for a while
            break;
        }
        Slot& s = slot_[i];
        // stalled (e.g. project load): skip what can no longer play in time
        if (sampleAt(s.h) + lateLimit() < now) {
            s.h = nowC;
            stats_.skips++;
        }
        if (s.pending && !(s.h < s.at)) {
            startNext(i);
            if (s.h > s.at) truncate(i, sampleAt(s.at));  // after a skip
        }
        if (!s.expr) {  // silent until the switch (or for good)
            if (s.pending) s.h = s.at;
            continue;
        }
        Q w = window();
        Q e = gridAfter(s.h, w);
        if (s.pending && s.at < e) e = s.at;
        if (hasPrev_ && s.h < cur_.c0 && cur_.c0 < e) e = cur_.c0;
        const uint32_t q0 = clockUs ? clockUs() : 0;
        const uint16_t expr = s.expr;
        const bool queued = queryWindow(i, s.h, e);
        if (!queued && s.expr == expr) waiting |= 1u << i;  // else it failed: go on with the fallback
        if (clockUs) {
            const uint32_t us = clockUs() - q0;
            stats_.slotUs[i] += us;
            if (us > stats_.slotUsMax[i]) stats_.slotUsMax[i] = us;
        }
        if (queued) stats_.slotWindows[i]++;
        queries++;
    }
    return queries;
}

// ---- interrupt ---------------------------------------------------------------

void Scheduler::tick(Voice& v) {
    play(v, Now{block_, 0, 0, 0, 0});
    block_ = block_ + 1;
}

void Scheduler::tickFollow(Voice& v, const Transport& t) {
    if (t.bpm > 1.0f) followCps_ = t.bpm / 240.0f;
    const float step = followCps_ * 240.0f * stepPerBpm_;
    float span = step;
    const bool was = tick_ != kStopped;
    int64_t start = -1;  // of a new epoch, if there is one
    if (!t.playing) {
        if (was) {
            start = 0;
            endTick_ = tick_;
        }
        tick_ = kStopped;
    } else {
        const bool jump = was && (t.ticks < host_ || t.ticks - tick_ > kTicksPerCycle);  // it steps back at a Play only
        // the bar's first tick, divided out only when the host has left the bar (a 64-bit division is a call)
        int64_t bar = bar_;
        if (!was || t.ticks < bar || t.ticks - bar >= kTicksPerCycle) {
            bar = t.ticks / kTicksPerCycle * kTicksPerCycle;
            if (bar > t.ticks) bar -= kTicksPerCycle;
        }
        if (jump || (!was && t.ticks >= kTicksPerCycle)) start = t.ticks < 0 ? 0 : t.ticks - t.ticks % kTicksPerCycle;
        if (jump) endTick_ = tick_;
        // up to the first bar line the host's swing can start anywhere: go by it in every block
        if (!was || jump || (t.pulse <= 0 && (t.ticks < 0 || bar != bar_))) {
            tick_ = t.ticks;
            frac_ = 0;
        } else if (t.pulse > 0 && t.ticks != host_) {  // a pulse: what lies before it is due in this block too
            const float behind = (float)(int32_t)(t.ticks - tick_) - frac_;
            if (behind > 0) span += behind;
        }
        if (t.pulse > 0) {
            const float most = (float)(int32_t)(t.ticks - tick_ + t.pulse) - frac_;  // what the next pulse brings waits for it
            if (span > most) span = most > 0 ? most : 0;
        }
        bar_ = bar;
        host_ = t.ticks;
    }
    if (start >= 0) {
        startTick_ = start;
        fence();  // where before the main loop can see that
        epoch_ = epoch_ + 1;
        if (was) {
            memset(off_, 0, sizeof off_);
            memset(nOff_, 0, sizeof nOff_);
            v.allOff();
        }
    }
    play(v, Now{block_, tick_, frac_, step, span});
    if (t.playing) {
        const float to = frac_ + span;
        const int32_t whole = (int32_t)to;
        tick_ = tick_ + whole;
        frac_ = to - (float)whole;
    }
    block_ = block_ + 1;
}

// Blocks since an entry was due: 0 = in this one, below 0 = not yet.
int32_t Scheduler::lateBy(const Now& n, uint32_t at) const {
    if (!follow_) return (int32_t)(n.block - at);
    const float ahead = (float)(int32_t)(at - (uint32_t)n.tick) - n.frac;
    if (ahead >= n.span) return -1;
    return ahead >= 0 ? 0 : 1 + (int32_t)(-ahead / n.step);
}

// Follow mode: the sample of the block a tick is at, 0 for one before it.
uint8_t Scheduler::offsetIn(const Now& n, uint32_t tick) {
    const float ahead = (float)(int32_t)(tick - (uint32_t)n.tick) - n.frac;
    const int at = ahead > 0 ? (int)(ahead * kBlockSamples / n.span) : 0;
    return (uint8_t)(at < kBlockSamples ? at : kBlockSamples - 1);
}

void Scheduler::play(Voice& v, const Now& n) {
    if (hushReq_ != hushSeen_) {
        hushSeen_ = hushReq_;
        memset(off_, 0, sizeof off_);
        memset(nOff_, 0, sizeof nOff_);
        v.allOff();
    }
    if (follow_ && (n.tick == kStopped || epoch_ != ready_)) return;  // what is queued isn't for now
    for (int i = 0; i < kSlots; i++) {
        if (!nOff_[i]) continue;
        for (Off& o : off_[i])
            if (o.active && lateBy(n, o.block) >= 0) {
                o.active = false;
                nOff_[i]--;
                v.noteOff(i, o.chan, o.note, follow_ ? offsetIn(n, o.block) : o.offset, o.tag);
            }
    }
    int starts = 0;
    for (int k = 0; k < kSlots; k++) {
        const int i = (rr_ + k) % kSlots;
        Ring& r = ring_[i];
        uint32_t h = r.head;
        const uint32_t t = r.tail;
        if (h == t) continue;
        fence();  // read the entries after seeing the tail
        while (h != t) {
            const Entry& e = r.e[h & (kRingSize - 1)];
            int32_t late = lateBy(n, e.block);
            if (late < 0) break;
            const bool sample = e.kind != EntryKind::Synth;
            const bool waited = !sample && (int32_t)(capTail_[i] - h) > 0;  // behind capped samples
            if ((uint32_t)late > lateBlocks_ && !waited) {
                stats_.dropped++;
                h++;
                continue;
            }
            // a later start due now that keeps fewer than k others ringing
            // (its own `voices`, at most players_) would cut this one anyway:
            // the k-th sample after it cuts it if k >= that start's voices
            if (sample && players_ > 0) {
                bool cut = false;
                int k = 1;
                for (uint32_t at = h + 1; at != t && k <= players_ && !cut; at++) {
                    const Entry& later = r.e[at & (kRingSize - 1)];
                    if (lateBy(n, later.block) < 0) break;
                    if (later.kind != EntryKind::Note) continue;
                    const int v = later.voices && later.voices < players_ ? later.voices : players_;
                    cut = k++ >= v;
                }
                if (cut) {
                    stats_.superseded++;
                    h++;
                    continue;
                }
            }
            if (muted_ & (1u << i)) {  // muted: consumed on time, not played
                stats_.muted++;
                h++;
                continue;
            }
            if (sample && cap_ > 0 && starts >= cap_) {
                stats_.capped++;
                capTail_[i] = t;
                break;
            }
            Off* offs = off_[i];
            if (sample && players_ <= 1 && nOff_[i])  // one sample per slot: a new one cuts the old one
                for (int j = kMaxPendingOffs; j < kMaxPendingOffs + kMaxSampleOffs; j++)
                    if (offs[j].active) {
                        offs[j].active = false;
                        nOff_[i]--;
                    }
            uint32_t durSamples = e.dur, wholeSamples = (uint32_t)e.whole * kBlockSamples;
            uint16_t tag;
            if (follow_) {  // a copy with this block's time
                Entry now = e;
                now.block = n.block;
                now.offset = offsetIn(n, e.block);
                if (e.dur) now.dur = 1 + (uint32_t)((float)e.dur * kBlockSamples / n.step);
                durSamples = now.dur;
                wholeSamples = 1 + (uint32_t)((float)e.whole * kBlockSamples / n.step);
                tag = v.noteOn(i, now, (uint32_t)late);
            } else {
                tag = v.noteOn(i, e, (uint32_t)late);
            }
            if (sample) starts++;
            if (litRing_) {  // the steps it came from, for the editor
                const uint16_t* src = litSrc_ + (i * kRingSize + (h & (kRingSize - 1))) * kLitSrc;
                if (src[0]) {
                    LitRecord& l = litRing_[litTail_ & (kLitRing - 1)];
                    l.block = follow_ ? n.block : e.block;
                    const uint32_t lit = durSamples ? durSamples : wholeSamples;
                    const uint32_t blocks = lit / kBlockSamples + (lit % kBlockSamples != 0);
                    l.durBlocks = (uint16_t)(blocks < 65535 ? blocks : 65535);
                    l.version = e.pad[0];
                    int n = 0;
                    for (; n < kLitSrc && src[n]; n++) l.src[n] = src[n];
                    l.slotAndCount = (uint8_t)(i << 4 | n);
                    for (; n < kLitSrc; n++) l.src[n] = 0;
                    fence();
                    litTail_ = litTail_ + 1;
                }
            }
            if (e.dur) {
                const uint64_t at = (uint64_t)e.block * kBlockSamples + e.offset + e.dur;
                Off* slotFor = nullptr;
                if (sample) {
                    // kept in the order they started: close the gaps, go last.
                    // All places taken = kMaxSampleOffs others not ended yet,
                    // and this start keeps at most players_ - 1, the newest:
                    // the first one's player is taken, so its place can go
                    Off* s = &offs[kMaxPendingOffs];
                    int n = 0;
                    for (int j = 0; j < kMaxSampleOffs; j++)
                        if (s[j].active) {
                            if (n != j) s[n] = s[j], s[j].active = false;
                            n++;
                        }
                    if (n == kMaxSampleOffs) {
                        v.noteOff(i, s[0].chan, s[0].note, 0, s[0].tag);
                        nOff_[i]--;
                        for (n = 0; n < kMaxSampleOffs - 1; n++) s[n] = s[n + 1];
                        s[n].active = false;
                    }
                    slotFor = &s[n];
                } else {
                    slotFor = &offs[0];  // a free place, or the one due first
                    for (int j = 1; j < kMaxPendingOffs && slotFor->active; j++)
                        if (!offs[j].active || (int32_t)(offs[j].block - slotFor->block) < 0) slotFor = &offs[j];
                }
                if (slotFor->active) {  // full: release that note now
                    v.noteOff(i, slotFor->chan, slotFor->note, 0, slotFor->tag);
                } else {
                    nOff_[i]++;
                }
                slotFor->block = follow_ ? e.block + e.dur : (uint32_t)(at / kBlockSamples);
                slotFor->offset = (uint8_t)(at % kBlockSamples);
                slotFor->note = e.note;
                slotFor->chan = e.chan;
                slotFor->tag = tag;
                slotFor->active = true;
            }
            h++;
        }
        fence();  // done with the entries before publishing the head
        r.head = h;
    }
    rr_ = (uint8_t)((rr_ + 1) % kSlots);
}

}  // namespace tc
