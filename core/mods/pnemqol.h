// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// PNEM QoL: small workflow features after P-N-E-M's PNEM CE (github.com/P-N-E-M/tracker-ce,
// PNEMv2), designed and written by P-N-E-M for their CE fork and ported here as one mod.
// P-N-E-M's code is under CE's license (LICENSE), as is this port; credit: NOTICE.md, section 10.
// Plan: docs/mt/PNEM_QOL_PORT_PLAN.md; user page: docs/mods/pnemqol.md.
//
// One switch for the unit, as Project Templates: Config > Mods > PNEM QoL. Under it one On/Off per
// item, also for the unit, kept in mods.cfg (this mod's record there):
//   - Synth Mute (Global Mixer: the buttons under the synths mute them, Shift solos);
//   - Align mute keys (Shift + a button under the screen mutes the tracks on screen);
//   - Track wrap (Left on the first track goes to the last, and back);
//   - Navigate within track (the arrows go through a track's columns first);
//   - 8 track view (the Pattern screen opens with 8 tracks, a tap on Pattern switches 8 and 4);
//   - Delete note: full row (Delete on a note clears the row on synth and MIDI steps too).
// Transpose (Chromatic or In scale) is the project's: Project Settings > PNEM QoL, in mods.bin.
//
// With the switch Off, or an item Off, every hook falls through to CE's code. The project's own
// byte for this mod in mods.bin's switches record is never read.
//
// Everything here runs in the main loop, except the synth mute's gain in PolySynth::update
// (pnemqolMute.h), which reads only the state the main loop sets.

#ifndef MODS_PNEMQOL_H_
#define MODS_PNEMQOL_H_

#include "mods.h"

#if MT_HAS_PNEMQOL

#include "modsStore.h"

#include <cstddef>
#include <cstdint>

