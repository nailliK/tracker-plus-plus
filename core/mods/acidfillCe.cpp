// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Acid Fill on the Pattern screen (acidfill.h): the Pattern button opens it on CE's Fill popup with
// fillState 3, as Arp Fill (arpfillCe.cpp) does with 2; CE's handlers hand the jog, arrows and pads here.
// The generator it drives follows Skinnerbox's TimeSting (Time & Timbre pack, Max for Live); see acidfill.h.
//
// One page, the pattern itself under the buttons: Generate, Type, Density, Variations, Length, Pitch/Shift
// (one button: a press switches which of the two the jog and pads change), Cancel, Fill. Every change
// rewrites the region from the copy taken at open, so the pattern holds the line for the settings shown
// (the preview) and Play plays it. Fill keeps it with one Undo revision; Cancel, leaving the screen or a
// pattern load puts the copy back. Design: docs/mt/ACIDFILL_DESIGN.md, "Using it" and "How it becomes
// Tracker steps".
//
// Main loop only: CE's button, jog and pad callbacks, the display's control update and mods::update.
// Only isOpen() is read from the audio interrupt (Sequencer::handleNoteOn).

#include "acidfill.h"

#if MT_HAS_ACIDFILL && !defined(MT_HOST_TEST)

#if MT_HAS_TRACKLEN
#include "tracklen.h"
#endif

#include "FT812.h"
#include "core/interfaceDefs.h"
#include "core/interfacePopups.h"
#include "core/titleBar.h"
#include "display.h"
#include "displayControls.h"
#include "fileManager.h"
#include "mtPadsBacklight.h"
#include "mtSequencer.h"
#include "mtStructs.h"
#include "patternEditor/patternEditor.h"
#include "scales.h"
#include "Tracker.h"

#include <cr_section_macros.h>
#include "modsSdram.h"
#include <cstdio>
#include <cstring>

