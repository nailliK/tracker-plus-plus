// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Arp Fill on the Pattern screen (arpfill.h): the page 3 button opens it on CE's Fill popup with
// fillState 2; CE's handlers hand the jog, arrows and pads here. Every change rewrites the region
// from the copy taken at open, so the pattern holds the arp for the current settings (the
// preview). Fill keeps it with one Undo revision; Cancel, leaving the screen or a pattern load
// puts the copy back. Plan: docs/mt/ARPFILL_PLAN.md, sections 3, 4, 6.6, 8 and 9.
//
// Main loop only: CE's button, jog and pad callbacks, the display's control update and
// mods::update. Nothing here runs in the audio interrupt.

#include "arpfill.h"

#if MT_HAS_ARPFILL && !defined(MT_HOST_TEST)

#include "modsCardGuard.h"
#include "modsFileIo.h"
#if MT_HAS_TRACKLEN
#include "tracklen.h"
#endif

#include "FT812.h"
#include "core/interfaceDefs.h"
#include "core/interfacePopups.h"
#include "core/songTimer.h"
#include "core/titleBar.h"
#include "display.h"
#include "displayControls.h"
#include "fileManager.h"
#include "mtPadBoard.h"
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
FileIo& arpfillFiles(); // mods.cpp: the mods' card access

namespace arpfill
{

namespace
{

using Pattern = Sequencer::strPattern;
using Step = Sequencer::strPattern::strTrack::strStep;

cPatternEditor& editor()
{
    return patternEditor;
}

// ---- pages and their columns --------------------------------------------------------------------

enum Page : uint8_t
{
    pageKey,
    pageChords,
    pageEdit,
    pageOrder,
    pageRhythm,
    pageLibrary,
    pagePattern,
    kPages
};

const char* const kPageTitles[kPages] = { " Arp Fill: Key & Timing", " Arp Fill: Chords", " Arp Fill: Edit Chord",
                                          " Arp Fill: Note Order",   " Arp Fill: Rhythm", " Arp Fill: Library",
                                          " Arp Fill: Pattern" };
constexpr char kStepFxTitle[] = " Arp Fill: Rhythm, step FX";

enum Item : uint8_t
{
    itNone,
    itRoot,
    itScale,
    itChords,
    itOctaves,
    itOrder,
    itTime,
    itGate,
    itVelocity,
    itRhythm,
    itChord,
    itDegree,
    itType,
    itInversion,
    itNotes,
    itSteps,
    itOrderChord, // Note Order's: All, or one chord
    itChordOrder,
    itStart,
    itEditChord,  // Edit Chord's: All, or one chord (1.2)
    itSeed,       // Note Order on All, while Random is used
    itRepeat,     // Note Order on All
    itAdd,
    itDelete,
    itLength,
    itStep,
    itLevel,
    itInstr,
    itFx,      // the Rhythm page's step FX view has these two in place of Level and Instrument
    itFxValue,
    itShow,
    itName,
    itLoad,
    itSave,
    itLibDelete,
};

constexpr uint8_t kColumns = 5;
constexpr uint8_t kPads = 48;
constexpr Item kItems[kPages][kColumns] = {
    { itRoot, itScale, itTime, itGate, itVelocity },
    { itChords, itChord, itSteps, itAdd, itDelete },
    { itEditChord, itDegree, itType, itInversion, itNotes },     // itemAt(): what All and one chord show
    { itOrderChord, itChordOrder, itStart, itOctaves, itRepeat }, // itemAt(): what All and one chord show
    { itRhythm, itLength, itStep, itLevel, itInstr }, // itemAt(): FX and Value in the step FX view
    { itShow, itName, itLoad, itSave, itLibDelete },
    { itRoot, itChords, itTime, itGate, itOrder },
};

// A column that's a button, not a setting: pressing it acts at once, and the red frame never goes on it.
bool isButton(Item item)
{
    return item == itAdd || item == itDelete || item == itLoad || item == itSave || item == itLibDelete;
}

// A column the red frame can be on
bool isSetting(Item item)
{
    return item != itNone && !isButton(item);
}

// What a column shows: its label's two lines, and a list or a bar above it.
struct Column
{
    const char* title = "";
    const char* value = "";
    const char* const* rows = nullptr; // a list
    uint16_t count = 0;
    int16_t at = 0;
    int8_t bar = -1;                   // a bar, 0-100
    const char* button = nullptr;      // a button: "", or its label's second line
    bool enabled = true;
    uint8_t width = 1;                 // columns
};

// ---- the layout (gPatternEdit.cpp's popup) ------------------------------------------------------

constexpr int16_t kColumnWidth = 800 / 8;
constexpr int16_t kListY = 58;
constexpr int16_t kListH = 364;
constexpr int16_t kRowH = 136;                       // the chord row (9.2)
constexpr int16_t kLowerY = kListY + kRowH + 4;      // the lists under it
constexpr int16_t kLowerH = kListH - kRowH - 4;
constexpr int16_t kLabelY = 423;
constexpr int16_t kLabelH = 55;

int16_t columnX(uint8_t c)
{
    return kColumnWidth * c + 1;
}

// The frame's places for the page shown: one a column (0-4), as x, y, w, h.
// The UI's state in SDRAM (none of it runs in the interrupt), set before each use
MT_SDRAM(uint16_t) framePlaces[kColumns][4];
MT_SDRAM(const uint16_t*) savedPlaces[12];
uint16_t savedPlacesCount = 0;

// ---- the open state (DTCM, small) ---------------------------------------------------------------

struct Region // in SDRAM, so no default values (modsSdram.h): findRegions() sets each one
{
    uint8_t first;
    uint8_t length;     // 0: the track isn't filled
    uint8_t instrument; // the fill's (6.6)
};

bool opened = false;       // and CE's fillState is 2: update() closes Arp Fill if they ever differ
Pattern* openedOn = nullptr; // the RAM pattern it opened on: the audio interrupt can swap the two (8.2)
uint8_t openedNumber = 0;  // and its number
uint8_t page = pageKey;
uint8_t column = 0;        // the one with the red frame: always a setting
uint8_t pickedColumn = 0;  // the one the user picked, kept past a page where it's a button
uint8_t chordAt = 0;       // the chord the Chords, Edit Chord and Note Order pages are on
bool orderAll = true;      // Note Order's Chord is All: the order and octaves of every chord
bool editAll = false;      // Edit Chord's Chord is All: the voicing of every chord
uint8_t noteAt = 0;        // Edit Chord's note
uint8_t stepAt = 0;        // the Rhythm page's step
bool fxView = false;       // and its step FX view: the columns FX and Value in place of Level and Instrument
bool libraryRhythms = false; // the Library shows the rhythms
uint8_t libraryChord = 0;  // the Library page's picks
uint8_t libraryRhythm = 0;
bool rewritePending = false;
bool redrawPending = false;
bool wroteAny = false;
MT_SDRAM(Region) regions[kAllTracks]; // set by findRegions()
hControl rowControl = -1;

// A list while a button is held, on the Rhythm page: the rhythms for the button under Rhythm, the instruments
// for the one under Instrument or the Instrument key, CE's FX for the one under FX or an FX key. It opens after
// CE's delay for a step popup.
constexpr uint8_t kNotHeld = 255;
constexpr uint8_t kInstrumentKey = 8; // heldBy: 0-7 the screen's buttons
constexpr uint8_t kFxKey = 9;         // FX1 or FX2
constexpr uint8_t kFxColumn = 3;      // the step FX view's columns
constexpr uint8_t kFxValueColumn = 4;
uint8_t heldBy = kNotHeld;
bool heldOpen = false;
bool heldWasOn = false; // the frame was there already: a tap is one value on
uint32_t heldSince = 0;

// ---- SDRAM: the copy, the steps worked out, the lists' rows ----------------------------------------

MT_SDRAM(Pattern) copy;
// Written has default values, which a __NOINIT array can't hold: raw bytes, all set by fill()
MT_SDRAM_ALIGNED(Written, uint8_t) writtenBytes[sizeof(Written) * kMaxSteps];
Written* const written = reinterpret_cast<Written*>(writtenBytes);

// The library's names, read when Arp Fill opens (section 8.4)
constexpr uint8_t kLibraryMax = 64;
MT_SDRAM(char) savedChords[kLibraryMax][kNameSize + 4];
MT_SDRAM(char) savedRhythms[kLibraryMax][kNameSize + 4];
uint8_t savedChordsCount = 0;
uint8_t savedRhythmsCount = 0;
bool listed = false;
int16_t pendingChords = -1; // a saved progression to read: its place in savedChords
int16_t pendingRhythm = -1;
bool loadAsked = false;     // by the Library's Load, which shows nothing else once it's read
bool lentNow = false;       // the card is lent as USB storage: the Library page's buttons are greyed

// Save and Delete (8.4): what's on screen in place of the page, and the card work update() does
enum Dialog : uint8_t
{
    dialogNone,
    dialogName,      // CE's name keyboard
    dialogOverwrite, // "This name already exists."
    dialogDelete,    // "Do you want to delete file:"
};
uint8_t dialog = dialogNone;
bool nameEntered = false; // the keyboard's Save was pressed: update() looks for the name on the card
bool dialogChords = true; // the progression's or the rhythm's
enum Job : uint8_t
{
    jobNone,
    jobSave,
    jobDelete,
};
uint8_t job = jobNone;
bool jobChords = true;
MT_SDRAM(char) jobName[kNameSize];
// What a save writes, taken when it's asked for: the card may be busy for a while, and the settings may
// be edited, or another project's, by the time it's free
constexpr size_t kJobDataSize = kRhythmFileSize > kChordsFileSize ? kRhythmFileSize : kChordsFileSize;
MT_SDRAM(uint8_t) jobData[kJobDataSize];
uint8_t jobDataSize = 0;

// List rows (pointers into flash, CE's tables or the texts below)
MT_SDRAM(const char*) chordsRows[1 + kProgressions + kLibraryMax];
MT_SDRAM(const char*) rhythmRows[1 + kRhythms + kLibraryMax];
MT_SDRAM(const char*) timeRows[kTimes];
MT_SDRAM(const char*) typeRows[kTypeRows];
MT_SDRAM(const char*) noteRows[kMaxNotes];
MT_SDRAM(const char*) instrumentRows[1 + kTotalInstrumentsCount]; // Default, then CE's Instrument popup's order
MT_SDRAM(const char*) chordNumberRows[1 + kMaxChords]; // All, then the chords
MT_SDRAM(const char*) degreeRows[12];
MT_SDRAM(char) degreeTexts[12][16];
MT_SDRAM(const char*) stepsRows[kMaxSteps];
MT_SDRAM(char) stepsTexts[kMaxSteps][4];
MT_SDRAM(const char*) startRows[kMaxCycle];
MT_SDRAM(char) startTexts[kMaxCycle][12];
MT_SDRAM(const char*) libraryChordRows[kLibraryMax];
MT_SDRAM(const char*) libraryRhythmRows[kLibraryMax];

const char* const kOctaveRows[4] = { "1", "2", "3", "4" };
const char* const kShowRows[2] = { "Chords", "Rhythms" };
// Edit Chord's Voicing list: the inversions, then the voicings that move a chord by octaves (1.2)
const char* const kVoicingRows[6] = { "Root", "1st", "2nd", "3rd", "Near root", "Smooth" };
MT_SDRAM(const char*) voicingRows[6]; // one chord's: the inversions it has notes for, then the voicings
MT_SDRAM(const char*) chordOrderRows[1 + kOrders]; // "Same", then the Order list's rows (orderAt)
MT_SDRAM(const char*) seedRows[kMaxSeed];
MT_SDRAM(char) seedTexts[kMaxSeed][4];
const char* const kNumbers[1 + kMaxChords] = { "All", "1", "2", "3", "4", "5", "6", "7", "8" };

MT_SDRAM(char) valueTexts[kColumns][24];

// Fill's five lists, in the order the page's columns take them. strList has default values, so an
// array of it would get a static constructor, which writes SDRAM before main has set SDRAM up and
// hangs the unit at boot: raw bytes instead, zeroed in createControl() (test_static_init.py).
MT_SDRAM_ALIGNED(strList, uint8_t) listsBytes[sizeof(strList) * 5];
strList* const lists = reinterpret_cast<strList*>(listsBytes);
MT_SDRAM_ALIGNED(strList, uint8_t) heldListBytes[sizeof(strList)]; // as lists
strList* const heldList = reinterpret_cast<strList*>(heldListBytes);

// ---- small helpers ------------------------------------------------------------------------------

uint8_t metronomeBar()
{
    const int b = sequencer.getMetronomeNumerator() * sequencer.getMetronomeDenominator();
    return static_cast<uint8_t>(b < 1 ? 1 : (b > 255 ? 255 : b));
}

uint8_t bar()
{
    return barSteps(settings, metronomeBar());
}

uint8_t scaleDegrees()
{
    uint8_t steps[12];
    return scaleSteps(scaleDef[settings.scale <= MAX_SCALE ? settings.scale : 0], steps);
}

uint8_t chordNotes(const Chord& c)
{
    int16_t tones[kMaxNotes];
    return chordTones(settings.root, settings.scale, c, tones);
}

// Chord i's notes as it plays them (Near root and Smooth applied)
uint8_t voicedNotes(uint8_t i, int16_t* tones)
{
    return voicedTones(settings, i, tones);
}

// Edit Chord's note, where its chord has that many
uint8_t noteIndex()
{
    int16_t tones[kMaxNotes];
    const uint8_t n = voicedNotes(chordAt, tones);
    return noteAt < n ? noteAt : static_cast<uint8_t>(n - 1);
}

uint32_t nowMs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->millis();
}

// Chord i's cycle, for Start (Note Order)
uint8_t chordCycle(uint8_t i, int8_t* out)
{
    int16_t tones[kMaxNotes];
    const uint8_t n = voicedNotes(i, tones);
    const Chord& c = settings.chord[i];
    const uint8_t order = c.order ? static_cast<uint8_t>(c.order - 1) : settings.order;
    return cycle(tones, n, settings.octaves, order, out);
}

// A chord's order on its Order list's row: 0 Same, else 1 + the All list's row
uint8_t chordOrderRow(const Chord& c)
{
    return c.order == 0 || c.order > kOrders ? 0 : static_cast<uint8_t>(1 + orderRow(static_cast<uint8_t>(c.order - 1)));
}

// Whether Random is used, on All or by a chord: Note Order shows Seed then
bool randomUsed()
{
    if (settings.order == orderRandom)
    {
        return true;
    }
    for (uint8_t i = 0; i < settings.chordCount && i < kMaxChords; i++)
    {
        if (settings.chord[i].order == 1 + orderRandom)
        {
            return true;
        }
    }
    return false;
}

// What a chord's Degree list goes up to: the scale's notes, or the chord's own degree from a longer scale
uint8_t degreesFor(const Chord& c)
{
    const uint8_t n = scaleDegrees();
    return c.degree > n && c.degree <= 12 ? c.degree : n;
}

// One chord's Voicing list: Root up to the inversions it has notes for (as chordTones() takes them: another Type
// can leave a chord with fewer notes than it was set on), then Near root and Smooth, which a chord of the user's
// own notes doesn't have. Rows and the inversion they stand for.
uint8_t inversionRows(const Chord& c)
{
    const uint8_t notes = chordNotes(c);
    return static_cast<uint8_t>(notes < 4 ? notes : 4);
}

uint8_t voicingCount(const Chord& c)
{
    return static_cast<uint8_t>(inversionRows(c) + (c.type == kOwnType ? 0 : 2));
}

uint8_t voicingRow(const Chord& c)
{
    const uint8_t base = inversionRows(c);
    if (c.inversion >= kNearRoot && c.type != kOwnType)
    {
        return static_cast<uint8_t>(base + c.inversion - kNearRoot);
    }
    const uint8_t inv = c.inversion >= kNearRoot ? 0 : c.inversion;
    return inv < base ? inv : static_cast<uint8_t>(base - 1);
}

uint8_t voicingAt(const Chord& c, uint8_t row)
{
    const uint8_t base = inversionRows(c);
    return row < base ? row : static_cast<uint8_t>(kNearRoot + row - base);
}

// Edit Chord on All: the whole list, whatever each chord has (a chord without a 3rd inversion plays its last)
uint8_t allVoicingRow()
{
    const uint8_t v = settings.inversionAll;
    return v >= kNearRoot ? static_cast<uint8_t>(4 + v - kNearRoot) : (v < 4 ? v : 0);
}

uint8_t allVoicingAt(uint8_t row)
{
    return row < 4 ? row : static_cast<uint8_t>(kNearRoot + row - 4);
}

uint8_t startOf(const Chord& c, uint8_t length)
{
    return length ? static_cast<uint8_t>(c.start % length) : 0;
}

const char* noteText(int16_t note)
{
    return note >= 0 && note <= 127 ? &mtNotes[note][0] : "---";
}

int clampTo(int v, int lo, int hi)
{
    return v < lo ? lo : (v > hi ? hi : v);
}

// A column's item now: Note Order's change with its Chord
Item itemAt(uint8_t c)
{
    const Item item = kItems[page][c];
    if (page == pageOrder)
    {
        switch (item)
        {
            case itChordOrder: return orderAll ? itOrder : item;
            case itStart: return orderAll ? (randomUsed() ? itSeed : itNone) : item;
            case itOctaves:
            case itRepeat: return orderAll ? item : itNone;
            default: break;
        }
    }
    if (page == pageEdit && editAll)
    {
        return item == itEditChord || item == itInversion ? item : itNone;
    }
    if (page == pageRhythm && fxView)
    {
        return item == itLevel ? itFx : item == itInstr ? itFxValue : item;
    }
    return item;
}

// CE's Fx list: None, then its FX in CE's order, without the hidden one (Break pattern), as showFxesPopup has it
constexpr uint8_t kFxRows = FX_COUNT - FX_COUNT_HIDDEN_FXes;

uint8_t fxRow(uint8_t type)
{
    return interfaceGlobals.fxIdToName(type);
}

// The value as the pattern shows it, up to 3 characters; aligned as there, or for a column's label
void fxValueText(char* out, uint8_t type, uint8_t value, bool aligned)
{
    sequencer.makeFxValLabelWithAlgin(out, 4, type, value,
                                      aligned ? Sequencer::fxValLabelAlign_right : Sequencer::fxValLabelAlign_center);
}

// An instrument's row in the list, which is in the Instrument popup's order (listInstruments: the synths, the
// samples, MIDI), and back. Both 0 for Default, else 1 + the instrument.
uint8_t instrumentRow(uint8_t instrument)
{
    if (instrument == 0 || instrument > kTotalInstrumentsCount)
    {
        return 0;
    }
    const uint8_t i = instrument - 1;
    return static_cast<uint8_t>(
      1 + (i >= SYNTH_INSTRUMENTS_START_IDX ? i - SYNTH_INSTRUMENTS_START_IDX : i + kSynthInstrumentsCount));
}

uint8_t instrumentAt(uint8_t row)
{
    if (row == 0)
    {
        return 0;
    }
    const uint8_t i = row - 1;
    return static_cast<uint8_t>(
      1 + (i < kSynthInstrumentsCount ? i + SYNTH_INSTRUMENTS_START_IDX : i - kSynthInstrumentsCount));
}

// The user's pick, which every later page opens on
void pickColumn(uint8_t c)
{
    column = c;
    pickedColumn = c;
}

// After a page change: the frame goes to the column the user picked or, where that's a button or empty, left
// to the setting beside it. A page's first column is always a setting.
void placeFrame()
{
    column = pickedColumn;
    while (column > 0 && !isSetting(itemAt(column)))
    {
        column--;
    }
}

// A value's text in its column's own buffer, cut to the label's width: CE's label cuts its first line
// only (controlStyleLimitTextWidth), and a saved name or an instrument's is wider than a column.
const char* fitValue(uint8_t c, const char* value)
{
    constexpr uint32_t kSecondLine = controlStyleFont2; // as showPage() sets it
    const strFont* font = &fonts[((kSecondLine >> 8) & 15) - 1];
    size_t n = getMaxTextLengthThatFitSpecificWidth(font, value, kColumnWidth - 6);
    if (n > sizeof(valueTexts[c]) - 1)
    {
        n = sizeof(valueTexts[c]) - 1;
    }
    memmove(valueTexts[c], value, n); // value can be this buffer
    valueTexts[c][n] = 0;
    return valueTexts[c];
}

// ---- the region and the writing -----------------------------------------------------------------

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

bool hasNote(const Step& s)
{
    return s.note >= 0;
}

uint8_t fillInstrument(uint8_t track, const Region& r, uint8_t patternLength)
{
    const Pattern::strTrack& t = copy.track[track];
    for (uint8_t i = 0; i < r.length; i++)
    {
        if (hasNote(t.step[r.first + i]))
        {
            return t.step[r.first + i].instrument;
        }
    }
    for (uint8_t i = 0; i < patternLength; i++)
    {
        if (hasNote(t.step[i]))
        {
            return t.step[i].instrument;
        }
    }
    return sequencer.changeInstrumentInSpecificOrder(mtProject.values.lastUsedInstrument, 0, !isSampleTrack(track));
}

// Each track's region (6.1), from the selection or the cursor's track. False if none.
bool findRegions()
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
    bool any = false;
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        regions[t] = Region{ 0, 0, 0 };
        if (t < firstTrack || t > lastTrack || firstStep < 0)
        {
            continue;
        }
        const int last = lastStep < trackLength(t, patternLength) - 1 ? lastStep : trackLength(t, patternLength) - 1;
        if (last < firstStep)
        {
            continue;
        }
        Region& r = regions[t];
        r.first = static_cast<uint8_t>(firstStep);
        const int length = last - firstStep + 1;
        r.length = static_cast<uint8_t>(length > kMaxSteps ? kMaxSteps : length);
        r.instrument = fillInstrument(t, r, patternLength);
        any = true;
    }
    return any;
}

