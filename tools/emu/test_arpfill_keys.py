# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Every button of the Tracker+, and three of its pads, on every page of Arp Fill, tapped and held, in the
boot rig.

On the unit (arpfill-diag13) holding FX1 on the Pattern page opened CE's own Fill over Arp Fill, and Arp
Fill couldn't be opened again until power-off (docs/mt/PAST_FAILURES.md). The other rigs only tapped the
keys Arp Fill uses. Here each press starts from the same memory and card: Arp Fill open on one page, or with
one of its questions up, the note list picked or a held list open, the pattern stopped or playing. After it:

1. Arp Fill is either open on the Pattern screen (its flag, CE's fillState 2, its title, its labels and
   its buttons) or closed (the flag, fillState, no dots, no border). Never one without the other.
2. Open, the pattern holds the preview. Closed, it's the pattern as it was, but after Fill.
3. Back on the Pattern screen, Arp Fill opens again, and Cancel puts the pattern back.

    python tools/emu/test_arpfill_keys.py <axf> <source project> [--report <file>] [--pages 0,6] [--shots <folder>]

--report writes what each button did, as a Markdown table. The source project is read only.
"""
from __future__ import annotations

import argparse
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_arpfill_test_projects as projects  # noqa: E402
import test_arpfill_screen as screen  # noqa: E402
from machine import MAPS, MT_VALUES, STUB_BASE  # noqa: E402
from test_arpfill_screen import BORDER_BLUE, BORDER_EDGES, BUTTON, DELETE, PATTERN, REC, SHIFT, SONG, labels, right_title  # noqa: E402

PAGES = screen.TITLES
# More places than the pages: two questions on Library, Edit Chord with the frame on Notes, where the pads
# and Delete change the chord, Rhythm with the instrument list held open, and Rhythm's step FX view with an
# FX on its step and with CE's Fx list held open
# 1.2's: Edit Chord on All, with the frame on Voicing (the pads and Delete must leave the notes alone), and
# Note Order on Random with the frame on Seed
DIALOGS = ("the name keyboard", "the delete question", "Edit Chord, Notes picked", "Rhythm, the instrument list held",
           "Rhythm's step FX", "Rhythm's step FX, the Fx list held", "Edit Chord on All, Voicing picked",
           "Note Order on Random, Seed picked")
DIALOG_PAGE = (screen.LIBRARY, screen.LIBRARY, screen.EDIT, screen.RHYTHM, screen.RHYTHM, screen.RHYTHM, screen.EDIT,
               screen.ORDER)
NOTES_PICKED, LIST_HELD, STEP_FX, FX_HELD, EDIT_ALL, ORDER_SEED = 3, 4, 5, 6, 7, 8
HELD_BY = {LIST_HELD: 4, FX_HELD: 20}                      # the button a held list is open on: Button 5, FX1
FX_KEYS = (20, 21)
# The keys as printed on the unit. 20 is FX1: it runs functFx1 and opens "Fill Fx 1", whatever CE's
# interfaceButtonFx1 (21) is called.
KEYS = {0: "Button 1", 1: "Button 2", 2: "Button 3", 3: "Button 4", 4: "Button 5", 5: "Button 6", 6: "Button 7",
        7: "Button 8", 8: "Instrument Parameters", 9: "Performance", 10: "File", 11: "Config", 12: "Master",
        13: "Sample Loader", 14: "Sample Playback", 15: "Sample Editor", 16: "Sample Recorder", 17: "Song",
        18: "Note", 19: "Instrument", 20: "FX1", 21: "FX2", 22: "Pattern", 23: "Play", 24: "Copy", 25: "Insert",
        26: "Up", 27: "Delete", 28: "Rec", 29: "Shift", 30: "Left", 31: "Down", 32: "Right",
        100: "Pad 1", 120: "Pad 21", 147: "Pad 48"}
PADS = 100                                                 # KEYS from here on are pads
PLAY, CANCEL, FILL = 23, 6, 7
STOPS = "This action will stop the pattern."               # CE's own question, Arp Fill or not
DOWN, LEFT, INSERT = 31, 30, 25
TYPES = {0, 25, 26, 27, 30, 31, 32}     # Enter, Insert, Up, Delete, Left, Down, Right: on the name keyboard
PAD_TYPES = {100: "1", 120: "o", 147: " "}                  # and the pads: mtKeyboardManager's valueMapPads, smallKeyboard
SELECTS = {0, 1, 2, 3, 4, 5, 6, 7, 19, 26, 30, 31, 32}  # the eight under the screen, Instrument, the arrows
ARP_FILL = 2                               # its button on the Pattern screen's page 3 in this project
# cPatternEditor's fields, from the build's DWARF (checked below: fillState reads 2 with Arp Fill open)
EDIT_MODE, FILL_STATE, TP_POPUP_MODE = 20, 344, 4587
VIEW_MODE = 576                            # cPatternEditor::patternViewMode
ON_SCREEN_MODULE = 8                       # Interface::onScreenModule
ACTION_PAGE = 581                          # cPatternEditor::actualActionButtonsPage, 0-2
PATTERN_SIZE = 16432                       # sizeof(Sequencer::strPattern), one of the two RAM patterns
OUTSIDE = 20                               # Sequencer::GRID_OUTSIDE_PATTERN, what a MIDI note comes as
FM_SAVE_ERROR = 43                         # fileManagerStatus::fmSaveError
ACTUAL_PATTERN = MT_VALUES + 4             # mtProject.values.actualPattern
PERF_TRACKS = 21644                        # strMtProject::perfTracksPatterns (DWARF)
ACTUAL_STEP = 4562                         # strTrackerPattern::actualStep
BLOCK_MS = 3                               # a main loop and an audio block (boot_rig)
TRACKS_AT = 28                             # after the file header, whose version byte CE writes on each save
CHUNK = 0x8000

failures = 0


def check(cond: bool, name: str, detail: str = "") -> bool:
    global failures
    if not cond:
        failures += 1
        print(f"FAIL {name}" + (f" ({detail})" if detail else ""), flush=True)
    return cond


class Snapshot:
    """The whole unit: the memories, the fake card and the rig's own counters"""
    FIELDS = ("now", "audio_masked", "audio_mask_depth", "heap_brk", "heap_peak")

    def __init__(self, u: screen.Ui):
        self.u, r = u, u.r
        self.memory = [(base, bytes(u.m.uc.mem_read(base, size))) for base, size in MAPS
                       if base not in (STUB_BASE, 0x60000000)]
        self.fields = {f: getattr(r, f) for f in self.FIELDS}
        self.scratch = u.m.scratch_next
        self.files, self.dirs = dict(r.sd.files), set(r.sd.dirs)
        self.handles, self.next = {k: list(v) for k, v in r.sd.handles.items()}, r.sd.next_handle
        self.held = set(r.held)
        self.failures = len(r.failures)
        self.frame = list(r.frames[-1])           # what the display shows until CE sends another frame

    def restore(self) -> None:
        u, r, uc = self.u, self.u.r, self.u.m.uc
        for base, was in self.memory:
            now = bytes(uc.mem_read(base, len(was)))
            if now == was:
                continue
            for at in range(0, len(was), CHUNK):
                if now[at:at + CHUNK] != was[at:at + CHUNK]:
                    uc.mem_write(base + at, was[at:at + CHUNK])
        for f, v in self.fields.items():
            setattr(r, f, v)
        u.m.scratch_next = self.scratch
        r.sd.files, r.sd.dirs = dict(self.files), set(self.dirs)
        r.sd.handles = {k: list(v) for k, v in self.handles.items()}
        r.sd.next_handle = self.next
        r.held.clear()
        r.held.update(self.held)
        del r.failures[self.failures:]
        r.frames[:] = [list(self.frame)]