namespace mods
{
namespace acidfill
{

namespace
{

using Pattern = Sequencer::strPattern;
using CeStep = Sequencer::strPattern::strTrack::strStep;

cPatternEditor& editor()
{
    return patternEditor;
}

// ---- the columns ---------------------------------------------------------------------------------

enum Column : uint8_t
{
    colGenerate,   // a button: the frame never goes on it
    colType,
    colDensity,
    colVariations,
    colLength,
    colPitchShift, // Pitch or Shift, whichever pitchShift says
    kColumns
};

const char* const kTypeNames[16] = { "RANDOM", "xANDOM", "RxNDOM", "RAxDOM", "RANxOM", "RANDxM",
                                     "RANDOx", "AANDxO", "ACNxOM", "ACxEOM", "AxEEOM", "xACEOM",
                                     "AxCEEM", "AAxIEM", "AACxxx", "xACIDx" };

constexpr int16_t kColumnWidth = 800 / 8;
constexpr int16_t kLabelY = 423;
constexpr int16_t kLabelH = 55;
constexpr uint8_t kPads = 48;
constexpr int8_t kPitchMax = 24;
constexpr uint8_t kGlideValue = 4; // CE's G on a sample: about 60 ms, a 303's slide. Synths and MIDI take any value
constexpr uint32_t kBorderBlue = 0x2F9BFF; // Arp Fill's Pattern page border

// ---- the open state ----------------------------------------------------------------------------------

struct Region // no default values: SDRAM (modsSdram.h); findRegions() sets each one
{
    uint8_t first;
    uint8_t length;     // 0: the track isn't filled
    uint8_t instrument;
};

// All in SDRAM, set at open (and the control's handle by createControl), none of it read by the interrupt
struct State
{
    Pattern* openedOn;   // the RAM pattern it opened on: the audio interrupt can swap the two
    uint8_t openedNumber;
    uint8_t column;      // the one with the red frame: colType..colPitchShift
    bool shiftActive;    // the Pitch/Shift column changes Shift
    bool rewritePending;
    bool redrawPending;
    bool wroteAny;
    hControl border;     // the blue line round the screen
    uint16_t savedPlacesCount;
    const uint16_t* savedPlaces[12];
    uint16_t framePlaces[kColumns][4];
    char valueTexts[kColumns][16];
    Region regions[kAllTracks];
};

bool opened = false; // and CE's fillState is 3: update() closes Acid Fill if they ever differ
MT_SDRAM(State) st;
MT_SDRAM(Pattern) copy;
MT_SDRAM(Tables) tables;
MT_SDRAM(acidfill::Step) line[kMaxSteps];
MT_SDRAM(uint8_t) carryOut[kMaxCarry];

uint32_t nowMs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->millis();
}

int clampTo(int v, int lo, int hi)
{
    return v < lo ? lo : (v > hi ? hi : v);
}

// ---- the region and the writing ----------------------------------------------------------------------

uint8_t trackLength(uint8_t track, uint8_t patternLength)
{
#if MT_HAS_TRACKLEN
    if (on(Mod::tracklen))
    {
        return static_cast<uint8_t>(
          tracklen::ownLength(tracklen::stored(mtProject.values.actualPattern, track), patternLength));
    }
#endif
    (void)track;
    return patternLength;
}

// Each track's region, from the selection or the cursor's track; the notes go on the last used instrument, as
// CE's own note entry puts them (a sample instrument on a track that can't play one becomes MIDI 1). The
// longest region's length, 0 if none.
uint8_t findRegions()
{
    cPatternEditor& e = editor();
    const uint8_t patternLength = sequencer.getPatternLength();
    int firstTrack = e.trackerPattern.actualTrack;
    int lastTrack = firstTrack;
    int firstStep = 0;
    int lastStep = patternLength - 1;
    if (isMultiSelection())
    {
        firstTrack = e.trackerPattern.selectStartTrack;
        lastTrack = e.trackerPattern.selectEndTrack;
        if (firstTrack > lastTrack)
        {
            const int t = firstTrack;
            firstTrack = lastTrack;
            lastTrack = t;
        }
        if (!e.trackerPattern.selectColumn)
        {
            firstStep = e.trackerPattern.selectStartStep;
            lastStep = e.trackerPattern.selectEndStep;
            if (firstStep > lastStep)
            {
                const int s = firstStep;
                firstStep = lastStep;
                lastStep = s;
            }
        }
    }
    uint8_t longest = 0;
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        st.regions[t] = Region{ 0, 0, 0 };
        if (t < firstTrack || t > lastTrack || firstStep < 0)
        {
            continue;
        }
        const int last = lastStep < trackLength(t, patternLength) - 1 ? lastStep : trackLength(t, patternLength) - 1;
        if (last < firstStep)
        {
            continue;
        }
        Region& r = st.regions[t];
        r.first = static_cast<uint8_t>(firstStep);
        const int length = last - firstStep + 1;
        r.length = static_cast<uint8_t>(length > kMaxSteps ? kMaxSteps : length);
        r.instrument =
          sequencer.changeInstrumentInSpecificOrder(mtProject.values.lastUsedInstrument, 0, !isSampleTrack(t));
        longest = r.length > longest ? r.length : longest;
    }
    return longest;
}

// What Acid Fill writes: the note, Volume, Gate and Glide. m and V go too, so the line plays as written.
bool removedFx(uint8_t type)
{
    return type == sequencer.fx.FX_TYPE_GATE_LENGTH || type == sequencer.fx.FX_TYPE_MICROMOVE ||
           type == sequencer.fx.FX_TYPE_VOLUME || type == sequencer.fx.FX_TYPE_GLIDE;
}

// One step from the copy and the line's step there. A note is written whole: the instrument, Volume in FX 1,
// Glide or Gate in FX 2 (CE stores FX 1 as fx[1] and FX 2 as fx[0]). An OFF clears both FX. An empty step
// keeps its instrument and its FX but those above. The fields go in the order instrument, m, V, FX, note, so
// the interrupt never plays a new note on an old instrument.
void writeStep(CeStep& to, const CeStep& from, const acidfill::Step& w, uint8_t instrument)
{
    CeStep out = from;
    out.note = Sequencer::STEP_NOTE_EMPTY;
    out.micromove = -1;
    out.volume = Sequencer::STEP_VELO_DEFAULT;
    for (int f = 0; f < Sequencer::kStepFxSlots; f++)
    {
        if (removedFx(out.fx[f].type))
        {
            out.fx[f].type = 0;
            out.fx[f].value = 0;
        }
    }
    if (w.note >= 0)
    {
        out.instrument = instrument;
        out.note = w.note;
        out.fx[1].type = w.volume >= 0 ? sequencer.fx.FX_TYPE_VOLUME : 0;
        out.fx[1].value = w.volume >= 0 ? static_cast<uint8_t>(w.volume) : 0;
        out.fx[0].type = w.glide ? sequencer.fx.FX_TYPE_GLIDE : (w.gate >= 0 ? sequencer.fx.FX_TYPE_GATE_LENGTH : 0);
        out.fx[0].value = w.glide ? kGlideValue : (w.gate >= 0 ? static_cast<uint8_t>(w.gate) : 0);
    }
    else if (w.note == kNoteOff)
    {
        out.note = Sequencer::STEP_NOTE_OFF_DEFAULT;
        out.fx[0].type = 0;
        out.fx[0].value = 0;
        out.fx[1].type = 0;
        out.fx[1].value = 0;
    }
    to.instrument = out.instrument;
    to.micromove = out.micromove;
    to.volume = out.volume;
    to.fx[0] = out.fx[0];
    to.fx[1] = out.fx[1];
    to.note = out.note;
}

// False once the sequencer has moved on to another pattern by itself: song mode, or a queued pattern whose
// file was already loaded when Acid Fill opened, so beforePatternLoad() had nothing to catch.
bool onItsPattern()
{
    return sequencer.getPatternToUI() == st.openedOn && mtProject.values.actualPattern == st.openedNumber;
}

uint16_t scaleMask()
{
    const uint8_t scale = projectScale();
    return scaleDef[scale <= MAX_SCALE ? scale : 0];
}

// The line for the settings now, into line[]
void makeLine()
{
    uint8_t count = 0;
    generate(current(), tables, carryOut, count);
    steps(tables, current(), projectRoot(), scaleMask(), line);
}

// Writes into the pattern Acid Fill opened on, wherever it is now. After a swap that's the RAM pattern the
// next load fills, so it can't reach another pattern's steps. A region longer than Length repeats the line.
void writeLine()
{
    makeLine();
    const uint8_t n = current().length;
    Pattern* pattern = st.openedOn;
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        const Region& r = st.regions[t];
        for (uint8_t i = 0; i < r.length; i++)
        {
            writeStep(pattern->track[t].step[r.first + i], copy.track[t].step[r.first + i], line[i % n], r.instrument);
        }
    }
    st.wroteAny = true;
}

