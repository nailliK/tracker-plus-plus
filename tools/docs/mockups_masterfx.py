# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The Master FX mod's mockups (docs/mods/masterfx.md): the Master page's three lists, a plugin's
labels on the Reverb page, a plugin's own knobs and the Ducks list on the Limiter page, Glue's page
with its Tracks list, and the Bypassed and Missing states.

The screens are CE's (core/interface/masterParams/gMasterParams.cpp: showMasterScreen,
showReverbScreen, showLimiterScreen and the framesPlaces), with Master FX's additions from the same
file (showMasterfxLists, showMasterfxOwnKnobs, showMasterfxLimiterColumn, showMasterfxDucks). The lists are CE's cList
(core/libs/NewDisplay/list.cpp) in activeListColors: rows of 27 px, a white outline on the choice,
marked rows in red. The Sidechain and Ducks (Tracks) lists show kListRowsShown rows (14, gMasterParams.cpp)
and scroll, with cList's scroll bar; the Ducks list draws its cursor row in red as well. The lists' rows are masterfx::refreshChoices' (Stock, the pack in its order, then
the card's files), the labels and knobs the plugins' own (masterfx-sdk/pack/pack.cpp, glue.cpp,
compressor.cpp), and the values CE's defaults as its show functions print them, or the plugins'
defaults as their format() prints them. An own knob's bar is masterfx::ownKnobPercent: its step
times 100 over its steps less one.

    python tools/docs/mockups_masterfx.py