bool removedFx(uint8_t type)
{
    return type == sequencer.fx.FX_TYPE_GATE_LENGTH || type == sequencer.fx.FX_TYPE_MICROMOVE ||
           type == sequencer.fx.FX_TYPE_VOLUME;
}

// One step from the copy and what Arp Fill writes there (6.6). A step it writes a note, an OFF or a rhythm
// step's FX on is replaced whole, both FX included: the gate in FX 1, the rhythm step's FX in FX 2 (CE stores
// FX 1 as fx[1] and FX 2 as fx[0]: cPatternEditor::cancelPopups, refreshPattern). A step it leaves empty keeps
// its FX but q, m and V. An FX with no note has an instrument too: CE sends a CC or a macro to the step's own
// (play_microStep). The fields go in the order instrument, m, V, FX, note, so the interrupt never plays a new
// note on an old instrument.
void writeStep(Step& to, const Step& from, const Written& w, uint8_t track, uint8_t fillInstr)
{
    Step out = from;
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
    if (w.note >= 0 || w.fx != kFxNone)
    {
        uint8_t instr = fillInstr;
        if (w.instrument >= 0 && w.instrument < kTotalInstrumentsCount &&
            !(!isSampleTrack(track) && isSampleInstrument(w.instrument)))
        {
            instr = static_cast<uint8_t>(w.instrument);
        }
        out.instrument = instr;
    }
    if (w.note >= 0)
    {
        out.note = w.note;
        out.micromove = w.micromove;
        out.volume = w.volume;
        out.fx[1].type = w.gate >= 0 ? sequencer.fx.FX_TYPE_GATE_LENGTH : 0;
        out.fx[1].value = w.gate >= 0 ? static_cast<uint8_t>(w.gate) : 0;
        out.fx[0].type = w.fx;
        out.fx[0].value = w.fxValue;
    }
    else if (w.note == kNoteOff)
    {
        out.note = Sequencer::STEP_NOTE_OFF_DEFAULT;
        out.micromove = w.micromove;
    }
    if (w.note == kNoteOff || (w.note == kNoteEmpty && w.fx != kFxNone))
    {
        out.fx[0].type = w.fx;
        out.fx[0].value = w.fxValue;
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

// False once the sequencer has moved on to another pattern by itself: song mode, or a queued pattern,
// whose file was already loaded when Arp Fill opened, so beforePatternLoad() had nothing to catch.
bool onItsPattern()
{
    return sequencer.getPatternToUI() == openedOn && mtProject.values.actualPattern == openedNumber;
}

// Both write to the pattern Arp Fill opened on, wherever it is now. After a swap that's the RAM pattern
// the next load fills, so neither can reach another pattern's steps.
void writeArp()
{
    Pattern* pattern = openedOn;
    const uint8_t b = bar();
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        const Region& r = regions[t];
        if (r.length == 0)
        {
            continue;
        }
        fill(settings, r.length, b, written);
        for (uint8_t i = 0; i < r.length; i++)
        {
            writeStep(pattern->track[t].step[r.first + i], copy.track[t].step[r.first + i], written[i], t,
                      r.instrument);
        }
    }
    wroteAny = true;
}

void restoreCopy()
{
    Pattern* pattern = openedOn;
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        const Region& r = regions[t];
        if (r.length != 0)
        {
            memcpy(&pattern->track[t].step[r.first], &copy.track[t].step[r.first], r.length * sizeof(Step));
        }
    }
}

// ---- the library: names on the card ------------------------------------------------------------

constexpr char kChordsDir[] = "/Mods/Arp Fill/Chords";
constexpr char kRhythmsDir[] = "/Mods/Arp Fill/Rhythms";

bool cardFree(bool lent)
{
    return !lent && newFileManager.getStatus() == fmIdle && cardFreeOfPatternLoad();
}

uint8_t listNames(const char* dir, const char* suffix, char (*names)[kNameSize + 4])
{
    const size_t n = arpfillFiles().list(dir, suffix, &names[0][0], kLibraryMax, kNameSize + 4);
    uint8_t kept = 0;
    for (size_t i = 0; i < n; i++)
    {
        char* name = names[i];
        const size_t length = strlen(name);
        if (length > 4)
        {
            name[length - 4] = 0; // the suffix
        }
        if (validName(name))
        {
            if (kept != i)
            {
                memcpy(names[kept], name, kNameSize);
            }
            kept++;
        }
    }
    return kept;
}