class Keys:
    def __init__(self, axf: Path, folder: Path):
        self.u = u = screen.Ui(axf, folder)
        self.m = m = u.m
        self.ok = u.start("AF1 Arp")
        syms = u.r.syms
        one = lambda end: next(s.addr for n, s in syms.items() if n.endswith(end))  # noqa: E731
        self.opened, self.page, self.dialog, self.column = (
            one(f"arpfill12_GLOBAL__N_1{n}E") for n in ("6opened", "4page", "6dialog", "6column"))
        self.editor, self.interface = m.addr("patternEditor"), m.addr("mtInterface")
        self.tracker_pattern = m.addr("_ZN14cPatternEditor14trackerPatternE")
        self.popups = m.addr("mtPopups")
        self.step_popup = m.addr("_ZN15InterfacePopups17getStepPopupStateEv")
        self.modules = {s.addr: n for n, s in syms.items() if not s.is_func and s.size > 20 and 0x20000000 <= s.addr < 0x90000000}
        seq = bytes(m.read(m.addr("sequencer"), 2416))
        words = struct.unpack(f"<{len(seq) // 4}I", seq)
        at = [i for i in range(len(words) - 1) if words[i] > 0x20000000 and abs(words[i] - words[i + 1]) == PATTERN_SIZE]
        self.current = m.addr("sequencer") + 4 * at[0]          # Sequencer::currentPattern, bufferPattern next

    def pattern(self) -> bytes:
        return bytes(self.m.read(self.m.r32(self.current) + TRACKS_AT, PATTERN_SIZE - TRACKS_AT))

    def name(self) -> str:
        """What's typed on CE's name keyboard"""
        m = self.m
        kb = next(s.addr for n, s in self.u.r.syms.items() if n.endswith("15keyboardManagerE"))
        at = m.call(m.addr("_ZN17mtKeyboardManager7getNameEv"), kb)
        return bytes(m.read(at, 33)).split(b"\0")[0].decode("latin-1")

    def module(self) -> str:
        return self.modules.get(self.m.r32(self.interface + ON_SCREEN_MODULE), "?")

    def state(self) -> tuple:
        m = self.m
        return (m.r8(self.opened), m.r8(self.editor + FILL_STATE), m.r8(self.editor + EDIT_MODE),
                m.r8(self.tracker_pattern + TP_POPUP_MODE), m.call(self.step_popup, self.popups) & 0xFF)

    def tap(self, b: int, shift: bool = False) -> None:
        if b < PADS:
            self.u.press(b, shift)
            return
        if shift:
            self.u.r.press(SHIFT)
            self.u.loops(1)
        self.u.pad(b - PADS)
        if shift:
            self.u.r.release(SHIFT)
            self.u.loops(3)

    def hold(self, b: int) -> None:
        """Held 0.75 s: past the step popups' 180 and 500 ms, with the repeats Keys sends from 333 ms on"""
        r, u = self.u.r, self.u
        if b >= PADS:
            self.m.call(self.m.addr("_Z9onPadPushh"), b - PADS, max_insns=300_000_000)
            u.loops(250)
            self.m.call(self.m.addr("_Z12onPadReleaseh"), b - PADS, max_insns=300_000_000)
            u.loops(8)
            return
        r.press(b)
        u.loops(115)
        for _ in range(3):
            self.m.call(self.m.addr("_Z12onButtonHoldh"), b, max_insns=300_000_000)
            u.loops(45)
        r.release(b)
        u.loops(8)

    def settle(self) -> None:
        self.u.loops(12)

    def open_arp_fill(self) -> bool:
        """From the Pattern screen, as a user: Rec if edit mode is off, More to page 3, Arp Fill"""
        m = self.m
        if not m.r8(self.editor + EDIT_MODE):
            self.tap(REC)
        for _ in range(3):
            if m.r8(self.editor + ACTION_PAGE) == 2:
                break
            self.tap(BUTTON[7])
        self.tap(BUTTON[ARP_FILL])
        return m.r8(self.opened) == 1 and m.r8(self.editor + FILL_STATE) == 2

    def to_page(self, page: int) -> bool:
        for _ in range(len(PAGES)):
            if self.m.r8(self.page) == page:
                return True
            self.tap(BUTTON[5])
        return self.m.r8(self.page) == page


