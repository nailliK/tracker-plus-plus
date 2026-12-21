// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for the mod registry: every mod in the build has exactly one descriptor, ids
// are unique, records are the mods' own, and the walks call the mods in the order mods.cpp
// called them before the registry. The Makefile builds this twice: every mod in, and some
// left out with their MT_HAS_<NAME> flags.

#include "modsRegistry.h"

#include "colorsong.h"
#include "copypattern.h"
#include "humanize.h"
#include "legato.h"
#include "live/live.h"
#include "visualizer.h"
#include "masterfx.h"
#include "modsProject.h"
#include "modsStore.h"
#include "pnemqol.h"
#include "acidfill.h"
#include "arpfill.h"
#include "resample.h"
#include "songloop.h"
#include "swing.h"
#include "synthfx/synthfxMod.h"
#include "synths/synthsMod.h"
#include "slicethru.h"
#include "wr2.h"
#include "templates.h"
#include "tracklen.h"

#include <cstdio>
#include <string>
#include <vector>

using namespace mods;

namespace
{

int failures = 0;
int checks = 0;

void check(bool condition, const char* name)
{
    checks++;
    if (!condition)
    {
        failures++;
        printf("FAIL %s\n", name);
    }
}

std::vector<std::string> calls;

} // namespace

// The firmware-only calls the table points at. On the host they log, so the walks' order
// can be checked.
namespace mods
{
#if MT_HAS_MASTERFX
namespace masterfx
{
void apply()
{
    calls.push_back("masterfx::apply");
}
} // namespace masterfx
#endif
#if MT_HAS_SWING
namespace swing
{
void amountEdited()
{
    calls.push_back("swing::amountEdited");
}
} // namespace swing
#endif
#if MT_HAS_SONGLOOP
namespace songloop
{
void apply()
{
    calls.push_back("songloop::apply");
}
} // namespace songloop
#endif
#if MT_HAS_VISUALIZER
namespace visualizer
{
void init() // the firmware's only zeroes the mod's state, as Color Song's does
{
}
void apply()
{
    calls.push_back("visualizer::apply");
}
} // namespace visualizer
#endif
} // namespace mods

