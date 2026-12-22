// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Host tests for PNEM QoL: the records in mods.cfg and mods.bin, the Pattern screen's rules (the
// softkeys' tracks, Track wrap, Navigate within track, Transpose in scale), Synth Mute's buttons and
// headers, and the mute's fade as PolySynth::update calls it.

#include "pnemqol.h"
#include "pnemqolMute.h"

#include "modsConfig.h"
#include "modsProject.h"
#include "modsStore.h"

#include <cmath>
#include <cstdio>
#include <cstring>

using namespace mods;
using namespace mods::pnemqol;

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

uint8_t buffer[1024];

// ---- records ------------------------------------------------------------------------------------

void testDefaultItems()
{
    uint8_t items[kItemCount];
    memset(items, 9, sizeof(items));
    defaultItems(items);
    check(items[kSynthMute] == 1, "defaults: Synth Mute on");
    check(items[kAlignMuteKeys] == 0 && items[kTrackWrap] == 0 && items[kNavigateWithinTrack] == 0 &&
            items[kEightTrackView] == 0 && items[kDeleteNoteRow] == 0,
          "defaults: the rest off");
}

void testItemsRoundTrip()
{
    Store config(buffer, sizeof(buffer), config::kMagic);
    config.clear();

    uint8_t read[kItemCount];
    readItems(config, read);
    check(read[kSynthMute] == 1 && read[kTrackWrap] == 0, "no record: the defaults");

    const uint8_t values[kItemCount] = { 0, 1, 1, 0, 1, 1 };
    check(writeItems(config, values), "items written");
    readItems(config, read);
    check(memcmp(read, values, kItemCount) == 0, "items read back");

    uint16_t length = 0;
    uint8_t version = 0;
    check(config.find(kRecord, &version, &length) != nullptr && length == kItemCount &&
            version == kRecordVersion,
          "one byte per item, this version");
    check(writeItems(config, values), "the same items again: nothing to change");
}

void testItemsDamagedOrOtherBuild()
{
    Store config(buffer, sizeof(buffer), config::kMagic);
    config.clear();
    uint8_t read[kItemCount];

    const uint8_t damaged[kItemCount] = { 7, 1, 2, 1, 0, 255 };
    config.put(kRecord, kRecordVersion, damaged, kItemCount);
    readItems(config, read);
    check(read[kSynthMute] == 1 && read[kAlignMuteKeys] == 1 && read[kTrackWrap] == 0 &&
            read[kNavigateWithinTrack] == 1 && read[kEightTrackView] == 0 && read[kDeleteNoteRow] == 0,
          "a byte other than 0 or 1 keeps its default");

    const uint8_t longer[kItemCount + 2] = { 0, 1, 1, 1, 1, 1, 1, 1 };
    config.put(kRecord, kRecordVersion, longer, sizeof(longer));
    readItems(config, read);
    check(read[kSynthMute] == 0 && read[kDeleteNoteRow] == 1, "a newer build's longer record: the known items");

    const uint8_t shorter[2] = { 0, 1 };
    config.put(kRecord, kRecordVersion, shorter, sizeof(shorter));
    readItems(config, read);
    check(read[kSynthMute] == 0 && read[kAlignMuteKeys] == 1 && read[kTrackWrap] == 0 &&
            read[kDeleteNoteRow] == 0,
          "an older build's shorter record: the rest default");
}

