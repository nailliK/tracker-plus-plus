// Tracker Cycles. Copyright (C) 2026 CyopStudio and Tracker Cycles contributors.
// GPL-3.0-or-later, with an additional permission for Polyend Tracker CE (tidal/LICENSE).
// Core tests: parse/render round trips, fixity, type checking, refinement.
#include <stdio.h>
#include <string.h>

#include <string>
#include <vector>

#include <math.h>
#include <stdlib.h>

#include <algorithm>
#include <map>
#include <set>
#include <sstream>

#include "check.h"
#include "fakes.h"
#include "engine.h"
#include "golden.h"
#include "library.h"
#include "parse.h"
#include "render.h"
#include "types.h"

using namespace tc;

static int gFail = 0, gPass = 0;
static fake::Prog gProg;
static fake::Prog gProg2;

#define EXPECT(cond, ...)                          \
    do {                                           \
        if (cond) {                                \
            gPass++;                               \
        } else {                                   \
            gFail++;                               \
            printf("FAIL %s:%d: ", __FILE__, __LINE__); \
            printf(__VA_ARGS__);                   \
            printf("\n");                          \
        }                                          \
    } while (0)

static bool render(Program& p, uint16_t root, char* out, int cap) {
    Renderer r(out, cap);
    out[0] = 0;
    r.expr(p, root);
    return !r.overflow();
}

// Structural equality of two subtrees (kind, flags, payload, children).
static bool sameTree(const Program& a, uint16_t x, const Program& b, uint16_t y) {
    if (!x || !y) return x == y;
    const Node& m = a.at(x);
    const Node& n = b.at(y);
    if (m.kind != n.kind || m.flags != n.flags) return false;
    bool strA = m.kind == Kind::MWord || m.kind == Kind::MChord;
    if (strA) {
        if (strcmp(a.str((int)m.a), b.str((int)n.a)) != 0 || m.b != n.b) return false;
    } else if (m.a != n.a || m.b != n.b) {
        return false;
    }
    uint16_t cx = m.first, cy = n.first;
    while (cx && cy) {
        if (!sameTree(a, cx, b, cy)) return false;
        cx = a.at(cx).next;
        cy = b.at(cy).next;
    }
    return !cx && !cy;
}

// parse(in) renders as `expect` (in if null), and the render parses back
// to the same tree.
static void roundTrip(const char* in, const char* expect = nullptr) {
    if (!expect) expect = in;
    gProg.clear();
    Error e;
    uint16_t r = parseExpr(gProg, in, (int)strlen(in), e);
    if (!r) {
        EXPECT(false, "parse '%s': %s (pos %d)", in, e.msg, e.pos);
        return;
    }
    char out[1024];
    render(gProg, r, out, sizeof out);
    EXPECT(strcmp(out, expect) == 0, "render '%s'\n   got '%s'\n  want '%s'", in, out, expect);
    gProg2.clear();
    Error e2;
    uint16_t r2 = parseExpr(gProg2, out, (int)strlen(out), e2);
    EXPECT(r2 && sameTree(gProg, r, gProg2, r2), "reparse of '%s' differs (%s)", out, e2.msg);
}

static void parseFails(const char* in, const char* msgPart) {
    gProg.clear();
    Error e;
    uint16_t r = parseExpr(gProg, in, (int)strlen(in), e);
    EXPECT(!r && e.failed && strstr(e.msg, msgPart), "expected parse error '%s' for '%s', got '%s'",
           msgPart, in, r ? "(success)" : e.msg);
}

// Check `code` as block d1. If errPart is set, expect an error containing it.
static void typeCheck(const char* code, const char* errPart = nullptr) {
    char file[512];
    snprintf(file, sizeof file, "d1 $ %s\n", code);
    gProg.clear();
    Error e;
    if (!parseFile(gProg, file, (int)strlen(file), e)) {
        EXPECT(false, "parse '%s': %s", code, e.msg);
        return;
    }
    Error ce;
    bool ok = checkBlock(gProg, 0, ce);
    if (errPart)
        EXPECT(!ok && strstr(ce.msg, errPart), "expected type error '%s' for '%s', got '%s'",
               errPart, code, ok ? "(ok)" : ce.msg);
    else
        EXPECT(ok, "type error for '%s': %s", code, ce.msg);
}

// Rational fast paths (qtime.h) against a straightforward 128-bit reference:
// exact when the result fits 32 bits, otherwise flagged as overflow (never a
// silently wrong value).
static bool refQ(__int128 n, __int128 d, Q& out) {
    if (d == 0) return false;
    if (d < 0) n = -n, d = -d;
    __int128 a = n < 0 ? -n : n, b = d;
    while (b) {
        __int128 t = a % b;
        a = b;
        b = t;
    }
    if (a > 1) n /= a, d /= a;
    if (n > INT32_MAX || n < INT32_MIN || d > INT32_MAX) return false;
    out = Q{(int32_t)n, (int32_t)d};
    return true;
}
static void testRationals() {
    uint64_t seed = 12345;
    auto rnd = [&]() {
        seed = seed * 6364136223846793005ull + 1442695040888963407ull;
        return (uint32_t)(seed >> 33);
    };
    const int32_t edge[] = {0, 1, -1, 2, 3, 4, 7, 12, 16, 48, 65536, 1 << 30, INT32_MAX, INT32_MIN, -INT32_MAX};
    auto pick = [&](bool den) -> int32_t {
        uint32_t r = rnd() % 4;
        int32_t v;
        if (r == 0) v = edge[rnd() % (sizeof edge / sizeof edge[0])];
        else if (r == 1) v = (int32_t)(rnd() % 33) - 16;
        else if (r == 2) v = (int32_t)(rnd() % 2001) - 1000;
        else v = (int32_t)rnd();
        if (den) {
            if (v == INT32_MIN) v = INT32_MAX;
            v = v < 0 ? -v : v;
            if (v == 0) v = 1;
        }
        return v;
    };
    int bad = 0, exact = 0;
    for (int i = 0; i < 200000 && bad < 5; i++) {
        Q a, b;
        if (!refQ(pick(false), pick(true), a) || !refQ(pick(false), pick(true), b)) continue;
        for (int op = 0; op < 5; op++) {
            Q want{0, 1};
            bool fits;
            switch (op) {
                case 0: fits = refQ((__int128)a.n * b.d + (__int128)b.n * a.d, (__int128)a.d * b.d, want); break;
                case 1: fits = refQ((__int128)a.n * b.d - (__int128)b.n * a.d, (__int128)a.d * b.d, want); break;
                case 2: fits = refQ((__int128)a.n * b.n, (__int128)a.d * b.d, want); break;
                case 3: fits = refQ((__int128)a.n * b.d, (__int128)a.d * b.n, want); break;
                default: fits = true; break;
            }
            qOverflowFlag() = false;
            Q got = op == 0 ? a + b : op == 1 ? a - b : op == 2 ? a * b : op == 3 ? a / b : Q{0, 1};
            bool over = qOverflow();
            if (op < 4 && got.d > kQLazyMax && (qnorm(got).n != got.n || qnorm(got).d != got.d))
                bad++, printf("FAIL q op %d: %d/%d unreduced over the lazy limit\n", op, got.n, got.d);
            got = qnorm(got);
            if (op == 4) {
                __int128 fl = a.n >= 0 ? a.n / a.d : -((-(__int128)a.n + a.d - 1) / a.d);
                if (qfloor(a) != (int64_t)fl) bad++, printf("FAIL qfloor %d/%d\n", a.n, a.d);
                continue;
            }
            if (fits && !over && got == want) exact++;
            else if (!fits && over) exact++;
            else if (fits && over) {
                // allowed only when an intermediate overflows 64 bits
                __int128 x = (__int128)a.n * b.d, y = (__int128)b.n * a.d;
                __int128 s = op == 0 ? x + y : x - y;
                if (op > 1 || (s <= INT64_MAX && s >= INT64_MIN)) {
                    bad++;
                    printf("FAIL q op %d: %d/%d, %d/%d flagged overflow, want %d/%d\n", op, a.n, a.d, b.n, b.d, want.n,
                           want.d);
                }
            } else {
                bad++;
                printf("FAIL q op %d: %d/%d, %d/%d -> %d/%d (over %d), want %d/%d (fits %d)\n", op, a.n, a.d, b.n,
                       b.d, got.n, got.d, over, want.n, want.d, fits);
            }
        }
    }
    qOverflowFlag() = false;
    EXPECT(bad == 0, "rationals: %d mismatches", bad);
    EXPECT(exact > 500000, "rationals: only %d checks", exact);
}