void restoreCopy()
{
    Pattern* pattern = st.openedOn;
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        const Region& r = st.regions[t];
        if (r.length != 0)
        {
            memcpy(&pattern->track[t].step[r.first], &copy.track[t].step[r.first], r.length * sizeof(CeStep));
        }
    }
}

// ---- the settings --------------------------------------------------------------------------------------

struct Range
{
    int lo;
    int hi;
};

Range rangeOf(uint8_t c)
{
    const Settings& s = current();
    switch (c)
    {
        case colType: return { 0, 15 };
        case colDensity: return { 1, 16 };
        case colVariations: return { 0, 16 };
        case colLength: return { 1, kMaxSteps };
        case colPitchShift: return st.shiftActive ? Range{ 0, s.length - 1 } : Range{ -kPitchMax, kPitchMax };
        default: return { 0, 0 };
    }
}

int valueOf(uint8_t c)
{
    const Settings& s = current();
    switch (c)
    {
        case colType: return s.type;
        case colDensity: return s.density;
        case colVariations: return s.variations;
        case colLength: return s.length;
        case colPitchShift: return st.shiftActive ? s.shift : s.pitch;
        default: return 0;
    }
}

// True if it changed
bool setValue(uint8_t c, int v)
{
    const Range r = rangeOf(c);
    v = clampTo(v, r.lo, r.hi);
    if (v == valueOf(c))
    {
        return false;
    }
    Settings& s = current();
    switch (c)
    {
        case colType: s.type = static_cast<uint8_t>(v); break;
        case colDensity: s.density = static_cast<uint8_t>(v); break;
        case colVariations: s.variations = static_cast<uint8_t>(v); break;
        case colLength:
            s.length = static_cast<uint8_t>(v);
            if (s.shift >= s.length)
            {
                s.shift = static_cast<uint8_t>(s.length - 1);
            }
            break;
        case colPitchShift:
            if (st.shiftActive)
            {
                s.shift = static_cast<uint8_t>(v);
            }
            else
            {
                s.pitch = static_cast<int8_t>(v);
            }
            break;
        default: return false;
    }
    return true;
}

