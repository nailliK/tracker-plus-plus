// SPDX-License-Identifier: GPL-3.0-or-later
// tracker-live additions to the engine: source ranges and lit records.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "check.h"
#include "golden.h"
#include "library.h"
#include "parse.h"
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

struct LiveMapper : Mapper {
    uint32_t dur = 0;
    bool map(const Program&, int, const Event&, float, float, Entry& out) override {
        out.dur = dur;
        return true;
    }
} gMapper;

struct LiveVoice : Voice {
    std::vector<uint8_t> versions;  // of the entries played
    uint16_t noteOn(int, const Entry& e, uint32_t) override {
        versions.push_back(e.pad[0]);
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
    printf("live: %s\n", fail == f0 ? "ok" : "FAILED");
}
