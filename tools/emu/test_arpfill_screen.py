# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Arp Fill's pages as the unit draws them (screen_rig.py): the device test's project opened in the boot
rig, the Pattern screen left and come back to, Arp Fill opened with the buttons a user presses, and every
page drawn from the frame CE's display code sends. Each page is saved as a picture to compare with the
mockups (docs/mods/img/arpfill-*.svg), and checked for what the user page's steps say is there.

Arp Fill 1.0 failed on the unit in two ways no other rig could show (docs/mt/PAST_FAILURES.md): the
labels' second lines (the values) weren't drawn, as cLabel draws one only with a value of 1 or more,
and Arp Fill's own control (page dots, chord boxes, step boxes) was gone after the Pattern screen had
been left once, as CE deletes its controls then and Arp Fill kept the old handle.

    python tools/emu/test_arpfill_screen.py <axf> <source project> [<out folder>]

The source project is read only (make_arpfill_test_projects.py copies it). Pictures go to
<out folder>/<axf name>/, build/test_out/arpfill_screens by default.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs"))
import arpfill_model as model  # noqa: E402
import make_arpfill_test_projects as projects  # noqa: E402
from screen_rig import ScreenRig  # noqa: E402

REC, SHIFT, PATTERN, SONG = 28, 29, 22, 17       # interfaceButtonRec, Shift, Pattern, Song
DELETE = 27                                      # interfaceButtonDelete
LIB = "Mods/Arp Fill"                            # the Library's folder on the card
LONG_NAME = "arp-fill-save-very long WWWW.+@x"   # 32 characters; 15 ran over their column on the unit (diag11)
OTHER_NAME = "zz a name that is not selected.."  # 32 too: the Library's list, four columns wide, has it whole
VALUE_WIDTH = 94                                 # a value's most pixels under its column (kColumnWidth - 6)
BUTTON = list(range(8))                          # interfaceButton0-7, under the screen
LABELS = (0, 420, 800, 480)                      # the bottom row of labels
DOTS = (500, 455, 600, 471)                      # Arp Fill's page dots, under More (kColumnWidth * 5 ...)
LISTS = (0, 60, 800, 420)                        # the page between the title and the labels
CHORD_ROW = (0, 60, 800, 192)                    # the chord boxes above the lists (kListY, kRowH)
INSTRUMENT, FX1, FX2 = 19, 20, 21                # the Instrument, FX1 and FX2 keys
TITLES = ("Key & Timing", "Chords", "Edit Chord", "Note Order", "Rhythm", "Library", "Pattern")
KEY, CHORDS, EDIT, ORDER, RHYTHM, LIBRARY, PATTERN_PAGE = range(7)
FRAME_BYTES = 8172                               # kFrameControlBytes: a control past it isn't drawn
GRAY = 0x0A0A0A                                  # an empty column's panel, as CE's Fill covers one
SCREEN = (0, 0, 800, 480)
BORDER_BLUE = 0x2F9BFF                            # the Pattern page's border (kBorderBlue)
BORDER_EDGES = ((0, 29, 800, 32), (0, 477, 800, 480), (0, 32, 3, 477), (797, 32, 800, 477))  # under the title bar
BORDER_PIXELS = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in BORDER_EDGES)
TIE_GRAY = 0x575757                               # a tie's bar (kGrey57); rests' dots and numbers too
TIE_BOX = (57, 66, 100, 190)                      # step 2's box (cellX(1), cellY(1), kCellW - 6, kCellH)
TIE_GAP = (51, 66, 57, 190)                       # the gap between steps 1 and 2
TIE_PIXELS = 35 * 10                              # kCellW - 14 by 10
SETTINGS = "_ZN4mods7arpfill13settingsStoreE"
CHORDS_AT, ORDER_AT, CHORD_AT, CHORD_SIZE = 2, 4, 16, 12   # offsetof(Settings, ...), sizeof(Chord)
VOICINGS = ["Root", "1st", "2nd", "3rd", "Near root", "Smooth"]   # Edit Chord's Voicing on All

failures = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""))
    if not cond:
        failures += 1


