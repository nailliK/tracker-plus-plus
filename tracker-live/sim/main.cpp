// SPDX-License-Identifier: GPL-3.0-or-later
// tracker-sim: a Tracker without sound, on a virtual serial port. One thread, one loop: what comes in,
// the audio blocks that are due by the clock, what goes out. Nothing in it waits for a host.
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <chrono>
#include <deque>
#include <fstream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

#include "../../my-settings.h"  // the Tracker+ firmware's synths and voices
#include "project.h"
#include "pty.h"
#include "runtime.h"
#include "server.h"

namespace tl {
namespace {

constexpr char kUsage[] =
    "usage: tracker-sim [options]\n"
    "\n"
    "Prints `port <path>` once it is ready (and again after --drop-after). Ends at SIGINT or\n"
    "SIGTERM. Ignores its standard input, except with --exit-with-stdin and --tracker-plus.\n"
    "\n"
    "  --project FILE       instruments, patches, tracks (default: built in, sim/default.project)\n"
    "  --link PATH          also make PATH a symbolic link to the port; replaces a link, nothing else\n"
    "  --notes FILE|-       write every note as it would play:\n"
    "                       <ms> d<N> sample|synth <track or synth> <name> note=<n> vel=<v> dur=<ms> [mod=value ...]\n"
    "                       ms: the device clock. dur 0: plays out. vel 255: the instrument's own volume\n"
    "  --reply-delay MS     take every request MS later, except `hello`: at once, or right after the\n"
    "                       requests that still wait (a `hello` line that arrives in pieces is delayed)\n"
    "  --drop-after SECONDS once, pull the cable; plug it in again a second later\n"
    "  --cps N              the tempo at the start, as `setcps N` would set it (default 0.575)\n"
    "  --load-time MS       how long a patch takes to load (default 300)\n"
    "  --fail-load NAME     loading this patch (or engine/patch) fails\n"
    "  --noise              log lines between the messages\n"
    "  --tracker-plus       a Tracker+ with its own project: dN on track N, its own synths and sequencer,\n"
    "                       which waits for Play. --cps sets the sequencer's tempo. With the built-in project\n"
    "                       it has my-settings.h's synths and voice total. In the notes, a synth has\n"
    "                       track=<N> after its number. Lines on standard input are what its user does:\n"
    "                       play [STEP]   stop   bpm N   tracks 4|8|12|16   voices SYNTH N (0: off)\n"
    "                       sample N FILE   live on|off   mod on|off (in Config)   overload   usb-reset\n"
    "  --proto N            speak version N of the protocol only (default 2)\n"
    "  --exit-with-stdin    end when standard input is closed: for a program that starts the simulator\n"
    "                       and holds a pipe to it, so that it goes away with that program\n";

struct Options {
    std::string project, link, notes, failLoad;
    const char* cps = nullptr;
    int replyDelayMs = 0, dropAfterS = -1, loadMs = 300, proto = 2;
    bool noise = false, exitWithStdin = false, trackerPlus = false;
};

volatile sig_atomic_t gStop = 0;
void onSignal(int) { gStop = 1; }

int64_t nowUs() {
    using namespace std::chrono;
    return duration_cast<microseconds>(steady_clock::now().time_since_epoch()).count();
}

// ---- the note log ------------------------------------------------------------------------------

const char* modName(tc::TMod m) {
    static const char* const kNames[] = {"none",      "slice", "finetune", "cutoff",   "hcutoff", "bandf",     "pan",
                                         "begin",     "end",   "reverse",  "resonance", "release", "attack",    "drive",
                                         "crush",     "room",  "delay",    "cc",       "bend",    "size",      "delaytime",
                                         "delayfeedback", "program", "touch", "macro1", "macro2",  "macro3",    "macro4",
                                         "macro5",    "macro6"};
    static_assert(sizeof kNames / sizeof kNames[0] == (size_t)tc::TMod::Count, "a name for every one");
    return kNames[(int)m];
}

uint32_t samplesToMs(const Profile& p, int64_t samples) { return (uint32_t)(samples * 1000 * p.rateDen / p.rateNum); }

// Also keeps the samples that end by themselves, and for how long they play.
class Player : public VoiceSink {
public:
    void init(const ProjectHost* host, const Profile& profile, int logFd) { host_ = host, profile_ = profile, logFd_ = logFd; }

