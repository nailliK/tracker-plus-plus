// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// The mod registry and the calls CE's code makes into the mods. Every hook in a CE
// file is marked "MT:" and sits behind MT_MODS, so other builds stay plain CE.

#ifndef MODS_MODS_H_
#define MODS_MODS_H_

#include "modsBuild.h"

#if MT_MODS

#include <array>
#include <cstddef>
#include <cstdint>

class FileSystem;

namespace mods
{

// Fixed ids, the index into the switches records; never reuse or renumber one. They
// follow the 1.2.0 web patcher's bit order; a mod not ported yet keeps its id unused.
enum class Mod : uint8_t
{
    colorsong = 0,
    humanize = 1,
    interpolate = 2,
    masterfx = 3,
    swing = 4,
    visualizer = 5,
    condtrig = 6,
    synths = 7,
    legato = 8,
    copypattern = 9,
    slicethru = 10,
    resample = 11,
    tracklen = 12,
    songloop = 13,
    chords = 14, // retired: CE has these chords; the id stays unused
    synthfx = 15,
    templates = 16, // device-wide: only its Config -> Mods switch counts
    pnemqol = 17,   // device-wide, as templates: PNEM QoL
    arpfill = 18,
    wr2 = 19, // Slice Weighted Random
    acidfill = 20, // Acid Fill (Pattern button, TimeSting's generator)
    live = 21,     // Live mode: device-wide, as templates; its Config -> Mods switch only. Never renumbered
    kCount
};

constexpr size_t kModCount = static_cast<size_t>(Mod::kCount);

// How many mods this build has (each has an MT_HAS_<NAME> flag).
constexpr size_t kBuiltModCount = 0
#if MT_HAS_COLORSONG
                                  + 1
#endif
#if MT_HAS_COPYPATTERN
                                  + 1
#endif
#if MT_HAS_HUMANIZE
                                  + 1
#endif
#if MT_HAS_MASTERFX
                                  + 1
#endif
#if MT_HAS_SWING
                                  + 1
#endif
#if MT_HAS_TRACKLEN
                                  + 1
#endif
#if MT_HAS_SONGLOOP
                                  + 1
#endif
#if MT_HAS_SYNTHS
                                  + 1
#endif
#if MT_HAS_SYNTHFX
                                  + 1
#endif
#if MT_HAS_RESAMPLE
                                  + 1
#endif
#if MT_HAS_TEMPLATES
                                  + 1
#endif
#if MT_HAS_SLICETHRU
                                  + 1
#endif
#if MT_HAS_LEGATO
                                  + 1
#endif
#if MT_HAS_VISUALIZER
                                  + 1
#endif
#if MT_HAS_PNEMQOL
                                  + 1
#endif
#if MT_HAS_ARPFILL
                                  + 1
#endif
#if MT_HAS_WR2
                                  + 1
#endif
#if MT_HAS_ACIDFILL
                                  + 1
#endif
#if MT_HAS_LIVE
                                  + 1
#endif
  ;

// One byte per mod, 0 Off or 1 On, so Config list items can point at them.
extern std::array<uint8_t, kModCount> switches; // the open project's set
extern std::array<uint8_t, kModCount> defaults; // the set New Project starts with

inline bool on(Mod mod)
{
    return switches[static_cast<size_t>(mod)] != 0;
}

// Shown in Config -> Mods: how many mods the build has.
struct CountText
{
    char text[4];
};

constexpr CountText makeCountText(size_t count)
{
    CountText t{};
    size_t i = 0;
    if (count >= 100)
    {
        t.text[i++] = static_cast<char>('0' + count / 100 % 10);
    }
    if (count >= 10)
    {
        t.text[i++] = static_cast<char>('0' + count / 10 % 10);
    }
    t.text[i] = static_cast<char>('0' + count % 10);
    return t;
}

constexpr CountText kModCountText = makeCountText(kBuiltModCount);

// Boot, after the file manager: loads the defaults from mods.cfg.
void init(FileSystem* fileSystem);

// Main loop, every pass (TrackerImpl::update).
void update();

// USB storage mode on and off (Interface::handleFileTransferMode, main loop). While the computer
// has the card the mods leave it alone, as CE does: update waits (Synth FX's waiting picks, its
// start marker, the slots), and the mods' file calls fail.
void cardLent(bool lent);
bool cardIsLent();

// Config -> Mods action for every item: saves mods.cfg.
void defaultsChanged();

// Config -> Project Settings -> Mods action for every item: the project changed.
void projectSwitchChanged();

#if MT_HAS_COPYPATTERN
// Copy to New's button and the Pattern screen's update.
void copypatternPressed();
void copypatternUpdate();
#endif

#if MT_HAS_SWING
// The same for Global Swing's switch, which also takes effect at once when playing.
void projectSwingSwitchChanged();
#endif

#if MT_HAS_MASTERFX
// The same for Master FX's switch, which also changes the effects that play.
void projectMasterfxSwitchChanged();

// Pattern screen update. Until the first one, Stock plays: on 1.2.0 Freeverb running
// during boot hung the unit.
void masterfxStarted();

// A choice made on the Master page: stored, and applied once the encoder has stopped.
void masterfxChosen();

// A plugin's own knob turned on its page: stored (the plugin already has it).
void masterfxKnobEdited();
#endif

#if MT_HAS_COLORSONG
// The same for Color Song's switch, which also reads the song again when turned on.
void projectColorsongSwitchChanged();

// Song screen update, with Color Song on.
void colorsongUpdate();
#endif

#if MT_HAS_TRACKLEN
// A length changed on the Pattern screen: into the project's record.
void projectTracklenEdited();
// Song pasted tracks: their lengths go with them, if the mod is on. Main loop.
void tracklenTracksPasted(uint8_t sourcePattern, uint8_t destPattern, uint8_t sourceTrack, uint8_t destTrack, uint8_t tracks);
#endif

#if MT_HAS_SONGLOOP
// The same for Song Loop's switch, which also changes the status bar's glyphs.
void projectSongloopSwitchChanged();
#endif

#if MT_HAS_RESAMPLE
namespace resample
{
enum class Buttons : uint8_t;
}
// The Sample Recorder, main loop: a visit starts and ends. A visit latches the project's
// Resample switch.
void resampleRecorderStarted();
void resampleRecorderStopped();
// The key under one of Resample's buttons, on the setup screen: the setting toggles, goes into
// the project's record and marks the project changed. False if the visit is Off or the slot has
// no button, so CE's own handling goes on.
bool resampleSlotPressed(uint8_t slot, resample::Buttons buttons);
#endif

#if MT_HAS_WR2
// Slice Weighted Random's groups changed (the Sample Playback screen, an instrument deleted): into
// the project's record, and the project marked changed. Main loop.
void wr2Changed();
// Instruments from..to deleted (InstrumentDelete, main loop): their groups go too.
void wr2InstrumentsDeleted(uint8_t from, uint8_t to);
#endif

#if MT_HAS_SLICETHRU
// Slice Loop's masks changed (the Sample Playback screen, or an import applied): into the project's
// record, and the project marked changed. Main loop.
void slicethruChanged();
#endif

// After any Config menu edit: mods' settings the menu edits directly are stored if they
// changed, which marks the project changed.
void projectSettingEdited();

// Project file hooks, called from CE's file manager.
void onProjectLeaving();   // before Open or New Project replaces the open project's data
void onProjectOpenCopy();  // ProjectOpen, after the Workspace is filled from the project
void onWorkspaceLoaded();  // WorkspaceProjectLoad finish (boot, Open, New Project)
void onWorkspaceSaved();   // WorkspaceProjectSave finish
void onProjectSaved();     // ProjectSave finish (Save and Save As)

// Project Templates. The File screen shows its button while this is true: the Config -> Mods
// switch, one for the unit (a project's own switch for it is never read).
bool templatesOn();
// Live mode. The Config -> Mods switch, one for the unit (a project's own switch is never read).
// Off: nothing of it runs and its memory is unused.
bool liveOn();
// ProjectSave finish for a copy (Save as Template): the open project's mods.bin into the copy's
// folder. Without notes the records that follow patterns or the song go as the copy's do:
// Track Length keeps pattern 1 only, Color Song's record is left out.
void onProjectCopySaved(const char* folder, bool withNotes);

} // namespace mods

#endif // MT_MODS

#endif /* MODS_MODS_H_ */
