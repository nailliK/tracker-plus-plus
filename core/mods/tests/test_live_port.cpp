// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
//
// Host tests for the serial port that Live mode shares with the developer console (core/mods/live/livePort.h):
// whose a byte is, what the port answers by itself, and how the lines of both are mixed. The real server and
// console are in tools/emu/test_live.py's port sections.

#include "live/livePort.h"

#include <cstdio>
#include <string>
#include <vector>

using namespace mods::live::port;

namespace
{

int failures = 0;
int checks = 0;

void check(bool condition, const std::string& name)
{
    checks++;
    if (!condition)
    {
        failures++;
        printf("FAIL %s\n", name.c_str());
    }
}
#define CHECK(x) check((x), #x)

void same(const std::string& got, const std::string& want, const std::string& name)
{
    check(got == want, name + ": got '" + got + "', want '" + want + "'");
}

constexpr char kOff[] = "Live mode is off in Config > Mods";
std::string off(int id)
{
    return "@" + std::to_string(id) + " err code=off msg=\"" + kOff + "\"\n";
}

// Reads requests as tl::Server does: a line, and the body of `eval LEN`. Answers "@<id> ok".
struct FakeServer
{
    std::string line, output, got;
    int body = 0, connectedCalls = 0, hangups = 0;
    int room = 100; // replies it can still take
    bool midRequest() const { return body > 0 || !line.empty(); }
    void hangup() { hangups++; }
    void connected()
    {
        connectedCalls++;
        line.clear();
        body = 0;
        output.clear();
    }
    int receive(const uint8_t* data, int, uint32_t)
    {
        if (room == 0)
        {
            return 0;
        }
        const char c = static_cast<char>(*data);
        got += c;
        if (body > 0)
        {
            if (--body == 0)
            {
                answer();
            }
            return 1;
        }
        if (c != '\n')
        {
            line += c;
            return 1;
        }
        const size_t at = line.find(" eval ");
        if (at != std::string::npos)
        {
            body = std::stoi(line.substr(at + 6));
        }
        if (body == 0)
        {
            answer();
        }
        return 1;
    }
    void answer()
    {
        output += "@" + line.substr(0, line.find(' ')) + " ok\n";
        line.clear();
        room--;
    }
    int send(uint8_t* out, int cap)
    {
        int n = 0;
        while (n < cap && !output.empty())
        {
            out[n++] = static_cast<uint8_t>(output[0]);
            output.erase(0, 1);
        }
        return n;
    }
};

std::string consoleGot, logText;

size_t readLog(uint8_t* out, size_t cap)
{
    size_t n = 0;
    while (n < cap && n < logText.size())
    {
        out[n] = static_cast<uint8_t>(logText[n]);
        n++;
    }
    logText.erase(0, n);
    return n;
}

void toConsole(const uint8_t* data, size_t length)
{
    consoleGot.append(reinterpret_cast<const char*>(data), length);
}

struct Rig
{
    Port port;
    FakeServer server;
    uint32_t now = 5000;
    const char* alone = nullptr;

