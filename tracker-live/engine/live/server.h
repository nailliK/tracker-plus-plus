// SPDX-License-Identifier: GPL-3.0-or-later
// The device's side of the serial protocol (docs/protocol.md): requests in, replies and events out,
// as bytes. It drives a Runtime and is its RuntimeEvents. Portable (host simulator and firmware): no
// heap, no OS, no exceptions. Main loop only.
//
// On every main-loop pass:
//   n = receive(...)      what came in; keep the bytes it didn't take and offer them again
//   poll(now)             time limits; also when nothing came in
//   runtime.update()      after receive(), so that a reply goes out before its events
//   send(...)             what can be written now
// Everything waits in fixed queues, so output nobody reads holds up nothing but further requests.
#pragma once
#include <stdint.h>

#include "runtime.h"

namespace tl {

struct DeviceInfo {
    const char* device;    // product name
    int tracks;            // as given to Runtime::init(); later ones come with tracksChanged()
    int voiceTotal;        // synth voices that can sound at once over all synths
};

class Server : public RuntimeEvents {
public:
    static constexpr int kProtocol = 3;    // docs/protocol.md's version
    static constexpr int kMaxLine = 1024;  // bytes, LF included
    static constexpr uint32_t kBodyMs = 1000;  // a body may stop for this long
    static constexpr uint32_t kQuietMs = 200;  // silence that ends SkipAll; a host waits for 250
    static constexpr int64_t kMaxId = 2147483647;

    // After Runtime::init(). Keeps the pointers.
    void init(Runtime* runtime, LiveHost* host, const DeviceInfo& info);
    // Another host is on the line now: forgets requests and output meant for the one before, turns
    // lit steps off, and stops the patterns of the host before (Runtime::hush).
    void connected();
    // The host has gone (the port was closed): its patterns stop, as Tidal's do when its process ends.
    void hangup();

    // Returns how many bytes it took: fewer than `len` while there is no room for another reply.
    int receive(const uint8_t* data, int len, uint32_t nowMs);
    void poll(uint32_t nowMs);
    // Replies first, then events, then lit steps. Returns the bytes written to `out`, 0 = nothing to
    // send. A line can be split over two calls, never mixed with another.
    int send(uint8_t* out, int cap);

    // Something of the device itself changed: queue the event.
    void tracksChanged(int tracks, int voiceTotal);  // also a synth's voices
    void libraryChanged();                          // an instrument, its name or its sample: Runtime::instrumentsChanged() too
    void transportChanged(bool playing);             // Play or Stop
    void liveChanged(bool on);
    void bye();  // USB goes away: sent before everything that waits
    // A request line or its body is partly read, or input is being skipped.
    bool midRequest() const { return input_ != Input::Request || requestLen_ > 0; }
    bool midLine() const { return sending_ != Sending::None; }  // a line is partly sent

    void slotChanged(int slot, const SlotStatus& s) override;
    void synthChanged(int slot, bool loaded, const char* err) override;
    void warn(const char* code, int slot, const char* msg, int synth = -1) override;
    void lit(int slot, uint32_t hash, tc::SrcRange r, uint32_t atMs, uint32_t durMs) override;

private:
    static constexpr int kReplyBytes = 4 * kMaxLine;
    static constexpr int kEventBytes = 4 * kMaxLine;
    static constexpr int kSteps = 64;  // two lines full
    static constexpr int kMaxWords = 6;

    // One line being made. Fields that don't fit are cut, never the end of the line.
    class Line {
    public:
        void start() { len_ = 0; }
        void add(const char* fmt, ...) __attribute__((format(printf, 2, 3)));
        // ` key="value"` with escapes. Shortened to `most` bytes as sent, between characters.
        void text(const char* key, const char* value, int most = kMaxLine);
        void end() { buf_[len_++] = '\n'; }
        const char* data() const { return buf_; }
        int size() const { return len_; }
        int room() const { return kMaxLine - 1 - len_; }  // without the LF