void testProjectTranspose()
{
    Store project(buffer, sizeof(buffer), project::kMagic);
    project.clear();

    check(readSettings(project).transpose == 0, "no record: Chromatic");
    settings.transpose = 0;
    check(!storeIfEdited(project), "Chromatic: nothing stored");
    check(project.find(kRecord, nullptr, nullptr) == nullptr, "no record written for the default");

    settings.transpose = 1;
    check(storeIfEdited(project), "In scale: stored");
    check(readSettings(project).transpose == 1, "In scale: read back");
    check(!storeIfEdited(project), "unchanged: not stored again");

    settings.transpose = 0;
    load(project);
    check(settings.transpose == 1, "load reads the project's");

    const uint8_t damaged[2] = { 1, 1 };
    project.put(kRecord, kRecordVersion, damaged, sizeof(damaged));
    check(readSettings(project).transpose == 0, "a damaged record: Chromatic");
    const uint8_t bad = 5;
    project.put(kRecord, kRecordVersion, &bad, 1);
    check(readSettings(project).transpose == 0, "a value past In scale: Chromatic");
}

void testSwitches()
{
    defaults[static_cast<size_t>(Mod::pnemqol)] = 0;
    items[kTrackWrap] = 1;
    check(!on() && !itemOn(kTrackWrap), "the switch off: no item acts");
    settings.transpose = 1;
    check(!transposeInScale(), "the switch off: Chromatic");

    defaults[static_cast<size_t>(Mod::pnemqol)] = 1;
    check(on() && itemOn(kTrackWrap), "the switch on: the item acts");
    items[kTrackWrap] = 0;
    check(!itemOn(kTrackWrap), "the item off");
    check(transposeInScale(), "the switch on, the project In scale");
    settings.transpose = 0;
    check(!transposeInScale(), "the project Chromatic");
    defaults[static_cast<size_t>(Mod::pnemqol)] = 0;
}

// ---- the Pattern screen -------------------------------------------------------------------------

void testSoftkeysOffIsCe()
{
    for (uint8_t b = 0; b < 8; b++)
    {
        check(softkeyTrack(b, false, 5, true, 16, false) == b, "off: tracks 1-8");
        check(softkeyTrack(b, true, 5, true, 16, false) == b + 8, "off: MIDI cursor, tracks 9-16");
    }
    check(softkeyTrack(3, true, 0, false, 8, false) == -1, "off: past Max tracks, nothing");
    check(softkeyTrack(3, false, 0, false, 4, false) == 3, "off: within Max tracks");
    check(softkeyTrack(4, false, 0, false, 4, false) == -1, "off: Max tracks 4, button 5 nothing");
    check(softkeyTrack(8, false, 0, false, 16, false) == -1, "no ninth button");
}

void testSoftkeysAligned()
{
    // 4-track view, tracks 1-4 on screen: buttons 1-8 are tracks 1-8.
    check(softkeyTrack(0, false, 0, false, 16, true) == 0, "4 view at 1: button 1 track 1");
    check(softkeyTrack(7, false, 0, false, 16, true) == 7, "4 view at 1: button 8 track 8");
    // Tracks 7-10 on screen: the last on screen (10) on the last button.
    check(softkeyTrack(7, false, 6, false, 16, true) == 9, "4 view at 7: button 8 track 10");
    check(softkeyTrack(0, false, 6, false, 16, true) == 2, "4 view at 7: button 1 track 3");
    // Tracks 13-16: buttons are 9-16, whatever the cursor's track.
    check(softkeyTrack(0, false, 12, false, 16, true) == 8, "4 view at 13: button 1 track 9");
    check(softkeyTrack(7, true, 12, false, 16, true) == 15, "4 view at 13: button 8 track 16");
    // 8-track view: the buttons are the tracks on screen.
    check(softkeyTrack(0, false, 8, true, 16, true) == 8, "8 view at 9: button 1 track 9");
    check(softkeyTrack(3, false, 5, true, 16, true) == 8, "8 view at 6: button 4 track 9");
    // Max tracks 4: four tracks, buttons 5-8 nothing.
    check(softkeyTrack(3, false, 0, true, 4, true) == 3, "Max 4: button 4 track 4");
    check(softkeyTrack(4, false, 0, true, 4, true) == -1, "Max 4: button 5 nothing");
    // Max tracks 12, 8 view at 5 (tracks 5-12).
    check(softkeyTrack(7, false, 4, true, 12, true) == 11, "Max 12: button 8 track 12");
}