// A pad: the value in the pad's place, one a pad while they fit, else spread over the 48 pads
bool setByPad(uint8_t c, uint8_t pad)
{
    const Range r = rangeOf(c);
    const int count = r.hi - r.lo + 1;
    if (count <= kPads)
    {
        return pad < count && setValue(c, r.lo + pad);
    }
    return setValue(c, r.lo + (pad * (count - 1) + (kPads - 1) / 2) / (kPads - 1));
}

// Generate: the carry the settings shown generated becomes the new seed's carry-in, so a saved project
// reproduces what was shown, then a new seed, and Pitch back to 0
void generateNew()
{
    Settings& s = current();
    uint8_t count = 0;
    generate(s, tables, carryOut, count);
    s.carryCount = count <= kMaxCarry ? count : kMaxCarry;
    memcpy(s.carry, carryOut, s.carryCount);
    uint32_t x = (static_cast<uint32_t>(s.seed) << 16) ^ nowMs() ^ 0x9E3779B9u;
    uint16_t seed = s.seed;
    while (seed == s.seed)
    {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        seed = static_cast<uint16_t>(x ^ (x >> 16));
    }
    s.seed = seed;
    s.pitch = 0;
}

const char* valueText(uint8_t c)
{
    char* out = st.valueTexts[c];
    const Settings& s = current();
    switch (c)
    {
        case colType: return kTypeNames[s.type & 15];
        case colPitchShift:
            if (st.shiftActive)
            {
                snprintf(out, sizeof(st.valueTexts[c]), "Shift %d", s.shift);
            }
            else
            {
                snprintf(out, sizeof(st.valueTexts[c]), s.pitch > 0 ? "Pitch +%d" : "Pitch %d", s.pitch);
            }
            return out;
        default: snprintf(out, sizeof(st.valueTexts[c]), "%d", valueOf(c)); return out;
    }
}

const char* titleOf(uint8_t c)
{
    switch (c)
    {
        case colGenerate: return "Generate";
        case colType: return "Type";
        case colDensity: return "Density";
        case colVariations: return "Variations";
        case colLength: return "Length";
        default: return "Pitch/Shift";
    }
}

// ---- the screen ------------------------------------------------------------------------------------------

// The pattern looks like CE's pattern screen: a 3 pixel line round it says it's still Acid Fill's, as Arp
// Fill's Pattern page has it
class cAcidFillBorder : public cDisplayControl
{
  public:
    explicit cAcidFillBorder(strControlProperties* properties)
      : cDisplayControl(controlIdSimpleBox, 1)
    {
        (void)properties;
    }
    void setStyle(uint32_t s) override { style = s; }
    void setText(const char* t) override { text = t; }
    void setValue(int v) override { value = v; }
    void setColors(const uint32_t* c) override { colors = c; }
    void setData(void* d) override { (void)d; }

    void update() override
    {
        if (!opened)
        {
            return;
        }
        constexpr int16_t top = 29;
        API_COLOR(kBorderBlue);
        API_LINE_WIDTH(16);
        API_BEGIN(RECTS);
        rect(0, top, 800, 3);
        rect(0, 477, 800, 3);
        rect(0, top, 3, 480 - top);
        rect(797, top, 3, 480 - top);
        API_END();
    }

