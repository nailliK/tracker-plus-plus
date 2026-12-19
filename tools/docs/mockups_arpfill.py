# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The Arp Fill mod's mockups (docs/mods/arpfill.md; the plan is docs/mt/ARPFILL_PLAN.md).

Arp Fill's pages are CE's Fill popup (core/interface/patternEditor/gPatternEdit.cpp: showFillPopup, the
popup lists and bars of initDisplayControls, framesPopupPlaces): the title label at y 28, the columns' lists
and bars at y 58, h 364, and the bottom labels. The chord pages and Rhythm add one control of the mod's
own, the chord pages above shorter lists. The lists held open on Rhythm are CE's Instrument popup. The Pattern page is CE's Pattern screen (patternscreen.py) with Arp Fill's
bottom bar.

The notes, Micro-move, Volume and Gate Length values are what arpfill_model.py writes for each example's
settings, so they follow the plan's rules. Arp Fill's own words are labels ("lbl") as the firmware has them.

    python tools/docs/mockups_arpfill.py
"""
from __future__ import annotations

import re
from pathlib import Path

from dataclasses import replace

from arpfill_model import (DIVISIONS, NEAR_ROOT, ORDER_ROWS, REST, SCALE_NAMES, SMOOTH, TIE, TYPE_NAMES, VOICINGS, Chord,
                           Settings, chord_tones, fill, inversion_name, note_name, roman, sequence, time_name, voiced,
                           voicing_rows)
from arpfill_model import INVERSIONS
from mockups_synths import write
from patternscreen import (CURSOR_ROW, OFFSET, POS_Y, SEL_OFFSET, STEP_H, TRACK_W, Pattern, Step, pattern_screen)
from svgscreen import (BLACK, COL, GREEN, GREY_08, GREY_0A, GREY_22, GREY_33, GREY_57, GREY_77, RED, WHITE, Screen,
                       text_width)

LIST_Y, LIST_H = 58, 364            # the Fill popup's lists and bars (initDisplayControls)
PAGES = ["Key & Timing", "Chords", "Edit Chord", "Note Order", "Rhythm", "Library", "Pattern"]

# The Chords list: Custom (the project's own, once edited), the ready-made progressions (scale degrees),
# then the progressions saved on the card, by the names they were saved with
PROGRESSIONS = ["Custom", "1", "1-5-6-4", "1-6-4-5", "6-4-1-5", "1-4-5-4", "1-4-6-5", "1-4-5-1", "1-6-2-5",
                "2-5-1", "Canon", "Blues 12", "1-6-3-7", "1-7-6-7", "1-7-6-5", "1-5-6-7", "1-5-4-7", "1-3-7-6",
                "6-7-1", "1-6-4", "6-1-7-5", "1-3-5-4", "1-5-4", "4-6-1", "6-5"]
RHYTHMS = ["Custom", "Straight", "Accent 4", "Offbeat", "Gallop", "Skip", "Dotted", "Tresillo", "Clave 3-2",
           "Clave 2-3", "Pulse 3", "Euclid 5", "Euclid 7"]
SAVED_CHORDS = ["Chorus A", "Verse"]           # examples of a user's saved ones (user content: drawn as values)
SAVED_RHYTHMS = ["Funk 1"]


def times(alt: bool = False) -> list[str]:
    return [time_name(t, alt) for t in DIVISIONS] + [f"{n}/bar" for n in range(1, 17)]


OCTAVES = ["1", "2", "3", "4"]
CHORD_ORDERS = ["Same"] + ORDER_ROWS            # the Order list's rows (orderAt): not the stored order
ALL_VOICINGS = INVERSIONS + VOICINGS            # Edit Chord's Voicing on All

# The example on most pages: "Verse", saved on the card. A minor, four chords of 16, 8, 8 and 32 steps (64 in
# all); chord 4 plays Down, starting on its 2nd note.
EXAMPLE = Settings(root=45, scale=1, octaves=1, order="Up-Down", time="1/16", gate=50, velocity=80,
                   chords=[Chord(1, steps=16), Chord(6, inversion=1, steps=8), Chord(3, steps=8),
                           Chord(7, inversion=2, steps=32, order="Down", start=2)])
EXAMPLE_NAME = "Verse"
# The same with a note added to chord 2 by its pad: chord 2 is Custom, and so is the progression
ADDED_NOTE = 55                                 # G4


def column_x(i: int) -> int:
    return COL * i + 1


def popup(title: str, page: str, s: Screen | None = None) -> Screen:
    """showFillPopup's frame: the pattern's title bar stays, the popup title and its background under it"""
    s = s or Screen(title)
    s.title_bar("Pattern 1", "")
    s.song_timer(pattern=1, step=1)
    s.rect(0, 32, 800, 389, BLACK)                                 # patternPopupLabel
    s.rect(0, 28, 799, 27, GREY_08)                                # patternPopupTitleLabel
    s.text(4, 28 + 13, f" Arp Fill: {page}", 4, WHITE)
    s.bottom_bar()
    return s


def clist(s: Screen, i: int, rows: list[str], at: int, kind: str = "lbl", y: int = LIST_Y, h: int = LIST_H,
          width: int = 1, own: int = 10**6, most: int = 13) -> None:
    """A list in column i. Rows from index `own` on are the user's (names on the card): drawn as values."""
    lines = min(len(rows), most)
    start = max(0, min(at - lines // 2, len(rows) - lines))
    boxes = s.new_list(column_x(i), y, COL * width - 3, h, [""] * len(rows), selected=at, lines=lines,
                       start=start)
    for r, (bx, by, bw, bh) in enumerate(boxes):
        n = start + r
        text = rows[n]
        # check_mockups strips a label, so CE's "Phrygian " (trailing space) can't be looked up: drawn as a value
        k = "val" if text != text.rstrip() or n >= own else kind
        s.text(column_x(i) + 13, by + bh / 2, text, 1, WHITE, kind=k)


def bar(s: Screen, i: int, value: int) -> None:
    s.bar(column_x(i), LIST_Y, COL - 3, LIST_H, value)


def cover(s: Screen, i: int, y: int = LIST_Y, h: int = LIST_H) -> None:
    s.cover(column_x(i), y, COL - 3, h)


def label(s: Screen, i: int, text: str, text2: str = "", kind2: str = "val") -> None:
    if text2:
        s.button(i, text, text2, 1, color=GREY_77, color2=WHITE, font2=2, kind2=kind2)
    else:
        s.button(i, text)


def common_buttons(s: Screen, page: str) -> None:
    """More (with a dot for each page), Cancel and Fill"""
    s.button(5, "More", "", 1)
    current = PAGES.index(page)
    n = len(PAGES)
    for d in range(n):
        cx = COL * 5 + COL / 2 - 6.5 * (n - 1) + 13 * d
        s.parts.append(f'<circle cx="{cx:g}" cy="463" r="3" fill="{GREY_77 if d == current else GREY_22}"/>')
    label(s, 6, "Cancel")
    label(s, 7, "Fill")


def frame_column(s: Screen, i: int, y: int = LIST_Y, h: int = LIST_H, width: int = 1) -> None:
    s.frame(column_x(i), y, COL * width - 3, h)


def mark_page(s: Screen) -> None:
    """The whole page is the mod's: the title, the columns and the bottom bar"""
    s.mark(2, 30, 796, 23)
    s.mark(2, LIST_Y, 796, LIST_H)
    s.mark(2, 427, 796, 50)


# ---- page 3 of the Pattern screen ----------------------------------------------------------------------
def page3_all(s: Screen) -> int:
    """Page 3 with Humanize, Copy to New, Track Length, Visualizer and Arp Fill on: Arp Fill takes the last
    free button. Returns its column."""
    s.bottom_bar(255)
    s.button(0, "Pattern", "Name", 1)
    s.button(1, "Track", "Name", 1)
    s.button(2, "Humanize")
    s.button(3, "Copy to", "New", 1, kind2="lbl")
    s.button(4, "Trk Len", "--", 1, color2=GREY_77, kind2="val")
    s.button(5, "Visual", "Off", 1, color2=GREY_77, kind2="lbl")
    s.button(6, "Arp Fill")
    for i, color in ((0, GREEN), (1, GREEN), (2, RED), (3, RED), (4, GREEN), (5, GREEN), (6, RED)):
        cx = COL * i + COL / 2
        s.line(cx - 40, 474, cx + 40, 474, color, 0.5)
    s.button(7, "More", "", 1)
    for d in range(3):
        cx = COL * 7 + COL / 2 - 13 + 13 * d
        s.parts.append(f'<circle cx="{cx:g}" cy="463" r="3" fill="{GREY_77 if d == 2 else GREY_22}"/>')
    return 6


def drums() -> Pattern:
    p = Pattern(length=64)
    p.names = ["Arp", "Kick", "Snare", "Hats"]
    lead, kick, snare, hats = p.tracks
    for st in range(0, 64, 4):
        kick[st] = Step("C4", 1)
    for st in range(4, 64, 8):
        snare[st] = Step("D4", 2)
    for st in range(2, 64, 4):
        hats[st] = Step("F#4", 3)
    return p


def button_screen() -> Screen:
    s = pattern_screen("Arp Fill: the button", drums(), cursor_step=CURSOR_ROW, cursor_track=0, column=0,
                       names_kind="demo")
    col = page3_all(s)
    s.mark(COL * col + 3, 428, COL - 6, 48)
    return s


# ---- the Key & Timing page -------------------------------------------------------------------------------
def key_page(time: str, title: str, alt: bool = False, frame: int = 2) -> Screen:
    s = popup(title, "Key & Timing")
    rows = times(alt)
    shown = time_name(time, alt)
    bar(s, 0, EXAMPLE.root * 100 // 127)
    clist(s, 1, SCALE_NAMES, EXAMPLE.scale)
    clist(s, 2, rows, rows.index(shown))
    bar(s, 3, EXAMPLE.gate)
    bar(s, 4, EXAMPLE.velocity)
    for i in (5, 6, 7):
        cover(s, i)
    label(s, 0, "Root", note_name(EXAMPLE.root))
    label(s, 1, "Scale", SCALE_NAMES[EXAMPLE.scale], kind2="lbl")
    label(s, 2, "Time", shown, kind2="lbl")
    label(s, 3, "Gate", f"{EXAMPLE.gate}%")
    label(s, 4, "Velocity", str(EXAMPLE.velocity))
    common_buttons(s, "Key & Timing")
    frame_column(s, frame)
    mark_page(s)
    return s


# ---- the Chords, Edit Chord and Note Order pages ---------------------------------------------------------
BOX_Y, BOX_H = 58, 136
LOWER_Y, LOWER_H = BOX_Y + BOX_H + 4, LIST_H - BOX_H - 4


def chord_name(c: Chord) -> str:
    return "Custom" if c.type == "Custom" else roman(EXAMPLE.root, EXAMPLE.scale, c)


def chord_row(s: Screen, chords: list[Chord], selected: int | None, st: Settings | None = None) -> None:
    """The mod's chord row: a box a chord in the columns' places, up to 8, each with its notes as voiced (Smooth
    follows the chord before); the selected one outlined"""
    st = st or EXAMPLE
    tones_of = voiced(st.root, st.scale, chords)
    for i in range(8):
        x = column_x(i)
        s.cover(x, BOX_Y, COL - 3, BOX_H, GREY_0A)
        if i >= len(chords):
            continue
        c = chords[i]
        mid = x + (COL - 3) / 2
        s.text(x + 8, BOX_Y + 14, str(i + 1), 5, GREY_57, kind="val")
        s.text(x + COL - 12, BOX_Y + 14, str(c.steps), 5, GREY_57, "end", kind="val")
        tones = tones_of[i]
        s.text(mid, BOX_Y + 40, chord_name(c), 4, WHITE, "middle", kind="val")
        for n, t in enumerate(tones):           # 5 or 6 notes: two columns of 3
            two = len(tones) > 4
            s.text(mid + (0 if not two else -20 if n < 3 else 20), BOX_Y + 64 + 15 * (n % 3 if two else n),
                   note_name(t), 5, WHITE, "middle", kind="val")
        if c.order or c.start != 1:
            seq = sequence(tones, st.octaves, c.order or st.order)
            first = note_name(seq[(c.start - 1) % len(seq)])
            s.text(mid, BOX_Y + 126, f"{c.order or 'Same'} {first}", 5, GREY_77, "middle", kind="val")
    if selected is not None:
        s.outline(column_x(selected) + 2, BOX_Y + 2, COL - 7, BOX_H - 4, WHITE)


def lower(s: Screen, i: int, rows: list[str], at: int, kind: str = "val", own: int = 10**6) -> None:
    clist(s, i, rows, at, kind=kind, y=LOWER_Y, h=LOWER_H, own=own, most=7)


def numbers(n: int) -> list[str]:
    return [str(i + 1) for i in range(n)]


def chords_page() -> Screen:
    s = popup("Arp Fill: Chords", "Chords")
    chords = EXAMPLE.chords
    selected = 1
    chord_row(s, chords, selected)
    rows = PROGRESSIONS + SAVED_CHORDS
    lower(s, 0, rows, rows.index(EXAMPLE_NAME), kind="lbl", own=len(PROGRESSIONS))
    lower(s, 1, numbers(len(chords)), selected)
    lower(s, 2, numbers(128), chords[selected].steps - 1)
    for i in (3, 4, 5, 6, 7):
        cover(s, i, LOWER_Y, LOWER_H)
    label(s, 0, "Progression", EXAMPLE_NAME)
    label(s, 1, "Chord", f"{selected + 1}/{len(chords)}")
    label(s, 2, "Steps", str(chords[selected].steps))
    s.button(3, "Add", "Chord", 1)
    s.button(4, "Delete", "Chord", 1)
    common_buttons(s, "Chords")
    frame_column(s, 0, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


def edit_page(title: str, own: bool) -> Screen:
    """Chord 2 as the scale builds it with Type picked, or with a note added by its pad and Notes picked"""
    s = popup(title, "Edit Chord")
    chords = list(EXAMPLE.chords)
    selected = 1
    c = chords[selected]
    tones = chord_tones(EXAMPLE.root, EXAMPLE.scale, c)
    if own:
        base = chord_tones(EXAMPLE.root, EXAMPLE.scale, Chord(c.degree))[0]
        tones = sorted(tones + [ADDED_NOTE])
        c = chords[selected] = Chord(c.degree, "Custom", steps=c.steps, own=tuple(t - base for t in tones))
        assert chord_tones(EXAMPLE.root, EXAMPLE.scale, c) == tones
    chord_row(s, chords, selected)
    degrees = [f"{d} {roman(EXAMPLE.root, EXAMPLE.scale, Chord(d))}" for d in range(1, 8)]
    note = tones.index(ADDED_NOTE) if own else 0
    voicings = voicing_rows(c, len(tones))
    lower(s, 0, ["All"] + numbers(len(chords)), selected + 1, kind="lbl")
    lower(s, 1, degrees, c.degree - 1)
    lower(s, 2, TYPE_NAMES, TYPE_NAMES.index(c.type), kind="lbl")
    lower(s, 3, voicings, voicings.index(inversion_name(c.inversion)), kind="lbl")
    lower(s, 4, [note_name(t) for t in tones], note)
    for i in (5, 6, 7):
        cover(s, i, LOWER_Y, LOWER_H)
    if own:
        s.text(column_x(5) + 12, LOWER_Y + 20, "Pads: add or remove a note", 1, "#909090")
        s.text(column_x(5) + 12, LOWER_Y + 47, "Delete: remove this note", 1, "#909090")
    label(s, 0, "Chord", f"{selected + 1}/{len(chords)}")
    label(s, 1, "Degree", roman(EXAMPLE.root, EXAMPLE.scale, Chord(c.degree)))
    label(s, 2, "Type", c.type, kind2="lbl")
    label(s, 3, "Voicing", inversion_name(c.inversion), kind2="lbl")
    label(s, 4, "Notes", note_name(tones[note]))
    common_buttons(s, "Edit Chord")
    frame_column(s, 4 if own else 2, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


# ---- 1.2's voicing: 1-5-6-7 in A minor, a bar a chord, as the user's own progression -----------------------
VOICED = Settings(root=45, scale=1, chords=[Chord(d) for d in (1, 5, 6, 7)], octaves=1, order="Up", time="1/16",
                  gate=50, velocity=80)


def every(st: Settings, inv: int) -> Settings:
    """Edit Chord's All on inv: every chord set to it"""
    return replace(st, chords=[replace(c, inversion=inv) for c in st.chords], inversion_all=inv)


def edit_all_page(st: Settings, title: str) -> Screen:
    """Edit Chord with Chord on All: only Chord and Voicing, Voicing selected"""
    s = popup(title, "Edit Chord")
    chord_row(s, st.chords, None, st)
    lower(s, 0, ["All"] + numbers(len(st.chords)), 0, kind="lbl")
    lower(s, 3, ALL_VOICINGS, ALL_VOICINGS.index(inversion_name(st.inversion_all)), kind="lbl")
    for i in (1, 2, 4, 5, 6, 7):
        cover(s, i, LOWER_Y, LOWER_H)
    label(s, 0, "Chord", "All", kind2="lbl")
    label(s, 3, "Voicing", inversion_name(st.inversion_all), kind2="lbl")
    common_buttons(s, "Edit Chord")
    frame_column(s, 3, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


def edit_one_page(st: Settings, selected: int, title: str) -> Screen:
    """Edit Chord on one chord among voiced ones, Voicing selected"""
    s = popup(title, "Edit Chord")
    chord_row(s, st.chords, selected, st)
    c = st.chords[selected]
    tones = voiced(st.root, st.scale, st.chords)[selected]
    degrees = [f"{d} {roman(st.root, st.scale, Chord(d))}" for d in range(1, 8)]
    rows = voicing_rows(c, len(tones))
    lower(s, 0, ["All"] + numbers(len(st.chords)), selected + 1, kind="lbl")
    lower(s, 1, degrees, c.degree - 1)
    lower(s, 2, TYPE_NAMES, TYPE_NAMES.index(c.type), kind="lbl")
    lower(s, 3, rows, rows.index(inversion_name(c.inversion)), kind="lbl")
    lower(s, 4, [note_name(t) for t in tones], 0)
    for i in (5, 6, 7):
        cover(s, i, LOWER_Y, LOWER_H)
    label(s, 0, "Chord", f"{selected + 1}/{len(st.chords)}")
    label(s, 1, "Degree", roman(st.root, st.scale, Chord(c.degree)))
    label(s, 2, "Type", c.type, kind2="lbl")
    label(s, 3, "Voicing", inversion_name(c.inversion), kind2="lbl")
    label(s, 4, "Notes", note_name(tones[0]))
    common_buttons(s, "Edit Chord")
    frame_column(s, 3, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


def seed_page(st: Settings, title: str) -> Screen:
    """Note Order on All with Order on Random: Seed shows, selected"""
    s = popup(title, "Note Order")
    chord_row(s, st.chords, None, st)
    lower(s, 0, ["All"] + numbers(len(st.chords)), 0, kind="lbl")
    lower(s, 1, ORDER_ROWS, ORDER_ROWS.index(st.order), kind="lbl")
    lower(s, 2, numbers(999), st.seed - 1)
    lower(s, 3, OCTAVES, st.octaves - 1)
    lower(s, 4, numbers(8), st.repeat - 1)
    for i in (5, 6, 7):
        cover(s, i, LOWER_Y, LOWER_H)
    label(s, 0, "Chord", "All", kind2="lbl")
    label(s, 1, "Order", st.order, kind2="lbl")
    label(s, 2, "Seed", str(st.seed))
    label(s, 3, "Octaves", str(st.octaves))
    label(s, 4, "Repeat", str(st.repeat))
    common_buttons(s, "Note Order")
    frame_column(s, 2, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


def order_page(title: str, selected: int | None) -> Screen:
    """Note Order on All, or on one chord"""
    s = popup(title, "Note Order")
    chords = EXAMPLE.chords
    chord_row(s, chords, selected)
    n = len(chords)
    lower(s, 0, ["All"] + numbers(n), 0 if selected is None else selected + 1, kind="lbl")
    if selected is None:
        lower(s, 1, ORDER_ROWS, ORDER_ROWS.index(EXAMPLE.order), kind="lbl")
        lower(s, 3, OCTAVES, EXAMPLE.octaves - 1)
        lower(s, 4, numbers(8), EXAMPLE.repeat - 1)
        empty = (2, 5, 6, 7)
        label(s, 0, "Chord", "All", kind2="lbl")
        label(s, 1, "Order", EXAMPLE.order, kind2="lbl")
        label(s, 3, "Octaves", str(EXAMPLE.octaves))
        label(s, 4, "Repeat", str(EXAMPLE.repeat))
    else:
        c = chords[selected]
        seq = sequence(chord_tones(EXAMPLE.root, EXAMPLE.scale, c), EXAMPLE.octaves, c.order or EXAMPLE.order)
        lower(s, 1, CHORD_ORDERS, CHORD_ORDERS.index(c.order or "Same"), kind="lbl")
        lower(s, 2, [f"{k + 1} {note_name(t)}" for k, t in enumerate(seq)], c.start - 1)
        empty = (3, 4, 5, 6, 7)
        label(s, 0, "Chord", f"{selected + 1}/{n}")
        label(s, 1, "Order", c.order or "Same", kind2="lbl")
        label(s, 2, "Start", note_name(seq[c.start - 1]))
    for i in empty:
        cover(s, i, LOWER_Y, LOWER_H)
    common_buttons(s, "Note Order")
    frame_column(s, 1 if selected is None else 2, LOWER_Y, LOWER_H)
    mark_page(s)
    return s


# ---- the Library page ------------------------------------------------------------------------------------
def library_page() -> Screen:
    s = popup("Arp Fill: Library", "Library")
    clist(s, 0, ["Chords", "Rhythms"], 0)
    clist(s, 1, SAVED_CHORDS, SAVED_CHORDS.index(EXAMPLE_NAME), kind="val", width=4)
    for i in (5, 6, 7):
        cover(s, i)
    label(s, 0, "Show", "Chords", kind2="lbl")
    label(s, 1, "Name")
    label(s, 2, "Load")
    label(s, 3, "Save")
    label(s, 4, "Delete")
    common_buttons(s, "Library")
    frame_column(s, 1, width=4)
    mark_page(s)
    return s


# ---- Config: Project Settings -> Arp Fill, and Config -> Mods -> Arp Fill ---------------------------------
BASE = ["Project Settings", "General", "MIDI", "USB", "Metronome", "Firmware", "Mods", "Info"]


def config_screen(title: str, base: int, group: str, items: list[str], values: list[str], selected: int) -> Screen:
    """cConfigEditor with a group open: the base groups, the group's items and values framed (as Global Swing's)"""
    s = Screen(title)
    s.title_bar("Config")
    s.new_list(1, 29, COL * 2 - 3, 394, BASE, selected=base)
    s.new_list(COL * 2 + 1, 29, COL * 4 - 3, 394, items, values=values, selected=selected)
    s.cover(COL * 6 + 1, 29, COL * 2 - 2, 394)
    s.frame(COL * 2 + 1, 31, COL * 4 - 3, 391)
    s.bottom_bar(0b11000100)
    s.button(0, BASE[base], x=COL)
    s.arrow(COL / 2 - 30, 444, up=True)
    s.arrow(COL * 1.5 + 30, 444, up=False)
    s.button(3, group, x=COL * 4)
    s.arrow(COL * 2.5, 444, up=True)
    s.arrow(COL * 5.5, 444, up=False)
    s.button(6, "Back", color=GREY_77)
    s.button(7, "Enter", color=GREY_77)
    s.mark(COL * 2 + 4, 33, COL * 4 - 9, len(items) * 27)
    s.mark(COL * 3 + 3, 428, COL * 2 - 6, 48)
    return s


# ---- the Rhythm page -------------------------------------------------------------------------------------
CUSTOM_RHYTHM = [100, REST, 60, 60, 100, TIE, REST, 80, 100, REST, 60, TIE, TIE, REST, 100, 40]
# Instr per rhythm step: the pattern's instrument text, or None for Default (the fill's instrument).
# Steps 5 and 9 play MIDI 2 (CE's list says "MIDI %d"; the pattern shows M02).
SAMPLES = [(46, "Vox"), (47, "Pad"), (48, "Riser")]         # the project's, as the list shows them (made up)
CUSTOM_INSTR = {4: ("MIDI 2", "M02"), 8: ("MIDI 2", "M02")}


# CE's Fx list as held on Rhythm (interfaceDefs.h's fxNames and fxShortNames, Break pattern left out)
def fx_names(table: str) -> list[str]:
    src = (Path(__file__).resolve().parents[2] / "core/interface/core/interfaceDefs.h").read_text(encoding="utf-8")
    body = re.search(table + r"\[FX_COUNT\]\[FX_NAME_SIZE \+ 4\] = \{(.*?)\};", src, re.S).group(1)
    return re.findall(r'"([^"]*)"', re.sub(r"#else.*?#endif", "", body, flags=re.S))[:45]


FX_LONG, FX_SHORT = fx_names("fxNames"), fx_names("fxShortNames")
CHANCE, ROLL, MACRO_A = 4, 3, 8                             # CE's numbers, as the model takes them
FX_ROW = {CHANCE: "Chance", ROLL: "Roll", MACRO_A: "CC A / MACRO 1"}


def fx_text(type_: int, value: int) -> str:
    """An FX as the pattern shows it, for the few used here (a Roll's value 4 is CE's period 4)"""
    return f"{FX_LONG[FX_SHORT.index(FX_ROW[type_])][0]}{value:3d}"


# The example's step FX, by step: Chance on two notes, a macro on a tie, a Roll
CUSTOM_FX = {2: (CHANCE, 50), 5: (MACRO_A, 90), 7: (ROLL, 4), 10: (CHANCE, 50)}


def rhythm_page(title: str = "Arp Fill: Rhythm", held: bool = False, cursor: int = 4, fx: str = "") -> Screen:
    """fx: "view" the step FX view, "list" with CE's Fx list held open over it"""
    s = popup(title, "Rhythm, step FX" if fx else "Rhythm")
    # the mod's step row: 16 cells a row, two rows for up to 32 steps, three lines of text under each
    cell_w, top, cell_h, gap = 49, LIST_Y, 124, 52
    s.cover(1, top, 797, LIST_H, GREY_0A)
    for row in range(2):
        y = top + 8 + row * (cell_h + gap)
        for i in range(16):
            if (held or fx == "list") and i >= 12:          # under the list: not drawn
                continue
            n = row * 16 + i
            x = 8 + i * cell_w
            mid = x + (cell_w - 6) / 2
            inside = n < len(CUSTOM_RHYTHM)
            s.rect(x, y, cell_w - 6, cell_h, GREY_08 if inside else BLACK)
            if inside:
                v = CUSTOM_RHYTHM[n]
                if v == TIE:
                    s.rect(x + 4, y + cell_h - 14, cell_w - 14, 10, GREY_57)  # a bar at the foot of its box
                elif v == REST:
                    s.parts.append(f'<circle cx="{mid:g}" cy="{y + cell_h - 10:g}" r="3" fill="{GREY_57}"/>')
                else:
                    hgt = (cell_h - 8) * v // 100
                    s.rect(x + 4, y + cell_h - hgt - 4, cell_w - 14, hgt, WHITE)
            s.text(mid, y + cell_h + 11, str(n + 1), 5, GREY_57 if inside else GREY_33, "middle", kind="val")
            if inside and n in CUSTOM_INSTR:
                s.text(mid, y + cell_h + 26, CUSTOM_INSTR[n][1], 5, WHITE, "middle", kind="val")
            if inside and n in CUSTOM_FX:
                s.text(mid, y + cell_h + 41, fx_text(*CUSTOM_FX[n]), 5, WHITE, "middle", kind="val")
            if n == cursor:
                s.frame(x - 2, y - 2, cell_w - 2, cell_h + 4)
    if not held and fx != "list":                           # over the list's place
        s.text(792, 41, "Instrument: Level and Instrument" if fx else "FX1 or FX2: step FX", 1, GREY_77, "end")
    label(s, 0, "Rhythm", "Custom", kind2="lbl")
    label(s, 1, "Length", str(len(CUSTOM_RHYTHM)))
    label(s, 2, "Step", str(cursor + 1))
    if fx:
        kind, value = CUSTOM_FX[cursor]
        label(s, 3, "FX", FX_ROW[kind], kind2="lbl")
        label(s, 4, "Value", str(value))
    else:
        label(s, 3, "Level", "100%")
        label(s, 4, "Instrument", CUSTOM_INSTR[cursor][0] if cursor in CUSTOM_INSTR else "Default")
    common_buttons(s, "Rhythm")
    s.frame(column_x(3 if fx == "list" else 4), 423, COL - 1, 55)
    if held or fx == "list":                    # CE's Instrument popup (showInstrumentsPopup), or its Fx one
        if held:
            rows = ["Default"] + [f"Synth {n} (ACD)" for n in (1, 2, 3)] + [f"{n}. {t}" for n, t in SAMPLES] \
                + [f"{50 + n}. MIDI Channel {n}" for n in range(1, 17)]
            name, lines, at, start, high = "Instruments", 14, len(rows) - 15, len(rows) - 15 - 6, 390
        else:
            rows = [r[:21] for r in FX_LONG]    # lineTextLenMax
            at = FX_SHORT.index(FX_ROW[CUSTOM_FX[cursor][0]])
            name, lines, start, high = "Fx", 15, at - 7, 420
        s.rect(601, 0, 199, 480, GREY_0A)
        s.rect(601, 0, 199, 28, WHITE)
        s.text(620, 14, name, 4, BLACK)
        boxes = s.new_list(601, 30, 198, high, [""] * len(rows), selected=at, lines=lines, start=start)
        for n, (_, by, _, bh) in enumerate(boxes):
            s.text(613, by + bh / 2, rows[start + n], 1, WHITE, kind="val")
        s.mark(604, 3, 192, high + 30)
        s.mark(2, 427, 596, 50)
        return s
    mark_page(s)
    return s


# ---- the Pattern page, and after Fill --------------------------------------------------------------------
SYNTHS = {64: "S1", 65: "S2", 66: "S3"}         # the synth instruments, as the pattern shows them


def with_arp(p: Pattern, written: dict, track: int, instr: str, fx: bool) -> Pattern:
    for step, w in written.items():
        own = instr if w.instrument is None else SYNTHS[w.instrument]
        st = Step(w.note, "--" if w.note == "OFF" else own, m=w.m, v=w.v)
        if fx and w.q is not None:
            st.fx1 = f"q{w.q:3d}"   # Gate Length in FX 1
        if fx and w.fx:
            st.fx2 = fx_text(*w.fx) # the rhythm step's FX in FX 2
        p.tracks[track][step] = st
    return p


def pattern_page() -> Screen:
    p = with_arp(drums(), fill(EXAMPLE, 64), 0, "S1", True)
    s = pattern_screen("Arp Fill: Pattern page", p, cursor_step=CURSOR_ROW - 1, cursor_track=0, column=0,
                       right_label="Arp Fill", names_kind="demo", state="play")
    s.rect(1, 425, 797, 54, GREY_0A)
    s.bottom_bar()
    label(s, 0, "Root", note_name(EXAMPLE.root))
    label(s, 1, "Progression", EXAMPLE_NAME)
    label(s, 2, "Time", EXAMPLE.time, kind2="lbl")
    label(s, 3, "Gate", f"{EXAMPLE.gate}%")
    label(s, 4, "Order", EXAMPLE.order, kind2="lbl")
    common_buttons(s, "Pattern")
    s.frame(column_x(3), 423, COL - 1, 55)
    # Arp Fill's blue line round the page, under the title bar (arpfillCe.cpp, border())
    s.parts.append('<rect x="1.5" y="30.5" width="797" height="448" fill="none" stroke="#2F9BFF" stroke-width="3"/>')
    s.mark(OFFSET + 1, POS_Y + 27, TRACK_W - 2, STEP_H * 15 - 28)
    s.mark(2, 427, 796, 50)
    s.mark(560, 3, 236, 22)
    return s


PER_BAR = Settings(root=48, scale=2, chords=[Chord(1)], octaves=1, order="Up", time="5/bar", gate=50, velocity=80)


def per_bar_after() -> Screen:
    p = drums()
    p.length = 16
    with_arp(p, fill(PER_BAR, 16), 0, "S1", False)
    s = pattern_screen("Arp Fill: 5/bar after Fill", p, cursor_step=CURSOR_ROW - 1, cursor_track=0, column=2,
                       mic_vol=True, right_label="Micro-move", names_kind="demo")
    from patternscreen import page1
    page1(s, p)
    x = OFFSET + 1
    s.mark(x, POS_Y + 27, TRACK_W - 2, STEP_H * 15 - 28)
    return s


# The page's examples: an empty track of a 64-step pattern, with Synth 1 the instrument used last. Their
# settings are the ones the page's steps set; the rest are a new project's (Gate 50%, Velocity Inst).
EXAMPLE_ARP = Settings(root=45, scale=1, order="Up-Down")
EXAMPLE_CHORDS = Settings(root=45, scale=1, time="1/8", gate=100,       # 1-6-3-7, E5 added to chord 2's F4 A4 C5
                          chords=[Chord(1), Chord(6, "Custom", own=(0, 4, 7, 11)), Chord(3), Chord(7)])
EXAMPLE_RHYTHM = Settings(root=45, scale=1, rhythm=[100, 60, 60, 60], instruments=[None, None, 65, None])
EXAMPLE_FX = Settings(root=45, scale=1, order="Up-Down", rhythm=[100, 60, 60, 60], fx=[None, (CHANCE, 50), None, (ROLL, 4)])


def example_screen(title: str, settings: Settings, cursor_step: int, mic_vol: bool = False) -> Screen:
    """The pattern after Fill, the cursor on the arp's track: page 3 of the bottom bar stays"""
    p = with_arp(drums(), fill(settings, 64), 0, "S1", True)
    s = pattern_screen(title, p, cursor_step=cursor_step, cursor_track=0, column=0, mic_vol=mic_vol,
                       names_kind="demo")
    page3_all(s)
    s.mark(OFFSET + 1, POS_Y + 27, TRACK_W - 2, STEP_H * 15 - 28)
    return s


def main() -> None:
    write("arpfill-button.svg", button_screen(),
          "Page 3 of the Pattern screen's bottom bar with Humanize, Copy to New, Trk Len, Visual and Arp Fill")
    write("arpfill-key.svg", key_page("1/16", "Arp Fill: Key & Timing"),
          "Arp Fill's Key & Timing page: Root A3, Scale Minor, Time 1/16, Gate 50%, Velocity 80")
    write("arpfill-perbar.svg", key_page("5/bar", "Arp Fill: Key & Timing, 5/bar"),
          "Arp Fill's Key & Timing page with Time 5/bar, from the list's notes-per-bar part")
    write("arpfill-tnames.svg", key_page("3/16", "Arp Fill: Key & Timing, triplet and dotted names", alt=True),
          "Arp Fill's Key & Timing page with Time names set to Triplet, dotted: 3/16 shows as 1/8D")
    write("arpfill-chords.svg", chords_page(),
          "Arp Fill's Chords page: Progression Verse (saved on the card), four chords, chord 2 selected, 8 steps")
    write("arpfill-editchord.svg", edit_page("Arp Fill: Edit Chord", False),
          "Arp Fill's Edit Chord page: chord 2, degree VI, Triad, 1st inversion, and its notes")
    write("arpfill-editnotes.svg", edit_page("Arp Fill: Edit Chord, Notes", True),
          "Arp Fill's Edit Chord page with Notes selected: G4 added with its pad, the chord reads Custom")
    write("arpfill-editall.svg", edit_all_page(every(VOICED, NEAR_ROOT), "Arp Fill: Edit Chord, All on Near root"),
          "Arp Fill's Edit Chord page on All, Voicing Near root: 1-5-6-7 in A minor, chords 2 to 4 an octave down")
    write("arpfill-editall-smooth.svg", edit_all_page(every(VOICED, SMOOTH), "Arp Fill: Edit Chord, All on Smooth"),
          "Arp Fill's Edit Chord page on All, Voicing Smooth: each chord as close as it can be to the one before")
    smooth = every(VOICED, SMOOTH)
    mixed = replace(smooth, chords=smooth.chords[:3] + [replace(smooth.chords[3], inversion=2)])
    write("arpfill-editmixed.svg", edit_one_page(mixed, 3, "Arp Fill: Edit Chord, chord 4 on 2nd"),
          "Arp Fill's Edit Chord page on chord 4, set to its 2nd inversion among chords on Smooth")
    write("arpfill-order.svg", order_page("Arp Fill: Note Order, All", None),
          "Arp Fill's Note Order page on All: Order Up-Down, Octaves 1, Repeat 1")
    write("arpfill-seed.svg", seed_page(replace(smooth, order="Random", seed=7), "Arp Fill: Note Order, Random"),
          "Arp Fill's Note Order page on All with Order Random: Seed shows, on 7")
    write("arpfill-orderchord.svg", order_page("Arp Fill: Note Order, one chord", 3),
          "Arp Fill's Note Order page on chord 4: Order Down, Start on its 2nd note")
    write("arpfill-rhythm.svg", rhythm_page(),
          "Arp Fill's Rhythm page: a 16-step Custom rhythm with hits, rests and ties, step 5 selected")
    write("arpfill-instruments.svg", rhythm_page("Arp Fill: Rhythm, the instrument list", held=True),
          "Arp Fill's Rhythm page with the Instrument button held: the instrument list, on MIDI channel 2")
    write("arpfill-stepfx.svg", rhythm_page("Arp Fill: Rhythm, step FX", cursor=2, fx="view"),
          "Arp Fill's Rhythm page in its step FX view: step 3 has Chance 50, and three other steps have an FX")
    write("arpfill-fxlist.svg", rhythm_page("Arp Fill: Rhythm, the Fx list", cursor=2, fx="list"),
          "Arp Fill's Rhythm page with FX1 held: CE's Fx list, on Chance")
    write("arpfill-library.svg", library_page(),
          "Arp Fill's Library page: the progressions saved on the card, Verse selected")
    write("arpfill-pattern.svg", pattern_page(),
          "Arp Fill's Pattern page while the pattern plays: the arp written in track 1, the settings below")
    write("arpfill-after.svg", per_bar_after(),
          "After Fill with Time 5/bar: five notes in 16 steps, placed with Micro-move, ended with OFF")
    write("arpfill-example1.svg", example_screen("Arp Fill: example 1", EXAMPLE_ARP, CURSOR_ROW),
          "Example 1 after Fill, steps 1 to 15: A3 C4 E4 C4 again and again, a note on every step")
    write("arpfill-example2.svg", example_screen("Arp Fill: example 2", EXAMPLE_CHORDS, 16),
          "Example 2 after Fill, steps 10 to 24: the first chord's A3 C4 E4, then F4 A4 C5 E5 from step 17")
    write("arpfill-example3.svg", example_screen("Arp Fill: example 3", EXAMPLE_RHYTHM, CURSOR_ROW, mic_vol=True),
          "Example 3 after Fill, in the Volume view, steps 1 to 15: every fourth note, from step 3, plays Synth 2")
    write("arpfill-example4.svg", example_screen("Arp Fill: example 4", EXAMPLE_FX, CURSOR_ROW),
          "Example 4 after Fill, steps 1 to 15: Chance 50 in FX 2 on every 2nd note of 4, a Roll on every 4th")
    bars = lambda st: replace(st, chords=[replace(c, steps=4) for c in st.chords])  # noqa: E731
    write("arpfill-voicing-root.svg", example_screen("Arp Fill: every chord on Root", bars(VOICED), CURSOR_ROW),
          "1-5-6-7 in A minor after Fill, a chord every 4 steps, every chord on Root: each chord climbs higher")
    write("arpfill-voicing-near.svg", example_screen("Arp Fill: All on Near root", bars(every(VOICED, NEAR_ROOT)),
                                                     CURSOR_ROW),
          "The same with All on Near root: chords 2 to 4 an octave down, close to A3")
    write("arpfill-voicing-smooth.svg", example_screen("Arp Fill: All on Smooth", bars(smooth), CURSOR_ROW),
          "The same with All on Smooth: each chord's notes as close as they can be to the chord before")
    am = Settings(root=45, scale=1, chords=[Chord(1, steps=64)], order="Up", time="1/16", gate=50, velocity=80)
    write("arpfill-repeat.svg", example_screen("Arp Fill: Repeat 2", replace(am, repeat=2), CURSOR_ROW),
          "A minor after Fill, Up with Repeat 2: each note twice, A3 A3 C4 C4 E4 E4")
    write("arpfill-pedal.svg", example_screen("Arp Fill: Lo pedal", replace(am, order="Lo pedal"), CURSOR_ROW),
          "A minor after Fill, Order Lo pedal: A3 between each of the others, A3 C4 A3 E4")
    write("arpfill-bar.svg", config_screen("Arp Fill: Project Settings", 0, "Arp Fill",
                                           ["Bar length", "Rests and ties", "Note placement"],
                                           ["Metronome", "Mute note", "Exact"], 0),
          "Config, Project Settings, Arp Fill: Bar length Metronome, Rests and ties Mute note, Note placement Exact")
    write("arpfill-names.svg", config_screen("Arp Fill: Config, Mods", 6, "Arp Fill", ["Arp Fill", "Time names"],
                                             ["On", "Fractions"], 1),
          "Config, Mods, Arp Fill: the switch for new projects, and Time names Fractions")


if __name__ == "__main__":
    main()