static void testRoundTrips() {
    // expressions
    roundTrip("s \"bd*2 [sd cp]\"");
    roundTrip("fast 2 $ s \"bd sd\"");
    roundTrip("fast 2 (s \"bd sd\")");
    roundTrip("every 4 (fast 2) $ s \"bd sd\" # n \"1 2\"");
    roundTrip("jux rev $ s \"bd*2\" # speed 2");
    roundTrip("s \"bd\" # gain 0.8 # pan sine");
    roundTrip("n (\"0 2\" + \"<12 7>\") # s \"superpiano\"");
    roundTrip("(0.25 ~>) $ s \"bd\"");
    roundTrip("off 0.25 (# crush 4) $ s \"bd\"");
    roundTrip("stack [s \"bd*2\", s \"hh*3\"]");
    roundTrip("(rev . fast 2) $ s \"bd sd\"");
    roundTrip("every 3 (rev . fast 2) $ s \"bd\"");
    roundTrip("slow (1/8) $ s \"bd\"");
    roundTrip("n (-12) # s \"x\"");
    roundTrip("s \"bd\" # n 1 + n 2");
    roundTrip("0.25 <~ s \"bd\" # n 1");
    roundTrip("sometimesBy 0.3 (# speed \"2\") $ s \"bd*8\"");
    roundTrip("whenmod 8 6 rev $ n \"0 .. 7\" # s \"arpy\"");
    // normalisation: redundant parens dropped, spacing canonical
    roundTrip("(fast 2) $ s \"bd\"", "fast 2 $ s \"bd\"");
    roundTrip("fast  2  $s \"bd   sd\"", "fast 2 $ s \"bd sd\"");
    roundTrip("(s \"bd\" # n 1) # gain 1", "s \"bd\" # n 1 # gain 1");
    roundTrip("s \"bd\" # (n 1 # gain 1)");  // right-nested needs parens (infixl)
    roundTrip("fast 2 $ rev $ s \"bd\"");
    // mini-notation
    roundTrip("s \"bd? sd*<2 3> [hh hh, cp] <a b>!2\"");
    roundTrip("s \"bd(3,8) sd(<3 5>,8,2)\"");
    roundTrip("s \"bd _ _ ~ sd _\"");
    roundTrip("s \"bd ! ! sd\"");
    roundTrip("s \"bd@3 sd@1.5\"");
    roundTrip("s \"{bd sd hh, cp arpy}%4\"");
    roundTrip("s \"[bd | sd | hh]\"");
    roundTrip("s \"bd sd . hh hh hh\"");
    roundTrip("s \"bd:3 sd:12\"");
    roundTrip("s \"bd*2!2\"");
    roundTrip("s \"bd(3,8)?\"");
    roundTrip("s \"bd?0.8\"");
    roundTrip("n \"c e g\"");
    roundTrip("n \"c'maj e'min9'i2'o\"");
    roundTrip("n \"0 .. 7\"");
    roundTrip("n \"c .. e\"");
    roundTrip("n \"-1 0.5 -0.25\"");
    roundTrip("s \"bd, hh*2\"", "s \"[bd, hh*2]\"");
    roundTrip("s \"bd/2 sd*[2 3]\"");
    // editor holes survive save/load
    roundTrip("fast ?? $ s ??");
    roundTrip("s \"bd\" # ??");
}

static void testParseErrors() {
    parseFails("fast 2 $ foo \"bd\"", "unknown or unsupported function 'foo'");
    parseFails("rev . fast 2 # speed 2", "can't mix");
    parseFails("s \"bd\" # speed 2 . rev", "can't mix");
    parseFails("\\x -> x", "lambdas");
    parseFails("s \"bd", "unterminated string");
    parseFails("s \"bd [sd\"", "unclosed bracket");
    parseFails("s \"bd(3)\"", "euclid");
    parseFails("(fast 2", "expected ')'");
    parseFails("(1, 2, 3)", "only pairs");
    roundTrip("within (0, 0.5) (fast 2) $ s \"bd sn\"");
    roundTrip("within' (1/4, 0.75) rev $ n \"0 1\"");
    roundTrip("wrandcat [(s \"a\", 0.5), (s \"b\", 1)]");
    typeCheck("zoom (0.25, 0.75) $ s \"a b\"");
    typeCheck("zoom (\"a\", 1) $ s \"a b\"", "");
    typeCheck("within 0.5 rev $ s \"a b\"", "");
    parseFails("s \"averyveryverylongsamplename\"", "too long");
    parseFails("n 0.1234567891", "out of range");
    // the same as 1 or as a small number in 32 or 64 bits, and the first ones that are too large
    for (const char* big : {"4294967297", "4294967296", "4294967295", "2147483648", "18446744073709551617"}) {
        parseFails((std::string("s \"bd:") + big + "\"").c_str(), "bad sample number");
        parseFails((std::string("s \"bd!") + big + "\"").c_str(), "bad replicate count");
    }
    roundTrip("s \"bd:2147483647\"");
    roundTrip("s \"bd:0 bd:12\"");
}