def ask(k: Keys, dialog: int) -> None:
    """On Library: 1 the name keyboard with a letter typed, 2 the delete question about a saved name.
    On Edit Chord: 3 the frame on Notes. On Rhythm: 4 the instrument list, its button still down, 5 the step FX
    with Chance on the step and the frame on Value, 6 CE's Fx list, FX1 still down"""
    if dialog == EDIT_ALL:
        k.tap(BUTTON[0])
        k.u.jog(-10)
        k.tap(BUTTON[3])
        f = k.u.r.shoot()
        check({"All", "Voicing"} <= set(labels(f)) and "Notes" not in labels(f) and k.m.r8(k.column) == 3,
              "Edit Chord on All, the frame on Voicing", str(labels(f)))
        return
    if dialog == ORDER_SEED:
        k.tap(BUTTON[0])
        k.u.jog(-10)                    # All
        k.tap(BUTTON[1])
        k.u.jog(20)                     # Random, the last row
        k.tap(BUTTON[2])
        f = k.u.r.shoot()
        check({"Random", "Seed"} <= set(labels(f)) and k.m.r8(k.column) == 2, "Note Order on Random, the frame on Seed",
              str(labels(f)))
        return
    if dialog == NOTES_PICKED:
        k.tap(BUTTON[4])
        check(k.m.r8(k.column) == 4, "the frame is on Notes")
        return
    if dialog == LIST_HELD:
        k.u.hold(BUTTON[4])
        check("  Instruments" in k.u.r.shoot().strings(), "the instrument list is open")
        return
    if dialog in (STEP_FX, FX_HELD):
        k.tap(FX_KEYS[0])
        k.tap(PADS + 10)
        k.tap(BUTTON[4])
        k.tap(PADS + 20)
        check({"Chance", "Value"} <= set(labels(k.u.r.shoot())), "the step FX view is up, Chance on the step",
              str(labels(k.u.r.shoot())))
        if dialog == FX_HELD:
            k.u.hold(FX_KEYS[0])
            check("  Fx" in k.u.r.shoot().strings(), "CE's Fx list is open")
        return
    k.tap(BUTTON[3])                    # Save
    k.tap(DOWN)                         # from the name to the keys
    k.tap(INSERT)                       # types one: CE takes no empty name
    if dialog == 2:
        k.tap(BUTTON[7])
        k.u.loops(40)
        k.tap(DELETE)
    k.settle()
    got = k.m.r8(k.dialog)
    check(got == (1, 3)[dialog - 1], f"{DIALOGS[dialog - 1]} is up", f"dialog {got}")     # dialogName, dialogDelete