void buildPickRows()
{
    chordsRows[0] = progressionName(kCustom);
    for (uint8_t i = 1; i <= kProgressions; i++)
    {
        chordsRows[i] = progressionName(i);
    }
    for (uint8_t i = 0; i < savedChordsCount; i++)
    {
        chordsRows[1 + kProgressions + i] = savedChords[i];
        libraryChordRows[i] = savedChords[i];
    }
    rhythmRows[0] = rhythmName(kCustom);
    for (uint8_t i = 1; i <= kRhythms; i++)
    {
        rhythmRows[i] = rhythmName(i);
    }
    for (uint8_t i = 0; i < savedRhythmsCount; i++)
    {
        rhythmRows[1 + kRhythms + i] = savedRhythms[i];
        libraryRhythmRows[i] = savedRhythms[i];
    }
}

void libraryPath(char* out, size_t size, bool chords, const char* name, const char* suffix)
{
    snprintf(out, size, "%s/%s%s", chords ? kChordsDir : kRhythmsDir, name, suffix);
}

// What a Save cut short (a power cut) leaves: <name>.bak with no <name>.afc is the old file, put
// back; a .bak beside its file and any .tmp are removed. names is scratch for the listing.
void tidyLibrary(bool chords, char (*names)[kNameSize + 4])
{
    FileIo& io = arpfillFiles();
    const char* dir = chords ? kChordsDir : kRhythmsDir;
    char from[64];
    char to[64];
    size_t n = io.list(dir, ".bak", &names[0][0], kLibraryMax, kNameSize + 4);
    for (size_t i = 0; i < n; i++)
    {
        names[i][strlen(names[i]) - 4] = 0;
        libraryPath(from, sizeof(from), chords, names[i], ".bak");
        libraryPath(to, sizeof(to), chords, names[i], chords ? ".afc" : ".afr");
        if (!io.exists(to))
        {
            io.rename(from, to);
        }
        else
        {
            io.remove(from);
        }
    }
    n = io.list(dir, ".tmp", &names[0][0], kLibraryMax, kNameSize + 4);
    for (size_t i = 0; i < n; i++)
    {
        snprintf(from, sizeof(from), "%s/%s", dir, names[i]);
        io.remove(from);
    }
}

// The lists' rows after the names changed, with the Library's picks still in them
void showSaved()
{
    buildPickRows();
    libraryChord = static_cast<uint8_t>(clampTo(libraryChord, 0, savedChordsCount ? savedChordsCount - 1 : 0));
    libraryRhythm = static_cast<uint8_t>(clampTo(libraryRhythm, 0, savedRhythmsCount ? savedRhythmsCount - 1 : 0));
}

void readLibrary()
{
    tidyLibrary(true, savedChords);
    savedChordsCount = listNames(kChordsDir, ".afc", savedChords);
    tidyLibrary(false, savedRhythms);
    savedRhythmsCount = listNames(kRhythmsDir, ".afr", savedRhythms);
    listed = true;
    pendingChords = -1; // a pick waiting for the card was a place in the list before
    pendingRhythm = -1;
    showSaved();
}

// A file that can't be read (damaged, or gone) leaves the list until the card is read again. Left in, it
// would hold the jog: every step on from the one before it would pick it again.
void dropSaved(bool chords, uint8_t index)
{
    char(*names)[kNameSize + 4] = chords ? savedChords : savedRhythms;
    uint8_t& count = chords ? savedChordsCount : savedRhythmsCount;
    if (index >= count)
    {
        return;
    }
    memmove(names[index], names[index + 1], static_cast<size_t>(count - index - 1) * sizeof(names[0]));
    count--;
    showSaved();
}

// A saved item's file into settings; false if it can't be read.
bool readSaved(bool chords, uint8_t index)
{
    char path[64];
    snprintf(path, sizeof(path), "%s/%s%s", chords ? kChordsDir : kRhythmsDir,
             chords ? savedChords[index] : savedRhythms[index], chords ? ".afc" : ".afr");
    uint8_t data[kRhythmFileSize > kChordsFileSize ? kRhythmFileSize : kChordsFileSize];
    const size_t n = arpfillFiles().read(path, data, sizeof(data));
    Settings s = settings;
    if (chords ? !decodeChords(data, n, s) : !decodeRhythm(data, n, s))
    {
        return false;
    }
    if (chords)
    {
        s.chords = kSavedProgression;
        snprintf(s.chordsName, kNameSize, "%s", savedChords[index]);
    }
    else
    {
        s.rhythm = kSavedRhythm;
        snprintf(s.rhythmName, kNameSize, "%s", savedRhythms[index]);
    }
    clamp(s);
    settings = s;
    return true;
}

// Save: <name>.tmp is written whole, then takes the name. A file there already becomes <name>.bak
// first and goes last, so a power cut leaves the old file or the new one (tidyLibrary).
size_t encodeSettings(bool chords, uint8_t* data)
{
    return chords ? encodeChords(settings, data) : encodeRhythm(settings, data);
}

bool saveFile(bool chords, const char* name)
{
    FileIo& io = arpfillFiles();
    io.makeDir("/Mods");
    io.makeDir("/Mods/Arp Fill");
    io.makeDir(chords ? kChordsDir : kRhythmsDir);
    char tmp[64];
    char file[64];
    char bak[64];
    libraryPath(tmp, sizeof(tmp), chords, name, ".tmp");
    libraryPath(file, sizeof(file), chords, name, chords ? ".afc" : ".afr");
    libraryPath(bak, sizeof(bak), chords, name, ".bak");
    if (!io.write(tmp, jobData, jobDataSize))
    {
        io.remove(tmp);
        return false;
    }
    const bool replacing = io.exists(file);
    if (replacing)
    {
        io.remove(bak);
        if (!io.rename(file, bak))
        {
            io.remove(tmp);
            return false;
        }
    }
    if (!io.rename(tmp, file))
    {
        if (replacing)
        {
            io.rename(bak, file);
        }
        io.remove(tmp);
        return false;
    }
    if (replacing)
    {
        io.remove(bak);
    }
    return true;
}

int savedIndex(bool chords)
{
    const char* name = chords ? settings.chordsName : settings.rhythmName;
    const uint8_t count = chords ? savedChordsCount : savedRhythmsCount;
    for (uint8_t i = 0; i < count; i++)
    {
        if (strcmp(chords ? savedChords[i] : savedRhythms[i], name) == 0)
        {
            return i;
        }
    }
    return -1;
}

// ---- what a column shows, and its edits ---------------------------------------------------------

void buildTextRows()
{
    for (uint8_t i = 0; i < kTimes; i++)
    {
        timeRows[i] = timeName(i, timeNames != 0);
    }
    for (uint8_t i = 0; i < kTypeRows; i++)
    {
        typeRows[i] = typeName(typeAt(i));
    }
    instrumentRows[0] = "Default";
    mtPopups.listInstruments(stepPopupInstr); // CE's names, as its Instrument popup has them
    for (uint8_t i = 0; i < kTotalInstrumentsCount; i++)
    {
        instrumentRows[1 + i] = interfaceGlobals.ptrIntrumentsNames[i];
    }
    chordOrderRows[0] = "Same";
    for (uint8_t row = 0; row < kOrders; row++)
    {
        chordOrderRows[1 + row] = orderName(static_cast<uint8_t>(1 + orderAt(row))); // a chord's order: 1 + Order
    }
    for (uint16_t i = 0; i < kMaxSeed; i++)
    {
        snprintf(seedTexts[i], sizeof(seedTexts[i]), "%d", i + 1);
        seedRows[i] = seedTexts[i];
    }
    for (uint8_t i = 0; i <= kMaxChords; i++)
    {
        chordNumberRows[i] = kNumbers[i];
    }
    for (uint8_t i = 0; i < kMaxSteps; i++)
    {
        snprintf(stepsTexts[i], sizeof(stepsTexts[i]), "%d", i + 1);
        stepsRows[i] = stepsTexts[i];
    }
}

int16_t chordsAt()
{
    if (settings.chords == kSavedProgression)
    {
        const int i = savedIndex(true);
        return static_cast<int16_t>(i >= 0 ? 1 + kProgressions + i : kCustom);
    }
    return settings.chords;
}

int16_t rhythmAt()
{
    if (settings.rhythm == kSavedRhythm)
    {
        const int i = savedIndex(false);
        return static_cast<int16_t>(i >= 0 ? 1 + kRhythms + i : kCustom);
    }
    return settings.rhythm;
}

const char* chordsText()
{
    return settings.chords == kSavedProgression ? settings.chordsName : progressionName(settings.chords);
}

const char* rhythmText()
{
    return settings.rhythm == kSavedRhythm ? settings.rhythmName : rhythmName(settings.rhythm);
}

uint8_t levelIndex(uint8_t level)
{
    return level == kRest ? 0 : (level == kTie ? 11 : static_cast<uint8_t>(level / 10));
}

uint8_t levelFrom(int index)
{
    return index <= 0 ? kRest : (index >= 11 ? kTie : static_cast<uint8_t>(index * 10));
}