namespace
{

// The mods this build has, from their flags alone, in the order of the table.
struct Expected
{
    Mod id;
    uint8_t record;
    uint8_t recordVersion;
    void (*init)();
    void (*load)(const Store&);
    void (*apply)();
    void (*reset)();
    bool (*storeIfEdited)(Store&);
    void (*stored)();
};

const std::vector<Expected> kExpected = {
#if MT_HAS_HUMANIZE
    { Mod::humanize, humanize::kRecord, humanize::kRecordVersion, nullptr, humanize::load, nullptr, nullptr,
      humanize::storeIfEdited, nullptr },
#endif
#if MT_HAS_SWING
    { Mod::swing, swing::kRecord, swing::kRecordVersion, nullptr, swing::load, nullptr, nullptr,
      swing::storeIfEdited, swing::amountEdited },
#endif
#if MT_HAS_MASTERFX
    { Mod::masterfx, masterfx::kRecord, masterfx::kRecordVersion, masterfx::init, masterfx::load, masterfx::apply,
      nullptr, masterfx::storeIfEdited, masterfx::apply },
#endif
#if MT_HAS_COLORSONG
    { Mod::colorsong, colorsong::kRecord, colorsong::kRecordVersion, colorsong::init, nullptr, nullptr,
      colorsong::reset, nullptr, nullptr },
#endif
#if MT_HAS_COPYPATTERN
    { Mod::copypattern, copypattern::kRecord, copypattern::kRecordVersion, copypattern::init, nullptr, nullptr,
      copypattern::cancel, nullptr, nullptr },
#endif
#if MT_HAS_TRACKLEN
    { Mod::tracklen, tracklen::kRecord, tracklen::kRecordVersion, tracklen::init, tracklen::load, nullptr,
      nullptr, nullptr, nullptr },
#endif
#if MT_HAS_SONGLOOP
    { Mod::songloop, songloop::kRecord, songloop::kRecordVersion, songloop::init, nullptr, songloop::apply,
      songloop::reset, nullptr, nullptr },
#endif
#if MT_HAS_SYNTHS
    { Mod::synths, synths::kRecord, synths::kRecordVersion, nullptr, nullptr, nullptr, nullptr, nullptr,
      nullptr },
#endif
#if MT_HAS_SYNTHFX
    { Mod::synthfx, synthfx::kRecord, synthfx::kRecordVersion, synthfx::init, synthfx::load, nullptr, nullptr,
      synthfx::storeIfEdited, nullptr },
#endif
#if MT_HAS_RESAMPLE
    { Mod::resample, resample::kRecord, resample::kRecordVersion, nullptr, resample::load, nullptr, nullptr,
      nullptr, nullptr },
#endif
#if MT_HAS_SLICETHRU
    { Mod::slicethru, slicethru::kRecord, slicethru::kRecordVersion, nullptr, slicethru::load, slicethru::apply,
      nullptr, nullptr, nullptr },
#endif
#if MT_HAS_LEGATO
    { Mod::legato, legato::kRecord, legato::kRecordVersion, nullptr, nullptr, nullptr, nullptr, nullptr,
      nullptr },
#endif
#if MT_HAS_VISUALIZER
    { Mod::visualizer, visualizer::kRecord, visualizer::kRecordVersion, visualizer::init, nullptr, visualizer::apply,
      nullptr, nullptr, nullptr },
#endif
#if MT_HAS_TEMPLATES
    { Mod::templates, templates::kRecord, templates::kRecordVersion, nullptr, nullptr, nullptr, nullptr, nullptr,
      nullptr },
#endif
#if MT_HAS_PNEMQOL
    { Mod::pnemqol, pnemqol::kRecord, pnemqol::kRecordVersion, nullptr, pnemqol::load, nullptr, pnemqol::reset,
      pnemqol::storeIfEdited, nullptr },
#endif
#if MT_HAS_ARPFILL
    { Mod::arpfill, arpfill::kRecord, arpfill::kRecordVersion, arpfill::init, arpfill::load, nullptr, nullptr,
      arpfill::storeIfEdited, nullptr },
#endif
#if MT_HAS_ACIDFILL
    { Mod::acidfill, acidfill::kRecord, acidfill::kRecordVersion, acidfill::init, acidfill::load, nullptr, nullptr,
      acidfill::storeIfEdited, nullptr },
#endif
#if MT_HAS_WR2
    { Mod::wr2, wr2::kRecord, wr2::kRecordVersion, wr2::init, wr2::load, wr2::apply, nullptr, nullptr, nullptr },
#endif
#if MT_HAS_LIVE
    { Mod::live, live::kRecord, live::kRecordVersion, live::init, nullptr, nullptr, live::reset, nullptr,
      nullptr },
#endif
};

bool built(Mod id)
{
    switch (id)
    {
    case Mod::colorsong: return MT_HAS_COLORSONG != 0;
    case Mod::copypattern: return MT_HAS_COPYPATTERN != 0;
    case Mod::humanize: return MT_HAS_HUMANIZE != 0;
    case Mod::masterfx: return MT_HAS_MASTERFX != 0;
    case Mod::swing: return MT_HAS_SWING != 0;
    case Mod::tracklen: return MT_HAS_TRACKLEN != 0;
    case Mod::songloop: return MT_HAS_SONGLOOP != 0;
    case Mod::synths: return MT_HAS_SYNTHS != 0;
    case Mod::synthfx: return MT_HAS_SYNTHFX != 0;
    case Mod::resample: return MT_HAS_RESAMPLE != 0;
    case Mod::templates: return MT_HAS_TEMPLATES != 0;
    case Mod::slicethru: return MT_HAS_SLICETHRU != 0;
    case Mod::legato: return MT_HAS_LEGATO != 0;
    case Mod::visualizer: return MT_HAS_VISUALIZER != 0;
    case Mod::pnemqol: return MT_HAS_PNEMQOL != 0;
    case Mod::arpfill: return MT_HAS_ARPFILL != 0;
    case Mod::acidfill: return MT_HAS_ACIDFILL != 0;
    case Mod::wr2: return MT_HAS_WR2 != 0;
    case Mod::live: return MT_HAS_LIVE != 0;
    default: return false; // not ported, or retired
    }
}

void testOneDescriptorPerBuiltMod()
{
    check(registry::kMods.size() == kBuiltModCount, "table size is kBuiltModCount");

    size_t builtCount = 0;
    for (size_t id = 0; id < kModCount; id++)
    {
        const Mod mod = static_cast<Mod>(id);
        size_t entries = 0;
        for (const ModDescriptor& d : registry::kMods)
        {
            entries += d.id == mod ? 1 : 0;
        }
        char name[64];
        snprintf(name, sizeof(name), "mod %zu: %s", id, built(mod) ? "one descriptor" : "no descriptor");
        check(entries == (built(mod) ? 1u : 0u), name);
        builtCount += built(mod) ? 1 : 0;
    }
    check(builtCount == kBuiltModCount, "kBuiltModCount counts the built mods");

    for (size_t i = 0; i < registry::kMods.size(); i++)
    {
        for (size_t j = i + 1; j < registry::kMods.size(); j++)
        {
            check(registry::kMods[i].id != registry::kMods[j].id, "ids unique");
            check(registry::kMods[i].record != registry::kMods[j].record, "records unique");
        }
    }
}

void testDescriptors()
{
    check(registry::kMods.size() == kExpected.size(), "as many descriptors as expected");
    for (size_t i = 0; i < registry::kMods.size() && i < kExpected.size(); i++)
    {
        const ModDescriptor& d = registry::kMods[i];
        const Expected& e = kExpected[i];
        check(d.id == e.id, "order");
        check(d.name != nullptr && d.name[0] != 0, "name");
        check(d.record == static_cast<uint8_t>(d.id) + 1, "record is id + 1");
        check(d.record != project::kImportsRecord, "record isn't the imports record");
        check(d.record == e.record && d.recordVersion == e.recordVersion, "the mod's own record");
        check(d.init == e.init, "init");
        check(d.load == e.load, "load");
        check(d.apply == e.apply, "apply");
        check(d.reset == e.reset, "reset");
        check(d.storeIfEdited == e.storeIfEdited, "storeIfEdited");
        check(d.stored == e.stored, "stored");
    }
}

uint8_t buffer[1024];
Store store(buffer, sizeof(buffer), project::kMagic);

void testWorkspaceLoaded()
{
    store.clear();
    calls.clear();
#if MT_HAS_SWING
    const uint8_t amount = 10;
    store.put(swing::kRecord, swing::kRecordVersion, &amount, 1);
    swing::settings.amount = 0;
#endif
    registry::workspaceLoaded(store);
#if MT_HAS_SWING
    check(swing::settings.amount == amount, "Workspace loaded: Swing's record read");
#endif
    std::vector<std::string> applied;
#if MT_HAS_MASTERFX
    applied.push_back("masterfx::apply");
#endif
#if MT_HAS_SONGLOOP
    applied.push_back("songloop::apply");
#endif
#if MT_HAS_VISUALIZER
    applied.push_back("visualizer::apply");
#endif
    check(calls == applied, "Workspace loaded: each mod's apply once, in the table's order, nothing else");
}

void testSettingEdited()
{
    store.clear();
    registry::workspaceLoaded(store); // every mod's settings back to its defaults
    calls.clear();
    project::setChangedCallback([] { calls.push_back("changed"); });

    registry::settingEdited(store);
    check(calls.empty(), "nothing edited: nothing stored or called");

#if MT_HAS_HUMANIZE
    humanize::settings.timingRange = 20;
#endif
#if MT_HAS_SWING
    swing::settings.amount = 5;
#endif
#if MT_HAS_MASTERFX
    masterfx::settings.slot[masterfx::kReverb].file[0] = 'P'; // a file name: an edit
#endif
    registry::settingEdited(store);

    std::vector<std::string> expected;
#if MT_HAS_HUMANIZE
    expected.push_back("changed");
#endif
#if MT_HAS_SWING
    expected.push_back("changed");
    expected.push_back("swing::amountEdited");
#endif
#if MT_HAS_MASTERFX
    expected.push_back("changed");
    expected.push_back("masterfx::apply");
#endif
    check(calls == expected, "edited: each stored, project marked, then the mod's own call, in order");

    calls.clear();
    registry::settingEdited(store);
    check(calls.empty(), "edited again with nothing new: nothing called");
    project::setChangedCallback(nullptr);
}

const ModDescriptor* findDescriptor(Mod id)
{
    for (const ModDescriptor& d : registry::kMods)
    {
        if (d.id == id)
        {
            return &d;
        }
    }
    return nullptr;
}

// Live mode: the id is 21 and never renumbered; the switch is the unit's (defaults), as Templates'.
void testLive()
{
    check(static_cast<size_t>(Mod::live) == 21, "Live mode is mod 21");
#if MT_HAS_LIVE
    check(findDescriptor(Mod::live) != nullptr, "Live mode has a descriptor");
    if (findDescriptor(Mod::live) != nullptr)
    {
        check(std::string(findDescriptor(Mod::live)->name) == "Live mode", "Live mode's name");
        check(findDescriptor(Mod::live)->record == 22, "Live mode's record is 22");
    }
    defaults[static_cast<size_t>(Mod::live)] = 1;
    switches[static_cast<size_t>(Mod::live)] = 0;
    check(liveOn(), "liveOn follows the unit's default, not the project's switch");
    defaults[static_cast<size_t>(Mod::live)] = 0;
    switches[static_cast<size_t>(Mod::live)] = 1;
    check(!liveOn(), "a project's switch doesn't turn Live mode on");
    defaults[static_cast<size_t>(Mod::live)] = 0;
    switches[static_cast<size_t>(Mod::live)] = 0;
#else
    check(findDescriptor(Mod::live) == nullptr, "no Live mode descriptor when left out");
    check(!liveOn(), "liveOn is false when left out");
#endif
}

void testInit()
{
    // Color Song's, Copy to New's, Track Length's and the Visualizer's init only clear their state; this checks the walk
    // runs without the firmware.
    calls.clear();
    registry::init();
    check(calls.empty(), "init calls no firmware-only function");
}

void testSynthsPicker()
{
#if MT_HAS_SYNTHS
    // The model picker filters CE's list (its engines and plugins come before and after WAVE and PHASE)
    using synths::pickerShows;
    check(pickerShows(true, synths::kWaveTypeId, false) && pickerShows(true, synths::kPhaseTypeId, false),
          "Synths On: the picker shows WAVE and PHASE");
    check(!pickerShows(false, synths::kWaveTypeId, false) && !pickerShows(false, synths::kPhaseTypeId, false),
          "Synths Off: the picker leaves WAVE and PHASE out");
    check(pickerShows(false, synths::kWaveTypeId, true) && pickerShows(false, synths::kPhaseTypeId, true),
          "Synths Off: a part's own WAVE or PHASE keeps its row");
    bool ceShown = true;
    for (int id : { 1, 2, 4, 5, 6, 7, 8, 11, 100, 101 }) // CE's engines, GRAIN and two plugins' ids
    {
        ceShown = ceShown && pickerShows(false, id, false) && pickerShows(true, id, false);
    }
    check(ceShown, "CE's engines and plugins are shown either way");

    // DCO6: in the picker as WAVE and PHASE are; its tiles too; but its two sides are its own
    // (Synth FX keeps both), it has none of the old effect parameters, and it has Unison
    check(pickerShows(true, synths::kDco6TypeId, false) && !pickerShows(false, synths::kDco6TypeId, false) &&
            pickerShows(false, synths::kDco6TypeId, true),
          "DCO6: shown with Synths On, hidden Off unless it is the part's own");
    check(synths::ownsLayout(synths::kWaveTypeId) && synths::ownsLayout(synths::kPhaseTypeId) &&
            synths::ownsLayout(synths::kDco6TypeId) && !synths::ownsLayout(4) && !synths::ownsLayout(100),
          "the tiles' short names: WAVE, PHASE and DCO6, none of CE's");
    check(synths::sidesAlike(synths::kWaveTypeId) && synths::sidesAlike(synths::kPhaseTypeId) &&
            !synths::sidesAlike(synths::kDco6TypeId) && !synths::sidesAlike(4),
          "sides alike (Synth FX's mono, the old effects): WAVE and PHASE only");
    int unison = -1;
    int place = -1;
    const bool dco6 = synths::unisonParams(synths::kDco6TypeId, unison, place);
    bool others = false;
    for (int id : { 1, 2, 4, 5, 6, 7, 8, 11, synths::kWaveTypeId, synths::kPhaseTypeId, 100 })
    {
        int u = -1;
        int pl = -1;
        others = others || synths::unisonParams(id, u, pl);
    }
    check(dco6 && unison == 27 && place == 33 && !others,
          "Unison in the host: DCO6 only, with Unison (27) and Unison Place (33)");
#endif
}

} // namespace

int main()
{
    testOneDescriptorPerBuiltMod();
    testDescriptors();
    testLive();
    testInit();
    testWorkspaceLoaded();
    testSettingEdited();
    testSynthsPicker();
    printf("%d checks, %d failures (%zu mods built)\n", checks, failures, kBuiltModCount);
    return failures == 0 ? 0 : 1;
}