namespace mods
{
namespace pnemqol
{

// The same id in both files: mods.cfg holds the items, mods.bin the project's Transpose.
constexpr uint8_t kRecord = static_cast<uint8_t>(Mod::pnemqol) + 1;
constexpr uint8_t kRecordVersion = 1;
constexpr size_t kRecordSize = 1;

enum Item : uint8_t
{
    kSynthMute,
    kAlignMuteKeys,
    kTrackWrap,
    kNavigateWithinTrack,
    kEightTrackView,
    kDeleteNoteRow,
    kItemCount
};

// One byte per item, 0 Off or 1 On: Config's list items point at them. The unit's.
extern uint8_t items[kItemCount];

// Synth Mute: the soloed synth (0-2), or -1. Not saved, as the mutes.
extern int8_t synthSolo;

// The project's settings, edited by Project Settings > PNEM QoL. Transpose: 0 Chromatic, 1 In scale.
struct Settings
{
    uint8_t transpose = 0;
};
extern Settings settings;

// ---- pure: no CE state (host tests) -------------------------------------------------------------

// The items when mods.cfg has no record: PNEM's defaults, On only for what acts when you use it.
void defaultItems(uint8_t* out);

// mods.cfg's record into out (the defaults for a missing or damaged one), and out into it.
void readItems(const Store& config, uint8_t* out);
bool writeItems(Store& config, const uint8_t* values);

// The project's record into s (the defaults for a missing or damaged one).
Settings readSettings(const Store& project);

// The track a button under the screen mutes or arms with Shift (0-based), or -1 for none.
//   button: 0-7; midiCursor: the cursor is on a MIDI track (CE's own rule);
//   firstVisible: the first track on screen; eightView: the 8-track view (any column choice);
//   maxTracks: the project's Max tracks; align: the item is on.
// Off (CE): tracks 1-8, or 9-16 with the cursor on a MIDI track. On: the last track on screen is
// the last button, at least track 1 on the first button.
int softkeyTrack(uint8_t button, bool midiCursor, uint8_t firstVisible, bool eightView, uint8_t maxTracks, bool align);

// Track wrap: the track an arrow without Shift goes to from track `at`, or -1 when CE's own move
// applies (not at the edge it moves past).
int wrapTrack(uint8_t at, bool right, uint8_t maxTracks);

// Navigate within track: the next column (0 Note, 1 Instr, 2 FX1, 3 FX2) to the right or left of
// `column` among the columns on screen (a mask of those four bits; CE's 4-track view shows all
// four), or -1 at the track's last (or first) column. firstColumn: the column a move onto a
// track lands on, coming from the left (right = true) or the right.
int nextColumn(uint8_t column, bool right, uint8_t visibleMask);
int firstColumn(bool right, uint8_t visibleMask);

// The columns on screen for CE's patternViewMode (0: the 4-track view, all four).
inline uint8_t visibleColumns(uint8_t patternViewMode)
{
    return patternViewMode == 0 ? 0x0F : static_cast<uint8_t>(patternViewMode & 0x0F);
}

// 8 track view: the view a plain tap on Pattern switches to. CE's Note + Instr view (8 tracks).
constexpr uint8_t kEightTrackColumns = 0b0011;

// Transpose in scale: note (0-127) moved `steps` notes of the scale (a 12-bit mask of pitch
// classes, bit 0 = C), or left where it is when the scale has no further note that way. A note
// outside the scale goes to the nearest scale note in that direction first.
int16_t scaleStep(int16_t note, int16_t steps, uint16_t pitchClasses);

// Synth Mute's buttons on release. muted[3] in and out; solo: the soloed part or -1, in and out.
// shift: Solo / Unsolo; else Mute / Unmute (and no solo after).
void synthMutePressed(int part, bool shift, uint8_t* muted, int8_t* solo);

// "Synth 2 (ACD)" -> "ACD"; with another part on the same model "ACD 2"; "Off" for an empty part.
// names: CE's getSynthName of the three parts. out: at least outSize bytes, always ended.
void synthHeader(const char* const* names, int part, char* out, size_t outSize);

// ---- the mod, firmware side ---------------------------------------------------------------------

// The unit's switch and items (Config > Mods), and the project's Transpose.
bool on();
inline bool itemOn(Item item)
{
    return items[item] != 0 && on();
}
bool transposeInScale();

// Registry events.
void load(const Store& project);
bool storeIfEdited(Store& project);
void reset(); // Workspace loaded, or Synth Mute switched off: every synth plays again, no solo

// Config > Mods: the switch or an item changed (main loop). mods.cpp saves mods.cfg.
void itemsChanged();

#ifndef MT_HOST_TEST
// ---- hooks in CE's code (pnemqolCe.cpp), main loop ----------------------------------------------

// Global Mixer, a synth's button released: true if Synth Mute took it (mute, solo).
bool synthButtonReleased(int part);
// The part's gain changed while its button was held: the release changes no mute.
void synthGainEdited(int part);
// Global Mixer drawing: the bottom text of a synth's column, its header, gray when muted.
const char* synthLabel(int part, bool solo);   // nullptr: CE's " "
bool synthHeaderText(int part, char* out, size_t outSize);
bool synthGrey(int part);

// Pattern screen.
int softkeyTrackNow(uint8_t button, bool midiCursor); // CE's own mapping when the item is off
void softkeyLabelsShown(bool arming);                  // the mute (or arming) labels were drawn
void softkeyLabelsGone();                              // Shift released
bool wrapTrackNow(bool right);                         // true: moved, CE's move skipped
void trackMoved();                                     // after previousTrack / nextTrack
bool navigateNow(bool right);                          // true: moved, CE's move skipped
void patternScreenStarted();                           // cPatternEditor::start
void patternPressed();                                 // Pattern down
bool patternTapReleased();                             // true: the view switched, CE's release skipped
bool deleteNoteFullRow();                              // Delete on the Note column

// Transpose: the scale's pitch classes for the project's Notes scale and Root note.
uint16_t projectPitchClasses();
#endif

} // namespace pnemqol
} // namespace mods

#endif // MT_HAS_PNEMQOL

#endif /* MODS_PNEMQOL_H_ */