static void testSplitBlocks() {
    const char* f =
        "-- kick\n"            // 0..7
        "d1 $ s \"bd\"\n"       // 8..19
        "  # speed 2\n"        // 20..31
        "\n"
        "-- lone\n"
        "\n"
        "hush\n"
        "d2 $ s \"sn\"";       // no trailing newline
    const int len = (int)strlen(f);
    BlockSpan s[8];
    int n = splitBlocks(f, len, s, 8);
    EXPECT(n == 3, "splitBlocks: 3 blocks, got %d", n);
    if (n == 3) {
        EXPECT(s[0].commentStart == 0 && s[0].commentEnd == 8 && s[0].start == 8 && s[0].end == 31,
               "block 1 span %d..%d comment %d..%d", s[0].start, s[0].end, s[0].commentStart,
               s[0].commentEnd);
        EXPECT(s[1].commentStart == -1 && s[1].commentEnd == -1 && strncmp(f + s[1].start, "hush", 4) == 0,
               "block 2 has no comment (blank line detaches it)");
        EXPECT(s[2].end == len && strncmp(f + s[2].start, "d2", 2) == 0, "block 3 runs to the end");
    }
    EXPECT(splitBlocks(f, len, s, 2) == -1, "splitBlocks: -1 over cap");
    EXPECT(splitBlocks(f, len, s, 3) == 3, "splitBlocks: exactly cap");
    EXPECT(splitBlocks("", 0, s, 8) == 0, "splitBlocks: empty text");

    // parseFile keeps its limit: the 33rd dN block is the error, reported where it starts;
    // setcps and hush do not count.
    std::string many;
    for (int i = 0; i < kMaxBlocks + 1; i++) many += "d1 silence\nhush\n";
    Error e;
    EXPECT(!parseFile(gProg, many.c_str(), (int)many.size(), e) && strstr(e.msg, "too many blocks"),
           "parseFile: too many blocks: %s", e.msg);
    EXPECT(e.pos == (int)(kMaxBlocks * strlen("d1 silence\nhush\n")), "too-many error position %d", e.pos);
    many.resize(many.size() - strlen("d1 silence\nhush\n"));
    e = Error();
    EXPECT(parseFile(gProg, many.c_str(), (int)many.size(), e), "parseFile: %d blocks fit: %s", kMaxBlocks, e.msg);
    // an error in block 1 comes before anything about the rest
    const char* bad = "d1 $ nope\nd99 silence\n";
    e = Error();
    EXPECT(!parseFile(gProg, bad, (int)strlen(bad), e) && e.pos < 10, "first error wins (pos %d)", e.pos);
}

static void testFiles() {
    const char* f =
        "setcps (135/60/4)\n"
        "\n"
        "-- kick\n"
        "d1 $ s \"bd*4\"\n"
        "\n"
        "d2 $ every 2 (fast 2)\n"
        "   $ s \"hh*8\"\n"
        "d3 silence\n"
        "\n"
        "hush\n"
        "\n"
        "d9 $ n \"c e g\"\n";
    Error e;
    bool ok = parseFile(gProg, f, (int)strlen(f), e);
    EXPECT(ok, "file parse: %s (pos %d)", e.msg, e.pos);
    if (!ok) return;
    EXPECT(gProg.block[0] && gProg.block[1] && gProg.block[2] && gProg.block[8],
           "blocks d1 d2 d3 d9 present");
    EXPECT(strcmp(gProg.blockComment(gProg.blockIndex(gProg.block[0])), "-- kick") == 0, "comment kept: '%s'",
           gProg.blockComment(gProg.blockIndex(gProg.block[0])));
    char out[1024];
    Renderer r(out, sizeof out);
    out[0] = 0;
    r.file(gProg);
    const char* want =
        "setcps (135/60/4)\n"
        "\n"
        "-- kick\n"
        "d1 $ s \"bd*4\"\n"
        "\n"
        "d2 $ every 2 (fast 2)\n"  // the line break is kept (kBreakOp on the $)
        "    $ s \"hh*8\"\n"
        "\n"
        "d3 silence\n"
        "\n"
        "d9 $ n \"c e g\"\n";
    EXPECT(strcmp(out, want) == 0, "file render:\n%s---\nwant:\n%s", out, want);
    Error ce;
    EXPECT(checkProgram(gProg, ce), "file type check: %s", ce.msg);
    {  // line breaks: kept by the parser, written by file(), not by statements
        const char* b = "d1 $ every 4 (fast 2)\n    $ s \"bd*2\"\n    # gain 1 # pan sine\n\nd2 $ fast 2\n    (s \"hh\")\n";
        static fake::Prog bp;
        Error be;
        EXPECT(parseFile(bp, b, (int)strlen(b), be), "breaks parse: %s", be.msg);
        char bo[512];
        Renderer rb(bo, sizeof bo);
        rb.file(bp);
        EXPECT(strcmp(bo, b) == 0, "breaks round trip:\n%s---\nwant:\n%s", bo, b);
        char so[256];
        Renderer rs(so, sizeof so);
        rs.blockNode(bp, bp.block[0]);
        EXPECT(!strchr(so, '\n') && strstr(so, "(fast 2) $ s"), "statement on one line: %s", so);
    }

    // several blocks for one dN (editor v2): all kept in file order, each
    // with its comment; the last is the selected one
    const char* dup = "-- a\nd1 $ s \"bd\"\n\nd2 $ s \"hh\"\n\n-- b\nd1 $ s \"sd\"\n";
    Error e2;
    bool dok = parseFile(gProg, dup, (int)strlen(dup), e2);
    EXPECT(dok && gProg.blockCount() == 3, "duplicate dN parses: %s (%d blocks)", e2.msg, gProg.blockCount());
    if (dok && gProg.blockCount() == 3) {
        EXPECT(gProg.block[0] == gProg.blockAt(2) && gProg.blockSlot(gProg.blockAt(0)) == 0,
               "the last d1 is selected");
        EXPECT(!strcmp(gProg.blockComment(0), "-- a") && !strcmp(gProg.blockComment(2), "-- b"), "comments per block");
        char dout[256];
        Renderer dr(dout, sizeof dout);
        dout[0] = 0;
        dr.file(gProg);
        EXPECT(!strcmp(dout, dup), "file order kept:\n%s", dout);
        Error dce;
        EXPECT(checkProgram(gProg, dce), "all blocks checked: %s", dce.msg);
    }
    const char* dupBad = "d1 $ s \"bd\"\n\nd1 $ s 3\n";  // the alternative doesn't type-check
    Error e2b, ce2b;
    EXPECT(parseFile(gProg, dupBad, (int)strlen(dupBad), e2b) && !checkProgram(gProg, ce2b),
           "an alternative block is type-checked too");
    // launch modes (spec 2.1)
    const char* jf = "jumpMod 1 4 $ s \"bd sd\"\n\njumpIn 9 0 $ n \"c e\"\n\nd2 $ s \"hh\"\n";
    Error je;
    bool jok = parseFile(gProg, jf, (int)strlen(jf), je);
    EXPECT(jok, "jump file parse: %s", je.msg);
    if (jok) {
        EXPECT(blockLaunch(gProg.at(gProg.block[0])) == Launch::JumpMod && gProg.at(gProg.block[0]).b == 4,
               "jumpMod 1 4 stored");
        EXPECT(blockLaunch(gProg.at(gProg.block[8])) == Launch::JumpIn && gProg.at(gProg.block[8]).b == 0,
               "jumpIn 9 0 stored");
        EXPECT(blockLaunch(gProg.at(gProg.block[1])) == Launch::Now, "d2 is Now");
        char jo[512];
        Renderer jr(jo, sizeof jo);
        jo[0] = 0;
        jr.file(gProg);
        const char* jwant = "jumpMod 1 4 $ s \"bd sd\"\n\njumpIn 9 0 $ n \"c e\"\n\nd2 $ s \"hh\"\n";  // file order
        EXPECT(strcmp(jo, jwant) == 0, "jump render:\n%s---\nwant:\n%s", jo, jwant);
    }
    struct { const char* text; const char* msg; } jbad[] = {
        {"jumpMod 1 0 $ s \"bd\"\n", "cycles must be 1..256"},
        {"jumpIn 1 300 $ s \"bd\"\n", "cycles must be 0..256"},
        {"jumpMod 17 4 $ s \"bd\"\n", "slots 1..16"},
        {"jumpIn 1 $ s \"bd\"\n", "whole number of cycles"},
        {"jumpMod 1 4.5 $ s \"bd\"\n", "whole number of cycles"},
        {"jumpMod x 4 $ s \"bd\"\n", "slot number"},
    };
    for (auto& jb : jbad) {
        Error x;
        EXPECT(!parseFile(gProg, jb.text, (int)strlen(jb.text), x) && strstr(x.msg, jb.msg),
               "'%s' rejected with '%s' (got '%s')", jb.text, jb.msg, x.msg);
    }

    const char* bad2 = "d17 $ s \"bd\"\n";
    Error e3;
    EXPECT(!parseFile(gProg, bad2, (int)strlen(bad2), e3) && strstr(e3.msg, "d1..d16"),
           "d17 rejected: %s", e3.msg);
    // numbers that are 1 and 16 again in 32 or 64 bits
    for (const char* big : {"d4294967297 $ s \"bd\"\n", "d4294967312 $ s \"bd\"\n", "d18446744073709551617 $ s \"bd\"\n",
                            "d161 $ s \"bd\"\n"}) {
        Error x;
        EXPECT(!parseFile(gProg, big, (int)strlen(big), x) && strstr(x.msg, "d1..d16"), "refused: %s", big);
    }
    const char* zeros = "d000000000000000000000000000016 $ s \"bd\"\n";
    Error e4;
    EXPECT(parseFile(gProg, zeros, (int)strlen(zeros), e4) && gProg.block[15], "leading zeros: %s", e4.msg);
}