class Ui:
    def __init__(self, axf: Path, project: Path):
        self.r = r = ScreenRig(str(axf))
        r.card_from(project, project.name, workspace=False)
        self.m = m = r.m

        class BySuffix(dict):
            """the listing's filter: its lambda's one capture, the suffix, is the function object's first word"""
            def get(self, folder, default=None):
                if folder.startswith(LIB):
                    suffix = m.cstr(m.r32(m.arg(3))).lower()
                    return lambda name: name.lower().endswith(suffix) and len(name) > len(suffix)
                return dict.get(self, folder, default)
        r.sd.list_filters = BySuffix(r.sd.list_filters)
        # the pads' back light, layer 1, which Arp Fill sets: the pads lit since it was last cleared
        self.lit: set[int] = set()
        for n, sy in r.syms.items():
            if n.startswith("_ZN16cMtPadsBacklight12setBackLayer") and sy.is_func:
                r.watch(sy.addr, lambda mm: self.lit.add(mm.arg(3) & 0xFF) if mm.arg(1) & 0xFF == 1 else None)
            elif n.startswith("_ZN16cMtPadsBacklight15clearGlobalPads") and sy.is_func:
                r.watch(sy.addr, lambda mm: self.lit.clear())

    def loops(self, n: int = 4) -> None:
        for _ in range(n):
            self.r.loop()
            self.r.interrupt()

    def press(self, button: int, shift: bool = False) -> None:
        if shift:
            self.r.press(SHIFT)
            self.loops(1)
        self.r.press(button)
        self.loops(2)
        self.r.release(button)
        if shift:
            self.r.release(SHIFT)
        self.loops(3)

    def hold(self, button: int) -> None:
        """Held past the 180 ms after which a list opens, and not let go"""
        self.r.press(button)
        self.loops(90)

    def let_go(self, button: int) -> None:
        self.r.release(button)
        self.loops(4)

    def note_pads(self) -> list[int]:
        """Each pad's note, as the project lays them out"""
        f = next(sy.addr for n, sy in self.r.syms.items() if n.startswith("_ZN11cMtPadBoard14getNoteFromPad"))
        return [self.m.call(f, self.m.addr("mtPadBoard"), p, 0) & 0xFF for p in range(48)]

    def pad(self, pad: int) -> None:
        self.m.call(self.m.addr("_Z9onPadPushh"), pad, max_insns=300_000_000)
        self.loops(2)
        self.m.call(self.m.addr("_Z12onPadReleaseh"), pad, max_insns=300_000_000)
        self.loops(3)

    def overflows(self) -> int:
        """Controls CE's display code left out or threw away for size since power-on"""
        return self.m.r32(self.m.addr("_ZN11displayList9overflowsE"))

    def page(self) -> int:
        return self.m.r8(next(sy.addr for n, sy in self.r.syms.items() if n.endswith("arpfill12_GLOBAL__N_14pageE")))

    def to_page(self, page: int) -> None:
        for _ in range(7):
            if self.page() == page:
                return
            self.press(BUTTON[5])

    def select(self, column: int) -> None:
        """The frame to a column: its button, unless it's there already, where a press is one value on"""
        if self.m.r8(next(sy.addr for n, sy in self.r.syms.items() if n.endswith("arpfill12_GLOBAL__N_16columnE"))) != column:
            self.press(BUTTON[column])

    def lit_pads(self) -> list[int]:
        return sorted(self.lit)

    def jog(self, value: int) -> None:
        self.m.call(self.m.addr("_Z11onPotChangehs"), 0, value & 0xFFFFFFFF, max_insns=300_000_000)
        self.loops(3)

    def start(self, name: str) -> bool:
        r = self.r
        r.boot()
        updates = [0]
        r.watch(self.m.addr("_ZN14cPatternEditor6updateEv"), lambda mm: updates.__setitem__(0, updates[0] + 1))
        for _ in range(3000):
            self.loops(1)
            if updates[0] > 5:
                break
        r.open_project(name)
        before, quiet = len(r.sd.calls), 0
        for _ in range(20000):
            self.loops(1)
            quiet = quiet + 1 if len(r.sd.calls) == before else 0
            before = len(r.sd.calls)
            if quiet > 200:
                break
        self.loops(20)
        return updates[0] > 5


def labels(frame) -> list[str]:
    return [t for x, y, _, t, _ in frame.texts if LABELS[1] <= y < LABELS[3]]


def right_title(frame) -> list[str]:
    """The title bar's right label: the texts in its right half"""
    return [t for x, y, _, t, _ in frame.texts if y < 28 and x >= 500]