    void start(const NoteStart& n) override {
        if (!n.synth && n.e->dur == 0 && n.e->chan < host_->instrumentCount()) {
            const uint32_t lengthMs = host_->project().instruments[n.e->chan].lengthMs;
            ringing_.push_back({n.id, n.e->block + (uint32_t)(lengthMs * profile_.rateNum / profile_.rateDen / 1000 / tc::kBlockSamples)});
        }
        if (logFd_ >= 0) log(n);
    }
    void stop(bool, int, uint32_t id) override {
        for (size_t i = 0; i < ringing_.size(); i++)
            if (ringing_[i].id == id) {
                ringing_.erase(ringing_.begin() + (long)i);
                return;
            }
    }
    void dropped(int, char) override {}

    // Main loop, after tick(): the samples that are over.
    void finish(Runtime& runtime, uint32_t block) {
        for (size_t i = 0; i < ringing_.size();) {
            if ((int32_t)(block - ringing_[i].endBlock) < 0) {
                i++;
                continue;
            }
            const uint32_t id = ringing_[i].id;
            ringing_.erase(ringing_.begin() + (long)i);
            runtime.finished(id);
        }
    }

private:
    struct Ringing {
        uint32_t id, endBlock;
    };

    void log(const NoteStart& n) {
        const tc::Entry& e = *n.e;
        char name[16] = "";
        if (n.synth) snprintf(name, sizeof name, "%s", host_->synth(n.target).name);
        else tc::sampleToken(host_->instrument(e.chan).name, name, sizeof name);
        char line[512];  // room for every mod there can be
        char track[16] = "";
        if (n.synth && profile_.directTracks) snprintf(track, sizeof track, " track=%d", n.slot + 1);
        int len = snprintf(line, sizeof line, "%u d%d %s %d%s %s note=%d vel=%d dur=%u",
                           (unsigned)samplesToMs(profile_, (int64_t)e.block * tc::kBlockSamples + e.offset), n.slot + 1,
                           n.synth ? "synth" : "sample", n.target + 1, track, name, e.note, e.vel,
                           (unsigned)samplesToMs(profile_, e.dur));
        for (int i = 0; i < e.nmods; i++) {
            const tc::TMod m = (tc::TMod)e.modId[i];
            const int value = m == tc::TMod::FineTune ? (int16_t)e.modVal[i] : e.modVal[i];
            len += snprintf(line + len, sizeof line - (size_t)len, " %s=%d", modName(m), value);
        }
        line[len++] = '\n';
        // A pipe nobody reads must not hold up the music: a pipe that can be written to has room for a line.
        pollfd p{logFd_, POLLOUT, 0};
        if (::poll(&p, 1, 0) != 1 || !(p.revents & POLLOUT)) return;
        if (::write(logFd_, line, (size_t)len) < 0) logFd_ = -1;
    }

    const ProjectHost* host_ = nullptr;
    Profile profile_ = kSimProfile;
    int logFd_ = -1;
    std::vector<Ringing> ringing_;
};

// ---- a Tracker+'s sequencer ------------------------------------------------------------------------

struct Sequencer {
    bool playing = false;
    double ticks = 0;  // since the first bar line after Play