static void testTypes() {
    typeCheck("s \"bd*2 sd\"");
    typeCheck("fast 2 $ s \"bd sd\"");
    typeCheck("fast \"<1 2>\" $ s \"bd sd\"");
    typeCheck("every 4 (fast 2) $ s \"bd sd\" # n \"1 2\"");
    typeCheck("jux rev $ s \"bd*2\" # speed 2");
    typeCheck("s \"bd\" # gain 0.8 # pan sine");
    typeCheck("n (\"0 2\" + \"<12 7>\") # s \"superpiano\"");
    typeCheck("(0.25 ~>) $ s \"bd\"");
    typeCheck("off 0.25 (# crush 4) $ s \"bd\"");
    typeCheck("stack [s \"bd*2\", s \"hh*3\" # gain 1.2]");
    typeCheck("every 3 (rev . fast 2) $ s \"bd\"");
    typeCheck("n \"c e g\" # s \"superpiano\"");
    typeCheck("n \"c'maj e'min\" # s \"superpiano\"");
    typeCheck("struct \"t f t t\" $ s \"bd\"");
    typeCheck("struct \"1 0 1 1\" $ s \"bd\"");
    typeCheck("n (segment 4 $ range 1 5 saw) # s \"drum\"");
    typeCheck("s \"bd*8\" # cut 1 # orbit 0");
    typeCheck("n (\"0 .. 7\" + 12) # s \"arpy\"");
    typeCheck("s \"bd\" # n 1 |+ n 2");
    typeCheck("sometimesBy 0.3 (# speed 2) $ s \"bd*8\"");
    typeCheck("whenmod 8 6 rev $ s \"bd sd\"");
    typeCheck("degradeBy 0.9 $ s \"hh*16\"");
    typeCheck("loopAt 2 $ chop 4 $ s \"break\"");
    typeCheck("loopAt \"<1 2>\" $ s \"break\"");
    typeCheck("splice 8 \"0 2 4 <6 7>\" $ s \"break\"");
    typeCheck("splice 4 \"0 1.5\" $ s \"break\"", "fractional");
    typeCheck("s \"808 909\"");  // digits in a String pattern become words
    typeCheck("s \"808bd 808:3 808bd:2\"");  // digits + letters / :index are words
    typeCheck("n \"808bd\"", "not a note name");  // Tidal splits it into 808 b d
    // '-' inside words, as GHCi reads them: s "606-kick hi-hat" = two samples,
    // n "1-2" = 1 and -2
    roundTrip("s \"606-kick hi-hat 606_kick bd:3\"");
    roundTrip("s \"808_-_kick_5 808-bd-5 808_kick:2\"");  // 1.0.0 device pass: "808 - kick 5.wav"
    typeCheck("n \"0\" # s \"808_-_kick_5\"");
    roundTrip("n \"1-2 3\"", "n \"1 -2 3\"");
    typeCheck("s \"606-kick hi-hat\"");
    roundTrip("n \"1-2\"", "n \"1 -2\"");
    // signatures checked against GHCi :t (golden/types.txt)
    typeCheck("whenmod \"<8 4>\" 1.5 rev $ s \"bd sd\"");  // Pat Time, not Pat Int
    typeCheck("n (scale \"major\" \"0 .. 7\")");
    typeCheck("n (scale \"major\" \"0.5\")", "fractional");  // steps are Pat Int
    // errors
    typeCheck("fast 2", "ControlPattern");
    typeCheck("fast \"bd\" $ s \"bd\"", "not a Time");
    typeCheck("s \"bd\" # gain \"x\"", "not a Double");
    typeCheck("n \"c q\" # s \"x\"", "not a note name");
    typeCheck("cut 1.5", "fractional");
    typeCheck("s \"bd\" # speed 2 # s 1", "can't hold a number");
    typeCheck("rev 1 2", "takes only");
    typeCheck("struct \"t x\" $ s \"bd\"", "not a Bool");
    typeCheck("s \"bd .. sd\"", "numbers or notes");
    typeCheck("s \"bd(3,8.5)\"", "fractional");
}

static void testRefinement() {
    const char* f = "d1 $ n \"c cs5 ef3\" # s \"c\"\n";
    Error e;
    parseFile(gProg, f, (int)strlen(f), e);
    Error ce;
    EXPECT(checkBlock(gProg, 0, ce), "check: %s", ce.msg);
    // find MNote atoms and their values
    int notes[3], nn = 0, words = 0;
    for (int i = 1; i < gProg.nodeEnd(); i++) {
        const Node& n = gProg.at((uint16_t)i);
        if (n.kind == Kind::MNote && nn < 3) notes[nn++] = (int32_t)n.a;
        if (n.kind == Kind::MWord) words++;
    }
    EXPECT(nn == 3, "3 notes refined (got %d)", nn);
    if (nn == 3) {
        // parse order isn't guaranteed by node index; check the set
        int sum = notes[0] + notes[1] + notes[2];
        EXPECT(sum == 0 + 1 + (3 - 24), "note values c=0 cs5=1 ef3=-21 (sum %d)", sum);
    }
    EXPECT(words == 1, "'c' in s stays a word (words=%d)", words);
    char out[256];
    Renderer r(out, sizeof out);
    out[0] = 0;
    r.block(gProg, 0);
    EXPECT(strcmp(out, "d1 $ n \"c cs5 ef3\" # s \"c\"") == 0, "spelling kept: %s", out);
}

static void testTypesPool() {
    TypePool tp;
    tp.clear();
    uint16_t t = tp.instantiate("Pat Int -> (Pat a -> Pat a) -> Pat a -> Pat a");
    char buf[128];
    tp.print(t, buf, sizeof buf);
    EXPECT(strstr(buf, "Pat Int -> (Pat t") == buf, "print sig: %s", buf);
    EXPECT(tp.instantiate("Num a => Pat a -> Pat a") != 0, "constraint sig parses");
    for (int i = 0; i < libCount(); i++) {
        tp.clear();
        EXPECT(tp.instantiate(lib(i).sig) != 0, "library sig of '%s' parses", lib(i).name);
    }
}