def run(axf: Path, source: Path, out: Path) -> None:
    print(f"-- {axf.name} --")
    with tempfile.TemporaryDirectory() as tmp:
        folder = projects.make(source, Path(tmp), "AF1 Arp", 0x40,
                               [(0, 1, projects.switches(projects.MOD_ARPFILL))])
        u = Ui(axf, folder)
        if "_ZN4mods7arpfill4openEv" not in u.r.syms:
            print(f"skip {axf.name}: no Arp Fill")
            return
        check(u.start("AF1 Arp"), "the project opens on the Pattern screen")
    shots = out / axf.stem

    def shot(name: str):
        f = u.r.shoot()
        f.save(shots / f"{name}.png")
        return f

    # Leave the Pattern screen and come back, as a user does before Arp Fill: CE deletes the screen's
    # controls on the way out and makes them again on the way in
    u.press(SONG)
    u.press(PATTERN)
    u.press(REC)
    u.press(BUTTON[7])
    u.press(BUTTON[7])
    page3 = shot("0_pattern_page3")
    check("Arp Fill" in labels(page3), "the Pattern screen's page 3 has Arp Fill", str(labels(page3)))
    at = next((i for i in range(8) if any(abs(x - (100 * i + 50)) < 50 for x, y, _, t, _ in page3.texts
                                          if t == "Arp Fill" and y >= LABELS[1])), 2)
    u.press(BUTTON[at])

    def page(number: int, name: str, columns) -> object:
        """A page as it's first shown: its title, its labels and the values under them"""
        f = shot(name)
        texts = labels(f)
        check(u.page() == number and any(t.strip() == f"Arp Fill: {TITLES[number]}" for t in f.strings()),
              f"the title reads Arp Fill: {TITLES[number]}", str(f.strings()[:12]))
        missing = [t for c in columns for t in c if t not in texts]
        check(not missing and {"More", "Cancel", "Fill"} <= set(texts), f"{TITLES[number]}: {columns}",
              f"missing {missing} in {texts}")
        check(f.count_color(BORDER_BLUE, SCREEN) == 0 and "Arp Fill" not in right_title(f),
              f"{TITLES[number]}: no border, and CE's own right label", str(right_title(f)))
        check(f.count_color(0x777777, DOTS) > 0 and f.count_color(0x222222, DOTS) > 0,
              f"{TITLES[number]}: the page dots under More are drawn")
        check(not too_wide(u, f), f"{TITLES[number]}: every label fits its column", str(too_wide(u, f)))
        return f

    def covered(f, name: str, columns, top: int) -> None:
        bad = [c for c in columns if {f.pixel(100 * c + x, y) for x in (4, 50, 94) for y in (top, 410)} != {GRAY}]
        check(not bad, f"{name}: the columns with nothing in them are covered", f"not {bad}")

    f = page(KEY, "1_key_timing", (("Root", "C4"), ("Scale", "Chromatic"), ("Time", "1/16"), ("Gate", "50%"),
                                   ("Velocity", "Inst")))
    covered(f, "Key & Timing", (5, 6, 7), 70)

    u.press(BUTTON[5])
    f = page(CHORDS, "2_chords", (("Progression", "1"), ("Chord", "1/1"), ("Steps", "16"), ("Add",), ("Delete",)))
    check(labels(f).count("Chord") == 3, "Add Chord and Delete Chord, in two lines", str(labels(f)))
    check(f.count_color(GRAY, CHORD_ROW) > 5000, "the chord boxes are drawn (Arp Fill's own control)")
    covered(f, "Chords", (3, 4, 5, 6, 7), 210)
    u.pad(2)                                 # the second ready-made progression: four chords
    u.press(BUTTON[1])
    u.jog(1)
    f = shot("2b_chords_progression")
    check("1-5-6-4" in labels(f) and "2/4" in labels(f), "a Progression of four chords, the second picked", str(labels(f)))

    u.press(BUTTON[5])
    f = page(EDIT, "3_edit_chord", (("Chord", "2/4"), ("Degree",), ("Type", "Triad"), ("Voicing", "Root"), ("Notes",)))
    covered(f, "Edit Chord", (5, 6, 7), 210)
    check(not any("Pads:" in t for t in f.strings()), "no hint while another column is picked")
    u.press(BUTTON[0])
    u.jog(-5)                                # All
    edit_all(u, shot, covered)
    u.press(BUTTON[0])
    u.jog(-5)
    u.jog(1)                                 # chord 1: C4 E4 G4 in the C scale
    u.to_page(KEY)
    u.press(BUTTON[1])
    u.jog(2)                                 # Major
    u.to_page(EDIT)
    u.press(BUTTON[4])
    notes = u.note_pads()
    f = shot("3b_edit_notes")
    check({"Pads: add or remove a note", "Delete: remove this note"} <= set(f.strings()), "Notes picked: the hint",
          str(f.strings()))
    lit = lambda: sorted({notes[p] for p in u.lit_pads()})  # noqa: E731
    check(lit() == [48, 52, 55], "and the pads of C4, E4 and G4 are lit", str(lit()))
    u.pad(notes.index(52))
    f = shot("3c_edit_e_removed")
    check("Custom" in labels(f) and f.strings().count("Custom") >= 2 and "E4" not in f.strings() and lit() == [48, 55],
          "the lit E4 pad takes E4 out: Type and the chord's box read Custom", f"{f.strings()}, lit {lit()}")
    u.pad(notes.index(52))
    f = shot("3d_edit_e_back")
    check("E4" in labels(f) and lit() == [48, 52, 55], "pressed again it's back, and the list is on it",
          f"{labels(f)}, lit {lit()}")
    u.press(DELETE)
    check("E4" not in u.r.shoot().strings() and lit() == [48, 55], "the Delete key takes out the note the list is on",
          str(lit()))
    for n in (52, 57, 59, 60):
        u.pad(notes.index(n))
    f = shot("3e_edit_six_notes")
    check("6 notes: remove one first" in f.strings() and lit() == [48, 52, 55, 57, 59, 60], "six notes: the hint says so",
          f"{f.strings()}, lit {lit()}")
    u.pad(notes.index(62))
    check(lit() == [48, 52, 55, 57, 59, 60], "and a seventh isn't added", str(lit()))
    u.press(BUTTON[2])
    u.jog(-100)
    u.jog(1)
    f = shot("3f_edit_type_list")
    check("Triad" in labels(f) and {"Custom", "7th", "9th", "6th", "Power"} <= set(f.strings()) and lit() == [],
          "Type lists chord names, and lights no pad", f"{f.strings()}, {lit()}")
    u.jog(100)
    f = shot("3g_edit_type_end")
    check("Sus4maj7" in labels(f) and not too_wide(u, f), "to Sus4maj7, the last", f"{labels(f)}, {too_wide(u, f)}")
    u.jog(-100)
    u.jog(1)

    u.press(BUTTON[5])
    u.press(BUTTON[0])
    f = page(ORDER, "4_note_order", (("Chord", "All"), ("Order", "Up"), ("Octaves", "1"), ("Repeat", "1")))
    check("Start" not in labels(f) and "Seed" not in labels(f) and f.count_color(0xFFFFFF, (4, 60, 98, 62)) == 0,
          "All: no Start, no Seed, and no chord has the white outline", str(labels(f)))
    covered(f, "Note Order on All", (2, 5, 6, 7), 210)
    order_lists(u, shot, covered)            # it leaves the frame on Chord, on All
    u.jog(1)
    f = shot("4b_note_order_chord")
    check("1/4" in labels(f) and "Start" in labels(f) and "Octaves" not in labels(f) and "Same" in labels(f)
          and f.count_color(0xFFFFFF, (4, 60, 98, 62)) > 50,
          "a chord: its own Order and Start, no Octaves, its box outlined", str(labels(f)))
    covered(f, "Note Order on a chord", (3, 4, 5, 6, 7), 210)
    u.jog(-1)

    u.press(BUTTON[5])
    f = page(RHYTHM, "5_rhythm", (("Rhythm", "Straight"), ("Length", "1"), ("Step", "1"), ("Level", "100%"),
                                  ("Instrument", "Default")))
    cells = f.count_color(0x080808, LISTS) + f.count_color(0xFFFFFF, LISTS)
    check(cells > 2000, "the step boxes are drawn (Arp Fill's own control)", f"{cells} pixels")

    # A tie is a gray bar at the foot of its own box, 35 x 10, and nothing in the gap before it
    u.press(BUTTON[1])                       # Length: Straight is 1 step long
    u.jog(15)                                # 16
    u.press(BUTTON[2])                       # Step
    u.jog(1)                                 # step 2
    u.press(BUTTON[3])                       # Level
    u.jog(20)                                # up to its end: Tie
    tie = shot("5b_rhythm_tie")
    check("Tie" in labels(tie), "Level reads Tie on step 2", str(labels(tie)))
    in_box = tie.count_color(TIE_GRAY, TIE_BOX)
    in_gap = tie.count_color(TIE_GRAY, TIE_GAP)
    check(in_box == TIE_PIXELS and in_gap == 0, "the tie is a bar at the foot of step 2's box, inside it",
          f"{in_box} of {TIE_PIXELS} pixels in the box, {in_gap} in the gap before it")
    held_lists(u, shot)
    step_fx(u, shot)

    u.press(BUTTON[5])
    f = page(LIBRARY, "6_library", (("Show", "Chords"), ("Name",), ("Load",), ("Save",), ("Delete",)))
    covered(f, "Library", (5, 6, 7), 70)

    u.press(BUTTON[5])
    pattern = shot("7_pattern")
    check({"Root", "C4", "Progression", "Time", "Gate", "Order"} <= set(labels(pattern)),
          "the Pattern page's labels show their values", str(labels(pattern)))
    check("Arp Fill" in right_title(pattern), "the Pattern page's title bar reads Arp Fill at the right",
          str(right_title(pattern)))
    blue = pattern.count_color(BORDER_BLUE, SCREEN)
    edges = sum(pattern.count_color(BORDER_BLUE, r) for r in BORDER_EDGES)
    check(edges == BORDER_PIXELS and blue == edges, "the Pattern page has the blue border, whole, under the title bar",
          f"{edges} of {BORDER_PIXELS} edge pixels, {blue} in all")

    u.press(BUTTON[5])
    back = shot("8_key_again")
    check(u.page() == KEY and back.count_color(BORDER_BLUE, SCREEN) == 0 and "Arp Fill" not in right_title(back),
          "More from the last page: back to Key & Timing, the border and the title gone", str(right_title(back)))
    u.to_page(PATTERN_PAGE)
    u.press(BUTTON[6])                       # Cancel, from the Pattern page
    after = shot("9_after_cancel")
    check(after.count_color(BORDER_BLUE, SCREEN) == 0 and "Arp Fill" not in right_title(after),
          "Cancel from the Pattern page takes the border and the title away", str(right_title(after)))
    buttons_and_names(u, shot)
    fullest(u, shot)
    print(f"  pictures in {shots}")


