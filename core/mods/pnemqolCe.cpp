// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// PNEM QoL, the hooks in CE's screens (see pnemqol.h), after P-N-E-M's code in PNEM CE: the Global
// Mixer's synth buttons, the Pattern screen's softkeys, arrows, Pattern tap and Delete, and the
// project's scale for Transpose. All main loop: CE calls these from its button handlers and screen
// drawing. The only interrupt side is pnemqolMute.h, which reads mute::state.muted.

#include "pnemqol.h"

#if MT_HAS_PNEMQOL && !defined(MT_HOST_TEST)

#include "pnemqolMute.h"

#include "core/interfaceDefs.h"
#include "display.h"
#include "fileManager.h"
#include "masterParams/masterParams.h"
#include "mtSequencer.h"
#include "mtStructs.h"
#include "patternEditor/patternEditor.h"
#include "scales.h"

#ifdef FEATURE_SYNTH
#include "Synth.h"
#include <string>
#endif

namespace mods
{
namespace pnemqol
{

// ---- Synth Mute: the Global Mixer's third page --------------------------------------------------

namespace
{

bool ignoreRelease[mute::kParts]; // the gain changed while the button was held
bool partOff[mute::kParts];       // no engine: the header says "Off", and the column grays
// The three headers, built together when part 0's is asked (CE draws 0, 1, 2 in turn), at the
// size of CE's label for them, which holds "OXIDE 2".
char headers[mute::kParts][sizeof(cMasterParams::synthVoiceLabel[0])];

bool mixerPage()
{
    return masterParams.displayType == cMasterParams::displayMode::mixerDelayReverb;
}

} // namespace

bool synthButtonReleased(int part)
{
    if (part < 0 || part >= mute::kParts)
    {
        return false;
    }
    const bool ignore = ignoreRelease[part];
    ignoreRelease[part] = false;
    if (ignore || !itemOn(kSynthMute) || !mixerPage())
    {
        return false;
    }

    uint8_t muted[mute::kParts];
    for (int p = 0; p < mute::kParts; p++)
    {
        muted[p] = mute::state.muted[p];
    }
    synthMutePressed(part, masterParams.isSolo != 0, muted, &synthSolo);
    for (int p = 0; p < mute::kParts; p++)
    {
        mute::state.muted[p] = muted[p]; // the interrupt fades it over its next block
    }

    masterParams.showMixerDelayReverbScreen();
    return true;
}

void synthGainEdited(int part)
{
    if (part >= 0 && part < mute::kParts)
    {
        ignoreRelease[part] = true;
    }
}

const char* synthLabel(int part, bool solo)
{
    if (part < 0 || part >= mute::kParts || !itemOn(kSynthMute))
    {
        return nullptr;
    }
    if (solo)
    {
        return synthSolo == part ? "Unsolo" : "Solo";
    }
    return mute::state.muted[part] != 0 ? "Unmute" : "Mute";
}

bool synthHeaderText(int part, char* out, size_t outSize)
{
#ifdef FEATURE_SYNTH
    if (part < 0 || part >= mute::kParts || outSize == 0 || !itemOn(kSynthMute))
    {
        return false;
    }
    Synth* synth = newFileManager.getSynth();
    if (synth == nullptr)
    {
        return false;
    }
    if (part == 0 || part == masterParams.firstSynthShown()) // the first that a page draws
    {
        // CE's own name, "Synth 2 (ACD)", as its title bar and instrument list take it: a short
        // string, built and freed here in the main loop.
        std::string names[mute::kParts];
        const char* pointers[mute::kParts];
        for (int p = 0; p < mute::kParts; p++)
        {
            names[p] = synth->getSynthName(p);
            pointers[p] = names[p].c_str();
            partOff[p] = names[p].ends_with("(Off)");
        }
        for (int p = 0; p < mute::kParts; p++)
        {
            synthHeader(pointers, p, headers[p], sizeof(headers[p]));
        }
    }
    snprintf(out, outSize, "%s", headers[part]);
    return true;
#else
    (void)part;
    (void)out;
    (void)outSize;
    return false;
#endif
}

bool synthGrey(int part)
{
    if (part < 0 || part >= mute::kParts || !itemOn(kSynthMute))
    {
        return false;
    }
    return mute::state.muted[part] != 0 || partOff[part];
}

// ---- the Pattern screen -------------------------------------------------------------------------

namespace
{

cPatternEditor& editor()
{
    return patternEditor;
}

bool shiftHeld()
{
    return editor().buttons->isButtonPressed(interfaceButtonShift) != 0;
}

uint8_t labelsShown = 0; // Align mute keys: 1 the mute labels, 2 the arming labels, while Shift is held
int8_t labelsFirst = 0;  // the first track on screen when they were drawn
bool shiftAtPatternPress = false;
bool viewSet = false; // 8 track view: the first start of the Pattern screen since power-on is past

// As the Note, Instr, FX1 and FX2 buttons choose the column, without their other work (views,
// popups). PNEM's pnemSetEditParam.
void setEditParam(uint8_t param)
{
    cPatternEditor& e = editor();
    if (param != e.editParam)
    {
        e.previousEditParam = e.editParam;
        e.editParam = param;
    }
    e.trackerPattern.selectedParam = param;
    e.wasNotesEditBefore = 0;
    if (e.editMode || sequencer.isStop())
    {
        e.trackerPattern.selectState = 1;
        e.trackerPattern.selectColumn = 0;
        e.isSelectingNow = 0;
    }
    e.showActualParamOnBar();
    e.showFxInfo();
    e.lightUpPadBoard();
    display.refreshControl(e.patternControl);
}

} // namespace

int softkeyTrackNow(uint8_t button, bool midiCursor)
{
    const cPatternEditor& e = editor();
    return softkeyTrack(button,
                        midiCursor,
                        static_cast<uint8_t>(e.trackerPattern.firstVisibleTrack),
                        e.patternViewMode > 0,
                        getProjectMaxTracks(),
                        itemOn(kAlignMuteKeys));
}

void softkeyLabelsShown(bool arming)
{
    labelsShown = arming ? 2 : 1;
    labelsFirst = editor().trackerPattern.firstVisibleTrack;
}

void softkeyLabelsGone()
{
    labelsShown = 0;
}

void trackMoved()
{
    cPatternEditor& e = editor();
    if (labelsShown == 0 || !itemOn(kAlignMuteKeys) || !shiftHeld() ||
        e.trackerPattern.firstVisibleTrack == labelsFirst)
    {
        return;
    }
    // Shift + an arrow scrolled the tracks under the labels: they follow, as the buttons do.
    const bool midiCursor = !isSampleTrack(e.trackerPattern.actualTrack);
    if (labelsShown == 2)
    {
        e.showRecordArmingButtons(1, midiCursor);
    }
    else
    {
        e.showMuteButtons(1, midiCursor);
    }
}

bool wrapTrackNow(bool right)
{
    if (!itemOn(kTrackWrap) || shiftHeld())
    {
        return false;
    }
    cPatternEditor& e = editor();
    const int to = wrapTrack(static_cast<uint8_t>(e.trackerPattern.actualTrack), right, getProjectMaxTracks());
    if (to < 0)
    {
        return false;
    }

    // As CE's own move without Shift (PNEM's pnemWrapTrack).
    e.trackerPattern.actualTrack = static_cast<int8_t>(to);
    e.focusOnActual();
    if (e.editMode || sequencer.isStop())
    {
        e.trackerPattern.selectState = 1;
        e.trackerPattern.selectColumn = 0;
        e.isSelectingNow = 0;
    }
    e.showFxInfo();
    e.lightUpPadBoard();
    display.refreshControl(e.patternControl);
    return true;
}

bool navigateNow(bool right)
{
    if (!itemOn(kNavigateWithinTrack) || shiftHeld())
    {
        return false; // Shift + arrow selects tracks, as in CE
    }
    cPatternEditor& e = editor();
    const uint8_t visible = visibleColumns(e.patternViewMode);
    if (visible == 0)
    {
        return false;
    }

    const int column = nextColumn(e.editParam, right, visible);
    if (column >= 0)
    {
        setEditParam(static_cast<uint8_t>(column));
        return true;
    }

    // Past the track's last column (first, going left): CE's move to the next track (Track wrap's
    // too), onto that track's first column (last, going left).
    const auto before = e.trackerPattern.actualTrack;
    if (right)
    {
        e.nextTrack();
    }
    else
    {
        e.previousTrack();
    }
    if (e.trackerPattern.actualTrack != before)
    {
        setEditParam(static_cast<uint8_t>(firstColumn(right, visible)));
    }
    return true;
}

void patternScreenStarted()
{
    if (viewSet)
    {
        return;
    }
    viewSet = true;
    if (itemOn(kEightTrackView))
    {
        cPatternEditor& e = editor();
        e.patternViewMode = kEightTrackColumns;
        e.focusOnActual();
        display.setControlValue(e.patternControl, e.patternViewMode);
    }
}

void patternPressed()
{
    shiftAtPatternPress = shiftHeld();
}

bool patternTapReleased()
{
    cPatternEditor& e = editor();
    // Shift + Pattern is the Visualizer's (and CE's paste with Pattern held): no view switch then.
    // After a column choice (Pattern + Note ...) CE keeps that view, and from any 8-track view
    // CE's own release goes back to 4 tracks.
    if (!itemOn(kEightTrackView) || shiftAtPatternPress || e.patternViewChanged != 0 ||
        e.patternViewMode != 0)
    {
        return false;
    }
    e.patternViewMode = kEightTrackColumns;
    e.selectedParams[0] = 0;
    e.selectedParams[1] = 0;
    e.focusOnActual();
    display.setControlValue(e.patternControl, e.patternViewMode);
    display.refreshControl(e.patternControl);
    return true;
}

bool deleteNoteFullRow()
{
    return itemOn(kDeleteNoteRow);
}

// ---- Transpose ----------------------------------------------------------------------------------

uint16_t projectPitchClasses()
{
    const uint8_t scale = mtProject.values.padBoardScale;
    if (scale == 0 || scale > MAX_SCALE)
    {
        return 0; // Chromatic, or no scale: CE's semitones
    }
    const uint8_t root = mtProject.values.padBoardRootNote;
    uint16_t mask = 0;
    for (uint8_t n = 0; n < 12; n++)
    {
        if (isInScale(n, root, scale))
        {
            mask |= static_cast<uint16_t>(1u << n);
        }
    }
    return mask;
}

} // namespace pnemqol
} // namespace mods

#endif // MT_HAS_PNEMQOL && !MT_HOST_TEST