// clear() leaves the old nodes in the pool past its high-water mark: a
// smaller program parsed after a bigger one must not see them (parentOf
// scans the pool), and the pool must still fill to gProg.nodeCapacity() - 1.
static void testClearReuse() {
    Error e;
    const char* big =
        "d1 $ every 2 (fast 2) $ s \"bd*2 [~ sd] <hh cp> bd\" # n \"0 .. 7\" # pan sine # gain 1.2\n"
        "d2 $ off 0.125 (|+ n 12) $ n \"0 3 7 10\" # s \"arpy\" # legato 0.5\n";
    const char* small = "d1 $ s \"bd sd\"\n";
    gProg.clear();
    EXPECT(parseFile(gProg, big, (int)strlen(big), e), "big: %s", e.msg);
    const int bigNodes = gProg.liveNodes();
    gProg.clear();
    EXPECT(gProg.liveNodes() == 0 && gProg.stringCount() == 0 && !gProg.block[1], "clear left state");
    EXPECT(parseFile(gProg, small, (int)strlen(small), e), "small: %s", e.msg);
    EXPECT(gProg.nodeEnd() == gProg.liveNodes() + 1, "node end %d, live %d", gProg.nodeEnd(), gProg.liveNodes());
    EXPECT(gProg.parentOf(gProg.at(gProg.block[0]).first) == gProg.block[0], "parent of the block's expr");
    // a node the old program had as a child of something must not get a stale parent
    int stale = 0;
    for (int i = 1; i <= gProg.liveNodes(); i++)
        if (gProg.at(i).kind != Kind::None && i != gProg.block[0] && !gProg.parentOf((uint16_t)i)) stale++;
    EXPECT(!stale && bigNodes > gProg.liveNodes(), "stale %d, big %d small %d", stale, bigNodes, gProg.liveNodes());
    // a stale node past the high-water mark that had the new node as a child
    gProg.clear();
    gProg.alloc(Kind::Num);
    const uint16_t kid = gProg.alloc(Kind::Num), old = gProg.alloc(Kind::App);
    gProg.appendChild(old, kid);
    gProg.clear();
    gProg.alloc(Kind::Num);
    const uint16_t fresh = gProg.alloc(Kind::Num);
    EXPECT(fresh == kid && gProg.parentOf(fresh) == 0, "fresh node %u has stale parent %u", fresh,
           gProg.parentOf(fresh));
    // fill, free, refill: the pool still has gProg.nodeCapacity() - 1 nodes after a clear
    gProg.clear();
    int n = 0;
    while (gProg.alloc(Kind::Num)) n++;
    EXPECT(n == gProg.nodeCapacity() - 1, "pool holds %d nodes, want %d", n, gProg.nodeCapacity() - 1);
    gProg.clear();
    n = 0;
    uint16_t a = gProg.alloc(Kind::Num), b = gProg.alloc(Kind::Num);
    gProg.freeTree(a);
    while (gProg.alloc(Kind::Num)) n++;
    EXPECT(n == gProg.nodeCapacity() - 2 && b, "after a free: %d more nodes, want %d", n, gProg.nodeCapacity() - 2);
    gProg.clear();
}

static void testNodePool() {
    gProg.clear();
    int n = 0;
    while (gProg.alloc(Kind::Num)) n++;
    EXPECT(n == gProg.nodeCapacity() - 1, "pool holds %d nodes (got %d)", gProg.nodeCapacity() - 1, n);
}

// ---- engine vs golden events ----------------------------------------------------
static Event gEvents[4096];

static bool sameRat(const golden::Rat& g, Q q) { return g.num == q.n && g.den == q.d; }

static bool sameValue(const Program& p, const golden::Value& g, const Ctl& c) {
    if (g.key != controlDef(c.key).name || g.tag != c.tag) return false;
    if (g.tag == 's') {
        char buf[64];
        formatCtl(p, c, buf, sizeof buf);
        return g.text == buf;
    }
    // float32 on our side (what OSC sends), double in Tidal
    double want = atof(g.text.c_str()), got = c.f;
    return fabs(want - got) <= 1e-6 * (fabs(want) > 1 ? fabs(want) : 1);
}

static bool sameEvent(const Program& p, const golden::Event& g, const Event& e) {
    if (g.hasWhole != e.hasWhole) return false;
    if (g.hasWhole && (!sameRat(g.ws, e.whole.s) || !sameRat(g.we, e.whole.e))) return false;
    if (!sameRat(g.ps, e.part.s) || !sameRat(g.pe, e.part.e)) return false;
    if (!e.isMap || (int)g.values.size() != e.nctl) return false;
    for (const auto& gv : g.values) {
        bool found = false;
        for (int i = 0; i < e.nctl && !found; i++) found = sameValue(p, gv, e.ctl[i]);
        if (!found) return false;
    }
    return true;
}

static std::string eventText(const Program& p, const Event& e) {
    char buf[512];
    int n = 0;
    if (e.hasWhole) n += snprintf(buf + n, sizeof buf - n, "%d/%d %d/%d ", e.whole.s.n, e.whole.s.d, e.whole.e.n, e.whole.e.d);
    else n += snprintf(buf + n, sizeof buf - n, "~ ~ ");
    n += snprintf(buf + n, sizeof buf - n, "%d/%d %d/%d", e.part.s.n, e.part.s.d, e.part.e.n, e.part.e.d);
    for (int i = 0; i < e.nctl && n < (int)sizeof buf - 40; i++) {
        char v[64];
        formatCtl(p, e.ctl[i], v, sizeof v);
        n += snprintf(buf + n, sizeof buf - n, " %s=%c:%s", controlDef(e.ctl[i].key).name, e.ctl[i].tag, v);
    }
    return buf;
}

// Engine events for case `c` vs the captured ones. Empty string = match.
static std::string engineDiff(const golden::Case& c, const golden::Case& x, const Program& p, uint16_t expr) {
    Error e;
    int n = queryPattern(p, expr, Arc{Q{0, 1}, Q{c.cycles, 1}}, gEvents, 4096, e);
    if (n < 0) return std::string("engine error: ") + e.msg;
    std::vector<bool> used(n, false);
    for (const auto& g : x.events) {
        bool ok = false;
        for (int i = 0; i < n && !ok; i++)
            if (!used[i] && sameEvent(p, g, gEvents[i])) used[i] = ok = true;
        if (!ok) {
            std::string s = "missing an event at part " + std::to_string(g.ps.num) + "/" + std::to_string(g.ps.den);
            for (int i = 0; i < n; i++)
                if (!used[i]) return s + "; first unmatched of ours: " + eventText(p, gEvents[i]);
            return s;
        }
    }
    for (int i = 0; i < n; i++)
        if (!used[i]) return "extra event: " + eventText(p, gEvents[i]);
    return "";
}

// ---- property checks for random cases (golden/random.txt) ------------------------
static fake::Prog gProg3;
static Event gRef[4096];