  private:
    static void rect(int16_t x, int16_t y, int16_t w, int16_t h)
    {
        API_VERTEX2F(x, y);
        API_VERTEX2F(x + w - 1, y + h - 1);
    }
};

hControl listControl(uint8_t i)
{
    cPatternEditor& e = editor();
    const hControl all[5] = { e.param3PopupListControl, e.param1PopupListControl, e.param2PopupListControl,
                              e.intstrumentsFromPopupListControl, e.intstrumentsToPopupListControl };
    return all[i];
}

void hideFillControls()
{
    cPatternEditor& e = editor();
    for (uint8_t i = 0; i < 5; i++)
    {
        display.setControlHide(listControl(i));
        display.refreshControl(listControl(i));
    }
    const hControl bars[3] = { e.val1PopupBar, e.val2PopupBar, e.val3PopupBar };
    for (uint8_t i = 0; i < 3; i++)
    {
        display.setControlHide(bars[i]);
        display.refreshControl(bars[i]);
    }
    display.setControlHide(e.valCancelEmptyPopupBar);
    display.setControlHide(e.valFillEmptyPopupBar);
    display.refreshControl(e.valCancelEmptyPopupBar);
    display.refreshControl(e.valFillEmptyPopupBar);
}

void showPage()
{
    cPatternEditor& e = editor();
    hideFillControls();
    padsBacklight.clearGlobalPads(1, 1, 0); // none lit, as on CE's Fill lists
    for (uint8_t c = 0; c < 8; c++)
    {
        display.setControlStyle(e.label[c],
                                controlStyleCenterX | controlStyleCenterY | controlStyleFont3 | controlStyleShow);
        display.setControlStyle2(e.label[c], controlStyleCenterX | controlStyleCenterY | controlStyleFont2);
    }
    for (uint8_t c = 0; c < kColumns; c++)
    {
        st.framePlaces[c][0] = static_cast<uint16_t>(kColumnWidth * c);
        st.framePlaces[c][1] = kLabelY;
        st.framePlaces[c][2] = kColumnWidth - 1;
        st.framePlaces[c][3] = kLabelH;
        e.frameData.places[c] = &st.framePlaces[c][0];
        display.setControlText(e.label[c], titleOf(c));
        if (c == colGenerate) // a button: its one line, as Arp Fill's Add and Save
        {
            display.setControlStyle2(e.label[c], controlStyleCenterX | controlStyleCenterY | controlStyleFont3);
            display.setControlText2(e.label[c], "");
            display.setControlValue(e.label[c], 0);
            display.setControlColors(e.label[c], display.getTheme().activeButtonLabelsColors);
        }
        else // cLabel draws its second line only with a value of 1 or more (label.cpp)
        {
            display.setControlText2(e.label[c], valueText(c));
            display.setControlValue(e.label[c], 1);
            display.setControlColors(e.label[c], display.getTheme().activeLabelsColors);
        }
        display.refreshControl(e.label[c]);
    }
    e.frameData.placesCount = kColumns;
    display.setControlText(e.label[6], "Cancel");
    display.setControlText2(e.label[6], "");
    display.setControlText(e.label[7], "Fill");
    display.setControlText2(e.label[7], "");
    for (uint8_t c = 6; c < 8; c++)
    {
        display.setControlValue(e.label[c], 0);
        display.setControlColors(e.label[c], display.getTheme().activeLabelsColors);
        display.refreshControl(e.label[c]);
    }

    display.setControlHide(e.patternPopupLabel);
    display.setControlHide(e.patternPopupTitleLabel);
    e.trackerPattern.popupMode &= ~1;
    display.setControlShow(e.patternControl);
    e.refreshPattern();
    if (mtConfig.general.patternInfo == 0) // CE's title bar is shown (showTitleBar)
    {
        e.titleBar->setRightLabel("Acid Fill");
        e.titleBar->showRightLabel(true);
    }
    display.refreshControl(e.patternPopupLabel);
    display.refreshControl(e.patternPopupTitleLabel);
    display.refreshControl(e.patternControl);
    display.setControlValue(e.bgLabel, 255);
    display.refreshControl(e.bgLabel);
    if (st.border >= 0)
    {
        display.setControlShow(st.border);
        display.refreshControl(st.border);
    }
    display.setControlValue(e.frameControl, st.column);
    display.setControlShow(e.frameControl);
    display.refreshControl(e.frameControl);
    display.synchronizeRefresh();
}

