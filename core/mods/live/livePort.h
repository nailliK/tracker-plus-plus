// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// The USB serial port that Live mode shares with the developer console (tracker-live's docs/protocol.md,
// docs/developer_guide.md section 6). One reader: a line that starts with a digit is a request of the protocol
// and goes to Live mode with its body, every other line to the console. One writer: whole lines only, Live
// mode's first.
//
// tl::Server answers while the Config switch is On. It runs on Live mode's stack, so its input waits here for
// live.cpp's pass(). Otherwise (the switch Off, or the engine stopped after a stack overflow) the port answers
// each request itself with `err code=off`, at once, and nothing of the engine runs.
//
// The classes here are pure (tests/test_live_port.cpp); livePort.cpp joins them to the console and the engine.

#ifndef MODS_LIVE_LIVEPORT_H_
#define MODS_LIVE_LIVEPORT_H_

#include "modsBuild.h"

#if MT_HAS_LIVE || defined(MT_HOST_TEST)

#include <cstddef>
#include <cstdint>

namespace mods
{
namespace live
{
namespace port
{

// Bytes in order. Set up with clear(): these types have no constructors, as the port is in SDRAM (modsSdram.h).
template <int kSize>
class Fifo
{
  public:
    void clear()
    {
        head = count = 0;
        last = '\n';
    }
    bool empty() const { return count == 0; }
    int room() const { return kSize - count; }
    bool endsLine() const { return last == '\n'; } // the last byte ever put in ended a line
    uint8_t front() const { return bytes[head]; }
    void pop()
    {
        head = (head + 1) % kSize;
        count--;
    }
    void push(uint8_t byte)
    {
        bytes[(head + count) % kSize] = byte;
        count++;
        last = byte;
    }
    void push(const char* text)
    {
        while (*text != '\0')
        {
            push(static_cast<uint8_t>(*text++));
        }
    }

  private:
    uint8_t bytes[kSize];
    int head, count;
    uint8_t last;
};

// Whose the next byte of input is.
class Router
{
  public:
    enum class To : uint8_t
    {
        console,
        live,
    };
    void reset() { inConsoleLine = false; } // the port was opened
    // liveMidRequest: a request or its body is partly read, or input is being skipped.
    To route(uint8_t byte, bool liveMidRequest);

  private:
    bool inConsoleLine;
};

// Reads requests as tl::Server does, and answers them with an error: a line, and for `eval` and `synth` the body
// whose length is the line's last number.
class Refuser
{
  public:
    static constexpr int kReplyBytes = 128; // the longest answer, and more

    void reset(); // the next byte begins a line
    bool midRequest() const { return state != State::line || length > 0; }
    // Returns the id of the request that this byte completed, 0 = none. reply() has the answer then.
    uint32_t take(uint8_t byte, uint32_t nowMs);
    // Time limits: a body that stopped (returns its id), and the silence that ends the skipping of input.
    uint32_t poll(uint32_t nowMs);
    // The whole line; reason: Live mode's own, for a request that has nothing else wrong.
    void reply(char (&out)[kReplyBytes], uint32_t id, const char* reason) const;

  private:
    enum class State : uint8_t
    {
        line,
        body,
        skipLine, // until the LF
        skipAll,  // until kQuietMs without input
    };
    enum class Answer : uint8_t
    {
        off,
        badLength,
        tooLongBody,
        tooLongLine,
        timeout,
    };
    void beginLine();
    void addToWord(uint8_t byte);
    uint32_t endLine();
    uint32_t skipAllAfter(Answer why);

    State state;
    Answer answer;
    int length;      // of the line so far
    int words;       // of the line so far, the last one maybe not ended
    bool inWord;
    bool pendingCr;  // a CR that ends the line if an LF follows
    uint32_t id;     // 0 = not one
    uint32_t number; // the last word's, kNotANumber if it isn't one
    char command[8]; // the second word, cut
    int commandLength;
    int bodyLeft;
    uint32_t lastInputMs;
};

// Mixes the lines of Live mode and the console's text for the computer.
class Writer
{
  public:
    static constexpr int kLeastLogBytes = 64;       // the console's note about dropped bytes needs its room
    static constexpr uint32_t kLogLineMs = 250;     // a line of log that isn't ended by then is ended here