    // step: of the pattern, 0 to 63. The first bar line is at the next multiple of 16.
    void play(int step) {
        playing = true;
        ticks = -((16 - step % 16) % 16) * (tc::kTicksPerCycle / 16);
    }
    tc::Transport transport(float bpm) const { return tc::Transport{playing, playing ? (int32_t)floor(ticks) : 0, bpm}; }
    void advance(float bpm) {  // one audio block
        if (playing) ticks += (double)bpm / 240 * tc::kTicksPerCycle * tc::kBlockSamples / 44100;
    }
};

// ---- the simulator -------------------------------------------------------------------------------

class Simulator {
public:
    Simulator(const Options& options, const Project& project, int notesFd)
        : options_(options), profile_(options.trackerPlus ? kTrackerPlusProfile : kSimProfile) {
        host_.init(project, (uint32_t)options.loadMs, options.failLoad);
        tracks_ = project.tracks;
        player_.init(&host_, profile_, notesFd);
        runtime_.init(&host_, &player_, &server_, project.tracks, profile_);
        runtime_.setSynthBudget(project.budget);
        server_.init(&runtime_, &host_, DeviceInfo{"tracker-sim", "0.1", project.tracks, options.trackerPlus ? project.voiceTotal : 0,
                                                      options.proto});
    }

    // As `setcps` does. False if it takes no such tempo.
    bool setTempo(const std::string& cps) {
        const std::string text = "setcps " + cps;
        return cps.find_first_not_of("0123456789.") == std::string::npos && runtime_.eval(text.c_str(), (int)text.size()).ok;
    }

    bool plugIn(std::string& error) {
        if (!port_.open(error)) return false;
        if (!options_.link.empty() && !makeLink(options_.link, port_.path(), error)) {
            port_.close();
            return false;
        }
        printf("port %s\n", port_.path().c_str());
        fflush(stdout);
        return true;
    }
    void unplug() {
        if (!port_.isOpen()) return;
        if (!options_.link.empty()) removeLink(options_.link, port_.path());
        port_.close();
    }

    // Until it is told to stop. False, and `error`, if it can't go on.
    bool run(std::string& error) {
        startUs_ = loadFromUs_ = nowUs();
        const int64_t dropUs = options_.dropAfterS < 0 ? -1 : startUs_ + options_.dropAfterS * 1000000LL;
        bool dropped = false;
        while (!gStop && wait()) {
            const int64_t us = nowUs();
            if (dropUs >= 0 && us >= dropUs && !dropped) {
                unplug();
                dropped = true;
            }
            if (resetUs_ >= 0 && port_.isOpen() && us >= resetUs_) unplug();
            if (resetUs_ >= 0 && !port_.isOpen() && us >= resetUs_ + 1000000) {
                resetUs_ = -1;
                if (!plugIn(error)) return false;
            }
            if (dropped && resetUs_ < 0 && !port_.isOpen() && us >= dropUs + 1000000 && !plugIn(error)) return false;
            const uint32_t ms = (uint32_t)(us / 1000);
            host_.update(runtime_, ms);
            takeInput(ms);
            server_.poll(ms);
            play(us);
            runtime_.update();
            sendOutput(ms);
            measure(us);
        }
        return true;
    }

private:
    struct Chunk {
        uint32_t dueMs;
        std::string bytes;
    };
    static constexpr size_t kMostInput = 8192;

    // Up to 1 ms, less if something comes in. False when standard input has ended,
    // with --exit-with-stdin.
    bool wait() {
        const bool listen = options_.exitWithStdin || (options_.trackerPlus && !stdinEnded_);
        pollfd p[2] = {{listen ? STDIN_FILENO : -1, POLLIN, 0}, {port_.fd(), POLLIN, 0}};
        // a port nobody has open is always ready, and one that isn't read may stay so
        if (::poll(p, present_ && inputSize_ < kMostInput ? 2 : 1, 1) <= 0 || !p[0].revents) return true;
        char bytes[256];
        const ssize_t n = ::read(STDIN_FILENO, bytes, sizeof bytes);
        if (n > 0 && options_.trackerPlus) takeControls(std::string(bytes, (size_t)n));
        if (n > 0 || (n < 0 && errno == EINTR)) return true;
        stdinEnded_ = true;
        return !options_.exitWithStdin;
    }