// ---- open, Fill and Cancel -------------------------------------------------------------------------------

void restoreControls()
{
    cPatternEditor& e = editor();
    for (uint16_t i = 0; i < st.savedPlacesCount && i < 12; i++)
    {
        e.frameData.places[i] = st.savedPlaces[i];
    }
    e.frameData.placesCount = st.savedPlacesCount;
    if (st.border >= 0)
    {
        display.setControlHide(st.border);
        display.refreshControl(st.border);
    }
}

void finish(bool keep, bool restartScreen)
{
    if (!opened)
    {
        return;
    }
    const bool here = onItsPattern(); // if not, its pattern is gone from the screen: only Cancel's part
    keep = keep && here;
    restoreCopy();
    opened = false; // after the copy is back, so a save (patternToSave) never has the preview
    if (keep)
    {
        newFileManager.storePatternUndoRevision();
        writeLine();
    }
    if (here && (keep || st.wroteAny))
    {
        newFileManager.setActualPatternStructChanged();
    }
    projectSettingEdited(); // the settings are the project's, Fill or Cancel

    cPatternEditor& e = editor();
    restoreControls();
    e.fillState = 0;
    e.selectedPlace = -1;
    e.hideFillPopup();
    e.lightUpPadBoard();
    e.showActualParamOnBar(true); // the title bar's right label back to CE's
    display.setControlShow(e.patternControl);
    if (restartScreen)
    {
        e.start(0);
    }
}

void buttonPressed(uint8_t button)
{
    if (!opened)
    {
        return;
    }
    if (button == colGenerate)
    {
        generateNew();
        st.rewritePending = true;
    }
    else if (button < kColumns)
    {
        const bool again = st.column == button;
        st.column = button;
        if (again && button == colPitchShift)
        {
            st.shiftActive = !st.shiftActive; // the same button: the other one of the two
        }
        else if (again)
        {
            // one value on, from the last back to the first, as CE's Fill (changeFillDataByActionButton)
            const Range r = rangeOf(button);
            st.rewritePending = setValue(button, valueOf(button) >= r.hi ? r.lo : valueOf(button) + 1);
        }
    }
    else
    {
        finish(button == 7, true);
        return;
    }
    st.redrawPending = true;
}

void buttonState(uint8_t button, uint8_t state)
{
    if (state == buttonPress)
    {
        buttonPressed(static_cast<uint8_t>(button - interfaceButton0));
    }
}

void bindButtons()
{
    cPatternEditor& e = editor();
    e.ip->clearButtonsRange(interfaceButton0, interfaceButton7);
    for (uint8_t i = 0; i < 8; i++)
    {
        e.ip->setButtonObj(static_cast<uint8_t>(interfaceButton0 + i), buttonState);
    }
}

} // namespace

// ---- the API -------------------------------------------------------------------------------------------

static_assert(Sequencer::strFxConsts::FX_TYPE_VOLUME == 18 && Sequencer::strFxConsts::FX_TYPE_GLIDE == 19 &&
                Sequencer::strFxConsts::FX_TYPE_GATE_LENGTH == 20,
              "Volume, Glide and Gate Length are CE's FX 18, 19 and 20");
static_assert(kNoteEmpty == Sequencer::STEP_NOTE_EMPTY && kNoteOff == Sequencer::STEP_NOTE_OFF_DEFAULT,
              "acidfill.h's notes are CE's");

bool isOpen()
{
    return opened;
}

