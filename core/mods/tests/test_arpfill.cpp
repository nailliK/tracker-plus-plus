// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for Arp Fill's rules (arpfill.h): the fill against vectors from the plan's model
// (tools/docs/arpfill_model.py, written by tools/docs/arpfill_vectors.py), CE's Micro-move and
// Gate Length formulas, the ready-made lists, Add and Delete, the record and the library files, and 1.2's
// voicings, orders, Repeat and seeds (docs/mt/ARPFILL_1_2_PLAN.md).
// Build and run with `make -C core/mods/tests`.

#include "arpfill.h"
#include "modsStore.h"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <string>

#include "arpfill_vectors.inc"

using namespace mods;
using namespace mods::arpfill;

namespace
{

int failures = 0;
int checks = 0;

void check(bool condition, const std::string& name)
{
    checks++;
    if (!condition)
    {
        failures++;
        printf("FAIL %s\n", name.c_str());
    }
}

// ---- the model's vectors -----------------------------------------------------------------------

void testVectors()
{
    const int16_t* p = kVectors;
    int n = 0;
    int bad = 0;
    while (*p != -32768)
    {
        Settings s;
        s.root = static_cast<uint8_t>(*p++);
        s.scale = static_cast<uint8_t>(*p++);
        s.octaves = static_cast<uint8_t>(*p++);
        s.order = static_cast<uint8_t>(*p++);
        s.time = static_cast<uint8_t>(*p++);
        s.gate = static_cast<uint8_t>(*p++);
        s.velocity = static_cast<uint8_t>(*p++);
        s.place = static_cast<uint8_t>(*p++);
        s.seed = static_cast<uint16_t>(*p++);
        s.rests = static_cast<uint8_t>(*p++);
        s.repeat = static_cast<uint8_t>(*p++);
        uint8_t bar = static_cast<uint8_t>(*p++);
        uint8_t length = static_cast<uint8_t>(*p++);
        s.chordCount = static_cast<uint8_t>(*p++);
        for (uint8_t c = 0; c < s.chordCount; c++)
        {
            s.chord[c].degree = static_cast<uint8_t>(*p++);
            s.chord[c].type = static_cast<uint8_t>(*p++);
            s.chord[c].inversion = static_cast<uint8_t>(*p++);
            s.chord[c].steps = static_cast<uint8_t>(*p++);
            s.chord[c].order = static_cast<uint8_t>(*p++);
            s.chord[c].start = static_cast<uint8_t>(*p++);
            for (int8_t& n : s.chord[c].own)
            {
                n = static_cast<int8_t>(*p++);
            }
        }
        s.rhythmLength = static_cast<uint8_t>(*p++);
        for (uint8_t i = 0; i < s.rhythmLength; i++)
        {
            s.level[i] = static_cast<uint8_t>(*p++);
        }
        for (uint8_t i = 0; i < s.rhythmLength; i++)
        {
            s.instrument[i] = static_cast<uint8_t>(*p++);
        }
        for (uint8_t i = 0; i < s.rhythmLength; i++)
        {
            s.fx[i] = static_cast<uint8_t>(*p++);
            s.fxValue[i] = static_cast<uint8_t>(*p++);
        }
        Written want[kMaxSteps];
        int16_t count = *p++;
        for (int16_t i = 0; i < count; i++)
        {
            int16_t step = *p++;
            want[step].note = static_cast<int8_t>(*p++);
            want[step].micromove = static_cast<int8_t>(*p++);
            want[step].volume = static_cast<int8_t>(*p++);
            want[step].gate = static_cast<int8_t>(*p++);
            want[step].instrument = *p++;
            want[step].fx = static_cast<uint8_t>(*p++);
            want[step].fxValue = static_cast<uint8_t>(*p++);
        }
        Written got[kMaxSteps];
        fill(s, length, bar, got);
        for (uint8_t i = 0; i < length; i++)
        {
            const Written& a = got[i];
            const Written& b = want[i];
            if (a.note != b.note || a.micromove != b.micromove || a.volume != b.volume || a.gate != b.gate ||
                a.instrument != b.instrument || a.fx != b.fx || a.fxValue != b.fxValue)
            {
                if (bad < 5)
                {
                    printf("  vector %d step %d: got note %d m %d V %d q %d i %d FX %d %d, "
                           "model note %d m %d V %d q %d i %d FX %d %d\n",
                           n, i, a.note, a.micromove, a.volume, a.gate, a.instrument, a.fx, a.fxValue, b.note,
                           b.micromove, b.volume, b.gate, b.instrument, b.fx, b.fxValue);
                }
                bad++;
                break;
            }
        }
        n++;
    }
    check(n == 900, "900 vectors read: 300 without FX, 300 with, 300 with 1.2's orders, voicings, Repeat and seeds");
    check(bad == 0, "every vector writes what the model writes (" + std::to_string(bad) + " differ)");
}

// ---- CE's formulas -----------------------------------------------------------------------------

void testFormulas()
{
    bool ok = true;
    for (uint8_t want = 1; want <= 47; want++)
    {
        int8_t m = micromoveFor(want);
        int got = 1 + (m + 1) * 47 / 100; // CE: map(m + 1, 0, 100, 1, 48)
        int before = m > 0 ? 1 + m * 47 / 100 : 0;
        ok = ok && got >= want && got - want <= 1 && before < want;
    }
    check(ok, "Micro-move: each delay 1-47 by the smallest m, within 1 microstep");
    check(micromoveFor(0) == -1, "Micro-move: no delay is no m");
    ok = true;
    for (uint8_t want = 0; want <= 47; want++)
    {
        uint8_t v = gateFxFor(want);
        int got = v * 47 / 100; // CE: mapClamped(v, 0, 100, 0, 47)
        ok = ok && got >= want && got - want <= 1 && (v == 0 || (v - 1) * 47 / 100 < want);
    }
    check(ok, "Gate Length: each length 0-47 by the smallest value, within 1 microstep");
    check(gateFxFor(24) == 52, "Gate 50% at 1/16 is q 52");
}

// ---- times, names and lists --------------------------------------------------------------------

void testTimes()
{
    Interval i = interval(0, 16);
    check(i.num == 1 && i.den == 1, "1/16 is a step");
    i = interval(1, 16);
    check(i.num == 4 && i.den == 3, "1/12 is 4/3 steps");
    i = interval(9, 16);
    check(i.num == 6 && i.den == 1, "3/8 is 6 steps");
    i = interval(kDivisions + 4, 16);
    check(i.num == 16 && i.den == 5, "5/bar is 16/5 steps at a 16-step bar");
    i = interval(kDivisions + 4, 12);
    check(i.num == 12 && i.den == 5, "5/bar is 12/5 steps at a 12-step bar");
    check(timeAvailable(kDivisions + 15, 16) && !timeAvailable(kDivisions + 15, 12) &&
            timeAvailable(kDivisions + 11, 12),
          "N/bar only up to the bar's steps");
    bool atLeastAStep = true;
    for (uint8_t bar = 1; bar <= kMaxBarLength; bar++)
    {
        for (uint8_t t = 0; t < kTimes; t++)
        {
            if (timeAvailable(t, bar))
            {
                Interval iv = interval(t, bar);
                atLeastAStep = atLeastAStep && iv.num >= iv.den;
            }
        }
    }
    check(atLeastAStep, "every Time that can be used is at least a step: one note a step");
    check(strcmp(timeName(5, false), "3/16") == 0 && strcmp(timeName(5, true), "1/8D") == 0, "3/16 is 1/8D");
    check(strcmp(timeName(9, false), "3/8") == 0 && strcmp(timeName(9, true), "1/4D") == 0, "3/8 is 1/4D");
    check(strcmp(timeName(7, true), "5/16") == 0, "5/16 has no note name");
    check(strcmp(timeName(kDivisions + 4, true), "5/bar") == 0, "5/bar either way");
    check(strcmp(typeName(0), "Triad") == 0 && strcmp(typeName(kScaleTypes + 4), "Maj") == 0 &&
            strcmp(typeName(kScaleTypes + 23), "Maj7") == 0 && strcmp(typeName(kOwnType), "Custom") == 0,
          "type names: names, not CE's numbers");
    bool rows = true, old = false;
    for (uint8_t r = 0; r < kTypeRows; r++)
    {
        rows = rows && typeRow(typeAt(r)) == r && strlen(typeName(typeAt(r))) > 0;
        old = old || typeAt(r) == 4 || typeAt(r) == 5;
    }
    check(rows && !old && typeAt(0) == kOwnType && typeAt(1) == 0 && typeAt(kTypeRows - 1) == kOwnType - 1,
          "the Type list: Custom, Triad ... Sus4maj7, each once, without the scale's Sus2 and Sus4");
    check(strcmp(orderName(0), "Same") == 0 && strcmp(orderName(1 + orderRandom), "Random") == 0,
          "a chord's order names");
}

void testPresets()
{
    Settings s;
    loadProgression(s, 2, 16); // 1-5-6-4
    check(s.chordCount == 4 && s.chord[1].degree == 5 && s.chord[3].steps == 16 && s.chords == 2,
          "1-5-6-4: four chords of a bar");
    loadProgression(s, 10, 12); // Canon at a 12-step bar
    check(s.chordCount == 8 && s.chord[0].steps == 6, "Canon: half a bar each");
    loadProgression(s, 11, 32); // Blues 12 at a 32-step bar: 4 bars is 128
    check(s.chordCount == 7 && s.chord[0].steps == 128 && strcmp(typeName(s.chord[0].type), "Dom7") == 0,
          "Blues 12: 4 bars, capped at 128, on dominant 7ths");
    check(strcmp(progressionName(0), "Custom") == 0 && strcmp(progressionName(11), "Blues 12") == 0,
          "progression names");
    // a name of degrees is the chords' degrees, no name twice, and every progression but 1 fills a whole number of bars
    bool named = true, bars = true, single = true;
    for (uint8_t n = 1; n <= kProgressions; n++)
    {
        loadProgression(s, n, 16);
        const char* name = progressionName(n);
        uint16_t steps = 0;
        char degrees[2 * kMaxChords + 1] = {};
        for (uint8_t i = 0; i < s.chordCount; i++)
        {
            steps = static_cast<uint16_t>(steps + s.chord[i].steps);
            degrees[2 * i] = static_cast<char>('0' + s.chord[i].degree);
            degrees[2 * i + 1] = i + 1 < s.chordCount ? '-' : 0;
        }
        named = named && (name[1] == 'a' || name[1] == 'l' || strcmp(name, degrees) == 0); // Canon, Blues 12
        bars = bars && (n == 1 || steps == 64 || strcmp(name, "Blues 12") == 0);
        for (uint8_t other = 1; other < n; other++)
        {
            single = single && strcmp(name, progressionName(other)) != 0;
        }
    }
    check(named && single, "each progression's name is its chords' degrees, and no two are the same");
    check(bars, "each is 4 bars, but 1 and Blues 12");
    // 1-7-6-5 in A minor: Am G F E, the last one major though the scale's is minor; 1-3-5-4's D is major too
    s.root = 45;
    s.scale = 1;
    int16_t tones[kMaxNotes];
    loadProgression(s, 14, 16);
    const bool e = chordTones(s.root, s.scale, s.chord[3], tones) == 3 && tones[0] == 52 && tones[1] == 56 && tones[2] == 59;
    const bool g = chordTones(s.root, s.scale, s.chord[1], tones) == 3 && tones[0] == 55 && tones[1] == 59 && tones[2] == 62;
    loadProgression(s, 21, 16);
    const bool d = chordTones(s.root, s.scale, s.chord[3], tones) == 3 && tones[0] == 50 && tones[1] == 54 && tones[2] == 57;
    check(e && g && d, "in A minor 1-7-6-5 is Am G F E, and 1-3-5-4 ends on D major");
    loadRhythm(s, 12); // Euclid 7
    const uint8_t euclid7[] = { 100, 0, 0, 100, 0, 100, 0, 100, 0, 0, 100, 0, 100, 0, 100, 0 };
    check(s.rhythmLength == 16 && memcmp(s.level, euclid7, 16) == 0, "Euclid 7");
    loadRhythm(s, 2); // Accent 4
    check(s.rhythmLength == 4 && s.level[0] == 100 && s.level[1] == 60, "Accent 4");
    loadRhythm(s, 6); // Dotted
    check(s.rhythmLength == 3 && s.level[1] == kTie, "Dotted has a tie");
}

void testAddDelete()
{
    Settings s;
    loadProgression(s, 2, 16);
    s.chord[1].order = 1 + orderDown;
    check(addChord(s, 1) && s.chordCount == 5 && s.chord[2].degree == 5 && s.chord[2].order == 1 + orderDown &&
            s.chord[3].degree == 6 && s.chords == kCustom,
          "Add: a copy after it, the rest move up, Chords is Custom");
    check(deleteChord(s, 0) && s.chordCount == 4 && s.chord[0].degree == 5, "Delete: the rest move down");
    while (s.chordCount < kMaxChords)
    {
        addChord(s, 0);
    }
    check(!addChord(s, 0) && s.chordCount == kMaxChords, "Add at 8 chords does nothing");
    while (s.chordCount > 1)
    {
        deleteChord(s, 0);
    }
    check(!deleteChord(s, 0) && s.chordCount == 1, "Delete leaves at least 1 chord");
}

// ---- the record and the files ------------------------------------------------------------------

void testRecord()
{
    Settings s;
    loadProgression(s, 12, 16);
    loadRhythm(s, 7);
    s.instrument[2] = 5;
    s.chord[3].order = 3;
    s.chord[3].start = 2;
    s.chord[1].type = kOwnType;
    s.chord[1].own[0] = -12;
    s.chord[1].own[1] = 0;
    s.barLength = 12;
    s.seed = 0xBEEF;
    s.rests = restsMove;
    s.chords = kSavedProgression;
    strcpy(s.chordsName, "A verse of thirty-two characters");
    strcpy(s.rhythmName, "Funk 1");
    uint8_t buffer[kRecordSize];
    check(encode(s, buffer) == kRecordSizeV4, "with no FX, the record Arp Fill 1.0 reads");
    Settings d;
    s.fx[0] = kFxGate;
    s.fxValue[0] = 52;
    s.fx[31] = 4; // Chance
    s.fxValue[31] = 174;
    check(encode(s, buffer) == kRecordSizeV5, "with FX and nothing newer, the record Arp Fill 1.1 reads");
    check(decode(buffer, kRecordSizeV5, d), "the record decodes");
    uint8_t again[kRecordSize];
    encode(d, again);
    check(memcmp(buffer, again, kRecordSizeV5) == 0, "the record round trip");
    check(d.rests == restsMove, "Rests and ties round trip");
    check(kRecordSize == 307 && kRecordSizeV5 == 305 && kRecordSizeV4 == 241 && kRecordSizeV3 == 193 &&
            kRecordSizeV2 == 161 && kRecordSizeV1 == 160,
          "the six records' sizes");
    check(d.fx[0] == kFxGate && d.fxValue[0] == 52 && d.fx[31] == 4 && d.fxValue[31] == 174, "the steps' FX round trip");
    Settings before;
    check(decode(buffer, kRecordSizeV4, before) && !hasFx(before) && before.chord[1].own[0] == -12 &&
            before.instrument[2] == 5,
          "Arp Fill 1.0's record: the rest read, no FX");
    uint8_t damaged[kRecordSize];
    memcpy(damaged, buffer, sizeof(damaged));
    damaged[kRecordSizeV4 + 1] = 13;                  // Break pattern
    damaged[kRecordSizeV4 + 2] = 200;                 // no such FX
    damaged[kRecordSizeV4 + 3] = 14;                  // MIDI Chord 200: CE has 0-67
    damaged[kRecordSizeV4 + kMaxRhythm + 3] = 200;
    damaged[kRecordSizeV4 + 4] = 17;                  // Swing 0: CE has 25-75
    damaged[kRecordSizeV4 + kMaxRhythm + 5] = 9;      // a value with no FX
    check(decode(damaged, kRecordSizeV5, before) && before.fx[1] == kFxNone && before.fx[2] == kFxNone &&
            before.fx[3] == 14 && before.fxValue[3] == 67 && before.fxValue[4] == 25 && before.fxValue[5] == 0 &&
            before.fx[0] == kFxGate && before.fxValue[0] == 52,
          "a damaged record's FX: none that CE's list doesn't have, and values in CE's range");
    check(d.chord[1].type == kOwnType && d.chord[1].own[0] == -12 && d.chord[1].own[1] == 0 &&
            d.chord[1].own[2] == kNoOwn,
          "a chord's own notes round trip");
    // arpfill-diag13 and 14's record: no own notes. Its Sus2 and Sus4 are now CE's
    uint8_t v3[kRecordSizeV3];
    memcpy(v3, buffer, kRecordSizeV3);
    v3[15 + 6 * 0 + 1] = 4;
    v3[15 + 6 * 2 + 1] = 5;
    Settings was;
    check(decode(v3, kRecordSizeV3, was) && was.rests == restsMove && was.chord[0].type == kScaleTypes &&
            was.chord[2].type == kScaleTypes + 6 && strcmp(typeName(was.chord[0].type), "Sus2") == 0 &&
            strcmp(typeName(was.chord[2].type), "Sus4") == 0 && was.chord[1].type == 0,
          "a record from before own notes: the rest read, the scale's Sus2 and Sus4 as CE's, no empty Custom");
    check(strcmp(d.chordsName, "A verse of thirty-two characters") == 0 && strcmp(d.rhythmName, "Funk 1") == 0,
          "names of up to 32 characters round trip");
    // the records with 16-character names, as arpfill-diag12 and before wrote them
    uint8_t old[kRecordSizeV2] = {};
    memcpy(old, buffer, kRecordNamesAt);
    memcpy(old + kRecordNamesAt, "Sixteen letters.", kOldNameLength);
    memcpy(old + kRecordNamesAt + kOldNameLength, "Funk 1", 6);
    old[kRecordSizeV2 - 1] = restsMove;
    check(decode(old, kRecordSizeV2, d) && d.rests == restsMove && d.seed == 0xBEEF &&
            strcmp(d.chordsName, "Sixteen letters.") == 0 && strcmp(d.rhythmName, "Funk 1") == 0,
          "a record with 16-character names reads whole");
    check(decode(old, kRecordSizeV1, d) && d.rests == restsMute && d.seed == 0xBEEF &&
            strcmp(d.chordsName, "Sixteen letters.") == 0 && strcmp(d.rhythmName, "Funk 1") == 0,
          "a record from before Rests and ties: the rest read, Mute note");
    check(!decode(old, kRecordSizeV1 - 1, d) && !decode(buffer, kRecordSize - 1, d), "a short record is refused");
    buffer[kRecordSizeV3 - 1] = 7;
    check(decode(buffer, kRecordSizeV5, d) && d.rests == restsMute, "Rests and ties out of range: Mute note");
    buffer[kRecordSizeV3 - 1] = restsMove;
    buffer[0] = 200;   // root out of range
    buffer[5] = 99;    // time out of range
    decode(buffer, kRecordSizeV5, d);
    check(d.root == 48 && d.time == 0, "values out of range clamp");

    // the progression's number: saved is 255, whatever the list's length, and the first list's are put in their new places
    check(buffer[2] == 255 && d.chords == kSavedProgression, "a saved progression is 255 in the record");
    const char* const first[] = { "Custom", "1", "1-5-6-4", "1-6-4-5", "6-4-1-5", "1-4-5-4", "1-4-6-5", "2-5-1", "1-6-2-5",
                                  "1-6-3-7", "1-4-5-1", "1-7-6-7", "Canon", "Blues 12" };
    bool same = true;
    uint8_t had[kRecordSize];
    memcpy(had, buffer, sizeof(had));
    for (uint8_t n = 0; n < 14; n++)
    {
        had[2] = n;
        same = same && decode(had, kRecordSizeV3, d) && strcmp(progressionName(d.chords), first[n]) == 0;
    }
    had[2] = 14;
    check(same && decode(had, kRecordSizeV3, d) && d.chords == kSavedProgression,
          "a record from before keeps its progression's name");
    had[2] = kSavedProgression;
    check(decode(had, kRecordSizeV5, d) && d.chords == kCustom, "a ready-made number that isn't in the list reads as Custom");
    check(decode(buffer, kRecordSizeV5, d), "and the record reads again");
    // through mods.bin
    static uint8_t image[4096];
    Store store(image, sizeof(image), "MTM1");
    setProjectKey(62, 2); // D, Major
    settings = Settings{};
    load(store);
    check(settings.root == 50 && settings.scale == 2, "no record: the project's key, in octave 4");
    settings = s;
    check(storeIfEdited(store), "stored when edited");
    check(!storeIfEdited(store), "not stored again when unchanged");
    settings = Settings{};
    load(store);
    encode(settings, again);
    encode(s, buffer);
    check(memcmp(buffer, again, kRecordSizeV5) == 0, "load gives back what was stored");
    settings.fx[0] = settings.fx[31] = kFxNone;
    settings.fxValue[0] = settings.fxValue[31] = 0;
    uint16_t length = 0;
    uint8_t version = 0;
    check(storeIfEdited(store) && store.find(kRecord, &version, &length) != nullptr && length == kRecordSizeV4,
          "taking out the last FX is an edit, and leaves Arp Fill 1.0's record");
    check(!storeIfEdited(store), "and is stored once");
    load(store);
    check(!hasFx(settings), "and the FX are gone when it's read again");
}

// The user page's example: C E G up, 16 steps at 1/16, rhythm x - x x x _ - x x - x _ _ - x x
void testRests()
{
    Settings s;
    s.root = 48;   // C4
    s.scale = 2;   // Major
    s.gate = kHold;
    const uint8_t levels[16] = { 100, kRest, 100, 100, 100, kTie, kRest, 100, 100, kRest, 100, kTie, kTie, kRest, 100, 100 };
    s.rhythmLength = 16;
    memcpy(s.level, levels, 16);
    Written out[16];
    auto notes = [&](const char* name, const int8_t* want) {
        fill(s, 16, 16, out);
        bool same = true;
        for (uint8_t i = 0; i < 16; i++)
        {
            same = same && out[i].note == want[i];
        }
        check(same, name);
    };
    const int8_t C = 48, E = 52, G = 55, x = kNoteEmpty;
    const int8_t mute[16] = { C, x, G, C, E, x, x, E, G, x, E, x, x, x, G, C };
    const int8_t move[16] = { C, x, E, G, C, x, x, E, G, x, C, x, x, x, E, G };
    notes("Mute note: a rest or tie uses up its note", mute);
    s.rests = restsMove;
    notes("Move note: the next note that plays takes it", move);
}

void testFiles()
{
    Settings s;
    loadProgression(s, 8, 16);
    s.chord[2].start = 1;
    uint8_t file[kChordsFileSize];
    check(encodeChords(s, file) == kChordsFileSize, "a progression file's size");
    Settings d;
    check(decodeChords(file, kChordsFileSize, d) && d.chordCount == 4 && d.chord[2].start == 1 &&
            d.chord[1].degree == 6,
          "a progression file round trip");
    toggleNote(s, 0, 70);
    encodeChords(s, file);
    check(decodeChords(file, kChordsFileSize, d) && d.chord[0].type == kOwnType &&
            memcmp(d.chord[0].own, s.chord[0].own, kMaxNotes) == 0,
          "a progression file keeps a chord's own notes");
    uint8_t v1[kChordsFileSizeV1];
    memcpy(v1, file, sizeof(v1));
    v1[4] = 1;
    v1[7 + 1] = 5; // chord 1's type: the scale's Sus4
    check(decodeChords(v1, sizeof(v1), d) && d.chordCount == 4 && d.chord[0].type == kScaleTypes + 6 &&
            d.chord[0].own[0] == kNoOwn,
          "a file from before own notes reads, without another chord's notes");
    check(!decodeChords(file, kChordsFileSizeV1, d), "a new file cut to the old size is refused");
    file[0] = 'X';
    check(!decodeChords(file, kChordsFileSize, d), "a wrong magic is refused");
    check(!decodeChords(file, kChordsFileSize - 1, d), "a short file is refused");

    loadRhythm(s, 9);
    s.instrument[0] = 3;
    uint8_t rfile[kRhythmFileSize];
    d.fx[4] = 4;
    check(encodeRhythm(s, rfile) == kRhythmFileSizeV1 && rfile[4] == 1, "with no FX, the rhythm file Arp Fill 1.0 reads");
    check(decodeRhythm(rfile, kRhythmFileSizeV1, d) && d.rhythmLength == 16 && d.instrument[0] == 3 && !hasFx(d),
          "a rhythm file round trip, and the rhythm before it leaves no FX");
    s.fx[15] = 8; // CC/Macro a
    s.fxValue[15] = 127;
    check(encodeRhythm(s, rfile) == kRhythmFileSize && rfile[4] == 2 && kRhythmFileSize == 135 &&
            kRhythmFileSizeV1 == 71,
          "with FX, a version 2 rhythm file");
    check(decodeRhythm(rfile, kRhythmFileSize, d) && d.rhythmLength == 16 && d.instrument[0] == 3 && d.fx[15] == 8 &&
            d.fxValue[15] == 127,
          "a rhythm file with FX round trip");
    check(!decodeRhythm(rfile, kRhythmFileSizeV1, d), "a version 2 file cut to the old size is refused");
    rfile[4] = 1;
    check(!decodeRhythm(rfile, kRhythmFileSize, d), "and one that says version 1");
    rfile[4] = 9;
    check(!decodeRhythm(rfile, kRhythmFileSize, d), "an unknown version is refused");
    loadRhythm(d, 1);
    check(!hasFx(d), "a ready-made rhythm has no FX");

    check(validName("Verse") && validName("Chorus A") && validName("a-b_c 1") && validName("A.B") &&
            validName("me@home") && validName("1+1") && validName(" lead") &&
            validName("12345678901234567890123456789012"),
          "names that work: what CE's keyboard types, up to 32 characters");
    check(!validName("") && !validName("  ") && !validName("a/b") && !validName("a:b") && !validName("a*") &&
            !validName("123456789012345678901234567890123"),
          "names that don't: empty, only spaces, characters a file name can't have, 33 characters");
}

// ---- 1.2: voicing, orders, Repeat, seeds -------------------------------------------------------

bool tonesAre(const Settings& s, uint8_t i, std::initializer_list<int16_t> want)
{
    int16_t got[kMaxNotes];
    const uint8_t n = voicedTones(s, i, got);
    if (n != want.size())
    {
        return false;
    }
    uint8_t k = 0;
    for (int16_t w : want)
    {
        if (got[k++] != w)
        {
            return false;
        }
    }
    return true;
}

// The plan's section 1 table: 1-5-6-7 in A minor, Root A3
void testVoicing()
{
    Settings s;
    s.root = 45;
    s.scale = 1;
    check(strcmp(progressionName(15), "1-5-6-7") == 0, "ready-made 15 is 1-5-6-7");
    loadProgression(s, 15, 16);
    check(tonesAre(s, 0, { 45, 48, 52 }) && tonesAre(s, 1, { 52, 55, 59 }) && tonesAre(s, 2, { 53, 57, 60 }) &&
            tonesAre(s, 3, { 55, 59, 62 }),
          "every chord on Root: A3 C4 E4, E4 G4 B4, F4 A4 C5, G4 B4 D5, as 1.1");
    setInversionAll(s, kNearRoot);
    check(s.inversionAll == kNearRoot && s.chord[0].inversion == kNearRoot && s.chord[3].inversion == kNearRoot,
          "All on Near root sets every chord");
    check(tonesAre(s, 0, { 45, 48, 52 }) && tonesAre(s, 1, { 40, 43, 47 }) && tonesAre(s, 2, { 41, 45, 48 }) &&
            tonesAre(s, 3, { 43, 47, 50 }),
          "Near root: A3 C4 E4, E3 G3 B3, F3 A3 C4, G3 B3 D4");
    setInversionAll(s, kSmooth);
    check(tonesAre(s, 0, { 45, 48, 52 }) && tonesAre(s, 1, { 43, 47, 52 }) && tonesAre(s, 2, { 45, 48, 53 }) &&
            tonesAre(s, 3, { 43, 47, 50 }),
          "Smooth: A3 C4 E4, G3 B3 E4, A3 C4 F4, G3 B3 D4");
    Settings near;
    near.root = 45;
    near.scale = 1;
    near.chord[0].degree = 4; // iv, D4 F4 A4: D4 is 5 above Root, D3 7 below
    near.chord[0].inversion = kNearRoot;
    check(tonesAre(near, 0, { 50, 53, 57 }), "Near root: the nearest octave, here the one it's in");
    near.root = 48;
    near.scale = 4; // Lyd Maj: its iv is F#4 A4 C5, 6 above C4, and F#3 6 below
    check(tonesAre(near, 0, { 42, 45, 48 }), "exactly 6 semitones either way goes down");

    // A chord changed by itself: the next Smooth chord leads from it
    s.chord[1].inversion = 0; // E4 G4 B4
    check(tonesAre(s, 1, { 52, 55, 59 }) && tonesAre(s, 2, { 53, 57, 60 }),
          "a Smooth chord after a Root one leads from it");
    // The pads: the chord becomes Custom on the notes it plays, voiced
    s.chord[1].inversion = kSmooth;
    check(toggleNote(s, 1, 50) && s.chord[1].type == kOwnType && s.chord[1].inversion == 0 &&
            tonesAre(s, 1, { 43, 47, 50, 52 }),
          "a pad on a Smooth chord: Custom from G3 B3 E4, with D4 added, where it was heard");
    setInversionAll(s, kNearRoot);
    check(s.chord[1].inversion == 0 && tonesAre(s, 1, { 43, 47, 50, 52 }), "All doesn't move a chord of your own notes");
    s.chord[1].inversion = kSmooth;
    clamp(s);
    check(s.chord[1].inversion == 0, "nor does a damaged record");
    Settings t;
    t.root = 45;
    t.scale = 1;
    loadProgression(t, 15, 16);
    setInversionAll(t, kSmooth);
    setType(t, 2, kOwnType);
    check(t.chord[2].type == kOwnType && t.chord[2].inversion == 0 && tonesAre(t, 2, { 45, 48, 53 }),
          "Type Custom on a Smooth chord: the notes it played, A3 C4 F4");

    // All and the progressions
    Settings u;
    u.inversionAll = kSmooth;
    loadProgression(u, 2, 16);
    bool all = true;
    for (uint8_t i = 0; i < u.chordCount; i++)
    {
        all = all && u.chord[i].inversion == kSmooth;
    }
    check(all, "a ready-made progression takes All's voicing");
    check(addChord(u, 1) && u.chord[2].inversion == kSmooth, "Add Chord copies the voicing");
    // A Library progression: one from before voicing puts its Root chords on All; one with a voicing is as saved
    Settings v;
    loadProgression(v, 2, 16);
    v.chord[1].inversion = 1;
    v.chord[2].type = kOwnType;
    v.chord[2].own[0] = 0;
    uint8_t file[kChordsFileSize];
    encodeChords(v, file);
    Settings w;
    w.inversionAll = kNearRoot;
    check(decodeChords(file, kChordsFileSize, w) && w.chord[0].inversion == kNearRoot && w.chord[1].inversion == 1 &&
            w.chord[2].inversion == 0 && w.chord[3].inversion == kNearRoot && w.chord[5].inversion == 0,
          "a progression saved before 1.2: its Root chords take All, 1st and Custom stay");
    v.chord[3].inversion = kSmooth;
    encodeChords(v, file);
    check(decodeChords(file, kChordsFileSize, w) && w.chord[0].inversion == 0 && w.chord[3].inversion == kSmooth,
          "a progression saved with a voicing reads as saved");
    Settings x;
    x.chord[0].inversion = 4;
    x.chord[1].inversion = kNearRoot;
    x.chord[2].inversion = kSmooth;
    x.chord[3].inversion = kSmooth + 1;
    x.inversionAll = 5;
    x.repeat = kMaxRepeat + 1;
    clamp(x);
    check(x.chord[0].inversion == 4 && x.chord[1].inversion == kNearRoot && x.chord[2].inversion == kSmooth &&
            x.chord[3].inversion == 0 && x.inversionAll == 0 && x.repeat == 1,
          "clamp: the voicings kept, values past them Root, Repeat 1");
}

void testOrders()
{
    const char* const rows[kOrders] = { "Up",      "Down", "Up-Down",  "Down-Up",  "Up-Dn-Up", "Dn-Up-Dn",
                                        "Converge", "Diverge", "Skip", "Lo pedal", "Hi pedal", "Random" };
    bool named = true;
    bool back = true;
    for (uint8_t row = 0; row < kOrders; row++)
    {
        named = named && strcmp(orderName(1 + orderAt(row)), rows[row]) == 0;
        back = back && orderRow(orderAt(row)) == row;
    }
    check(named, "the Order list's rows, in the plan's order, each with its stored value's name");
    check(back, "orderRow undoes orderAt");
    check(orderAt(0) == orderUp && orderAt(6) == orderConverge && orderAt(11) == orderRandom && orderRandom == 6,
          "1.1's stored values are kept");
    check(strcmp(orderName(0), "Same") == 0 && strcmp(orderName(kOrders), "Hi pedal") == 0, "a chord's order names");
    const int16_t ceg[3] = { 48, 52, 55 };
    auto is = [&](uint8_t order, uint8_t octaves, std::initializer_list<int8_t> want) {
        int8_t out[kMaxCycle];
        const uint8_t n = cycle(ceg, 3, octaves, order, out);
        if (n != want.size())
        {
            return false;
        }
        uint8_t k = 0;
        for (int8_t w : want)
        {
            if (out[k++] != w)
            {
                return false;
            }
        }
        return true;
    };
    const int8_t C = 48, E = 52, G = 55, C2 = 60, E2 = 64, G2 = 67;
    check(is(orderUpDnUp, 1, { E, G, E, C }) && is(orderUpDnUp, 2, { C2, E2, G2, E2, C2, G, E, C, E, G }),
          "Up-Dn-Up: E G E C, and in two octaves");
    check(is(orderDnUpDn, 1, { E, C, E, G }) && is(orderDnUpDn, 2, { C2, G, E, C, E, G, C2, E2, G2, E2 }),
          "Dn-Up-Dn: E C E G, and in two octaves");
    check(is(orderSkip, 1, { C, G, E }) && is(orderSkip, 2, { C, G, E2, E, C2, G2 }), "Skip: C G E, and in two octaves");
    check(is(orderLoPedal, 1, { C, E, C, G }) && is(orderLoPedal, 2, { C, E, C, G, C, C2, C, E2, C, G2 }),
          "Lo pedal: C E C G, and in two octaves");
    check(is(orderHiPedal, 1, { C, G, E, G }) && is(orderHiPedal, 2, { C, G2, E, G2, G, G2, C2, G2, E2, G2 }),
          "Hi pedal: C G E G, and in two octaves");
    const int16_t six[6] = { 48, 49, 50, 51, 52, 53 };
    uint8_t longest = 0;
    for (uint8_t o = 0; o < kOrders; o++)
    {
        int8_t out[kMaxCycle + 8];
        const uint8_t n = cycle(six, 6, 4, o, out);
        longest = n > longest ? n : longest;
    }
    check(longest == kMaxCycle, "6 notes in 4 octaves: the longest loop is still kMaxCycle (46)");
    const int16_t one[1] = { 48 };
    int8_t out[4];
    check(cycle(one, 1, 1, orderLoPedal, out) == 1 && cycle(one, 1, 1, orderHiPedal, out) == 1 &&
            cycle(one, 1, 1, orderUpDnUp, out) == 1,
          "one note: a loop of one");
}

void testRepeatAndSeed()
{
    Settings s;
    s.root = 48;
    s.scale = 2;
    s.gate = kHold;
    s.repeat = 2;
    Written out[16];
    fill(s, 8, 16, out);
    const int8_t C = 48, E = 52, G = 55, x = kNoteEmpty;
    auto are = [&](std::initializer_list<int8_t> want) {
        uint8_t k = 0;
        for (int8_t w : want)
        {
            if (out[k++].note != w)
            {
                return false;
            }
        }
        return true;
    };
    check(are({ C, C, E, E, G, G, C, C }), "Repeat 2: C C E E G G C C");
    const uint8_t levels[4] = { 100, kRest, 100, 100 };
    s.rhythmLength = 4;
    memcpy(s.level, levels, 4);
    fill(s, 8, 16, out);
    check(are({ C, x, E, E, G, x, C, C }), "Repeat 2, Mute note: a rest uses up one of the repeats");
    s.rests = restsMove;
    fill(s, 8, 16, out);
    check(are({ C, x, C, E, E, x, G, G }), "Repeat 2, Move note: it doesn't");
    s.rests = restsMute;
    s.rhythmLength = 1;
    s.chord[0].start = 1;
    fill(s, 4, 16, out);
    check(are({ E, E, G, G }), "Repeat with Start: the chord starts on its Start note and repeats it");
    s.chord[0].start = 0;

    // Random with Repeat: each pick is played Repeat times
    s.chord[0].type = 1; // 7th: 4 notes
    s.order = orderRandom;
    s.repeat = 3;
    s.seed = 7;
    fill(s, 15, 16, out);
    bool held = true;
    bool moves = true;
    for (uint8_t k = 0; k < 15; k += 3)
    {
        held = held && out[k].note == out[k + 1].note && out[k].note == out[k + 2].note;
        moves = moves && (k == 0 || out[k].note != out[k - 1].note);
    }
    check(held && moves, "Random with Repeat 3: a new note every 3, the others repeat it");

    // Seeds
    check(seedStart(1) == 1 && seedStart(0) == 1, "seed 1 is 1.1's run");
    s.repeat = 1;
    int8_t runs[48][8];
    for (uint16_t seed = 1; seed <= 48; seed++)
    {
        s.seed = seed;
        fill(s, 8, 16, out);
        for (uint8_t k = 0; k < 8; k++)
        {
            runs[seed - 1][k] = out[k].note;
        }
    }
    bool differ = true;
    for (uint8_t a = 1; a < 48; a++)
    {
        for (uint8_t b = a + 1; b < 48; b++)
        {
            differ = differ && memcmp(runs[a], runs[b], 8) != 0;
        }
    }
    check(differ, "seeds 2 to 48 each give their own first 8 notes on a 4-note chord");
    uint8_t firstPick[4] = {};
    for (uint8_t a = 1; a < 48; a++)
    {
        const int8_t n = runs[a][1];
        firstPick[n == 48 ? 0 : n == 52 ? 1 : n == 55 ? 2 : 3]++;
    }
    check(firstPick[0] == 0 && firstPick[1] >= 8 && firstPick[2] >= 8 && firstPick[3] >= 8,
          "the first pick is spread over the three notes that aren't the one before");
}

void testRecordV12()
{
    Settings s;
    loadProgression(s, 15, 16);
    uint8_t buffer[kRecordSize];
    s.chord[2].inversion = kSmooth;
    check(encode(s, buffer) == kRecordSizeV4, "a chord's voicing alone: still Arp Fill 1.0's record");
    Settings d;
    check(decode(buffer, kRecordSizeV4, d) && d.chord[2].inversion == kSmooth, "and the voicing round trips");
    s.repeat = 3;
    check(encode(s, buffer) == kRecordSize, "Repeat: the 307-byte record, with no FX");
    check(decode(buffer, kRecordSize, d) && d.repeat == 3 && d.inversionAll == 0 && !hasFx(d), "Repeat round trips");
    s.repeat = 1;
    s.inversionAll = kNearRoot;
    s.fx[3] = kFxGate;
    s.fxValue[3] = 10;
    check(encode(s, buffer) == kRecordSize && decode(buffer, kRecordSize, d) && d.inversionAll == kNearRoot &&
            d.repeat == 1 && d.fx[3] == kFxGate && d.fxValue[3] == 10,
          "All's voicing and the FX round trip");
    s.inversionAll = 0;
    check(encode(s, buffer) == kRecordSizeV5, "back to the defaults: Arp Fill 1.1's record again");
    static uint8_t image[4096];
    Store store(image, sizeof(image), "MTM1");
    settings = s;
    settings.repeat = 4;
    check(storeIfEdited(store), "Repeat stored");
    settings.repeat = 1;
    uint16_t length = 0;
    uint8_t version = 0;
    check(storeIfEdited(store) && store.find(kRecord, &version, &length) != nullptr && length == kRecordSizeV5,
          "Repeat back to 1 is an edit, and leaves the shorter record");
    // 1.1's clamp read Near root and Smooth as Root
    check(kNearRoot > 5 && kSmooth > 5, "1.1 reads the voicings as Root (its clamp: over 5 is Root)");
}

// ---- rules worth a direct look -----------------------------------------------------------------

void testCases()
{
    // The user's example: G B D in its 2nd inversion (VII of A minor), Down, from its 2nd note
    Settings s;
    s.root = 45;
    s.scale = 1;
    s.chordCount = 1;
    s.chord[0] = Chord{ 7, 0, 2, 16, 1 + orderDown, 1 };
    s.gate = kHold;
    Written w[kMaxSteps];
    fill(s, 4, 16, w);
    check(w[0].note == 55 && w[1].note == 50 && w[2].note == 59 && w[3].note == 55,
          "Down from the 2nd note: G4 D4 B4 G4");

    // 5/bar on 16 steps: steps 0, 3, 6, 9, 12 with m -, 19, 38, 59, 78 (the plan's 6.2)
    s = Settings{};
    s.time = kDivisions + 4;
    s.gate = kHold;
    fill(s, 16, 16, w);
    check(w[0].micromove == -1 && w[3].micromove == 19 && w[6].micromove == 38 && w[9].micromove == 59 &&
            w[12].micromove == 78,
          "5/bar: the plan's steps and m");

    // Chords of 16, 8, 8, 32 fill 64 steps; the progression starts again after
    s = Settings{};
    s.chordCount = 4;
    s.chord[0] = Chord{ 1, 0, 0, 16 };
    s.chord[1] = Chord{ 2, 0, 0, 8 };
    s.chord[2] = Chord{ 3, 0, 0, 8 };
    s.chord[3] = Chord{ 4, 0, 0, 32 };
    s.gate = kHold;
    fill(s, 128, 16, w);
    check(w[0].note == 48 && w[16].note == 50 && w[24].note == 51 && w[32].note == 53 && w[64].note == 48,
          "Steps per chord, and the progression repeats");

    // A rest and a tie use up their note
    s = Settings{};
    s.rhythmLength = 4;
    s.level[0] = 100;
    s.level[1] = kRest;
    s.level[2] = kTie;
    s.level[3] = 100;
    s.gate = 100;
    fill(s, 4, 16, w);
    check(w[0].note == 48 && w[1].note == kNoteOff && w[2].note == kNoteEmpty && w[3].note == 48,
          "rests and ties use up their note: the 4th slot plays the 4th note of the cycle");
}

// A rhythm step's FX (docs/mt/ARPFILL_STEPFX_PLAN.md, section 3): x rest tie x at Gate 100
void testStepFx()
{
    Settings s;
    s.rhythmLength = 4;
    s.level[1] = kRest;
    s.level[2] = kTie;
    s.level[3] = 60;
    s.gate = 50;
    s.instrument[2] = 9;
    Written plain[8];
    fill(s, 8, 16, plain);
    Written w[8];
    bool notes = true, rests = true, offs = true, whole = true;
    for (uint8_t type = 1; type <= 45; type++)
    {
        uint8_t min = 0, max = 0;
        if (!fxRange(type, min, max))
        {
            whole = whole && type == 13; // Break pattern, the only gap
            continue;
        }
        for (uint8_t i = 0; i < 4; i++)
        {
            s.fx[i] = type;
            s.fxValue[i] = max;
        }
        fill(s, 8, 16, w); // gate 50: q on both notes, no OFF
        const Written& a = w[3];
        notes = notes && a.note == plain[3].note && a.fx == type && a.fxValue == max &&
                a.gate == (type == kFxGate ? -1 : plain[3].gate) && a.volume == (type == kFxVolume ? -1 : 60);
        rests = rests && w[1].note == kNoteEmpty && w[1].fx == type && w[1].instrument == -1 && w[1].gate == -1 &&
                w[2].note == kNoteEmpty && w[2].fx == type && w[2].fxValue == max && w[2].instrument == 8;
        s.gate = 100;
        s.fx[0] = kFxNone; // the first note plain, its OFF on the rest after it
        fill(s, 8, 16, w);
        const bool safe = fxWithOff(type);
        offs = offs && w[1].note == kNoteOff && w[1].fx == (safe ? type : kFxNone) &&
               w[1].fxValue == (safe ? max : 0);
        s.gate = 50;
    }
    check(whole, "44 FX, all but Break pattern");
    check(notes, "each FX on a note: in FX 2 beside Gate Length; Gate Length and Volume replace Arp Fill's own");
    check(rests, "each FX on a rest and a tie: on a step with no note, with the step's instrument");
    check(offs, "each FX where an OFF falls: only those that can't change the OFF");
    s.rhythmLength = 1;
    s.level[0] = 100;
    s.time = kDivisions + 4; // 5/bar: m on most notes
    s.fx[0] = kFxMicromove;
    s.fxValue[0] = 10;
    fill(s, 8, 16, w);
    check(w[3].note >= 0 && w[3].micromove == -1 && w[3].fx == kFxMicromove, "Micro-move replaces the step's timing");
    s.fx[0] = kFxGate;
    s.gate = 75; // past a step: an OFF, but for the step's own Gate Length
    fill(s, 8, 16, w);
    bool off = false;
    for (const Written& x : w)
    {
        off = off || x.note == kNoteOff;
    }
    check(!off, "a step's own Gate Length has no OFF after it");
}

// Edit Chord's Notes: the user's example, C E G without the E, and the rest of the rules
void testOwnNotes()
{
    Settings s;
    s.scale = 2; // Major on C4
    loadProgression(s, 2, 16);
    auto is = [&](std::initializer_list<int> want) {
        int16_t t[kMaxNotes];
        const uint8_t n = chordTones(s.root, s.scale, s.chord[0], t);
        bool same = n == want.size();
        uint8_t i = 0;
        for (int w : want)
        {
            same = same && i < n && t[i++] == w;
        }
        return same;
    };
    check(is({ 48, 52, 55 }) && toggleNote(s, 0, 52) && is({ 48, 55 }) && s.chord[0].type == kOwnType &&
            s.chords == kCustom,
          "the E taken out of C E G leaves C G, and Type and Chords read Custom");
    s.gate = kHold;
    Written w[kMaxSteps];
    fill(s, 4, 16, w);
    check(w[0].note == 48 && w[1].note == 55 && w[2].note == 48 && w[3].note == 55, "and the arp plays C G C G");
    check(toggleNote(s, 0, 52) && is({ 48, 52, 55 }), "pressed again, the E is back");
    check(toggleNote(s, 0, 36) && toggleNote(s, 0, 70) && toggleNote(s, 0, 83) && is({ 36, 48, 52, 55, 70, 83 }) &&
            !toggleNote(s, 0, 60) && is({ 36, 48, 52, 55, 70, 83 }),
          "notes below and above the chord, up to 6; a 7th is refused");
    int8_t c[kMaxCycle];
    int16_t t[kMaxNotes];
    const uint8_t n = chordTones(s.root, s.scale, s.chord[0], t);
    check(cycle(t, n, 4, orderUpDown, c) <= kMaxCycle, "6 notes in 4 octaves fit the longest order");
    s.chord[0].degree = 2;
    check(is({ 38, 50, 54, 57, 72, 85 }), "another Degree moves them all");
    s.chord[0].degree = 1;
    setType(s, 0, 0);
    check(is({ 48, 52, 55 }), "Triad is the triad again");
    setType(s, 0, kOwnType);
    check(is({ 36, 48, 52, 55, 70, 83 }), "back to Custom: the notes it had");
    for (int note : { 36, 52, 55, 70, 83 })
    {
        toggleNote(s, 0, static_cast<int16_t>(note));
    }
    check(is({ 48 }) && !toggleNote(s, 0, 48) && is({ 48 }), "the last note stays");

    s.chord[0] = Chord{};
    s.chord[0].inversion = 1; // E3 G3 C4
    check(is({ 40, 43, 48 }) && toggleNote(s, 0, 43) && is({ 40, 48 }) && s.chord[0].inversion == 0,
          "an inverted chord is edited as it shows, and stands in Root inversion after");
    s.chord[0].inversion = 1;
    check(is({ 36, 40 }), "and can be inverted: the E, then the C an octave up and both down one");
    s.chord[0] = Chord{};
    s.chord[0].type = 2; // 9th
    setType(s, 0, kOwnType);
    check(is({ 48, 52, 55, 59, 62 }), "Custom picked in the list starts from the chord's notes");
    s.chord[0].own[0] = s.chord[0].own[1] = 4;
    clamp(s);
    check(is({ 52, 55, 59, 62 }), "a damaged record's notes: sorted, none twice");
}

void testNames()
{
    char name[12];
    auto numeral = [&](uint8_t scale, uint8_t degree, uint8_t type) {
        Chord c;
        c.degree = degree;
        c.type = type;
        degreeName(48, scale, c, name, sizeof(name));
        return std::string(name);
    };
    check(numeral(2, 1, 0) == "I" && numeral(2, 2, 0) == "ii" && numeral(2, 7, 0) == "viio",
          "numerals: Major's I, ii and viio");
    check(numeral(2, 5, 1) == "V7" && numeral(1, 3, 0) == "III" && numeral(1, 2, 0) == "iio",
          "numerals: V7 in Major, III and iio in Minor");
    check(numeral(2, 1, kScaleTypes) == "I" && numeral(2, 2, kOwnType) == "Custom",
          "numerals: CE's shapes add nothing, the user's own notes read Custom");
    // CE's Dim, Min, Maj, Aug, Sus4, Dom7: the chord's own third, not the scale's
    check(numeral(1, 5, 0) == "v" && numeral(1, 5, 11) == "V" && numeral(1, 5, 29) == "V" && numeral(2, 1, 10) == "i" &&
            numeral(2, 1, 9) == "io" && numeral(1, 1, 12) == "I+",
          "numerals: a fixed shape is major or minor by its own third");
    check(numeral(1, 5, 13) == "v" && numeral(2, 5, 13) == "V", "numerals: Sus4 has no third, so it keeps the scale's");

    uint8_t buffer[64];
    Store cfg(buffer, sizeof(buffer), "MTC1");
    cfg.clear();
    check(readTimeNames(cfg) == 0, "Time names: Fractions with no record");
    writeTimeNames(cfg, 1);
    check(readTimeNames(cfg) == 1, "Time names: Triplet, dotted kept");
    check(kBarLengthTexts[0] == std::string("Metronome") && kBarLengthTexts[64] == std::string("64"),
          "Bar length's list: Metronome, 1 to 64");
}

} // namespace

int main()
{
    testVectors();
    testFormulas();
    testTimes();
    testPresets();
    testAddDelete();
    testRecord();
    testRests();
    testFiles();
    testCases();
    testStepFx();
    testOwnNotes();
    testNames();
    testVoicing();
    testOrders();
    testRepeatAndSeed();
    testRecordV12();
    printf("%d checks, %d failed\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
