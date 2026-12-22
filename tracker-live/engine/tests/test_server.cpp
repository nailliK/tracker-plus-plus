// SPDX-License-Identifier: GPL-3.0-or-later
// The protocol server (engine/live/server.h): bytes in, bytes out, with a real Runtime behind it.
#include <stdio.h>
#include <string.h>

#include <random>
#include <string>
#include <vector>

#include "fakes.h"
#include "server.h"

using namespace tc;

namespace {

int *gPassP, *gFailP;

#define SEXPECT(cond, ...)                              \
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

fake::FakeHost gHost;
fake::Sequencer gSeq;
fake::Recorder gSink;  // the notes; the events go to the server
tl::Runtime gR;
tl::Server gS;
uint32_t gNow = 0;    // the caller's clock: on, with the runtime's
uint32_t gAhead = 0;  // milliseconds it has gone on while nothing ran

// Four instruments, one of them empty; three patches; five synth slots, the first with a pad.
void resetHost() {
    gHost.reset();
    gHost.instruments = {fake::sample("BD 01.wav"),
                         {true, InstrKind::Slice, 8, "amen.wav"},
                         {false, InstrKind::OneShot, 0, ""},
                         {true, InstrKind::Wavetable, 0, "say \"\\\xc3\xa9.wav"}};
    gHost.patches = {{"FAT", "Glass Pad", 8}, {"VAP", "Glass Pad", 2}, {"ACD", "Acid", 6}};
    gHost.synths.assign(tl::VoicePool::kMaxSynths, tl::SynthState{});
    gHost.put(0, 0, 4);
}

// The synth the tests load into, the last of my-settings.h's, and the numbers as sent.
constexpr int kA = tl::VoicePool::kMaxSynths - 1;
const std::string kN = std::to_string(kA + 1), kSynths = std::to_string(tl::VoicePool::kMaxSynths);
const std::string kPast = std::to_string(tl::VoicePool::kMaxSynths + 1), kPerSynth = std::to_string(tl::kMyVoicesPerSynth);
// The sequencer plays from tick 0 at the project's tempo.
void start(const tl::DeviceInfo& info = tl::DeviceInfo{"Test \"Tracker\"", 6, 0}) {
    gHost.bpm = 120;  // setcps changes it
    gSink = fake::Recorder();
    gSeq = fake::Sequencer();
    gR.init(&gHost, &gSink, &gS, info.tracks, fake::hooks(), fake::pools().storage());
    gS.init(&gR, &gHost, info);
    gAhead = gNow = 0;
    gSeq.tick(gR);  // playing: what is evaluated now starts with the next cycle
}
int notesOfSlot0() {
    int n = 0;
    for (const fake::Played& p : gSink.notes) n += p.slot == 0;
    return n;
}

void pass() {
    gSeq.bpm = gHost.bpm;
    gSeq.tick(gR);
    gNow = gR.nowMs() + gAhead;
    gS.poll(gNow);
    gR.update();
}
void run(uint32_t ms) {
    for (const uint32_t from = gNow; gNow - from < ms;) pass();
}
// All of it must be taken.
void feed(const std::string& bytes) {
    const int n = gS.receive((const uint8_t*)bytes.data(), (int)bytes.size(), gNow);
    SEXPECT(n == (int)bytes.size(), "took %d of %zu bytes", n, bytes.size());
}
std::string drain(int cap = 4096) {
    std::string out;
    std::vector<uint8_t> buf((size_t)cap);
    while (const int n = gS.send(buf.data(), cap)) out.append((const char*)buf.data(), (size_t)n);
    return out;
}
std::string ask(const std::string& bytes) {
    feed(bytes);
    gR.update();
    return drain();
}
std::string body(const std::string& head, const std::string& text) {
    return head + " " + std::to_string(text.size()) + "\n" + text;
}
std::vector<std::string> linesOf(const std::string& s) {
    std::vector<std::string> out;
    for (size_t a = 0; a < s.size();) {
        const size_t b = s.find('\n', a);
        if (b == std::string::npos) {
            out.push_back(s.substr(a) + "<no LF>");
            break;
        }
        out.push_back(s.substr(a, b - a));
        a = b + 1;
    }
    return out;
}
bool has(const std::string& s, const std::string& part) { return s.find(part) != std::string::npos; }
int count(const std::string& s, const std::string& part) {
    int n = 0;
    for (size_t p = s.find(part); p != std::string::npos; p = s.find(part, p + part.size())) n++;
    return n;
}
std::string hashOf(const std::string& t) {
    uint32_t h = 2166136261u;
    for (char c : t) h = (h ^ (uint8_t)c) * 16777619u;
    char out[9];
    snprintf(out, sizeof out, "%08x", h);
    return out;
}

void expectReply(const std::string& request, const std::string& want) {
    const std::string got = ask(request);
    SEXPECT(got == want, "[%s]\n  got  [%s]\n  want [%s]", request.c_str(), got.c_str(), want.c_str());
}
// The reply is one `err` with this code and the start of this id; nothing else comes.
void expectError(const std::string& request, const std::string& id, const std::string& code) {
    const std::string got = ask(request);
    SEXPECT(linesOf(got).size() == 1 && got.rfind("@" + id + " err code=" + code + " ", 0) == 0 && has(got, " msg=\""),
            "[%s] got [%s], want %s", request.substr(0, 60).c_str(), got.c_str(), code.c_str());
}

// A whole line as the protocol defines it: sizes, closed quotes, known escapes, whole characters.
bool wellFormed(const std::string& line) {
    if (line.size() + 1 > 1024 || line.empty() || line[0] != '@') return false;
    bool quoted = false;
    for (size_t i = 0; i < line.size(); i++) {
        const uint8_t c = (uint8_t)line[i];
        if (c < 0x20 || c == 0x7f) return false;
        if (c == '"') {
            quoted = !quoted;
            if (!quoted && i + 1 < line.size() && line[i + 1] != ' ') return false;
        } else if (c == '\\') {
            if (!quoted || ++i >= line.size()) return false;
            if (line[i] == 'x') {
                if (i + 2 >= line.size() || !isxdigit((uint8_t)line[i + 1]) || !isxdigit((uint8_t)line[i + 2])) return false;
                i += 2;
            } else if (!strchr("\"\\n", line[i])) {
                return false;
            }
        } else if (c >= 0xC0) {
            const size_t more = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : 1;
            for (size_t k = 0; k < more; k++)
                if (++i >= line.size() || ((uint8_t)line[i] & 0xC0) != 0x80) return false;
        } else if (c >= 0x80) {
            return false;
        }
    }
    return !quoted;
}

// ---- requests and replies ----------------------------------------------------------------

void testHello() {
    start();
    expectReply("1 hello 3\n",
                "@1 ok proto=3 device=\"Test \\\"Tracker\\\"\" patterns=16 tracks=6 synths=" + kSynths + " voices=" + kPerSynth +
                    " body=" + std::to_string(tl::Runtime::kMaxBody) + " voicetotal=0 live=on\n");
    const std::string other = ask("2 hello 2\n");
    SEXPECT(other == "@2 err code=version proto=3 msg=\"protocol 3 only\"\n", "[%s]", other.c_str());
    expectError("3 hello x\n", "3", "range");
    gHost.perSynth = 2;
    start(tl::DeviceInfo{"Polyend Tracker+", 16, 32});
    expectReply("1 hello 3\n",
                "@1 ok proto=3 device=\"Polyend Tracker+\" patterns=16 tracks=16 synths=" + kSynths +
                    " voices=2 body=" + std::to_string(tl::Runtime::kMaxBody) + " voicetotal=32 live=on\n");
    expectReply("2 list patches\n",
                "@2 item engine=\"FAT\" patch=\"Glass Pad\" name=\"glass_pad\" voices=2\n"
                "@2 item engine=\"VAP\" patch=\"Glass Pad\" name=\"glass_pad\" voices=2\n"
                "@2 item engine=\"ACD\" patch=\"Acid\" name=\"acid\" voices=2\n"
                "@2 ok\n");
    resetHost();
}

void testLists() {
    start();
    expectReply("4 list instruments\n",
                "@4 item name=\"bd_01\"\n"
                "@4 item name=\"amen\"\n"
                "@4 item name=\"say_____\"\n"
                "@4 ok\n");
    expectReply("5 list synths\n", "@5 item slot=1 engine=\"FAT\" patch=\"Glass Pad\" name=\"glass_pad\" voices=4\n@5 ok\n");
    expectReply("6 list patches\n",
                "@6 item engine=\"FAT\" patch=\"Glass Pad\" name=\"glass_pad\" voices=8\n"
                "@6 item engine=\"VAP\" patch=\"Glass Pad\" name=\"glass_pad\" voices=2\n"
                "@6 item engine=\"ACD\" patch=\"Acid\" name=\"acid\" voices=6\n"
                "@6 ok\n");
    const std::string f = ask("7 list functions\n");
    const std::vector<std::string> lines = linesOf(f);
    SEXPECT(lines.size() > 100 && lines.back() == "@7 ok" && count(f, "@7 item ") == (int)lines.size() - 1, "%zu functions", lines.size());
    SEXPECT(has(f, "@7 item name=\"fast\" kind=fn sig=\"Pat Time -> Pat a -> Pat a\"\n"), "a function");
    SEXPECT(has(f, "@7 item name=\"gain\" kind=ctl sig=\"") && has(f, "@7 item name=\"cutoff\" kind=ctl "), "controls");
    SEXPECT(has(f, "@7 item name=\"#\" kind=op sig=\""), "an operator");
    SEXPECT(!has(f, "\"midichan\"") && !has(f, "\"orbit\""), "nothing eval refuses");
    for (const std::string& l : lines) SEXPECT(wellFormed(l), "[%s]", l.c_str());

    gHost.instruments.clear();
    start();
    expectReply("8 list instruments\n", "@8 ok\n");
    resetHost();
}

void testEval() {
    start();
    expectReply(body("17 eval", "d1 $ s \"a\""),
                "@17 ok slot=1 hash=58ea5612\n@! slot slot=1 state=queued hash=00000000 next=58ea5612 muted=0\n");
    expectReply(body("18 eval", "d1 $ fats"), "@18 err code=check pos=5:9 msg=\"unknown or unsupported function 'fats'\"\n");
    expectReply(body("19 eval", "setcps 0.55"), "@19 ok cps=0.55\n");
    expectReply(body("25 eval", "jumpMod 1 4 $ s \"bd*4\""),
                "@25 ok slot=1 hash=176949a3\n@! slot slot=1 state=queued hash=00000000 next=176949a3 muted=0\n");
    expectError(body("20 eval", "d1 $ s \"a"), "20", "syntax");
    expectError("21 eval 0\n", "21", "syntax");
    expectError(body("22 eval", "setcps 120"), "22", "check");
    SEXPECT(has(ask(body("23 eval", "d2 $ n \"0 c'mni7\" # s \"bd_01\"")), "@23 ok slot=2 hash="),
            "a block that fails when it plays is taken");
}

void testSlots() {
    start();
    const std::string a = "d4 $ s \"bd_01*4\"", b = "d1 $ s \"amen\"";
    const std::string ha = hashOf(a), hb = hashOf(b);
    ask(body("1 eval", a));
    ask(body("2 eval", b));
    run(2200);
    std::string got = drain();
    SEXPECT(count(got, "@! slot ") == 2 && has(got, "@! slot slot=4 state=playing hash=" + ha + " next=00000000 muted=0\n"), "[%s]",
            got.c_str());
    expectReply("20 mute 4 on\n", "@20 ok\n@! slot slot=4 state=playing hash=" + ha + " next=00000000 muted=1\n");
    expectReply("21 mute 4 on\n", "@21 ok\n");
    expectReply("22 mute 4 off\n", "@22 ok\n@! slot slot=4 state=playing hash=" + ha + " next=00000000 muted=0\n");
    expectReply("23 mute 9 on\n", "@23 ok\n@! slot slot=9 state=stopped hash=00000000 next=00000000 muted=1\n");
    got = ask("40 status\n");
    const std::string now = std::to_string(gR.nowMs());
    SEXPECT(got == "@40 item slot=1 state=playing hash=" + hb + " next=00000000 muted=0\n@40 item slot=4 state=playing hash=" + ha +
                       " next=00000000 muted=0\n@40 item slot=9 state=stopped hash=00000000 next=00000000 muted=1\n"
                       "@40 ok cps=0.5 now=" + now + " play=1\n",
            "[%s]", got.c_str());
    expectReply("24 unmute\n", "@24 ok\n@! slot slot=9 state=stopped hash=00000000 next=00000000 muted=0\n");
    expectReply("25 silence 4\n", "@25 ok\n");  // from the next cycle on
    run(2000);
    got = drain();
    SEXPECT(got == "@! slot slot=4 state=stopped hash=00000000 next=00000000 muted=0\n", "[%s]", got.c_str());
    expectReply("26 silence 4\n", "@26 ok\n");
    expectReply("27 hush\n", "@27 ok\n@! slot slot=1 state=stopped hash=00000000 next=00000000 muted=0\n");
    got = ask("28 status\n");
    SEXPECT(linesOf(got).size() == 1, "[%s]", got.c_str());
}

// A pattern that fails late with nothing to go back to: a host that connects afterwards sees why.
void testFailedSlot() {
    const std::string t = "d1 $ n \"<0 0 0 0 0 0 c'mni7>\" # s \"bd_01\"";  // fails in cycle 6 mod 7 of its own
    const size_t at = t.find("c'mni7");
    const std::string item = "@2 item slot=1 state=stopped hash=00000000 next=00000000 muted=0 err=\"";
    const std::string place = " errhash=" + hashOf(t) + " pos=" + std::to_string(at) + ":" + std::to_string(at + 6) + "\n";
    for (const char* clear : {"3 silence 1\n", "3 hush\n"}) {
        start();
        ask("1 hello 3\n");
        SEXPECT(has(ask(body("1 eval", t)), "@1 ok slot=1"), "accepted");
        for (int i = 0; i < 14000 && !gR.status(0).err[0]; i += 100) run(100);
        run(500);
        drain();
        const std::string got = ask("2 status\n");
        SEXPECT(linesOf(got).size() == 2 && got.rfind(item, 0) == 0 && has(got, place), "[%s]", got.c_str());
        ask(clear);
        run(2500);
        drain();
        const std::string after = ask("4 status\n");
        SEXPECT(linesOf(after).size() == 1 && after.rfind("@4 ok ", 0) == 0, "after %s[%s]", clear, after.c_str());
    }
}

void testSynth() {
    start();
    expectError(body("29 synth " + kN + " 0", "acid"), "29", "range");  // it has no voices to keep
    expectReply(body("30 synth " + kN + " 4", "acid"), "@30 ok\n");
    SEXPECT(gHost.loads.size() == 1 && gHost.loads[0].slot == kA && gHost.loads[0].patch == 2 && gHost.loads[0].voices == 4,
            "the load it started");
    expectError(body("31 synth " + kN + " 0", "acid"), "31", "busy");
    gHost.put(kA, 2, 4);
    gR.loadDone(kA, true, nullptr);
    std::string got = drain();
    SEXPECT(got == "@! synth slot=" + kN + " ok=1 engine=\"ACD\" patch=\"Acid\" name=\"acid\" voices=4\n@! library\n", "[%s]", got.c_str());
    ask(body("32 synth " + kN + " 2", "fat/glass_pad"));
    gR.loadDone(kA, false, "no patch 'x'");
    got = drain();
    SEXPECT(got == "@! synth slot=" + kN + " ok=0 err=\"no patch 'x'\"\n", "[%s]", got.c_str());
    expectError(body("33 synth " + kPast + " 0", "acid"), "33", "range");
    expectError(body("34 synth 0 0", "acid"), "34", "range");
    expectError(body("35 synth x 0", "acid"), "35", "range");
    expectError(body("36 synth " + kN + " " + std::to_string(tl::kMyVoicesPerSynth + 1), "acid"), "36", "range");
    expectError(body("37 synth " + kN + " x", "acid"), "37", "range");
    expectError(body("38 synth " + kN + " 99999999999999999999", "acid"), "38", "range");
    expectError(body("39 synth " + kN + " 0", "glass_pad"), "39", "check");
    expectError("40 synth " + kN + " 0 0\n", "40", "check");
    expectReply("41 hush\n", "@41 ok\n");  // none of them upset the input
    resetHost();
}

void testBadRequests() {
    start();
    const struct {
        const char *text, *code;
    } cases[] = {
        {"frobnicate", "unknown"}, {"Hush", "unknown"},       {"", "unknown"},          {"hush now", "unknown"},
        {"hello", "unknown"},      {"hello 1 2", "unknown"},  {"list", "unknown"},      {"list drums", "unknown"},
        {"mute 1", "unknown"},     {"mute 1 maybe", "unknown"}, {"mute 0 on", "range"}, {"mute 17 on", "range"},
        {"mute -1 on", "range"},   {"silence", "unknown"},    {"silence x", "range"},   {"silence 17", "range"},
        {"silence 4294967297", "range"}, {"lit", "unknown"},  {"lit 1", "unknown"},     {"status all", "unknown"},
        {"eval", "unknown"},       {"eval 1 2", "unknown"},   {"synth 1 4", "unknown"}, {"unmute 1", "unknown"},
        {"1 2 3 4 5 6 7 8 9", "unknown"},
    };
    for (auto& c : cases) expectError(std::string("5 ") + c.text + "\n", "5", c.code);
    for (const char* t : {"\n", "\r\n", "hush\n", "0 hush\n", "-1 hush\n", "+1 hush\n", "1x hush\n", "2147483648 hush\n", "\"1\" hush\n", "@1 ok\n"})
        expectReply(t, "");
    expectReply("2147483647 unmute\n", "@2147483647 ok\n");
    expectReply("6 unmute\r\n", "@6 ok\n");
    expectReply("  7   mute  4   off  \n", "@7 ok\n");
}

// ---- input in pieces, and bad input ---------------------------------------------------------

void testPieces() {
    start();
    std::string got;
    for (char c : body("1 eval", "d1 $ s \"a\"") + "2 unmute\r\n" + body("3 synth 2 1", "acid")) {
        feed(std::string(1, c));
        got += drain();
    }
    SEXPECT(got == "@1 ok slot=1 hash=58ea5612\n@2 ok\n@3 ok\n", "byte by byte: [%s]", got.c_str());
    resetHost();
    start();
    feed(body("1 eval", "d1 $ s \"a\"") + "2 unmute\r\n" + body("3 synth 2 1", "acid") + "4 unmu");
    got = drain();
    SEXPECT(got == "@1 ok slot=1 hash=58ea5612\n@2 ok\n@3 ok\n", "in one write: [%s]", got.c_str());
    expectReply("te\n", "@4 ok\n@! slot slot=1 state=queued hash=00000000 next=58ea5612 muted=0\n");
    // the output in pieces
    feed("5 list patches\n");
    got = drain(1);
    SEXPECT(linesOf(got).size() == 4 && linesOf(got).back() == "@5 ok", "[%s]", got.c_str());

    const std::string tricky = "d1\n9 hush\n  $ s \"a\"\r\n";
    got = ask(body("6 eval", tricky) + "7 unmute\n");
    SEXPECT(linesOf(got)[0].rfind("@6 ", 0) == 0 && has(got, "\n@7 ok\n") && !has(got, "@9"), "a body like a request: [%s]", got.c_str());
    const std::string lf = "d1 $\n  s \"a\"\n";
    SEXPECT(has(ask(body("8 eval", lf)), "@8 ok slot=1 hash=" + hashOf(lf)), "a body with LF");
}

void expectSilentUntilQuiet(const char* what) {
    // noise goes on for a while: nothing is answered
    for (int i = 0; i < 10; i++) {
        feed("8 unmute\n");
        run(150);
    }
    SEXPECT(drain() == "", "%s: input is discarded", what);
    run(60);  // 210 ms after the last byte
    expectReply("9 unmute\n", "@9 ok\n");
}

// Where the quiet ends, with the last look at the time just before the bytes come.
void testQuiet() {
    const struct {
        uint32_t lastPoll, bytes;
        bool taken;
    } cases[] = {
        {249, 250, true},  {199, 200, true},   {199, 205, true},  // as soon as it is quiet for long enough
        {150, 150, false}, {198, 199, false},
        {100, 250, false}, {0, 5000, false},  // held up: the bytes may have waited since the last look
    };
    for (auto& c : cases) {
        start();
        expectError("1 eval x\n", "1", "toolong");  // at 0 ms
        for (uint32_t t = 0; t < c.lastPoll; t += 3) gS.poll(t);
        gS.poll(c.lastPoll);
        gNow = c.bytes;
        expectReply("2 unmute\n", c.taken ? "@2 ok\n" : "");
        if (c.taken) continue;
        gS.poll(gNow + 199);  // discarded bytes start the time again
        gNow += 199;
        expectReply("3 unmute\n", "");
        gS.poll(gNow + 200);
        expectReply("4 unmute\n", "@4 ok\n");
    }
}

void testRecovery() {
    resetHost();
    start();
    expectError("1 eval 999999\nd1 $ s \"a\"\n2 unmute\n", "1", "toolong");
    expectSilentUntilQuiet("too long a body");
    expectError("1 eval " + std::to_string(tl::Runtime::kMaxBody + 1) + "\n", "1", "toolong");
    expectSilentUntilQuiet("one byte too long");
    expectError("1 eval 99999999999999999999999\n", "1", "toolong");
    expectSilentUntilQuiet("far too long");
    expectError("1 synth 4 0 " + std::to_string(tl::Runtime::kMaxBody + 1) + "\n", "1", "toolong");
    expectSilentUntilQuiet("a long patch name");
    for (const char* t : {"1 eval x\n2 unmute\n", "1 eval -5\n", "1 eval 1.5\n", "1 synth 4 0 x\n"}) {
        expectError(t, "1", "toolong");
        expectSilentUntilQuiet(t);
    }

    feed("1 eval 10\nd1 $");
    run(900);
    feed(" s");  // it goes on: the second starts again
    run(900);
    SEXPECT(drain() == "", "a slow body");
    run(110);
    const std::string got = drain();
    SEXPECT(linesOf(got).size() == 1 && got.rfind("@1 err code=timeout msg=", 0) == 0, "[%s]", got.c_str());
    expectSilentUntilQuiet("a body that stopped");
    feed("1 eval 10\n");  // nothing of it
    run(1010);
    SEXPECT(drain().rfind("@1 err code=timeout ", 0) == 0, "no body at all");
    expectSilentUntilQuiet("no body at all");

    expectError("1 " + std::string(2000, 'x') + "\n", "1", "toolong");
    expectSilentUntilQuiet("a long line");
    expectError("1 " + std::string(2000, 'x') + "\n2 unmute\n", "1", "toolong");
    expectSilentUntilQuiet("a long line and more");
    const std::string full = "1 unmute" + std::string(1023 - 8, ' ');
    expectReply(full + "\n", "@1 ok\n");
    expectError(full + " \n", "1", "toolong");
    expectSilentUntilQuiet("1025 bytes");
    // no id to answer to: only that line is skipped
    expectReply(std::string(3000, 'x') + "\n2 unmute\n", "@2 ok\n");

    expectError("1 frobnicate 5\n", "1", "unknown");
    expectReply("2 unmute\n", "@2 ok\n");

    // the caller was held up while the rest of the body waited in its port: that isn't a timeout
    feed("1 eval 10\nd1 $");
    gAhead += 5000, gNow += 5000;
    feed(" s \"a\"");
    pass();
    SEXPECT(has(drain(), "@1 ok slot=1"), "the rest came in time");
    // nor is it quiet
    expectError("1 eval x\n", "1", "toolong");
    gAhead += 5000, gNow += 5000;
    expectReply("2 unmute\n", "");
    run(260);
    expectReply("3 unmute\n", "@3 ok\n");
}

// ---- output ---------------------------------------------------------------------------------

void testText() {
    resetHost();
    gHost.patches = {{"A\"B", "back\\slash \xc3\xa9\n\x01\x7f", 4}};
    start();
    expectReply("1 list patches\n",
                "@1 item engine=\"A\\\"B\" patch=\"back\\\\slash \xc3\xa9\\n\\x01\\x7f\" name=\"back_slash_____\" voices=4\n@1 ok\n");

    // any length, cut at any place: whole characters and escapes
    for (const char* unit : {"x", "\xc3\xa9", "\xe2\x82\xac", "\xf0\x9f\x8e\xb9", "\"", "\x01", "\\\xe2\x82\xac"}) {
        std::string longText;
        while (longText.size() < 3000) longText += unit;
        for (int shift = 0; shift < 4; shift++) {
            const std::string t = std::string((size_t)shift, 'a') + longText;
            gHost.patches = {{t, t, 4}};
            start(tl::DeviceInfo{t.c_str(), 8, 0});
            for (const char* request : {"1 hello 3\n", "1 list patches\n"}) {
                const std::vector<std::string> lines = linesOf(ask(request));
                for (const std::string& l : lines) SEXPECT(wellFormed(l), "%zu bytes [%s]", l.size(), l.c_str());
                SEXPECT(has(lines[0], request[2] == 'h' ? " body=" + std::to_string(tl::Runtime::kMaxBody) + " voicetotal=0 live=on" : std::string(" voices=4")), "the fields after it are there");
            }
            gS.warn("name", 0, t.c_str());
            gS.synthChanged(1, false, t.c_str());
            const std::vector<std::string> lines = linesOf(drain());
            SEXPECT(lines.size() == 2, "%zu lines", lines.size());
            for (const std::string& l : lines)
                SEXPECT(wellFormed(l) && l.size() > 1000, "as much as fits: %zu bytes [%s]", l.size(), l.c_str());
        }
    }
    start();
    gS.warn("name", -1, "cut \xe2\x82");  // the runtime's buffer ended there
    SEXPECT(drain() == "@! warn code=name msg=\"cut \"\n", "half a character at the end goes");
    resetHost();
}

void testEvents() {
    resetHost();
    start();
    tl::SlotStatus s{tl::SlotStatus::Playing, 0x9c1f02aa, 0, false, "chord not found", 0x58ea5612, SrcRange{3, 9}};
    gS.slotChanged(3, s);
    s.errPos = SrcRange{-1, -1};
    gS.slotChanged(3, s);
    gS.warn("voices", 3, "synth 4 ran out of voices (6), so older notes were cut off");
    gS.warn("nopatch", 0, "synth 4 has no patch loaded", 3);
    const std::string got = drain();
    SEXPECT(got == "@! slot slot=4 state=playing hash=9c1f02aa next=00000000 muted=0 err=\"chord not found\" errhash=58ea5612 pos=3:9\n"
                   "@! slot slot=4 state=playing hash=9c1f02aa next=00000000 muted=0 err=\"chord not found\" errhash=58ea5612\n"
                   "@! warn code=voices slot=4 msg=\"synth 4 ran out of voices (6), so older notes were cut off\"\n"
                   "@! warn code=nopatch slot=1 synth=4 msg=\"synth 4 has no patch loaded\"\n",
            "[%s]", got.c_str());
}

void testLit() {
    start();
    gS.lit(0, 1, SrcRange{1, 2}, 0, 10);
    SEXPECT(drain() == "", "off at first");
    expectReply("1 lit on\n", "@1 ok\n");
    const uint32_t now = gR.nowMs();
    gS.lit(3, 0x9c1f02aa, SrcRange{10, 12}, now - 10, 125);
    gS.lit(0, 1, SrcRange{0, 3}, now, 60);
    gS.lit(1, 2, SrcRange{0, 3}, now - 61, 60);  // over: it lights nothing any more
    const std::string want = "@! lit now=" + std::to_string(now) + " steps=4:9c1f02aa:10-12:" + std::to_string(now - 10) +
                             ":125,1:00000001:0-3:" + std::to_string(now) + ":60\n";
    std::string got = drain();
    SEXPECT(got == want, "[%s] want [%s]", got.c_str(), want.c_str());
    gS.lit(0, 1, SrcRange{0, 3}, now + 1, 60);
    SEXPECT(count(drain(), "@! lit ") == 1, "one line for each pass that has steps, however soon after the last");

    // a pattern's own steps, about as they sound
    ask(body("2 eval", "d1 $ s \"bd_01*8\""));  // from 2000 ms on
    int lines = 0, late = 0;
    for (const uint32_t from = gNow; gNow - from < 4500;) {
        pass();
        for (const std::string& l : linesOf(drain())) {
            if (l.rfind("@! lit ", 0)) continue;
            unsigned n = 0, at = 0;
            SEXPECT(sscanf(l.c_str(), "@! lit now=%u steps=1:%*8x:8-13:%u:125", &n, &at) == 2, "[%s]", l.c_str());
            lines++, late += n - at > 10;
        }
    }
    SEXPECT(lines >= 10 && late == 0, "%d lit lines, %d of them late", lines, late);
    ask("3 lit off\n");
    gS.lit(0, 1, SrcRange{1, 2}, gR.nowMs(), 10);
    SEXPECT(drain() == "", "off again");
}

// A line for each pass with steps, whatever the host asks for, and asking again loses no steps.
void testLitAgain() {
    start();
    ask("1 lit on\n");
    int lines = 0, passes = 0;
    for (const uint32_t from = gNow; gNow - from < 3000; passes++) {
        pass();
        gS.lit(0, 1, SrcRange{1, 2}, gR.nowMs(), 10);
        lines += count(ask("2 lit on\n"), "@! lit ");
    }
    SEXPECT(lines == passes, "%d lit lines in %d passes of lit on", lines, passes);
    lines = passes = 0;
    for (const uint32_t from = gNow; gNow - from < 3000; passes++) {
        pass();
        ask("3 lit off\n4 lit on\n");
        gS.lit(0, 1, SrcRange{1, 2}, gR.nowMs(), 10);
        lines += count(drain(), "@! lit ");
    }
    SEXPECT(lines == passes, "%d lit lines in %d passes of lit off and on", lines, passes);
    drain();
    run(100);
    gS.lit(0, 1, SrcRange{1, 2}, gR.nowMs(), 10);
    SEXPECT(count(ask("5 lit on\n"), "@! lit ") == 1, "a step that waits is kept");
}

// Nobody reads for a while.
void testBlocked() {
    resetHost();
    start();
    ask("1 lit on\n");
    ask(body("2 eval", "d1 $ s \"bd_01*16\""));
    run(2000);
    drain();
    const int notes = notesOfSlot0();
    // as many requests as it takes: the rest stays with the caller
    std::string in, want;
    for (int i = 100; i < 900; i++) in += std::to_string(i) + (i % 50 ? " mute 3 on\n" : " list patches\n");
    size_t taken = 0;
    int steps = 0;
    for (; steps < 5000; steps++) {
        if (taken < in.size()) taken += (size_t)gS.receive((const uint8_t*)in.data() + taken, (int)(in.size() - taken), gNow);
        gS.lit(steps % 16, (uint32_t)steps, SrcRange{4000, 4096}, gR.nowMs(), 100);
        if (steps % 5 == 0) pass();
    }
    SEXPECT(taken < in.size() && notesOfSlot0() > notes, "%zu of %zu bytes taken", taken, in.size());
    std::string got;
    int lits = 0;
    const uint32_t from = gNow;
    while (gNow - from < 3000) {  // it reads again, while as many steps as before come in
        if (taken < in.size()) taken += (size_t)gS.receive((const uint8_t*)in.data() + taken, (int)(in.size() - taken), gNow);
        for (int k = 0; k < 5; k++, steps++) gS.lit(steps % 16, (uint32_t)steps, SrcRange{4000, 4096}, gR.nowMs(), 100);
        pass();
        got += drain();
    }
    int next = 100;
    bool order = true, small = true;
    for (const std::string& l : linesOf(got)) {
        small = small && wellFormed(l);
        if (l.rfind("@! lit ", 0) == 0) lits++;
        if (l[1] == '!' || has(l, " item ")) continue;
        order = order && l == "@" + std::to_string(next) + " ok";
        next++;
    }
    SEXPECT(taken == in.size() && order && next == 900, "every reply in order, up to %d", next);
    SEXPECT(count(got, " item ") == 16 * 3, "%d items", count(got, " item "));
    SEXPECT(small, "a line is too long or broken");
    SEXPECT(lits > 0, "no lit lines among the replies");
}

void testMissedEvents() {
    resetHost();
    start();
    ask(body("1 eval", "d2 $ s \"bd_01\""));
    run(2000);
    drain();
    for (int i = 0; i < 400; i++) {  // far more than fits; only events, so no request is held up
        gR.mute(i % 7, i % 3 == 0);
        gS.warn("name", 0, "something or other");
        gR.update();
    }
    for (int i = 0; i < 7; i++) gR.mute(i, i == 4);
    gR.update();
    gR.loadSynth(1, 4, "acid", 4);
    gHost.put(1, 2, 4);
    gR.loadDone(1, true, nullptr);
    gR.loadSynth(2, 4, "acid", 4);
    gR.loadDone(2, false, "card removed");
    const std::string got = drain();
    std::string last[8];
    for (const std::string& l : linesOf(got)) {
        SEXPECT(wellFormed(l), "[%s]", l.c_str());
        if (l.rfind("@! slot slot=", 0) == 0) last[l[13] - '0'] = l;
    }
    for (int i = 1; i <= 7; i++)
        SEXPECT(has(last[i], i == 5 ? "muted=1" : "muted=0") && has(last[i], i == 2 ? "state=playing" : "state=stopped"),
                "the last event of slot %d tells its state: [%s]", i, last[i].c_str());
    SEXPECT(has(got, "@! synth slot=2 ok=1 engine=\"ACD\"") && has(got, "@! synth slot=3 ok=0 err=\"") && has(got, "@! library\n"),
            "synth events aren't lost");
    SEXPECT(drain() == "", "each only once");
    expectReply("2 mute 5 off\n", "@2 ok\n@! slot slot=5 state=stopped hash=00000000 next=00000000 muted=0\n");
    resetHost();
}

// ---- hosts that come and go --------------------------------------------------------------------

// A host that is gone takes its patterns with it, as Tidal's do when its process ends: they stop when the
// port is closed, when another host says hello, and when Live mode is switched off.
void testSessionEnds() {
    const std::string t = "d1 $ s \"bd_01*4\"";
    for (int how = 0; how < 3; how++) {
        start();
        ask("1 hello 3\n");
        ask(body("2 eval", t));
        run(3000);
        SEXPECT(gR.status(0).state == tl::SlotStatus::Playing, "plays");
        if (how == 0) gS.hangup();
        if (how == 1) ask("3 hello 3\n");
        if (how == 2) gS.liveChanged(false);
        const size_t notes = gSink.notes.size();
        run(1000);
        SEXPECT(gR.status(0).state == tl::SlotStatus::Stopped && gSink.notes.size() == notes, "stopped (%d)", how);
    }
    resetHost();
}

void testNewHost() {
    start();
    ask("1 lit on\n");
    ask(body("2 eval", "d1 $ s \"bd_01*4\""));
    run(2000);
    feed("3 list functions\n");
    uint8_t some[10];
    SEXPECT(gS.send(some, 10) == 10, "half a line");
    gR.mute(0, true);
    gR.update();
    SEXPECT(gS.receive((const uint8_t*)"4 eval 100\nd1", 13, gNow) == 0, "waits for the list");
    gS.connected();
    SEXPECT(drain() == "", "nothing from before");
    expectReply("1 unmute\n", "@1 ok\n@! slot slot=1 state=stopped hash=00000000 next=00000000 muted=0\n");
    const size_t notes = gSink.notes.size();
    run(2000);
    SEXPECT(drain() == "" && gSink.notes.size() == notes, "lit is off, and the patterns of the host before have stopped");
    feed("1 eval 100\nd1 $ s");
    gS.connected();
    expectReply("1 unmute\n", "@1 ok\n");  // not the rest of a body
    feed("1 eval x\n");
    gS.connected();
    expectReply("2 unmute\n", "@2 ok\n");

    // the same without connected(), for a device that can't tell: hello starts over
    ask("1 lit on\n");
    gR.mute(0, true);
    gR.update();
    feed("3 unmute\n1 hello 3\n");
    const std::string got = drain();
    SEXPECT(linesOf(got).size() == 2 && got.rfind("@3 ok\n@1 ok proto=3 ", 0) == 0, "old events go, replies don't: [%s]", got.c_str());
    run(1000);
    SEXPECT(!has(drain(), "@! lit"), "lit is off");
    gS.warn("name", 0, "one");
    gS.warn("name", 0, "two");
    SEXPECT(gS.send(some, 10) == 10, "half an event");
    feed("2 hello 3\n");
    const std::vector<std::string> lines = linesOf(std::string((const char*)some, 10) + drain());
    SEXPECT(lines.size() == 2 && lines[0] == "@! warn code=name slot=1 msg=\"one\"" && lines[1].rfind("@2 ok ", 0) == 0,
            "a line it has begun is finished: [%s]", lines[0].c_str());
}

// ---- the device's own project ---------------------------------------------------------------------

// The project's tempo: setcps sets it, and the status has it.
void testTempo() {
    start();
    gSeq.playing = false;
    pass();
    expectReply("4 status\n", "@4 ok cps=0.5 now=" + std::to_string(gR.nowMs()) + " play=0\n");
    expectReply(body("5 eval", "setcps 0.75"), "@5 ok cps=0.75\n");
    SEXPECT(gHost.bpm == 180, "the project's tempo: %f", (double)gHost.bpm);
    gHost.external = true;
    expectError(body("6 eval", "setcps 1"), "6", "unsupported");
    gHost.external = false;
    gSeq.playing = true;
    run(100);
    const std::string playing = ask("7 status\n");
    SEXPECT(has(playing, " cps=0.75 ") && has(playing, " play=1\n"), "[%s]", playing.c_str());
}

// A Tracker that loads no patches: `synth` is refused, whatever its arguments.
void testNoLoads() {
    gHost.canLoad = false;
    start();
    expectError(body("3 synth 1 4", "glass_pad"), "3", "unsupported");  // the body is read first
    expectError(body("3 synth 99 99", "x"), "3", "unsupported");
    expectReply("4 unmute\n", "@4 ok\n");
    SEXPECT(gHost.loads.empty(), "nothing is loaded");
    resetHost();
}

void testDeviceEvents() {
    start();
    gR.tick(Transport{true, 0, 120});
    gS.transportChanged(true);
    gR.tick(Transport{false, 0, 120});
    SEXPECT(linesOf(drain()).size() == 1, "one transport event");
    gS.transportChanged(false);
    SEXPECT(drain() == "@! transport play=0 cps=0.5\n", "Stop");
    gS.tracksChanged(8, 24);
    SEXPECT(drain() == "@! tracks tracks=8 voicetotal=24\n", "tracks");
    SEXPECT(has(ask("1 hello 3\n"), " tracks=8 ") && has(ask("1 hello 3\n"), " voicetotal=24 "), "hello has the new ones");
    gS.liveChanged(true);
    SEXPECT(drain() == "@! live on=1\n", "live");
    gS.libraryChanged();
    SEXPECT(drain() == "@! library\n", "a sample was loaded");
    for (int i = 0; i < 400; i++) gS.warn("name", 0, "something or other");
    for (int i = 0; i < 100; i++) gS.libraryChanged();
    std::string rest = drain();
    SEXPECT(rest.size() > 11 && rest.substr(rest.size() - 11) == "@! library\n" && count(rest, "library") < 100, "later, once");

    // no room: the last of each comes later, once
    for (int i = 0; i < 400; i++) gS.warn("name", 0, "something or other");
    for (int i = 0; i < 3; i++) {
        gS.transportChanged(i != 1);
        gS.tracksChanged(4 * (i + 1), 32);
        gS.liveChanged(i == 1);
    }
    std::string transport, tracks, live;  // the last one of each
    int early = 0;                        // short ones still found a place behind the warnings
    for (const std::string& l : linesOf(drain())) {
        if (l.rfind("@! transport ", 0) == 0) transport = l, early++;
        if (l.rfind("@! tracks ", 0) == 0) tracks = l, early++;
        if (l.rfind("@! live ", 0) == 0) live = l, early++;
    }
    SEXPECT(transport == "@! transport play=1 cps=0.5", "the last transport: [%s]", transport.c_str());
    SEXPECT(tracks == "@! tracks tracks=12 voicetotal=32", "the last tracks: [%s]", tracks.c_str());
    SEXPECT(live == "@! live on=0" && early < 9, "the last live: [%s], %d events", live.c_str(), early);
    SEXPECT(drain() == "", "each only once");
    gS.transportChanged(false);
    feed("2 hello 3\n");
    SEXPECT(linesOf(drain()).size() == 1, "a new session has no old events");
}

// The tempo is turned on the Tracker.
void testTempoEvent() {
    start();
    ask("1 hello 3\n");
    uint32_t now = 1000;
    const auto turn = [&](float bpm) {
        gR.tick(Transport{false, 0, bpm});
        gS.poll(now += 10);
        return drain();
    };
    SEXPECT(turn(120) == "", "the same tempo");
    SEXPECT(turn(180) == "@! transport play=0 cps=0.75\n", "another one");
    std::string got;
    for (int i = 1; i <= 100; i++) got += turn(180 + (float)i * 0.6f);  // for a second
    const std::vector<std::string> lines = linesOf(got);
    SEXPECT(lines.size() == 100, "every change as the host reports it: %zu events", lines.size());
    SEXPECT(!lines.empty() && lines.back() == "@! transport play=0 cps=1", "the last one: [%s]", got.c_str());
    SEXPECT(turn(240) == "" && turn(240.0001f) == "", "no change that shows in the event's 6 digits");
    gHost.live = false;
    now += 1000;
    SEXPECT(turn(120) == "", "not with Live off");
    gHost.live = true;
    start();
    for (int i = 0; i < 400; i++) gS.warn("name", 0, "something or other");
    now = 5000;
    gR.tick(Transport{false, 0, 60});
    gS.poll(now);
    SEXPECT(count(drain(), "@! transport play=0 cps=0.25") == 1, "later, when there is room");
}

void testBye() {
    start();
    gS.warn("name", 0, "one");
    feed("1 list functions\n");
    gS.bye();
    const std::string got = drain();
    SEXPECT(got.rfind("@! bye\n@1 item ", 0) == 0 && count(got, "@! bye") == 1, "first in line: [%s]", got.substr(0, 40).c_str());
    feed("2 list functions\n");
    uint8_t some[8];
    SEXPECT(!gS.midLine() && gS.send(some, 8) == 8 && gS.midLine(), "a line is partly sent");
    gS.bye();
    const std::vector<std::string> lines = linesOf(drain(5));
    SEXPECT(lines.size() > 2 && lines[1] == "@! bye", "after the line that has begun");
    SEXPECT(!gS.midLine(), "all sent");
    gS.bye();
    gS.connected();
    SEXPECT(drain() == "", "not for the next host");
}

void testLiveOff() {
    start();
    ask(body("1 eval", "d1 $ s \"bd_01\""));
    gHost.live = false;
    SEXPECT(has(ask("1 hello 3\n"), " live=off\n"), "hello says it");
    const std::string off = " err code=off msg=\"Live mode is off on the Tracker\"\n";
    for (const char* request : {"status", "hush", "mute 1 on", "list patches", "lit on", "nonsense"})
        expectReply(std::string("2 ") + request + "\n", "@2" + off);
    expectReply(body("3 eval", "d2 $ s \"bd_01\"") + body("4 synth 1 4", "x") + "5 unmute\n", "@3" + off + "@4" + off + "@5" + off);
    expectError("6 hello 1\n", "6", "version");
    SEXPECT(gR.status(1).state == tl::SlotStatus::Stopped && !gR.status(0).muted, "nothing changed");
    gHost.live = true;
    expectReply("7 unmute\n", "@7 ok\n");
}

void testMidRequest() {
    start();
    SEXPECT(!gS.midRequest(), "nothing came yet");
    feed("5 ev");
    SEXPECT(gS.midRequest(), "half a line");
    feed("al 10\n");
    SEXPECT(gS.midRequest(), "the body is missing");
    feed("d1 $");
    SEXPECT(gS.midRequest(), "half a body");
    feed(" s \"a\"");
    SEXPECT(!gS.midRequest(), "done");
    feed("5 hello 3\n");
    SEXPECT(!gS.midRequest(), "a whole line");
    feed("6 eval x\n");
    SEXPECT(gS.midRequest(), "input is skipped");
    gS.poll(gNow);
    gS.poll(gNow + 300);
    SEXPECT(!gS.midRequest(), "until it is quiet");
}

// ---- anything at all ----------------------------------------------------------------------------

void testRandom() {
    resetHost();
    start();
    const std::string tune = "d1 $ s \"bd_01*4\"";
    ask(body("1 eval", tune));
    ask("2 lit on\n");
    std::mt19937 rng(20261218);
    auto below = [&](int n) { return (int)(rng() % (uint32_t)n); };
    const char* const starts[] = {"1 eval ", "2 eval 30\nd2 $ s \"", "3 synth 2 0 ", "4 synth 2 0 4\nacid", "5 list patches\n",
                                  "6 status\n", "7 mute 3 on\n", "8 lit on\n", "9 hello 2\n", "10 eval 4096\n", "11 eval 12\nd2 $ ", "12 "};
    size_t sent = 0;
    int answers = 0, broken = 0, stopped = 0;
    std::string line;
    while (sent < 1000000) {
        std::string in;
        if (below(3)) in = starts[below((int)(sizeof starts / sizeof starts[0]))];
        for (int n = below(4) ? below(60) : below(3000); n > 0; n--) in += (char)(below(4) ? rng() : 32 + rng() % 95);
        if (below(2)) in += '\n';
        sent += in.size();
        size_t taken = 0;
        while (taken < in.size()) {
            taken += (size_t)gS.receive((const uint8_t*)in.data() + taken, (int)(in.size() - taken), gNow);
            pass();
            uint8_t out[200];
            while (const int n = gS.send(out, 1 + below(200)))
                for (int i = 0; i < n; i++) {
                    if (out[i] != '\n') {
                        line += (char)out[i];
                        continue;
                    }
                    // text that isn't UTF-8 may come back as it is
                    broken += line.empty() || line[0] != '@' || line.size() > 1023;
                    answers += line.size() > 1 && line[1] != '!';
                    line.clear();
                }
        }
        for (const fake::FakeHost::Load& l : gHost.loads) gR.loadDone(l.slot, below(2), nullptr);
        gHost.loads.clear();
        run(below(3) ? 270 : below(5) ? 5 : 1100);
        const tl::SlotStatus s = gR.status(0);
        stopped += s.state == tl::SlotStatus::Stopped;
    }
    SEXPECT(broken == 0 && answers > 500, "%d broken lines, %d answers", broken, answers);
    const int notes = notesOfSlot0();
    run(6000);
    SEXPECT(stopped == 0 && notesOfSlot0() - notes >= 11, "the pattern plays on: %d notes", notesOfSlot0() - notes);
    ask("\n");  // ends what the last bytes began, as a host does before it starts again
    run(1000);
    drain();
    const std::string got = ask("77 status\n");
    SEXPECT(has(got, "@77 item slot=1 state=playing hash=" + hashOf(tune)) && has(got, "@77 ok "), "[%s]", got.c_str());
    resetHost();
}

}  // namespace

void testServer(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    resetHost();
    testHello();
    testLists();
    testEval();
    testSlots();
    testFailedSlot();
    testSynth();
    testBadRequests();
    testPieces();
    testQuiet();
    testRecovery();
    testText();
    testEvents();
    testLit();
    testLitAgain();
    testBlocked();
    testMissedEvents();
    testSessionEnds();
    testNewHost();
    testTempo();
    testNoLoads();
    testDeviceEvents();
    testTempoEvent();
    testBye();
    testLiveOff();
    testMidRequest();
    resetHost();
    testRandom();
    printf("server: %s (%zu bytes)\n", fail == f0 ? "ok" : "FAILED", sizeof(tl::Server));
}