void describe(Item item, uint8_t c, Column& col)
{
    char* text = valueTexts[c];
    text[0] = 0;
    col.value = text;
    Chord& chord = settings.chord[chordAt];
    switch (item)
    {
        case itNone: break;
        case itRoot:
            col.title = "Root";
            col.value = noteText(settings.root);
            col.bar = static_cast<int8_t>(settings.root * 100 / 127);
            break;
        case itScale:
            col.title = "Scale";
            col.value = scaleNames[settings.scale];
            col.rows = scaleNames;
            col.count = MAX_SCALE + 1;
            col.at = settings.scale;
            break;
        case itChords:
            col.title = "Progression";
            col.value = chordsText();
            col.rows = chordsRows;
            col.count = static_cast<uint16_t>(1 + kProgressions + savedChordsCount);
            col.at = chordsAt();
            break;
        case itOctaves:
            col.title = "Octaves";
            col.value = kOctaveRows[settings.octaves - 1];
            col.rows = kOctaveRows;
            col.count = 4;
            col.at = static_cast<int16_t>(settings.octaves - 1);
            break;
        case itOrder:
            col.title = "Order";
            col.value = orderName(static_cast<uint8_t>(1 + settings.order));
            col.rows = &chordOrderRows[1];
            col.count = kOrders;
            col.at = orderRow(settings.order);
            break;
        case itSeed:
        {
            col.title = "Seed";
            const uint16_t seed = settings.seed >= 1 && settings.seed <= kMaxSeed ? settings.seed : 1;
            col.value = seedRows[seed - 1];
            col.rows = seedRows;
            col.count = kMaxSeed;
            col.at = static_cast<int16_t>(seed - 1);
            break;
        }
        case itRepeat:
            col.title = "Repeat";
            col.value = kNumbers[settings.repeat];
            col.rows = &kNumbers[1];
            col.count = kMaxRepeat;
            col.at = static_cast<int16_t>(settings.repeat - 1);
            break;
        case itTime:
            col.title = "Time";
            col.value = timeRows[settings.time];
            col.rows = timeRows;
            col.count = kTimes;
            col.at = settings.time;
            break;
        case itGate:
            col.title = "Gate";
            if (settings.gate == kHold)
            {
                col.value = "Hold";
                col.bar = 100;
            }
            else
            {
                snprintf(text, sizeof(valueTexts[c]), "%d%%", settings.gate);
                col.bar = static_cast<int8_t>(settings.gate);
            }
            break;
        case itVelocity:
            col.title = "Velocity";
            if (settings.velocity == 0)
            {
                col.value = "Inst";
            }
            else
            {
                snprintf(text, sizeof(valueTexts[c]), "%d", settings.velocity);
            }
            col.bar = static_cast<int8_t>(settings.velocity);
            break;
        case itRhythm:
            col.title = "Rhythm";
            col.value = rhythmText();
            col.rows = rhythmRows;
            col.count = static_cast<uint16_t>(1 + kRhythms + savedRhythmsCount);
            col.at = rhythmAt();
            break;
        case itChord:
            col.title = "Chord";
            snprintf(text, sizeof(valueTexts[c]), "%d/%d", chordAt + 1, settings.chordCount);
            col.rows = &chordNumberRows[1];
            col.count = settings.chordCount;
            col.at = chordAt;
            break;
        case itOrderChord:
        case itEditChord:
        {
            const bool all = item == itOrderChord ? orderAll : editAll;
            col.title = "Chord";
            if (all)
            {
                col.value = kNumbers[0];
            }
            else
            {
                snprintf(text, sizeof(valueTexts[c]), "%d/%d", chordAt + 1, settings.chordCount);
            }
            col.rows = chordNumberRows;
            col.count = static_cast<uint16_t>(1 + settings.chordCount);
            col.at = static_cast<int16_t>(all ? 0 : 1 + chordAt);
            break;
        }
        case itDegree:
        {
            col.title = "Degree";
            const uint8_t n = degreesFor(chord);
            for (uint8_t d = 0; d < n; d++)
            {
                Chord triad;
                triad.degree = static_cast<uint8_t>(d + 1);
                char numeral[12];
                degreeName(settings.root, settings.scale, triad, numeral, sizeof(numeral));
                snprintf(degreeTexts[d], sizeof(degreeTexts[d]), "%d %s", d + 1, numeral);
                degreeRows[d] = degreeTexts[d];
            }
            col.value = strchr(degreeTexts[clampTo(chord.degree, 1, n) - 1], ' ') + 1; // the numeral alone
            col.rows = degreeRows;
            col.count = n;
            col.at = static_cast<int16_t>(chord.degree - 1);
            break;
        }
        case itType:
            col.title = "Type";
            col.value = typeName(chord.type);
            col.rows = typeRows;
            col.count = kTypeRows;
            col.at = typeRow(chord.type);
            break;
        case itInversion: // titled Voicing: Near root and Smooth aren't inversions
        {
            col.title = "Voicing";
            if (page == pageEdit && editAll)
            {
                col.rows = kVoicingRows;
                col.count = 6;
                col.at = allVoicingRow();
                col.value = kVoicingRows[col.at];
                break;
            }
            const uint8_t base = inversionRows(chord);
            const uint8_t count = voicingCount(chord);
            for (uint8_t i = 0; i < count; i++)
            {
                voicingRows[i] = kVoicingRows[i < base ? i : 4 + i - base];
            }
            col.rows = voicingRows;
            col.count = count;
            col.at = voicingRow(chord);
            col.value = voicingRows[col.at];
            break;
        }
        case itNotes:
        {
            col.title = "Notes";
            int16_t tones[kMaxNotes];
            col.count = voicedNotes(chordAt, tones);
            for (uint8_t i = 0; i < col.count; i++)
            {
                noteRows[i] = noteText(tones[i]);
            }
            col.rows = noteRows;
            col.at = noteIndex();
            col.value = noteRows[col.at];
            break;
        }
        case itSteps:
            col.title = "Steps";
            snprintf(text, sizeof(valueTexts[c]), "%d", chord.steps);
            col.rows = stepsRows;
            col.count = kMaxSteps;
            col.at = static_cast<int16_t>(chord.steps - 1);
            break;
        case itChordOrder:
            col.title = "Order";
            col.at = chordOrderRow(chord);
            col.value = chordOrderRows[col.at];
            col.rows = chordOrderRows;
            col.count = 1 + kOrders;
            break;
        case itStart:
        {
            col.title = "Start";
            int8_t notes[kMaxCycle];
            const uint8_t n = chordCycle(chordAt, notes);
            for (uint8_t i = 0; i < n; i++)
            {
                snprintf(startTexts[i], sizeof(startTexts[i]), "%d %s", i + 1, noteText(notes[i]));
                startRows[i] = startTexts[i];
            }
            col.value = n ? noteText(notes[startOf(chord, n)]) : "";
            col.rows = startRows;
            col.count = n;
            col.at = startOf(chord, n);
            break;
        }
        case itAdd:
            col.title = "Add";
            col.button = "Chord";
            col.enabled = settings.chordCount < kMaxChords;
            break;
        case itDelete:
            col.title = "Delete";
            col.button = "Chord";
            col.enabled = settings.chordCount > 1;
            break;
        case itLength:
            col.title = "Length";
            snprintf(text, sizeof(valueTexts[c]), "%d", settings.rhythmLength);
            break;
        case itStep:
            col.title = "Step";
            snprintf(text, sizeof(valueTexts[c]), "%d", stepAt + 1);
            break;
        case itLevel:
        {
            col.title = "Level";
            const uint8_t level = settings.level[stepAt];
            if (level == kRest)
            {
                col.value = "Rest";
            }
            else if (level == kTie)
            {
                col.value = "Tie";
            }
            else
            {
                snprintf(text, sizeof(valueTexts[c]), "%d%%", level);
            }
            break;
        }
        case itInstr:
        {
            col.title = "Instrument";
            const int idx = settings.instrument[stepAt] - 1;
            if (idx >= MIDI_INSTRUMENTS_START_IDX && idx < SYNTH_INSTRUMENTS_START_IDX)
            {
                snprintf(text, sizeof(valueTexts[c]), "MIDI %d", idx - MIDI_INSTRUMENTS_START_IDX + 1);
            }
            else
            {
                col.value = instrumentRows[instrumentRow(settings.instrument[stepAt])];
            }
            break;
        }
        case itFx:
            col.title = "FX";
            col.value = interfaceGlobals.ptrAllFxNamesShort[1 + fxRow(settings.fx[stepAt])]; // after its Random Fx
            break;
        case itFxValue:
            col.title = "Value";
            if (settings.fx[stepAt] == kFxNone)
            {
                col.value = "--";
            }
            else
            {
                fxValueText(text, settings.fx[stepAt], settings.fxValue[stepAt], false);
            }
            break;
        case itShow:
            col.title = "Show";
            col.value = kShowRows[libraryRhythms ? 1 : 0];
            col.rows = kShowRows;
            col.count = 2;
            col.at = libraryRhythms ? 1 : 0;
            break;
        case itName:
            col.title = "Name"; // the list above has the whole name: no second line
            col.rows = libraryRhythms ? libraryRhythmRows : libraryChordRows;
            col.count = libraryRhythms ? savedRhythmsCount : savedChordsCount;
            col.at = libraryRhythms ? libraryRhythm : libraryChord;
            col.width = 4;
            break;
        case itLoad:
        case itLibDelete:
            col.title = item == itLoad ? "Load" : "Delete";
            col.button = "";
            col.enabled = listed && !lentNow && job == jobNone && // one job at a time: it has the only jobName
                          (libraryRhythms ? savedRhythmsCount : savedChordsCount) > 0;
            break;
        case itSave:
            col.title = "Save";
            col.button = "";
            col.enabled = listed && !lentNow && job == jobNone;
            break;
    }
}

// A pick in the Chords or Rhythm list: index into its rows.
void pick(bool chords, int index)
{
    const int ready = chords ? kProgressions : kRhythms;
    if (index <= 0)
    {
        if (chords)
        {
            settings.chords = kCustom;
        }
        else
        {
            settings.rhythm = kCustom;
        }
        return;
    }
    if (index <= ready)
    {
        if (chords)
        {
            loadProgression(settings, static_cast<uint8_t>(index), bar());
            settings.chords = static_cast<uint8_t>(index);
            chordAt = 0;
            orderAll = true;
            editAll = false;
            noteAt = 0;
        }
        else
        {
            loadRhythm(settings, static_cast<uint8_t>(index));
            settings.rhythm = static_cast<uint8_t>(index);
            stepAt = 0;
        }
        return;
    }
    // a saved one: read in update(), when the card is free
    if (chords)
    {
        pendingChords = static_cast<int16_t>(index - 1 - ready);
    }
    else
    {
        pendingRhythm = static_cast<int16_t>(index - 1 - ready);
    }
}

bool editsChords(Item item)
{
    return item == itDegree || item == itType || item == itInversion || item == itSteps || item == itChordOrder ||
           item == itStart || item == itAdd || item == itDelete;
}

bool editsRhythm(Item item)
{
    return item == itLength || item == itLevel || item == itInstr || item == itFx || item == itFxValue;
}

// The jog or Up/Down on a column. True if the arp changes.
bool change(Item item, int16_t delta)
{
    const Settings before = settings;
    Chord& chord = settings.chord[chordAt];
    switch (item)
    {
        case itRoot: settings.root = static_cast<uint8_t>(clampTo(settings.root + delta, 0, 127)); break;
        case itScale:
            settings.scale = static_cast<uint8_t>(clampTo(settings.scale + delta, 0, MAX_SCALE));
            clamp(settings);
            break;
        case itChords:
        {
            const int count = 1 + kProgressions + savedChordsCount;
            const int to = clampTo(chordsAt() + delta, 0, count - 1);
            if (to == chordsAt())
            {
                return false;
            }
            pick(true, to);
            break;
        }
        case itOctaves: settings.octaves = static_cast<uint8_t>(clampTo(settings.octaves + delta, 1, 4)); break;
        case itOrder:
            settings.order = orderAt(static_cast<uint8_t>(clampTo(orderRow(settings.order) + delta, 0, kOrders - 1)));
            break;
        case itSeed:
        {
            const int seed = settings.seed >= 1 && settings.seed <= kMaxSeed ? settings.seed : 1;
            settings.seed = static_cast<uint16_t>(clampTo(seed + delta, 1, kMaxSeed));
            break;
        }
        case itRepeat:
            settings.repeat = static_cast<uint8_t>(clampTo(settings.repeat + delta, 1, kMaxRepeat));
            break;
        case itTime:
        {
            int t = settings.time;
            const int step = delta > 0 ? 1 : -1;
            for (int n = delta > 0 ? delta : -delta; n > 0; n--)
            {
                int next = t + step;
                while (next >= 0 && next < kTimes && !timeAvailable(static_cast<uint8_t>(next), bar()))
                {
                    next += step;
                }
                if (next < 0 || next >= kTimes)
                {
                    break;
                }
                t = next;
            }
            if (t == settings.time)
            {
                return false;
            }
            settings.time = static_cast<uint8_t>(t);
            break;
        }
        case itGate:
        {
            int g = settings.gate == kHold ? 105 : settings.gate;
            g = clampTo(g + 5 * delta, 5, 105);
            settings.gate = static_cast<uint8_t>(g == 105 ? kHold : g);
            break;
        }
        case itVelocity:
            settings.velocity = static_cast<uint8_t>(clampTo(settings.velocity + delta, 0, 100));
            break;
        case itRhythm:
        {
            const int count = 1 + kRhythms + savedRhythmsCount;
            const int to = clampTo(rhythmAt() + delta, 0, count - 1);
            if (to == rhythmAt())
            {
                return false;
            }
            pick(false, to);
            break;
        }
        case itChord:
            chordAt = static_cast<uint8_t>(clampTo(chordAt + delta, 0, settings.chordCount - 1));
            noteAt = 0;
            return false;
        case itOrderChord:
        case itEditChord:
        {
            bool& all = item == itOrderChord ? orderAll : editAll;
            const int to = clampTo((all ? 0 : 1 + chordAt) + delta, 0, settings.chordCount);
            all = to == 0;
            if (!all && chordAt != to - 1)
            {
                chordAt = static_cast<uint8_t>(to - 1);
                noteAt = 0;
            }
            return false;
        }
        case itNotes:
        {
            int16_t tones[kMaxNotes];
            noteAt = static_cast<uint8_t>(clampTo(noteIndex() + delta, 0, voicedNotes(chordAt, tones) - 1));
            return false;
        }
        case itDegree:
            chord.degree = static_cast<uint8_t>(clampTo(chord.degree + delta, 1, degreesFor(chord)));
            clamp(settings);
            break;
        case itType:
            setType(settings, chordAt,
                    typeAt(static_cast<uint8_t>(clampTo(typeRow(chord.type) + delta, 0, kTypeRows - 1))));
            clamp(settings);
            break;
        case itInversion:
            if (page == pageEdit && editAll) // every chord: like Root or Scale, the progression keeps its name
            {
                const uint8_t to = allVoicingAt(static_cast<uint8_t>(clampTo(allVoicingRow() + delta, 0, 5)));
                if (to == settings.inversionAll)
                {
                    return false;
                }
                setInversionAll(settings, to);
                return true;
            }
            chord.inversion =
              voicingAt(chord, static_cast<uint8_t>(clampTo(voicingRow(chord) + delta, 0, voicingCount(chord) - 1)));
            break;
        case itSteps: chord.steps = static_cast<uint8_t>(clampTo(chord.steps + delta, 1, kMaxSteps)); break;
        case itChordOrder:
        {
            const uint8_t row = static_cast<uint8_t>(clampTo(chordOrderRow(chord) + delta, 0, kOrders));
            chord.order = row == 0 ? 0 : static_cast<uint8_t>(1 + orderAt(static_cast<uint8_t>(row - 1)));
            chord.start = 0; // a new order starts at its first note (5.3)
            break;
        }
        case itStart:
        {
            int8_t notes[kMaxCycle];
            const uint8_t n = chordCycle(chordAt, notes);
            chord.start = static_cast<uint8_t>(clampTo(startOf(chord, n) + delta, 0, n ? n - 1 : 0));
            break;
        }
        case itLength:
            settings.rhythmLength = static_cast<uint8_t>(clampTo(settings.rhythmLength + delta, 1, kMaxRhythm));
            if (stepAt >= settings.rhythmLength)
            {
                stepAt = static_cast<uint8_t>(settings.rhythmLength - 1);
            }
            break;
        case itStep:
            stepAt = static_cast<uint8_t>(clampTo(stepAt + delta, 0, settings.rhythmLength - 1));
            return false;
        case itLevel:
            settings.level[stepAt] = levelFrom(clampTo(levelIndex(settings.level[stepAt]) + delta, 0, 11));
            break;
        case itInstr:
            settings.instrument[stepAt] = instrumentAt(
              static_cast<uint8_t>(clampTo(instrumentRow(settings.instrument[stepAt]) + delta, 0, kTotalInstrumentsCount)));
            break;
        case itFx:
        {
            const uint8_t type = static_cast<uint8_t>(interfaceGlobals.fxNameToId(
              static_cast<int16_t>(clampTo(fxRow(settings.fx[stepAt]) + delta, 0, kFxRows - 1))));
            if (type != settings.fx[stepAt]) // another FX starts at CE's value for it, as in the pattern
            {
                settings.fx[stepAt] = type;
                settings.fxValue[stepAt] = static_cast<uint8_t>(type == kFxNone ? 0 : sequencer.getFxDefault(type));
            }
            break;
        }
        case itFxValue:
        {
            uint8_t min = 0;
            uint8_t max = 0;
            if (!fxRange(settings.fx[stepAt], min, max))
            {
                return false;
            }
            settings.fxValue[stepAt] = static_cast<uint8_t>(clampTo(settings.fxValue[stepAt] + delta, min, max));
            break;
        }
        case itShow: libraryRhythms = delta > 0; return false;
        case itName:
        {
            uint8_t& at = libraryRhythms ? libraryRhythm : libraryChord;
            const uint8_t count = libraryRhythms ? savedRhythmsCount : savedChordsCount;
            at = static_cast<uint8_t>(clampTo(at + delta, 0, count ? count - 1 : 0));
            return false;
        }
        default: return false;
    }
    if (item == itChords || item == itRhythm)
    {
        return true; // a pick, which a saved one changes only once it's read
    }
    if (memcmp(&before, &settings, sizeof(settings)) == 0)
    {
        return false; // already at the end: not an edit, so the progression or rhythm keeps its name
    }
    if (editsChords(item))
    {
        settings.chords = kCustom;
    }
    if (editsRhythm(item))
    {
        settings.rhythm = kCustom;
    }
    return true;
}