void testTrackWrap()
{
    check(wrapTrack(15, true, 16) == 0, "right past 16: 1");
    check(wrapTrack(0, false, 16) == 15, "left past 1: 16");
    check(wrapTrack(3, true, 4) == 0, "Max 4: right past 4: 1");
    check(wrapTrack(0, false, 12) == 11, "Max 12: left past 1: 12");
    check(wrapTrack(5, true, 16) == -1, "not at the edge: CE's move");
    check(wrapTrack(5, false, 16) == -1, "not at the edge, left: CE's move");
    check(wrapTrack(0, true, 16) == -1, "first track, right: CE's move");
    check(wrapTrack(0, false, 1) == -1, "one track: nothing to wrap to");
}

void testColumns()
{
    check(visibleColumns(0) == 0x0F, "4-track view: all four columns");
    check(visibleColumns(kEightTrackColumns) == 0x03, "8 track view: Note and Instr");
    check(visibleColumns(0b0100) == 0x04, "a one-column view");

    check(nextColumn(0, true, 0x0F) == 1, "Note right: Instr");
    check(nextColumn(1, true, 0x0F) == 2, "Instr right: FX1");
    check(nextColumn(3, true, 0x0F) == -1, "FX2 right: next track");
    check(nextColumn(0, false, 0x0F) == -1, "Note left: previous track");
    check(nextColumn(2, false, 0x0F) == 1, "FX1 left: Instr");
    check(nextColumn(0, true, 0b1001) == 3, "Note right, Note + FX2 shown: FX2");
    check(nextColumn(3, false, 0b1001) == 0, "FX2 left, Note + FX2 shown: Note");
    check(nextColumn(1, true, 0x03) == -1, "8 view, Instr right: next track");
    check(nextColumn(2, true, 0x03) == -1, "a column off screen, right: next track");

    check(firstColumn(true, 0x0F) == 0, "onto a track from the left: Note");
    check(firstColumn(false, 0x0F) == 3, "from the right: FX2");
    check(firstColumn(false, 0x03) == 1, "8 view, from the right: Instr");
    check(firstColumn(true, 0b1100) == 2, "FX1 + FX2 view, from the left: FX1");
    check(firstColumn(true, 0) == -1, "no column");
}

void testScaleStep()
{
    const uint16_t cMajor = 0xAB5; // C D E F G A B
    check(scaleStep(60, 1, cMajor) == 62, "C up one: D");
    check(scaleStep(64, 1, cMajor) == 65, "E up one: F");
    check(scaleStep(60, -1, cMajor) == 59, "C down one: B");
    check(scaleStep(60, 7, cMajor) == 72, "seven steps: an octave");
    check(scaleStep(60, -7, cMajor) == 48, "seven down: an octave down");
    check(scaleStep(61, 1, cMajor) == 62, "C# up: D, the next scale note");
    check(scaleStep(61, -1, cMajor) == 60, "C# down: C");
    check(scaleStep(127, 1, cMajor) == 127, "G9 up: no further note, stays");
    check(scaleStep(126, 1, cMajor) == 127, "F#9 up: G9");
    check(scaleStep(126, 3, cMajor) == 127, "past the top: the last scale note");
    check(scaleStep(0, -1, cMajor) == 0, "C-1 down: stays");
    check(scaleStep(1, -2, cMajor) == 0, "C#-1 down two: C-1, the last one");

    const uint16_t aMinorPent = (1u << 9) | (1u << 0) | (1u << 2) | (1u << 4) | (1u << 7); // A C D E G
    check(scaleStep(57, 1, aMinorPent) == 60, "A pentatonic: A up one: C");
    check(scaleStep(60, -2, aMinorPent) == 55, "C down two: G");

    check(scaleStep(60, 3, 0x0FFF) == 63, "chromatic: semitones");
    check(scaleStep(60, 3, 0) == 60, "no scale: unchanged (the caller keeps CE's)");
    check(scaleStep(-2, 1, cMajor) == -2, "a Note Off is left alone");
    check(scaleStep(60, 0, cMajor) == 60, "no steps");
}

