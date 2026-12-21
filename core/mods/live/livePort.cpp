// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)

#include "livePort.h"

#if MT_HAS_LIVE || defined(MT_HOST_TEST)

#include <cstdio>
#include <cstring>

namespace mods
{
namespace live
{
namespace port
{

namespace
{
// As tl::Server has them.
constexpr uint32_t kBodyMs = 1000;
constexpr uint32_t kQuietMs = 200;
constexpr int kMaxLine = 1024; // LF included
constexpr uint32_t kMaxBody = 4096;
constexpr uint32_t kMaxId = 2147483647;
constexpr uint32_t kNotANumber = 0xFFFFFFFF;
constexpr char kBye[] = "@! bye\n";
constexpr size_t kByeBytes = sizeof(kBye) - 1;
constexpr char kNowOff[] = "@! live on=0\n";

bool isDigit(uint8_t byte)
{
    return byte >= '0' && byte <= '9';
}
} // namespace

// -- Router --

Router::To Router::route(uint8_t byte, bool liveMidRequest)
{
    if (!inConsoleLine && (liveMidRequest || isDigit(byte)))
    {
        return To::live;
    }
    inConsoleLine = byte != '\n' && byte != '\r'; // as the console ends its lines
    return To::console;
}

// -- Refuser --

void Refuser::reset()
{
    state = State::line;
    answer = Answer::off;
    lastInputMs = 0;
    bodyLeft = 0;
    beginLine();
}

void Refuser::beginLine()
{
    length = words = commandLength = 0;
    inWord = pendingCr = false;
    id = 0;
    number = kNotANumber;
}

void Refuser::addToWord(uint8_t byte)
{
    if (byte == ' ')
    {
        inWord = false;
        return;
    }
    if (!inWord)
    {
        inWord = true;
        words++;
        number = 0;
    }
    if (!isDigit(byte) || number == kNotANumber)
    {
        number = kNotANumber;
    }
    else
    {
        const uint32_t digit = byte - '0';
        number = number > (kMaxId - digit) / 10 ? kMaxId + 1 : number * 10 + digit; // too large stays too large
    }
    if (words == 1)
    {
        id = number <= kMaxId ? number : 0;
    }
    if (words == 2 && commandLength < static_cast<int>(sizeof(command)))
    {
        command[commandLength++] = static_cast<char>(byte);
    }
}

uint32_t Refuser::skipAllAfter(Answer why)
{
    const uint32_t refused = id;
    answer = why;
    beginLine();
    state = State::skipAll;
    return refused;
}

uint32_t Refuser::endLine()
{
    const bool eval = words == 3 && commandLength == 4 && memcmp(command, "eval", 4) == 0;
    const bool synth = words == 5 && commandLength == 5 && memcmp(command, "synth", 5) == 0;
    answer = Answer::off;
    if (id != 0 && (eval || synth))
    {
        if (number == kNotANumber || number > kMaxBody)
        {
            return skipAllAfter(number == kNotANumber ? Answer::badLength : Answer::tooLongBody);
        }
        if (number > 0)
        {
            const uint32_t request = id;
            bodyLeft = static_cast<int>(number);
            beginLine();
            id = request;
            state = State::body;
            return 0;
        }
    }
    const uint32_t request = id;
    beginLine();
    return request;
}

uint32_t Refuser::take(uint8_t byte, uint32_t nowMs)
{
    if (state == State::skipAll && nowMs - lastInputMs >= kQuietMs)
    {
        state = State::line;
    }
    lastInputMs = nowMs;
    switch (state)
    {
    case State::skipAll: return 0;
    case State::skipLine:
        if (byte == '\n')
        {
            state = State::line;
        }
        return 0;
    case State::body:
        if (--bodyLeft == 0)
        {
            const uint32_t request = id;
            beginLine();
            state = State::line;
            return request;
        }
        return 0;
    case State::line: break;
    }
    if (byte == '\n')
    {
        return endLine();
    }
    if (length == kMaxLine - 1)
    {
        if (id != 0)
        {
            return skipAllAfter(Answer::tooLongLine);
        }
        beginLine();
        state = State::skipLine;
        return 0;
    }
    length++;
    if (pendingCr)
    {
        pendingCr = false;
        addToWord('\r');
    }
    if (byte == '\r')
    {
        pendingCr = true;
    }
    else
    {
        addToWord(byte);
    }
    return 0;
}

uint32_t Refuser::poll(uint32_t nowMs)
{
    if (state == State::skipAll && nowMs - lastInputMs >= kQuietMs)
    {
        state = State::line;
    }
    if (state == State::body && nowMs - lastInputMs >= kBodyMs)
    {
        lastInputMs = nowMs;
        return skipAllAfter(Answer::timeout);
    }
    return 0;
}

void Refuser::reply(char (&out)[kReplyBytes], uint32_t request, const char* reason) const
{
    const char* code = "off";
    const char* message = reason;
    switch (answer)
    {
    case Answer::off: break;
    case Answer::badLength:
        code = "range";
        message = "the length isn't a number";
        break;
    case Answer::tooLongBody:
        code = "toolong";
        message = "the text is too long";
        break;
    case Answer::tooLongLine:
        code = "toolong";
        message = "the line is too long";
        break;
    case Answer::timeout:
        code = "timeout";
        message = "the rest of the text didn't arrive";
        break;
    }
    snprintf(out, sizeof(out), "@%lu err code=%s msg=\"%s\"\n", static_cast<unsigned long>(request), code, message);
}

// -- Writer --

void Writer::reset()
{
    inLiveLine = inLogLine = cutLine = byeWanted = waiting = false;
    waitingSinceMs = 0;
}

void Writer::hostOpened()
{
    cutLine = cutLine || inLiveLine;
    inLiveLine = byeWanted = false;
}

size_t Writer::writeBye(uint8_t* out, size_t cap)
{
    if (!byeWanted || inLiveLine || cap < kByeBytes)
    {
        return 0;
    }
    memcpy(out, kBye, kByeBytes);
    byeWanted = false;
    return kByeBytes;
}

size_t Writer::writeLog(uint8_t* out, size_t cap, size_t (*log)(uint8_t*, size_t))
{
    const size_t n = log(out, cap);
    if (n > 0)
    {
        inLogLine = out[n - 1] != '\n';
        waiting = false;
    }
    return n;
}

bool Writer::logWaitedLongEnough(uint32_t nowMs)
{
    if (!waiting)
    {
        waiting = true;
        waitingSinceMs = nowMs;
    }
    if (nowMs - waitingSinceMs < kLogLineMs)
    {
        return false;
    }
    waiting = false;
    return true;
}

// -- Port --

void Port::init(Console to)
{
    console = to;
    in.clear();
    consoleLines.clear();
    out.clear();
    router.reset();
    refuser.reset();
    writer.reset();
    isOpen = false;
    dropNext = false;
    held = false;
    opens = 0;
    seenOpens = 0;
    spoke = forget = serving = refusing = untoldOff = false;
}

void Port::hostOpen(bool open)
{
    if (open && !isOpen)
    {
        dropNext = held; // the computer can't have sent it since
        opens = opens + 1;
    }
    isOpen = open;
}

void Port::busReset()
{
    held = false;
    dropNext = false; // the packet it meant is gone already
    isOpen = false;
}

void Port::syncOpened()
{
    if (seenOpens == opens)
    {
        return;
    }
    seenOpens = opens;
    in.clear();
    out.clear();
    router.reset();
    refuser.reset();
    writer.hostOpened();
    spoke = refusing = untoldOff = false;
    forget = true;
}

void Port::beAlone()
{
    serving = false;
    refusing = false;
}

void Port::refuse(uint32_t id, const char* reason)
{
    if (id == 0)
    {
        return;
    }
    char line[Refuser::kReplyBytes];
    refuser.reply(line, id, reason);
    out.push(line);
    spoke = true;
}

void Port::rx(const uint8_t* data, size_t length, uint32_t nowMs, const char* alone)
{
    syncOpened();
    held = false;
    if (dropNext)
    {
        dropNext = false;
        return;
    }
    for (size_t i = 0; i < length && in.room() > 0; i++) // rxReady() gave the room
    {
        in.push(data[i]);
    }
    if (alone != nullptr)
    {
        serveAlone(nowMs, alone);
    }
}

bool Port::rxReady()
{
    const bool ready = in.room() >= kPacketBytes;
    held = !ready;
    return ready;
}

size_t Port::tx(uint8_t* bytes, size_t cap, size_t (*log)(uint8_t*, size_t), uint32_t nowMs, const char* alone)
{
    syncOpened();
    if (!isOpen)
    {
        return writer.writeLog(bytes, cap, log); // nobody has asked Live mode for anything
    }
    if (alone != nullptr)
    {
        serveAlone(nowMs, alone);
    }
    return writer.write(bytes, cap, out, log, nowMs);
}

void Port::bye()
{
    syncOpened();
    if (hostConnected())
    {
        writer.bye(true);
    }
}

void Port::serveAlone(uint32_t nowMs, const char* reason)
{
    if (!out.endsLine() && out.room() > 0)
    {
        out.push('\n'); // of the server's last line, which nobody ends any more
    }
    if (!canAnswer())
    {
        return;
    }
    if (untoldOff)
    {
        out.push(kNowOff);
        untoldOff = false;
    }
    while (canAnswer())
    {
        if (in.empty()) // what came is read first, as tl::Server does: a body that arrived late isn't a timeout
        {
            const uint32_t late = refuser.poll(nowMs);
            if (late == 0)
            {
                return;
            }
            refuse(late, reason);
            continue;
        }
        const uint8_t byte = in.front();
        in.pop();
        if (router.route(byte, refuser.midRequest()) == Router::To::console)
        {
            console(&byte, 1);
        }
        else
        {
            refuse(refuser.take(byte, nowMs), reason);
        }
    }
}

void Port::consoleInput()
{
    while (!consoleLines.empty())
    {
        const uint8_t byte = consoleLines.front();
        consoleLines.pop();
        console(&byte, 1);
    }
}

void Port::serverFailed(bool wasOn)
{
    untoldOff = wasOn && hostConnected();
    beAlone();
}

} // namespace port
} // namespace live
} // namespace mods

