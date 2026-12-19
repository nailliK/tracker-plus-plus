// SPDX-License-Identifier: GPL-3.0-or-later
// tracker-live additions to the engine: source ranges, lit records, trial runs, the fallback to the
// last working pattern, and string reuse.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
        return true;
    }
    void begin(int) override { calls++; }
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
    std::vector<Played> notes;
    uint16_t noteOn(int slot, const Entry& e, uint32_t) override {
        versions.push_back(e.pad[0]);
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
    testLargePool();
    printf("live: %s\n", fail == f0 ? "ok" : "FAILED");
}