    // What the user of the Tracker+ does, a line for each.
    void takeControls(const std::string& bytes) {
        controls_ += bytes;
        for (size_t end; (end = controls_.find('\n')) != std::string::npos; controls_.erase(0, end + 1)) {
            const std::string line = controls_.substr(0, end);
            if (!line.empty() && !control(line)) fprintf(stderr, "tracker-sim: ignored '%s'\n", line.c_str());
        }
    }

    // False if there is no such thing to do.
    bool control(const std::string& line) {
        std::istringstream in(line);
        std::string what, word;
        in >> what;
        std::vector<int> n;
        for (std::string s; in >> s; word = s) {
            char* end = nullptr;
            const long v = strtol(s.c_str(), &end, 10);
            n.push_back(*end || v < 0 || v > 1000 ? -1 : (int)v);
        }
        const bool onOff = n.size() == 1 && (word == "on" || word == "off");
        if (what == "play" && (n.empty() || (n.size() == 1 && n[0] >= 0 && n[0] < 64))) {
            sequencer_.play(n.empty() ? 0 : n[0]);
            turned_ = true;
        } else if (what == "stop" && n.empty()) {
            sequencer_.playing = false;
            turned_ = true;
        } else if (what == "bpm" && n.size() == 1 && n[0] >= 40 && n[0] <= 800) {
            host_.bpm = (float)n[0];
        } else if (what == "tracks" && n.size() == 1 && (n[0] == 4 || n[0] == 8 || n[0] == 12 || n[0] == 16)) {
            tracks_ = n[0];
            runtime_.setTracks(tracks_);
            server_.tracksChanged(tracks_, host_.project().voiceTotal);
        } else if (what == "voices" && n.size() == 2 && n[0] >= 1 && n[0] <= host_.synthSlots() && n[1] >= 0 && n[1] <= MY_VOICES_PER_SYNTH) {
            host_.setVoices(n[0] - 1, n[1]);
            runtime_.synthsChanged();
            server_.tracksChanged(tracks_, host_.project().voiceTotal);
        } else if (what == "sample" && n.size() == 2 && n[0] >= 1 && n[0] <= host_.instrumentCount()) {
            host_.setSample(n[0] - 1, word);
            runtime_.instrumentsChanged();
            server_.libraryChanged();
        } else if (what == "live" && onOff) {
            host_.live = word == "on";
            if (!host_.live) runtime_.hush();
            server_.liveChanged(host_.live);
        } else if (what == "mod" && onOff) {
            modOn_ = word == "on";
            if (!modOn_) {
                runtime_.hush();
                input_.clear();
                inputSize_ = 0;
                offLine_.clear();
                offBody_ = 0;
                server_.connected();
                server_.liveChanged(false);
            }
        } else if (what == "overload" && n.empty()) {
            const int64_t us = nowUs();
            if (us < overloadUs_) return true;
            overloadUs_ = us + 1000000;
            server_.warn("overload", -1, "the Tracker silenced its synths for a moment: they took too long");
        } else if (what == "usb-reset" && n.empty()) {
            server_.bye();
            resetUs_ = nowUs() + 100000;  // time for the host to read it
        } else {
            return false;
        }
        return true;
    }

    // With the mod off in Config nothing of Live mode runs: whoever asks is told so.
    void refuse(const std::string& bytes) {
        for (const char c : bytes) {
            if (offBody_ > 0) {
                offBody_--;
                continue;
            }
            if (c != '\n') {
                offLine_ += c;
                continue;
            }
            std::istringstream in(offLine_);
            std::string id, command, length;
            in >> id >> command;
            for (std::string word; in >> word;) length = word;
            if (!id.empty() && !command.empty() && id.find_first_not_of("0123456789") == std::string::npos)
                output_ += "@" + id + " err code=off msg=\"Live mode is off in Config > Mods\"\n";
            if (command == "eval" || command == "synth") offBody_ = atoi(length.c_str());
            offLine_.clear();
        }
    }