def scrolling(frame) -> set[tuple[int, int, int]]:
    """Where CE scrolls a selected name too long for its list: drawn twice, one after the other. From, to and y
    of both, as far as the next text in the row: at some moments most of what shows is the second one"""
    at: dict[tuple, list[int]] = {}
    for x, y, _, text, _ in frame.texts:
        at.setdefault((y, text), []).append(int(x))
    found = set()
    for (y, text), xs in at.items():
        if len(xs) == 2 and 60 < max(xs) - min(xs) < 250:
            others = [min(o) for (oy, other), o in at.items() if oy == y and other != text and min(o) > min(xs)]
            found.add((max(0, min(xs) - 100), min([800, 2 * max(xs) - min(xs), *others]), int(y)))
    return found


def same_picture(a, b) -> bool:
    """Without the title bar, whose clock and position run on, and the names CE scrolls by itself"""
    pictures = []
    places = scrolling(a) | scrolling(b)
    for f in (a, b):
        p = bytearray(f.pixels[:])
        for left, right, y in places:
            for row in range(y, min(y + 20, 480)):
                p[(row * 800 + left) * 3:(row * 800 + right) * 3] = bytes((right - left) * 3)
        pictures.append(bytes(p[28 * 800 * 3:]))
    return pictures[0] == pictures[1]


def what_page(frame) -> str:
    title = next((t.strip() for t in frame.strings() if t.strip().startswith("Arp Fill: ")), "")
    return title[len("Arp Fill: "):] if title else ("Pattern" if "Arp Fill" in right_title(frame) else "")