// A pad: the root, a note in or out of the chord, or the value in the pad's place, as CE's Fill takes them
// (changneFillDataByPad): a list's row, or a bar's values spread over the 48 pads. True if the arp changes.
bool changeByPad(uint8_t c, uint8_t padIndex)
{
    if (padIndex >= kPads)
    {
        return false;
    }
    const Item item = itemAt(c);
    Column col;
    describe(item, c, col);
    int at = col.at;
    int to = padIndex;
    int count = col.count; // the rows a pad can be past the end of
    switch (item)
    {
        case itNone: return false;
        case itRoot:
            at = settings.root;
            to = mtPadBoard.getNoteFromPad(static_cast<int8_t>(padIndex));
            count = 128;
            break;
        case itNotes:
        {
            const int16_t note = mtPadBoard.getNoteFromPad(static_cast<int8_t>(padIndex));
            if (!toggleNote(settings, chordAt, note))
            {
                return false;
            }
            int16_t tones[kMaxNotes];
            const uint8_t n = voicedNotes(chordAt, tones);
            for (uint8_t i = 0; i < n; i++)
            {
                if (tones[i] == note) // added: the list goes to it
                {
                    noteAt = i;
                }
            }
            noteAt = noteIndex();
            return true;
        }
        case itGate: // 5% to 100%, then Hold
            at = settings.gate == kHold ? 20 : settings.gate / 5 - 1;
            to = (padIndex * 20 + (kPads - 1) / 2) / (kPads - 1);
            count = 21;
            break;
        case itVelocity:
            at = settings.velocity;
            to = (padIndex * 100 + (kPads - 1) / 2) / (kPads - 1);
            count = 101;
            break;
        case itTime: // its jog steps over the times that aren't available
            if (padIndex < kTimes && timeAvailable(padIndex, bar()) && padIndex != settings.time)
            {
                settings.time = padIndex;
                return true;
            }
            return false;
        case itLength:
            at = settings.rhythmLength - 1;
            count = kMaxRhythm;
            break;
        case itStep:
            at = stepAt;
            count = settings.rhythmLength;
            break;
        case itLevel:
            at = levelIndex(settings.level[stepAt]);
            count = 12;
            break;
        case itInstr:
            at = instrumentRow(settings.instrument[stepAt]);
            count = 1 + kTotalInstrumentsCount;
            break;
        case itFx:
            at = fxRow(settings.fx[stepAt]);
            count = kFxRows;
            break;
        case itFxValue: // as CE's pads on an FX's value: one a pad, or its values spread over the 48 pads
        {
            uint8_t min = 0;
            uint8_t max = 0;
            if (!fxRange(settings.fx[stepAt], min, max) || max == min)
            {
                return false;
            }
            const int range = max - min;
            const int last = range < kPads - 1 ? range : kPads - 1;
            at = settings.fxValue[stepAt] - min;
            to = padIndex >= last ? range : (2 * padIndex * range + last) / (2 * last);
            count = range + 1;
            break;
        }
        default: break;
    }
    return to < count && to != at && change(item, static_cast<int16_t>(to - at));
}

// Whether a setting is at its last value, where the next press goes round to the first.
bool atLast(Item item, uint8_t c)
{
    switch (item)
    {
        case itRoot: return settings.root >= 127;
        case itGate: return settings.gate == kHold;
        case itVelocity: return settings.velocity >= 100;
        case itLength: return settings.rhythmLength >= kMaxRhythm;
        case itStep: return stepAt + 1 >= settings.rhythmLength;
        case itLevel: return settings.level[stepAt] == kTie;
        case itInstr: return instrumentRow(settings.instrument[stepAt]) >= kTotalInstrumentsCount;
        case itFx: return fxRow(settings.fx[stepAt]) + 1 >= kFxRows;
        case itFxValue:
        {
            uint8_t min = 0;
            uint8_t max = 0;
            return !fxRange(settings.fx[stepAt], min, max) || settings.fxValue[stepAt] >= max;
        }
        case itTime:
            for (int t = settings.time + 1; t < kTimes; t++)
            {
                if (timeAvailable(static_cast<uint8_t>(t), bar()))
                {
                    return false;
                }
            }
            return true;
        default: break;
    }
    Column col;
    describe(item, c, col);
    return col.at + 1 >= col.count;
}

// The button of the column that has the frame already: one on, and from the last value to the first,
// as CE's Fill (changeFillDataByActionButton). True if the arp changes.
bool changeByButton(Item item, uint8_t c)
{
    constexpr int16_t kToFirst = -1000; // past every setting's range: change() stops at the first
    return change(item, atLast(item, c) ? kToFirst : static_cast<int16_t>(1));
}

// A button column's press (Add, Delete). True if the arp changes.
bool press(Item item)
{
    switch (item)
    {
        case itAdd:
            if (!addChord(settings, chordAt))
            {
                return false;
            }
            chordAt++;
            break;
        case itDelete:
            if (!deleteChord(settings, chordAt))
            {
                return false;
            }
            if (chordAt >= settings.chordCount)
            {
                chordAt = static_cast<uint8_t>(settings.chordCount - 1);
            }
            break;
        default: return false;
    }
    settings.chords = kCustom;
    return true;
}

// ---- the mod's control: page dots, the chord row, the step row (section 9.2) ---------------------

constexpr uint32_t kGrey08 = 0x080808;
constexpr uint32_t kGrey0A = 0x0A0A0A;
constexpr uint32_t kGrey22 = 0x222222;
constexpr uint32_t kGrey33 = 0x333333;
constexpr uint32_t kGrey57 = 0x575757;
constexpr uint32_t kGrey77 = 0x777777;
constexpr uint32_t kGrey90 = 0x909090;
constexpr uint32_t kWhite = 0xFFFFFF;
constexpr uint32_t kBlack = 0x000000;
constexpr uint32_t kBorderBlue = 0x2F9BFF; // the Pattern page's border, the user's choice

// The display list is counted against the frame's 8,172 bytes (CLAUDE.md), so the rectangles go
// in one RECTS block, between beginRects() and API_END(), with a colour word only where it changes,
// and texts after it, grouped by colour the same way.
uint32_t lastColor = 0xFFFFFFFF;

void color(uint32_t c)
{
    if (c != lastColor)
    {
        API_COLOR(c);
        lastColor = c;
    }
}

void beginRects()
{
    API_LINE_WIDTH(16);
    API_BEGIN(RECTS);
}

void rect(int16_t x, int16_t y, int16_t w, int16_t h, uint32_t c)
{
    color(c);
    API_VERTEX2F(x, y);
    API_VERTEX2F(x + w - 1, y + h - 1);
}

void outline(int16_t x, int16_t y, int16_t w, int16_t h, uint32_t c)
{
    rect(x, y, w, 2, c);
    rect(x, y + h - 2, w, 2, c);
    rect(x, y, 2, h, c);
    rect(x + w - 2, y, 2, h, c);
}

void drawText(int16_t x, int16_t y, uint8_t font, uint16_t options, const char* s, uint32_t c)
{
    color(c);
    API_CMD_TEXT(x, y, fonts[font].handle, options, s);
}

constexpr uint8_t kFont14 = 0;     // 14 Regular
constexpr uint8_t kFont17Bold = 3; // 17 Bold
constexpr uint8_t kFont12 = 4;     // 12 Regular

// The pages with the chord row, and their lists under it
bool lowerLists()
{
    return page == pageChords || page == pageEdit || page == pageOrder;
}

bool showsVisuals()
{
    return page != pageRhythm && page != pagePattern;
}

