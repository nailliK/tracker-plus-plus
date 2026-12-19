// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Arp Fill: a Pattern button (page 3) that fills a track's steps with an arpeggio of a chord or a
// chord progression, in a key and scale, with its own timing, gate, velocity and rhythm. Plan:
// docs/mt/ARPFILL_PLAN.md; user page: docs/mods/arpfill.md.
//
// This header is the rules on plain numbers (no CE types), host-tested against the plan's Python
// model (tools/docs/arpfill_model.py): what a set of settings writes into a region of steps, the
// settings record in mods.bin, and the library files on the card. The screens are the Pattern
// editor's (fPatternEdit.cpp, gPatternEdit.cpp, MT_HAS_ARPFILL); the open state, the pattern copy
// and the library list are in arpfill.cpp. Everything runs in the main loop.
//
// Off: the button isn't there.

#ifndef MODS_ARPFILL_H_
#define MODS_ARPFILL_H_

#include "mods.h"

#if MT_HAS_ARPFILL

#include "modsFileIo.h"
#include "modsStore.h"

#include <cstddef>
#include <cstdint>

namespace mods
{
namespace arpfill
{

constexpr uint8_t kRecord = static_cast<uint8_t>(Mod::arpfill) + 1;
constexpr uint8_t kRecordVersion = 1;

constexpr uint8_t kMaxChords = 8;
constexpr uint8_t kMaxRhythm = 32;
constexpr uint8_t kMaxSteps = 128;      // a region, and a chord's Steps
constexpr uint8_t kNameSize = 33;       // a library name, 32 characters and the 0, as CE's project names
constexpr uint8_t kMaxBarLength = 64;

// Rhythm levels: 0 rest, 10-100 (%), kTie
constexpr uint8_t kRest = 0;
constexpr uint8_t kTie = 101;
// Gate: 5-100 (%), kHold
constexpr uint8_t kHold = 101;

// CE's FX numbers the rules know (Sequencer::strFxConsts, checked in arpfillCe.cpp)
constexpr uint8_t kFxNone = 0;
constexpr uint8_t kFxMicromove = 2;
constexpr uint8_t kFxVolume = 18;
constexpr uint8_t kFxGate = 20;

enum Order : uint8_t
{
    orderUp,
    orderDown,
    orderUpDown,
    orderDownUp,
    orderConverge,
    orderDiverge,
    orderRandom,
    // 1.2's, after 1.1's so a stored order keeps its meaning. The Order list shows them in its own order: orderAt()
    orderUpDnUp,
    orderDnUpDn,
    orderSkip,
    orderLoPedal,
    orderHiPedal,
    kOrders
};

// Chord::inversion: 0-3 the inversions (up to 5 kept, as 1.1), then the two voicings that move the chord by
// octaves (1.2). 1.1 reads them as Root. A chord of the user's own notes is never voiced.
constexpr uint8_t kNearRoot = 6; // root position, the lowest note as near Root (Key & Timing) as it can be
constexpr uint8_t kSmooth = 7;   // the inversion and octave that move least from the chord before
constexpr uint8_t kMaxRepeat = 8;
constexpr uint16_t kMaxSeed = 999;

// Chord types, as stored: 7 stacked in the scale, CE's MIDI Chord shapes 1-29 (chordDef, by value), then the
// user's own notes. The scale's Sus2 and Sus4 (4 and 5) are gone: an old record's become CE's shapes of those
// names (clamp). The Type list has its own order: typeAt().
constexpr uint8_t kScaleTypes = 7;
constexpr uint8_t kShapeTypes = 29;
constexpr uint8_t kOwnType = kScaleTypes + kShapeTypes;
constexpr uint8_t kTypes = kOwnType + 1;
constexpr uint8_t kTypeRows = kTypes - 2; // the Type list: Custom, the 5 scale types, CE's 29 shapes
constexpr uint8_t kMaxNotes = 6;          // a chord's
constexpr int8_t kNoOwn = -128;           // no note in Chord::own

// Time: 13 note lengths, then 1/bar .. 16/bar
constexpr uint8_t kDivisions = 13;
constexpr uint8_t kPerBar = 16;
constexpr uint8_t kTimes = kDivisions + kPerBar;

enum Place : uint8_t
{
    placeExact,
    placeSnap
};

// Project Settings' Rests and ties: a rest or tie uses up its note of the order (Mute note), or the
// next note that plays takes it (Move note)
enum Rests : uint8_t
{
    restsMute,
    restsMove
};

// Where Chords and Rhythm came from: the project's own, a ready-made one, or the library's
constexpr uint8_t kCustom = 0;
constexpr uint8_t kProgressions = 24;   // ready-made, 1-24
constexpr uint8_t kSavedProgression = kProgressions + 1;
constexpr uint8_t kRhythms = 12;        // ready-made, 1-12
constexpr uint8_t kSavedRhythm = kRhythms + 1;

struct Chord
{
    uint8_t degree = 1;    // 1-based scale degree, 1 .. the scale's notes
    uint8_t type = 0;      // 0 .. kTypes - 1
    uint8_t inversion = 0; // 0 .. notes - 1, kNearRoot, kSmooth
    uint8_t steps = 16;    // 1 .. kMaxSteps
    uint8_t order = 0;     // 0 Same (Note Order's All), else 1 + Order
    uint8_t start = 0;     // the note of the order's cycle it starts on, 0-based
    // The user's own notes, in semitones from the degree's note, low to high, then kNoOwn. They play with type
    // kOwnType, and are kept under another type until the chord's notes are edited again.
    int8_t own[kMaxNotes] = { kNoOwn, kNoOwn, kNoOwn, kNoOwn, kNoOwn, kNoOwn };
};

struct Settings
{
    uint8_t root = 48;          // C4 (CE's C0 is 0)
    uint8_t scale = 1;          // CE's scaleDef index
    uint8_t chords = 1;         // kCustom, 1 .. kProgressions, kSavedProgression
    uint8_t octaves = 1;        // 1-4
    uint8_t order = orderUp;
    uint8_t time = 0;           // 0 .. kTimes - 1
    uint8_t gate = 50;          // 5 .. 100 in 5s, kHold
    uint8_t velocity = 0;       // 0 = Inst, 1-100
    uint8_t rhythm = 1;         // kCustom, 1 .. kRhythms, kSavedRhythm
    uint8_t place = placeExact;
    uint8_t page = 0;           // the page Arp Fill opens on
    uint16_t seed = 1;          // Random's
    uint8_t barLength = 0;      // 0 = the metronome's bar, else 1 .. kMaxBarLength steps
    uint8_t chordCount = 1;     // 1 .. kMaxChords
    Chord chord[kMaxChords];
    uint8_t rhythmLength = 1;   // 1 .. kMaxRhythm
    uint8_t level[kMaxRhythm] = { 100 };
    uint8_t instrument[kMaxRhythm] = {}; // 0 = the fill's instrument, else CE's instrument + 1
    char chordsName[kNameSize] = {};  // the saved progression's, with chords kSavedProgression
    char rhythmName[kNameSize] = {};  // the saved rhythm's, with rhythm kSavedRhythm
    uint8_t rests = restsMute;  // Project Settings' Rests and ties
    uint8_t fx[kMaxRhythm] = {};      // each rhythm step's FX, CE's number: kFxNone = none
    uint8_t fxValue[kMaxRhythm] = {}; // and its value, as CE stores it
    uint8_t inversionAll = 0;   // Edit Chord's All: what every chord was last set to, and what new progressions take
    uint8_t repeat = 1;         // each note of the order 1 .. kMaxRepeat times
};

// ---- the rules ---------------------------------------------------------------------------------

// A scale's notes as semitones above the root, from CE's scaleDef mask. Chromatic (every bit)
// stacks chords as Major. Returns how many (up to 12).
uint8_t scaleSteps(uint16_t mask, uint8_t* out);

// A chord's notes, low to high, none twice. Returns how many (1 to kMaxNotes). Near root and Smooth are root
// position here: voicedTones() moves them.
uint8_t chordTones(uint8_t root, uint8_t scale, const Chord& chord, int16_t* out);

// Every chord's notes as it plays them: Near root and Smooth applied, in the progression's order (Smooth leads
// from the chord before). out[i] has count[i] notes, low to high.
void voiceAll(const Settings& s, int16_t (*out)[kMaxNotes], uint8_t* count);
// Chord i's (0 .. chordCount - 1). Returns how many.
uint8_t voicedTones(const Settings& s, uint8_t i, int16_t* out);

// The order's cycle over the chord's notes in `octaves` octaves (in 0-127). Returns its length
// (6 notes in 4 octaves, Up-Down: 46).
constexpr uint8_t kMaxCycle = 46;
uint8_t cycle(const int16_t* tones, uint8_t count, uint8_t octaves, uint8_t order, int8_t* out);

// The interval between notes, in steps, as num / den.
struct Interval
{
    uint16_t num;
    uint16_t den;
};
Interval interval(uint8_t time, uint8_t barSteps);

// Whether a Time can be used: every interval is at least a step, so N/bar needs N <= the bar.
bool timeAvailable(uint8_t time, uint8_t barSteps);

// The m that starts a note `want` microsteps late (1-47), by CE's map(m + 1, 0, 100, 1, 48):
// the smallest m that reaches it. -1 for 0.
int8_t micromoveFor(uint8_t want);

// The Gate Length FX value that ends a note `want` microsteps after it starts (0-47), by CE's
// mapClamped(v, 0, 100, 0, 47): the smallest that reaches it.
uint8_t gateFxFor(uint8_t want);

// The values CE gives an FX. False for one its list doesn't have (Break pattern among them). On the unit it
// asks CE's sequencer (arpfillCe.cpp), in the host tests a copy of its figures.
bool fxRange(uint8_t type, uint8_t& min, uint8_t& max);

// An FX that can go on an OFF step without changing the OFF: Off, Tempo, Swing, Panning, Micro-tune, the
// sends and CC/Macro a-f. Chance could skip the OFF, Random Note makes a note of it.
bool fxWithOff(uint8_t type);

// Whether a rhythm step has an FX.
bool hasFx(const Settings& s);

// What one step gets. -1 in micromove, volume or gate: nothing. A rest's or a tie's FX is on a step with no
// note, or on an OFF.
constexpr int8_t kNoteEmpty = -1;
constexpr int8_t kNoteOff = -4; // CE's STEP_NOTE_OFF_DEFAULT
struct Written
{
    int8_t note = kNoteEmpty;
    int8_t micromove = -1;
    int8_t volume = -1;
    int8_t gate = -1;
    int16_t instrument = -1; // the rhythm step's own instrument, or -1: the fill's
    uint8_t fx = kFxNone;    // the rhythm step's FX, for FX 2
    uint8_t fxValue = 0;
};

// The arp of s in a region of `length` steps (1-kMaxSteps), with a bar of barSteps steps (CE's
// metronome bar when s.barLength is 0). out has `length` entries, all set. Returns the notes
// written (OFF steps not counted).
uint8_t fill(const Settings& s, uint8_t length, uint8_t barSteps, Written* out);

// The bar Arp Fill uses: s.barLength, or the metronome's when it's 0.
inline uint8_t barSteps(const Settings& s, uint8_t metronomeSteps)
{
    return s.barLength ? s.barLength : metronomeSteps;
}

// ---- the ready-made progressions and rhythms ---------------------------------------------------

// n is 1 .. kProgressions: its chords into s (count, each chord's degree, type and Steps from its
// bars), Order Same and Start 0. Names: progressionName(n).
void loadProgression(Settings& s, uint8_t n, uint8_t barSteps);
const char* progressionName(uint8_t n); // 0 is "Custom"

// n is 1 .. kRhythms.
void loadRhythm(Settings& s, uint8_t n);
const char* rhythmName(uint8_t n); // 0 is "Custom"

// Time's names: Fractions (1/12, 3/16) or, with noteNames, Triplet, dotted (1/8T, 1/8D).
const char* timeName(uint8_t time, bool noteNames);

// The Order list's names, and a chord's ("Same", then these).
const char* orderName(uint8_t order); // a chord's order: 0 Same, else 1 + Order
const char* typeName(uint8_t type);

// The Order list (on All; a chord's has Same before it): the order on a row (0 .. kOrders - 1), and the row of one.
uint8_t orderAt(uint8_t row);
uint8_t orderRow(uint8_t order);

// Random's generator start for a Seed: seed 1 is 1.1's run, the others are mixed (raw small seeds start with
// long runs of one pick).
uint32_t seedStart(uint16_t seed);

// Edit Chord's All: every chord but those of the user's own notes takes this inversion or voicing.
void setInversionAll(Settings& s, uint8_t inversion);

// The Type list: the type on a row (0 .. kTypeRows - 1), and the row of a type.
uint8_t typeAt(uint8_t row);
uint8_t typeRow(uint8_t type);

// ---- edits on the Chords and Edit Chord pages --------------------------------------------------

// A type for chord i. Custom takes the notes it had as Custom before or, the first time, the notes it has.
void setType(Settings& s, uint8_t i, uint8_t type);

// A note into chord i's notes or, if it's there, out of them: the chord is then Custom, in Root inversion, on
// exactly the notes it shows. False if it would be left with none, or with more than kMaxNotes.
bool toggleNote(Settings& s, uint8_t i, int16_t note);

// Add: a copy of chord i goes in after it. Delete: chord i goes. False when full or down to one.
bool addChord(Settings& s, uint8_t i);
bool deleteChord(Settings& s, uint8_t i);

// Every value back in its range (a damaged record or file, a scale with fewer notes).
void clamp(Settings& s);

// ---- the record and the library files ----------------------------------------------------------

// The two names are followed by Rests and ties, the chords' own notes, the rhythm steps' FX and their values,
// then All's inversion and Repeat. The size tells the older records apart: kRecordSizeV5 has no inversion for
// All and no Repeat, kRecordSizeV4 no FX, kRecordSizeV3 no own notes, kRecordSizeV2 names of 16 characters, and
// kRecordSizeV1 those and no Rests and ties (Mute note). Settings are written in the oldest size that holds
// them, so a project that uses nothing newer still opens with its settings in Arp Fill 1.0 and 1.1.
constexpr size_t kOldNameLength = 16;
constexpr size_t kRecordNamesAt = 15 + kMaxChords * 6 + 1 + 2 * kMaxRhythm;
constexpr size_t kRecordSizeV1 = kRecordNamesAt + 2 * kOldNameLength;
constexpr size_t kRecordSizeV2 = kRecordSizeV1 + 1;
constexpr size_t kRecordSizeV3 = kRecordNamesAt + 2 * (kNameSize - 1) + 1;
constexpr size_t kRecordSizeV4 = kRecordSizeV3 + kMaxChords * kMaxNotes;
constexpr size_t kRecordSizeV5 = kRecordSizeV4 + 2 * kMaxRhythm;
constexpr size_t kRecordSize = kRecordSizeV5 + 2;
size_t encode(const Settings& s, uint8_t* out); // out: kRecordSize bytes. Returns how many are used
bool decode(const uint8_t* data, size_t length, Settings& s); // one of the six sizes

// A library file: magic, version, a spare byte, then the progression (count, chords, their own notes) or the
// rhythm (length, levels, instruments, FX and their values). A version 1 progression has no own notes, and a
// version 1 rhythm no FX: one without any is still written so, for Arp Fill 1.0. A chord's Near root or Smooth is
// in its inversion byte. A progression with neither, as every one before 1.2 is, puts its Root chords on
// inversionAll when it's read: decodeChords().
constexpr size_t kChordsFileSizeV1 = 4 + 1 + 1 + 1 + kMaxChords * 6;
constexpr size_t kChordsFileSize = kChordsFileSizeV1 + kMaxChords * kMaxNotes;
constexpr size_t kRhythmFileSizeV1 = 4 + 1 + 1 + 1 + 2 * kMaxRhythm;
constexpr size_t kRhythmFileSize = kRhythmFileSizeV1 + 2 * kMaxRhythm;
size_t encodeChords(const Settings& s, uint8_t* out);
bool decodeChords(const uint8_t* data, size_t length, Settings& s);
size_t encodeRhythm(const Settings& s, uint8_t* out); // out: kRhythmFileSize bytes
bool decodeRhythm(const uint8_t* data, size_t length, Settings& s);

// A name the card can take as a file name, 1-32 characters: everything CE's name keyboard types (letters,
// digits, space, - + @ .) and _. Spaces alone aren't a name.
bool validName(const char* name);

// A chord's numeral, as its box shows it: I..VII from the scale's own chord on its degree, lower case for a
// minor 3rd, "o" for diminished, "+" augmented, then the type's suffix (7, 9, 6, 5). CE's shapes add
// nothing, and a chord of the user's own notes is "Custom". out: at least 12 bytes.
void degreeName(uint8_t root, uint8_t scale, const Chord& chord, char* out, size_t size);

// ---- the unit's settings: Config > Mods > Arp Fill, in mods.cfg under kRecord -------------------

extern uint8_t timeNames; // 0 Fractions, 1 Triplet, dotted
uint8_t readTimeNames(const Store& config);
bool writeTimeNames(Store& config, uint8_t value);

// Config's lists
extern const char* const kTimeNamesTexts[2];
extern const char* const kBarLengthTexts[kMaxBarLength + 1]; // "Metronome", "1" .. "64"
extern const char* const kRestsTexts[2];                      // "Mute note", "Move note"
extern const char* const kPlaceTexts[2];                      // "Exact", "Snap"

// ---- the project's settings --------------------------------------------------------------------

// The open project's. A union so that it starts as zeros, in .bss: its defaults would put all of it in
// .data, whose end is a few bytes under the 2 KB boundary .bss starts on, and passing that costs 2 KB of
// DTCM. init() sets the defaults. Config's constant menu takes the members' addresses.
union SettingsStore
{
    uint8_t zero[sizeof(Settings)];
    Settings settings;
    constexpr SettingsStore() : zero{} {}
};
extern SettingsStore settingsStore;
static constexpr Settings& settings = settingsStore.settings;
void init(); // at boot, before any project is loaded

// The project's record into settings: the defaults if it has none or a damaged one, with root and
// scale from the project's (projectRoot in octave 4).
void load(const Store& store);
void setProjectKey(uint8_t root, uint8_t scale); // used by load's defaults
bool storeIfEdited(Store& store);

#ifndef MT_HOST_TEST
// ---- the Pattern screen (arpfillCe.cpp): main loop only ------------------------------------------

bool isOpen();                // also read in the audio interrupt (Sequencer::handleNoteOn)
void open();                  // page 3's Arp Fill button (edit mode)
void createControl();         // once, with the Pattern screen's controls (before its frame)
void redraw();                // CE asks for its Fill popup again (a view change)
void jog(int16_t value);      // the encoder
void arrow(int8_t x, int8_t y); // Left/Right (x), Up/Down (y)
void deleteKey();             // the Delete key: the page's Delete, or backspace on the name keyboard
void pad(uint8_t pad);
void close();                 // the screen stops or starts again: as Cancel
void beforePatternLoad();     // another pattern is about to come: as Cancel, and CE's screen again
void cardChanged();           // a project was opened, maybe from another card: the Library is read again
void* patternToSave(void* pattern); // a save while open: the pattern as it was, without the preview
void instrumentKey(uint8_t state); // the Instrument key: the Rhythm page's instrument list while it's held
void fxKey(uint8_t state);    // the FX1 or FX2 key: the Rhythm page's step FX, and CE's Fx list while it's held
void update(bool cardLent);   // mods::update
void timeNamesChanged();      // Config: mods.cpp saves mods.cfg
#endif

} // namespace arpfill
} // namespace mods

#endif // MT_HAS_ARPFILL

#endif /* MODS_ARPFILL_H_ */
