# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The PNEM QoL mod's mockups (docs/mods/pnemqol.md).

- Config: the Mods group's PNEM QoL group open (configMenu.cpp, menuModsPnemqol), and Project Settings'
  PNEM QoL group with Transpose (menuProjectPnemqol). A group inside a group takes the submenu list's
  place (columns 3-6, cConfigEditor::reloadSubmenu), with Back on label 6; label 0 is the base group's
  name and label 3 the group's own (refreshConfigMenu); the selected item's description is in columns
  7-8 (descriptionTextBox), as in mockups_legato.py.
- The Global Mixer's third page (cMasterParams::showMixerDelayReverbScreen, gMasterParams.cpp): Delay,
  Reverb, Dry Mix and Line In with a fader and two meters each (resizeBarControl's mixerDelayReverb), then
  Synths 1-4 with a fader and a meter each; and the fourth page (showMoreSynthsScreen) with Synths 5 and 6
  and the other six columns covered. Synth Mute's headers, labels and grays.
- The Pattern screen with Shift held (showMuteButtons): Align mute keys' buttons, in the 4-track view
  (tools/docs/patternscreen.py) and the 8-track view (tracker.cpp with displayMode 0b0011: eight tracks
  of 93 px, Note and Instr only, twoParamsOffsetFirst / twoParamsOffsetSecond).

    python tools/docs/mockups_pnemqol.py
"""
from __future__ import annotations

import textwrap

from mockups_synths import write
from patternscreen import C_BG, C_DIVIDER, C_LINES, C_NAMES, C_STEPNUM, C_TRACK, CURSOR_ROW, OFFSET, POS_Y, \
    ROWS, STEP_H, HEIGHT, Pattern, Step, cell_color, pattern_screen
from svgscreen import COL, GREEN, GREY_08, GREY_0A, GREY_22, GREY_33, GREY_57, GREY_77, RED, WHITE, Screen

BASE = ["Project Settings", "General", "MIDI", "USB", "Metronome", "Firmware", "Mods", "Info"]
DESC_COLOR = "#AAAAAA"

# configMenu.cpp, menuModsPnemqol's items in order, and their descriptions
ITEMS = ["PNEM QoL", "Synth Mute", "Align mute keys", "Track wrap", "Navigate within track", "8 track view",
         "Delete note: full row"]
ITEM_DESC = {
    "PNEM QoL": "PNEM QoL for every project, by P-N-E-M: small workflow features, each with its own switch "
                "below. Off: every one works as in CE. ",
}
TRANSPOSE_DESC = ("In scale: the jog moves notes in the Pattern screen by steps of the Notes scale from the "
                  "Root note, a chord to the next chord of the scale. Used when PNEM QoL is On in Config > "
                  "Mods. ")


def config_group(title: str, base: int, group: str, rows: list[str], values: list[str], selected: int,
                 desc: str) -> Screen:
    s = Screen(title)
    s.title_bar("Config")
    s.new_list(1, 29, COL * 2 - 3, 394, BASE, selected=base)
    boxes = s.new_list(COL * 2 + 1, 29, COL * 4 - 3, 394, rows, values=values, selected=selected)
    s.frame(COL * 2 + 1, 31, COL * 4 - 3, 391)
    s.cover(COL * 6 + 1, 29, COL * 2 - 2, 394)
    lines = textwrap.wrap(desc, 22)
    for i, line in enumerate(lines):
        s.text(COL * 6 + 12, 50 + 22 * i, line, 5, DESC_COLOR, kind="val")
    s.bottom_bar(0b11000100)
    s.button(0, BASE[base], x=COL)
    s.arrow(COL / 2 - 30, 444, up=True)
    s.arrow(COL * 1.5 + 30, 444, up=False)
    s.button(3, group, x=COL * 4)
    s.arrow(COL * 2.5, 444, up=True)
    s.arrow(COL * 5.5, 444, up=False)
    s.button(6, "Back")
    s.button(7, "Enter")
    x, y, w, _ = boxes[0]
    s.mark(x, y, w, boxes[-1][1] + boxes[-1][3] - y)
    return s


# ---- the Global Mixer's third page ---------------------------------------------------------------

def level(s: Screen, x, w, value: int, color: str) -> None:
    """A cBar at y 64, h 359 with its fill in the given colour (the meters' changingColor, or a fader's
    activeBarColors / inactiveBarColors)"""
    y, h = 64, 359
    s.bar(x, y, w, h, None)
    bw, bx, by, bh = w - 20, x + 10, y + 10, h - 25
    fill_y = bh - (bh * value) // 100
    s.rect(bx + 1, by + fill_y, bw - 2, bh - fill_y, color)


SYNTH_DB = "-9.00 dB"       # a synth's level in a new project, as the page prints it
MIX_DB = "0.00 dB"


def synth_column(s: Screen, i: int, head: str, muted: bool, meter: int, word: str) -> None:
    """A synth's column: its fader and meter (gray while muted, the meter still moving), its header (the
    model), the level over Mute / Unmute / Solo / Unsolo"""
    x = COL * i + 2
    level(s, x, COL // 2 - 3, 80, GREY_22 if muted else WHITE)
    level(s, x + COL // 2, COL // 2 - 3, meter, GREY_22 if muted else GREEN)
    # trackNameLabel: font 4, white on grey 08, at y 32, h 26
    s.rect(COL * i + 2, 32, COL - 4, 26, GREY_08)
    s.text(COL * i + COL / 2, 45, head, 4, WHITE, "middle", "val")
    s.button(i, SYNTH_DB, word, 1, color=GREY_33 if muted else GREY_77, color2=GREY_57 if muted else WHITE,
             kind="val")


def mark_synth(s: Screen, i: int, muted: bool) -> None:
    """Synth Mute's: the header, the label, and a muted synth's grays"""
    s.mark(COL * i + 2, 32, COL - 4, 26, pad=1)
    s.mark(COL * i + 4, 428, COL - 8, 48, pad=1)
    if muted:
        s.mark(COL * i + 2, 64, COL - 4, 359, pad=1)


def mixer(title: str, shift: bool, muted: tuple[bool, ...], solo: int = -1) -> Screen:
    """Global Mixer 3/3, as CE's: Delay, Reverb, Dry Mix, Line In (muted in a new project), then Synths 1-3
    (my-settings.h's PERC, ACD and FAT), the last column under blankSpaceCover[0]. muted: Synth Mute's state;
    solo: the soloed part, for Shift's labels."""
    s = Screen(title)
    s.title_bar("Global Mixer 3/3", title_kind="val")
    s.bottom_bar(255)
    heads = ["Delay", "Reverb", "Dry Mix", "Line In"]
    meters = [(30, 28), (52, 50), (64, 61), (0, 0)]
    for i in range(4):
        x = COL * i + 2
        line_in = i == 3
        level(s, x, 32, 86, GREY_22 if line_in else WHITE)
        level(s, x + 32, 32, meters[i][0], GREEN)
        level(s, x + 64, 32, meters[i][1], GREEN)
        s.rect(COL * i + 2, 32, COL - 4, 26, GREY_08)
        s.text(COL * i + COL / 2, 45, heads[i], 4, WHITE, "middle", "lbl")
        word = "Solo" if shift else ("Unmute" if line_in else "Mute")
        s.button(i, MIX_DB, word, 1, color=GREY_33 if line_in else GREY_77, color2=GREY_57 if line_in else WHITE,
                 kind="val")
    for k, (head, meter) in enumerate(zip(["PERC", "ACD", "FAT"], [58, 66, 44])):
        if shift:
            word = "Unsolo" if solo == k else "Solo"
        else:
            word = "Unmute" if muted[k] else "Mute"
        synth_column(s, 4 + k, head, muted[k], meter, word)
    s.cover(COL * 7 + 2, 29, COL - 4, 394)
    for k in range(3):
        mark_synth(s, 4 + k, muted[k])
    return s


def mixer4(title: str, muted: tuple[bool, bool, bool]) -> Screen:
    """Synth Mixer 4/4 (showMoreSynthsScreen) of a build with six MY_SYNTH_n lines: Synths 4 to 6 (OXIDE,
    PERC and ACD here) in columns 0 to 2, the other five columns under blankSpaceCover[0] with no labels"""
    s = Screen(title)
    s.title_bar("Synth Mixer 4/4", title_kind="val")
    s.bottom_bar(255)
    for k, (head, meter) in enumerate([("OXIDE", 55), ("PERC 2", 48), ("ACD 2", 40)]):
        synth_column(s, k, head, muted[k], meter, "Unmute" if muted[k] else "Mute")
    s.cover(COL * 3 + 2, 29, COL * 5 - 4, 394)
    for k in range(3):
        mark_synth(s, k, muted[k])
    return s


# ---- the Pattern screen, Shift held --------------------------------------------------------------

def mute_labels(s: Screen, names: list[str], muted: set[int]) -> None:
    """showMuteButtons: the eight buttons, each a track's name over Mute / Unmute"""
    s.bottom_bar(255)
    for i, name in enumerate(names):
        off = i in muted
        s.button(i, name[:7], "Unmute" if off else "Mute", 1, color=GREY_33 if off else GREY_77,
                 color2=GREY_57 if off else WHITE)
    s.mark(4, 428, 792, 48, pad=1)


def tracks_example(first: int, count: int) -> list[dict[int, Step]]:
    """A beat on the sample tracks and a line on the MIDI tracks, from track `first` (0-based)"""
    out = []
    for t in range(first, first + count):
        steps: dict[int, Step] = {}
        if t < 8:
            for st in range(t % 4, 16, 4 if t % 2 else 8):
                steps[st] = Step(["C4", "D4", "F#3", "A3"][t % 4], t + 1)
        else:
            for st, n in ((1, "C3"), (4, "D#3"), (7, "G3"), (10, "A#3"), (12, "C4")):
                steps[1 + (st + t) % 15] = Step(n, f"M{t - 7:02d}")   # step 1's row is under the names
        out.append(steps)
    return out


def names(first: int, count: int) -> list[str]:
    return [f"Track {t + 1}" if t < 8 else f"Midi {t + 1}" for t in range(first, first + count)]


def pattern4() -> Screen:
    """The 4-track view on Track 7 to Midi 10 (first visible track 7), cursor on Track 7: the buttons are
    Track 3 to Midi 10, the last one under the last track on screen. In CE they'd be Track 1 to 8."""
    p = Pattern(tracks=tracks_example(6, 4), names=names(6, 4))
    s = pattern_screen("PNEM QoL: Align mute keys, 4 tracks", p, cursor_step=CURSOR_ROW, cursor_track=0, column=0)
    mute_labels(s, names(2, 8), muted={7})
    return s


# tracker.cpp, ROW_NUM's two-parameter offsets: Note at 7, Instr at 61 (displayMode & 1); the cursor's
# cell twoParamsSel1Offset / Width for Note
TRACK_W8 = (800 - 2 * OFFSET) // 8           # 93
NOTE_X8, INSTR_X8 = 7, 61
SEL8 = (1, 40)


def pattern8(first: int) -> Screen:
    """The 8-track view (Note and Instr) from track `first` (0-based), cursor on its first track's Note"""
    s = Screen("PNEM QoL: Align mute keys, 8 tracks")
    s.title_bar("Pattern 1")
    s.song_timer(pattern=1, step=CURSOR_ROW + 1)
    tracks = tracks_example(first, 8)
    s.rect(1, POS_Y, 797, HEIGHT - 2, C_BG)
    for j in range(ROWS):
        if j % 4 == 0:
            s.rect(1, POS_Y + j * STEP_H + 1, 797, 25, C_DIVIDER)
    s.parts.append('<rect x="1" y="413" width="798" height="10" fill="url(#shadow)"/>')
    for x in (OFFSET, 799 - OFFSET) + tuple(OFFSET + TRACK_W8 * i for i in range(8)):
        s.line(x + 0.5, POS_Y, x + 0.5, POS_Y + STEP_H * 15, C_LINES)
    cx = OFFSET + 2 + SEL8[0]
    s.rect(cx, POS_Y + STEP_H * CURSOR_ROW + 1, SEL8[1] - 1, STEP_H - 3, RED)
    for j in range(ROWS):
        for x in (3, 799 - 23):
            s.text(x, POS_Y + j * STEP_H + 12, str(j + 1), 1, C_STEPNUM, kind="val")
    for t in range(8):
        for j in range(ROWS):
            step = tracks[t].get(j)
            note = step.note if step else "---"
            instr = (step.instr if isinstance(step.instr, str) else f"{step.instr:02d}") if step else "--"
            y = POS_Y + 12 + j * STEP_H
            for text, dx, c in ((note, NOTE_X8, 0), (instr, INSTR_X8, 1)):
                on_cursor = j == CURSOR_ROW and t == 0 and c == 0
                s.text(OFFSET + dx + t * TRACK_W8, y, text, 2, WHITE if on_cursor else cell_color(text, c), kind="val")
    for t, name in enumerate(names(first, 8)):
        x = OFFSET + t * TRACK_W8 + 1
        s.rect(x, POS_Y, len(name) * 17 * 0.6 + 6, 27, C_TRACK)
        s.text(x + 3, POS_Y + 12, name, 4, C_NAMES)
    mute_labels(s, names(first, 8), muted={5})
    return s


def main() -> None:
    values = ["On"] * len(ITEMS)
    write("pnemqol-config.svg",
          config_group("PNEM QoL: Config, Mods", 6, "PNEM QoL", ITEMS, values, 0, ITEM_DESC["PNEM QoL"]),
          "Config, Mods, PNEM QoL: the PNEM QoL switch and the six items, all On, the switch selected with its "
          "description")
    write("pnemqol-transpose.svg",
          config_group("PNEM QoL: Project Settings", 0, "PNEM QoL", ["Transpose"], ["In scale"], 0,
                       TRANSPOSE_DESC),
          "Config, Project Settings, PNEM QoL: Transpose on In scale, with its description")
    write("pnemqol-mixer.svg", mixer("PNEM QoL: Synth Mute", False, (False, True, False)),
          "The Global Mixer's third page: the synths' headers PERC, ACD and FAT, ACD muted (Unmute, its level, fader "
          "and meter gray), Mute under the other two")
    write("pnemqol-mixer-solo.svg", mixer("PNEM QoL: Synth Solo", True, (False, True, True), solo=0),
          "The Global Mixer's third page with Shift held: PERC soloed (Unsolo), ACD and FAT muted by the solo "
          "(Solo, gray)")
    write("pnemqol-mixer4.svg", mixer4("PNEM QoL: Synth Mute, page 4", (False, True, False)),
          "The Synth Mixer's fourth page with six synths: Synths 4 to 6 with their headers OXIDE, PERC 2 and ACD 2, "
          "PERC 2 muted (Unmute, its level, fader and meter gray); the other five columns covered")
    write("pnemqol-pattern4.svg", pattern4(),
          "The Pattern screen in the 4-track view on Track 7 to Midi 10, Shift held: the buttons mute Track 3 "
          "to Midi 10, the last button the last track on screen; Midi 10 muted")
    write("pnemqol-pattern8.svg", pattern8(4),
          "The Pattern screen in the 8-track view on Track 5 to Midi 12, Shift held: each button mutes the "
          "track above it; Midi 10 muted")


if __name__ == "__main__":
    main()