def held_lists(u: Ui, shot) -> None:
    """The Rhythm page's two lists, up only while their button is held"""
    before = u.r.shoot()
    strip = (602, 430, 800, 478)             # over Cancel and Fill, where the held list's background is
    for key, name in ((INSTRUMENT, "the Instrument key"), (BUTTON[4], "the button under Instrument")):
        u.hold(key)
        f = shot(f"5c_held_{key}")
        check(f.count_color(GRAY, strip) == (strip[2] - strip[0]) * (strip[3] - strip[1]),
              "its background covers Cancel and Fill, which do nothing under it",
              f"{f.count_color(GRAY, strip)} of {(strip[2] - strip[0]) * (strip[3] - strip[1])} pixels")
        check("  Instruments" in f.strings() and "Default" in f.strings(), f"holding {name} opens the instrument list",
              str(f.strings()[-24:]))
        u.jog(5)
        row = labels(u.r.shoot())
        u.press(26)                          # Up: one row back
        up = labels(u.r.shoot())
        u.pad(0)                             # the first row: Default
        first = labels(u.r.shoot())
        check(row != up and "Default" in first, "the jog, Up and a pad pick in it", f"{row}, {up}, {first}")
        u.let_go(key)
        f = u.r.shoot()
        check("  Instruments" not in f.strings() and "Cancel" in labels(f) and "Default" in labels(f),
              f"letting {name} go closes it and changes nothing", str(labels(f)))
    u.press(BUTTON[0])
    u.hold(BUTTON[0])
    f = shot("5d_held_rhythm")
    check("  Rhythm" in f.strings() and {"Straight", "Tresillo"} & set(f.strings()),
          "holding the button under Rhythm opens the rhythm list", str(f.strings()[-24:]))
    u.jog(-100)
    u.jog(1)                                 # the first ready-made rhythm
    u.let_go(BUTTON[0])
    f = u.r.shoot()
    check("  Rhythm" not in f.strings() and "Straight" in labels(f), "the jog picks, letting go keeps it", str(labels(f)))
    u.press(BUTTON[0])
    tapped = labels(u.r.shoot())
    check("Straight" not in tapped and "Custom" not in tapped, "a tap on it goes one rhythm on, as before", str(tapped))
    u.jog(-100)
    u.jog(1)
    check(len(right_title(u.r.shoot())) == len(right_title(before)), "CE's title bar is whole again",
          f"{right_title(before)}, {right_title(u.r.shoot())}")