    // Does it start with a whole `hello` line?
    static bool isHello(const std::string& bytes) {
        const size_t digits = bytes.find_first_not_of("0123456789");
        return digits != std::string::npos && bytes.compare(digits, 7, " hello ") == 0 && bytes.find('\n') != std::string::npos;
    }

    void takeInput(uint32_t ms) {
        const bool now = port_.clientPresent();
        if (now && !present_) {
            input_.clear();
            inputSize_ = 0;
            output_.clear();
            atLineStart_ = true;
            server_.connected();
        }
        present_ = now;
        char buf[4096];
        // also with nobody there: the last one may have written something before it left
        const int n = inputSize_ < kMostInput ? port_.read(buf, sizeof buf) : 0;
        if (n > 0) {
            std::string bytes(buf, (size_t)n);
            if (!modOn_) return refuse(bytes);
            inputSize_ += bytes.size();
            while (isHello(bytes)) {
                const size_t size = bytes.find('\n') + 1;
                input_.push_back({ms, bytes.substr(0, size)});
                bytes.erase(0, size);
            }
            if (!bytes.empty()) input_.push_back({ms + (uint32_t)options_.replyDelayMs, bytes});
        }
        while (!input_.empty() && (int32_t)(ms - input_.front().dueMs) >= 0) {
            std::string& bytes = input_.front().bytes;
            const int taken = server_.receive((const uint8_t*)bytes.data(), (int)bytes.size(), ms);
            inputSize_ -= (size_t)taken;
            bytes.erase(0, (size_t)taken);
            if (!bytes.empty()) return;  // no room for replies
            input_.pop_front();
        }
    }

    void play(int64_t us) {
        const int64_t num = profile_.rateNum, den = profile_.rateDen;
        int64_t due = (us - startUs_) * num / den / tc::kBlockSamples / 1000000;
        if (due - played_ > num / den / tc::kBlockSamples) {  // over a second: the Mac slept, say
            startUs_ += (due - played_) * 1000000 * den * tc::kBlockSamples / num;
            due = played_;
        }
        for (; played_ < due; played_++) {
            if (options_.trackerPlus) tickPlus();
            else runtime_.tick();
            player_.finish(runtime_, (uint32_t)played_);
            runtime_.update();
        }
    }

    void tickPlus() {
        runtime_.tick(sequencer_.transport(host_.bpm));
        sequencer_.advance(host_.bpm);
        if (turned_) server_.transportChanged(runtime_.playing());
        turned_ = false;
    }

    void sendOutput(uint32_t ms) {
        if (!present_) return;
        for (;;) {
            if (output_.empty()) {
                uint8_t buf[Server::kMaxLine];
                const int n = server_.send(buf, sizeof buf);
                output_.assign((const char*)buf, (size_t)n);
                if (atLineStart_ && options_.noise && ms - noiseMs_ >= kNoiseEveryMs) {
                    output_.insert(0, noise());
                    noiseMs_ = ms;
                }
                if (output_.empty()) return;
                atLineStart_ = output_.back() == '\n';
            }
            const int n = port_.write(output_.data(), (int)output_.size());
            output_.erase(0, (size_t)n);
            if (!output_.empty()) return;
        }
    }

    const char* noise() {
        static const char* const kNoise[] = {"[usb] 64 bytes in, 0 errors\n", "sd: read \"Glass Pad\n", "\n", "@\n", "@! \n",
                                             "@1\n", "@7 okay cps=1\n", "@! slot slot=1 state=\"\n", "\xff\xfe boot\r\n"};
        return kNoise[noiseCount_++ % (sizeof kNoise / sizeof kNoise[0])];
    }

    // The share of the last second that the loop was at work.
    void measure(int64_t passStartUs) {
        const int64_t now = nowUs();
        busyUs_ += now - passStartUs;
        if (now - loadFromUs_ < 1000000) return;
        server_.setLoad((int)(busyUs_ * 100 / (now - loadFromUs_)));
        loadFromUs_ = now;
        busyUs_ = 0;
    }