// ---- Synth Mute ---------------------------------------------------------------------------------

void testSynthButtons()
{
    uint8_t muted[mute::kParts] = {};
    int8_t solo = -1;

    synthMutePressed(1, false, muted, &solo);
    check(muted[0] == 0 && muted[1] == 1 && muted[2] == 0 && solo == -1, "Mute: synth 2");
    synthMutePressed(1, false, muted, &solo);
    check(muted[1] == 0, "Unmute: synth 2");

    synthMutePressed(0, true, muted, &solo);
    bool othersMuted = muted[0] == 0;
    for (int part = 1; part < mute::kParts; part++)
    {
        othersMuted = othersMuted && muted[part] == 1;
    }
    check(othersMuted && solo == 0, "Solo: synth 1, the others muted");
    synthMutePressed(2, true, muted, &solo);
    check(muted[0] == 1 && muted[1] == 1 && muted[2] == 0 && solo == 2, "Solo moves to synth 3");
    synthMutePressed(2, true, muted, &solo);
    bool allPlay = true;
    for (int part = 0; part < mute::kParts; part++)
    {
        allPlay = allPlay && muted[part] == 0;
    }
    check(allPlay && solo == -1, "Unsolo: all play");

    synthMutePressed(0, true, muted, &solo);
    synthMutePressed(1, false, muted, &solo);
    check(muted[1] == 0 && muted[2] == 1 && solo == -1, "Mute after a solo: that synth, and no solo");

    synthMutePressed(mute::kParts, false, muted, &solo);
    synthMutePressed(-1, true, muted, &solo);
    check(muted[0] == 0 && muted[1] == 0 && muted[2] == 1 && solo == -1, "no synth past the last");
}

void testSynthHeader()
{
    char out[10];
    const char* shared[mute::kParts] = { "Synth 1 (ACD)", "Synth 2 (ACD)", "Synth 3 (Off)" };
    synthHeader(shared, 0, out, sizeof(out));
    check(strcmp(out, "ACD 1") == 0, "shared model: ACD 1");
    synthHeader(shared, 1, out, sizeof(out));
    check(strcmp(out, "ACD 2") == 0, "shared model: ACD 2");
    synthHeader(shared, 2, out, sizeof(out));
    check(strcmp(out, "Off") == 0, "no engine: Off");

    const char* mixed[mute::kParts] = { "Synth 1 (OXIDE)", "Synth 2 (Off)", "Synth 3 (Off)" };
    synthHeader(mixed, 0, out, sizeof(out));
    check(strcmp(out, "OXIDE") == 0, "own model: no number");
    synthHeader(mixed, 1, out, sizeof(out));
    check(strcmp(out, "Off") == 0, "two Off: no number");

    const char* longName[mute::kParts] = { "Synth 1 (WAVETABLE)", "Synth 2 (WAVETABLE)", "Synth 3 (Off)" };
    synthHeader(longName, 1, out, sizeof(out));
    check(strcmp(out, "WAVETAB 2") == 0, "a long shared name keeps its number");
    synthHeader(longName, 0, out, 6);
    check(strlen(out) == 5 && out[4] == '1', "a small buffer still ends with the number");

    const char* plain[mute::kParts] = { "Odd", nullptr, "Odd" };
    synthHeader(plain, 0, out, sizeof(out));
    check(strcmp(out, "Odd 1") == 0, "no brackets: the name as it is");
    synthHeader(plain, 1, out, sizeof(out));
    check(out[0] == 0, "no name: empty");
}

// ---- the mute's fade ----------------------------------------------------------------------------

