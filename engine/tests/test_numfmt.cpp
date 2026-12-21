// SPDX-License-Identifier: GPL-3.0-or-later
// tc::formatG against snprintf("%.*g"), and the start-up patterns (engine/live/selftest.h).
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <random>
#include <string>

#include "check.h"
#include "numfmt.h"
#include "parse.h"
#include "render.h"
#include "runtime.h"
#include "selftest.h"

namespace {

int *gPassP, *gFailP;

#define NEXPECT(cond, ...)                              \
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

// snprintf("%.*g") as C defines it. Some libcs (macOS) keep a trailing zero when a tie rounds to it
// (8018905 with 6 digits gives "8.01890e+06"); glibc and newlib drop it, as the standard says, so the
// reference drops it too. Everything else is compared as snprintf wrote it.
int reference(char* out, int cap, float v, int d) {
    char full[96];
    snprintf(full, sizeof full, "%.*g", d, (double)v);
    char* e = strchr(full, 'e');
    char* end = e ? e : full + strlen(full);
    if (memchr(full, '.', (size_t)(end - full))) {
        char* z = end;
        while (z[-1] == '0') z--;
        if (z[-1] == '.') z--;
        memmove(z, end, strlen(end) + 1);
    }
    const int n = (int)strlen(full);
    if (cap > 0) snprintf(out, (size_t)cap, "%s", full);
    return n;
}

bool same(float v, int d, int cap = 64) {
    char a[64], b[64];
    const int na = tc::formatG(a, cap, v, d);
    const int nb = reference(b, cap, v, d);
    const bool ok = na == nb && !strcmp(a, b);
    if (!ok) printf("formatG(%.9g, %d) = \"%s\" (%d), snprintf \"%s\" (%d)\n", (double)v, d, a, na, b, nb);
    return ok;
}

bool sameForRandomBits(int n, int d) {
    std::mt19937 rng(12345u + (unsigned)d);
    for (int i = 0; i < n; i++) {
        const uint32_t bits = (uint32_t)rng();
        float v;
        memcpy(&v, &bits, sizeof v);
        if (!std::isfinite(v)) continue;
        if (!same(v, d)) return false;
    }
    return true;
}

bool truncatesLikeSnprintf(float v, int d, int cap) {
    char a[8], b[8];
    memset(a, 'x', sizeof a);
    const int na = tc::formatG(a, cap, v, d);
    const int nb = reference(b, cap, v, d);
    return na == nb && !strcmp(a, b) && a[cap] == 'x';
}

tl::Runtime gRuntime;  // about 1 MB: not on a stack

struct Host : tl::LiveHost, tl::VoiceSink, tl::RuntimeEvents {
    tl::SynthState st{};
    int instrumentCount() const override { return 3; }
    tc::InstrumentInfo instrument(int) const override { return tc::InstrumentInfo{true, tc::InstrKind::OneShot, 0, "bd.wav"}; }
    uint8_t volumeStep(int, float) const override { return 50; }
    int synthSlots() const override { return 1; }
    int patchCount() const override { return 0; }
    bool patch(int, const char*&, const char*&, int&) const override { return false; }
    const tl::SynthState& synth(int) const override { return st; }
    void startLoad(int, int, int) override {}
    void start(const tl::NoteStart&) override {}
    void stop(bool, int, uint32_t) override {}
    void dropped(int, char) override {}
    void slotChanged(int, const tl::SlotStatus&) override {}
    void synthChanged(int, bool, const char*) override {}
    void warn(const char*, int, const char*, int) override {}
    void lit(int, uint32_t, tc::SrcRange, uint32_t, uint32_t) override {}
};

struct Job {
    const char* text;
    bool ok = false;
    int blocks = 0;
};

void* runJob(void* p) {
    Job& j = *(Job*)p;
    static Host host;
    gRuntime.init(&host, &host, &host, 4);
    const tl::EvalResult r = gRuntime.eval(j.text, (int)strlen(j.text));  // parse, check, trial
    if (!r.ok) {
        printf("eval of %s: %s %s\n", j.text, r.code ? r.code : "-", r.msg);
        return nullptr;
    }
    const int cycles = 4;
    const int blocks = (int)(cycles * 2.0f / gRuntime.cps() * 44100.0f / tc::kBlockSamples) + 2000;
    for (int i = 0; i < blocks; i++) {
        gRuntime.update();
        gRuntime.tick();
    }
    j.blocks = blocks;
    j.ok = true;
    return nullptr;
}

bool fitsInThreadStack(const char* text, size_t bytes) {
    Job job{text};
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    if (pthread_attr_setstacksize(&attr, bytes) != 0) return false;
    pthread_t t;
    if (pthread_create(&t, &attr, runJob, &job) != 0) return false;
    pthread_join(t, nullptr);
    pthread_attr_destroy(&attr);
    return job.ok;
}

bool parsesAndChecks(const char* text) {
    static tc::Program prog;
    tc::Error err;
    prog.clear();
    const bool ok = tc::parseFile(prog, text, (int)strlen(text), err) && tc::checkProgram(prog, err);
    if (!ok) printf("%s: %s\n", text, err.msg);
    return ok;
}

}  // namespace