class cArpFillRow : public cDisplayControl
{
  public:
    explicit cArpFillRow(strControlProperties* properties)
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
        lastColor = 0xFFFFFFFF;
        dots();
        if (showsVisuals())
        {
            covers();
        }
        if (lowerLists())
        {
            chordRow();
            if (page == pageEdit && itemAt(column) == itNotes)
            {
                hints();
            }
        }
        else if (page == pageRhythm)
        {
            stepRow();
            if (!heldOpen) // the list is over it
            {
                drawText(792, 41, kFont14, OPT_RIGHTX | OPT_CENTERY,
                         fxView ? "Instrument: Level and Instrument" : "FX1 or FX2: step FX", kGrey77);
            }
        }
        else if (page == pagePattern)
        {
            border();
        }
    }

  private:
    // Edit Chord's two lines while Notes is selected: no button's label says what the pads and Delete do there
    void hints()
    {
        constexpr int16_t x = kColumnWidth * 5 + 14;
        int16_t tones[kMaxNotes];
        const bool full = voicedNotes(chordAt, tones) >= kMaxNotes;
        drawText(x, kLowerY + 20, kFont14, OPT_CENTERY,
                 full ? "6 notes: remove one first" : "Pads: add or remove a note", kGrey90);
        drawText(x, kLowerY + 47, kFont14, OPT_CENTERY, "Delete: remove this note", kGrey90);
    }

    // The columns with no list or bar, as CE's Fill covers them. The Library's name list is four wide.
    void covers()
    {
        const int16_t y = lowerLists() ? kLowerY : kListY;
        const int16_t h = lowerLists() ? kLowerH : kListH;
        beginRects();
        for (uint8_t c = 0; c < 8; c++)
        {
            if (c >= kColumns || (!isSetting(itemAt(c)) && page != pageLibrary))
            {
                rect(columnX(c), y, kColumnWidth - 3, h, kGrey0A);
            }
        }
        API_END();
    }

    void dots()
    {
        API_LINE_WIDTH(48); // a 3 pixel radius
        API_BEGIN(RECTS);
        for (uint8_t d = 0; d < kPages; d++)
        {
            const int16_t cx = static_cast<int16_t>(kColumnWidth * 5 + kColumnWidth / 2 - 39 + 13 * d);
            color(d == page ? kGrey77 : kGrey22);
            API_VERTEX2F(cx, 463);
            API_VERTEX2F(cx, 463);
        }
        API_END();
    }

    // The Pattern page looks like CE's pattern screen: a 3 pixel line round it says it's still Arp Fill's.
    // It starts under the title bar's line (y 28): CE makes the title bar's controls at boot, so they're
    // drawn after this one, over it. Under it, nothing covers the line (gPatternEdit.cpp).
    void border()
    {
        constexpr int16_t top = 29;
        beginRects();
        rect(0, top, 800, 3, kBorderBlue);
        rect(0, 477, 800, 3, kBorderBlue);
        rect(0, top, 3, 480 - top, kBorderBlue);
        rect(797, top, 3, 480 - top, kBorderBlue);
        API_END();
    }

    void chordRow()
    {
        constexpr int16_t w = kColumnWidth - 3;
        beginRects();
        for (uint8_t i = 0; i < kMaxChords; i++)
        {
            rect(columnX(i), kListY, w, kRowH, kGrey0A);
        }
        if (!(page == pageOrder && orderAll) && !(page == pageEdit && editAll))
        {
            outline(static_cast<int16_t>(columnX(chordAt) + 2), kListY + 2, kColumnWidth - 7, kRowH - 4, kWhite);
        }
        API_END();

        // the texts, by colour: the numbers and Steps, the numerals and notes, the orders
        char t[16];
        for (uint8_t i = 0; i < settings.chordCount; i++)
        {
            const int16_t x = columnX(i);
            snprintf(t, sizeof(t), "%d", i + 1);
            drawText(x + 8, kListY + 14, kFont12, OPT_CENTERY, t, kGrey57);
            snprintf(t, sizeof(t), "%d", settings.chord[i].steps);
            drawText(x + kColumnWidth - 12, kListY + 14, kFont12, OPT_CENTERY | OPT_RIGHTX, t, kGrey57);
        }
        int16_t voiced[kMaxChords][kMaxNotes]; // as they play: Smooth works from the chord before
        uint8_t counts[kMaxChords] = {};
        voiceAll(settings, voiced, counts);
        for (uint8_t i = 0; i < settings.chordCount; i++)
        {
            const Chord& c = settings.chord[i];
            const int16_t mid = static_cast<int16_t>(columnX(i) + w / 2);
            degreeName(settings.root, settings.scale, c, t, sizeof(t));
            drawText(mid, kListY + 40, kFont17Bold, OPT_CENTERX | OPT_CENTERY, t, kWhite);
            const int16_t* tones = voiced[i];
            const uint8_t n = counts[i];
            for (uint8_t k = 0; k < n; k++)
            {
                // 5 or 6 in two columns of 3: a 5th line would be on the order's text
                const int16_t tx = n <= 4 ? mid : static_cast<int16_t>(k < 3 ? mid - 20 : mid + 20);
                drawText(tx, static_cast<int16_t>(kListY + 64 + 15 * (n <= 4 ? k : k % 3)), kFont12,
                         OPT_CENTERX | OPT_CENTERY, noteText(tones[k]), kWhite);
            }
        }
        for (uint8_t i = 0; i < settings.chordCount; i++)
        {
            const Chord& c = settings.chord[i];
            if (c.order != 0 || c.start != 0)
            {
                int8_t notes[kMaxCycle];
                const uint8_t length = chordCycle(i, notes);
                snprintf(t, sizeof(t), "%s %s", orderName(c.order <= kOrders ? c.order : 0),
                         length ? noteText(notes[startOf(c, length)]) : "");
                drawText(static_cast<int16_t>(columnX(i) + w / 2), kListY + 126, kFont12,
                         OPT_CENTERX | OPT_CENTERY, t, kGrey77);
            }
        }
    }

    static constexpr int16_t kCellW = 49;
    static constexpr int16_t kCellH = 124;
    static constexpr int16_t kCellGap = 52; // for three lines: the number, the instrument, the FX

    static int16_t cellX(uint8_t n)
    {
        return static_cast<int16_t>(8 + (n % 16) * kCellW);
    }

    static int16_t cellY(uint8_t n)
    {
        return static_cast<int16_t>(kListY + 8 + (n / 16) * (kCellH + kCellGap));
    }

    // Under the held list: not drawn, as its bytes count against the frame's
    static bool hidden(uint8_t n)
    {
        return heldOpen && n % 16 >= 12;
    }

    void stepRow()
    {
        const uint8_t length = settings.rhythmLength;
        beginRects();
        rect(1, kListY, 797, kListH, kGrey0A);
        for (uint8_t pass = 0; pass < 2; pass++) // the cells inside the rhythm, then those past it
        {
            for (uint8_t n = pass ? length : 0; n < (pass ? kMaxRhythm : length); n++)
            {
                if (!hidden(n))
                {
                    rect(cellX(n), cellY(n), kCellW - 6, kCellH, pass ? kBlack : kGrey08);
                }
            }
        }
        for (uint8_t n = 0; n < length; n++) // the levels
        {
            const uint8_t v = settings.level[n];
            if (v != kTie && v != kRest && !hidden(n))
            {
                const int16_t h = static_cast<int16_t>((kCellH - 8) * v / 100);
                rect(cellX(n) + 4, cellY(n) + kCellH - h - 4, kCellW - 14, h, kWhite);
            }
        }
        for (uint8_t n = 0; n < length; n++) // ties and rests
        {
            const uint8_t v = settings.level[n];
            if (hidden(n))
            {
                continue;
            }
            if (v == kTie) // a gray bar at the foot of its own box, where a rest's dot sits (the user's choice)
            {
                rect(cellX(n) + 4, cellY(n) + kCellH - 14, kCellW - 14, 10, kGrey57);
            }
            else if (v == kRest)
            {
                rect(cellX(n) + (kCellW - 6) / 2 - 3, cellY(n) + kCellH - 13, 6, 6, kGrey57);
            }
        }
        if (!hidden(stepAt))
        {
            outline(cellX(stepAt) - 2, cellY(stepAt) - 2, kCellW - 2, kCellH + 4, display.getTheme().frameColors[0]);
        }
        API_END();

        // the texts, by colour: the numbers inside, those past it, the steps' own instruments
        // and their FX
        char t[8];
        for (uint8_t pass = 0; pass < 2; pass++)
        {
            for (uint8_t n = pass ? length : 0; n < (pass ? kMaxRhythm : length); n++)
            {
                if (hidden(n))
                {
                    continue;
                }
                snprintf(t, sizeof(t), "%d", n + 1);
                drawText(cellX(n) + (kCellW - 6) / 2, cellY(n) + kCellH + 11, kFont12, OPT_CENTERX | OPT_CENTERY, t,
                         pass ? kGrey33 : kGrey57);
            }
        }
        for (uint8_t n = 0; n < length; n++)
        {
            const uint8_t instr = settings.instrument[n];
            if (instr == 0 || instr > kTotalInstrumentsCount || hidden(n))
            {
                continue;
            }
            const int idx = instr - 1;
            if (idx >= SYNTH_INSTRUMENTS_START_IDX)
            {
                snprintf(t, sizeof(t), "S%d", idx - SYNTH_INSTRUMENTS_START_IDX + 1);
            }
            else if (idx >= MIDI_INSTRUMENTS_START_IDX)
            {
                snprintf(t, sizeof(t), "M%02d", idx - kSampleInstrumentsCount + 1);
            }
            else
            {
                snprintf(t, sizeof(t), "%02d", idx + 1);
            }
            drawText(cellX(n) + (kCellW - 6) / 2, cellY(n) + kCellH + 26, kFont12, OPT_CENTERX | OPT_CENTERY, t,
                     kWhite);
        }
        for (uint8_t n = 0; n < length; n++)
        {
            if (settings.fx[n] != kFxNone && !hidden(n))
            {
                t[0] = interfaceGlobals.fxNames[fxRow(settings.fx[n])][0]; // "C - Chance": C
                fxValueText(t + 1, settings.fx[n], settings.fxValue[n], true);
                drawText(cellX(n) + (kCellW - 6) / 2, cellY(n) + kCellH + 41, kFont12, OPT_CENTERX | OPT_CENTERY, t,
                         kWhite);
            }
        }
    }
};

// ---- the page on Fill's controls -----------------------------------------------------------------

hControl listControl(uint8_t i)
{
    cPatternEditor& e = editor();
    const hControl all[5] = { e.param3PopupListControl, e.param1PopupListControl, e.param2PopupListControl,
                              e.intstrumentsFromPopupListControl, e.intstrumentsToPopupListControl };
    return all[i];
}

hControl barControl(uint8_t i)
{
    cPatternEditor& e = editor();
    const hControl all[3] = { e.val1PopupBar, e.val2PopupBar, e.val3PopupBar };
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
    for (uint8_t i = 0; i < 3; i++)
    {
        display.setControlHide(barControl(i));
        display.refreshControl(barControl(i));
    }
    display.setControlHide(e.valCancelEmptyPopupBar);
    display.setControlHide(e.valFillEmptyPopupBar);
    display.refreshControl(e.valCancelEmptyPopupBar);
    display.refreshControl(e.valFillEmptyPopupBar);
}

void showFrame()
{
    cPatternEditor& e = editor();
    display.setControlValue(e.frameControl, column);
    display.setControlShow(e.frameControl);
    display.refreshControl(e.frameControl);
}

void lightNote(int16_t note)
{
    uint8_t lit[interfacePadsCount];
    if (note >= 0 && note <= 127 && mtPadBoard.countPadsWithNote(static_cast<int8_t>(note), lit))
    {
        for (uint8_t i = 0; i < interfacePadsCount; i++)
        {
            if (lit[i])
            {
                padsBacklight.setBackLayer(1, mtConfig.values.padsLightBack, i);
            }
        }
    }
}

// The pads: on Root the root's pads, on Notes the chord's, lit as CE lights a step's note
// (lightUpPadBoard), and none on a list or a bar, as in CE's Fill. Otherwise CE's light for the note
// under the cursor stays from before Arp Fill opened. finish() gives the pads back to CE.
void lightPads()
{
    padsBacklight.clearGlobalPads(1, 1, 0);
    if (dialog != dialogNone)
    {
        return;
    }
    const Item item = itemAt(column);
    if (item == itRoot)
    {
        lightNote(settings.root);
    }
    else if (item == itNotes)
    {
        int16_t tones[kMaxNotes];
        const uint8_t n = voicedNotes(chordAt, tones);
        for (uint8_t i = 0; i < n; i++)
        {
            lightNote(tones[i]);
        }
    }
}

void showPage()
{
    cPatternEditor& e = editor();
    if (!isSetting(itemAt(column))) // a column that went with its setting: Seed when Random is no longer used
    {
        placeFrame();
    }
    hideFillControls();
    lightPads();
    for (uint8_t i = 0; i < 8; i++) // as CE's Fill sets them; the name keyboard changes them
    {
        display.setControlStyle(e.label[i],
                                controlStyleCenterX | controlStyleCenterY | controlStyleFont3 | controlStyleShow);
        display.setControlStyle2(e.label[i], controlStyleCenterX | controlStyleCenterY | controlStyleFont2);
    }

    uint8_t nextList = 0;
    uint8_t nextBar = 0;
    for (uint8_t c = 0; c < kColumns; c++)
    {
        Column col;
        describe(itemAt(c), c, col);
        const int16_t x = columnX(c);
        int16_t fy = kListY;
        int16_t fh = kListH;
        int16_t fw = static_cast<int16_t>(kColumnWidth * col.width - 3);
        if (showsVisuals() && col.rows != nullptr && nextList < 5)
        {
            strList& l = lists[nextList];
            const int16_t y = lowerLists() ? kLowerY : kListY;
            const int16_t h = lowerLists() ? kLowerH : kListH;
            l.linesCount = lowerLists() ? 7 : 13; // 13 as CE's Fill
            l.length = col.count;
            l.start = col.at;
            l.data = const_cast<char**>(col.rows);
            l.lineWidthMax = static_cast<uint16_t>(kColumnWidth * col.width - 30);
            l.lineTextLenMax = static_cast<uint16_t>(col.width > 1 ? kNameSize - 1 : 15);
            const hControl h1 = listControl(nextList++);
            display.setControlPosition(h1, x, y);
            display.setControlSize(h1, fw, h);
            display.setControlData(h1, &l);
            display.setControlValue(h1, col.count ? col.at : -1);
            display.setControlShow(h1);
            display.refreshControl(h1);
            fy = y;
            fh = h;
        }
        else if (showsVisuals() && col.bar >= 0 && nextBar < 3)
        {
            const hControl h1 = barControl(nextBar++);
            display.setControlPosition(h1, x, -1);
            display.setControlValue(h1, col.bar);
            display.setControlShow(h1);
            display.refreshControl(h1);
        }
        else if (!showsVisuals()) // the frame is on the label
        {
            fy = kLabelY;
            fh = kLabelH;
            fw = kColumnWidth - 1;
        }
        framePlaces[c][0] = static_cast<uint16_t>(page == pagePattern || page == pageRhythm ? kColumnWidth * c : x);
        framePlaces[c][1] = static_cast<uint16_t>(fy);
        framePlaces[c][2] = static_cast<uint16_t>(fw);
        framePlaces[c][3] = static_cast<uint16_t>(fh);

        display.setControlText(e.label[c], col.title);
        // cLabel draws its second line only with a value of 1 or more (label.cpp), as CE's Fill sets it
        if (col.button != nullptr) // its second line is the rest of its name, in the first's font and color
        {
            display.setControlStyle2(e.label[c], controlStyleCenterX | controlStyleCenterY | controlStyleFont3);
            display.setControlText2(e.label[c], col.button);
            display.setControlValue(e.label[c], col.button[0] ? 1 : 0);
            display.setControlColors(e.label[c], col.enabled ? display.getTheme().activeButtonLabelsColors
                                                             : display.getTheme().inactiveButtonLabelsColors);
        }
        else
        {
            const bool second = col.value != nullptr && col.value[0] != 0;
            display.setControlText2(e.label[c], second ? fitValue(c, col.value) : "");
            display.setControlValue(e.label[c], second ? 1 : 0);
            display.setControlColors(e.label[c], display.getTheme().activeLabelsColors);
        }
        display.refreshControl(e.label[c]);
    }
    for (uint8_t c = 0; c < kColumns; c++)
    {
        e.frameData.places[c] = &framePlaces[c][0];
    }
    e.frameData.placesCount = kColumns;

    display.setControlText(e.label[5], "More");
    display.setControlText2(e.label[5], "");
    display.setControlText(e.label[6], "Cancel");
    display.setControlText2(e.label[6], "");
    display.setControlText(e.label[7], "Fill");
    display.setControlText2(e.label[7], "");
    for (uint8_t c = 5; c < 8; c++)
    {
        display.setControlColors(e.label[c], display.getTheme().activeLabelsColors);
        display.refreshControl(e.label[c]);
    }

    if (page == pagePattern)
    {
        display.setControlHide(e.patternPopupLabel);
        display.setControlHide(e.patternPopupTitleLabel);
        e.trackerPattern.popupMode &= ~1;
        display.setControlShow(e.patternControl);
        e.refreshPattern();
        if (mtConfig.general.patternInfo == 0) // CE's title bar is shown (showTitleBar)
        {
            e.titleBar->setRightLabel("Arp Fill");
            e.titleBar->showRightLabel(true);
        }
    }
    else
    {
        if (!heldOpen) // its title is there
        {
            e.showActualParamOnBar(true); // CE's own right label on the other pages
        }
        display.setControlText(e.patternPopupTitleLabel,
                               page == pageRhythm && fxView ? kStepFxTitle : kPageTitles[page]);
        display.setControlShow(e.patternPopupLabel);
        display.setControlShow(e.patternPopupTitleLabel);
        e.trackerPattern.popupMode |= 1;
        display.setControlHide(e.patternControl);
    }
    display.refreshControl(e.patternPopupLabel);
    display.refreshControl(e.patternPopupTitleLabel);
    display.refreshControl(e.patternControl);
    display.setControlValue(e.bgLabel, 255);
    display.refreshControl(e.bgLabel);

    if (rowControl >= 0)
    {
        display.setControlShow(rowControl);
        display.refreshControl(rowControl);
    }
    showFrame();
    display.synchronizeRefresh();
}