    void reset();
    bool midLine() const { return inLiveLine; }
    void hostOpened(); // what the last program got of a line is ended before anything else
    size_t writeLog(uint8_t* out, size_t cap, size_t (*log)(uint8_t*, size_t)); // the console's alone
    void bye(bool wanted) { byeWanted = wanted; }
    template <int kSize>
    size_t write(uint8_t* out, size_t cap, Fifo<kSize>& live, size_t (*log)(uint8_t*, size_t), uint32_t nowMs)
    {
        size_t n = 0;
        if (cutLine && cap > 0)
        {
            out[n++] = '\n';
            cutLine = false;
        }
        while (true)
        {
            if (!inLogLine)
            {
                n += writeBye(out + n, cap - n);
                while (n < cap && !live.empty() && !(byeWanted && !inLiveLine))
                {
                    out[n] = live.front();
                    live.pop();
                    inLiveLine = out[n++] != '\n';
                    if (!inLiveLine)
                    {
                        n += writeBye(out + n, cap - n);
                    }
                }
                if (inLiveLine || byeWanted)
                {
                    return n; // the rest of the line comes first
                }
            }
            if (cap - n < static_cast<size_t>(kLeastLogBytes))
            {
                return n;
            }
            const size_t got = log(out + n, cap - n);
            if (got == 0)
            {
                if (!inLogLine || (live.empty() && !byeWanted) || !logWaitedLongEnough(nowMs))
                {
                    return n;
                }
                out[n++] = '\n';
                inLogLine = false;
                continue;
            }
            n += got;
            inLogLine = out[n - 1] != '\n';
            waiting = false;
        }
    }

  private:
    size_t writeBye(uint8_t* out, size_t cap);
    bool logWaitedLongEnough(uint32_t nowMs);

    bool inLiveLine, inLogLine;
    bool cutLine;
    bool byeWanted;
    bool waiting; // Live mode, for the end of a line of log
    uint32_t waitingSinceMs;
};

// The port, with the server as a parameter (tl::Server, or the tests' own).
class Port
{
  public:
    static constexpr int kPacketBytes = 512;
    static constexpr int kInBytes = 2 * kPacketBytes;
    static constexpr int kOutBytes = 2048;

    using Console = void (*)(const uint8_t* data, size_t length);

    void init(Console console);

    // -- the USB interrupt --
    void hostOpen(bool open);
    // The bus was configured afresh: the packet that waited for room is dropped by the USB side, nobody has the port.
    void busReset();

    // -- main loop: DevConsole --
    // alone: the server doesn't run, the port answers by itself; reason: what it says then.
    void rx(const uint8_t* data, size_t length, uint32_t nowMs, const char* alone);
    bool rxReady();
    size_t tx(uint8_t* out, size_t cap, size_t (*log)(uint8_t*, size_t), uint32_t nowMs, const char* alone);
    bool midLine() const { return writer.midLine(); }
    void bye();

    // An editor has the port open: a program that has sent a request since it opened it.
    bool hostConnected() const { return isOpen && opens == seenOpens && spoke; }

