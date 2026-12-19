// SPDX-License-Identifier: GPL-3.0-or-later
#include "project.h"

#include <math.h>
#include <stdio.h>

#include <algorithm>
#include <iomanip>
#include <sstream>

namespace tl {

namespace {

constexpr int kMaxInstruments = 127;  // the mapper keeps their numbers in an int8_t
constexpr int kMaxLengthMs = 600000;

// The rest of `in` is nothing, or a comment.
bool atEnd(std::istream& in) {
    in >> std::ws;
    return in.eof() || in.peek() == '#';
}

bool readNumber(std::istream& in, int low, int high, int& out) { return (in >> out) && out >= low && out <= high; }

bool readName(std::istream& in, std::string& out) {
    in >> std::ws;
    return in.peek() == '"' && (in >> std::quoted(out)) && !out.empty();
}

bool readKind(std::istream& in, tc::InstrKind& out) {
    std::string kind;
    in >> kind;
    if (kind == "oneshot") out = tc::InstrKind::OneShot;
    else if (kind == "loop") out = tc::InstrKind::Loop;
    else if (kind == "slice") out = tc::InstrKind::Slice;
    else if (kind == "granular") out = tc::InstrKind::Granular;
    else if (kind == "wavetable") out = tc::InstrKind::Wavetable;
    else return false;
    return true;
}

// One line without its LF. Returns what is wrong with it, "" = nothing.
std::string parseItem(std::istream& in, Project& p) {
    std::string item;
    in >> item;
    if (item == "tracks") {
        if (!readNumber(in, 0, VoicePool::kMaxTracks, p.tracks)) return "tracks takes a number up to " + std::to_string(VoicePool::kMaxTracks);
    } else if (item == "synthslots") {
        if (!readNumber(in, 0, VoicePool::kMaxSynths, p.synthSlots))
            return "synthslots takes a number up to " + std::to_string(VoicePool::kMaxSynths);
    } else if (item == "budget") {
        if (!readNumber(in, 0, 1000, p.budget)) return "budget takes a number of notes, 0 = no limit";
    } else if (item == "instrument") {
        Project::Instrument i{};
        int lengthMs = 500;
        if (!readKind(in, i.kind)) return "an instrument is a oneshot, loop, slice, granular or wavetable";
        if (i.kind == tc::InstrKind::Slice && !readNumber(in, 1, 255, i.slices)) return "expected the number of slices, 1 to 255";
        if (!readName(in, i.file)) return "expected the instrument's name in quotes";
        if (!atEnd(in) && !readNumber(in, 1, kMaxLengthMs, lengthMs)) return "expected a length in ms";
        if ((int)p.instruments.size() == kMaxInstruments) return "too many instruments";
        i.lengthMs = (uint32_t)lengthMs;
        p.instruments.push_back(i);
    } else if (item == "patch") {
        Project::Patch patch{};
        if (!(in >> patch.engine) || !readNumber(in, 1, VoicePool::kMaxPerTarget, patch.maxVoices))
            return "expected an engine and its voices, 1 to " + std::to_string(VoicePool::kMaxPerTarget);
        if (!readName(in, patch.name)) return "expected the patch's name in quotes";
        p.patches.push_back(patch);
    } else if (item == "load") {
        int slot, voices;
        std::string name;
        if (!readNumber(in, 1, p.synthSlots, slot)) return "expected a synth, 1 to " + std::to_string(p.synthSlots);
        if (!readName(in, name)) return "expected the patch's name in quotes";
        const std::vector<int> found = findPatches(p, name);
        if (found.size() != 1) return found.empty() ? "no patch '" + name + "' above" : "more than one patch '" + name + "'";
        if (!readNumber(in, 1, p.patches[(size_t)found[0]].maxVoices, voices))
            return "expected voices, 1 to " + std::to_string(p.patches[(size_t)found[0]].maxVoices);
        p.loads.push_back({slot - 1, found[0], voices});
    } else {
        return "unknown item '" + item + "'";
    }
    return atEnd(in) ? "" : "unexpected text at the end";
}

std::string token(const std::string& name) {
    char out[16];
    tc::patchToken(name.c_str(), out, sizeof out);
    return out;
}

}  // namespace

const char* defaultProject() {
    return
#include "default_project.inc"
        ;
}

bool parseProject(const std::string& text, const std::string& name, Project& out, std::string& error) {
    out = Project();
    std::istringstream lines(text);
    std::string line;
    for (int number = 1; std::getline(lines, line); number++) {
        std::istringstream in(line);
        if (atEnd(in)) continue;
        const std::string wrong = parseItem(in, out);
        if (wrong.empty()) continue;
        error = name + ":" + std::to_string(number) + ": " + wrong;
        return false;
    }
    return true;
}

std::vector<int> findPatches(const Project& project, const std::string& name) {
    const size_t slash = name.find('/');
    const std::string engine = slash == std::string::npos ? "" : token(name.substr(0, slash));
    const std::string patch = token(slash == std::string::npos ? name : name.substr(slash + 1));
    std::vector<int> out;
    for (size_t i = 0; i < project.patches.size(); i++)
        if (token(project.patches[i].name) == patch && (slash == std::string::npos || token(project.patches[i].engine) == engine))
            out.push_back((int)i);
    return out;
}

// ---- the host ------------------------------------------------------------------------------------

void ProjectHost::init(const Project& project, uint32_t loadMs, const std::string& failing) {
    project_ = project;
    loadMs_ = loadMs;
    failing_ = findPatches(project, failing);
    synths_.assign((size_t)project.synthSlots, SynthState{});
    loading_.assign((size_t)project.synthSlots, Loading{});
    for (const Project::Load& l : project.loads) put(l.slot, l.patch, l.voices);
}

void ProjectHost::put(int slot, int patch, int voices) {
    const Project::Patch& p = project_.patches[(size_t)patch];
    SynthState& s = synths_[(size_t)slot];
    s.loaded = true;
    snprintf(s.engine, sizeof s.engine, "%s", p.engine.c_str());
    snprintf(s.patch, sizeof s.patch, "%s", p.name.c_str());
    tc::patchToken(p.name.c_str(), s.name, sizeof s.name);
    s.voices = voices;
}

void ProjectHost::update(Runtime& runtime, uint32_t nowMs) {
    nowMs_ = nowMs;
    for (size_t i = 0; i < loading_.size(); i++) {
        Loading& l = loading_[i];
        if (!l.active || (int32_t)(nowMs - l.doneMs) < 0) continue;
        l.active = false;
        if (std::find(failing_.begin(), failing_.end(), l.patch) != failing_.end()) {
            runtime.loadDone((int)i, false, ("can't load '" + token(project_.patches[(size_t)l.patch].name) + "'").c_str());
            continue;
        }
        put((int)i, l.patch, l.voices);
        runtime.loadDone((int)i, true, nullptr);
    }
}

int ProjectHost::instrumentCount() const { return (int)project_.instruments.size(); }

tc::InstrumentInfo ProjectHost::instrument(int i) const {
    const Project::Instrument& in = project_.instruments[(size_t)i];
    return tc::InstrumentInfo{true, in.kind, (uint8_t)in.slices, in.file.c_str()};
}

// Every instrument's own volume is 50 of 100.
uint8_t ProjectHost::volumeStep(int, float ratio) const {
    return (uint8_t)std::min(100L, std::max(0L, lroundf(std::min(ratio, 2.0f) * 50.0f)));
}

int ProjectHost::synthSlots() const { return project_.synthSlots; }
int ProjectHost::patchCount() const { return (int)project_.patches.size(); }

bool ProjectHost::patch(int i, const char*& engine, const char*& name, int& maxVoices) const {
    if (i < 0 || i >= patchCount()) return false;
    const Project::Patch& p = project_.patches[(size_t)i];
    engine = p.engine.c_str();
    name = p.name.c_str();
    maxVoices = p.maxVoices;
    return true;
}

const SynthState& ProjectHost::synth(int slot) const { return synths_[(size_t)slot]; }

void ProjectHost::startLoad(int slot, int patch, int voices) {
    loading_[(size_t)slot] = Loading{true, patch, voices, nowMs_ + loadMs_};
}

}  // namespace tl