void createControl()
{
    // Every time: leaving the Pattern screen deletes all its controls, this one with them, and the slot goes
    // to another control (as Arp Fill's)
    strControlProperties prop;
    prop.x = 0;
    prop.y = 0;
    prop.w = 800;
    prop.h = 480;
    prop.style = 0;
    st.border = display.createControl<cAcidFillBorder>(&prop);
}

void open()
{
    cPatternEditor& e = editor();
    // a step popup's end gives the screen back to CE (cancelPopups), so not while one is up
    if (opened || e.fillState != 0 || !on(Mod::acidfill) || mtPopups.getStepPopupState() != stepPopupNone)
    {
        return;
    }
    // Left while it plays, performance mode keeps other patterns' tracks in this one until it ends: a fill
    // would mark the mix as changed, and CE would save it as the pattern
    if (sequencer.isPerformancePatternChanged())
    {
        return;
    }
    DISABLE_GLOBAL_INTERRUPTS(); // the two together: the interrupt changes both on a pattern switch
    st.openedOn = sequencer.getPatternToUI();
    st.openedNumber = mtProject.values.actualPattern;
    ENABLE_GLOBAL_INTERRUPTS();
    memcpy(&copy, st.openedOn, sizeof(Pattern));
    const uint8_t longest = findRegions();
    if (longest == 0)
    {
        return;
    }
    setProjectKey(mtProject.values.padBoardRootNote, mtProject.values.padBoardScale); // as Project Settings has it now
    Settings& s = current();
    s.length = longest; // the region's: shorter tracks of a selection are cut
    if (s.shift >= s.length)
    {
        s.shift = static_cast<uint8_t>(s.length - 1);
    }
    opened = true;
    st.wroteAny = false;
    st.rewritePending = false;
    st.redrawPending = false;
    st.column = colType;
    st.shiftActive = false;

    st.savedPlacesCount = e.frameData.placesCount;
    for (uint16_t i = 0; i < 12; i++)
    {
        st.savedPlaces[i] = e.frameData.places[i];
    }

    e.focusOnPattern(); // before fillState 3, which leaves the focus to Acid Fill
    e.fillState = 3;
    e.undoRedoButtonReleaseBlocker = 1;
    e.trackerPattern.popupMode |= 1;
    bindButtons();

    writeLine();
    showPage();
}

void redraw()
{
    if (opened)
    {
        showPage();
    }
}

void jog(int16_t value)
{
    if (!opened)
    {
        return;
    }
    if (setValue(st.column, valueOf(st.column) + value))
    {
        st.rewritePending = true;
    }
    st.redrawPending = true;
}

void arrow(int8_t x, int8_t y)
{
    if (!opened)
    {
        return;
    }
    if (x != 0)
    {
        const int to = st.column + x;
        if (to > colGenerate && to < kColumns)
        {
            st.column = static_cast<uint8_t>(to);
        }
        st.redrawPending = true;
        return;
    }
    jog(y);
}

void pad(uint8_t padIndex)
{
    if (!opened)
    {
        return;
    }
    if (setByPad(st.column, padIndex))
    {
        st.rewritePending = true;
    }
    st.redrawPending = true;
}

void close()
{
    finish(false, false);
}

void beforePatternLoad()
{
    if (opened)
    {
        finish(false, true);
    }
}

const void* patternToSave(const void* pattern)
{
    return opened && pattern == st.openedOn ? &copy : pattern;
}

void update(bool lentNow)
{
    (void)lentNow; // no card work
    // Its pattern gone, or CE's screen no longer Acid Fill's: close as Cancel
    if (opened && (!onItsPattern() || editor().fillState != 3))
    {
        finish(false, true);
    }
    if (!opened)
    {
        return;
    }
    if (st.rewritePending)
    {
        st.rewritePending = false;
        writeLine();
        editor().refreshPattern();
    }
    if (st.redrawPending)
    {
        st.redrawPending = false;
        showPage();
    }
}

} // namespace acidfill
} // namespace mods

#endif // MT_HAS_ACIDFILL && !MT_HOST_TEST