    static constexpr uint32_t kNoiseEveryMs = 10;

    const Options options_;
    const Profile profile_;
    Sequencer sequencer_;
    int tracks_ = 8;
    bool modOn_ = true, stdinEnded_ = false;
    bool turned_ = false;       // Play or Stop since the last block
    std::string offLine_;       // with the mod off: the start of a request
    int offBody_ = 0;           // and what is left of its body
    int64_t overloadUs_ = 0;    // when the next warning may come
    std::string controls_;      // the start of a line on standard input
    int64_t resetUs_ = -1;      // when the port goes away after `usb-reset`
    ProjectHost host_;
    Player player_;
    Runtime runtime_;
    Server server_;
    VirtualPort port_;
    bool present_ = false;
    std::deque<Chunk> input_;  // came in, not taken by the server yet
    size_t inputSize_ = 0;
    std::string output_;       // from the server, not written yet
    bool atLineStart_ = true;
    uint32_t noiseMs_ = 0;
    size_t noiseCount_ = 0;
    int64_t startUs_ = 0, played_ = 0;  // when block 0 was due; blocks played
    int64_t loadFromUs_ = 0, busyUs_ = 0;
};

// ---- the command line -------------------------------------------------------------------------------

bool parseOptions(int argc, char** argv, Options& o, std::string& error) {
    enum { kProject = 1, kLink, kNotes, kReplyDelay, kDropAfter, kLoadTime, kFailLoad, kNoise, kProto, kExitWithStdin, kCps, kTrackerPlus, kHelp };
    static const option kOptions[] = {
        {"project", required_argument, nullptr, kProject},        {"link", required_argument, nullptr, kLink},
        {"notes", required_argument, nullptr, kNotes},            {"reply-delay", required_argument, nullptr, kReplyDelay},
        {"drop-after", required_argument, nullptr, kDropAfter},   {"load-time", required_argument, nullptr, kLoadTime},
        {"fail-load", required_argument, nullptr, kFailLoad},     {"noise", no_argument, nullptr, kNoise},
        {"proto", required_argument, nullptr, kProto},            {"exit-with-stdin", no_argument, nullptr, kExitWithStdin},
        {"cps", required_argument, nullptr, kCps},                {"help", no_argument, nullptr, kHelp},
        {"tracker-plus", no_argument, nullptr, kTrackerPlus},    {nullptr, 0, nullptr, 0},
    };
    int which = 0;
    const auto number = [&](int& out) {
        char* end = nullptr;
        errno = 0;
        const long n = strtol(optarg, &end, 10);
        if (end != optarg && !*end && !errno && n >= 0 && n <= 1000000) {
            out = (int)n;
            return true;
        }
        error = std::string("--") + kOptions[which].name + " takes a number, not '" + optarg + "'";
        return false;
    };
    for (int c; (c = getopt_long(argc, argv, "", kOptions, &which)) != -1;) {
        switch (c) {
            case kProject: o.project = optarg; break;
            case kLink: o.link = optarg; break;
            case kNotes: o.notes = optarg; break;
            case kReplyDelay: if (!number(o.replyDelayMs)) return false; break;
            case kDropAfter: if (!number(o.dropAfterS)) return false; break;
            case kLoadTime: if (!number(o.loadMs)) return false; break;
            case kFailLoad: o.failLoad = optarg; break;
            case kNoise: o.noise = true; break;
            case kProto: if (!number(o.proto)) return false; break;
            case kExitWithStdin: o.exitWithStdin = true; break;
            case kCps: o.cps = optarg; break;
            case kTrackerPlus: o.trackerPlus = true; break;
            case kHelp: printf("%s", kUsage); exit(0);
            default: error = "see tracker-sim --help"; return false;  // getopt said what is wrong
        }
    }
    if (optind < argc) {
        error = std::string("unexpected '") + argv[optind] + "'";
        return false;
    }
    return true;
}

bool readProject(const std::string& path, Project& out, std::string& error) {
    if (path.empty()) return parseProject(defaultProject(), "sim/default.project", out, error);
    std::ifstream file(path);
    std::stringstream text;
    if (!file || !(text << file.rdbuf())) {
        error = "can't read " + path;
        return false;
    }
    return parseProject(text.str(), path, out, error);
}

int fail(const std::string& error) {
    fprintf(stderr, "tracker-sim: %s\n", error.c_str());
    return 1;
}

// The Tracker+'s synths are my-settings.h's MY_SYNTH_ lines, as many as the firmware has (it checks the count).
struct MySynth {
    const char* engine;
    int voices;
};
constexpr MySynth kMySynths[] = {
#define MY_SYNTH_ITEM(n) {MY_SYNTH_##n},
#ifdef MY_SYNTH_1
    MY_SYNTH_ITEM(1)
#endif
#ifdef MY_SYNTH_2
    MY_SYNTH_ITEM(2)
#endif
#ifdef MY_SYNTH_3
    MY_SYNTH_ITEM(3)
#endif
#ifdef MY_SYNTH_4
    MY_SYNTH_ITEM(4)
#endif
#ifdef MY_SYNTH_5
    MY_SYNTH_ITEM(5)
#endif
#ifdef MY_SYNTH_6
    MY_SYNTH_ITEM(6)
#endif
#ifdef MY_SYNTH_7
    MY_SYNTH_ITEM(7)
#endif
#ifdef MY_SYNTH_8
    MY_SYNTH_ITEM(8)
#endif
#ifdef MY_SYNTH_9
    MY_SYNTH_ITEM(9)
#endif
#ifdef MY_SYNTH_10
    MY_SYNTH_ITEM(10)
#endif
#ifdef MY_SYNTH_11
    MY_SYNTH_ITEM(11)
#endif
#ifdef MY_SYNTH_12
    MY_SYNTH_ITEM(12)
#endif
#undef MY_SYNTH_ITEM
};
constexpr int kTrackerPlusSynths = (int)(sizeof(kMySynths) / sizeof(kMySynths[0]));
static_assert(kTrackerPlusSynths <= VoicePool::kMaxSynths && MY_VOICES_PER_SYNTH <= VoicePool::kMaxPerTarget,
              "my-settings.h has more synths or voices than the engine allows");

int run(int argc, char** argv) {
    Options options;
    Project project;
    std::string error;
    if (!parseOptions(argc, argv, options, error) || !readProject(options.project, project, error)) return fail(error);
    if (options.trackerPlus && options.project.empty()) {  // the built-in project, on a Tracker+: my-settings.h's numbers
        project.synthSlots = kTrackerPlusSynths;
        project.voiceTotal = MY_TOTAL_VOICES;
    }
    if (!options.failLoad.empty() && findPatches(project, options.failLoad).empty())
        return fail("--fail-load: there is no patch '" + options.failLoad + "'");
    int notesFd = -1;
    if (options.notes == "-") notesFd = STDOUT_FILENO;
    else if (!options.notes.empty()) {
        notesFd = open(options.notes.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (notesFd < 0) return fail("can't write " + options.notes + ": " + strerror(errno));
    }

    struct sigaction stop{};
    stop.sa_handler = onSignal;
    for (int s : {SIGINT, SIGTERM, SIGHUP}) sigaction(s, &stop, nullptr);
    signal(SIGPIPE, SIG_IGN);

    const auto simulator = std::make_unique<Simulator>(options, project, notesFd);  // 1 MB
    if (options.cps && !simulator->setTempo(options.cps))
        return fail(std::string("--cps takes 0.01 to 50, not '") + options.cps + "'");
    bool ok = simulator->plugIn(error);
    if (ok) ok = simulator->run(error);
    simulator->unplug();
    return ok ? 0 : fail(error);
}

}  // namespace
}  // namespace tl

int main(int argc, char** argv) { return tl::run(argc, argv); }