constexpr int kFrames = 128;
float left[kFrames];
float right[kFrames];
float send1[kFrames];
float send2[kFrames];
float* const buffers[4] = { left, right, send1, send2 };

void fill(float value)
{
    for (int i = 0; i < kFrames; i++)
    {
        left[i] = right[i] = send1[i] = send2[i] = value;
    }
}

void testMuteFade()
{
    reset();
    mute::state.down[0] = 0.0f;

    fill(0.5f);
    check(mute::apply(0, buffers, 4, kFrames, false), "playing: sent");
    check(left[0] == 0.5f && left[kFrames - 1] == 0.5f && send2[64] == 0.5f, "playing: untouched");

    mute::state.muted[0] = 1;
    fill(1.0f);
    check(mute::apply(0, buffers, 4, kFrames, false), "muting: this block still sent");
    check(left[kFrames - 1] == 0.0f && send2[kFrames - 1] == 0.0f, "muting: the block ends silent");
    check(left[0] < 1.0f && left[0] > 0.98f, "muting: it starts near full");
    bool falling = true;
    for (int i = 1; i < kFrames; i++)
    {
        falling = falling && left[i] <= left[i - 1];
    }
    check(falling, "muting: the gain only falls");
    check(right[kFrames / 2] > 0.4f && right[kFrames / 2] < 0.6f, "muting: half way, half the gain");

    fill(1.0f);
    check(!mute::apply(0, buffers, 4, kFrames, false), "muted: not sent");
    fill(1.0f);
    check(mute::apply(0, buffers, 4, kFrames, true), "muted, render mode: sent");
    check(left[0] == 0.0f && send1[kFrames - 1] == 0.0f, "muted, render mode: zeroed");

    mute::state.muted[0] = 0;
    fill(1.0f);
    check(mute::apply(0, buffers, 2, kFrames, false), "unmuting: sent");
    check(left[0] < 0.02f && left[kFrames - 1] == 1.0f, "unmuting: rises to full");
    check(send1[0] == 1.0f, "two buffers: the sends untouched");
    check(mute::state.down[0] == 0.0f, "unmuted: playing again");
}

void testMuteSkipped()
{
    reset();
    mute::state.down[1] = 0.0f;
    mute::state.muted[1] = 1;
    mute::skipped(1); // CE skipped the silent part as it was muted
    fill(1.0f);
    check(!mute::apply(1, buffers, 4, kFrames, false), "muted while skipped: no fade, not sent");

    mute::state.muted[1] = 0;
    mute::skipped(1);
    fill(1.0f);
    check(mute::apply(1, buffers, 4, kFrames, false) && left[0] == 1.0f,
          "unmuted while skipped: full at once");

    mute::state.muted[0] = 1;
    mute::state.muted[2] = 1;
    mute::state.down[0] = 0.0f;
    mute::state.down[2] = 0.0f;
    mute::skippedFrom(1);
    check(mute::state.down[0] == 0.0f && mute::state.down[2] == 1.0f, "skippedFrom: that part on");
    mute::skippedFrom(0);
    check(mute::state.down[0] == 1.0f, "skippedFrom 0: every part");
}

void testReset()
{
    mute::state.muted[0] = 1;
    mute::state.muted[2] = 1;
    synthSolo = 1;
    reset();
    check(mute::state.muted[0] == 0 && mute::state.muted[1] == 0 && mute::state.muted[2] == 0,
          "reset: every synth plays");
    check(synthSolo == -1, "reset: no solo");
}

} // namespace

int main()
{
    testDefaultItems();
    testItemsRoundTrip();
    testItemsDamagedOrOtherBuild();
    testProjectTranspose();
    testSwitches();
    testSoftkeysOffIsCe();
    testSoftkeysAligned();
    testTrackWrap();
    testColumns();
    testScaleStep();
    testSynthButtons();
    testSynthHeader();
    testMuteFade();
    testMuteSkipped();
    testReset();
    printf("%d checks, %d failures\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