LEVEL_HINT, FX_HINT = "FX1 or FX2: step FX", "Instrument: Level and Instrument"
FX_ROWS = 45                                     # None and the 44 FX in CE's list
CHANCE_ROW = 10


def step_lines(frame, row: int = 0) -> dict[int, str]:
    """The texts on one of the three lines under the first row's step boxes: step -> text"""
    y = 190 + (11, 26, 41)[row]
    return {(int(x) - 8) // 49 + 1: t for x, ty, _, t, _ in frame.texts if abs(ty - y) <= 8 and x < 792 and t}


def step_fx(u: Ui, shot) -> None:
    """The Rhythm page's step FX view, from its keys to the steps' third line"""
    f = u.r.shoot()
    check(LEVEL_HINT in f.strings() and FX_HINT not in f.strings(), "Rhythm says which keys show the step FX", str(f.strings()[:12]))
    u.press(BUTTON[1])
    u.jog(-100)
    u.jog(7)                                     # 8 steps
    u.press(BUTTON[2])
    u.jog(2)                                     # step 3
    u.press(FX1)
    f = shot("5e_step_fx_none")
    check(any(t.strip() == "Arp Fill: Rhythm, step FX" for t in f.strings()) and FX_HINT in f.strings()
          and {"FX", "None", "Value", "--"} <= set(labels(f)) and not {"Level", "Instrument"} & set(labels(f)),
          "FX1 shows the step FX: the title, the reminder, FX and Value", f"{f.strings()[:14]}, {labels(f)}")
    check(not too_wide(u, f), "its labels fit their columns", str(too_wide(u, f)))
    for key, name in ((FX1, "FX1"), (FX2, "FX2"), (BUTTON[3], "the button under FX")):
        u.press(BUTTON[2])
        u.hold(key)
        f = shot(f"5f_held_fx_{key}")
        check({"  Fx", "C - Chance"} <= set(f.strings()) and FX_HINT not in f.strings(), f"holding {name} opens CE's Fx list",
              str(f.strings()[-24:]))
        u.pad(CHANCE_ROW)
        u.let_go(key)
        f = u.r.shoot()
        check("  Fx" not in f.strings() and "Chance" in labels(f) and "Cancel" in labels(f), f"letting {name} go keeps the pick",
              str(labels(f)))
    u.press(BUTTON[4])
    u.jog(50)
    f = shot("5g_step_fx_chance")
    check({"Chance", "50"} <= set(labels(f)) and step_lines(f, 2) == {3: "C 50"}, "Chance 50 on step 3, and C 50 under its box",
          f"{labels(f)}, {step_lines(f, 2)}")
    # every FX: its name and its largest value fit their columns, and its text is under the step
    wide, texts = [], []
    for row in range(FX_ROWS):
        u.select(3)
        u.pad(row)
        u.select(4)
        u.jog(1000)
        f = u.r.shoot()
        texts.append(step_lines(f, 2).get(3, ""))
        wide += too_wide(u, f)
    check(not wide, "every FX's name and value fit their columns", str(wide[:6]))
    check(texts[0] == "" and all(len(t) == 4 for t in texts[1:]) and len({t[0] for t in texts[1:]}) == FX_ROWS - 1,
          "each of the 44 is under the step by its own letter, and None by nothing", str(texts))
    u.select(3)
    u.pad(CHANCE_ROW)
    u.press(DELETE)
    f = u.r.shoot()
    check("None" in labels(f) and not step_lines(f, 2), "the Delete key takes it out", f"{labels(f)}, {step_lines(f, 2)}")
    u.press(INSTRUMENT)
    f = shot("5h_back_to_level")
    check(LEVEL_HINT in f.strings() and {"Level", "Instrument"} <= set(labels(f)), "the Instrument key goes back", str(labels(f)))
    u.press(BUTTON[0])
    u.pad(1)


def fullest(u: Ui, shot) -> None:
    """Every page at its fullest: 8 chords of 6 notes with an order and start each, 32 steps with an instrument
    and an FX each. CE leaves out, without a word, a control past the frame's 8,172 bytes."""
    open_arp(u)
    notes = u.note_pads()
    u.to_page(CHORDS)
    u.select(0)
    u.pad(1)                                 # the first ready-made progression
    for _ in range(8):
        u.press(BUTTON[3])                   # Add Chord, to 8
    u.to_page(EDIT)
    for c in range(8):
        u.select(0)
        u.pad(c + 1)                         # the first row is All
        u.select(2)
        u.pad(1)                             # Triad
        u.select(4)
        for n in (37, 39, 42, 44, 46, 49, 51, 54, 56, 58):   # sharps: the longest names
            if len(chord_notes(u)) < 6:
                u.pad(notes.index(n))
        for n in list(chord_notes(u)):
            if n not in (37, 39, 42, 44, 46, 49, 51, 54, 56, 58) and len(chord_notes(u)) > 1:
                u.pad(notes.index(n))
        for n in (37, 39, 42, 44, 46, 49):
            if n not in chord_notes(u) and len(chord_notes(u)) < 6:
                u.pad(notes.index(n))
    u.to_page(ORDER)
    for c in range(8):
        u.select(0)
        u.pad(c + 1)
        u.select(1)
        u.pad(3)
        u.select(2)
        u.pad(5)
    u.to_page(RHYTHM)
    u.select(1)
    u.pad(31)                                # Length 32
    for st in range(32):
        u.select(2)
        u.pad(st)
        u.select(4)
        u.jog(100)                           # the last: MIDI 16, three characters in its box
    u.press(FX1)
    for st in range(32):
        u.select(2)
        u.pad(st)
        u.select(3)
        u.pad(1 + st)                        # every FX has four characters under its box
    f = u.r.shoot()
    check(len(step_lines(f, 2)) == 16, "16 steps' FX under the first row", str(step_lines(f, 2)))
    u.press(INSTRUMENT)
    for number, title in enumerate(TITLES):
        u.to_page(number)
        for column in ((4, 2, 0) if number == EDIT else (FX1, 0) if number == RHYTHM else (0,)):
            if column == FX1:                # its step FX view first
                u.press(FX1)
            elif number == RHYTHM:
                u.press(INSTRUMENT)
                u.select(column)
            else:
                u.select(column)
            before = u.overflows()
            f = shot(f"20_full_{number}_{column}")
            full = 4 * len(u.r.frames[-1])
            check(len(chord_box_notes(f)) == 48 if number in (CHORDS, EDIT, ORDER) else True, f"{title}: 8 chords of 6 notes",
                  str(len(chord_box_notes(f))))
            check(u.overflows() == before and full < FRAME_BYTES, f"{title} at its fullest fits a frame (column {column})",
                  f"{full} bytes of {FRAME_BYTES}, {u.overflows() - before} controls left out")
            print(f"    {title}, column {column}: {full} bytes")
        if number == RHYTHM:
            for button in (BUTTON[0], INSTRUMENT, FX2):
                u.hold(button)
                before = u.overflows()
                shot(f"20_full_held_{button}")
                full = 4 * len(u.r.frames[-1])
                check(u.overflows() == before and full < FRAME_BYTES, "Rhythm at its fullest with a held list fits a frame",
                      f"{full} bytes, {u.overflows() - before} controls left out")
                print(f"    Rhythm, list held: {full} bytes")
                u.let_go(button)

    def measure(title: str, name: str) -> object:
        before = u.overflows()
        f = shot(name)
        full = 4 * len(u.r.frames[-1])
        check(u.overflows() == before and full < FRAME_BYTES, f"{title} at its fullest fits a frame",
              f"{full} bytes of {FRAME_BYTES}, {u.overflows() - before} controls left out")
        print(f"    {title}: {full} bytes")
        return f

    u.to_page(EDIT)
    u.select(0)
    u.pad(0)                                 # All
    u.select(3)
    u.pad(5)                                 # Smooth
    f = measure("Edit Chord on All", "20_full_edit_all")
    check("Smooth" in labels(f) and len(chord_box_notes(f)) == 48, "  on All, Smooth, the boxes still 8 chords of 6",
          f"{labels(f)}, {len(chord_box_notes(f))}")
    u.to_page(ORDER)
    u.select(0)
    u.pad(0)                                 # All
    u.select(1)
    u.pad(11)                                # Random, the last row
    u.select(4)
    u.pad(7)                                 # Repeat 8
    u.select(2)
    u.jog(1000)                              # Seed 999
    f = measure("Note Order on All with Seed", "20_full_order_seed")
    check({"Random", "999", "8"} <= set(labels(f)), "  Random, Seed 999 and Repeat 8 shown", str(labels(f)))
    u.press(BUTTON[6])


def edit_all(u: Ui, shot, covered) -> None:
    """Edit Chord's Chord on All (1.2): only Chord and Voicing, and Voicing sets every chord's"""
    m = u.m
    settings = m.addr(SETTINGS)
    f = shot("3h_edit_all")
    check({"All", "Voicing", "Root"} <= set(labels(f)) and not {"Degree", "Type", "Notes"} & set(labels(f)),
          "Edit Chord on All: Chord and Voicing only", str(labels(f)))
    check(f.count_color(0xFFFFFF, (4, 60, 98, 62)) == 0, "  and no chord has the white outline")
    covered(f, "Edit Chord on All", (1, 2, 4, 5, 6, 7), 210)
    progression = m.r8(settings + CHORDS_AT)
    u.press(BUTTON[3])
    u.jog(-10)
    rows = [labels(u.r.shoot())]
    wide = []
    for _ in range(8):
        u.jog(1)
        f = u.r.shoot()
        wide += too_wide(u, f)
        rows.append(labels(f))
    seen = [next((v for v in VOICINGS if v in r), None) for r in rows]
    check(seen == VOICINGS + [VOICINGS[-1]] * 3 and not wide, "  its Voicing list: Root, 1st, 2nd, 3rd, Near root, "
          "Smooth, each fitting its column", f"{seen}, too wide {wide}")
    f = shot("3i_edit_all_smooth")
    tones = model.voiced(48, 0, [model.Chord(d, inversion=model.SMOOTH) for d in (1, 5, 6, 4)])
    want = sorted(model.note_name(n) for t in tones for n in t)
    inv = [m.r8(settings + CHORD_AT + CHORD_SIZE * i + 2) for i in range(4)]
    check(sorted(chord_box_notes(f)) == want and inv == [model.SMOOTH] * 4,
          "  Smooth: every chord is Smooth, and the boxes show the model's notes",
          f"{sorted(chord_box_notes(f))} want {want}, inversions {inv}")
    check(m.r8(settings + CHORDS_AT) == progression, "  and the progression keeps its name (not Custom)",
          f"{m.r8(settings + CHORDS_AT)}, was {progression}")
    u.jog(-10)                               # Root again
    inv = [m.r8(settings + CHORD_AT + CHORD_SIZE * i + 2) for i in range(4)]
    check(inv == [0] * 4, "  back to Root", str(inv))


def order_lists(u: Ui, shot, covered) -> None:
    """Note Order's Order list (1.2's twelve), the stored value under each name, and Seed with Random"""
    m = u.m
    settings = m.addr(SETTINGS)
    u.press(BUTTON[1])
    u.jog(-20)
    got, wide = [], []
    for row in range(len(model.ORDER_ROWS)):
        f = u.r.shoot()
        name = next((t for t in labels(f) if t in model.ORDERS), None)
        got.append((name, m.r8(settings + ORDER_AT)))
        wide += too_wide(u, f)
        if row < len(model.ORDER_ROWS) - 1:
            u.jog(1)
    want = [(n, model.ORDERS.index(n)) for n in model.ORDER_ROWS]
    check(got == want and not wide, "Note Order on All: the Order list's twelve names, in order, each storing its own "
          "value, each fitting its column", f"{got}, too wide {wide}")
    f = shot("4c_note_order_random")
    check({"Random", "Seed", "1"} <= set(labels(f)), "  with Random, Seed shows, on 1", str(labels(f)))
    covered(f, "Note Order on All with Seed", (5, 6, 7), 210)
    u.press(BUTTON[2])
    u.jog(1000)
    top = labels(u.r.shoot())
    u.jog(-1000)
    check("999" in top and "1" in labels(u.r.shoot()), "  Seed runs from 1 to 999", str(top))
    u.press(BUTTON[1])
    u.jog(-20)
    check("Seed" not in labels(u.r.shoot()), "  Up again: Seed is gone", str(labels(u.r.shoot())))
    u.press(BUTTON[0])
    u.jog(1)                                 # chord 1
    u.press(BUTTON[1])
    u.jog(-20)
    got = []
    for row in range(1 + len(model.ORDER_ROWS)):
        f = u.r.shoot()
        name = next((t for t in labels(f) if t in model.ORDERS or t == "Same"), None)
        got.append((name, m.r8(settings + CHORD_AT + 4)))
        if row < len(model.ORDER_ROWS):
            u.jog(1)
    want = [("Same", 0)] + [(n, 1 + model.ORDERS.index(n)) for n in model.ORDER_ROWS]
    check(got == want, "  a chord's Order: Same, then the twelve, each storing its own value", str(got))
    u.jog(-20)                               # Same again
    u.press(BUTTON[0])
    u.jog(-1)                                # All again


def chord_box_notes(frame) -> list[str]:
    """The note names in the chord boxes: three lines under the numeral"""
    return [t for x, y, _, t, _ in frame.texts if 110 < y < 160]


def chord_notes(u: Ui) -> list[int]:
    """The notes on the lit pads, with Edit Chord's Notes picked"""
    notes = u.note_pads()
    return sorted({notes[p] for p in u.lit_pads()})


def open_arp(u: Ui) -> None:
    for _ in range(6):                       # Arp Fill's button, on the Pattern screen's page 3
        page = u.r.shoot()
        at = [x // 100 for x, y, _, t, _ in page.texts if t == "Arp Fill" and y >= LABELS[1]]
        if at:
            break
        u.press(BUTTON[7])
    u.press(BUTTON[at[0] if at else 2])


def frame_on(frame) -> set[int]:
    """The columns (0-4) with a red frame's left side at their left edge, over the lists"""
    found = set()
    for c in range(5):
        for x in range(100 * c, 100 * c + 4):     # a frame's right side ends before the next column's x
            column = [frame.pixel(x, y) for y in range(200, 400, 10)]
            if all((p >> 16) > 0x60 and (p >> 8 & 255) < 0x60 and (p & 255) < 0x60 for p in column):
                found.add(c)
    return found


def too_wide(u: Ui, frame) -> list[str]:
    """The bottom labels' texts wider than a column, by the firmware's own font widths"""
    fonts = u.r.fonts()
    out = []
    for x, y, handle, t, _ in frame.texts:
        if LABELS[1] <= y < LABELS[3]:
            wide = sum(fonts[handle]["widths"][ord(ch)] for ch in t)
            if wide > VALUE_WIDTH:
                out.append(f"{t} {wide}")
    return out


def buttons_and_names(u: Ui, shot) -> None:
    """What the user asked for after diag11: a button pressed again, the frame, the Delete key, long names"""
    open_arp(u)
    u.to_page(KEY)
    u.press(BUTTON[1])
    u.jog(-100)
    u.press(BUTTON[0])
    u.press(BUTTON[1])
    first = shot("10_scale_selected")
    u.press(BUTTON[1])
    second = shot("11_scale_pressed_again")
    check("Chromatic" in labels(first) and frame_on(first) == {1}, "the first press on Scale selects it",
          f"{labels(first)}, frame on {frame_on(first)}")
    check("Chromatic" not in labels(second) and frame_on(second) == {1}, "the second goes to the next scale",
          str(labels(second)))
    u.jog(100)
    last = labels(u.r.shoot())
    u.press(BUTTON[1])
    wrapped = labels(u.r.shoot())
    check("Chromatic" not in last and "Chromatic" in wrapped, "from the last scale it goes to the first",
          f"{last}, {wrapped}")

    u.to_page(CHORDS)
    u.press(BUTTON[0])
    u.pad(0)
    for _ in range(8):
        u.press(DELETE)
    u.press(BUTTON[1])
    start = labels(u.r.shoot())
    u.press(BUTTON[3])
    added = shot("12_chords_added")
    u.press(DELETE)
    deleted = shot("13_chords_delete_key")
    check("1/1" in start and "2/2" in labels(added) and frame_on(added) == {1}, "Add Chord adds one, the frame stays on Chord",
          f"{start}, {labels(added)}, frame on {frame_on(added)}")
    check("1/1" in labels(deleted) and frame_on(deleted) == {1}, "the Delete key removes it",
          f"{labels(deleted)}, frame on {frame_on(deleted)}")

    u.to_page(LIBRARY)
    u.press(BUTTON[0])
    u.jog(-1)                                # Chords
    u.press(BUTTON[1])                       # Name
    u.press(BUTTON[3])                       # Save
    m = u.m
    u.r.sd.files[f"{LIB}/Chords/{OTHER_NAME}.afc"] = bytes(55)     # on the card, listed after the next save
    text = m.alloc(64, 4)
    m.write(text, LONG_NAME.encode() + b"\0")
    kb = next(sy.addr for n, sy in u.r.syms.items() if n.endswith("15keyboardManagerE"))
    m.call(m.addr("_ZN17mtKeyboardManager8fillNameEPKc"), kb, text)
    u.press(BUTTON[7])
    u.loops(30)
    saved = shot("14_library_long_name")
    check(f"{LIB}/Chords/{LONG_NAME}.afc" in u.r.sd.files, "the long name is saved",
          str([p for p in u.r.sd.files if p.startswith(LIB)]))
    check({LONG_NAME, OTHER_NAME} <= set(saved.strings()), "the list has both 32-character names whole",
          str(saved.strings()))
    check(not too_wide(u, saved) and "Name" in labels(saved), "the labels fit", str(too_wide(u, saved)))
    check(frame_on(saved) == {1}, "the frame is on the names, not on Save", str(frame_on(saved)))
    u.press(BUTTON[2])                       # Load
    loaded = shot("14b_library_loaded")
    check("Loaded" in loaded.strings(), "Load says so once it has read the file", str(loaded.strings()[-8:]))
    u.loops(900)
    for p, name in ((PATTERN_PAGE, "Pattern"), (CHORDS, "Chords")):
        u.to_page(p)
        f = shot(f"15_long_name_{name}")
        check(any(len(t) > 5 and LONG_NAME.startswith(t) for t in labels(f)) and not too_wide(u, f),
              f"the {name} page's Progression is the saved one, cut to its column", f"{labels(f)}, too wide: {too_wide(u, f)}")
    u.to_page(LIBRARY)
    u.press(BUTTON[1])
    u.jog(-5)
    u.press(DELETE)
    asked = shot("17_library_delete_key")
    check("Do you want to delete file:" in asked.strings() and LONG_NAME in asked.strings(),
          "the Delete key on Library asks first, with the whole name", str(asked.strings()[-12:]))
    u.press(BUTTON[7])                       # Yes
    u.loops(30)
    gone = shot("18_library_deleted")
    check([p for p in u.r.sd.files if p.startswith(LIB)] == [f"{LIB}/Chords/{OTHER_NAME}.afc"] and frame_on(gone) == {1},
          "Yes deletes it, and the frame stays on the names",
          f"{[p for p in u.r.sd.files if p.startswith(LIB)]}, frame on {frame_on(gone)}")
    u.press(BUTTON[6])


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    out = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(__file__).resolve().parents[2] / "build" / "test_out" / "arpfill_screens"
    run(Path(sys.argv[1]), Path(sys.argv[2]), out)
    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