// The format strings in core and live must work in newlib-nano: no ll, hh-free z j t L, no float conversions.
// (Tests run from engine/.) Returns the first bad format found, or "".
std::string badNanoFormat() {
    for (const char* dir : {"core", "live"}) {
        std::string cmd = std::string("cat ") + dir + "/*.cpp " + dir + "/*.h";
        FILE* f = popen(cmd.c_str(), "r");
        if (!f) return "cannot read sources";
        std::string text;
        char b[4096];
        size_t n;
        while ((n = fread(b, 1, sizeof b, f)) > 0) text.append(b, n);
        pclose(f);
        // look inside string literals only
        bool inStr = false;
        for (size_t i = 0; i < text.size(); i++) {
            const char c = text[i];
            if (c == '\n') { inStr = false; continue; }
            if (!inStr) {
                if (c == '/' && i + 1 < text.size() && text[i + 1] == '/') {
                    while (i < text.size() && text[i] != '\n') i++;
                } else if (c == '\'' && i + 2 < text.size()) {
                    i += text[i + 1] == '\\' ? 3 : 2;
                } else if (c == '"') {
                    inStr = true;
                }
                continue;
            }
            if (c == '\\') { i++; continue; }
            if (c == '"') { inStr = false; continue; }
            if (c != '%') continue;
            size_t j = i + 1;
            if (j < text.size() && text[j] == '%') { i = j; continue; }
            while (j < text.size() && strchr("-+ #0123456789.*", text[j])) j++;
            std::string spec = text.substr(i, j - i + 3);
            while (j < text.size() && strchr("hljztL", text[j])) {
                if (text[j] != 'h' && !(text[j] == 'l' && text[j + 1] != 'l')) return spec;
                j++;
            }
            if (j < text.size() && strchr("feEgGaAp", text[j])) return spec;
        }
    }
    return "";
}

// Numbers beyond 32 bits in the scaled value (2147483647 * 10^9) and negatives render with the same digits as before.
void testRenderedNumbers() {
    struct { const char* in; const char* out; } cases[] = {
        {"s \"x\" # n 2147483647", "s \"x\" # n 2147483647"},
        {"s \"x\" # n (-2147483647)", "s \"x\" # n (-2147483647)"},
        {"s \"x\" # speed 0.123456789", "s \"x\" # speed 0.123456789"},
        {"s \"x\" # speed (-0.000000005)", "s \"x\" # speed (-0.000000005)"},
        {"s \"x\" # speed 2147483.647", "s \"x\" # speed 2147483.647"},
        {"s \"x\" # speed (-2147483.647)", "s \"x\" # speed (-2147483.647)"},
        {"s \"x\" # speed 0.05", "s \"x\" # speed 0.05"},
    };
    for (auto& c : cases) {
        tc::Program p;
        tc::Error e;
        const uint16_t r = tc::parseExpr(p, c.in, (int)strlen(c.in), e);
        char out[256] = "";
        if (r) {
            tc::Renderer rr(out, sizeof out);
            rr.expr(p, r);
        }
        NEXPECT(r && !strcmp(out, c.out), "render '%s' gave '%s' (%s)", c.in, out, r ? "" : e.msg);
    }
}

void testNumfmt(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    {
        const std::string bad = badNanoFormat();
        NEXPECT(bad.empty(), "format newlib-nano can't print: %s", bad.c_str());
    }
    testRenderedNumbers();
    for (float v : {0.0f, -0.0f, 0.575f, 1.0f, 0.1f, 50.0f, 0.01f, 1e-7f, 123456789.0f, 3.4e38f, 1e-45f, -2.5f})
        for (int d : {6, 9}) NEXPECT(same(v, d), "formatG(%g, %d)", (double)v, d);
    for (float v : {1e-5f, 1e-4f, 9.9999995f, 999999.5f, 1234567.0f, 0.5f, 2.5f, 1e10f, 16777216.0f, 1.17549435e-38f, 1e-44f})
        for (int d = 1; d <= 9; d++) NEXPECT(same(v, d), "formatG(%g, %d)", (double)v, d);
    NEXPECT(sameForRandomBits(1000000, 6) && sameForRandomBits(1000000, 9), "random floats");
    NEXPECT(same(NAN, 9) && same(INFINITY, 9) && same(-INFINITY, 6), "nan and inf");
    NEXPECT(truncatesLikeSnprintf(0.1f, 9, 4), "truncation");
    NEXPECT(truncatesLikeSnprintf(0.1f, 9, 1) && truncatesLikeSnprintf(-123.5f, 6, 3), "truncation to 1 and 3");
    char c = 'x';
    NEXPECT(tc::formatG(&c, 0, 0.1f, 9) == 11 && c == 'x', "cap 0 writes nothing");
    for (int i = 0; i < tl::kSelfTestPatternCount; i++)
        NEXPECT(parsesAndChecks(tl::kSelfTestPatterns[i]), "start-up pattern %d parses and checks", i);
    NEXPECT(fitsInThreadStack(tl::kSelfTestPatterns[1], 32 * 1024), "start-up pattern 1 in a 32 KB stack");
}