    private:
        char buf_[kMaxLine];
        int len_ = 0;
    };
    // Whole lines in, bytes out.
    template <int kSize>
    class Queue {
    public:
        void clear() { head_ = count_ = 0; }
        void keepFirstLine();
        int used() const { return count_; }
        int room() const { return kSize - count_; }
        bool push(const Line& line);
        int pop(uint8_t* out, int cap, bool& ended);  // up to the end of a line at most

    private:
        char buf_[kSize];
        int head_ = 0, count_ = 0;
    };
    struct Word {
        const char* s;
        int len;
        bool is(const char* text) const;
    };
    struct Step {
        int slot;
        uint32_t hash;
        tc::SrcRange range;
        uint32_t at, dur;
    };
    enum class Input : uint8_t {
        Request,   // reading a request line
        Body,
        SkipLine,  // until the LF
        SkipAll,   // until kQuietMs without input
    };
    enum class Sending : uint8_t { None, Reply, Event, Bye };  // whose line is partly sent
    enum class List : uint8_t { None, Instruments, Synths, Patches, Functions, Status };

    // input
    bool ready() const { return list_ == List::None && replies_.room() >= kMaxLine; }
    static int64_t number(const Word& w);
    static uint32_t idOf(const Word& w);
    int words(Word* w, int most) const;  // of request_; most + 1 if there are more
    void lineTooLong();
    void takeLine();
    void takeRequest(const Word* w, int n);
    void startBody(const Word& length);
    void takeBody();
    void hello(const Word& version);
    bool patternSlot(const Word& w, int& slot);  // false = not one, and the reply says so
    void endQuiet(uint32_t nowMs);  // of SkipAll, if it has been long enough
    void discardInput() { input_ = Input::SkipAll; }

    // output
    void startSession();
    void setLit(bool on);
    void reply();
    void ok();
    void error(const char* code, const char* msg, tc::SrcRange pos = tc::SrcRange{-1, -1});
    void startList(List list);
    void fillReplies();
    int listSize() const;
    bool listItem(int i);  // adds the fields of item i to line_; false = there is none at i
    void slotFields(int slot, const SlotStatus& s);
    void synthFields(const SynthState& s);
    bool pushEvent();  // line_; false = no room
    bool pushSlot(int slot, const SlotStatus& s);
    bool pushSynth(int slot, bool loaded, const char* err);
    bool pushLibrary();
    bool pushTracks();
    bool pushTransport();
    void checkTempo();
    bool pushLive();
    void fillEvents();
    void pushLit();

    Runtime* runtime_ = nullptr;
    LiveHost* host_ = nullptr;
    DeviceInfo info_{};

    Input input_ = Input::Request;
    uint32_t lastInputMs_ = 0, lastPollMs_ = 0;
    float toldCps_ = 0;  // in the last `transport` event, or at the start of the session
    char request_[kMaxLine];
    int requestLen_ = 0;
    char body_[Runtime::kMaxBody];
    int bodyLen_ = 0, bodyWanted_ = 0;
    uint32_t id_ = 0;         // of the request being answered
    bool bodyIsSynth_ = false;  // else eval
    int64_t synthArg_ = 0, voicesArg_ = 0;

    Line line_;
    Queue<kReplyBytes> replies_;
    Queue<kEventBytes> events_;
    Sending sending_ = Sending::None;
    List list_ = List::None;
    int listIndex_ = 0;

    // Events there was no room for: sent later, as things are then.
    uint32_t missedSlots_ = 0;                     // bits
    bool missedSynths_[VoicePool::kMaxSynths] = {};
    bool failedSynths_[VoicePool::kMaxSynths] = {};  // of those missed, the ones that failed
    int nMissedSynths_ = 0;
    bool missedLibrary_ = false;
    bool missedTracks_ = false, missedTransport_ = false, missedLive_ = false;
    bool playing_ = false, liveOn_ = false;        // as last told
    bool bye_ = false;
    int byeSent_ = 0;

    bool lit_ = false;
    Step steps_[kSteps];  // oldest first, from firstStep_ on
    int firstStep_ = 0, nsteps_ = 0;
};

}  // namespace tl