    explicit Rig(const char* reason = nullptr) : alone(reason)
    {
        consoleGot.clear();
        logText.clear();
        port.init(toConsole);
        port.hostOpen(true);
    }
    void rx(const std::string& text)
    {
        for (size_t i = 0; i < text.size(); i += Port::kPacketBytes)
        {
            const std::string packet = text.substr(i, Port::kPacketBytes);
            for (int tries = 0; tries < 10 && !port.rxReady(); tries++)
            {
                pass();
            }
            port.rx(reinterpret_cast<const uint8_t*>(packet.data()), packet.size(), now, alone);
        }
    }
    void pass()
    {
        port.receive(server, now);
        port.send(server);
        port.consoleInput();
    }
    std::string tx(size_t cap = 511)
    {
        std::vector<uint8_t> out(cap);
        const size_t n = port.tx(out.data(), cap, readLog, now, alone);
        return std::string(out.begin(), out.begin() + static_cast<long>(n));
    }
    std::string all(size_t cap = 511)
    {
        std::string text;
        for (std::string part = tx(cap); !part.empty(); part = tx(cap))
        {
            text += part;
        }
        return text;
    }
};

void testRouter()
{
    // l: Live mode, c: the console. mid: bytes of a request, from its first on
    const auto routeAll = [](const std::string& text, size_t mid = 0) {
        Router router;
        router.reset();
        std::string to;
        for (size_t i = 0; i < text.size(); i++)
        {
            const bool live = router.route(static_cast<uint8_t>(text[i]), i > 0 && i < mid) == Router::To::live;
            to += live ? 'l' : 'c';
        }
        return to;
    };
    CHECK(routeAll("ping\n") == "ccccc");
    CHECK(routeAll("1 hello 2\n", 10) == std::string(10, 'l'));
    CHECK(routeAll("5 eval 5\nd1 $ ping\n", 9 + 5) == std::string(14, 'l') + "ccccc");
    CHECK(routeAll("flash 12.ptf\r\n7 hush\n", 0).substr(0, 15) == std::string(14, 'c') + "l");
    CHECK(routeAll("ping\r7") == "cccccl");
    CHECK(routeAll("\n\n7") == "ccl");
}

void testWriter()
{
    const auto writer = [](const std::string& log, const std::string& live) {
        Writer w;
        w.reset();
        Fifo<256> fifo;
        fifo.clear();
        fifo.push(live.c_str());
        logText = log;
        uint8_t out[511];
        const size_t n = w.write(out, sizeof(out), fifo, readLog, 0);
        return std::string(reinterpret_cast<char*>(out), n);
    };
    same(writer("log text no LF", ""), "log text no LF", "text without an LF goes out as before");
    same(writer("log\n", "@1 ok\n"), "@1 ok\nlog\n", "whole lines, Live mode's first");
    same(writer("log\n", "@1 o"), "@1 o", "nothing of the log inside a line of Live mode's");

    Writer w;
    w.reset();
    Fifo<256> fifo;
    fifo.clear();
    uint8_t out[511];
    const auto write = [&](uint32_t now, size_t cap = 511) {
        const size_t n = w.write(out, cap, fifo, readLog, now);
        return std::string(reinterpret_cast<char*>(out), n);
    };
    logText = "half";
    same(write(0), "half", "half a line of log");
    fifo.push("@1 ok\n");
    same(write(10), "", "Live mode waits for its end");
    logText = " a line\nmore\n";
    same(write(20), " a line\nmore\n@1 ok\n", "and goes on after it");
    logText = "never ended";
    write(30);
    fifo.push("@2 ok\n");
    same(write(1000), "", "log text that nobody ends");
    same(write(1000 + Writer::kLogLineMs - 1), "", "is waited for");
    same(write(1000 + Writer::kLogLineMs), "\n@2 ok\n", "and then ended, so that Live mode isn't stuck");

    // cut into small packets, and a program that opens the port in the middle of a line
    fifo.push("@3 item name=\"x\"\n@4 ok\n");
    same(write(2000, 5), "@3 it", "a line over two packets");
    check(w.midLine(), "midLine");
    logText = "log\n";
    same(write(2000, 100), "em name=\"x\"\n@4 ok\n" "log\n", "its rest, before the log");
    check(!w.midLine(), "not midLine");
    fifo.push("@5 item");
    write(2100);
    fifo.clear();
    w.hostOpened();
    fifo.push("@1 ok\n");
    same(write(2200), "\n@1 ok\n", "the new program's first line is a line of its own");

    // bye goes before what waits, after the rest of a line
    fifo.push("@6 ok\n@7 ok\n");
    same(write(2300, 3), "@6 ", "a line begun");
    w.bye(true);
    same(write(2300), "ok\n@! bye\n@7 ok\n", "bye: before everything that waits, after the rest of a line");
    logText = "log";
    write(2400);
    w.bye(true);
    same(write(2400), "", "bye waits for a line of log");
    logText = "\n";
    same(write(2400), "\n@! bye\n", "and follows it");
}

void testShared()
{
    Rig r;
    r.rx("ping\n1 hello 2\n5 eval 13\nd1 $ s \"7 a\n\"ping\n");
    check(consoleGot.empty(), "the console's lines wait for the pass's end");
    r.pass();
    same(consoleGot, "ping\nping\n", "the console's lines, a body's not among them");
    same(r.server.got, "1 hello 2\n5 eval 13\nd1 $ s \"7 a\n\"", "the server's");
    same(r.all(), "@1 ok\n@5 ok\n", "its replies");

    // an editor is a program that has sent a request
    Rig t;
    t.pass();
    t.server.output = "@! live on=1\n";
    t.rx("ping\n");
    t.pass();
    check(!t.port.hostConnected(), "a terminal isn't an editor");
    same(t.all(), "", "and gets no line of Live mode's");
    t.port.bye();
    same(t.all(), "", "nor bye");
    t.rx("1 hello 2\n");
    t.pass();
    check(t.port.hostConnected(), "after a request it is");
    same(t.all(), "@! live on=1\n@1 ok\n", "events and replies");
    t.port.bye();
    same(t.all(), "@! bye\n", "bye");
    t.port.hostOpen(false);
    check(!t.port.hostConnected(), "closed: not connected");
    t.port.bye();
    t.port.hostOpen(true);
    check(!t.port.hostConnected(), "opened by the next one: not yet");
    same(t.all(), "", "a bye to nobody isn't kept for the next");

    // no reply more than the server has room for: the input stays, and the packet after it waits at the computer
    Rig f;
    f.server.room = 1;
    f.rx("1 a\n2 b\nping\n");
    f.pass();
    same(f.server.got, "1 a\n", "one request taken");
    check(f.port.rxReady(), "there is room for a packet");
    f.port.rx(reinterpret_cast<const uint8_t*>(std::string(512, '\n').data()), 512, 0, nullptr);
    f.port.rx(reinterpret_cast<const uint8_t*>(std::string(100, '\n').data()), 100, 0, nullptr);
    check(!f.port.rxReady(), "then there is none");
    f.server.room = 1;
    f.pass();
    same(f.server.got, "1 a\n2 b\n", "the next when there is room");
    check(consoleGot.substr(0, 5) == "ping\n" && f.port.rxReady(), "and what follows");

    // every request that came in, in one pass
    Rig b;
    b.rx("1 a\n2 b\n");
    b.pass();
    same(b.server.got, "1 a\n2 b\n", "both requests in one pass");

    // 6,000 bytes of replies through the 2 KB queue
    Rig q;
    q.rx("1 a\n");
    q.pass();
    q.all();
    std::string many;
    for (int i = 0; i < 500; i++)
    {
        many += "@1 item " + std::to_string(i) + "\n";
    }
    q.server.output = many;
    std::string text;
    for (int i = 0; i < 100; i++)
    {
        q.pass();
        text += q.tx();
    }
    same(text, many, "a long list, whole and in order");
}

void testReopened()
{
    // Review Focus 3: the cable is pulled, or the editor quits, in the middle of a body
    Rig r;
    r.rx("1 hello 2\n5 eval 20\nd1 $ s");
    r.pass();
    check(r.server.midRequest(), "half a body");
    r.tx(3);
    const int before = r.server.connectedCalls;
    r.port.hostOpen(false);
    r.port.hostOpen(true);
    r.rx("ping\n");
    r.pass();
    same(consoleGot, "ping\n", "half a body, then the port opened again: a line for the console");
    check(r.server.connectedCalls == before + 1, "and the server knows of the new program");
    check(r.server.hangups == 1, "and that the one before has gone (tl::Server::hangup: its patterns stop)");
    r.rx("1 hello 2\n");
    r.pass();
    same(r.all(), "\n@1 ok\n", "whose hello is answered, on a line of its own");

    // half a line of the console's, and, with the port alone, half a body
    Rig h;
    h.rx("pi");
    h.pass();
    h.port.hostOpen(false);
    h.port.hostOpen(true);
    h.rx("1 hello 2\n");
    h.pass();
    same(h.server.got, "1 hello 2\n", "half a line of the console's, then the port opened again: a request");
    Rig a(kOff);
    a.rx("5 eval 20\nd1 $ s");
    a.port.hostOpen(false);
    a.port.hostOpen(true);
    a.rx("ping\n6 hush\n");
    same(consoleGot + a.all(), "ping\n" + off(6), "the same with the switch Off");

    // hostOpen(true) again (the other line of the port changed) is no new program
    const int calls = r.server.connectedCalls;
    r.port.hostOpen(true);
    r.pass();
    check(r.server.connectedCalls == calls && r.port.hostConnected(), "DTR as it was: the same program");

    // the last program's packet still waited in the USB driver
    Rig p;
    p.server.room = 0;
    p.rx("1 a\n" + std::string(600, '9'));
    check(!p.port.rxReady(), "a packet waits");
    p.port.hostOpen(false);
    p.port.hostOpen(true);
    p.rx("99999\n");
    p.server.room = 5;
    p.rx("2 hello 2\n");
    p.pass();
    same(p.server.got, "2 hello 2\n", "a packet of the program before is dropped");
}

void testAlone()
{
    const auto answer = [](const std::string& text) {
        Rig r(kOff);
        r.rx(text);
        return r.all();
    };
    same(answer("7 hello 2\n"), "@7 err code=off msg=\"Live mode is off in Config > Mods\"\n", "hello");
    same(answer("7 hello 2\r\n"), off(7), "with a CR");
    same(answer("7 status\n8 hush\n"), off(7) + off(8), "two requests");
    same(answer("7 eval 12\nd1 $\n8 hush\n9 hush\n"), off(7) + off(9), "a body isn't read, also where it looks like a request");
    same(answer("7 synth 1 4 7\n8 hush\n9 hush\n"), off(7) + off(9), "synth's neither");
    same(answer("7 eval 0\n8 hush\n"), off(7) + off(8), "an empty body");
    same(answer("7 eval\n8 mute 2 on\n"), off(7) + off(8), "eval without a length has no body");
    same(answer("7 eval x\n8 hush\n"), "@7 err code=toolong msg=\"the length isn't a number\"\n", "a bad length: input is skipped");
    same(answer("7 eval 65536\nd1 $ silence\n"), "@7 err code=toolong msg=\"the text is too long\"\n", "a body over the limit");
    same(answer("0 hush\n12x hush\n2147483648 hush\n5 hush\n"), off(5), "lines without a valid id aren't answered");
    same(answer("6 " + std::string(1100, 'x')), "@6 err code=toolong msg=\"the line is too long\"\n", "a long line");
    same(answer("6x " + std::string(1100, 'x') + "\n7 hush\n"), off(7), "a long line without an id");

    Rig r(kOff);
    r.rx("ping\n7 ev");
    same(consoleGot, "ping\n", "the console's line, at once");
    same(r.all(), "", "half a request: no answer yet");
    r.rx("al 6\nd1");
    r.rx(" $ x");
    same(r.all(), off(7), "a request over four reads: one answer");
    r.rx("ping\n");
    same(consoleGot, "ping\nping\n", "then the console again");
    check(r.port.hostConnected(), "the editor is known");

    // a body that stops
    r.rx("8 eval 50\nd1");
    r.now += 999;
    same(r.all(), "", "a body may stop for a second");
    r.now += 1;
    same(r.all(), "@8 err code=timeout msg=\"the rest of the text didn't arrive\"\n", "then it is given up");
    r.rx("rest\n9 hush\n");
    same(r.all(), "", "and what still comes is skipped");
    r.now += 200;
    r.rx("10 hush\n");
    same(r.all(), off(10), "until it has been quiet");

    // an answer nobody reads holds up nothing but further requests
    Rig f(kOff);
    std::string many, want;
    for (int i = 1; i < 120; i++)
    {
        many += std::to_string(i) + " hush\n";
        want += off(i);
    }
    f.rx(many.substr(0, 512));
    f.rx(many.substr(512));
    std::string got;
    for (std::string part = f.tx(); !part.empty(); part = f.tx())
    {
        got += part;
    }
    same(got, want, "119 requests at once: all answered, in order");
}

void testHandOver()
{
    // the switch goes Off with replies, an event and half a body under way
    Rig r;
    r.rx("1 a\n");
    r.pass();
    r.all();
    r.rx("2 b\n3 eval 8\nd1");
    r.pass();
    std::string list;
    for (int i = 0; i < 300; i++)
    {
        list += "@2 item " + std::to_string(i) + "\n";
    }
    r.server.output += list + "@! live on=0\n";
    int passes = 0;
    std::string text;
    r.rx("4 hush\n");
    while (r.port.serverServes() && passes < 50)
    {
        r.port.finish(r.server);
        text += r.tx();
        passes++;
    }
    check(!r.port.serverServes() && passes > 2 && passes < 50, "the server finishes in " + std::to_string(passes) + " passes");
    r.alone = kOff;
    text += r.all();
    r.rx("h\n5 hush\n");
    text += r.all();
    // 3's body is 8 bytes: "d1", "4 hush" is in it, then "\nh\n" isn't a request
    same(text, "@2 ok\n" + list + "@! live on=0\n" + off(3) + off(5), "all it had to say, then the port alone");
    check(!r.server.midRequest(), "the server has forgotten the half request");

    // On again with half a request of the port's own under way
    r.rx("6 eval 6\nd1 ");
    r.alone = nullptr;
    r.rx("$ x7 c\n");
    r.pass();
    same(r.all(), "@6 err code=off msg=\"Live mode is off on the Tracker\"\n@7 ok\n", "On again: the request begun before is refused, the next served");

    // nobody has the port open: nothing is kept for the next program
    Rig c;
    c.rx("1 a\n");
    c.pass();
    c.port.hostOpen(false);
    c.server.output = "@! live on=0\n";
    c.port.finish(c.server);
    check(!c.port.serverServes(), "with the port closed it is done at once");
    c.port.hostOpen(true);
    c.alone = kOff;
    same(c.all(), "", "and nothing of it is left");

    // the engine stops for good, inside the request it was working on
    Rig o;
    o.rx("1 a\n");
    o.pass();
    o.all();
    o.server.output = "@1 item half a li";
    o.rx("2 eval 3\nab");
    o.pass();
    o.port.serverFailed(true);
    o.alone = "stopped";
    o.rx("c3 hush\n");
    same(o.all(), "@1 item half a li\n@! live on=0\n@2 err code=off msg=\"stopped\"\n@3 err code=off msg=\"stopped\"\n",
         "a stopped engine: its line ended, live on=0, and its request and the next answered");
}

// Review of 21e96e9 and 86d37a8: the port reads what came before it gives up on a body; a bus reset; the limits.
void testReview()
{
    // the switch Off, half a body, then the main loop busy for 1.5 s while the rest arrives: read, not a timeout
    Rig r(kOff);
    r.rx("7 eval 11\nd1 $ ");
    r.now += 1500;
    r.rx("s \"x\"\n8 hush\n");
    same(r.all(), off(7) + off(8), "a body that came during a long pause is read first");
    r.now += 300;
    r.rx("9 hush\n");
    same(r.all(), off(9), "and the next request is answered");
    // the same with the server on again, the request the port's own
    Rig s(kOff);
    s.rx("1 a\n6 eval 11\nd1 $ ");
    s.all();
    s.alone = nullptr;
    s.now += 1500;
    s.rx("s \"x\"\n7 c\n");
    s.pass();
    same(s.all(), "@6 err code=off msg=\"Live mode is off on the Tracker\"\n@7 ok\n",
         "the server on again: the port's half request read to its end first, the next served");
    // a body that has really stopped is still given up, with the server on
    Rig t(kOff);
    t.rx("6 eval 12\nd1");
    t.alone = nullptr;
    t.now += 1000;
    t.pass();
    same(t.all(), "@6 err code=timeout msg=\"the rest of the text didn't arrive\"\n", "a body that stopped, the server on");

    // the bus is configured afresh while a packet waits for room: the USB side drops it, so the next isn't dropped
    Rig p;
    p.server.room = 0;
    p.rx("1 a\n" + std::string(600, '9'));
    check(!p.port.rxReady(), "a packet waits");
    p.port.hostOpen(true);
    p.pass();
    const int hangups = p.server.hangups;
    p.port.busReset();
    check(!p.port.hostConnected(), "after a bus reset nobody has the port");
    p.pass();
    check(p.server.hangups == hangups + 1, "and the server knows that the editor has gone");
    p.port.hostOpen(true);
    p.server.room = 5;
    p.rx("2 hello 2\n");
    p.pass();
    same(p.server.got, "2 hello 2\n", "the new program's first packet isn't dropped");

    // eval has 3 words and synth 5: with more, no body
    const auto answer = [](const std::string& text) {
        Rig a(kOff);
        a.rx(text);
        return a.all();
    };
    same(answer("7 eval 3 4\n8 hush\n"), off(7) + off(8), "eval with 4 words has no body");
    same(answer("7 synth 1 4 7 2\n8 hush\n"), off(7) + off(8), "synth with 6 words has no body");
    // tl::Server's limits: a line of 1,024 bytes with its LF, a body of 65,535
    same(answer("6 " + std::string(1021, 'x') + "\n7 hush\n"), off(6) + off(7), "a line of 1,024 bytes");
    same(answer("6 " + std::string(1022, 'x') + "\n7 hush\n"), "@6 err code=toolong msg=\"the line is too long\"\n",
         "a line of 1,025 bytes");
    same(answer("7 eval 65535\n" + std::string(65535, 'x') + "8 hush\n"), off(7) + off(8), "a body of 65,535 bytes");
    same(answer("7 eval 65536\n" + std::string(65536, 'x') + "8 hush\n"), "@7 err code=toolong msg=\"the text is too long\"\n",
         "a body of 65,536 bytes");

    // a refusal waits for the end of a line that the server has begun
    Rig h(kOff);
    h.rx("1 a\n6 eval 6\nd1 ");
    h.all();
    h.alone = nullptr;
    h.pass(); // the server hears of the program (FakeServer::connected empties its output)
    h.server.output = "@! slot half";
    h.pass();
    h.rx("$ x7 c\n");
    h.server.output = " a line\n";
    h.pass();
    h.pass();
    same(h.all(), "@! slot half a line\n@6 err code=off msg=\"Live mode is off on the Tracker\"\n@7 ok\n",
         "a refusal after the server's line, not inside it");

    // the console's note about dropped bytes is never cut: the log is asked with room for it (DevConsole.cpp)
    Writer w;
    w.reset();
    Fifo<256> fifo;
    fifo.clear();
    fifo.push("@1 ok\n");
    static bool told;
    told = false;
    const auto dropped = [](uint8_t* out, size_t cap) -> size_t {
        if (told)
        {
            return 0;
        }
        told = true; // as consoleTxRead: the count is taken, and the note written only if it fits
        const int n = snprintf(reinterpret_cast<char*>(out), cap, "\n@log dropped %lu bytes\n", 4294967295ul);
        return n > 0 && static_cast<size_t>(n) < cap ? n : 0;
    };
    uint8_t out[511];
    std::string text(reinterpret_cast<char*>(out), w.write(out, 6 + 20, fifo, dropped, 0));
    text += std::string(reinterpret_cast<char*>(out), w.write(out, sizeof(out), fifo, dropped, 0));
    same(text, "@1 ok\n\n@log dropped 4294967295 bytes\n", "the console's note about dropped bytes, whole");
}

} // namespace

int main()
{
    testRouter();
    testWriter();
    testShared();
    testReopened();
    testAlone();
    testHandOver();
    testReview();
    printf("%d checks, %d failed\n", checks, failures);
    return failures != 0 ? 1 : 0;
}
