// SPDX-License-Identifier: GPL-3.0-or-later
// The simulator's project: the instruments, patches and synths that a Tracker+ would have on its card.
#pragma once
#include <stdint.h>

#include <string>
#include <vector>

#include "mysettings.h"
#include "runtime.h"

namespace tl {

constexpr float kCeDefaultTempo = 130.0f;  // CE's DEFAULT_TEMPO (core/source/mtStructs.h): a new project's tempo

struct Project {
    struct Instrument {
        tc::InstrKind kind;
        int slices;
        std::string file;
        uint32_t lengthMs;  // until it has played out; 0: until it is cut
    };
    struct Patch {
        std::string engine, name;
        int maxVoices;
    };
    struct Load {
        int slot, patch, voices;  // 0-based
    };
    int tracks = 16;
    std::vector<Instrument> instruments;
    std::vector<Patch> patches;
    std::vector<Load> loads;
};

// Reads a project (format: sim/default.project); the order of its lines doesn't matter. `name` is for messages. False, and `error`, if it is wrong.
bool parseProject(const std::string& text, const std::string& name, Project& out, std::string& error);
// The one built in, sim/default.project.
const char* defaultProject();
// The patches that `name`, or engine/name, can mean, shortened or not.
std::vector<int> findPatches(const Project& project, const std::string& name);
// The simulator's Model list: the engines of the project's patches, sorted as CE's
// sortSynthTypesAlphabetically sorts the Tracker's.
std::vector<std::string> synthModels(const Project& project);
// The engine a my-settings.h line names: its own name, or the model at its place (the first for a place
// past the list, as on the Tracker).
std::string startEngine(const MySynth& line, const Project& project);

// The Tracker+ that has this project, with ../my-settings.h's synths and voices. Patches take a while to
// load, and one can be made to fail.
class ProjectHost : public LiveHost {
public:
    static const int kVoiceTotal;  // over all synths: MY_TOTAL_VOICES

    // The synths are those a new project starts with, then the project's `load` lines.
    // failing: the patch whose loads fail, "" = none
    void init(const Project& project, uint32_t loadMs, const std::string& failing);
    const Project& project() const { return project_; }
    // Ends the loads that are due, with Runtime::loadDone().
    void update(Runtime& runtime, uint32_t nowMs);

    int instrumentCount() const override;
    tc::InstrumentInfo instrument(int i) const override;
    uint8_t volumeStep(int i, float ratio) const override;
    int synthSlots() const override;
    int patchCount() const override;
    bool patch(int i, const char*& engine, const char*& name, int& maxVoices) const override;
    const SynthState& synth(int slot) const override;
    int voicesPerSynth() const override;
    bool loadsSynths() const override { return true; }
    void startLoad(int slot, int patch, int voices) override;
    bool externalClock() const override { return false; }

    // Its user changes these. A synth with 0 voices is off.
    bool live = true;
    float bpm = kCeDefaultTempo;
    void setVoices(int slot, int voices);
    void setSample(int i, const std::string& file) { project_.instruments[(size_t)i].file = file; }
    bool liveOn() const override { return live; }
    float setTempo(float wanted) override;  // within CE's tempo range

private:
    struct Loading {
        bool active;
        int patch, voices;
        uint32_t doneMs;
    };
    void put(int slot, int patch, int voices);

    Project project_;
    uint32_t loadMs_ = 0, nowMs_ = 0;
    std::vector<int> failing_;
    std::vector<SynthState> synths_;
    std::vector<Loading> loading_;
};

}  // namespace tl
