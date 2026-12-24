// SPDX-License-Identifier: GPL-3.0-or-later
// The simulator's synths from my-settings.h's MY_SYNTH_n lines: by place in the Model list or by name.
#include <stdio.h>
#include <string.h>

#include <string>

#include "../../sim/project.h"
#include "mysettings.h"

namespace {

int *gPassP, *gFailP;

#define PEXPECT(cond, ...)                              \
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

tl::Project withEngines(std::initializer_list<const char*> engines) {
    tl::Project p;
    for (const char* e : engines) p.patches.push_back({e, "A", 1});
    return p;
}

void testLines() {
    constexpr tl::MySynth byPlace{4, 1}, byName{"FAT", 2};
    static_assert(byPlace.engine == nullptr && byPlace.place == 4 && byPlace.voices == 1, "by place");
    static_assert(byName.place == 0 && byName.voices == 2, "by name");
    PEXPECT(!strcmp(byName.engine, "FAT"), "by name: %s", byName.engine);
}

void testModels() {
    // CE's sortSynthTypesAlphabetically: case-insensitive, a name before the longer ones it begins
    const tl::Project p = withEngines({"VAP", "PRC", "fat", "ACD", "FAT", "AC", "VAP"});
    const std::vector<std::string> models = tl::synthModels(p);
    std::string all;
    for (const std::string& m : models) all += m + " ";
    PEXPECT(all == "AC ACD fat FAT PRC VAP " || all == "AC ACD FAT fat PRC VAP ", "models: %s", all.c_str());
    const struct {
        tl::MySynth line;
        const char* engine;
    } cases[] = {{{1, 1}, "AC"}, {{3, 1}, models[2].c_str()}, {{6, 1}, "VAP"}, {{7, 1}, "AC"}, {{99, 1}, "AC"},
                 {{"PRC", 1}, "PRC"}, {{"WTFM", 1}, "WTFM"}};
    for (const auto& c : cases)
        PEXPECT(tl::startEngine(c.line, p) == c.engine, "place %d / %s: %s, want %s", c.line.place,
                c.line.engine ? c.line.engine : "-", tl::startEngine(c.line, p).c_str(), c.engine);
}

// The default project is the Tracker's card: its factory engines. Polyend's lines name WTFM, ACD and VAP.
void testFactory() {
    tl::Project p;
    std::string error;
    PEXPECT(tl::parseProject(tl::defaultProject(), "default", p, error), "%s", error.c_str());
    std::string all;
    for (const std::string& m : tl::synthModels(p)) all += m + " ";
    PEXPECT(all == "ACD DIRT FAT PERC PHZ VAP WTFM ", "models: %s", all.c_str());
    const tl::MySynth polyend[] = {{"WTFM", 1}, {"ACD", 1}, {"VAP", 1}};
    const char* const want[] = {"WTFM", "ACD", "VAP"};
    for (int i = 0; i < 3; i++)
        PEXPECT(tl::startEngine(polyend[i], p) == want[i], "synth %d: %s, want %s", i + 1,
                tl::startEngine(polyend[i], p).c_str(), want[i]);
}

// A new project's synths are my-settings.h's, each named as startEngine() says.
void testHost() {
    tl::Project p;
    std::string error;
    PEXPECT(tl::parseProject(tl::defaultProject(), "default", p, error), "%s", error.c_str());
    tl::ProjectHost host;
    host.init(p, 0, "");
    for (int i = 0; i < tl::kMySynthCount; i++) {
        const std::string want = tl::startEngine(tl::kMySynths[i], p);
        PEXPECT(want == host.synth(i).engine && want == host.synth(i).patch, "synth %d: %s, want %s", i + 1,
                host.synth(i).engine, want.c_str());
    }
}

}  // namespace

void testProject(int& pass, int& fail) {
    gPassP = &pass;
    gFailP = &fail;
    const int f0 = fail;
    testLines();
    testModels();
    testFactory();
    testHost();
    printf("project: %s\n", fail == f0 ? "ok" : "FAILED");
}