static bool sameTimes(const Event& a, const Event& b) {
    if (a.hasWhole != b.hasWhole || a.part.s != b.part.s || a.part.e != b.part.e) return false;
    return !a.hasWhole || (a.whole.s == b.whole.s && a.whole.e == b.whole.e);
}
static bool sameEngineEvent(const Event& a, const Event& b) {
    if (!sameTimes(a, b) || a.nctl != b.nctl) return false;
    for (int i = 0; i < a.nctl; i++) {
        bool found = false;
        for (int j = 0; j < b.nctl && !found; j++) {
            const Ctl &x = a.ctl[i], &y = b.ctl[j];
            if (x.key != y.key || x.tag != y.tag) continue;
            found = fabsf(x.f - y.f) < 1e-6f;
            if (x.tag == 's') {
                char s1[64], s2[64];
                formatCtl(gProg, x, s1, sizeof s1);
                formatCtl(gProg3, y, s2, sizeof s2);
                found = strcmp(s1, s2) == 0;
            }
        }
        if (!found) return false;
    }
    return true;
}

// "" if every check on the line holds for our events of case c.
static std::string randomChecks(const golden::Case& c, const std::vector<std::string>& checks, uint16_t expr) {
    Error e;
    Arc arc{Q{0, 1}, Q{c.cycles, 1}};
    int n = queryPattern(gProg, expr, arc, gEvents, 4096, e);
    if (n < 0) return std::string("engine error: ") + e.msg;
    for (const auto& chk : checks) {
        std::istringstream in(chk);
        std::string what;
        in >> what;
        std::string rest;
        std::getline(in, rest);
        if (what == "subset" || what == "like") {
            std::string text = "d1 $" + rest + "\n";
            Error pe, ce, qe;
            if (!parseFile(gProg3, text.c_str(), (int)text.size(), pe) || !checkProgram(gProg3, ce))
                return "bad reference: " + rest;
            int m = queryPattern(gProg3, gProg3.at(gProg3.block[0]).first, arc, gRef, 4096, qe);
            if (m < 0) return std::string("reference error: ") + qe.msg;
            std::vector<bool> used(m, false);
            if (what == "like" && m != n) return "like:" + rest + ": " + std::to_string(n) + " events, want " + std::to_string(m);
            for (int i = 0; i < n; i++) {
                bool ok = false;
                for (int j = 0; j < m && !ok; j++)
                    if (!used[j] && (what == "like" ? sameTimes(gEvents[i], gRef[j]) : sameEngineEvent(gEvents[i], gRef[j])))
                        used[j] = ok = true;
                if (!ok) return what + ":" + rest + ": not expected: " + eventText(gProg, gEvents[i]);
            }
        } else if (what == "count") {
            int lo, hi;
            in.clear();
            std::istringstream r(rest);
            r >> lo >> hi;
            if (n < lo || n > hi) return "count " + std::to_string(n) + " not in " + rest;
        } else if (what == "key" || what == "value") {
            std::istringstream r(rest);
            std::string key;
            double lo, hi;
            r >> key >> lo >> hi;
            int k = controlKey(key.c_str()), with = 0;
            for (int i = 0; i < n; i++) {
                const Ctl* found = nullptr;
                for (int j = 0; j < gEvents[i].nctl; j++)
                    if (gEvents[i].ctl[j].key == k) found = &gEvents[i].ctl[j];
                if (found) with++;
                if (what == "value" && (!found || found->f < lo || found->f >= hi))
                    return "value " + key + " out of range in " + eventText(gProg, gEvents[i]);
            }
            double frac = n ? (double)with / n : 0;
            if (what == "key" && (frac < lo || frac > hi))
                return "key " + key + ": fraction " + std::to_string(frac) + " not in" + rest.substr(key.size() + 1);
        } else {
            return "unknown check " + what;
        }
    }
    return "";
}

// Golden cases (golden/cases.txt, captured from real Tidal into
// golden/expected.txt by golden/capture.py): every case must parse and
// type-check here, render stably, and match its captured block. Event
// times must fit the engine's 32-bit rationals. The event comparison
// itself comes with the query engine.
static void testGolden() {
    std::vector<golden::Case> cases, expected;
    std::string err;
    bool ok = golden::loadCases("golden/cases.txt", cases, err) &&
              golden::loadExpected("golden/expected.txt", expected, err);
    EXPECT(ok, "golden files: %s", err.c_str());
    if (!ok) return;
    EXPECT(cases.size() == expected.size(), "golden: %zu cases, %zu captured (rerun make golden)", cases.size(),
           expected.size());
    size_t events = 0;
    long long maxDen = 0;
    // engine: cases in golden/engine_pass.txt must match (ratchet)
    std::set<std::string> mustPass;
    {
        std::ifstream f("golden/engine_pass.txt");
        std::string line;
        while (std::getline(f, line))
            if (!line.empty() && line[0] != '#') mustPass.insert(line);
    }
    std::map<std::string, std::vector<std::string>> randomCases;
    {
        std::ifstream f("golden/random.txt");
        std::string line;
        while (std::getline(f, line)) {
            if (line.empty() || line[0] == '#') continue;
            std::vector<std::string> parts;
            size_t pos;
            while ((pos = line.find(" | ")) != std::string::npos) {
                parts.push_back(line.substr(0, pos));
                line = line.substr(pos + 3);
            }
            parts.push_back(line);
            std::string name = parts[0];
            name.erase(name.find_last_not_of(' ') + 1);
            parts.erase(parts.begin());
            randomCases[name] = parts;
        }
    }
    const char* verbose = getenv("GOLDEN_VERBOSE");
    engineResetStats();
    int engineOk = 0, engineTotal = 0;
    std::vector<std::string> newlyPassing;
    for (size_t i = 0; i < cases.size(); i++) {
        const golden::Case& c = cases[i];
        if (i < expected.size()) {
            const golden::Case& x = expected[i];
            EXPECT(x.name == c.name && x.cycles == c.cycles && x.code == c.code,
                   "golden %s: expected.txt is stale (rerun make golden)", c.name.c_str());
            events += x.events.size();
            for (const auto& e : x.events) {
                for (const golden::Rat* r : {&e.ws, &e.we, &e.ps, &e.pe}) {
                    EXPECT(r->num >= INT32_MIN && r->num <= INT32_MAX && r->den <= INT32_MAX,
                           "golden %s: time %lld/%lld exceeds 32 bits", c.name.c_str(), r->num, r->den);
                    if (r->den > maxDen) maxDen = r->den;
                }
            }
        }
        if (c.name[0] == '@') continue;  // Tidal-only expression (transitions)
        std::string text = "d1 $ " + c.code + "\n";
        Error e;
        bool parsed = parseFile(gProg, text.c_str(), (int)text.size(), e);
        EXPECT(parsed, "golden %s (cases.txt:%d): parse: %s at %d", c.name.c_str(), c.line, e.msg, e.pos);
        if (!parsed) continue;
        Error ce;
        EXPECT(checkProgram(gProg, ce), "golden %s (cases.txt:%d): type: %s", c.name.c_str(), c.line, ce.msg);
        // render, reparse, render again: must be stable
        char a[1024], b[1024];
        Renderer r1(a, sizeof a);
        a[0] = 0;
        r1.file(gProg);
        Error e2;
        bool reparsed = parseFile(gProg2, a, (int)strlen(a), e2);
        EXPECT(reparsed, "golden %s: reparse of '%s': %s", c.name.c_str(), a, e2.msg);
        if (!reparsed) continue;
        Renderer r2(b, sizeof b);
        b[0] = 0;
        r2.file(gProg2);
        EXPECT(strcmp(a, b) == 0, "golden %s: render not stable:\n%s%s", c.name.c_str(), a, b);
        if (i < expected.size() && gProg.block[0]) {
            engineTotal++;
            uint16_t expr = gProg.at(gProg.block[0]).first;
            auto rc = randomCases.find(c.name);
            std::string d = rc != randomCases.end() ? randomChecks(c, rc->second, expr)
                                                    : engineDiff(c, expected[i], gProg, expr);
            bool must = mustPass.count(c.name) > 0;
            if (d.empty()) {
                engineOk++;
                if (!must) newlyPassing.push_back(c.name);
            }
            EXPECT(!must || d.empty(), "engine %s regressed: %s", c.name.c_str(), d.c_str());
            if (!d.empty() && verbose && (!*verbose || c.name.find(verbose) != std::string::npos))
                printf("  engine %-18s %s\n", c.name.c_str(), d.c_str());
        }
    }
    printf("engine: %d/%d golden cases match, arena high water %d/%d events (%zu B each)", engineOk, engineTotal,
           engineHighWater(), engineEventCapacity(), sizeof(Ev));
    if (!newlyPassing.empty()) {
        printf(" (%zu not yet in golden/engine_pass.txt:", newlyPassing.size());
        for (auto& s : newlyPassing) printf(" %s", s.c_str());
        printf(")");
    }
    printf("\n");
    EXPECT(events > 0, "golden: no events captured");
    printf("golden: %zu cases, %zu events, max denominator %lld\n", cases.size(), events, maxDen);
}