class Case:
    def __init__(self, k: Keys, place: str, original: bytes, playing: bool, page: int, dialog: int, start,
                 held: int | None = None, view: bool = False):
        self.k, self.place, self.original, self.playing = k, place, original, playing
        self.page, self.dialog, self.labels = page, dialog, labels(start)
        self.picture = start                                    # held: with the list's button let go again
        self.held = held                                        # the button its list is held open by
        self.view = view                                        # on the step FX view
        self.column = k.m.r8(k.column)                          # the one with the red frame

    def run(self, snap: Snapshot, key: int, how: str, shots: Path | None) -> str:
        k, m = self.k, self.k.m
        snap.restore()
        name = f"{self.place}, {'Shift + ' if how == 'shift' else ''}{KEYS[key]} {'held' if how == 'hold' else 'tapped'}"
        preview = k.pattern()
        typed = k.name() if self.dialog == 1 else ""
        done = "?"
        try:
            k.hold(key) if how == "hold" else k.tap(key, how == "shift")
            k.settle()
            if self.held is not None and self.held in k.u.r.held:   # not if the press was the same button's
                k.u.let_go(self.held)
                k.settle()
            opened, fill, edit, popup, step = k.state()
            frame = k.u.r.shoot()
            if shots:
                frame.save(shots / f"{name.replace(', ', '_').replace(' ', '_')}.png")
            module, blue = k.module(), sum(frame.count_color(BORDER_BLUE, e) for e in BORDER_EDGES)
            on_pattern = module == "patternEditor"
            check(bool(opened) == (fill == 2) and not (opened and not on_pattern) and fill != 1,
                  f"{name}: Arp Fill's flag and CE's fillState agree",
                  f"opened {opened}, fillState {fill}, on {module}, {labels(frame)}")
            check(step == 0, f"{name}: no step popup is left open", str(step))
            now = k.pattern()
            if opened:
                page, dialog = m.r8(k.page), m.r8(k.dialog)
                shown = what_page(frame)
                # the step FX view: by an FX key, or there already and not left by a page change or its way out
                fx_view = shown.endswith(", step FX")
                check(dialog != 0 or shown.removesuffix(", step FX") == PAGES[page], f"{name}: the title is the page's",
                      f"{shown}, page {PAGES[page]}")
                want = page == screen.RHYTHM and (self.view and (key != screen.INSTRUMENT or self.held is not None)
                                                  or key in FX_KEYS and self.held is None)
                if not (key == LEFT and how == "hold" and self.view and self.held is None):   # its repeats walk out of it
                    check(dialog != 0 or fx_view == want, f"{name}: the step FX view is there when it should be", shown)
                check(dialog != 0 or (blue > 0) == (page == len(PAGES) - 1), f"{name}: the border only on Pattern", str(blue))
                check(popup & 1 == (page != len(PAGES) - 1) or dialog != 0 or popup == k.popup_mode[page],
                      f"{name}: the tracker's rows are the page's", f"popupMode {popup}")
                check(dialog != 0 or {"More", "Cancel", "Fill"} <= set(labels(frame)), f"{name}: Arp Fill's labels",
                      str(labels(frame)))
                check(edit == 1, f"{name}: edit mode stays on")
                check(now != self.original, f"{name}: the pattern holds the preview")
                done = "nothing" if (page, dialog) == (self.page, self.dialog) and labels(frame) == self.labels \
                    and now == preview else f"stays open: {shown or 'a question'}"
                if done == "nothing" and dialog == 0 and m.r8(k.column) != self.column:
                    done = "selects another setting"
                    check(key in SELECTS, f"{name}: only the buttons under the page and the arrows move the frame")
                # the pattern view moves while it plays; everywhere else the picture must be the same one
                moves = page == len(PAGES) - 1 and (self.playing or key == PLAY)
                if dialog == self.dialog == 1 and key in PAD_TYPES:     # once, held or with Shift too
                    check(k.name() == typed + PAD_TYPES[key], f"{name}: types its character",
                          f"{typed!r} became {k.name()!r}")
                    check(not same_picture(frame, self.picture), f"{name}: the typed character shows")
                    done = "types on the name keyboard"
                if done == "nothing" and dialog == 1 and key in TYPES and not same_picture(frame, self.picture):
                    done = "works the name keyboard"
                if done == "nothing" and not moves:
                    check(same_picture(frame, self.picture), f"{name}: the screen is as it was")
                if dialog and dialog != self.dialog:
                    done = "asks before it deletes" if dialog == 3 else "opens the name keyboard"
            else:
                kept = now != self.original
                filled = key == FILL and self.dialog == 0
                check(kept == filled, f"{name}: the pattern is {'the fill' if filled else 'as it was'}")
                check(blue == 0 and what_page(frame) == "", f"{name}: nothing of Arp Fill is left on the screen",
                      f"{blue} blue pixels, {what_page(frame)}")
                done = f"closes, pattern {'filled' if kept else 'put back'}, on {module}" + (", asks to stop the pattern" if STOPS in frame.strings() else "")
            if how != "tap" or done != "nothing" or self.playing:    # a tap that changed nothing: its hold does this
                self.again(name, fresh=not (key == FILL and self.dialog == 0))
            check(len(k.u.r.failures) == snap.failures, f"{name}: no assert and no failed malloc", str(k.u.r.failures[-2:]))
        except Exception as e:  # noqa: BLE001  an emulated crash is a result: the next case restores the memory
            check(False, f"{name}: runs", str(e)[:200])
            done = "stops the firmware"
        return done

    def again(self, name: str, fresh: bool) -> None:
        """Leave, come back, and Arp Fill must open and Cancel as at first"""
        k = self.k
        if k.m.r8(k.opened):
            if k.m.r8(k.dialog):
                k.tap(BUTTON[CANCEL])
            k.tap(BUTTON[CANCEL])
            k.settle()
            check(not k.m.r8(k.opened) and k.m.r8(k.editor + FILL_STATE) == 0, f"{name}: then Cancel closes Arp Fill")
            if fresh:
                check(k.pattern() == self.original, f"{name}: then Cancel puts the pattern back")
        elif STOPS in (f := k.u.r.shoot()).strings():       # the Sample Editor and Recorder ask that while it plays
            k.tap(BUTTON[next(int(x) // 100 for x, _, _, t, _ in f.texts if t == "Yes")])
            k.settle()
        k.tap(SONG)
        k.settle()
        k.tap(PATTERN)
        k.settle()
        if not check(k.module() == "patternEditor", f"{name}: back to the Pattern screen", k.module()):
            return
        before = k.pattern()
        if fresh:
            check(before == self.original, f"{name}: the pattern after leaving and coming back is as it was")
        if check(k.open_arp_fill(), f"{name}: Arp Fill opens again", str(k.state())):
            k.tap(BUTTON[CANCEL])
            k.settle()
            check(k.pattern() == before, f"{name}: and Cancel puts the pattern back")


def workspace(k: Keys, number: int) -> bytes:
    """A pattern's file in the Workspace, its steps"""
    return bytes(k.u.r.sd.files[f"Workspace/patterns/pattern_{number:02d}.mtp"])[TRACKS_AT:]


def same_steps(a: bytes, b: bytes) -> bool:
    return a[:16 * 1025] == b[:16 * 1025]          # the tracks, without the file's CRC after them


def events(k: Keys, base: Snapshot, original: bytes, shots: Path | None) -> None:
    """What isn't a button: each with Arp Fill open on Notes or on the Pattern page"""
    m, u, r = k.m, k.u, k.u.r
    fm, seq = m.addr("newFileManager"), m.addr("sequencer")
    number = lambda: m.r8(m.addr("mtProject") + ACTUAL_PATTERN)  # noqa: E731

    def opened() -> bool:
        return m.r8(k.opened) == 1 and m.r8(k.editor + FILL_STATE) == 2

    def closed() -> bool:
        return m.r8(k.opened) == 0 and m.r8(k.editor + FILL_STATE) == 0

    def clean(name: str) -> None:
        f = r.shoot()
        check(closed() and what_page(f) == "" and not sum(f.count_color(BORDER_BLUE, e) for e in BORDER_EDGES),
              f"{name}: closed, and nothing of it on the screen", f"{k.state()}, {what_page(f)}")

    def opens(name: str) -> None:
        before = k.pattern()
        if check(k.open_arp_fill(), f"{name}: Arp Fill opens again", str(k.state())):
            k.tap(BUTTON[CANCEL])
            k.settle()
            check(k.pattern() == before, f"{name}: and Cancel puts the pattern back")

    def start(page: int = 0) -> None:
        base.restore()
        k.to_page(page)
        k.settle()

    changed = lambda: m.call(m.addr("_ZN12cFileManager29setActualPatternStructChangedEv"), fm)  # noqa: E731
    for page in (0, len(PAGES) - 1):
        on = f"{PAGES[page]}: "

        # A MIDI Program Change while stopped goes to another pattern (processPendingMidiProgramChange)
        start(page)
        changed()                                        # an edit not saved yet, so CE saves the pattern now
        m.call(m.addr("_ZN9Sequencer27requestStoppedPatternSwitchEh"), seq, 2)
        u.loops(40)
        check(number() == 2, f"{on}a Program Change goes to pattern 2", str(number()))
        clean(f"{on}a Program Change")
        check(same_steps(workspace(k, 1), original), f"{on}a Program Change: pattern 1's file has no preview")
        check(same_steps(k.pattern(), workspace(k, 2)), f"{on}a Program Change: pattern 2 is its file")
        opens(f"{on}after a Program Change")

        # A MIDI note in edit mode: it sounds, and isn't written under Arp Fill
        start(page)
        preview = k.pattern()
        step = bytes(m.read(k.tracker_pattern + ACTUAL_STEP, 2))
        for note in ("_ZN9Sequencer12handleNoteOnEhhas", "_ZN9Sequencer13handleNoteOffEhhhs"):
            m.call(m.addr("_Z13sendSelectionv"))
            m.call(m.addr(note), seq, OUTSIDE, 60, 100, 160)
            u.loops(8)
        m.call(m.addr("_ZN14cPatternEditor24moveCursorByStepParallelEv"), k.editor)
        u.loops(4)
        check(opened() and k.pattern() == preview, f"{on}a MIDI note leaves the preview as it is", str(k.state()))
        check(bytes(m.read(k.tracker_pattern + ACTUAL_STEP, 2)) == step, f"{on}a MIDI note leaves the cursor where it was")
        k.tap(BUTTON[CANCEL])
        k.settle()
        check(k.pattern() == original, f"{on}a MIDI note, then Cancel: the pattern is as it was")

        # An autosave, and the save before USB storage: the file gets the pattern without the preview
        start(page)
        changed()
        m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=2_000_000_000)
        check(same_steps(workspace(k, 1), original), f"{on}a save while open writes the pattern without the preview")
        check(opened(), f"{on}a save leaves Arp Fill open", str(k.state()))
        k.tap(BUTTON[FILL])
        k.settle()
        filled = k.pattern()
        m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=2_000_000_000)
        check(filled != original and same_steps(workspace(k, 1), filled), f"{on}after Fill a save writes the arp")

        # A file error: CE starts the Pattern screen again (cPatternEditor::update)
        start(page)
        m.call(m.addr("_ZN12cFileManager22stopOperationWithErrorEh"), fm, FM_SAVE_ERROR)
        u.loops(40)
        clean(f"{on}a file error")
        check(k.pattern() == original, f"{on}a file error: the pattern is as it was")
        opens(f"{on}after a file error")

        # A step key held while Arp Fill opens, and let go in it
        for key in (18, 19, 20, 21):
            base.restore()
            k.tap(BUTTON[CANCEL])
            k.settle()
            for _ in range(3):
                if m.r8(k.editor + ACTION_PAGE) != 2:
                    k.tap(BUTTON[7])
            for held in (30, 250):                       # before CE's popup shows, and while it's up
                snap = Snapshot(u)
                r.press(key)
                u.loops(held // BLOCK_MS + 1)
                was = k.pattern()
                r.press(BUTTON[ARP_FILL])
                u.loops(250)
                r.release(BUTTON[ARP_FILL])
                r.release(key)
                u.loops(20)
                name = f"{KEYS[key]} held {held} ms before Arp Fill's button"
                _, fill, _, _, popup = k.state()
                check(opened() or closed(), f"{name}: open or closed, not between", str(k.state()))
                check(popup == 0 and fill != 1, f"{name}: no popup and no Fill over it", str(k.state()))
                if opened():
                    k.tap(BUTTON[CANCEL])
                    k.settle()
                    check(k.pattern() == was, f"{name}: Cancel puts the pattern back")
                opens(name)
                snap.restore()
            if page:
                break

        # A queued pattern: Arp Fill opened after CE has loaded it, so the interrupt swaps the patterns under it
        for late in (False, True):
            name = f"{on}a queued pattern, opened {'after' if late else 'before'} its load"
            start(page)
            if late:
                k.tap(BUTTON[CANCEL])
                k.settle()
            k.tap(PLAY)
            m.call(m.addr("_ZN9Sequencer27requestStoppedPatternSwitchEh"), seq, 2)
            loaded = m.addr("_ZN12cFileManager18isPatternPreloadedEh")
            for _ in range(6000):
                u.loops(1)
                if m.call(loaded, fm, 2) & 0xFF:
                    break
            if late:
                for _ in range(3):
                    if m.r8(k.editor + ACTION_PAGE) != 2:
                        k.tap(BUTTON[7])
                m.call(m.addr("_ZN4mods7arpfill4openEv"), max_insns=50_000_000)
                check(number() == 1 and opened(), f"{name}: open on pattern 1 with pattern 2 loaded", f"{number()}, {k.state()}")
            for _ in range(3000):
                u.loops(1)
                if number() == 2:
                    break
            u.loops(40)
            check(number() == 2, f"{name}: pattern 2 plays", str(number()))
            clean(name)
            check(same_steps(k.pattern(), workspace(k, 2)), f"{name}: pattern 2 is its file, untouched")
            check(same_steps(workspace(k, 1), original), f"{name}: pattern 1's file has no preview")
            opens(name)

        # The card pulled, USB storage, the power button, with the page or a question up
        for dialog in ((0,) if page else (0, 1, 2)):
            for what, on_, off in (("the card pulled", ("_Z18onSDCardSlotChangeb", 0), None),
                                   ("USB storage", ("_ZN9Interface22handleFileTransferModeEh", 1), ("Exit", 0)),
                                   ("the power button, let go", ("_Z19onPowerButtonChangei", 1),
                                    ("_Z19onPowerButtonChangei", 0))):
                start(PAGES.index("Library") if dialog else page)
                if dialog:
                    ask(k, dialog)
                where = f"{DIALOGS[dialog - 1]}: " if dialog else on
                for symbol, value in (s for s in (on_, off) if s):
                    if symbol == "Exit":                 # its button on CE's USB storage screen
                        k.tap(BUTTON[next(int(x) // 100 for x, _, _, t, _ in r.shoot().texts if t == "Exit")])
                        u.loops(60)
                        continue
                    args = (k.interface, value) if "Interface" in symbol else (value,)
                    m.call(m.addr(symbol), *args, max_insns=2_000_000_000)
                    u.loops(60)
                if off is None:
                    # only the pull: with the card back CE loads the project again, engines too, and the rig
                    # doesn't follow an engine that moves (sound_rig's ClosedCode)
                    check(closed() and k.pattern() == original, f"{where}{what}: closed, the pattern as it was",
                          str(k.state()))
                    continue
                if k.module() != "patternEditor":
                    k.tap(PATTERN)
                    k.settle()
                check(k.module() == "patternEditor", f"{where}{what}: back on the Pattern screen", k.module())
                clean(f"{where}{what}")
                check(k.pattern() == original, f"{where}{what}: the pattern is as it was")
                opens(f"{where}{what}")

        # Whatever else might take CE's fillState: Arp Fill closes itself instead of staying open behind it
        for value in (0, 1):
            start(page)
            m.write(k.editor + FILL_STATE, bytes([value]))
            u.loops(20)
            clean(f"{on}fillState {value} under it")
            check(k.pattern() == original, f"{on}fillState {value} under it: the pattern is as it was")
            opens(f"{on}fillState {value} under it")
    # Performance mode left while it plays: until the pattern ends the RAM pattern has other patterns' tracks
    # ("Pattern PERF"), which a fill would mark as changed and CE would save. Arp Fill waits for the end.
    start()
    k.tap(BUTTON[CANCEL])
    k.settle()
    k.tap(PLAY)
    m.call(m.addr("_ZN9Sequencer20enterPerformanceModeEv"), seq)
    m.write(m.addr("mtProject") + PERF_TRACKS, struct.pack("<2H", 1, 2))       # track 2 plays pattern 2's
    was = m.r32(k.current), k.pattern()
    for _ in range(3):
        if m.r8(k.editor + ACTION_PAGE) != 2:
            k.tap(BUTTON[7])
    k.tap(BUTTON[ARP_FILL])
    k.settle()
    check(closed() and (m.r32(k.current), k.pattern()) == was, "with performance tracks loaded Arp Fill doesn't open",
          str(k.state()))
    m.write(m.addr("mtProject") + PERF_TRACKS, struct.pack("<2H", 1, 1))
    opens("with this pattern's own tracks")

    # PNEM QoL's 8-track view: a tap on Pattern turns it on and off in Arp Fill too, as in the pattern view
    for page in range(len(PAGES)):
        start(page)
        preview = k.pattern()
        m.write(m.addr("_ZN4mods8defaultsE") + 17, bytes([1]))              # Mod::pnemqol, switched on for the device
        m.write(m.addr("_ZN4mods7pnemqol5itemsE") + 4, bytes([1]))          # kEightTrackView
        name = f"{PAGES[page]}: the 8-track view"
        for mode in (3, 0):                                     # kEightTrackColumns, then CE's 4 tracks
            k.tap(PATTERN)
            k.settle()
            f = r.shoot()
            check(m.r8(k.editor + VIEW_MODE) == mode, f"{name}: Pattern switches it", str(m.r8(k.editor + VIEW_MODE)))
            check(opened() and what_page(f) == PAGES[page] and {"More", "Cancel", "Fill"} <= set(labels(f))
                  and (sum(f.count_color(BORDER_BLUE, e) for e in BORDER_EDGES) > 0) == (page == len(PAGES) - 1),
                  f"{name}: Arp Fill's page stays whole", f"{k.state()}, {what_page(f)}, {labels(f)}")
            check(k.pattern() == preview, f"{name}: the preview stays")
            if shots and mode:
                f.save(shots / f"8_tracks_{page}.png")
        k.tap(PATTERN)
        k.tap(BUTTON[CANCEL])
        k.settle()
        clean(f"{name}, Cancel")
        check(k.pattern() == original, f"{name}: Cancel puts the pattern back")
    print(f"events: done, {failures} failures so far", flush=True)


def main() -> int:
    if sys.argv[1:] == ["--count"]:         # for run_tests.py: how many --pages there are
        print(len(PAGES) + len(DIALOGS))
        return 0
    a = argparse.ArgumentParser()
    a.add_argument("axf", type=Path)
    a.add_argument("project", type=Path)
    a.add_argument("--report", type=Path)
    a.add_argument("--shots", type=Path)
    a.add_argument("--pages", default=",".join(str(i) for i in range(len(PAGES) + len(DIALOGS))))
    a.add_argument("--keys", default=",".join(str(i) for i in KEYS))
    a.add_argument("--part", default="1/1", help="2/3: the second of three equal parts of the keys, to run side by side")
    a.add_argument("--how", default="tap,hold,shift")
    a.add_argument("--states", default="stopped,playing")
    a.add_argument("--events", nargs="?", const="yes", help="also MIDI, pattern switches, saves and the card; 'only' them")
    args = a.parse_args()
    print(f"-- {args.axf.name} --")
    with tempfile.TemporaryDirectory() as tmp:
        folder = projects.make(args.project, Path(tmp), "AF1 Arp", 0x40,
                               [(0, 1, projects.switches(projects.MOD_ARPFILL))])
        k = Keys(args.axf, folder)
    check(k.ok, "the project opens on the Pattern screen")
    k.tap(SONG)
    k.tap(PATTERN)
    original = k.pattern()
    check(k.open_arp_fill(), "Arp Fill opens")
    k.popup_mode = {}
    k.u.r.shoot()
    base = Snapshot(k.u)
    if args.events:
        events(k, base, original, args.shots)
        if args.events == "only":
            print(f"{failures} failures")
            return 1 if failures else 0
    rows: dict[tuple, dict] = {}
    count = 0
    part, parts = (int(x) for x in args.part.split("/"))
    keys = [int(x) for x in args.keys.split(",")][part - 1::parts]
    for at in (int(x) for x in args.pages.split(",") if x):
        for state in args.states.split(","):
            base.restore()
            page = at if at < len(PAGES) else DIALOG_PAGE[at - len(PAGES)]
            held = HELD_BY.get(at - len(PAGES) + 1)
            check(k.to_page(page), f"to {PAGES[page]}")
            if at >= len(PAGES):
                ask(k, at - len(PAGES) + 1)
            if state == "playing":
                k.tap(PLAY)
            k.settle()
            k.popup_mode[page] = k.state()[3]
            place = (PAGES[page] if at < len(PAGES) else DIALOGS[at - len(PAGES)]) + (", playing" if state == "playing" else "")
            snap = Snapshot(k.u)
            if held is not None:
                k.u.let_go(held)
                k.settle()
            case = Case(k, place, original, state == "playing", page, k.m.r8(k.dialog), k.u.r.shoot(), held,
                        at - len(PAGES) + 1 in (STEP_FX, FX_HELD))
            for key in keys:
                for how in args.how.split(","):
                    if how == "shift" and key == SHIFT:
                        continue
                    failed = failures
                    done = case.run(snap, key, how, args.shots)
                    rows.setdefault((place, key), {})[how] = done + (" **FAIL**" if failures > failed else "")
                    count += 1
            print(f"{place}: done, {failures} failures so far", flush=True)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("w", encoding="utf-8") as f:
            for place in dict.fromkeys(p for p, _ in rows):
                f.write(f"\n## {place}\n\n| Button | Tapped | Held | With Shift |\n|---|---|---|---|\n")
                for (p, key), r in rows.items():
                    if p == place:
                        f.write(f"| {KEYS[key]} | {r.get('tap', '')} | {r.get('hold', '')} | {r.get('shift', '')} |\n")
    print(f"{count} presses, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