// ---- open, Fill and Cancel -----------------------------------------------------------------------

void finish(bool keep, bool restartScreen);
void bindButtons();

// ---- Save and Delete: CE's name keyboard and confirm popup (8.4) -------------------------------

constexpr char kSaveChordsTitle[] = "Arp Fill: Save Chords";
constexpr char kSaveRhythmTitle[] = "Arp Fill: Save Rhythm";

void hidePage()
{
    cPatternEditor& e = editor();
    hideFillControls();
    const hControl own[4] = { rowControl, e.frameControl, e.patternPopupLabel, e.patternPopupTitleLabel };
    for (hControl h : own)
    {
        if (h >= 0)
        {
            display.setControlHide(h);
            display.refreshControl(h);
        }
    }
}

// Back to the page from the keyboard or a confirm.
void endDialog()
{
    cPatternEditor& e = editor();
    if (e.keyboardManager.getState())
    {
        e.keyboardManager.deactivateKeyboard();
    }
    if (dialog == dialogOverwrite || dialog == dialogDelete)
    {
        mtPopups.hideInfoPopup();
    }
    dialog = dialogNone;
    nameEntered = false;
    e.showTitleBar();
}

void keyEnter() { editor().keyboardManager.confirmKey(); }
void nameCancel();
void nameConfirm();
void confirmNo();
void confirmYes();

void bindDialog()
{
    cPatternEditor& e = editor();
    e.ip->clearButtonsRange(interfaceButton0, interfaceButton7);
    if (dialog == dialogName)
    {
        e.ip->setButtonObj(interfaceButton0, buttonPress, keyEnter);
        e.ip->setButtonObj(interfaceButton6, buttonPress, nameCancel);
        e.ip->setButtonObj(interfaceButton7, buttonPress, nameConfirm);
    }
    else
    {
        e.ip->setButtonObj(interfaceButton6, buttonPress, confirmNo);
        e.ip->setButtonObj(interfaceButton7, buttonPress, confirmYes);
    }
}

void showKeyboard(const char* name)
{
    cPatternEditor& e = editor();
    dialog = dialogName;
    nameEntered = false;
    hidePage();
    e.keyboardManager.fillName(name);
    e.keyboardManager.activateKeyboard(kNameSize - 1);
    e.showKeyboardNameEdit(dialogChords ? kSaveChordsTitle : kSaveRhythmTitle, false);
    bindDialog();
}

// CE's confirm, as its overwrite and delete questions look: the popup, No and Yes.
void showConfirm(const char* text1, const char* text2)
{
    cPatternEditor& e = editor();
    for (uint8_t i = 0; i < 8; i++)
    {
        display.setControlText(e.label[i], i == 6 ? "No" : i == 7 ? "Yes" : "");
        display.setControlText2(e.label[i], "");
        display.setControlValue(e.label[i], 0);
        display.refreshControl(e.label[i]);
    }
    display.setControlValue(e.bgLabel, 255);
    display.refreshControl(e.bgLabel);
    mtPopups.showInfoPopup(text1, text2);
    bindDialog();
    display.synchronizeRefresh();
}

void backToPage()
{
    endDialog();
    bindButtons();
    redrawPending = true;
}

void startSave()
{
    const bool chords = !libraryRhythms;
    dialogChords = chords;
    const uint8_t count = chords ? savedChordsCount : savedRhythmsCount;
    const uint8_t at = chords ? libraryChord : libraryRhythm;
    showKeyboard(count ? (chords ? savedChords[at] : savedRhythms[at]) : "");
}

void queueJob(uint8_t what, bool chords, const char* name)
{
    job = what;
    jobChords = chords;
    if (name != jobName) // the dialogs have it there already
    {
        snprintf(jobName, sizeof(jobName), "%s", name);
    }
    if (what == jobSave)
    {
        jobDataSize = static_cast<uint8_t>(encodeSettings(chords, jobData));
    }
}

void nameCancel()
{
    backToPage();
}

void nameConfirm()
{
    nameEntered = true;
}

// The keyboard's Save, in update() once the card is free: it asks first if the card has the name. The
// card is asked, not the list: FatFs takes "verse" for "Verse", and the list stops at 64 names.
void checkName()
{
    nameEntered = false;
    cPatternEditor& e = editor();
    const char* name = e.keyboardManager.getName();
    if (!validName(name))
    {
        return; // nothing to save under: the keyboard stays
    }
    snprintf(jobName, sizeof(jobName), "%s", name);
    char path[64];
    libraryPath(path, sizeof(path), dialogChords, jobName, dialogChords ? ".afc" : ".afr");
    if (arpfillFiles().exists(path))
    {
        e.keyboardManager.deactivateKeyboard();
        dialog = dialogOverwrite;
        showConfirm("This name already exists.", "Do you want to overwrite it?");
        return;
    }
    queueJob(jobSave, dialogChords, jobName);
    backToPage();
}

void askDelete()
{
    dialogChords = !libraryRhythms;
    const uint8_t at = dialogChords ? libraryChord : libraryRhythm;
    snprintf(jobName, sizeof(jobName), "%s", dialogChords ? savedChords[at] : savedRhythms[at]);
    dialog = dialogDelete;
    showConfirm("Do you want to delete file:", jobName);
}

void confirmNo()
{
    if (dialog == dialogOverwrite)
    {
        mtPopups.hideInfoPopup();
        char name[kNameSize];
        snprintf(name, sizeof(name), "%s", jobName);
        showKeyboard(name); // back to the name, to change it
        return;
    }
    backToPage();
}

void confirmYes()
{
    queueJob(dialog == dialogDelete ? jobDelete : jobSave, dialogChords, jobName);
    backToPage();
}

// The card work, in update() once the card is free: Save or Delete, then the lists read again.
void runJob()
{
    const bool chords = jobChords;
    bool done = false;
    if (job == jobSave)
    {
        done = saveFile(chords, jobName);
    }
    else
    {
        char path[64];
        libraryPath(path, sizeof(path), chords, jobName, chords ? ".afc" : ".afr");
        arpfillFiles().remove(path);
        done = true;
    }
    const uint8_t what = job;
    job = jobNone;
    readLibrary();
    if (!done)
    {
        mtPopups.show(0, "Couldn't save");
        return;
    }
    uint8_t now[kJobDataSize];
    if (what == jobSave && encodeSettings(chords, now) == jobDataSize && memcmp(now, jobData, jobDataSize) == 0)
    {
        // the project's progression or rhythm is now the saved one, by its name (until it's edited)
        if (chords)
        {
            settings.chords = kSavedProgression;
            snprintf(settings.chordsName, kNameSize, "%s", jobName);
        }
        else
        {
            settings.rhythm = kSavedRhythm;
            snprintf(settings.rhythmName, kNameSize, "%s", jobName);
        }
        projectSettingEdited();
    }
    const int at = savedIndex(chords);
    uint8_t& pickAt = chords ? libraryChord : libraryRhythm;
    const uint8_t count = chords ? savedChordsCount : savedRhythmsCount;
    pickAt = static_cast<uint8_t>(at >= 0 ? at : (pickAt < count ? pickAt : (count ? count - 1 : 0)));
}

// ---- the held lists (the Rhythm page) -----------------------------------------------------------

void dropHeld()
{
    heldBy = kNotHeld;
    if (!heldOpen)
    {
        return;
    }
    heldOpen = false;
    mtPopups.hideHeldList();
    if (mtConfig.general.patternInfo == 0)
    {
        songTimer.show(); // as cancelPopups()
    }
    redrawPending = true;
}

int16_t heldRow()
{
    switch (itemAt(column))
    {
        case itRhythm: return rhythmAt();
        case itFx: return fxRow(settings.fx[stepAt]);
        default: return instrumentRow(settings.instrument[stepAt]);
    }
}

void openHeld()
{
    heldOpen = true;
    const Item item = itemAt(column);
    const char* title = "  Instruments";
    heldList->length = 1 + kTotalInstrumentsCount;
    heldList->linesCount = 14; // as CE's Instrument popup; its Fx one has 15
    heldList->data = const_cast<char**>(instrumentRows);
    if (item == itRhythm)
    {
        title = "  Rhythm";
        heldList->length = static_cast<uint16_t>(1 + kRhythms + savedRhythmsCount);
        heldList->linesCount = 15;
        heldList->data = const_cast<char**>(rhythmRows);
    }
    else if (item == itFx)
    {
        title = "  Fx";
        heldList->length = kFxRows;
        heldList->linesCount = 15;
        heldList->data = (char**)interfaceGlobals.ptrFxNames; // as showFxesPopup
    }
    heldList->start = heldRow();
    heldList->lineWidthMax = 800 / 4 - 30;
    heldList->lineTextLenMax = 21;
    songTimer.hide();
    editor().hideActualParamOnBar();
    mtPopups.showHeldList(title, heldList);
    redrawPending = true; // without the steps under it
}

// A press that may be held. wasOn: the frame was on the column already.
void pressHeld(uint8_t by, uint8_t c, bool wasOn)
{
    pickColumn(c);
    heldBy = by;
    heldWasOn = wasOn;
    heldSince = nowMs();
    redrawPending = true;
}

void releaseHeld(uint8_t by)
{
    if (heldBy != by)
    {
        return;
    }
    const bool tapped = !heldOpen && heldWasOn;
    dropHeld();
    if (tapped && changeByButton(itemAt(column), column)) // a tap: one value on
    {
        rewritePending = true;
    }
    if (by == kFxKey && settings.fx[stepAt] != kFxNone) // with None there's no value to set: it stays on FX
    {
        pickColumn(kFxValueColumn);
    }
    redrawPending = true;
}

void buttonPressed(uint8_t button)
{
    if (!opened || dialog != dialogNone || heldOpen) // the held list covers two of the buttons: none act
    {
        return;
    }
    heldBy = kNotHeld;
    if (button < kColumns)
    {
        const Item item = itemAt(button);
        if (item == itNone)
        {
            return;
        }
        if (isButton(item)) // at once; the frame stays on the setting it's on
        {
            Column col;
            describe(item, button, col);
            if (!col.enabled)
            {
                return;
            }
            switch (item)
            {
                case itSave: startSave(); return;
                case itLibDelete: askDelete(); return;
                case itLoad:
                    if (libraryRhythms)
                    {
                        pendingRhythm = libraryRhythm;
                    }
                    else
                    {
                        pendingChords = libraryChord;
                    }
                    loadAsked = true;
                    return;
                default: break;
            }
            if (press(item)) // Add, Delete
            {
                noteAt = 0;
                rewritePending = true;
            }
        }
        else if (page == pageRhythm && (item == itRhythm || item == itInstr || item == itFx))
        {
            pressHeld(button, button, column == button);
        }
        else
        {
            const bool again = column == button;
            pickColumn(button);
            if (again && changeByButton(item, button))
            {
                rewritePending = true;
            }
        }
        redrawPending = true;
        return;
    }
    if (button == 5)
    {
        const bool back = editor().buttons->isButtonPressed(interfaceButtonShift);
        page = static_cast<uint8_t>(back ? (page + kPages - 1) % kPages : (page + 1) % kPages);
        settings.page = page;
        placeFrame();
        redrawPending = true;
        return;
    }
    finish(button == 7, true);
}