void testScheduler(int& pass, int& fail);
void testMapping(int& pass, int& fail);
void testLive(int& pass, int& fail);
void testVoices(int& pass, int& fail);
void testRuntime(int& pass, int& fail);
void testServer(int& pass, int& fail);
void testNumfmt(int& pass, int& fail);
void testFollow(int& pass, int& fail);
void testProject(int& pass, int& fail);

// Source steps (editor highlighting): "onset:step+step ..." per onset event.
static std::string srcString(const char* code, int cycles = 1) {
    Error e, ce, qe;
    std::string text = std::string("d1 $ ") + code + "\n";
    gProg.clear();
    if (!parseFile(gProg, text.c_str(), (int)text.size(), e)) return std::string("parse: ") + e.msg;
    if (!checkProgram(gProg, ce)) return std::string("check: ") + ce.msg;
    int n = queryPattern(gProg, gProg.at(gProg.block[0]).first, Arc{Q{0, 1}, Q{cycles, 1}}, gEvents, 4096, qe);
    if (n < 0) return std::string("query: ") + qe.msg;
    std::vector<std::pair<std::pair<double, std::string>, std::string>> rows;
    for (int i = 0; i < n; i++) {
        const Event& ev = gEvents[i];
        if (!ev.hasWhole || !(ev.whole.s == ev.part.s)) continue;
        std::string srcs;
        for (int k = 0; k < ev.nsrc; k++) {
            char buf[64];
            Renderer r(buf, sizeof buf);
            int len = r.expr(gProg, ev.src[k]);
            buf[len < (int)sizeof buf ? len : (int)sizeof buf - 1] = 0;
            srcs += (k ? "+" : "") + std::string(buf);
        }
        char t[32];
        snprintf(t, sizeof t, "%d/%d", (int)ev.whole.s.n, (int)ev.whole.s.d);
        rows.push_back({{(double)ev.whole.s.n / ev.whole.s.d, srcs}, t});
    }
    std::sort(rows.begin(), rows.end());
    std::string out;
    for (auto& r : rows) out += (out.empty() ? "" : " ") + r.second + ":" + r.first.second;
    return out;
}

// qtrigger / trigger: the pattern's cycle 0 where the block took effect
// (setQueryTrigger, the scheduler's switch cycle); 0 = as written
static void testTrigger() {
    static fake::Prog p;
    const char* text = "d1 $ qtrigger $ n \"<0 1 2>\"\n\nd2 $ trigger $ n \"<0 1 2>\"\n";
    Error pe, ce, qe;
    EXPECT(parseFile(p, text, (int)strlen(text), pe) && checkProgram(p, ce), "trigger: parse %s %s", pe.msg, ce.msg);
    auto first = [&](int slot, Q from, Q& whole, double& v) {
        int n = queryPattern(p, p.at(p.block[slot]).first, Arc{from, from + Q{1, 1}}, gEvents, 4096, qe);
        if (n <= 0) return false;
        whole = gEvents[0].whole.s;
        v = gEvents[0].ctl[0].f;
        return true;
    };
    Q w;
    double v;
    setQueryTrigger(Q{3, 2});  // took effect at 1.5: qtrigger restarts at cycle 2, trigger at 1.5
    EXPECT((first(0, Q{2, 1}, w, v) && w == Q{2, 1} && v == 0), "qtrigger: cycle 2 plays the pattern's cycle 0 (%g)", v);
    EXPECT((first(1, Q{2, 1}, w, v) && w == Q{3, 2} && v == 0), "trigger: the pattern's cycle 0 from 1.5 (%g)", v);
    setQueryTrigger(Q{0, 1});
    EXPECT((first(0, Q{2, 1}, w, v) && v == 2), "no trigger: cycle 2 as written (%g)", v);
}

static void testEventSrc() {
#if TC_EVENT_SRC
    struct C {
        const char* code;
        const char* want;
    } cases[] = {
        {"s \"bd*2 [~ sd]\"", "0/1:bd 1/4:bd 3/4:sd"},
        {"s \"bd sd\" # n \"<1 2>\"", "0/1:bd+1 1/2:sd+1"},
        {"n \"0 .. 2\" # s \"arpy\"", "0/1:0 .. 2+arpy 1/3:0 .. 2+arpy 2/3:0 .. 2+arpy"},
        {"n (\"0 2\" + \"10\") # s \"x\"", "0/1:0+10+x 1/2:2+10+x"},
        {"struct \"t f t\" $ s \"hh\"", "0/1:t+hh 2/3:t+hh"},
        {"n \"c'maj\" # s \"superpiano\"", "0/1:c'maj+superpiano 0/1:c'maj+superpiano 0/1:c'maj+superpiano"},
        {"s \"[bd, hh(3,8)]\" # gain 1", "0/1:bd 0/1:hh 3/8:hh 3/4:hh"},
        {"every 2 (fast 2) $ s \"bd sd\"", "0/1:bd 1/4:sd 1/2:bd 3/4:sd"},
        {"s \"bd\" # n 3", "0/1:bd"},
    };
    for (auto& c : cases) {
        std::string got = srcString(c.code);
        EXPECT(got == c.want, "src %s: got [%s] want [%s]", c.code, got.c_str(), c.want);
    }
#endif
}

// In-place edits with rollback (device editor): random edits on a block,
// rolled back, must leave the Program exactly as it was; redoing an edit
// gives the same node ids; a full journal makes alloc fail, not corrupt.
static Checkpoint gCp;
static uint32_t gRnd = 12345;
static uint32_t rnd() { return gRnd = gRnd * 1103515245u + 12345u, (gRnd >> 16) & 0x7fff; }