#if !defined(MT_HOST_TEST)

#include "DevConsoleLivePort.h"
#include "Tracker.h"
#include "live.h"
#include "liveMemory.h"
#include "liveStack.h"
#include "modsSdram.h"

// The lockup recorder's build has no console (live.cpp): these keep it linking, and DevConsole.cpp's take their
// place where it is built.
extern "C" __attribute__((weak)) void DevConsole_SetLivePort(const struct DevConsoleLivePort*) {}
extern "C" __attribute__((weak)) void DevConsole_ConsoleRx(const uint8_t*, size_t) {}

namespace mods
{
namespace live
{
namespace port
{

namespace
{

MT_SDRAM(Port) thePort; // set up by init(), before the console knows it

// Milliseconds that run also while Live is off, when tl::Runtime::nowMs() stands still.
uint32_t nowMs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->millis();
}

// What the port says when it answers by itself, nullptr while the server has the port.
const char* alone()
{
    if (state() == State::failed)
    {
        return "Live mode has stopped: switch the Tracker off and on again";
    }
    return liveOn() || thePort.serverServes() ? nullptr : "Live mode is off in Config > Mods";
}

void onRx(const uint8_t* data, size_t length)
{
    thePort.rx(data, length, nowMs(), alone());
}

bool onRxReady()
{
    return thePort.rxReady();
}

size_t onTx(uint8_t* out, size_t cap, size_t (*log)(uint8_t*, size_t))
{
    return thePort.tx(out, cap, log, nowMs(), alone());
}

bool onTxMidLine()
{
    return thePort.midLine();
}

void onHostOpen(bool open)
{
    thePort.hostOpen(open);
}

void onBye()
{
    thePort.bye();
}

void onBusReset()
{
    thePort.busReset();
}

const DevConsoleLivePort kHooks = { onRx, onRxReady, onTx, onTxMidLine, onHostOpen, onBye, onBusReset };

uint32_t passStartedUs; // DTCM, 4 bytes

} // namespace

void init()
{
    thePort.init(DevConsole_ConsoleRx);
    DevConsole_SetLivePort(&kHooks);
}

void receive()
{
    tl::Server& server = memory::parts()->server;
    passStartedUs = microsNow();
    thePort.receive(server, nowMs(), [] { return microsNow() - passStartedUs >= kUpdateBudgetUs; });
    server.poll(nowMs());
}

void send()
{
    thePort.send(memory::parts()->server);
}

bool finishing()
{
    return thePort.serverServes() && state() != State::failed && !liveOn();
}

void finish()
{
    thePort.finish(memory::parts()->server);
}

void afterPass()
{
    thePort.consoleInput();
}

void serverFailed(bool wasOn)
{
    thePort.serverFailed(wasOn);
}

bool hostConnected()
{
    return thePort.hostConnected();
}

} // namespace port
} // namespace live
} // namespace mods

#endif // !MT_HOST_TEST

#endif // MT_HAS_LIVE || MT_HOST_TEST