void buttonState(uint8_t button, uint8_t state)
{
    const uint8_t i = static_cast<uint8_t>(button - interfaceButton0);
    if (state == buttonPress)
    {
        buttonPressed(i);
    }
    else if (state == buttonRelease)
    {
        releaseHeld(i);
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

void restoreControls()
{
    cPatternEditor& e = editor();
    for (uint8_t i = 0; i < 5; i++)
    {
        display.setControlSize(listControl(i), kColumnWidth - 3, kListH);
        display.setControlPosition(listControl(i), columnX(0), kListY);
    }
    for (uint16_t i = 0; i < savedPlacesCount && i < 12; i++)
    {
        e.frameData.places[i] = savedPlaces[i];
    }
    e.frameData.placesCount = savedPlacesCount;
    if (rowControl >= 0)
    {
        display.setControlHide(rowControl);
        display.refreshControl(rowControl);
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
    dropHeld();
    if (dialog != dialogNone)
    {
        endDialog();
    }
    restoreCopy();
    opened = false; // after the copy is back, so a save (patternToSave) never has the preview
    if (keep)
    {
        newFileManager.storePatternUndoRevision();
        writeArp();
    }
    if (here && (keep || wroteAny))
    {
        newFileManager.setActualPatternStructChanged();
    }
    settings.page = page;
    projectSettingEdited(); // the choices are the project's, Fill or Cancel

    cPatternEditor& e = editor();
    restoreControls();
    e.fillState = 0;
    e.selectedPlace = -1;
    e.hideFillPopup();
    e.lightUpPadBoard(); // the pads back to CE's (lightPads)
    e.showActualParamOnBar(true); // the title bar's right label back to CE's (showPage)
    display.setControlShow(e.patternControl);
    if (restartScreen)
    {
        e.start(0);
    }
}

} // namespace

// ---- the API -------------------------------------------------------------------------------------

using FxType = Sequencer::strFxConsts;
static_assert(kFxNone == FxType::FX_TYPE_NONE && kFxMicromove == FxType::FX_TYPE_MICROMOVE &&
                kFxVolume == FxType::FX_TYPE_VOLUME && kFxGate == FxType::FX_TYPE_GATE_LENGTH,
              "arpfill.h's FX numbers are CE's");
static_assert(FxType::FX_TYPE_OFF == 1 && FxType::FX_TYPE_SEND_CC_A == 8 && FxType::FX_TYPE_SEND_CC_E == 12 &&
                FxType::FX_TYPE_TEMPO == 15 && FxType::FX_TYPE_SWING == 17 && FxType::FX_TYPE_DELAY_SEND == 30 &&
                FxType::FX_TYPE_PANNING == 31 && FxType::FX_TYPE_REVERB_SEND == 32 &&
                FxType::FX_TYPE_MICROTUNING == 34 && FxType::FX_TYPE_SEND_CC_F == 37,
              "fxWithOff()'s FX numbers are CE's");

bool fxRange(uint8_t type, uint8_t& min, uint8_t& max)
{
    const uint8_t row = fxRow(type);
    if (row == 0 || row >= kFxRows) // None, one that isn't in CE's list, or the hidden one
    {
        return false;
    }
    min = static_cast<uint8_t>(sequencer.getFxMin(type));
    max = static_cast<uint8_t>(sequencer.getFxMax(type));
    return true;
}

bool isOpen()
{
    return opened;
}

void createControl()
{
    memset(listsBytes, 0, sizeof(listsBytes));
    memset(heldListBytes, 0, sizeof(heldListBytes));
    memset(valueTexts, 0, sizeof(valueTexts));
    // Every time: leaving the Pattern screen deletes all its controls, this one with them
    // (Interface::deactivateModule -> cDisplay::destroyModulesControls), and the slot goes to another
    // control. Kept from before, the handle would show and hide that one and draw nothing of ours.
    strControlProperties prop;
    prop.x = 0;
    prop.y = 0;
    prop.w = 800;
    prop.h = 480;
    prop.style = 0;
    rowControl = display.createControl<cArpFillRow>(&prop);
}

void open()
{
    cPatternEditor& e = editor();
    // a step popup's end gives the screen back to CE (cancelPopups), so not while one is up
    if (opened || e.fillState != 0 || !on(Mod::arpfill) || mtPopups.getStepPopupState() != stepPopupNone)
    {
        return;
    }
    // Left while it plays, performance mode keeps other patterns' tracks in this one until it ends (the
    // title says Pattern PERF). A fill would mark the mix as changed, and CE would save it as the pattern.
    if (sequencer.isPerformancePatternChanged())
    {
        return;
    }
    DISABLE_GLOBAL_INTERRUPTS(); // the two together: the interrupt changes both on a pattern switch
    openedOn = sequencer.getPatternToUI();
    openedNumber = mtProject.values.actualPattern;
    ENABLE_GLOBAL_INTERRUPTS();
    memcpy(&copy, openedOn, sizeof(Pattern));
    if (!findRegions())
    {
        return;
    }
    opened = true;
    wroteAny = false;
    if (!timeAvailable(settings.time, bar()))
    {
        // a shorter bar since (Bar length or the metronome): n/bar would be faster than 1/16, so
        // the fastest left, one note a step
        const int perBar = bar() < kTimes - kDivisions ? bar() : kTimes - kDivisions;
        settings.time = static_cast<uint8_t>(kDivisions + (perBar > 0 ? perBar : 1) - 1);
    }
    page = settings.page < kPages ? settings.page : pageKey;
    pickColumn(0);
    heldBy = kNotHeld;
    heldOpen = false;
    chordAt = 0;
    orderAll = true;
    editAll = false;
    noteAt = 0;
    libraryRhythms = false;
    loadAsked = false;
    stepAt = 0;
    fxView = false;
    libraryChord = 0;
    libraryRhythm = 0;
    pendingChords = -1;
    pendingRhythm = -1;
    if (!listed)
    {
        savedChordsCount = 0;
        savedRhythmsCount = 0;
    }
    buildPickRows();
    buildTextRows();

    savedPlacesCount = e.frameData.placesCount;
    for (uint16_t i = 0; i < 12; i++)
    {
        savedPlaces[i] = e.frameData.places[i];
    }

    e.focusOnPattern(); // before fillState 2, which leaves the focus to Arp Fill
    e.fillState = 2;
    e.undoRedoButtonReleaseBlocker = 1;
    e.trackerPattern.popupMode |= 1;
    bindButtons();

    writeArp();
    showPage();
}

void redraw()
{
    if (opened && dialog == dialogNone)
    {
        showPage();
    }
}

void jog(int16_t value)
{
    if (!opened || column >= kColumns || dialog != dialogNone)
    {
        return;
    }
    heldWasOn = false; // turned while a button is held: its release changes nothing more
    if (change(itemAt(column), value))
    {
        rewritePending = true;
    }
    redrawPending = true;
}

void arrow(int8_t x, int8_t y)
{
    if (!opened)
    {
        return;
    }
    if (dialog == dialogName) // the keyboard's cursor
    {
        editor().keyboardManager.makeMove(x < 0 ? 'a' : x > 0 ? 'd' : y < 0 ? 's' : 'w');
        return;
    }
    if (dialog != dialogNone)
    {
        return;
    }
    if (x != 0)
    {
        if (heldOpen)
        {
            return;
        }
        heldBy = kNotHeld; // a held button's list is its own column's
        if (page == pageRhythm && x == (fxView ? -1 : 1) && column == (fxView ? kFxColumn : kColumns - 1))
        {
            fxView = !fxView; // Right from Instrument to FX, and Left from it back
            pickColumn(fxView ? kFxColumn : kColumns - 1);
            redrawPending = true;
            return;
        }
        int to = column + x;
        while (to >= 0 && to < kColumns && !isSetting(itemAt(static_cast<uint8_t>(to)))) // past the buttons
        {
            to += x;
        }
        if (to >= 0 && to < kColumns)
        {
            pickColumn(static_cast<uint8_t>(to));
        }
        redrawPending = true;
        return;
    }
    Column col;
    describe(itemAt(column), column, col);
    // a list goes down the rows with Down, a bar or a number goes up with Up (CE's Fill)
    jog(static_cast<int16_t>(heldOpen || (col.rows != nullptr && showsVisuals()) ? -y : y));
}

void deleteKey()
{
    if (!opened)
    {
        return;
    }
    if (dialog == dialogName) // backspace, as on CE's name keyboard
    {
        editor().keyboardManager.makeBackspace();
        return;
    }
    if (dialog != dialogNone || heldOpen)
    {
        return;
    }
    constexpr uint8_t last = kColumns - 1; // where both pages with a Delete have it
    const Item item = itemAt(last);
    if (item == itDelete || item == itLibDelete)
    {
        buttonPressed(last);
    }
    else if (item == itFxValue) // the step's FX, on any of the step FX view's columns
    {
        if (change(itFx, -kFxRows))
        {
            rewritePending = true;
        }
        redrawPending = true;
    }
    else if (item == itNotes && column == last) // the note the list is on
    {
        int16_t tones[kMaxNotes];
        voicedNotes(chordAt, tones);
        if (toggleNote(settings, chordAt, tones[noteIndex()]))
        {
            noteAt = noteIndex();
            rewritePending = true;
            redrawPending = true;
        }
    }
}

void pad(uint8_t padIndex)
{
    if (!opened || dialog != dialogNone)
    {
        return;
    }
    heldWasOn = false; // as jog()
    if (changeByPad(column, padIndex))
    {
        rewritePending = true;
    }
    redrawPending = true;
}

void instrumentKey(uint8_t state)
{
    if (!opened)
    {
        return;
    }
    if (state == buttonRelease)
    {
        releaseHeld(kInstrumentKey);
        return;
    }
    constexpr uint8_t c = kColumns - 1;
    static_assert(kItems[pageRhythm][c] == itInstr, "Instrument is the Rhythm page's last column");
    if (state != buttonPress || dialog != dialogNone || heldOpen || page != pageRhythm)
    {
        return;
    }
    fxView = false;
    pressHeld(kInstrumentKey, c, false); // a tap only goes to the column
}

void fxKey(uint8_t state)
{
    if (!opened)
    {
        return;
    }
    if (state == buttonRelease)
    {
        releaseHeld(kFxKey);
        return;
    }
    static_assert(kItems[pageRhythm][kFxColumn] == itLevel && kItems[pageRhythm][kFxValueColumn] == itInstr,
                  "FX and Value are where Level and Instrument are");
    if (state != buttonPress || dialog != dialogNone || heldOpen || page != pageRhythm)
    {
        return;
    }
    fxView = true;
    pressHeld(kFxKey, kFxColumn, false); // a tap only goes to the view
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

void cardChanged()
{
    listed = false;
}

void* patternToSave(void* pattern)
{
    return opened && pattern == openedOn ? &copy : pattern;
}

void update(bool cardLent)
{
    // Its pattern gone (onItsPattern), or CE's screen no longer Arp Fill's: close as Cancel. Open behind
    // another screen it would draw over CE's and stop open() until power-off (the diag13 device run).
    if (opened && (!onItsPattern() || editor().fillState != 2))
    {
        finish(false, true); // the Pattern screen is up: its stop() closes Arp Fill before it goes
    }
    if (lentNow != cardLent)
    {
        lentNow = cardLent;
        listed = false; // the computer may have changed the files: read again once the card is back
        redrawPending = redrawPending || (opened && page == pageLibrary);
    }
    if (nameEntered && job == jobNone && cardFree(cardLent))
    {
        checkName();
    }
    if (job != jobNone && cardFree(cardLent))
    {
        runJob();
        redrawPending = opened;
    }
    if (!opened)
    {
        return;
    }
    if (dialog != dialogNone)
    {
        return; // the keyboard or a confirm is on screen; the page is drawn when it closes
    }
    if (heldBy != kNotHeld && !heldOpen && nowMs() - heldSince > cPatternEditor::kStepPopupShowDelay)
    {
        openHeld();
    }
    if (cardFree(cardLent))
    {
        if (!listed)
        {
            dropHeld(); // its rows can change
            readLibrary();
            redrawPending = true;
        }
        else if (pendingChords >= 0 || pendingRhythm >= 0)
        {
            const bool chords = pendingChords >= 0;
            const int16_t index = chords ? pendingChords : pendingRhythm;
            pendingChords = chords ? -1 : pendingChords;
            pendingRhythm = chords ? pendingRhythm : -1;
            const bool asked = loadAsked;
            loadAsked = false;
            if (index < (chords ? savedChordsCount : savedRhythmsCount))
            {
                if (readSaved(chords, static_cast<uint8_t>(index)))
                {
                    if (chords)
                    {
                        chordAt = 0;
                        orderAll = true;
                        editAll = false;
                        noteAt = 0;
                    }
                    else
                    {
                        stepAt = 0;
                    }
                    rewritePending = true;
                    if (asked)
                    {
                        mtPopups.show(0, "Loaded");
                    }
                }
                else
                {
                    mtPopups.show(0, "Couldn't load");
                    dropHeld(); // a row goes
                    dropSaved(chords, static_cast<uint8_t>(index));
                }
            }
            redrawPending = true;
        }
    }
    if (rewritePending)
    {
        rewritePending = false;
        writeArp();
        if (page == pagePattern)
        {
            editor().refreshPattern();
        }
    }
    if (redrawPending)
    {
        redrawPending = false;
        showPage();
        if (heldOpen)
        {
            mtPopups.setHeldListValue(heldRow());
        }
    }
}

} // namespace arpfill
} // namespace mods

#endif // MT_HAS_ARPFILL && !MT_HOST_TEST