    // -- live.cpp's pass, on Live mode's stack --
    // Everything that came in, as long as the server has room for its replies.
    template <class Server>
    void receive(Server& server, uint32_t nowMs)
    {
        syncOpened();
        if (!serving)
        {
            serving = true;
            refusing = refuser.midRequest();
        }
        if (seenCloses != closes) // the editor has gone: its patterns stop (tl::Server::hangup)
        {
            seenCloses = closes;
            server.hangup();
        }
        if (forget)
        {
            server.connected();
            forget = false;
        }
        while (!in.empty())
        {
            const uint8_t byte = in.front();
            if (refusing) // a request that began while the port was alone
            {
                if (!canAnswer())
                {
                    return;
                }
                if (refuser.midRequest())
                {
                    in.pop();
                    refuse(refuser.take(byte, nowMs), kLiveOff);
                    continue;
                }
                refusing = false;
            }
            const bool mid = server.midRequest();
            if (!mid)
            {
                refuser.reset();
            }
            if (router.route(byte, mid) == Router::To::console)
            {
                consoleLines.push(byte); // as big as the input, and emptied after each pass
                in.pop();
                continue;
            }
            // The refuser reads along: it knows the request if the server stops, and where it ends.
            Refuser next = refuser;
            const uint32_t id = next.take(byte, nowMs);
            if (server.receive(&byte, 1, nowMs) == 0) // it may stop the engine: serverFailed() goes on from here
            {
                return; // no room for a reply: the computer has to read first
            }
            refuser = next;
            in.pop();
            if (id != 0)
            {
                spoke = true;
            }
        }
        // all of it read first, as tl::Server does (server.poll() after this): a body that stopped
        if (refusing && canAnswer())
        {
            refuse(refuser.poll(nowMs), kLiveOff);
        }
    }
    template <class Server>
    void send(Server& server)
    {
        while (hostConnected() && out.room() > 0)
        {
            uint8_t bytes[128];
            const int room = out.room() < static_cast<int>(sizeof(bytes)) ? out.room() : static_cast<int>(sizeof(bytes));
            const int n = server.send(bytes, room);
            for (int i = 0; i < n; i++)
            {
                out.push(bytes[i]);
            }
            if (n < room)
            {
                return;
            }
        }
    }
    // The switch went Off: what the server still has to say goes out, `live on=0` with it. Until then the input
    // waits. Then the port is alone.
    template <class Server>
    void finish(Server& server)
    {
        syncOpened();
        if (!forget)
        {
            send(server);
        }
        if (forget || !hostConnected() || out.room() > 0)
        {
            if (!server.midRequest())
            {
                refuser.reset();
            }
            server.connected(); // forgets half a request too: the refuser goes on with it
            forget = false;
            beAlone();
        }
    }
    bool serverServes() const { return serving; }

    // -- main loop, main stack --
    void consoleInput(); // after a pass: the console's lines out of what it read
    // The engine has stopped for good, maybe inside receive(). wasOn: Live was on.
    void serverFailed(bool wasOn);
    // What waits, answered by the port itself. Nothing while the server serves.
    void serveAlone(uint32_t nowMs, const char* reason);

  private:
    static constexpr const char* kLiveOff = "Live mode is off on the Tracker"; // tl::Server's

    void syncOpened(); // the port was opened since: forgets the program before
    void beAlone();
    bool canAnswer() const { return out.endsLine() && out.room() >= Refuser::kReplyBytes; }
    void refuse(uint32_t id, const char* reason);

    Console console;
    Fifo<kInBytes> in, consoleLines;
    Fifo<kOutBytes> out;
    Router router;
    Refuser refuser;
    Writer writer;

    volatile bool isOpen;
    volatile uint32_t opens; // so far
    volatile uint32_t closes;
    volatile bool dropNext;  // the packet that waits came from the program before
    volatile bool held;      // a packet waits for room
    uint32_t seenOpens, seenCloses;
    bool spoke;    // a whole request came since the port was opened
    bool forget;   // the server has to
    bool serving;  // the server has the port, not the port alone
    bool refusing; // the request being read is the refuser's
    bool untoldOff; // `live on=0` waits for room
};

// -- livePort.cpp --
void init();          // boot: joins the port to the console
void receive();       // on Live mode's stack, first in a pass
void send();          // and last
bool finishing();     // the switch is Off and the server hasn't finished
void finish();        // on Live mode's stack: one step of that
void afterPass();     // main stack, after each of these
void serverFailed(bool wasOn);
bool hostConnected(); // for the screen: an editor has the port open

} // namespace port
} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE || MT_HOST_TEST

#endif /* MODS_LIVE_LIVEPORT_H_ */