static void collect(const Program& p, uint16_t n, std::vector<uint16_t>& out) {
    out.push_back(n);
    for (uint16_t c = p.at(n).first; c; c = p.at(c).next) collect(p, c, out);
}

// one random edit inside the subtree at root (not the root itself)
static void randomEdit(Program& p, uint16_t root) {
    std::vector<uint16_t> nodes;
    collect(p, root, nodes);
    if (nodes.size() < 2) return;
    const uint16_t t = nodes[1 + rnd() % (nodes.size() - 1)];
    Error e;
    static const char* const kCode[] = {"fast 2 $ s \"bd sd\"", "1", "rev", "\"<0 3>\"", "n \"0 .. 7\" # s \"zz\""};
    switch (rnd() % 4) {
        case 0: {  // replace with parsed code
            const char* c = kCode[rnd() % 5];
            uint16_t n = parseExpr(p, c, (int)strlen(c), e);
            if (!n) return;
            p.replace(t, n);
            p.freeTree(t);
            break;
        }
        case 1: {  // wrap in an App
            uint16_t app = p.alloc(Kind::App);
            uint16_t f = app ? p.alloc(Kind::Fn) : 0;
            if (!f) return;
            p.appendChild(app, f);
            p.replace(t, app);
            p.appendChild(app, t);
            break;
        }
        case 2:  // poke fields
            p.at(t).a ^= 5;
            p.at(t).flags ^= 1;
            break;
        default: {  // new string + duplicate subtree as a sibling
            p.intern("zzz9", 4);
            uint16_t c = p.copyTree(p, t);
            if (!c) return;
            p.at(c).next = p.at(t).next;
            p.at(t).next = c;
            break;
        }
    }
}

static void testCheckpoint() {
    const char* file =
        "setcps (120/60/4)\n\n"
        "-- one\n"
        "d1 $ every 4 (fast 2) $ s \"bd*2 [~ sd] bd sd\" # gain 1\n\n"
        "-- two\n"
        "d2 $ n \"0 .. 7\" # s \"arpy\" # speed \"<1 2>\"\n\n"
        "-- three\n"
        "d3 $ s \"hh*8\"\n";
    Error e;
    EXPECT(parseFile(gProg, file, (int)strlen(file), e), "checkpoint file: %s", e.msg);
    // free a subtree first so the free list is in play
    {
        uint16_t b = gProg.block[2], x = gProg.at(b).first;
        uint16_t n = parseExpr(gProg, "s \"cp\"", 6, e);
        gProg.replace(x, n);
        gProg.freeTree(x);
    }
    gProg2 = gProg;
    int bad = 0;
    for (int round = 0; round < 300; round++) {
        const uint16_t roots[2] = {gProg.block[0], gProg.cpsExpr};
        const int nroots = round % 3 == 0 ? 2 : 1;
        if (!gProg.beginCheckpoint(gCp, roots, nroots)) {
            bad++;
            continue;
        }
        const int edits = 1 + (int)(rnd() % 6);
        for (int k = 0; k < edits; k++) randomEdit(gProg, roots[k % nroots == 1 && nroots == 2 ? 1 : 0]);
        if (round % 7 == 0) {  // remove the block from the list too
            int i = gProg.blockIndex(gProg.block[0]);
            if (i >= 0) gProg.removeBlockAt(i);
        }
        gProg.rollback(gCp);
        if (!gProg.sameAs(gProg2)) bad++;
    }
    EXPECT(bad == 0, "checkpoint: %d of 300 rollbacks differ", bad);
    // redo gives the same ids
    {
        const uint16_t root = gProg.block[0];
        gProg.beginCheckpoint(gCp, &root, 1);
        uint16_t a1 = parseExpr(gProg, "rev $ s \"bd\"", 12, e);
        gProg.rollback(gCp);
        gProg.beginCheckpoint(gCp, &root, 1);
        uint16_t a2 = parseExpr(gProg, "rev $ s \"bd\"", 12, e);
        gProg.rollback(gCp);
        EXPECT(a1 && a1 == a2, "checkpoint: redo ids %d vs %d", a1, a2);
        EXPECT(gProg.sameAs(gProg2), "checkpoint: after redo test");
    }
    // journal full: alloc fails, rollback still exact
    {
        const uint16_t root = gProg.block[0];
        gProg.beginCheckpoint(gCp, &root, 1);
        int got = 0;
        while (gProg.alloc(Kind::Num)) got++;
        EXPECT(got == kCheckpointNodes, "checkpoint: %d allocs before the journal is full", got);
        gProg.rollback(gCp);
        EXPECT(gProg.sameAs(gProg2), "checkpoint: rollback after a full journal");
    }
    // undo stack: edits each packed after commit, rolled back newest first
    {
        std::vector<std::vector<uint8_t>> steps;
        static fake::Prog mid;
        for (int k = 0; k < 12; k++) {
            const uint16_t roots[2] = {gProg.block[k % 2], gProg.cpsExpr};
            EXPECT(gProg.beginCheckpoint(gCp, roots, 2), "undo stack: begin %d", k);
            randomEdit(gProg, roots[0]);
            randomEdit(gProg, roots[1]);
            if (k == 5) {  // a new block on top
                uint16_t b = gProg.alloc(Kind::Block);
                gProg.at(b).a = 4;
                gProg.insertBlock(gProg.blockCount(), b);
                gProg.block[4] = b;
            }
            gProg.commitCheckpoint();
            std::vector<uint8_t> step((size_t)checkpointPackedSize(gCp));
            packCheckpoint(gCp, step.data());
            steps.push_back(step);
            if (k == 5) mid = gProg;
        }
        for (int k = (int)steps.size() - 1; k >= 0; k--) {
            unpackCheckpoint(steps[k].data(), gCp);
            gProg.rollback(gCp);
            if (k == 6) EXPECT(gProg.sameAs(mid), "undo stack: back at step 6");
        }
        EXPECT(gProg.sameAs(gProg2), "undo stack: back at the start");
        size_t total = 0;
        for (auto& st : steps) total += st.size();
        EXPECT(total / steps.size() < 4096, "undo stack: %zu B per step", total / steps.size());
    }
    // a commit keeps the edit; sameAs notices
    {
        const uint16_t root = gProg.block[0];
        gProg.beginCheckpoint(gCp, &root, 1);
        randomEdit(gProg, root);
        gProg.at(gProg.at(root).first).a ^= 1;
        gProg.commitCheckpoint();
        EXPECT(!gProg.checkpointOpen() && !gProg.sameAs(gProg2), "checkpoint: commit keeps the edit");
    }
}

int main() {
    fake::useEngineMemory();
    testNodePool();
    testClearReuse();
    testCheckpoint();
    testTypesPool();
    testRationals();
    testRoundTrips();
    testParseErrors();
    testFiles();
    testSplitBlocks();
    testTypes();
    testRefinement();
    testGolden();
    testEventSrc();
    testTrigger();
    testScheduler(gPass, gFail);
    testMapping(gPass, gFail);
    testLive(gPass, gFail);
    testVoices(gPass, gFail);
    testRuntime(gPass, gFail);
    testServer(gPass, gFail);
    testNumfmt(gPass, gFail);
    testFollow(gPass, gFail);
    testProject(gPass, gFail);
    printf("%d passed, %d failed\n", gPass, gFail);
    return gFail ? 1 : 0;
}