"""
from __future__ import annotations

from pathlib import Path

from svgscreen import BLACK, COL, GREY_33, GREY_57, GREY_77, RED, WHITE, Screen

OUT = Path(__file__).resolve().parents[2] / "docs" / "mods" / "img"

# masterfx::refreshChoices: Stock, then the slot's plugins of the pack, in masterfxPack.inc's order
REVERBS = ["Stock", "Freeverb", "Plate", "Spring", "Shimmer", '"Gated"', "Reverse"]
DELAYS = ["Stock", "Tape", "BBD"]
LIMITERS = ["Stock", "Glue", "Compressor"]

# The Limiter page's Ducks list, and Glue's Tracks list (masterfx.cpp kDuckNames) and CE's Sidechain list (masterParams.h
# limiterSidechainListTxt: the tracks' names are the project's, "Track 1" to "Track 8" in a new one)
SYNTHS = [f"Synth {n}" for n in range(1, 7)]          # MT_SYNTH_PARTS
DUCKS = ["Master"] + [f"Track {n}" for n in range(1, 9)] + SYNTHS
SIDECHAIN = ["Disable"] + [f"Track {n}" for n in range(1, 9)] + ["Line in L", "Line in R"] + SYNTHS
SIDECHAIN_KINDS = ["lbl"] + ["demo"] * 8 + ["lbl"] * (2 + len(SYNTHS))
ROWS_SHOWN = 14                 # gMasterParams.cpp kListRowsShown: longer lists scroll
ROW_H = 27

LIST_Y, LIST_H = 29, 394        # the lists and bars of the Master pages
FRAME_Y, FRAME_H = 31, 391      # framesPlaces


def write(name: str, screen: Screen, desc: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(screen.svg(desc), encoding="utf-8", newline="\n")
    print("wrote", OUT / name)


# -- CE's parts of the Master pages -----------------------------------------------------------
def column_x(i: int) -> int:
    return COL * i + 2


def bar(s: Screen, i: int, value) -> None:
    s.bar(column_x(i), LIST_Y, COL - 3, LIST_H, value)


def cover(s: Screen, first: int, columns: int) -> None:
    """blankSpaceCover[0]: the columns with nothing in them"""
    s.cover(column_x(first), LIST_Y, COL * columns - 3, LIST_H)


def scrolling_list(s: Screen, i: int, rows: list[str], at: int, kinds, marked, cursor: str) -> list[tuple]:
    """cList::update with more rows than ROWS_SHOWN: the rows from cList::setData's textListPos, the
    outline on row `at` (barPos), w_bar = width - 13, and the scroll bar (colors[6] track, colors[2]
    thumb) at width - 6, its thumb placed by the cursor"""
    x, y, w, h = column_x(i), LIST_Y, COL - 3, LIST_H
    n, lines = len(rows), ROWS_SHOWN
    if at <= lines - 2:
        first = 0
    elif at >= n - 2:
        first = n - lines
    else:
        first = at - (lines - 2)
    s.cover(x, y, w, h)
    top, w_bar = y + 4, w - 13
    s.outline(x + 3, top + (at - first) * ROW_H, w_bar, ROW_H, WHITE, 1)
    clip = f"clip{len(s.parts)}"
    s.parts.append(f'<clipPath id="{clip}"><rect x="{x:g}" y="{top:g}" width="{w_bar:g}" '
                   f'height="{ROW_H * lines:g}"/></clipPath>')
    s.parts.append(f'<g clip-path="url(#{clip})">')
    boxes = []
    for r in range(first, first + lines):
        color = RED if r in marked else cursor if r == at else WHITE
        s.text(x + 13, top + (r - first) * ROW_H + ROW_H / 2, rows[r], 1, color,
               kind=kinds[r] if kinds else "lbl")
        boxes.append((x + 3, top + (r - first) * ROW_H, w_bar, ROW_H))
    s.parts.append("</g>")
    track = h - 14
    thumb = max(2, track * lines // n)
    s.rect(x + w - 6, top + 4, 3, (top + h - 10) - (top + 4), BLACK)
    s.rect(x + w - 5, top + 6 + at * (track - thumb) // n, 2, thumb, GREY_57)
    return boxes


def clist(s: Screen, i: int, rows: list[str], at: int, kinds=None, marked=(), cursor: str = WHITE) -> list[tuple]:
    """A cList in column i: the outline on row `at`, marked rows red (its selectTab)"""
    if len(rows) > ROWS_SHOWN:
        return scrolling_list(s, i, rows, at, kinds, marked, cursor)
    colors = [RED if r in marked else WHITE for r in range(len(rows))]
    if kinds is None:
        return s.new_list(column_x(i), LIST_Y, COL - 3, LIST_H, rows, selected=at, lines=len(rows),
                          row_colors=colors)
    # rows of different kinds: the list drawn empty, then each row's text as its kind
    boxes = s.new_list(column_x(i), LIST_Y, COL - 3, LIST_H, [""] * len(rows), selected=at,
                       lines=len(rows))
    for r, (text, kind) in enumerate(zip(rows, kinds)):
        bx, by, bw, bh = boxes[r]
        s.text(column_x(i) + 13, by + bh / 2, text, 1, colors[r], kind=kind)
    return boxes


def label(s: Screen, i: int, text: str, text2: str = "", kind: str = "lbl", kind2: str = "val",
          dim: bool = False) -> None:
    """A bottom label: value 1 is two lines, the second in font 2 and colors[3]"""
    if text2:
        s.button(i, text, text2, 1, color=GREY_33 if dim else GREY_77, color2=GREY_57 if dim else WHITE,
                 font2=2, kind=kind, kind2=kind2)
    else:
        s.button(i, text, kind=kind)


def frame(s: Screen, place: int) -> None:
    s.frame(COL * place + 1, FRAME_Y, COL - 3, FRAME_H)


def mark_column(s: Screen, i: int, columns: int = 1, label_too: bool = True) -> None:
    s.mark(column_x(i), LIST_Y, COL * columns - 3, LIST_H + (55 if label_too else 0))


# -- the pages ---------------------------------------------------------------------------------
def master_page(title: str, choices=(0, 0, 0), texts=None, lists=None, place: int = 1) -> Screen:
    """showMasterScreen with the mod On: the Reverb, Delay and Limiter lists in columns 1 to 3"""
    s = Screen(title)
    s.title_bar("Master 1/4", title_kind="val")     # "Master 1/" MT_MIXER_PAGES
    s.bottom_bar()
    bar(s, 0, 81)                                           # MASTER_VOLUME_DEFAULT
    lists = lists or (REVERBS, DELAYS, LIMITERS)
    for slot in range(3):
        clist(s, 1 + slot, lists[slot], choices[slot])
    cover(s, 4, 1)
    s.new_list(column_x(5), LIST_Y, COL - 3, LIST_H,
               ["Hard Clip", "Soft Clip", "Saturate", "Overdrive", "Drive+"], selected=0, lines=5)
    bar(s, 6, 0)
    bar(s, 7, 0)
    texts = texts or [lists[slot][choices[slot]] for slot in range(3)]
    label(s, 0, "Volume", "0.00 dB")
    for slot, word in enumerate(("Reverb", "Delay", "Limiter")):
        label(s, 1 + slot, word, texts[slot], kind2="lbl")
    label(s, 4, "EQ")
    label(s, 5, "Saturation", "Hard Clip", kind2="lbl")
    label(s, 6, "Bass Boost", "0")
    label(s, 7, "Space", "0")
    frame(s, place)
    return s


def reverb_page(title: str, words, place: int = 0) -> Screen:
    """showReverbScreen: Size, Damping, Predelay, Diffusion (or the plugin's words), Line in, Back"""
    s = Screen(title)
    s.title_bar(words[0], title_kind=words[1])
    s.bottom_bar()
    values = (50, 50, 50, 80)                               # DEFAULT_REVERB_*: 0.5, 0.5, 0.5, 0.68 of 0.85
    for i, v in enumerate(values):
        bar(s, i, v)
        label(s, i, words[2][i], str(v))
    bar(s, 4, 0)                                            # the Line in send, muted in a new project
    label(s, 4, "Line in", "-inf dB", dim=True)
    cover(s, 5, 3)
    label(s, 7, "Back")
    frame(s, place)
    return s


def limiter_page(title: str, title_kind: str, words, column4, own=(), place: int = 5,
                 first=((10, "0.100s"), (0, "0.001s"), (92, "-6.00 dB")), column3=None) -> Screen:
    """showLimiterScreen: Attack, Release, Threshold (CE's, with the plugin's words, or the plugin's
    own knobs in their place), Gain Reduce, column 4 (CE's Sidechain list or Glue's Tracks list), the
    plugin's own knobs in 5 and 6, Back. With column3 (a ducking plugin: CE's Sidechain list moved
    to column 3, before the Ducks list in column 4, showMasterfxDucks), the Gain Reduce meter is
    column 7's bar, labelled Gain Reduce over Back (showMasterfxLimiterMeter)"""
    s = Screen(title)
    s.title_bar(title, title_kind=title_kind)
    s.bottom_bar()
    for i, (v, text) in enumerate(first):                  # CE's defaults, or the plugin's
        bar(s, i, v)
        label(s, i, words[i], text)
    if column3 is None:
        bar(s, 3, None)
        label(s, 3, "Gain Reduce")
    else:
        rows, at, kinds, marked, word, text, text_kind = column3
        clist(s, 3, rows, at, kinds, marked, RED if rows is DUCKS else WHITE)
        label(s, 3, word, text, kind2=text_kind)
    rows, at, kinds, marked, word, text, text_kind = column4
    clist(s, 4, rows, at, kinds, marked, RED if rows is DUCKS else WHITE)
    label(s, 4, word, text, kind2=text_kind)
    for k, (name, v, text) in enumerate(own):
        bar(s, 5 + k, v)
        label(s, 5 + k, name, text)
    if column3 is None:
        cover(s, 5 + len(own), 3 - len(own))
        label(s, 7, "Back")
    else:
        if len(own) < 2:
            cover(s, 5 + len(own), 2 - len(own))
        bar(s, 7, None)
        label(s, 7, "Gain Reduce", "Back", kind2="lbl")
    frame(s, place)
    return s


CE_LIMITER = ("LimiterAtt", "LimiterRls", "LimiterThr")
# showMasterfxLimiterWords: a plugin that doesn't name CE's knobs gets these, not CE's LimiterAtt...
PLUGIN_LIMITER = ("Attack", "Release", "Threshold")
# compressor.cpp: Ratio 4 of 1-20 by 0.5 (step 6 of 38), Makeup 0 of 0-12
COMPRESSOR_KNOBS = (("Ratio", 15, "4.0:1"), ("Makeup", 0, "+0.0 dB"))
SIDECHAIN_OFF = (SIDECHAIN, 0, SIDECHAIN_KINDS, (), "Sidechain", "Disable", "lbl")
# CE's Sidechain list on Track 1 (the kick), its name as a new project has it
SIDECHAIN_KICK = (SIDECHAIN, 1, SIDECHAIN_KINDS, (), "Sidechain", "Track 1", "demo")
# Compressor's Ducks list in column 3: on Master, as a new project has it
DUCKS_MASTER = (DUCKS, 0, None, (), "Ducks", "Master", "val")
# glue.cpp: Attack step 40 of 0-60 (10 ms), Release step 12 of 0-32 (200 ms), Threshold -12 of -40-0
# by 0.5 (step 56 of 80); Ratio 4 of 1-10 by 0.1 (step 30 of 90), Makeup 0 of 0-12
GLUE_WORDS = ("Attack", "Release", "Threshold")
GLUE_FIRST = ((66, "10.0 ms"), (37, "200 ms"), (70, "-12.0 dB"))
GLUE_KNOBS = (("Ratio", 33, "4.0:1"), ("Makeup", 0, "+0.0 dB"))


def glue_page(title: str, tracks_at: int, marked, text: str, place: int) -> Screen:
    """Glue's page: its own Attack, Release and Threshold in columns 0 to 2, the Tracks list always up
    in column 4, Ratio and Makeup in 5 and 6"""
    tracks = (DUCKS, tracks_at, None, marked, "Tracks", text, "val")
    return limiter_page(title, "val", GLUE_WORDS, tracks, GLUE_KNOBS, place, GLUE_FIRST)


def main() -> None:
    # 1. the Master page with the mod On: Shimmer, BBD and Glue picked, the Reverb list selected
    s = master_page("Master FX: the Master page", (4, 2, 1))
    mark_column(s, 1, 3)
    write("masterfx-master.svg", s, "The Master page with Master FX On: the Reverb, Delay and Limiter "
                                     "lists, with Shimmer, BBD and Glue picked")

    # 2. the Reverb page with Shimmer: its words for Size, Damping and Diffusion
    s = reverb_page("Master FX: a plugin's words on the Reverb page",
                    ("Reverb: Shimmer", "val", ("Decay", "Tone", "Predelay", "Shimmer")))
    s.mark(0, 0, 800, 28, pad=0)
    for i in (0, 1, 3):
        s.mark(COL * i + 3, 428, COL - 6, 48)
    write("masterfx-reverb.svg", s, "The Reverb page with Shimmer: the title names it, and its words "
                                     "Decay, Tone and Shimmer replace Size, Damping and Diffusion")

    # 3. the Limiter page with Compressor: its own knobs in columns 5 and 6, Ratio selected; CE's
    # Sidechain list in column 3, the Ducks list in 4, the Gain Reduce meter above Back
    s = limiter_page("Compressor", "val", PLUGIN_LIMITER, DUCKS_MASTER, COMPRESSOR_KNOBS, place=5,
                     column3=SIDECHAIN_OFF)
    s.mark(0, 0, 800, 28, pad=0)
    mark_column(s, 5, 2)
    for i in (0, 1, 2):
        s.mark(COL * i + 3, 428, COL - 6, 48)
    write("masterfx-knobs.svg", s, "The Limiter page with Compressor: its name as the title, Attack, "
                                    "Release and Threshold, and its own knobs Ratio and Makeup in "
                                    "columns 5 and 6")

    # 4. the kick's Track 1 as the key in column 3, then the Ducks list in column 4: Track 3 and
    # Synth 1 marked; the Gain Reduce meter above Back
    ducks = (DUCKS, 9, None, (3, 9), "Ducks", "2 tracks", "val")
    s = limiter_page("Compressor", "val", PLUGIN_LIMITER, ducks, COMPRESSOR_KNOBS, place=4,
                     column3=SIDECHAIN_KICK)
    mark_column(s, 3, 2)
    mark_column(s, 7)
    write("masterfx-ducks.svg", s, "The Limiter page's Ducks list: Track 3 and Synth 1 marked, so "
                                    "the key turns those two down instead of the master")

    # 5. Glue's page on the master: its own Attack, Release and Threshold, Tracks, Ratio and Makeup
    s = glue_page("Glue", 0, (), "Master", 0)
    s.mark(0, 0, 800, 28, pad=0)
    mark_column(s, 0, 3)
    mark_column(s, 4, 3)
    write("masterfx-glue.svg", s, "Glue's page: its own Attack, Release and Threshold, the Tracks list "
                                   "on Master, Ratio and Makeup")

    # 6. Glue on the drums: Track 1, 2 and 3 marked in the Tracks list
    s = glue_page("Glue", 3, (1, 2, 3), "3 tracks", 4)
    mark_column(s, 4)
    write("masterfx-glue-tracks.svg", s, "Glue's Tracks list: Track 1, 2 and 3 marked, so only those "
                                          "three are compressed, together")

    # 7. the time guard has stopped Glue: the Limiter column says Bypassed
    s = master_page("Master FX: a bypassed plugin", (4, 2, 1), texts=["Shimmer", "BBD", "Bypassed"], place=3)
    s.mark(COL * 3 + 3, 428, COL - 6, 48)
    write("masterfx-bypassed.svg", s, "The Master page with the Limiter slot's plugin stopped by the "
                                       "time guard: its column says Bypassed")

    # 8. the project's Limiter file isn't on the card: Missing in the list and the column
    s = master_page("Master FX: a missing plugin", (4, 2, 3),
                    lists=(REVERBS, DELAYS, LIMITERS + ["Missing"]), place=3)
    mark_column(s, 3)
    write("masterfx-missing.svg", s, "The Master page with the project's Limiter plugin missing from "
                                      "the card: Missing in the list and under the column")

    # 9. Compressor picked: the list says Compressor, the column its short name, Comp
    # (masterfx::choiceColumnName; compressor.cpp's name "Compressor\0Comp")
    s = master_page("Master FX: a short name under the column", (4, 2, 2),
                    texts=["Shimmer", "BBD", "Comp"], place=3)
    s.mark(COL * 3 + 3, 428, COL - 6, 48)
    write("masterfx-comp.svg", s, "The Master page with Compressor picked in the Limiter list: the "
                                   "column under it says its short name, Comp")


if __name__ == "__main__":
    main()
