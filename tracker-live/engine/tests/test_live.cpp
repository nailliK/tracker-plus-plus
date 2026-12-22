// SPDX-License-Identifier: GPL-3.0-or-later
// tracker-live additions to the engine: source ranges, lit records, trial runs, the fallback to the
// last working pattern, string reuse, and synths in every pattern.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "check.h"
#include "golden.h"
#include "library.h"
#include "mapping.h"
#include "parse.h"
#include "render.h"
#include "scheduler.h"

using namespace tc;

namespace {

int *gPassP, *gFailP;

#define LEXPECT(cond, ...)                          \
    do {                                            \
        if (cond) {                                 \
            (*gPassP)++;                            \
        } else {                                    \
            (*gFailP)++;                            \
            printf("FAIL %s:%d: ", __FILE__, __LINE__); \
            printf(__VA_ARGS__);                    \
            printf("\n");                           \
        }                                           \
    } while (0)

Program gEdit, gLive;
SrcRange gRanges[kMaxNodes], gLiveRanges[kMaxNodes];

// ---- ranges -------------------------------------------------------------------

std::string textOf(const Program& p, uint16_t n, const std::string& text) {
    const SrcRange r = p.range(n);
    if (r.start < 0 || r.end <= r.start || r.end > (int)text.size()) return "<bad range>";
    return text.substr((size_t)r.start, (size_t)(r.end - r.start));
}

// "Kind[text] Kind[text] ..." of a subtree in preorder; `inBounds` is cleared when a node's range
// isn't 0 <= start < end <= len, or isn't inside its parent's.
void dump(const Program& p, uint16_t n, const std::string& text, SrcRange outer, std::string& out, bool& inBounds) {
    const SrcRange r = p.range(n);
    if (!(outer.start <= r.start && r.start < r.end && r.end <= outer.end)) inBounds = false;
    out += (out.empty() ? "" : " ") + std::string(kindName(p.at(n).kind)) + "[" + textOf(p, n, text) + "]";
    for (uint16_t c = p.at(n).first; c; c = p.at(c).next) dump(p, c, text, r, out, inBounds);
}

bool parse(const std::string& text) {
    gEdit.setRanges(gRanges);
    Error e;
    const bool ok = parseFile(gEdit, text.c_str(), (int)text.size(), e);
    LEXPECT(ok, "parse %s: %s", text.c_str(), e.msg);
    return ok;
}

uint16_t findNode(const Program& p, uint16_t n, Kind k, const char* name) {
    const Node& x = p.at(n);
    if (x.kind == k) {
        if (k == Kind::Fn && !strcmp(lib((int)x.a).name, name)) return n;
        if (k == Kind::MWord && !strcmp(p.str((int)x.a), name)) return n;
        if (k == Kind::MNum && nodeRational(x).num == atoi(name)) return n;
    }
    for (uint16_t c = x.first; c; c = p.at(c).next)
        if (uint16_t f = findNode(p, c, k, name)) return f;
    return 0;
}

void testNamedNodes() {
    const std::string t = "d1 $ n \"<0 3 7>\" # s \"pad*2\" # gain 0.5";
    if (!parse(t)) return;
    const uint16_t b = gEdit.block[0];
    const struct {
        Kind kind;
        const char* name;
    } want[] = {{Kind::MWord, "pad"}, {Kind::MNum, "3"}, {Kind::Fn, "gain"}};
    for (auto& w : want) {
        const SrcRange r = gEdit.range(findNode(gEdit, b, w.kind, w.name));
        LEXPECT(r.start == (int)t.find(w.name) && r.end == r.start + (int)strlen(w.name), "%s: range %d..%d", w.name,
                r.start, r.end);
    }
    std::string d;
    bool in = true;
    dump(gEdit, gEdit.at(b).first, t, SrcRange{0, (int)t.size()}, d, in);
    LEXPECT(in, "out of bounds: %s", d.c_str());
}

// Every node's text, for each way the parsers make or move nodes.
void testNodeTexts() {
    const struct {
        const char* code;
        const char* want;
    } cases[] = {
        // operators: left and right associative, composition, $ chains
        {"n 1 # s \"a\" # gain 2",
         "Op[n 1 # s \"a\" # gain 2] Op[n 1 # s \"a\"] App[n 1] Fn[n] Num[1] App[s \"a\"] Fn[s] Mini[\"a\"] MSeq[a] "
         "MWord[a] App[gain 2] Fn[gain] Num[2]"},
        {"0.25 ~> rev $ s \"a\"",
         "App[0.25 ~> rev $ s \"a\"] Op[0.25 ~> rev] Num[0.25] Fn[rev] App[s \"a\"] Fn[s] Mini[\"a\"] MSeq[a] MWord[a]"},
        {"rev . fast 2 $ rev $ s \"a\"  -- end",
         "App[rev . fast 2 $ rev $ s \"a\"] Compose[rev . fast 2] Fn[rev] App[fast 2] Fn[fast] Num[2] "
         "App[rev $ s \"a\"] Fn[rev] App[s \"a\"] Fn[s] Mini[\"a\"] MSeq[a] MWord[a]"},
        // an application that absorbs a parenthesised one, or a $ argument
        {"(every 2) rev $ s \"a\"",
         "App[(every 2) rev $ s \"a\"] Fn[every] Num[2] Fn[rev] App[s \"a\"] Fn[s] Mini[\"a\"] MSeq[a] MWord[a]"},
        // parentheses belong to what encloses them
        {"( n 1 ) # s \"a\"",
         "Op[( n 1 ) # s \"a\"] App[n 1] Fn[n] Num[1] App[s \"a\"] Fn[s] Mini[\"a\"] MSeq[a] MWord[a]"},
        // sections, pairs, lists, negative numbers, holes
        {"every 2 (# speed 2) ( 0.25 ~>) ( -1 ) ??",
         "App[every 2 (# speed 2) ( 0.25 ~>) ( -1 ) ??] Fn[every] Num[2] SectionR[(# speed 2)] App[speed 2] Fn[speed] "
         "Num[2] SectionL[( 0.25 ~>)] Num[0.25] Num[( -1 )] Hole[??]"},
        {"rev (0, 0.5) [ rev , fast 2 ] []",
         "App[rev (0, 0.5) [ rev , fast 2 ] []] Fn[rev] Tuple[(0, 0.5)] Num[0] Num[0.5] List[[ rev , fast 2 ]] Fn[rev] "
         "App[fast 2] Fn[fast] Num[2] List[[]]"},
        // mini-notation: modifiers
        {"\" a:3*2  b/<3 4> c!3 d@1.5 e? f?0.5 ~ \"",
         "Mini[\" a:3*2  b/<3 4> c!3 d@1.5 e? f?0.5 ~ \"] MSeq[a:3*2  b/<3 4> c!3 d@1.5 e? f?0.5 ~] MFast[a:3*2] "
         "MWord[a:3] MSeq[2] MNum[2] MSlow[b/<3 4>] MWord[b] MSeq[<3 4>] MAlt[<3 4>] MSeq[3 4] MNum[3] MNum[4] "
         "MReplicate[c!3] MWord[c] MWeight[d@1.5] MWord[d] MNum[1.5] MDegrade[e?] MWord[e] MDegrade[f?0.5] MWord[f] "
         "MNum[0.5] MRest[~]"},
        // stacked modifiers, euclid
        {"\"a(3,8,<0 2>)*2 b( 3 , 8 )\"",
         "Mini[\"a(3,8,<0 2>)*2 b( 3 , 8 )\"] MSeq[a(3,8,<0 2>)*2 b( 3 , 8 )] MFast[a(3,8,<0 2>)*2] "
         "MEuclid[a(3,8,<0 2>)] MWord[a] MSeq[3] MNum[3] MSeq[8] MNum[8] MSeq[<0 2>] MAlt[<0 2>] MSeq[0 2] MNum[0] "
         "MNum[2] MSeq[2] MNum[2] MEuclid[b( 3 , 8 )] MWord[b] MSeq[3] MNum[3] MSeq[8] MNum[8]"},
        // steps wrapped after the fact: repeats, elongation, ranges
        {"\"a ! ! b _ _ ! 0 .. -3 _ c*2 _\"",
         "Mini[\"a ! ! b _ _ ! 0 .. -3 _ c*2 _\"] MSeq[a ! ! b _ _ ! 0 .. -3 _ c*2 _] MReplicate[a ! !] MWord[a] "
         "MReplicate[b _ _ !] MWeight[b _ _] MWord[b] MWeight[0 .. -3 _] MRange[0 .. -3] MNum[0] MNum[-3] "
         "MWeight[c*2 _] MFast[c*2] MWord[c] MSeq[2] MNum[2]"},
        // '.' groups
        {"\" a b . c . d _ \"",
         "Mini[\" a b . c . d _ \"] MSeq[a b . c . d _] MSeq[a b] MWord[a] MWord[b] MSeq[c] MWord[c] MSeq[d _] "
         "MWeight[d _] MWord[d]"},
        // brackets: layers, random choice, polymeter with and without steps
        {"\"[a b, c] [d | e] {f g, h}%4 {i}\"",
         "Mini[\"[a b, c] [d | e] {f g, h}%4 {i}\"] MSeq[[a b, c] [d | e] {f g, h}%4 {i}] MSub[[a b, c]] MSeq[a b] "
         "MWord[a] MWord[b] MSeq[c] MWord[c] MChoice[[d | e]] MSeq[d] MWord[d] MSeq[e] MWord[e] MPoly[{f g, h}%4] "
         "MSeq[f g] MWord[f] MWord[g] MSeq[h] MWord[h] MNum[4] MPoly[{i}] MSeq[i] MWord[i]"},
        // layers without brackets
        {"\" a , b c \"", "Mini[\" a , b c \"] MSeq[a , b c] MSub[a , b c] MSeq[a] MWord[a] MSeq[b c] MWord[b] MWord[c]"},
        // sequences with no text take the closest text around them
        {"\"\"", "Mini[\"\"] MSeq[\"\"]"},
        {"\"  \"", "Mini[\"  \"] MSeq[\"  \"]"},
        {"\",\"", "Mini[\",\"] MSeq[,] MSub[,] MSeq[,] MSeq[,]"},
        {"\"[] a(,3) {}%4 <a,>\"",
         "Mini[\"[] a(,3) {}%4 <a,>\"] MSeq[[] a(,3) {}%4 <a,>] MSub[[]] MSeq[[]] MEuclid[a(,3)] MWord[a] MSeq[(,3)] "
         "MSeq[3] MNum[3] MPoly[{}%4] MSeq[{}] MNum[4] MAlt[<a,>] MSeq[a] MWord[a] MSeq[<a,>]"},
        {"\"[. a . ]\"",
         "Mini[\"[. a . ]\"] MSeq[[. a . ]] MSub[[. a . ]] MSeq[. a .] MSeq[. a .] MSeq[a] MWord[a] MSeq[. a .]"},
    };
    for (auto& c : cases) {
        const std::string t = std::string("d1 $ ") + c.code;
        if (!parse(t)) continue;
        std::string got;
        bool in = true;
        dump(gEdit, gEdit.at(gEdit.block[0]).first, t, SrcRange{0, (int)t.size()}, got, in);
        LEXPECT(got == c.want, "%s:\n  got  %s\n  want %s", c.code, got.c_str(), c.want);
        LEXPECT(in, "%s: a range is outside its parent's: %s", c.code, got.c_str());
    }
}

// Every golden case that parses: ranges in bounds, and inside their parent's.
void testGoldenRanges() {
    std::vector<golden::Case> cases;
    std::string err;
    LEXPECT(golden::loadCases("golden/cases.txt", cases, err), "%s", err.c_str());
    size_t parsed = 0, bad = 0;
    gEdit.setRanges(gRanges);
    for (auto& c : cases) {
        const std::string t = "d1 $ " + c.code;
        Error e;
        if (!parseFile(gEdit, t.c_str(), (int)t.size(), e)) continue;
        parsed++;
        std::string d;
        bool in = true;
        dump(gEdit, gEdit.at(gEdit.block[0]).first, t, SrcRange{0, (int)t.size()}, d, in);
        if (!in && bad++ < 3) printf("  %s: %s\n", c.name.c_str(), d.c_str());
    }
    LEXPECT(parsed > 250 && bad == 0, "golden ranges: %zu of %zu cases bad", bad, parsed);
}

// Ranges are bytes of the whole text, whatever comes before the string.
void testWholeText() {
    const std::string t =
        "setcps (120/60/4)\n\n"
        "-- caf\xC3\xA9 \xF0\x9F\x8E\xB9\n"
        "d2 $ n \"0\" -- \xE2\x99\xAA\xE2\x99\xAA\n"
        "  # s \"pad\"\n\n"
        "jumpIn 3 2 $ s \"drum*2\"\n";
    if (!parse(t)) return;
    LEXPECT(textOf(gEdit, gEdit.cpsExpr, t) == "120/60/4",
            "setcps: %s", textOf(gEdit, gEdit.cpsExpr, t).c_str());
    const SrcRange pad = gEdit.range(findNode(gEdit, gEdit.block[1], Kind::MWord, "pad"));
    LEXPECT(pad.start == (int)t.find("pad") && pad.end == pad.start + 3, "pad after multi-byte text: %d..%d", pad.start,
            pad.end);
    const SrcRange drum = gEdit.range(findNode(gEdit, gEdit.block[2], Kind::MWord, "drum"));
    LEXPECT(drum.start == (int)t.find("drum") && drum.end == drum.start + 4, "drum in a jumpIn block: %d..%d",
            drum.start, drum.end);

    // `base` is added, as for error positions
    Error e;
    gEdit.clear();
    const uint16_t m = parseMini(gEdit, "a b", 3, e, 100);
    const SrcRange r = gEdit.range(gEdit.at(gEdit.at(m).first).next);
    LEXPECT(r.start == 102 && r.end == 103, "parseMini with a base: %d..%d", r.start, r.end);
}

void testRangeTable() {
    const std::string t = "d1 $ s \"pad\"";
    Error e;
    auto unknown = [](SrcRange r) { return r.start == -1 && r.end == -1; };
    static Program plain;
    LEXPECT(parseFile(plain, t.c_str(), (int)t.size(), e) && unknown(plain.range(plain.at(plain.block[0]).first)),
            "no table: the range is unknown");
    if (!parse(t)) return;
    const uint16_t root = gEdit.at(gEdit.block[0]).first;
    LEXPECT(unknown(gEdit.range(0)), "node 0 has no range");

    // copyTree carries ranges only between two programs with tables
    static Program dst;
    uint16_t c = dst.copyTree(gEdit, root);
    LEXPECT(c && unknown(dst.range(c)), "copy into a program without a table");
    dst.clear();
    dst.setRanges(gLiveRanges);
    c = dst.copyTree(gEdit, root);
    LEXPECT(textOf(dst, findNode(dst, c, Kind::MWord, "pad"), t) == "pad", "copy keeps ranges");
    dst.freeTree(c);
    c = dst.copyTree(plain, plain.at(plain.block[0]).first);
    LEXPECT(c && unknown(dst.range(c)), "copy from a program without a table, into reused nodes");

    // a table set on a program with nodes starts out unknown; a rollback forgets replaced nodes' ranges
    for (SrcRange& r : gLiveRanges) r = SrcRange{5, 6};
    plain.setRanges(gLiveRanges);
    LEXPECT(unknown(plain.range(plain.block[0])), "nodes made before setRanges are unknown");
    static Checkpoint cp;
    const uint16_t b = gEdit.block[0];
    gEdit.beginCheckpoint(cp, &b, 1);
    gEdit.freeTree(root);
    const uint16_t again = parseExpr(gEdit, "rev", 3, e);
    gEdit.rollback(cp);
    LEXPECT(again == root && unknown(gEdit.range(root)), "rollback: node %d keeps a range that isn't its own", again);
    plain.setRanges(nullptr);
}

void testCheckError() {
    const std::string t = "d1 $ fast \"x\" $ s \"a\"";
    if (!parse(t)) return;
    Error e;
    LEXPECT(!checkProgram(gEdit, e) && e.node != 0, "check should fail with a node (%d)", e.node);
    LEXPECT(textOf(gEdit, e.node, t) == "x", "error at [%s]: %s", textOf(gEdit, e.node, t).c_str(), e.msg);
}

// ---- lit records ----------------------------------------------------------------

uint32_t hashText(const char* s) {
    uint32_t h = 2166136261u;
    for (; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u;
    return h;
}

struct LiveMapper : Mapper {
    uint32_t dur = 0;
    int calls = 0;  // of any kind
    uint8_t version = 0;  // what begin() was told
    bool map(const Program& p, int, const Event& e, float, float, Entry& out) override {
        calls++;
        out.dur = dur;
        uint32_t h = 0;  // what plays: `n` in note, a hash of `s` in modVal
        for (int i = 0; e.isMap && i < e.nctl; i++) {
            const Ctl& c = e.ctl[i];
            if (c.tag != 's') {
                if (!strcmp(controlDef(c.key).name, "n")) out.note = (uint8_t)((int)c.f + 60);
            } else if (c.str < kEngineStr) {
                h = hashText(p.str(c.str));
            }
        }
        out.modVal[0] = (uint16_t)h;
        out.modVal[1] = (uint16_t)(h >> 16);
        out.modVal[2] = version;
        return true;
    }
    void begin(int, uint8_t v) override {
        calls++;
        version = v;
    }
    void commit(int, Entry*, int) override { calls++; }
} gMapper;

struct Played {
    int slot;
    int64_t at;  // sample
    uint32_t name;
    uint8_t note, version;
    bool sameNote(const Played& o) const { return slot == o.slot && at == o.at && name == o.name && note == o.note; }
};

struct LiveVoice : Voice {
    std::vector<uint8_t> versions;  // of the entries played
    int wrongBegin = 0;  // entries mapped after begin() with another version than theirs, in all tests
    std::vector<Played> notes;
    uint16_t noteOn(int slot, const Entry& e, uint32_t) override {
        versions.push_back(e.pad[0]);
        wrongBegin += e.modVal[2] != e.pad[0];
        notes.push_back(Played{slot, (int64_t)e.block * kBlockSamples + e.offset,
                               e.modVal[0] | (uint32_t)e.modVal[1] << 16, e.note, e.pad[0]});
        return 0;
    }
    void noteOff(int, uint8_t, uint8_t, uint8_t, uint16_t) override {}
    void allOff() override {}
} gVoice;

Scheduler gS;
Event gBuf[256];
Entry gStorage[Scheduler::kStorageEntries];
uint16_t gLitSrc[Scheduler::kLitSrcWords];
LitRecord gLitRing[kLitRing];

void reset(bool lit) {
    gLive.setRanges(nullptr);
    gLive.clear();
    gS.init(&gLive, gBuf, 256, &gMapper, gStorage);
    if (lit) gS.setLitStorage(gLitSrc, gLitRing);
    gVoice.versions.clear();
    gVoice.notes.clear();
    gMapper.dur = 0;
}

// Evaluated at cycle 0, a block starts at cycle 1.
bool evaluate(const char* text, int slot, int version = -1) {  // -1: leave the argument out
    if (!parse(text)) return false;
    Error e;
    const bool ok = checkProgram(gEdit, e) && (version < 0 ? gS.evaluate(gEdit, slot, e)
                                                           : gS.evaluate(gEdit, slot, e, nullptr, (uint8_t)version));
    LEXPECT(ok, "evaluate %s: %s", text, e.msg);
    return ok;
}

std::vector<LitRecord> runTo(Q cycle) {
    const uint32_t end = (uint32_t)(gS.sampleAt(cycle) / kBlockSamples);
    std::vector<LitRecord> got;
    LitRecord buf[32];
    while (gS.block() < end) {
        gS.update();
        gS.tick(gVoice);
        const int n = gS.takeLit(buf, 32);
        got.insert(got.end(), buf, buf + n);
    }
    return got;
}

void testLitRecord() {
#if TC_EVENT_SRC
    reset(true);
    if (!evaluate("d16 $ n \"0\" # s \"pad\" # gain \"1\" # pan \"0.5\"", 15, 5)) return;
    const std::vector<LitRecord> got = runTo(Q{2, 1});
    LEXPECT(got.size() == 1, "%zu records, want 1", got.size());
    if (got.empty()) return;
    const LitRecord& l = got[0];
    LEXPECT(l.slotAndCount == (15 << 4 | 4) && l.version == 5, "slotAndCount %02x version %d", l.slotAndCount, l.version);
    const Kind want[4] = {Kind::MNum, Kind::MWord, Kind::MNum, Kind::MNum};
    for (int k = 0; k < 4; k++)
        LEXPECT(gLive.at(l.src[k]).kind == want[k], "step %d is a %s", k, kindName(gLive.at(l.src[k]).kind));
#endif
}

// Unsorted events in one window: every entry has its version after the sort.
// Entries queued before a change of text keep the old version.
void testVersions() {
    for (int lit = 0; lit < 2; lit++) {  // the sort only uses pad[0] with lit storage
        reset(lit != 0);
        if (!evaluate("d1 $ s \"[a*16, b*8, c*4]\"", 0, 3)) return;
        std::vector<LitRecord> got = runTo(Q{3, 2});
        if (!evaluate("d1 $ s \"[a*4, b*2]\"", 0, 6)) return;  // takes over at cycle 2
        const std::vector<LitRecord> more = runTo(Q{3, 1});
        got.insert(got.end(), more.begin(), more.end());
        const std::vector<uint8_t>& v = gVoice.versions;
        bool ok = v.size() == 28 + 6;
        for (size_t i = 0; ok && i < v.size(); i++) ok = v[i] == (i < 28 ? 3 : 6);
        LEXPECT(ok, "lit %d: versions of %zu entries are wrong", lit, v.size());
#if TC_EVENT_SRC
        if (!lit) continue;
        ok = got.size() == v.size();
        for (size_t i = 0; ok && i < got.size(); i++) ok = got[i].version == v[i] && (got[i].slotAndCount & 15) == 1;
        LEXPECT(ok, "%zu lit records don't match %zu entries", got.size(), v.size());
#endif
    }
    reset(true);
    if (!evaluate("d1 $ s \"[a*4, b*2]\"", 0)) return;
    runTo(Q{2, 1});
    bool zero = gVoice.versions.size() == 6;
    for (uint8_t v : gVoice.versions) zero = zero && v == 0;
    LEXPECT(zero, "without the argument the version is 0");
}

// durBlocks: 0 only for "plays out", part blocks round up, long notes saturate.
void testDurBlocks() {
#if TC_EVENT_SRC
    const struct {
        uint32_t dur;
        uint16_t want;
    } cases[] = {{0, 0}, {1, 1}, {128, 1}, {129, 2}, {65535u * 128, 65535}, {65535u * 128 + 1, 65535}, {0xFFFFFFFFu, 65535}};
    for (auto& c : cases) {
        reset(true);
        gMapper.dur = c.dur;
        if (!evaluate("d1 $ s \"a\"", 0)) return;
        const std::vector<LitRecord> got = runTo(Q{2, 1});
        LEXPECT(got.size() == 1 && got[0].durBlocks == c.want, "dur %u: %d blocks, want %d", c.dur,
                got.empty() ? -1 : got[0].durBlocks, c.want);
    }
#endif
}

// ---- trial runs and the fallback ----------------------------------------------------

constexpr Q kSoon{1, 10};  // longer than it takes to evaluate, shorter than the lookahead
// Started on a cycle divisible by 6, it fails in its sixth cycle: past what a trial sees.
const char* const kLate = "d1 $ n \"<[0 1] [0 1] [0 1] [0 1] [0 1] c'mni7>\" # s \"late\"";
const char* const kLateMid = "d1 $ n \"<[0 1] [0 1] [0 1] [0 1] [0 1] [0 c'mni7]>\" # s \"late\"";  // at 5 1/2
const char* const kSteady = "d1 $ s \"a*4\"";
const char* const kOther = "d2 $ s \"keep*3\"";

// The notes of `slot` in cycles [from, to).
std::vector<Played> notesIn(int slot, Q from, Q to) {
    std::vector<Played> out;
    for (const Played& p : gVoice.notes)
        if (p.slot == slot && p.at >= gS.sampleAt(from) && p.at < gS.sampleAt(to)) out.push_back(p);
    return out;
}

// What `text`, evaluated alone at cycle `at`, plays in [from, to).
std::vector<Played> alone(const char* text, int slot, Q at, Q from, Q to) {
    reset(false);
    runTo(at);
    if (!evaluate(text, slot)) return {};
    runTo(to);
    return notesIn(slot, from, to);
}

void expectNotes(const std::vector<Played>& got, const std::vector<Played>& want, int version, const char* what) {
    bool ok = got.size() == want.size() && !want.empty();
    for (size_t i = 0; ok && i < got.size(); i++) ok = got[i].sameNote(want[i]) && got[i].version == version;
    LEXPECT(ok, "%s: %zu notes, want %zu of version %d", what, got.size(), want.size(), version);
}

bool trial(const char* text, Error& e, int slot = 0) {
    Error ce;
    const bool ok = parse(text) && checkProgram(gEdit, ce);
    LEXPECT(ok, "check %s: %s", text, ce.msg);
    return ok && gS.trial(gEdit, slot, e);
}

void testTrial() {
    const std::string bad = "d1 $ n \"0 c'mni7\" # s \"a\"";
    const std::vector<Played> want = alone(kSteady, 0, Q{0, 1}, Q{1, 1}, Q{4, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{2, 1});

    static Program before;
    before = gLive;
    const SchedulerStats stats = gS.stats();
    const int calls = gMapper.calls;
    const Q h = gS.horizon(0);
    Error e;
    LEXPECT(!trial(bad.c_str(), e), "a misspelt chord passes the trial");
    LEXPECT(strstr(e.msg, "chord") && textOf(gEdit, e.node, bad) == "c'mni7", "trial: \"%s\" at [%s]", e.msg,
            textOf(gEdit, e.node, bad).c_str());
    // an error of the query as a whole is reported at the expression
    const std::string dense = "d1 $ s \"a*262144\"";
    Error e2;
    LEXPECT(!trial(dense.c_str(), e2) && e2.msg[0] && textOf(gEdit, e2.node, dense) == "s \"a*262144\"",
            "too dense: \"%s\" at [%s]", e2.msg, textOf(gEdit, e2.node, dense).c_str());
    Error e3;
    LEXPECT(trial("d1 $ n \"0 c'min7\" # s \"a\"", e3) && !e3.failed, "a good chord fails the trial: %s", e3.msg);
    LEXPECT(gS.trial(gEdit, 7, e3), "an empty slot passes");

    LEXPECT(gLive.sameAs(before) && !memcmp(&stats, &gS.stats(), sizeof stats) && calls == gMapper.calls &&
                gS.horizon(0) == h && !gS.error(0) && !gS.versions(0).queued,
            "a trial changed something");
    runTo(Q{4, 1});
    expectNotes(notesIn(0, Q{1, 1}, Q{4, 1}), want, 1, "playing through trials");
}

// The trial queries the cycles that would play first, with the trigger the pattern would have.
void testTrialTiming() {
    reset(false);
    Error e;
    LEXPECT(trial(kLate, e), "cycles 1-4 of the late failure are fine: %s", e.msg);
    LEXPECT(!trial("d1 $ n \"<0 0 0 0 c'mni7 0>\" # s \"a\"", e), "a failure in the fourth cycle isn't seen");
    Error e2;
    const std::string jump = "jumpIn 1 3 " + std::string(kLate).substr(3);
    LEXPECT(!trial(jump.c_str(), e2), "jumpIn 3: cycle 5 isn't tried");
    runTo(Q{5, 2});  // would start at cycle 3
    Error e3;
    LEXPECT(trial("d1 $ qtrigger $ n \"<0 0 0 0 0 c'mni7>\" # s \"a\"", e3), "qtrigger: not from its own cycle 0: %s",
            e3.msg);
}

// Whatever plays passes the trial, dense patterns included.
void testTrialNotTooStrict() {
    std::vector<golden::Case> cases;
    std::string err;
    LEXPECT(golden::loadCases("golden/cases.txt", cases, err), "%s", err.c_str());
    std::ifstream f("golden/engine_pass.txt");
    std::string pass = "\n", line;
    while (std::getline(f, line)) pass += line + "\n";
    static Event buf[4096];
    int tried = 0, rejected = 0;
    reset(false);
    for (auto& c : cases) {
        if (pass.find("\n" + c.name + "\n") == std::string::npos) continue;
        const std::string t = "d1 $ " + c.code;
        Error e, qe, te;
        if (!parse(t) || !checkProgram(gEdit, e)) continue;
        if (queryPattern(gEdit, gEdit.at(gEdit.block[0]).first, Arc{Q{0, 1}, Q{c.cycles, 1}}, buf, 4096, qe) < 0) continue;
        tried++;
        if (!gS.trial(gEdit, 0, te) && rejected++ < 5) printf("  %s: %s\n", c.name.c_str(), te.msg);
    }
    LEXPECT(tried > 250 && rejected == 0, "the trial rejects %d of %d golden cases", rejected, tried);
    for (const char* dense : {"d1 $ s \"a*4096\"", "d1 $ s \"a*65536\"", "d1 $ s \"a*262144\""}) {
        reset(false);
        Error e;
        const bool passes = trial(dense, e);
        if (!evaluate(dense, 0)) return;
        runTo(Q{3, 2});
        LEXPECT(passes == !gS.error(0), "%s: trial %d, playing %d", dense, passes, !gS.error(0));
    }
}

// Pairs each node of a block with its copy's, as Runtime does when it evaluates.
void mapNodes(uint16_t edit, uint16_t live, std::vector<uint16_t>& editOf) {
    if (editOf.size() <= live) editOf.resize(live + 1u);
    editOf[live] = edit;
    uint16_t a = gEdit.at(edit).first, b = gLive.at(live).first;
    for (; a && b; a = gEdit.at(a).next, b = gLive.at(b).next) mapNodes(a, b, editOf);
    LEXPECT(!a && !b, "the copy has another shape");
}

void testLateFailure() {
    const std::vector<Played> steady = alone(kSteady, 0, Q{0, 1}, Q{11, 1}, Q{14, 1});
    const std::vector<Played> other = alone(kOther, 1, Q{0, 1}, Q{1, 1}, Q{14, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1) || !evaluate(kOther, 1, 7)) return;
    runTo(Q{11, 2});
    Error e;
    uint16_t root = 0;
    LEXPECT(trial(kLate, e) && gS.evaluate(gEdit, 0, e, &root, 2), "evaluate: %s", e.msg);
    std::vector<uint16_t> editOf;
    mapNodes(gEdit.at(gEdit.block[0]).first, root, editOf);
    SlotVersions v = gS.versions(0);
    LEXPECT(v.playing && v.queued && v.playingVersion == 1 && v.queuedVersion == 2, "versions: 1 playing, 2 queued");
    LEXPECT(gS.usesVersion(0, 1) && gS.usesVersion(0, 2) && !gS.usesVersion(0, 3) && !gS.usesVersion(0, 0) &&
                !gS.usesVersion(1, 1) && gS.usesVersion(1, 7),
            "versions in use before the switch");
    runTo(Q{7, 1});
    v = gS.versions(0);
    LEXPECT(v.playing && !v.queued && v.playingVersion == 2, "version 2 plays");
    LEXPECT(gS.usesVersion(0, 1) && gS.usesVersion(0, 2), "version 1 is kept as the fallback");
    LEXPECT(!gS.error(0), "failed early");
    while (!gS.error(0) && gS.block() < (uint32_t)(gS.sampleAt(Q{11, 1}) / kBlockSamples)) {
        gS.update();
        if (!gS.error(0)) gS.tick(gVoice);
    }
    // the update() that finds the failure queues the old pattern as far ahead as any other
    LEXPECT(gS.error(0) && !(gS.horizon(0) < gS.horizon(1)), "nothing queued after the failure");
    runTo(Q{14, 1});
    const std::vector<Played> late = notesIn(0, Q{6, 1}, Q{11, 1});
    bool isLate = late.size() == 10;
    for (const Played& p : late) isLate = isLate && p.version == 2;
    LEXPECT(isLate, "%zu notes in the new pattern's five cycles, want 10", late.size());
    expectNotes(notesIn(0, Q{11, 1}, Q{14, 1}), steady, 1, "back to the old pattern");
    expectNotes(notesIn(1, Q{1, 1}, Q{14, 1}), other, 7, "the other slot");
    v = gS.versions(0);
    LEXPECT(v.playing && !v.queued && v.playingVersion == 1 && !gS.usesVersion(0, 2), "version 1 plays again");
    const Error* le = gS.error(0);
    LEXPECT(le && strstr(le->msg, "chord") && gS.errorVersion(0) == 2, "error: %s", le ? le->msg : "none");
    LEXPECT(le && le->node < editOf.size() && textOf(gEdit, editOf[le->node], kLate) == "c'mni7",
            "the error's node isn't the chord's copy");
    LEXPECT(!gS.error(1), "the other slot has an error");

    // a failure in the middle of a cycle, and an old pattern with no step there
    const char* const seven = "d1 $ s \"a*7\"";
    const std::vector<Played> rest = alone(seven, 0, Q{0, 1}, Q{23, 2}, Q{14, 1});
    reset(false);
    if (!evaluate(seven, 0, 1)) return;
    runTo(Q{11, 2});
    if (!evaluate(kLateMid, 0, 2)) return;
    runTo(Q{14, 1});
    const std::vector<Played> first = notesIn(0, Q{11, 1}, Q{23, 2});
    LEXPECT(first.size() == 1 && first[0].version == 2, "%zu notes before the failure at 11 1/2, want 1", first.size());
    expectNotes(notesIn(0, Q{23, 2}, Q{14, 1}), rest, 1, "back to the old pattern in the middle of a cycle");
}

// The old pattern goes on in its own cycles, not from where it came back.
void testFallbackTrigger() {
    const char* const counting = "d1 $ qtrigger $ n \"<0 1 2 3 4 5 6>\" # s \"a\"";
    const std::vector<Played> want = alone(counting, 0, Q{3, 2}, Q{11, 1}, Q{16, 1});
    reset(false);
    runTo(Q{3, 2});
    if (!evaluate(counting, 0, 4)) return;
    runTo(Q{11, 2});
    if (!evaluate(kLate, 0, 5)) return;
    runTo(Q{16, 1});
    expectNotes(notesIn(0, Q{11, 1}, Q{16, 1}), want, 4, "qtrigger");
}

void testFallbackFailsToo() {
    const std::vector<Played> other = alone(kOther, 1, Q{0, 1}, Q{1, 1}, Q{20, 1});
    for (int withFallback = 0; withFallback < 2; withFallback++) {
        reset(false);
        if (!evaluate(kOther, 1, 7)) return;
        runTo(Q{1, 2});
        const int nodes = gLive.liveNodes();
        // fails in cycle 13, two cycles after it came back
        if (withFallback && !evaluate("d1 $ n \"<0 1 2 3 4 5 6 7 8 9 10 11 12 c'mni7>\" # s \"a\"", 0, 1)) return;
        runTo(Q{11, 2});
        if (!evaluate(kLate, 0, 2)) return;
        runTo(Q{20, 1});
        LEXPECT(notesIn(0, Q{6, 1}, Q{11, 1}).size() == 10, "%d: the new pattern's notes", withFallback);
        LEXPECT(notesIn(0, Q{11, 1}, Q{20, 1}).size() == (withFallback ? 2u : 0u), "%d: %zu notes after the failure",
                withFallback, notesIn(0, Q{11, 1}, Q{20, 1}).size());
        LEXPECT(gS.error(0) && gS.errorVersion(0) == (withFallback ? 1 : 2) && !gS.playing(0) &&
                    !gS.versions(0).playing && !gS.usesVersion(0, 1) && !gS.usesVersion(0, 2),
                "%d: the slot didn't stop with an error", withFallback);
        LEXPECT(gLive.liveNodes() == nodes, "%d: %d nodes, want %d", withFallback, gLive.liveNodes(), nodes);
        expectNotes(notesIn(1, Q{1, 1}, Q{20, 1}), other, 7, "the other slot");
    }
}

// The fallback plays until the queued version's start, and then backs that version too.
void testFailureWhileQueued() {
    const std::vector<Played> steady = alone(kSteady, 0, Q{0, 1}, Q{11, 1}, Q{19, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    const int nodes = gLive.liveNodes();
    runTo(Q{11, 2});
    if (!evaluate(kLate, 0, 2)) return;
    runTo(Q{21, 2});
    if (!evaluate(("jumpIn 1 2 " + std::string(kLate).substr(3)).c_str(), 0, 3)) return;  // at 13, fails at 17
    LEXPECT(gS.usesVersion(0, 1) && gS.usesVersion(0, 2) && gS.usesVersion(0, 3), "three versions in use");
    runTo(Q{12, 1});
    const SlotVersions v = gS.versions(0);
    LEXPECT(v.playing && v.queued && v.playingVersion == 1 && v.queuedVersion == 3 && gS.errorVersion(0) == 2,
            "1 back, 3 still queued");
    runTo(Q{19, 1});
    auto part = [&](Q from, Q to) {
        std::vector<Played> out;
        for (const Played& p : steady)
            if (p.at >= gS.sampleAt(from) && p.at < gS.sampleAt(to)) out.push_back(p);
        return out;
    };
    expectNotes(notesIn(0, Q{11, 1}, Q{13, 1}), part(Q{11, 1}, Q{13, 1}), 1, "until the queued version");
    const std::vector<Played> c = notesIn(0, Q{13, 1}, Q{17, 1});
    LEXPECT(c.size() == 8 && c[0].version == 3, "the queued version plays %zu notes, want 8", c.size());
    expectNotes(notesIn(0, Q{17, 1}, Q{19, 1}), part(Q{17, 1}, Q{19, 1}), 1, "back again");
    LEXPECT(gS.errorVersion(0) == 3 && gLive.liveNodes() == nodes, "%d nodes, want %d", gLive.liveNodes(), nodes);
}

// A stall begins right after a failure and lasts past the next switch: the restored fallback never queued
// a window, but it played before and still backs the version that takes over.
void testStallBeforeFallbackQueues() {
    const std::vector<Played> steady = alone(kSteady, 0, Q{0, 1}, Q{17, 1}, Q{19, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{11, 2});
    if (!evaluate(kLate, 0, 2)) return;
    runTo(Q{21, 2});
    if (!evaluate(("jumpIn 1 2 " + std::string(kLate).substr(3)).c_str(), 0, 3)) return;  // at 13, fails at 17
    static uint32_t now;
    now = 0;
    while (!gS.error(0) && gS.horizon(0) < Q{12, 1}) {
        gS.update([] { return now++; }, 2);  // the clock moves with each look: one query per call
        if (!gS.error(0)) gS.tick(gVoice);
    }
    LEXPECT(gS.errorVersion(0) == 2 && gS.versions(0).playingVersion == 1 && gS.horizon(0) == (Q{11, 1}),
            "the fallback should be back with nothing queued");
    const uint32_t end = (uint32_t)(gS.sampleAt(Q{27, 2}) / kBlockSamples);
    while (gS.block() < end) gS.tick(gVoice);
    runTo(Q{19, 1});
    LEXPECT(notesIn(0, Q{11, 1}, Q{27, 2}).empty(), "notes during the stall");
    const std::vector<Played> c = notesIn(0, Q{14, 1}, Q{17, 1});
    LEXPECT(c.size() == 6 && c[0].version == 3 && gS.errorVersion(0) == 3, "version 3 plays %zu notes, want 6", c.size());
    expectNotes(notesIn(0, Q{17, 1}, Q{19, 1}), steady, 1, "back to the fallback of before the stall");
}

void testSilenceAndHush() {
    const int64_t end = 1LL << 40;
    for (int how = 0; how < 4; how++) {  // silence, an empty evaluation, hush, silence then a new pattern
        reset(false);
        if (!evaluate(kSteady, 0, 1)) return;
        runTo(Q{11, 2});
        if (!evaluate(kLateMid, 0, 2)) return;
        // the failure at 11 1/2 is found before a silence takes effect at 12
        runTo(Q{11, 1} + kSoon);
        LEXPECT(!gS.error(0), "%d: failed before the silence", how);
        Error e;
        gEdit.clear();
        if (how == 0) gS.silence(0);
        if (how == 1) LEXPECT(gS.evaluate(gEdit, 0, e), "evaluate an empty slot: %s", e.msg);
        if (how == 2) gS.hush();
        if (how == 3) {
            gS.silence(0);
            if (!evaluate("d1 $ n \"<[0 c'mni7] 0 0 0 0 0>\" # s \"b\"", 0, 3)) return;  // at 12, fails at 12 1/2
        }
        LEXPECT(!gS.usesVersion(0, 1), "%d: the fallback is still kept", how);
        const int64_t stop = how == 2 ? (int64_t)gS.block() * kBlockSamples : gS.sampleAt(Q{23, 2});
        runTo(Q{16, 1});
        int after = 0, fresh = 0;
        for (const Played& p : gVoice.notes) {
            if (p.at >= stop && p.at < end) (p.version == 3 ? fresh : after)++;
        }
        LEXPECT(after == 0 && fresh == (how == 3), "%d: %d old notes came back, %d new ones", how, after, fresh);
        LEXPECT(!gS.playing(0) && gLive.liveNodes() == 0, "%d: playing %d, %d nodes left", how, gS.playing(0),
                gLive.liveNodes());
        LEXPECT((gS.error(0) != nullptr) == (how != 2), "%d: error", how);
    }

    // the pattern that was playing at the silence isn't a fallback either
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{11, 2});
    gS.silence(0);
    if (!evaluate(kLate, 0, 2)) return;  // at 6, where the silence would have been
    runTo(Q{14, 1});
    LEXPECT(notesIn(0, Q{6, 1}, Q{11, 1}).size() == 10 && notesIn(0, Q{11, 1}, Q{14, 1}).empty() && !gS.playing(0) &&
                gLive.liveNodes() == 0,
            "something from before the silence came back");
    // and a hush or silence while a fallback is kept or playing frees everything
    for (int at = 8; at <= 12; at += 4)
        for (int hush = 0; hush < 2; hush++) {
            reset(false);
            if (!evaluate(kSteady, 0, 1)) return;
            runTo(Q{11, 2});
            if (!evaluate(kLate, 0, 2)) return;
            runTo(Q{at, 1});
            hush ? gS.hush() : gS.silence(0);
            runTo(Q{at + 2, 1});
            LEXPECT(gLive.liveNodes() == 0 && !gS.playing(0), "at %d, hush %d: %d nodes left", at, hush,
                    gLive.liveNodes());
        }
}

void testReplacedBeforeSwitch() {
    // evaluated twice in one cycle: only the second plays
    const std::vector<Played> want = alone("d1 $ s \"c*2\"", 0, Q{3, 2}, Q{2, 1}, Q{4, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{3, 2});
    if (!evaluate("d1 $ s \"b*8\"", 0, 2) || !evaluate("d1 $ s \"c*2\"", 0, 3)) return;
    LEXPECT(!gS.usesVersion(0, 2) && gS.versions(0).queuedVersion == 3, "the replaced version is still in use");
    runTo(Q{4, 1});
    expectNotes(notesIn(0, Q{2, 1}, Q{4, 1}), want, 3, "evaluated twice");

    // the same with the first one already in the ring: nobody heard it, so it doesn't back the second
    const std::vector<Played> steady = alone(kSteady, 0, Q{0, 1}, Q{11, 1}, Q{13, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{6, 1} - kSoon);
    if (!evaluate("d1 $ s \"b*8\"", 0, 2)) return;
    gS.update();
    LEXPECT(gS.versions(0).playingVersion == 2 && gS.sampleAt(Q{6, 1}) > (int64_t)gS.block() * kBlockSamples,
            "version 2 should be in the ring before cycle 6");
    if (!evaluate(kLate, 0, 3)) return;
    runTo(Q{13, 1});
    expectNotes(notesIn(0, Q{11, 1}, Q{13, 1}), steady, 1, "back to what was heard last");
}

// ---- strings ------------------------------------------------------------------------

void testReclaimStrings() {
    static Program p;
    p.clear();
    Error e;
    auto expr = [&](const char* t) { return parseExpr(p, t, (int)strlen(t), e); };
    const uint16_t dead = expr("s \"gone gone2\"");
    const uint16_t kept = expr("s \"pad:3 drum\"");
    const uint16_t block = p.alloc(Kind::Block);
    p.appendChild(block, expr("n \"ef4 c'min7\""));
    p.insertBlock(0, block);
    p.block[0] = block;
    LEXPECT(dead && kept && checkProgram(p, e), "parse: %s", e.msg);
    char before[64], after[64];
    Renderer r1(before, sizeof before), r2(after, sizeof after);
    r1.expr(p, p.at(block).first);
    const int pad = p.intern("pad", 3), drum = p.intern("drum", 4), gone = p.intern("gone", 4);
    const int total = p.stringCount();
    const uint16_t roots[] = {kept, 0, block};
    LEXPECT(p.reclaimStrings(roots, 3) == 2, "gone and gone2 are unused");
    LEXPECT(p.reclaimStrings(roots, 3) == 0, "nothing more to free");
    LEXPECT(p.intern("pad", 3) == pad && p.intern("drum", 4) == drum, "ids moved");
    r2.expr(p, p.at(block).first);
    LEXPECT(!strcmp(before, after) && strstr(after, "ef4"), "a note's spelling or a chord is gone: %s", after);

    // rollback stays exact: nothing is reclaimed or reused under an open checkpoint
    static Checkpoint cp;
    static Program saved;
    saved = p;
    p.beginCheckpoint(cp, &block, 1);
    LEXPECT(p.reclaimStrings(nullptr, 0) == 0, "reclaimed under a checkpoint");
    p.intern("new", 3);
    p.rollback(cp);
    LEXPECT(p.sameAs(saved), "rollback after an intern");

    LEXPECT(p.intern("new", 3) == gone && !strcmp(p.str(gone), "new") && p.stringCount() == total, "a blank is reused");

    // a copy in another program never holds the source's ids
    static Program q;
    q.clear();
    const uint16_t c = q.copyTree(p, p.at(block).first);
    LEXPECT(c && q.stringCount() == 1 && q.reclaimStrings(&c, 1) == 0, "%d strings in the copy", q.stringCount());
    Renderer r3(after, sizeof after);
    r3.expr(q, c);
    LEXPECT(strstr(after, "ds4 c'min7"), "the copy reads %s", after);  // ef4 without its spelling
}

// "d<slot+1> $ s "<prefix>0 <prefix>1 ..." with `n` names
std::string names(int slot, const char* prefix, int n) {
    std::string t = "d" + std::to_string(slot + 1) + " $ s \"";
    for (int i = 0; i < n; i++) t += (i ? " " : "") + std::string(prefix) + std::to_string(i);
    return t + "\"";
}

void testLiveStringsFull() {
    reset(false);
    const char* prefix[] = {"a", "b", "c", "d"};
    for (int i = 0; i < 4; i++)
        if (!evaluate(names(i, prefix[i], 60).c_str(), i, 1)) return;  // 240 of 256
    runTo(Q{3, 2});
    const int nodes = gLive.liveNodes();
    Error e;
    LEXPECT(parse(names(0, "x", 60)) && checkProgram(gEdit, e) && !gS.evaluate(gEdit, 0, e, nullptr, 2) && e.failed,
            "60 more names fit");
    LEXPECT(gLive.liveNodes() == nodes && !gS.versions(0).queued && !gS.usesVersion(0, 2), "a failed copy leaves %d nodes",
            gLive.liveNodes() - nodes);
    // the names of the failed copy don't stay
    if (!evaluate(names(0, "y", 16).c_str(), 0, 3)) return;
    std::vector<Played> other[4], again[4];
    runTo(Q{3, 1});
    for (int i = 1; i < 4; i++) {
        for (Played p : notesIn(i, Q{1, 1}, Q{2, 1})) other[i].push_back(p);
        for (Played p : notesIn(i, Q{2, 1}, Q{3, 1})) again[i].push_back(p);
        bool ok = other[i].size() == 60 && again[i].size() == 60;
        for (int k = 0; ok && k < 60; k++) ok = other[i][k].name == again[i][k].name;
        LEXPECT(ok, "slot %d changed", i);
    }
    LEXPECT(notesIn(0, Q{1, 1}, Q{2, 1}).size() == 60 && notesIn(0, Q{2, 1}, Q{3, 1}).size() == 16, "slot 0's notes");
}

// Reclaiming spares the names of what is kept to go back to and of what is queued.
void testReclaimKeepsWaiting() {
    const char* const queued = "jumpIn 1 1 $ s \"next*3\"";
    const std::vector<Played> steady = alone(kSteady, 0, Q{0, 1}, Q{11, 1}, Q{12, 1});
    const std::vector<Played> next = alone("d1 $ s \"next*3\"", 0, Q{0, 1}, Q{12, 1}, Q{13, 1});
    reset(false);
    if (!evaluate(kSteady, 0, 1)) return;
    runTo(Q{11, 2});
    if (!evaluate(kLate, 0, 2)) return;
    runTo(Q{21, 2});
    if (!evaluate(queued, 0, 3)) return;
    LEXPECT(gS.usesVersion(0, 1) && gS.usesVersion(0, 2) && gS.usesVersion(0, 3), "three versions in use");
    for (const char* prefix : {"u", "v", "w", "x", "y", "z"})  // 360 names through one slot
        if (!evaluate(names(4, prefix, 60).c_str(), 4)) return;
    runTo(Q{13, 1});
    expectNotes(notesIn(0, Q{11, 1}, Q{12, 1}), steady, 1, "the fallback's names");
    expectNotes(notesIn(0, Q{12, 1}, Q{13, 1}), next, 3, "the queued version's names");
}

// A reused id plays the new name's sound, through the real mapper and its cache.
void testReusedIdSound() {
    struct Host : TrackerHost {
        int instrumentCount() const override { return 2; }
        InstrumentInfo instrument(int i) const override {
            return InstrumentInfo{true, InstrKind::OneShot, 0, i ? "snare.wav" : "kick.wav"};
        }
        uint8_t volumeStep(int, float) const override { return 50; }
    };
    struct ChanVoice : Voice {
        int chan = -1;
        uint16_t noteOn(int, const Entry& e, uint32_t) override { return chan = e.chan, (uint16_t)0; }
        void noteOff(int, uint8_t, uint8_t, uint8_t, uint16_t) override {}
        void allOff() override {}
    };
    static Host host;
    static TrackerMapper mapper;
    ChanVoice voice;
    mapper.init(&host, 44100.0f);
    gLive.clear();
    gS.init(&gLive, gBuf, 256, &mapper, gStorage);
    auto play = [&](const char* t) {
        if (!evaluate(t, 0)) return;
        const uint32_t end = gS.block() + 1500;  // over two cycles
        while (gS.block() < end) {
            gS.update();
            gS.tick(voice);
        }
    };
    play("d1 $ s \"kick\"");
    LEXPECT(voice.chan == 0 && !strcmp(gLive.str(0), "kick"), "kick plays instrument %d", voice.chan);
    gS.hush();
    LEXPECT(gLive.reclaimStrings(nullptr, 0) == 1, "kick is unused after a hush");
    play("d1 $ s \"snare\"");
    LEXPECT(voice.chan == 1 && !strcmp(gLive.str(0), "snare"), "snare, with kick's id, plays instrument %d", voice.chan);
}

void testLongSession() {
    static const char* const kNames[] = {"major", "maj", "aug", "plus", "six", "minor", "min", "major7", "maj7", "dom7"};
    const std::string keep = "d2 $ s \"keep\"";
    reset(false);
    gS.setCps(Q{4, 1});
    if (!evaluate(keep.c_str(), 1, 7)) return;
    runTo(Q{2, 1});
    LEXPECT(gVoice.notes.size() == 1, "slot 1 plays %zu notes", gVoice.notes.size());
    if (gVoice.notes.empty()) return;
    const uint32_t name = gVoice.notes[0].name;
    int nodes = 0, evaluated = 0, bad = 0, silent = 0, wrong = 0;
    for (int i = 0; i < 2000; i++) {
        const std::string id = std::to_string(i);
        const std::string t = "d1 $ s \"n" + id + "x " + id + "y\" # n \"" + std::string(1, (char)('a' + i % 7)) +
                              (i / 7 % 3 == 0 ? "" : i / 7 % 3 == 1 ? "s" : "f") + std::to_string(i / 21 % 10) + "'" +
                              kNames[i / 210] + "\"";
        if (evaluate(t.c_str(), 0, i % 7)) evaluated++;
        const size_t from = gVoice.notes.size();
        const uint32_t end = gS.block() + 90;  // a cycle is 86 blocks
        while (gS.block() < end) {
            gS.update();
            gS.tick(gVoice);
        }
        int kept = 0, fresh = 0;
        for (size_t k = from; k < gVoice.notes.size(); k++) {
            const Played& p = gVoice.notes[k];
            if (p.slot == 1) kept++, bad += p.name != name || p.version != 7;
            else {
                const bool isNew = p.version == i % 7;
                const std::string of = std::to_string(isNew ? i : i - 1);
                fresh += isNew;
                wrong += p.name != hashText(("n" + of + "x").c_str()) && p.name != hashText((of + "y").c_str());
            }
        }
        bad += kept < 1;
        silent += fresh < 1;
        if (i == 10) nodes = gLive.liveNodes();
    }
    LEXPECT(evaluated == 2000, "%d of 2000 evaluations", evaluated);
    LEXPECT(bad == 0, "slot 1's note changed or went missing %d times", bad);
    LEXPECT(wrong == 0, "%d notes of slot 0 have another text's sound", wrong);
    LEXPECT(silent == 0, "%d new patterns didn't play within a cycle", silent);
    LEXPECT(abs(gLive.liveNodes() - nodes) <= 600, "%d nodes after 2000 evaluations, %d after ten", gLive.liveNodes(), nodes);
}

// Two hours of evaluating chords: 4000 texts, no two alike, with every kind of modifier. The live program
// has room for 256 names.
void testLongSessionOfChords() {
    static const char* const kNames[] = {"major", "maj", "aug", "plus", "six", "minor", "min", "major7", "maj7", "dom7"};
    static const char* const kMods[] = {"", "'i", "'ii", "'o", "'d1", "'d2", "'i'o", "'<i o>"};
    reset(false);
    gS.setCps(Q{4, 1});
    runTo(Q{2, 1});
    int evaluated = 0, silent = 0, nodes = 0;
    std::map<std::string, int> seen;
    for (int i = 0; i < 4000; i++) {
        const std::string chord = std::string(1, (char)('a' + i % 7)) + std::to_string(i / 7 % 9) + "'" + kNames[i % 10] + "'" +
                                  std::to_string(1 + i % 16) + kMods[i / 63 % 8] + "'" + std::to_string(1 + i / 504);
        seen[chord]++;
        if (evaluate(("d1 $ s \"a\" # n \"" + chord + "\"").c_str(), 0, i % 7)) evaluated++;
        const size_t from = gVoice.notes.size();
        const uint32_t end = gS.block() + 90;  // a cycle is 86 blocks
        while (gS.block() < end) {
            gS.update();
            gS.tick(gVoice);
        }
        int fresh = 0;
        for (size_t k = from; k < gVoice.notes.size(); k++) fresh += gVoice.notes[k].version == i % 7;
        silent += fresh < 1;
        if (i == 10) nodes = gLive.liveNodes();
    }
    LEXPECT(evaluated == 4000 && seen.size() > 3000, "%d of 4000 evaluations, %zu different chords", evaluated, seen.size());
    LEXPECT(silent == 0 && !gS.error(0), "%d new patterns didn't play within a cycle", silent);
    LEXPECT(abs(gLive.liveNodes() - nodes) <= 100, "%d nodes at the end, %d after ten", gLive.liveNodes(), nodes);
}

// ---- chords with modifiers ------------------------------------------------------------

// The notes of `code` in cycles [0, cycles), in the order the engine gives them: "0 4 7|12", with a
// '|' where a new step begins. An error: "! message @ the text it points at".
std::string notesOf(const std::string& code, int cycles = 1) {
    static Event out[1024];
    const std::string text = "d1 $ " + code;
    gEdit.setRanges(gRanges);
    Error e;
    auto failed = [&] {
        const int at = e.pos;
        return std::string("! ") + e.msg + " @ " +
               (e.node ? textOf(gEdit, e.node, text) : at >= 0 && at <= (int)text.size() ? text.substr((size_t)at) : "?");
    };
    if (!parseFile(gEdit, text.c_str(), (int)text.size(), e) || !checkProgram(gEdit, e)) return failed();
    const int n = queryPattern(gEdit, gEdit.at(gEdit.block[0]).first, Arc{Q{0, 1}, Q{cycles, 1}}, out, 1024, e);
    if (n < 0) return failed();
    std::vector<int> order;
    for (int i = 0; i < n; i++)
        if (out[i].whole.s == out[i].part.s) order.push_back(i);
    std::stable_sort(order.begin(), order.end(), [](int a, int b) { return out[a].whole.s < out[b].whole.s; });
    std::string got;
    for (size_t k = 0; k < order.size(); k++) {
        const Event& ev = out[order[k]];
        if (k) got += out[order[k - 1]].whole.s == ev.whole.s ? " " : "|";
        for (int c = 0; c < ev.nctl; c++)
            if (ev.ctl[c].key == controlKey("n") || ev.ctl[c].key == controlKey("note") || ev.ctl[c].key == controlKey("up")) {
                char buf[24];
                snprintf(buf, sizeof buf, "%g", ev.ctl[c].f);
                got += buf;
            }
    }
    return got;
}

struct NotesCase {
    const char *code, *want;
    int cycles = 1;
};
template <size_t N>
void expectNotesOf(const NotesCase (&cases)[N]) {
    for (const NotesCase& c : cases) {
        const std::string got = notesOf(c.code, c.cycles);
        LEXPECT(got == c.want, "%s: [%s], want [%s]", c.code, got.c_str(), c.want);
    }
}

void testChordModifiers() {
    static const NotesCase cases[] = {
        // a number of notes
        {"n \"c'maj'4 e'min\"", "0 4 7 12|4 7 11"},
        {"n \"c'maj'1\"", "0"},
        {"n \"c'maj'2\"", "0 4"},
        {"n \"c'maj'3\"", "0 4 7"},
        {"n \"c'maj'7\"", "0 4 7 12 16 19 24"},
        {"n \"c'min7'6\"", "0 3 7 10 12 15"},
        {"n \"c'one'3\"", "0 12 24"},
        {"n \"c'maj'16\"", "0 4 7 12 16 19 24 28 31 36 40 43 48 52 55 60"},
        {"n \"c'maj'0 e\"", "4"},
        // inversions
        {"n \"c'maj'i\"", "4 7 12"},
        {"n \"c'maj'ii\"", "7 12 16"},
        {"n \"c'maj'iii\"", "12 16 19"},
        {"n \"c'maj'iiii\"", "16 19 24"},
        {"n \"c'maj'i2\"", "7 12 16"},
        {"n \"c'maj'i0\"", "0 4 7"},
        {"n \"c'min7'i\"", "3 7 10 12"},
        // open
        {"n \"c'maj'o\"", "-12 -5 4"},
        {"n \"c'min7'o\"", "-12 -5 3 10"},
        {"n \"c'five'o\"", "0 7"},
        // drop
        {"n \"c'maj'd1\"", "-5 0 4"},
        {"n \"c'maj'd2\"", "-8 0 7"},
        {"n \"c'maj'd3\"", "-12 4 7"},
        {"n \"c'maj'd4\"", "0 4 7"},
        {"n \"c'min7'd2\"", "-5 0 3 10"},
        // several, in the order written
        {"n \"c'maj'4'i\"", "4 7 12 12"},
        {"n \"c'maj'i'4\"", "4 7 12 16"},
        {"n \"c'maj'5'o\"", "-12 -5 4 12 16"},
        {"n \"c'maj'o'i\"", "-5 4 0"},
        {"n \"c'maj'i'o\"", "-8 0 7"},
        {"n \"c'min7'5'd1'i\"", "0 3 7 10 12"},
        {"n \"cs5'minor7'6'ii'o\"", "-4 1 11 16 13 16"},  // longer than any name
        // the root: octaves, accidentals, numbers, none, a group
        {"n \"ef4'min'i\"", "-6 -2 3"},
        {"n \"0'maj 7'maj'i -5'min'4\"", "0 4 7|11 14 19|-5 -2 2 7"},
        {"n \"1.5'maj\"", "1.5 5.5 8.5"},
        {"n \"'maj 'min'i\"", "0 4 7|3 7 12"},
        {"n (\"c e\" + \"<'maj 'min'i>\")", "0 4 7|4 8 11|3 7 12|7 11 16", 2},
        {"n \"<c e>'maj'i\"", "4 7 12|8 11 16", 2},
        // patterned parts
        {"n \"c'<maj min>\"", "0 4 7|0 3 7", 2},
        {"n \"c'<maj min>'<4 5>\"", "0 4 7 12|0 3 7 12 15", 2},
        {"n \"c'maj'<i o d1>\"", "4 7 12|-12 -5 4|-5 0 4", 3},
        {"n \"c'<maj 7'x>\"", "! a chord is not allowed in a String pattern @ 7'x"},
        {"n \"c'maj'[4 2]\"", "0 4 7 12|0 4"},
        {"n \"c'[maj min]'[4 3 2]\"", "0 4 7 12|0 4 7|0 3 7|0 3"},
        {"n \"c'maj'[4,i]\"", "0 4 7 12 4 7 12"},
        {"n \"c'<maj ~>'4 e\"", "0 4 7 12|4|4", 2},
        // what follows a chord counts for all of it, or for the last part when others are patterned
        {"n \"c'maj'4*2\"", "0 4 7 12|0 4 7 12"},
        {"n \"c'maj'2(3,8)\"", "0 4|0 4|0 4"},
        {"n \"c'maj'2!2 e@2\"", "0 4|0 4|4"},
        {"n \"<c e>'maj*2\"", "0 4 7|0 4 7|4 8 11|4 8 11", 2},
        {"n \"c'<maj min>*2\"", "0 4 7|0 3 7"},
        // in functions
        {"arp \"up\" $ n \"c'maj'4 e'min\"", "0|4|7|12|4|7|11"},
        {"arp \"down\" $ n \"c'maj'i\"", "12|7|4"},
        {"rolled $ n \"c'maj'4\"", "0|4|7|12"},
        {"off 0.25 (|+ n 12) $ n \"c'maj'2\"", "0 4|12 16"},
        {"superimpose (|+ n 12) $ n \"c'maj'2\"", "0 4 12 16"},
        {"note \"c'maj'i\"", "4 7 12"},
        {"up \"c'maj'i\"", "4 7 12"},
        {"n (\"c'maj'i\" + \"12\")", "16 19 24"},
        {"n \"c'maj'4\" + n \"12\"", "12 16 19 24"},
        // errors point at the modifier
        {"n \"c'maj'17\"", "! a chord has at most 16 notes @ 17"},
        {"n \"c'maj'99999999999\"", "! a chord has at most 16 notes @ 99999999999"},
        {"n \"c'maj'<4 17>\"", "! a chord has at most 16 notes @ 17"},
        {"n \"c'maj'i100\"", "! a chord can be inverted at most 99 times @ i100"},
        {"n \"c'maj'd0\"", "! drop counts from 1: d1 is the highest note @ d0"},
        {"n \"c'maj'd\"", "! drop needs a number, as in d1 @ d"},
        {"n \"c'maj'4'x2\"", "! 'x2' is not a chord modifier (a number, i, o or d1) @ x2"},
        {"n \"c'maj'iio\"", "! 'iio' is not a chord modifier (a number, i, o or d1) @ iio"},
        {"n \"c'maj'4.5\"", "! '4.5' is not a chord modifier (a number, i, o or d1) @ 4.5"},
        {"n \"c'mni7'4\"", "! no chord is named 'mni7' @ mni7"},
        {"n \"c'<maj mni7>'4\"", "! no chord is named 'mni7' @ mni7", 2},
        {"n \"h'maj'4\"", "! 'h' is not a note name @ h"},
        {"n \"c'maj' e\"", "! mini-notation: a chord modifier belongs after ' @  e\""},
        {"n \"c''4\"", "! mini-notation: a chord name belongs after ' @ ''4\""},
        {"n \"c'maj'1'1'1'1'1'1'1'1'1\"", "! mini-notation: a chord has at most 8 modifiers @ 1\""},
        {"n \"c!2'maj\"", "! mini-notation: a chord's root can't have ! or @ @ 'maj\""},
        {"n \"c .. e'maj'2\"", "! mini-notation: a chord can't be in a range @ e'maj'2\""},
        {"n \"c'maj'2 .. e\"", "! mini-notation: a chord can't be in a range @ c'maj'2 .. e\""},
        {"n \"0 c'maj'2 .. e\"", "! mini-notation: a chord can't be in a range @ c'maj'2 .. e\""},
        {"n \"0 <c e>'maj .. 4\"", "! mini-notation: a chord can't be in a range @ <c e>'maj .. 4\""},
        {"n \"0 . 2 .. e'minor7sharp5\"", "! a chord can't be in a range @ e'minor7sharp5"},
        {"n \"0 .. es4'minor7sharp5\"", "! mini-notation: a chord can't be in a range @ es4'minor7sharp5\""},
        {"n \"0 .. 'maj\"", "! mini-notation: a chord can't be in a range @ 'maj\""},
        {"n \"c'maj .. e\"", "! a chord can't be in a range @ c'maj"},
        {"s \"c'maj'2\"", "! a chord is not allowed in a String pattern @ c'maj'2"},
    };
    expectNotesOf(cases);
}

// Every chord name of Tidal 1.10 with its notes, by itself, with a number, in a group and behind a long root.
void testChordNames() {
    static const char* const chords[][2] = {
        {"major", "0 4 7"}, {"maj", "0 4 7"}, {"M", "0 4 7"}, {"aug", "0 4 8"}, {"plus", "0 4 8"}, {"sharp5", "0 4 8"},
        {"six", "0 4 7 9"}, {"6", "0 4 7 9"}, {"sixNine", "0 4 7 9 14"}, {"six9", "0 4 7 9 14"},
        {"sixby9", "0 4 7 9 14"}, {"6by9", "0 4 7 9 14"}, {"major7", "0 4 7 11"}, {"maj7", "0 4 7 11"},
        {"M7", "0 4 7 11"}, {"major9", "0 4 7 11 14"}, {"maj9", "0 4 7 11 14"}, {"M9", "0 4 7 11 14"},
        {"add9", "0 4 7 14"}, {"major11", "0 4 7 11 14 17"}, {"maj11", "0 4 7 11 14 17"}, {"M11", "0 4 7 11 14 17"},
        {"add11", "0 4 7 17"}, {"major13", "0 4 7 11 14 21"}, {"maj13", "0 4 7 11 14 21"}, {"M13", "0 4 7 11 14 21"},
        {"add13", "0 4 7 21"}, {"dom7", "0 4 7 10"}, {"dom9", "0 4 7 14"}, {"dom11", "0 4 7 17"}, {"dom13", "0 4 7 21"},
        {"sevenFlat5", "0 4 6 10"}, {"7f5", "0 4 6 10"}, {"sevenSharp5", "0 4 8 10"}, {"7s5", "0 4 8 10"},
        {"sevenFlat9", "0 4 7 10 13"}, {"7f9", "0 4 7 10 13"}, {"nine", "0 4 7 10 14"}, {"eleven", "0 4 7 10 14 17"},
        {"11", "0 4 7 10 14 17"}, {"thirteen", "0 4 7 10 14 17 21"}, {"13", "0 4 7 10 14 17 21"}, {"minor", "0 3 7"},
        {"min", "0 3 7"}, {"m", "0 3 7"}, {"diminished", "0 3 6"}, {"dim", "0 3 6"}, {"minorSharp5", "0 3 8"},
        {"msharp5", "0 3 8"}, {"mS5", "0 3 8"}, {"minor6", "0 3 7 9"}, {"min6", "0 3 7 9"}, {"m6", "0 3 7 9"},
        {"minorSixNine", "0 3 9 7 14"}, {"minor69", "0 3 9 7 14"}, {"min69", "0 3 9 7 14"},
        {"minSixNine", "0 3 9 7 14"}, {"m69", "0 3 9 7 14"}, {"mSixNine", "0 3 9 7 14"}, {"m6by9", "0 3 9 7 14"},
        {"minor7flat5", "0 3 6 10"}, {"minor7f5", "0 3 6 10"}, {"min7flat5", "0 3 6 10"}, {"min7f5", "0 3 6 10"},
        {"m7flat5", "0 3 6 10"}, {"m7f5", "0 3 6 10"}, {"minor7", "0 3 7 10"}, {"min7", "0 3 7 10"}, {"m7", "0 3 7 10"},
        {"minor7sharp5", "0 3 8 10"}, {"minor7s5", "0 3 8 10"}, {"min7sharp5", "0 3 8 10"}, {"min7s5", "0 3 8 10"},
        {"m7sharp5", "0 3 8 10"}, {"m7s5", "0 3 8 10"}, {"minor7flat9", "0 3 7 10 13"}, {"minor7f9", "0 3 7 10 13"},
        {"min7flat9", "0 3 7 10 13"}, {"min7f9", "0 3 7 10 13"}, {"m7flat9", "0 3 7 10 13"}, {"m7f9", "0 3 7 10 13"},
        {"minor7sharp9", "0 3 7 10 15"}, {"minor7s9", "0 3 7 10 15"}, {"min7sharp9", "0 3 7 10 15"},
        {"min7s9", "0 3 7 10 15"}, {"m7sharp9", "0 3 7 10 15"}, {"m7s9", "0 3 7 10 15"}, {"diminished7", "0 3 6 9"},
        {"dim7", "0 3 6 9"}, {"minor9", "0 3 7 10 14"}, {"min9", "0 3 7 10 14"}, {"m9", "0 3 7 10 14"},
        {"minor11", "0 3 7 10 14 17"}, {"min11", "0 3 7 10 14 17"}, {"m11", "0 3 7 10 14 17"},
        {"minor13", "0 3 7 10 14 17 21"}, {"min13", "0 3 7 10 14 17 21"}, {"m13", "0 3 7 10 14 17 21"},
        {"minorMajor7", "0 3 7 11"}, {"minMaj7", "0 3 7 11"}, {"mmaj7", "0 3 7 11"}, {"one", "0"}, {"1", "0"},
        {"five", "0 7"}, {"5", "0 7"}, {"sus2", "0 2 7"}, {"sus4", "0 5 7"}, {"sevenSus2", "0 2 7 10"},
        {"7sus2", "0 2 7 10"}, {"sevenSus4", "0 5 7 10"}, {"7sus4", "0 5 7 10"}, {"nineSus4", "0 5 7 10 14"},
        {"ninesus4", "0 5 7 10 14"}, {"9sus4", "0 5 7 10 14"}, {"sevenFlat10", "0 4 7 10 15"}, {"7f10", "0 4 7 10 15"},
        {"nineSharp5", "0 1 13"}, {"9sharp5", "0 1 13"}, {"9s5", "0 1 13"}, {"minor9sharp5", "0 1 14"},
        {"minor9s5", "0 1 14"}, {"min9sharp5", "0 1 14"}, {"min9s5", "0 1 14"}, {"m9sharp5", "0 1 14"},
        {"m9s5", "0 1 14"}, {"sevenSharp5flat9", "0 4 8 10 13"}, {"7s5f9", "0 4 8 10 13"},
        {"minor7sharp5flat9", "0 3 8 10 13"}, {"m7sharp5flat9", "0 3 8 10 13"}, {"elevenSharp", "0 4 7 10 14 18"},
        {"11s", "0 4 7 10 14 18"}, {"minor11sharp", "0 3 7 10 14 18"}, {"m11sharp", "0 3 7 10 14 18"},
        {"m11s", "0 3 7 10 14 18"},
    };
    LEXPECT(sizeof chords / sizeof chords[0] == 134, "%zu chord names", sizeof chords / sizeof chords[0]);
    for (const auto& c : chords) {
        const std::string name = c[0], notes = c[1], count = std::to_string(1 + std::count(notes.begin(), notes.end(), ' '));
        for (const std::string& code : {"c'" + name, "c'" + name + "'" + count, "c'<" + name + ">", "c'<" + name + " maj>'" + count,
                                        "'" + name, "0'" + name, "cnn5'" + name}) {
            const std::string got = notesOf("n \"" + code + "\"");
            LEXPECT(got == notes, "%s: [%s], want [%s]", code.c_str(), got.c_str(), c[1]);
            char buf[64];
            Renderer r(buf, sizeof buf);
            r.expr(gEdit, gEdit.at(gEdit.block[0]).first);
            LEXPECT("n \"" + code + "\"" == buf, "%s is written as %s", code.c_str(), buf);
        }
    }
    static const NotesCase cases[] = {
        // the how-to's and the documentation's
        {"n \"c'min9'8\"", "0 3 7 10 14 12 15 19"},
        {"n \"c'min9'4\"", "0 3 7 10"},
        {"n \"e'7sus4'8\"", "4 9 11 14 16 21 23 26"},
        {"n \"a'm9'8\"", "9 12 16 19 23 21 24 28"},
        {"note \"<c'min9'8 e'7sus4'8>\"", "0 3 7 10 14 12 15 19|4 9 11 14 16 21 23 26", 2},
        {"n \"c'min9'o\"", "-12 -5 3 10 14"},
        {"n \"c'6by9'd3\"", "-5 0 4 9 14"},
        // names that begin with a digit, or are only digits
        {"n \"c'6*2 c'11'2 c'5!2\"", "0 4 7 9|0 4 7 9|0 4|0 7|0 7"},
        {"n \"c'<6 13>'<3 2>\"", "0 4 7|0 4", 2},
        {"n \"7'7f5 11'11s'3\"", "7 11 13 17|11 15 18"},
        {"n \"c'1 c'1'1\"", "0|0"},
        {"n \"c'm c'M\"", "0 3 7|0 4 7"},  // capitals count
        {"n \"c'm7sharp5flat9'i\"", "3 8 10 13 12"},
        {"arp \"up\" $ n \"c'm69\"", "0|3|9|7|14"},  // in Tidal's order
        {"s \"a_name_with_16ch\"", "! mini-notation: word too long (max 15 chars) or too many words @ a_name_with_16ch\""},
        // not names
        {"n \"c'mni7\"", "! no chord is named 'mni7' @ c'mni7"},
        {"n \"c'Maj\"", "! no chord is named 'Maj' @ c'Maj"},
        {"n \"c'9\"", "! no chord is named '9' @ c'9"},
        {"n \"c'm7#5\"", "! no chord is named 'm7#5' @ c'm7#5"},
        {"n \"c'7-5\"", "! no chord is named '7-5' @ c'7-5"},
        {"n \"c'maj7.5'4\"", "! no chord is named 'maj7.5' @ maj7.5"},
        {"n \"c'mni7'4\"", "! no chord is named 'mni7' @ mni7"},
        {"n \"c'<maj mni7>'4\"", "! no chord is named 'mni7' @ mni7", 2},
        {"n \"c'7+5\"", "! mini-notation: unexpected character @ +5\""},
        {"n \"c'\"", "! mini-notation: a chord name belongs after ' @ '\""},
        {"n \"c'+5\"", "! mini-notation: a chord name belongs after ' @ '+5\""},
        {"n \"c'minor7sharp5flat9x\"", "! mini-notation: chord name too long or too many words @ minor7sharp5flat9x\""},
    };
    expectNotesOf(cases);
}

// Every mode of arp for c'maj (0 4 7) and c'maj'4 (0 4 7 12).
void testArpModes() {
    static const char* const modes[][3] = {
        {"up", "0|4|7", "0|4|7|12"},
        {"down", "7|4|0", "12|7|4|0"},
        {"updown", "0|4|7|4", "0|4|7|12|7|4"},
        {"downup", "7|4|0|4", "12|7|4|0|4|7"},
        {"up&down", "0|4|7|7|4|0", "0|4|7|12|12|7|4|0"},
        {"down&up", "7|4|0|0|4|7", "12|7|4|0|0|4|7|12"},
        {"converge", "0|7|4", "0|12|4|7"},
        {"diverge", "4|7|0", "7|4|12|0"},
        {"disconverge", "0|7|4|7|0", "0|12|4|7|4|12|0"},
        {"pinkyup", "0|7|4|7", "0|12|4|12|7|12"},
        {"pinkyupdown", "0|7|4|7|4|7", "0|12|4|12|7|12|7|12|4|12"},
        {"thumbup", "0|4|0|7", "0|4|0|7|0|12"},
        {"thumbupdown", "0|4|0|7|0|4", "0|4|0|7|0|12|0|7|0|4"},
    };
    for (auto& m : modes)
        for (int k = 1; k <= 2; k++) {
            const std::string code = std::string("arp \"") + m[0] + "\" $ n \"c'maj" + (k == 2 ? "'4" : "") + "\"";
            const std::string got = notesOf(code);
            LEXPECT(got == m[k], "%s: [%s], want [%s]", code.c_str(), got.c_str(), m[k]);
        }
    const std::string of = ": try up, down, updown, converge or pinkyup @ ", unknown = "! no arp mode 'upp'" + of + "upp";
    const std::string three = "! no arp mode '3'" + of + "3", longest = "no arp mode '15_letters_long'" + of;
    LEXPECT(longest.size() - 3 <= 80, "the error about a mode has %zu letters", longest.size() - 3);
    const NotesCase cases[] = {
        // the how-to's; each chord has half a cycle
        {"arp \"<pinkyup down thumbup up>\" $ n \"c'maj e'min\"",
         "0|7|4|7|4|11|7|11|7|4|0|11|7|4|0|4|0|7|4|7|4|11|0|4|7|4|7|11", 4},
        {"arp \"[up down]\" $ n \"c'maj\"", "0|4|0"},  // each mode gives its half of the cycle
        {"n (arp \"thumbup\" \"c'maj'i\")", "4|7|4|12"},
        {"arp \"converge\" $ n \"c'maj'5\"", "0|16|4|12|7"},
        {"arp \"up&down\" $ n \"3\"", "3|3"},
        {"arp \"updown\" $ n \"3 [0,4]\"", "0|4"},  // of one note these modes leave none
        {"arp \"pinkyupdown\" $ n \"3 [0,4]\"", "0|4"},
        {"arp \"thumbup\" $ n \"3 [0,4]\"", "0|4"},
        {"arp \"upp\" $ n \"c'maj\"", unknown.c_str()},
        {"arp \"<up upp>\" $ n \"c'maj\"", unknown.c_str(), 2},
        {"arp \"up [down upp]*2 up\" $ n \"c'maj\"", unknown.c_str()},
        {"arp (slow 2 \"up upp\") $ n \"c'maj\"", unknown.c_str(), 2},
        {"arp \"3\" $ n \"c'maj\"", three.c_str()},
        {"arp \"up\" $ n \"0*300\"", "! arp: more than 256 notes at once @ ?"},
        {"arp \"up&\" $ n \"c'maj\"", "! mini-notation: unexpected character @ &\" $ n \"c'maj\""},
    };
    expectNotesOf(cases);
}

// Values that a range can't count between, and octaves that no int can hold.
void testRangesAndOctaves() {
    static const NotesCase cases[] = {
        {"n \"0 .. 3\"", "0|1|2|3"},
        {"n \"-1 .. c\"", "-1|0"},
        {"n \"2.5 .. 4\"", "2|3|4"},
        {"n \"0 .. ~\"", "! '..' needs a number or a note on each side @ ~"},
        {"n \"~ .. 3\"", "! '..' needs a number or a note on each side @ ~"},
        {"n \"0 .. <3 5>\"", "! '..' needs a number or a note on each side @ <3 5>"},
        {"n \"0 .. [3 5]\"", "! '..' needs a number or a note on each side @ [3 5]"},
        {"n \"1 .. {3 5}%2\"", "! '..' needs a number or a note on each side @ {3 5}%2"},
        {"gain \"0 .. ~\"", "! '..' needs a number or a note on each side @ ~"},
        {"n \"0 .. x\"", "! 'x' is not a note name @ x"},
        {"n \"c10 c0\"", "60|-60"},
        {"n \"c11\"", "! 'c11' is not a note name @ c11"},
        {"n \"c2147483647\"", "! 'c2147483647' is not a note name @ c2147483647"},
        {"n \"c4294967301\"", "! 'c4294967301' is not a note name @ c4294967301"},  // 5, in 32 bits
        {"n \"c99999999999999\"", "! 'c99999999999999' is not a note name @ c99999999999999"},
        {"n \"c000000005\"", "0"},
        {"n \"c4294967301'maj'4\"", "! 'c4294967301' is not a note name @ c4294967301"},
    };
    expectNotesOf(cases);
}

// Patterns that make no events, but would take hours, end with silence or an error.
void testWorkWithoutEvents() {
    const std::string twenty = "'[i,i,i,i,i,i,i,i,i,i,i,i,i,i,i,i,i,i,i,i]";
    std::string seven;
    for (int i = 0; i < 7; i++) seven += twenty;
    const std::string tooMuch = "! the pattern takes too much work @ ?";
    const std::string codes[][2] = {
        {"n \"c'maj'0" + seven + "\"", ""},
        {"n \"c'maj'<0 0>" + seven + "\"", ""},
        {"n \"[c'maj'0" + seven + ", 4]\"", "4"},
        {"n \"c'maj" + seven + "'<~>\"", tooMuch},
        {"n \"c'maj" + seven + "'<~ 4>\"", tooMuch},
        {"n \"[~ ~]*1000000000\"", tooMuch},
        {"s \"<~ ~>*1000000000\"", tooMuch},
        {"fast 1000000000 $ rev $ s \"~\"", tooMuch},
        {"loopAt 1000000000 $ s \"a\"", tooMuch},
        {"chew \"1000000000\" \"0\" $ s \"a\"", tooMuch},
    };
    for (const auto& c : codes) {
        const std::string got = notesOf(c[0]);
        LEXPECT(got == c[1], "%.60s: [%s], want [%s]", c[0].c_str(), got.c_str(), c[1].c_str());
    }
}

// What the parser makes of them, with its text, and that a sounding note names the whole chord.
void testChordNodes() {
    auto tree = [](const std::string& t) {
        if (!parse(t)) return std::string();
        std::string out;
        bool in = true;
        dump(gEdit, findNode(gEdit, gEdit.block[0], Kind::Fn, "n") ? gEdit.at(gEdit.at(gEdit.at(gEdit.block[0]).first).first).next : 0,
             t, SrcRange{0, (int)t.size()}, out, in);
        LEXPECT(in, "%s: a range is out of bounds: %s", t.c_str(), out.c_str());
        return out;
    };
    std::string got = tree("d1 $ n \"c'maj'4*2\"");
    LEXPECT(got == "Mini[\"c'maj'4*2\"] MSeq[c'maj'4*2] MFast[c'maj'4*2] MVoiced[c'maj'4] MWord[c] MWord[maj] MWord[4] MSeq[2] MNum[2]",
            "%s", got.c_str());
    got = tree("d1 $ n \"<c e>'maj*2 e\"");
    LEXPECT(got == "Mini[\"<c e>'maj*2 e\"] MSeq[<c e>'maj*2 e] MVoiced[<c e>'maj*2] MAlt[<c e>] MSeq[c e] MWord[c] MWord[e] "
                   "MFast[maj*2] MWord[maj] MSeq[2] MNum[2] MWord[e]",
            "%s", got.c_str());

    static Event ev[64];
    Error e;
    const std::string t = "d1 $ n \"c'<maj min>'<4 5>\"";
    if (!parse(t)) return;
    const int n = checkProgram(gEdit, e) ? queryPattern(gEdit, gEdit.at(gEdit.block[0]).first, Arc{Q{0, 1}, Q{2, 1}}, ev, 64, e) : -1;
    bool whole = n == 9;
    for (int i = 0; i < n; i++) whole = whole && ev[i].nsrc == 1 && textOf(gEdit, ev[i].src[0], t) == "c'<maj min>'<4 5>";
    LEXPECT(whole, "%d notes, or their step isn't the whole chord: %s", n, e.msg);
    uint16_t steps[8];
    LEXPECT(atomOrder(gEdit, gEdit.block[0], steps, 8) == 1, "a chord is one step");

    char buf[64];
    for (const char* chord : {"c'maj'4", "'min'i", "0'maj'i2'o", "<c e>'<maj min>'<4 5>*2", "-5'maj", "c'min7'd2(3,8)"}) {
        const std::string code = std::string("n \"") + chord + "\"";
        if (!parse("d1 $ " + code)) continue;
        Renderer r(buf, sizeof buf);
        r.expr(gEdit, gEdit.at(gEdit.block[0]).first);
        LEXPECT(code == buf, "%s is written as %s", code.c_str(), buf);
    }
}

// Nodes past the old limit of 4096 work like the others, in the checker too (it keeps a table by node).
void testLargePool() {
    gEdit.setRanges(gRanges);
    gEdit.clear();
    while (gEdit.nodeEnd() < kMaxNodes - 100) gEdit.alloc(Kind::Num);
    Error e;
    const std::string t = "n \"0 <3 c'mni7>\" # s \"a\"";
    const uint16_t block = gEdit.alloc(Kind::Block);
    gEdit.appendChild(block, parseExpr(gEdit, t.c_str(), (int)t.size(), e));
    gEdit.block[0] = block;
    LEXPECT(block > 4096 && checkProgram(gEdit, e), "check: %s", e.msg);
    reset(false);
    LEXPECT(!gS.trial(gEdit, 0, e) && e.node > 4096 && textOf(gEdit, e.node, t) == "c'mni7", "trial: %s at [%s]", e.msg,
            textOf(gEdit, e.node, t).c_str());
    gEdit.clear();
}

// ---- synths in every pattern --------------------------------------------------------

struct SynthHost : TrackerHost {
    std::vector<std::string> files, synths;  // "" = an empty slot
    mutable int looked = 0;  // instrument() calls
    mutable bool asked = false;  // about a synth slot that doesn't exist
    SynthHost() { reset(); }
    void reset() {
        files = {"kick.wav", "bass.wav"};
        synths = {"bass", "", "", "glass_pad", "", "", "", ""};
    }
    int instrumentCount() const override { return (int)files.size(); }
    InstrumentInfo instrument(int i) const override {
        looked++;
        return InstrumentInfo{true, InstrKind::OneShot, 0, files[(size_t)i].c_str()};
    }
    uint8_t volumeStep(int, float) const override { return 50; }
    int synthSlots() const override { return (int)synths.size(); }
    const char* synthName(int slot) const override {
        if (slot < 0 || slot >= synthSlots()) return asked = true, nullptr;
        const std::string& s = synths[(size_t)slot];
        return s.empty() ? nullptr : s.c_str();
    }
} gHost;
// A static mapper needs no constructor at run time (mapping.h); checked where the compiler can.
#if defined(__has_cpp_attribute)
#if __has_cpp_attribute(clang::require_constant_initialization)
[[clang::require_constant_initialization]]
#endif
#endif
TrackerMapper gMap;

void resetMap() {
    gHost.reset();
    gMap.init(&gHost, 44100.0f);
}

int modOf(const Entry& e, TMod m) {  // -1 if absent
    for (int i = 0; i < e.nmods; i++)
        if (e.modId[i] == (uint8_t)m) return e.modVal[i];
    return -1;
}

constexpr float kCycle = 44100.0f;  // samples

// The entries of cycle 0 of "d<slot+1> $ <code>", through gMap.
std::vector<Entry> mapped(int slot, const std::string& code, uint8_t version = 0) {
    std::vector<Entry> out;
    Error e;
    if (!parse("d" + std::to_string(slot + 1) + " $ " + code)) return out;
    LEXPECT(checkProgram(gEdit, e) && trackerCheck(gEdit, slot, e), "%s: %s", code.c_str(), e.msg);
    const int n = queryPattern(gEdit, gEdit.at(gEdit.block[slot]).first, Arc{Q{0, 1}, Q{1, 1}}, gBuf, 256, e);
    LEXPECT(n >= 0, "%s: %s", code.c_str(), e.msg);
    gMap.begin(slot, version);
    for (int i = 0; i < n; i++) {
        if (!(gBuf[i].whole.s == gBuf[i].part.s)) continue;
        const Q len = gBuf[i].whole.e - gBuf[i].whole.s;
        Entry x;
        memset(&x, 0, sizeof x);
        if (gMap.map(gEdit, slot, gBuf[i], kCycle, (float)len.n / (float)len.d * kCycle, x)) out.push_back(x);
    }
    return out;
}

// What a pattern of one event plays: 's' + synth slot, 'i' + instrument, "-" for nothing.
std::string target(int slot, const std::string& code, uint8_t version = 0) {
    const std::vector<Entry> v = mapped(slot, code, version);
    if (v.empty()) return "-";
    return (v[0].kind == EntryKind::Synth ? "s" : v[0].kind == EntryKind::Note ? "i" : "?") + std::to_string(v[0].chan);
}

void testSynthNames() {
    resetMap();
    for (const auto& c : {std::make_pair(0, "s \"syn4\""), std::make_pair(11, "s \"glass_pad\""), std::make_pair(8, "s \"Syn4\"")}) {
        const std::vector<Entry> v = mapped(c.first, c.second);
        LEXPECT(v.size() == 1 && v[0].kind == EntryKind::Synth && v[0].chan == 3 && v[0].note == 60 && v[0].vel == 100 &&
                    v[0].nmods == 0 && v[0].dur == (uint32_t)kCycle,
                "d%d $ %s: %zu entries", c.first + 1, c.second, v.size());
    }
    const std::vector<Entry> chord = mapped(4, "n \"c'min7\" # s \"syn4\"");
    std::vector<int> notes;
    for (const Entry& e : chord) notes.push_back(e.chan == 3 && e.kind == EntryKind::Synth ? e.note : -1);
    std::sort(notes.begin(), notes.end());
    LEXPECT(notes == (std::vector<int>{60, 63, 67, 70}), "c'min7 gives %zu notes", notes.size());
    LEXPECT(mapped(0, "s \"syn4:3\" # note 1.4")[0].note == 64, "note + n, rounded");

    // a synth slot's name that can't play is unknown, as is any other name nothing has
    for (const char* name : {"syn9", "syn5", "syn99999999999", "syn", "syn0", "syn04", "syn4x", "nothing"}) {
        const uint32_t before = gMap.warnings(2).unknownName;
        LEXPECT(target(2, "s \"" + std::string(name) + "\"") == "-" && gMap.warnings(2).unknownName == before + 1 &&
                    !strcmp(gMap.warnings(2).lastUnknown, name),
                "%s isn't unknown", name);
    }
    const uint32_t before = gMap.warnings(15).noSound;
    LEXPECT(target(15, "n \"0\"") == "-" && gMap.warnings(15).noSound == before + 1, "no sound name in d16");

    // synN is always the slot; names that only look like one are ordinary
    gHost.files = {"syn4.wav", "syn5.wav", "syn0.wav", "syn04.wav", "syn4x.wav"};
    gHost.synths[7] = "syn7";
    gMap.instrumentsChanged();
    LEXPECT(target(0, "s \"syn4\"") == "s3" && target(0, "s \"syn5\"") == "-" && target(0, "s \"syn7\"") == "-",
            "synN isn't the slot");
    LEXPECT(target(0, "s \"syn0\"") == "i2" && target(0, "s \"syn04\"") == "i3" && target(0, "s \"syn4x\"") == "i4",
            "syn0, syn04 and syn4x aren't instruments");
    LEXPECT(gMap.warnings(0).clash == 0, "a synN name counts as a clash");
    // the number of slots is the host's
    gHost.synths.resize(6);
    gHost.synths[5] = "late";
    LEXPECT(target(0, "s \"syn6\"") == "s5" && target(0, "s \"syn7\"") == "-", "six synth slots, as the Tracker+ has");
}

void testPatchToken() {
    const struct {
        const char *patch, *want;
    } cases[] = {{"Lead v1.5", "lead_v1.5"}, {"ost-pad.patch", "ost-pad"}, {"OST.PATCH", "ost"}, {".patch", ".patch"},
                 {"a.patch.bak", "a.patch.bak"}, {"A Very Long Patch Name.patch", "a_very_long_pat"}, {"", ""}};
    for (const auto& c : cases) {
        char t[16];
        const int n = patchToken(c.patch, t, sizeof t);
        LEXPECT(!strcmp(t, c.want) && n == (int)strlen(c.want), "%s -> %s, want %s", c.patch, t, c.want);
    }
    char small[4];
    LEXPECT(patchToken("ost-pad.patch", small, sizeof small) == 3 && !strcmp(small, "ost"), "a short buffer: %s", small);
}

void testClash() {
    resetMap();
    for (int i = 0; i < 3; i++) LEXPECT(target(0, "s \"bass*4\"") == "i1", "bass is the instrument");
    LEXPECT(target(0, "s \"BASS\"") == "i1", "BASS is bass");
    const MapWarnings& w = gMap.warnings(0);
    LEXPECT(w.clash == 1 && !strcmp(w.lastClash, "bass") && w.unknownName == 0, "clash %u, last '%s'", w.clash, w.lastClash);
    LEXPECT(target(5, "s \"bass\"") == "i1" && gMap.warnings(5).clash == 1 && w.clash == 1, "each pattern counts its own");
    target(0, "s \"kick glass_pad syn1\"");
    gMap.instrumentsChanged();
    target(0, "s \"bass\"");
    LEXPECT(w.clash == 1, "names without a clash, or the same one again: %u", w.clash);
    gHost.synths[1] = "kick";
    target(0, "s \"kick\"");
    LEXPECT(w.clash == 2 && !strcmp(w.lastClash, "kick"), "another name: %u", w.clash);
    gMap.resetWarnings();
    target(0, "s \"bass\"");
    LEXPECT(w.clash == 1, "after resetWarnings: %u", w.clash);
}

SoundBindings bind(const char* name, int synth) {
    SoundBindings b = {};
    b.count = 1;
    snprintf(b.item[0].name, sizeof b.item[0].name, "%s", name);
    b.item[0].synth = (int8_t)synth;
    return b;
}

void testBindings() {
    resetMap();
    const SoundBindings pad3 = bind("glass_pad", 3), pad5 = bind("glass_pad", 5), bass0 = bind("bass", 0), far = bind("kick", 8);
    gMap.setBindings(0, 1, &pad3);
    gMap.setBindings(0, 2, &pad5);
    gMap.setBindings(0, 7, &bass0);
    gMap.setBindings(0, 6, &far);
    gHost.synths[3] = "other";
    LEXPECT(target(0, "s \"glass_pad\"", 1) == "s3" && target(0, "s \"Glass_Pad\"", 1) == "s3", "bound to slot 3");
    LEXPECT(target(0, "s \"other\"", 1) == "s3", "names that aren't bound still work");
    gHost.synths[3] = "";  // loading
    LEXPECT(target(0, "s \"glass_pad\"", 1) == "s3", "bound to slot 3 while it is empty");
    LEXPECT(target(0, "s \"glass_pad\"", 2) == "s5", "each version has its own");
    LEXPECT(target(0, "s \"glass_pad\"", 3) == "-" && target(0, "s \"glass_pad\"", 200) == "-" &&
                target(1, "s \"glass_pad\"", 1) == "-",
            "bindings of another version or slot");
    LEXPECT(target(0, "s \"bass\"", 7) == "s0" && gMap.warnings(0).clash == 0, "a binding comes before an instrument");
    LEXPECT(target(0, "s \"kick\"", 6) == "i0", "a binding to a slot the host doesn't have");
    SoundBindings tooMany = pad3;  // a wrong count is no reason to read past the table
    tooMany.count = 1000;
    gMap.setBindings(0, 4, &tooMany);
    LEXPECT(target(0, "s \"glass_pad\"", 4) == "s3" && target(0, "s \"nothing\"", 4) == "-", "a count past the table");
    gMap.setBindings(0, 1, nullptr);
    LEXPECT(target(0, "s \"glass_pad\"", 1) == "-", "bindings removed");
    gMap.init(&gHost, 44100.0f);
    LEXPECT(target(0, "s \"glass_pad\"", 2) == "-", "init forgets bindings");
}

void testSynthControls() {
    resetMap();
    LEXPECT(controlCount() <= 64 && libCount() <= 256, "%d controls, %d library entries", controlCount(), libCount());
    std::vector<Entry> v = mapped(0, "s \"syn4\" # macro1 0.5 # pan 0 # room 1 # delay 0.25");
    LEXPECT(v.size() == 1 && v[0].nmods == 4 && modOf(v[0], TMod::Macro1) == 32768 && modOf(v[0], TMod::Pan) == 0 &&
                modOf(v[0], TMod::Reverb) == 100 && modOf(v[0], TMod::Delay) == 25,
            "macro1, pan, room, delay: %d mods", v.empty() ? -1 : v[0].nmods);
    v = mapped(0, "s \"syn4\" # macro1 0 # macro2 0.2 # macro3 0.4 # macro4 0.6 # macro5 1 # macro6 7 # pan 1 # room 0 # delay 0");
    const int want[6] = {0, 13107, 26214, 39321, 65535, 65535};
    for (int k = 0; k < 6; k++)
        LEXPECT(modOf(v[0], (TMod)((int)TMod::Macro1 + k)) == want[k], "macro%d is %d, want %d", k + 1,
                modOf(v[0], (TMod)((int)TMod::Macro1 + k)), want[k]);
    LEXPECT(v[0].nmods == 9 && gMap.warnings(0).droppedMods == 0 && gMap.warnings(0).ignored == 0, "all nine fit");

    // level and length, as upstream's MIDI notes
    const struct {
        const char* code;
        int vel;
    } vols[] = {{"gain 1", 100}, {"gain 0.9", 66}, {"gain 2", 127}, {"gain 0", 0}, {"velocity 0.5", 50}, {"amp 0.2", 50}, {"amp 0.4", 100}};
    for (const auto& c : vols) {
        v = mapped(0, std::string("s \"syn4\" # ") + c.code);
        LEXPECT(v.size() == 1 && v[0].vel == c.vel, "%s: vel %d, want %d", c.code, v.empty() ? -1 : v[0].vel, c.vel);
    }
    LEXPECT(mapped(0, "s \"syn4*2\" # legato 0.5")[0].dur == (uint32_t)(kCycle / 4), "legato");
    LEXPECT(mapped(0, "s \"syn4\" # sustain 0.1")[0].dur == (uint32_t)(44100.0f * 0.1f), "sustain");
    LEXPECT(mapped(0, "s \"syn4\" # note 100")[0].note == 127 && mapped(0, "s \"syn4\" # note (-100)")[0].note == 0, "range");
    LEXPECT(gMap.warnings(0).ignored == 0, "a control that works counts as ignored");

    // controls with no effect: the note plays without them
    const struct {
        const char *code, *name;
        EntryKind kind;
    } none[] = {{"s \"syn4\" # cutoff 800", "cutoff", EntryKind::Synth},   {"s \"syn4\" # lpf 800", "cutoff", EntryKind::Synth},
                {"s \"syn4\" # hpf 800", "hpf", EntryKind::Synth},         {"s \"syn4\" # crush 4", "crush", EntryKind::Synth},
                {"s \"syn4\" # speed 0", "speed", EntryKind::Synth},       {"s \"syn4\" # size 1", "size", EntryKind::Synth},
                {"s \"syn4\" # voices 2", "voices", EntryKind::Synth},     {"s \"syn4\" # delayfb 1", "delayfeedback", EntryKind::Synth},
                {"loopAt 1 $ s \"syn4\"", "speed", EntryKind::Synth},      {"s \"kick\" # macro1 1", "macro1", EntryKind::Note},
                {"s \"kick\" # macro6 1", "macro6", EntryKind::Note}};
    for (const auto& c : none) {
        gMap.resetWarnings();
        v = mapped(9, c.code);
        const MapWarnings& w = gMap.warnings(9);
        LEXPECT(v.size() == 1 && v[0].kind == c.kind && v[0].nmods == 0 && w.ignored == 1 && !strcmp(w.lastIgnored, c.name),
                "%s: %zu entries, ignored %u, last '%s'", c.code, v.size(), w.ignored, w.lastIgnored);
    }
    mapped(9, "s \"syn4*3\" # cutoff 800 # shape 1");
    LEXPECT(gMap.warnings(9).ignored == 1 + 6, "counted for every note and control: %u", gMap.warnings(9).ignored);
}

void testNoMidi() {
    resetMap();
    Error e;
    for (int slot = 0; slot < kSlots; slot++) {
        const std::string d = "d" + std::to_string(slot + 1) + " $ ";
        for (const char* code : {"s \"kick\" # cutoff 800", "s \"syn4\" # macro1 (range 0.2 0.8 sine)"})
            LEXPECT(parse(d + code) && checkProgram(gEdit, e) && trackerCheck(gEdit, slot, e), "%s%s: %s", d.c_str(), code, e.msg);
        LEXPECT(target(slot, "s \"kick\" # cutoff 800") == "i0", "d%d: kick", slot + 1);
        for (const char* ctl : {"ccn", "ccv", "midichan", "midibend", "progNum", "miditouch"}) {
            Error te;
            const std::string want = "tracker mode: '" + std::string(ctl) + "' isn't available: tracker-live has no MIDI output";
            LEXPECT(parse(d + "s \"syn4\" # " + ctl + " 1") && checkProgram(gEdit, e) && !trackerCheck(gEdit, slot, te) &&
                        want == te.msg && te.node,
                    "d%d %s: '%s'", slot + 1, ctl, te.msg);
        }
    }
}

// Names are looked up in the instrument list once, however many the session has seen.
void testNameCache() {
    resetMap();
    auto lookups = [&](const std::string& name) {
        const int before = gHost.looked;
        target(0, "s \"" + name + "\"");
        return gHost.looked - before;
    };
    lookups("kick");
    int kicks = 0, again = 0;
    for (int i = 0; i < 300; i++) {
        const std::string name = "new" + std::to_string(i);
        lookups(name);
        again += lookups(name);
        kicks += lookups("kick") - 1;  // map() reads the instrument it plays
    }
    LEXPECT(again == 0, "a new name is looked up %d more times after 300", again);
    LEXPECT(kicks == 0, "a name in use is looked up %d times again", kicks);

    // nothing from before a change stays
    gHost.files = {"new299.wav", "new298.wav", "new0.wav"};
    gMap.instrumentsChanged();
    LEXPECT(target(0, "s \"new299\"") == "i0" && target(0, "s \"new298\"") == "i1" && target(0, "s \"new0\"") == "i2" &&
                target(0, "s \"kick\"") == "-",
            "after instrumentsChanged");
    gHost.synths[6] = "kick";  // no call for this one
    LEXPECT(target(0, "s \"kick\"") == "s6", "a patch loaded under a name that was unknown");
    gHost.synths[6] = "snare";
    LEXPECT(target(0, "s \"kick\"") == "-" && target(0, "s \"snare\"") == "s6", "another patch in the same slot");
}

struct TagVoice : Voice {
    struct On {
        Entry e;
        int slot;
        uint32_t at;
        int offs, offAt;
        bool offOk;
    };
    std::vector<On> on;
    uint32_t now = 0;
    uint16_t noteOn(int slot, const Entry& e, uint32_t) override {
        on.push_back(On{e, slot, now, 0, -1, true});
        return (uint16_t)(on.size() - 1);
    }
    void noteOff(int slot, uint8_t chan, uint8_t note, uint8_t, uint16_t tag) override {
        On& o = on[tag];
        o.offs++;
        o.offAt = (int)now;
        o.offOk = o.slot == slot && o.e.chan == chan && o.e.note == note;
    }
    void allOff() override {}
    int count(EntryKind k) const {
        int n = 0;
        for (const On& o : on) n += o.e.kind == k;
        return n;
    }
};

// Plays gS into `v` with the real mapper from cycle 0.
void startMapped() {
    resetMap();
    gLive.setRanges(nullptr);
    gLive.clear();
    gS.init(&gLive, gBuf, 256, &gMap, gStorage);
}
void playTo(Q cycle, TagVoice& v) {
    const uint32_t end = (uint32_t)(gS.sampleAt(cycle) / kBlockSamples);
    for (; gS.block() < end; gS.tick(v)) {
        gS.update();
        v.now = gS.block();
    }
}

// Sample notes of a pattern cut each other as before; synth notes neither cut nor are cut.
void testSynthChords() {
    for (int players : {0, 1, 3}) {
        startMapped();
        gS.setSlotPlayers(players);
        // in each half cycle: one sample, a chord of four, four more samples
        if (!evaluate("d3 $ stack [s \"kick*2\", n \"c'min7*2\" # s \"syn4\" # legato 0.5, "
                      "n \"[0,1,2,3]*2\" # s \"kick\" # legato 0.8]", 2))
            return;
        TagVoice v;
        playTo(Q{5, 1}, v);  // cycles 1 to 4
        LEXPECT(v.count(EntryKind::Synth) == 32, "players %d: %d synth notes, want 32", players, v.count(EntryKind::Synth));
        LEXPECT(v.count(EntryKind::Note) == (players ? 8 : 40), "players %d: %d sample notes", players, v.count(EntryKind::Note));
        int bad = 0;
        for (const TagVoice::On& o : v.on) {
            if (o.e.kind != EntryKind::Synth) continue;
            const int want = (int)(((int64_t)o.e.block * kBlockSamples + o.e.offset + o.e.dur) / kBlockSamples);
            bad += o.offs != 1 || !o.offOk || o.offAt != want;
        }
        LEXPECT(bad == 0, "players %d: %d synth notes without their own noteOff at their end", players, bad);
    }
    // only `voices` of the samples count what is left of a sample chord, with synth notes among them
    startMapped();
    gS.setSlotPlayers(3);
    if (!evaluate("d1 $ stack [n \"0\" # s \"kick\" # voices 2, s \"syn4\", n \"1\" # s \"kick\" # voices 2, s \"syn1\", "
                  "n \"2\" # s \"kick\" # voices 2]", 0))
        return;
    TagVoice v;
    playTo(Q{2, 1}, v);
    std::string order;
    for (const TagVoice::On& o : v.on) order += (o.e.kind == EntryKind::Synth ? "s" : "i") + std::to_string(o.e.note) + " ";
    LEXPECT(order == "s60 i61 s60 i62 ", "two of three samples and both synths: %s", order.c_str());
}

// More notes held at once than upstream's 8.
void testPendingOffs() {
    startMapped();
    if (!evaluate("d1 $ n \"[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]\" # s \"syn4\" # legato 0.9", 0)) return;
    TagVoice v;
    playTo(Q{2, 1}, v);
    int bad = 0;
    for (const TagVoice::On& o : v.on) bad += o.offs != 1 || o.offAt <= (int)o.at + 100;
    LEXPECT(v.on.size() == 16 && bad == 0, "%zu notes, %d with an early noteOff", v.on.size(), bad);
}

int endOf(const Entry& e) { return (int)(((int64_t)e.block * kBlockSamples + e.offset + e.dur) / kBlockSamples); }

// The synth notes of `code` in d1 up to cycle 6: "start-length " in blocks, length -1 if still held.
std::string synthLengths(const std::string& code, int players, TagVoice& v) {
    startMapped();
    gS.setSlotPlayers(players);
    if (!evaluate(("d1 $ " + code).c_str(), 0)) return "";
    playTo(Q{6, 1}, v);
    std::string out;
    for (const TagVoice::On& o : v.on)
        if (o.e.kind == EntryKind::Synth)
            out += std::to_string(o.at) + "-" + std::to_string(o.offs ? o.offAt - (int)o.at : -1) + " ";
    return out;
}

// How many samples of `v` (one slot) have a wrong noteOff. A start leaves the newest `voices` - 1 of those still
// ringing and cuts the rest (`cut` counts them). One that isn't cut ends when planned, a cut one at any time after.
int wrongSampleOffs(const TagVoice& v, int players, int& cut) {
    std::vector<const TagVoice::On*> s;
    for (const TagVoice::On& o : v.on)
        if (o.e.kind == EntryKind::Note) s.push_back(&o);
    std::vector<int> cutAt(s.size(), -1);
    cut = 0;
    for (size_t i = 0; i < s.size(); i++) {
        int others = std::min((int)s[i]->e.voices, players) - 1;
        for (size_t j = i; j-- > 0;)  // the newest first
            if (cutAt[j] < 0 && endOf(s[j]->e) > (int)s[i]->at && others-- <= 0) cutAt[j] = (int)s[i]->at, cut++;
    }
    int bad = 0;
    for (size_t i = 0; i < s.size(); i++) {
        const int end = endOf(s[i]->e);
        if (end >= (int)gS.block()) bad += cutAt[i] < 0 && s[i]->offs != 0;
        else bad += s[i]->offs != 1 || !s[i]->offOk || (cutAt[i] < 0 ? s[i]->offAt != end : s[i]->offAt < cutAt[i]);
    }
    return bad;
}

// A long sample isn't released because short ones came and went.
void testSampleOffs() {
    const struct {
        const char* code;
        bool cuts;  // some samples are cut by later ones
    } cases[] = {{"stack [s \"bass\" # sustain 1.5 # voices 3, s \"kick*16\" # sustain 0.03 # voices 3]", false},
                 {"stack [s \"bass\" # sustain 1.5 # voices 3, s \"kick*8\" # sustain 0.05 # voices 3, s \"syn1\"]", false},
                 {"stack [s \"bass\" # sustain 1 # voices 2, s \"kick*8\" # sustain 0.05 # voices 2]", false},
                 {"s \"kick*32\" # sustain \"0.03 1.5 0.05 3 0.2 1 0.01\" # voices \"3 2 3 1 3\"", true},
                 {"s \"kick*32\" # sustain \"2 0.01 0.1 0.15 0.12\" # voices 3", true}};
    for (const auto& c : cases)
        for (int players : {3, 4}) {
            TagVoice v;
            synthLengths(c.code, players, v);
            int cut = 0;
            const int bad = wrongSampleOffs(v, players, cut);
            LEXPECT(v.count(EntryKind::Note) > 40 && bad == 0 && (cut > 0) == c.cuts, "%d players, %s: %d of %d noteOffs wrong, %d cut",
                    players, c.code, bad, v.count(EntryKind::Note), cut);
        }
}

// Held samples never end a synth note of the same pattern early, nor the other way round.
void testOffsOfMixedPattern() {
    const char* const chord16 = "n \"[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]\" # s \"syn1\" # legato 0.9";
    const struct {
        const char *synths, *samples;
    } cases[] = {{"s \"syn1\"", "s \"kick*16\" # sustain 3"},
                 {"n \"c'maj\" # s \"syn1\"", "s \"kick*16\" # sustain 2"},
                 {"s \"syn1\"", "s \"kick*8\" # legato 20"},
                 {chord16, "s \"kick*8\" # legato 0.5"},
                 {chord16, "s \"kick*8\" # sustain \"3 3 3 3 3 3 3 0.05\""}};
    for (const auto& c : cases)
        for (int players : {3, 4}) {
            TagVoice alone, both;
            const std::string want = synthLengths(c.synths, players, alone);
            const std::string got = synthLengths("stack [" + std::string(c.synths) + ", " + c.samples + "]", players, both);
            LEXPECT(!want.empty() && got == want, "%d players, synth notes with %s: %s\n  without: %s", players, c.samples, got.c_str(),
                    want.c_str());
            int cut;
            const int bad = wrongSampleOffs(both, players, cut);
            LEXPECT(both.count(EntryKind::Note) >= 40 && bad == 0, "%d players, %s: %d of %d noteOffs wrong", players, c.samples, bad,
                    both.count(EntryKind::Note));
        }
}

// Synth notes behind samples that wait for the cap start late, but they start.
void testCapKeepsSynths() {
    startMapped();
    gS.setSlotPlayers(3);
    for (int slot = 0; slot < kSlots; slot++)
        if (!evaluate(("d" + std::to_string(slot + 1) + " $ stack [n \"[0,1,2]\" # s \"kick\" # voices 3, n \"c'maj\" # s \"syn4\"]").c_str(), slot))
            return;
    TagVoice v;
    playTo(Q{5, 1}, v);
    int most = 0;
    for (const TagVoice::On& o : v.on)
        if (o.e.kind == EntryKind::Synth) most = std::max(most, (int)(o.at - o.e.block));
    LEXPECT(v.count(EntryKind::Synth) == 192, "%d of 192 synth notes", v.count(EntryKind::Synth));
    LEXPECT(most <= 8, "a synth note %d blocks late", most);
}

// Notes that a stalled main loop queues too late are dropped, synths too, also in a slot the cap held back, and
// where notes of a replaced pattern were waiting before.
void testStallDropsSynths() {
    startMapped();
    gS.setSlotPlayers(3);
    gS.setNoteStartCap(1);
    const char* const text = "d1 $ stack [n \"[0,1]*16\" # s \"kick\" # voices 3, s \"syn4*16\"]";
    if (!evaluate(text, 0, 1)) return;
    static TagVoice v;
    v = TagVoice();
    playTo(Q{4, 1} - Q{1, 32}, v);  // cycle 4 is in the ring already
    LEXPECT(gS.stats().capped > 0 && gS.stats().dropped == 0 && gS.horizon(0) > (Q{4, 1}), "the cap holds notes back");
    const size_t before = v.on.size();
    if (!evaluate(text, 0, 2)) return;
    gS.update(
        [] {  // the interrupt goes on for 60 blocks while update() works
            for (static int n = 60; n > 0; n--) v.now = gS.block(), gS.tick(v);
            return (uint32_t)0;
        },
        1);
    playTo(Q{5, 1}, v);
    int most = 0, fresh = 0;
    for (size_t i = before; i < v.on.size(); i++) {
        if (v.on[i].e.kind != EntryKind::Synth) continue;
        most = std::max(most, (int)(v.on[i].at - v.on[i].e.block));
        fresh += v.on[i].e.pad[0] == 2;
    }
    LEXPECT(gS.stats().dropped > 0 && most <= 8, "after a stall: %u dropped, a synth note %d blocks late", gS.stats().dropped, most);
    LEXPECT(fresh >= 13 && fresh < 16, "%d of 16 synth notes in the cycle of the stall", fresh);
}

// The cap on sample starts per block is shared by all 16 patterns; synth notes don't count.
void testStartCap() {
    startMapped();
    for (int slot = 0; slot < kSlots; slot++)
        if (!evaluate(("d" + std::to_string(slot + 1) + " $ stack [s \"syn4\", s \"kick\"]").c_str(), slot)) return;
    TagVoice v;
    playTo(Q{3, 1}, v);
    std::map<uint32_t, int> perBlock;
    int synthLate = 0, most = 0;
    for (const TagVoice::On& o : v.on) {
        if (o.e.kind == EntryKind::Synth) synthLate += o.at != o.e.block;
        else most = std::max(most, ++perBlock[o.at]);
    }
    LEXPECT(v.on.size() == 64 && most == 4 && perBlock.size() == 8 && synthLate == 0,
            "%zu notes, up to %d samples in a block, %zu blocks, %d synths late", v.on.size(), most, perBlock.size(), synthLate);
}

// Samples that wait for the start cap, and the synth notes behind them, don't start after a hush.
void testHushDropsWaiting() {
    startMapped();
    gS.setSlotPlayers(3);
    gS.setNoteStartCap(1);
    for (int slot = 0; slot < 4; slot++)
        if (!evaluate(("d" + std::to_string(slot + 1) + " $ stack [s \"[kick,kick]\" # voices 3, s \"syn4\"]").c_str(), slot)) return;
    TagVoice v;
    for (; gS.stats().capped == 0 && gS.block() < 2000; gS.tick(v)) gS.update();
    const size_t before = v.on.size();
    LEXPECT(before > 0 && before < 12, "%zu of 12 notes before the hush: some have to wait", before);
    gS.hush();
    playTo(Q{9, 2}, v);
    LEXPECT(v.on.size() == before, "%zu notes from before the hush started after it", v.on.size() - before);
    if (!evaluate("d1 $ s \"kick\"", 0)) return;  // at 5
    playTo(Q{6, 1}, v);
    LEXPECT(v.on.size() == before + 1, "a pattern evaluated after the hush plays");
}

// Playing, queued and fallback patterns each keep the synth their name was bound to.
void testBindingsFollowVersion() {
    startMapped();
    const SoundBindings first = bind("pad", 1), second = bind("pad", 2), third = bind("pad", 4);
    gMap.setBindings(0, 1, &first);
    gMap.setBindings(0, 2, &second);
    gMap.setBindings(0, 3, &third);
    const std::string late = "$ n \"<0 0 0 0 0 c'mni7>\" # s \"pad\"";
    if (!evaluate("d1 $ s \"pad\"", 0, 1)) return;
    TagVoice v;
    playTo(Q{11, 2}, v);
    if (!evaluate(("d1 " + late).c_str(), 0, 2)) return;  // at 6, fails at 11
    playTo(Q{21, 2}, v);
    if (!evaluate("jumpIn 1 2 $ s \"pad\"", 0, 3)) return;  // at 13
    playTo(Q{15, 1}, v);
    std::string chans;
    for (const TagVoice::On& o : v.on) chans += std::to_string(o.e.chan);
    LEXPECT(chans == "11111" "22222" "11" "44", "cycles 1 to 14 played synths %s", chans.c_str());
    LEXPECT(gS.errorVersion(0) == 2, "version 2 didn't fail");
}

}  // namespace

void testLive(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    LEXPECT(sizeof(Node) == 16 && sizeof(Entry) == 48 && sizeof(LitRecord) == 16, "sizes: Node %zu Entry %zu LitRecord %zu",
            sizeof(Node), sizeof(Entry), sizeof(LitRecord));
    testNamedNodes();
    testNodeTexts();
    testGoldenRanges();
    testWholeText();
    testRangeTable();
    testCheckError();
    testLitRecord();
    testVersions();
    testDurBlocks();
    testTrial();
    testTrialTiming();
    testTrialNotTooStrict();
    testLateFailure();
    testFallbackTrigger();
    testFallbackFailsToo();
    testFailureWhileQueued();
    testStallBeforeFallbackQueues();
    testSilenceAndHush();
    testReplacedBeforeSwitch();
    testReclaimStrings();
    testLiveStringsFull();
    testReclaimKeepsWaiting();
    testReusedIdSound();
    testLongSession();
    testLongSessionOfChords();
    testChordModifiers();
    testChordNames();
    testChordNodes();
    testArpModes();
    testRangesAndOctaves();
    testWorkWithoutEvents();
    testLargePool();
    LEXPECT(gVoice.wrongBegin == 0, "%d notes mapped with another version's begin()", gVoice.wrongBegin);
    testSynthNames();
    testPatchToken();
    testClash();
    testBindings();
    testSynthControls();
    testNoMidi();
    testNameCache();
    testSynthChords();
    testPendingOffs();
    testSampleOffs();
    testOffsOfMixedPattern();
    testStartCap();
    testCapKeepsSynths();
    testStallDropsSynths();
    testHushDropsWaiting();
    testBindingsFollowVersion();
    LEXPECT(!gHost.asked, "the host was asked about a synth slot it doesn't have");
    printf("live: %s\n", fail == f0 ? "ok" : "FAILED");
}
