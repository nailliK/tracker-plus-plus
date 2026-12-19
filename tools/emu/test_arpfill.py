# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Arp Fill checks on full Tracker+ builds (docs/mt/ARPFILL_PLAN.md, section 12.2).

(d) CE's own timing, which Arp Fill's writing relies on (plan 6.2 and 6.5): a note on a step with
    Micro-move starts late by CE's map(m + 1, 0, 100, 1, 48) microsteps, and an OFF step with
    Micro-move ends the note late by the same amount. Run on plain CE (MT_NO_MODS) and on the mods
    build. The sequencer runs in time, as the audio interrupt runs it, and what it sends is caught at
    sendMidiNoteOn and sendMidiNoteOff (the Legato rig's Rig).

(m) The Library on the fake card: Save through CE's name keyboard, saving over a name after the
    confirm, a power cut's leftovers put right (a .bak with no file is the old file; a .tmp goes),
    Delete after the confirm, Save greyed while the card is lent as USB storage.
(n) Arp Fill's own control (page dots, chord row, step row) at its largest: 8 chords of 6 notes with an
    order and start each, 32 rhythm steps with an instrument and an FX each. An upper bound per call, as
    test_masterfx_rig.py counts it (text 24 B + 12 B a character, other commands 4 B). Whether whole
    pages fit a frame is test_arpfill_screen.py's: it has the bytes CE's display code really makes.
(p) The buttons: pressing the button of the column with the red frame goes one value on and from the
    last to the first, as CE's Fill, for every setting on every page; the frame never goes on a button or
    an empty column; the Library's buttons act on the list that's shown; the Delete key presses the
    page's Delete, takes out Edit Chord's note, is backspace on the name keyboard and does nothing on
    the other pages.
(r) The pads, on every setting: the row or value in the pad's place, and nothing past the end. Edit
    Chord's Notes: what the pads and Delete leave is what the model plays.
(s) The Rhythm page's held lists: a tap, a hold, what's picked in them, and every way they can end.
(f) An FX per rhythm step (docs/mt/ARPFILL_STEPFX_PLAN.md): CE's value range for each FX, as the model has
    it; FX1, FX2, Right from Instrument and CE's Fx list on the Rhythm page; the FX, its value and its pads
    as CE's; what each of the 44 FX leaves in the pattern, on notes, rests, ties and OFFs, against the model;
    then the same steps played by CE's sequencer: a macro on a rest reaches the step's own instrument, and no
    FX on a rest or an OFF keeps a note from ending.
(a, b, c, e, o) Arp Fill on CE's own Pattern screen code (mods build only): the page 3 button's
    open on the cursor's track and on a selection, the preview written from the copy (notes, m, V,
    q, the fill's instrument, the FX kept and removed), a jog's rewrite, Cancel putting the pattern
    back byte for byte, Fill with one Undo revision, the pattern-load guard, a rhythm step's own
    instrument and the fallback on tracks 9-16, More and Shift + More. The display and the buttons'
    binding are caught (test_tracklen.py's Screen); what's written is compared with
    tools/docs/arpfill_model.py.

Usage: python tools/emu/test_arpfill.py <axf> [<axf> ...]
       (the open/Fill checks run on builds that have Arp Fill)
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs"))
from test_legato import MIDI1, NOTE_OFF, PLAIN, Rig  # noqa: E402
import test_tracklen as tl  # noqa: E402
import test_step0 as step0  # noqa: E402
from test_step0 import FakeSd  # noqa: E402
from sound_rig import SoundRig  # noqa: E402
import arpfill_model as model  # noqa: E402

SETTINGS_SIZE = 310              # sizeof(arpfill::Settings): 8 chords of 12 bytes, two names of 33, 32 FX and values, 1.2's two
RESTS, RHYTHM_LENGTH, LEVEL, FX_TYPE, FX_VALUE = 243, 112, 113, 244, 276    # offsetof(Settings, ...) in arpfill.h's order
INVERSION_ALL, REPEAT = 308, 309                                            # 1.2's, at the end
ORDER_AT, SEED_AT = 4, 12

ARPFILL_ID = 18                 # Mod::arpfill
FX_CHANCE, FX_VOLUME, FX_GATE = 4, 18, 20
SHIFT = 29                      # interfaceButtonShift
MIDI_INSTR = 48                 # MIDI 1 (kSampleInstrumentsCount)
SYNTHS = 3                      # kSynthInstrumentsCount: first in the instrument list, then the samples and MIDI
PRESS, RELEASE = 1, 0           # enumButtonStates
# The pages (arpfillCe.cpp's kItems)
KEY, CHORDS, EDIT, ORDER, RHYTHM, LIBRARY, PATTERN = range(7)

failures = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""))
    if not cond:
        failures += 1


def micro_delay(m: int) -> int:
    """CE's Micro-move: map(m + 1, 0, 100, 1, 48) microsteps, integer"""
    return 1 + (m + 1) * 47 // 100


def first(log, kind, note):
    return next((b for b, k, n, _, _ in log if k == kind and n == note), None)


def test_micromove_off(axf: Path) -> None:
    r = Rig(axf)
    step = PLAIN                      # blocks a step
    micro = step / 48                 # blocks a microstep
    tol = 1.5                         # blocks: a message lands in the block its microstep falls in
    # A: note at 0, plain OFF at 2. B: note at 4, OFF at 6 with m. C: note at 8 with m, OFF at 10 with m.
    r.clear(16)
    r.put(0, note=60, instrument=MIDI1)
    r.put(2, note=NOTE_OFF, instrument=MIDI1)
    r.put(4, note=62, instrument=MIDI1)
    r.put(6, note=NOTE_OFF, instrument=MIDI1, micromove=49)
    r.put(8, note=64, instrument=MIDI1, micromove=19)
    r.put(10, note=NOTE_OFF, instrument=MIDI1, micromove=78)
    log = r.take(14)
    on_a, off_a = first(log, "on", 60), first(log, "off", 60)
    on_b, off_b = first(log, "on", 62), first(log, "off", 62)
    on_c, off_c = first(log, "on", 64), first(log, "off", 64)
    print(f"  {axf.name}: blocks a step {step:.2f}; A on {on_a} off {off_a}; B on {on_b} off {off_b}; "
          f"C on {on_c} off {off_c}")
    if None in (on_a, off_a, on_b, off_b, on_c, off_c):
        check(False, f"{axf.name}: every note played and ended", str(log))
        return
    base = on_a                       # step 0's start, as the rig sees it
    check(abs((off_a - base) - 2 * step) <= tol, f"{axf.name}: a plain OFF ends the note on its step",
          f"{off_a - base} blocks, want {2 * step:.1f}")
    want_b = 6 * step + micro_delay(49) * micro
    check(abs((off_b - base) - want_b) <= tol, f"{axf.name}: an OFF with m 49 ends the note half a step late",
          f"{off_b - base} blocks, want {want_b:.1f}")
    want_on_c = 8 * step + micro_delay(19) * micro
    check(abs((on_c - base) - want_on_c) <= tol, f"{axf.name}: a note with m 19 starts late",
          f"{on_c - base} blocks, want {want_on_c:.1f}")
    want_off_c = 10 * step + micro_delay(78) * micro
    check(abs((off_c - base) - want_off_c) <= tol, f"{axf.name}: an OFF with m 78 ends the note late",
          f"{off_c - base} blocks, want {want_off_c:.1f}")


# ---- (a, b, c, e, o) the Pattern screen ---------------------------------------------------------
class Ui:
    """Arp Fill on cPatternEditor, with the display and the buttons' binding caught."""

    def __init__(self, axf: Path):
        self.r = r = tl.Rig(axf)
        self.s = tl.Screen(r)
        m = self.m = r.m
        self.press: dict[int, int] = {}
        m.stub_function(m.addr("_ZN14InputProcessor12setButtonObjEhhPFvvE"),       # the dialogs': on a press
                        lambda mm: self.press.__setitem__(mm.arg(1), (mm.arg(3), False)))
        m.stub_function(m.addr("_ZN14InputProcessor12setButtonObjEhPFvhhE"),       # the pages': (button, state)
                        lambda mm: self.press.__setitem__(mm.arg(1), (mm.arg(2), True)))
        # CE's song timer, right label and popups on the screen, and the clock a held button is timed by
        self.now = 1000
        self.held_list: list[tuple] = []
        self.messages: list[str] = []
        for name, f in (("_ZN10cSongTimer4showEv", lambda mm: 0), ("_ZN10cSongTimer4hideEv", lambda mm: 0),
                        ("_ZN14cPatternEditor20hideActualParamOnBarEv", lambda mm: 0),
                        ("_ZN15InterfacePopups12showHeldListEPKcP7strList",
                         lambda mm: self.held_list.append(("show", mm.cstr(mm.arg(1)).strip()))),
                        ("_ZN15InterfacePopups16setHeldListValueEs",
                         lambda mm: self.held_list.append(("value", mm.arg(1) & 0xFFFF))),
                        ("_ZN15InterfacePopups12hideHeldListEv", lambda mm: self.held_list.append(("hide",))),
                        ("_ZN15InterfacePopups15listInstrumentsE14enumStepPopups", lambda mm: 0),
                        ("_ZN15InterfacePopups4showEhPKch", lambda mm: self.messages.append(mm.cstr(mm.arg(2))))):
            m.stub_function(m.addr(name), f)
        # nowMs(): Tracker::getInstance()->getPlatform()->getTimer()->millis(), inlined, so the objects are the
        # rig's: every virtual returns the object, and the clock's value in a field would be too clever by half
        self.clock = m.alloc(16, 4)
        clock_vt = m.alloc(4 * 64, 4)
        itself = m.add_stub(lambda mm: self.clock)
        for i in range(64):
            m.w32(clock_vt + 4 * i, itself)
        m.w32(self.clock, clock_vt)
        m.stub_function(m.addr("_ZN7Tracker11getInstanceEv"), lambda mm: self.clock)
        self.held_since = next(sy.addr for n, sy in m.elf.symbols.items() if n.endswith("arpfill12_GLOBAL__N_19heldSinceE"))
        self.undo = 0
        self.changed = 0
        m.stub_function(m.addr("_ZN12cFileManager24storePatternUndoRevisionEv"), self._undo)
        m.stub_function(m.addr("_ZN12cFileManager29setActualPatternStructChangedEv"), self._changed)
        for name in m.elf.symbols:
            if name.startswith(("_ZN14cPatternEditor5start", "_ZN14cPatternEditor13hideFillPopup",
                                "_ZN14cPatternEditor19fillInstrumentNames", "_ZN14cPatternEditor14focusOnPattern",
                                "_ZN14cPatternEditor14refreshPattern", "_ZN8cDisplay18synchronizeRefresh")):
                if m.elf.symbols[name].is_func:
                    m.stub_function(m.addr(name), lambda mm: 0)
        # The pads' lights: the real boot gives padsBacklight its Leds (test_arpfill_screen.py boots); this
        # rig doesn't, so they're caught: (kind, pad) for each set, ("clear",) for a clear
        self.lights: list[tuple] = []
        for name, sy in m.elf.symbols.items():
            if name.startswith("_ZN16cMtPadsBacklight") and sy.is_func:
                kind = "back" if "setBackLayer" in name else "front" if "setFrontLayer" in name else \
                    "clear" if "clearGlobalPads" in name else None
                m.stub_function(sy.addr, lambda mm, k=kind: self.lights.append((k, mm.arg(3))) if k else None)
        m.stub_function(m.addr("_ZN14cPatternEditor15lightUpPadBoardEv"), lambda mm: self.lights.append(("ce", 0)))
        # fonts[], whose character widths cut a value to its column: the unit's display start fills it
        # (cDisplay::loadFont) before any screen, which this rig skips, and it's junk until then
        SoundRig._font_metrics(SimpleNamespace(m=m, syms=m.elf.symbols))
        m.call(m.addr("_GLOBAL__sub_I__ZN4mods4initEP10FileSystem"))
        self.sd = FakeSd(m)
        m.call(m.addr("_ZN4mods4initEP10FileSystem"), self.sd.obj)
        m.write(m.addr("_ZN4mods8switchesE") + ARPFILL_ID, b"\x01")
        self.fn = {n: m.addr(f"_ZN4mods7arpfill{n}") for n in
                   ("4openEv", "3jogEs", "6updateEb", "5arrowEaa", "17beforePatternLoadEv", "3padEh",
                    "13instrumentKeyEh", "5fxKeyEh", "9deleteKeyEv")}
        # as the Pattern screen's start does before Arp Fill can open: it clears its lists, junk until then
        m.call(m.addr("_ZN4mods7arpfill13createControlEv"))

    def _undo(self, m) -> None:
        self.undo += 1

    def _changed(self, m) -> None:
        self.changed += 1

    def open(self) -> bool:
        self.m.call(self.fn["4openEv"], max_insns=50_000_000)
        return self.is_open()

    def is_open(self) -> bool:
        # isOpen() has no caller in the image, so the linker drops it: the flag itself
        return self.m.r8(self.m.addr("_ZN4mods7arpfill12_GLOBAL__N_16openedE")) != 0

    def update(self) -> None:
        self.m.call(self.fn["6updateEb"], 0, max_insns=50_000_000)

    def jog(self, v: int) -> None:
        self.m.call(self.fn["3jogEs"], v & 0xFFFFFFFF)
        self.update()

    def down(self, b: int, state: int = PRESS) -> None:
        handler, both = self.press[b]
        if both:
            self.m.call(handler, b, state, max_insns=50_000_000)
        elif state == PRESS:
            self.m.call(handler, max_insns=50_000_000)

    def up(self, b: int) -> None:
        if b in self.press:
            self.down(b, RELEASE)

    def button(self, b: int, shift: bool = False) -> None:
        if shift:
            self.s.held.add(SHIFT)
        self.down(b)
        self.s.held.discard(SHIFT)
        self.up(b)
        self.update()

    def wait(self, ms: int) -> None:
        """The clock stands still in this rig, so a held button's press moves back instead"""
        self.m.w32(self.held_since, (self.m.r32(self.held_since) - ms) & 0xFFFFFFFF)
        self.update()

    def pad(self, p: int) -> None:
        self.m.call(self.fn["3padEh"], p, max_insns=50_000_000)
        self.update()

    def key(self, state: int) -> None:
        """The Instrument key"""
        self.m.call(self.fn["13instrumentKeyEh"], state, max_insns=50_000_000)
        self.update()

    def fx_key(self, state: int) -> None:
        """The FX1 or FX2 key"""
        self.m.call(self.fn["5fxKeyEh"], state, max_insns=50_000_000)
        self.update()

    def right(self, n: int = 1) -> None:
        for _ in range(n):
            self.m.call(self.fn["5arrowEaa"], 1, 0)
        self.update()

    def left(self) -> None:
        self.m.call(self.fn["5arrowEaa"], 0xFFFFFFFF, 0)
        self.update()


def expect(settings: model.Settings, length: int) -> dict[int, model.Written]:
    return model.fill(settings, length)


def matches(u: Ui, buf: int, track: int, first: int, length: int, w: dict, instr: int, before: bytes,
            midi_instr_fallback: bool = False) -> list[str]:
    """Differences between the pattern's region and what Arp Fill should write there."""
    bad = []
    for i in range(length):
        note, ins, f0t, f0v, f1t, f1v, vol, mm = u.r.get(buf, track, first + i)
        o = struct.unpack("<bBBBBBbb", before[i * 8:(i + 1) * 8])
        x = w.get(i)
        want_note = x.num if x else -1
        if note != want_note:
            bad.append(f"step {first + i}: note {note}, want {want_note}")
            continue
        if x and (x.num >= 0 or x.fx):
            want_i = instr if x.instrument is None else x.instrument
            if ins != want_i:
                bad.append(f"step {first + i}: instrument {ins}, want {want_i}")
        if x and x.num >= 0:
            if vol != (x.v if x.v is not None else -1):
                bad.append(f"step {first + i}: V {vol}, want {x.v}")
        if x and (mm != (x.m if x.m is not None else -1)):
            bad.append(f"step {first + i}: m {mm}, want {x.m}")
        fx = [(f0t, f0v), (f1t, f1v)]
        if x and (x.num != -1 or x.fx):
            # a note, an OFF or a rhythm step's FX replaces the step whole: the gate in FX 1 (CE's fx[1]), the
            # rhythm step's FX in FX 2 (fx[0])
            want_fx = [x.fx or (0, 0), (FX_GATE, x.q) if x.num >= 0 and x.q is not None else (0, 0)]
            if fx != want_fx:
                bad.append(f"step {first + i}: FX {fx}, want {want_fx}")
        else:
            # an empty step keeps its FX but q, m and V
            kept = [(t, v) if t not in (2, FX_VOLUME, FX_GATE) else (0, 0) for t, v in ((o[2], o[3]), (o[4], o[5]))]
            if fx != kept:
                bad.append(f"step {first + i}: FX {fx}, want {kept}")
    return bad


def test_v12(u: Ui, buf: int, before: bytes, settings: int) -> None:
    """(u) 1.2: Near root and Smooth, the five orders, Repeat and Seed, written by the firmware as the model writes
    them. 1-5-6-7 in A minor (the plan's table), a chord every 4 steps, so the region has all four."""
    m = u.m
    kept = bytes(m.read(settings, SETTINGS_SIZE))

    def chords(inv: int, order: int = 0) -> None:
        m.write(settings + 1, bytes([1]))                       # Minor
        m.write(settings + CHORD_COUNT, bytes([4]))
        for i, d in enumerate((1, 5, 6, 7)):
            m.write(settings + CHORD_AT + CHORD_SIZE * i, bytes([d, 0, inv, 4, order, 0] + [0x80] * 6))

    def rewrite_at(root: int) -> None:
        m.write(settings, bytes([root - 1]))
        u.jog(1)                                                # Root back up: a rewrite

    def same(name: str, s: model.Settings) -> None:
        rewrite_at(s.root)
        w = expect(s, 16)
        bad = matches(u, buf, 0, 0, 16, w, 3, before)
        check(not bad, f"(u) {name}: the firmware writes what the model writes", "; ".join(bad[:4]))

    am = lambda inv, **kw: model.Settings(root=45, scale=1, chords=[model.Chord(d, inversion=inv, steps=4)  # noqa: E731
                                                                    for d in (1, 5, 6, 7)], **kw)
    for inv, name in ((0, "every chord on Root"), (model.NEAR_ROOT, "Near root"), (model.SMOOTH, "Smooth")):
        chords(inv)
        same(f"1-5-6-7, {name}", am(inv))
    near = model.voiced(45, 1, am(model.NEAR_ROOT).chords)
    check(near[1:] == [[40, 43, 47], [41, 45, 48], [43, 47, 50]], "(u) the model's Near root is the plan's table", str(near))
    for stored in range(7, 12):
        m.write(settings + ORDER_AT, bytes([stored]))
        same(f"Smooth, Order {model.ORDERS[stored]}", am(model.SMOOTH, order=model.ORDERS[stored]))
    m.write(settings + ORDER_AT, bytes([0]))
    chords(model.SMOOTH, order=1 + 9)                           # every chord's own order: Skip (Order 9, stored 1 + 9)
    s = am(model.SMOOTH)
    s.chords = [model.Chord(c.degree, inversion=c.inversion, steps=4, order="Skip") for c in s.chords]
    same("each chord's own Order Skip", s)
    chords(model.SMOOTH)
    m.write(settings + REPEAT, bytes([3]))
    m.write(settings + RHYTHM_LENGTH, bytes([4]))
    m.write(settings + LEVEL, bytes([100, 0, 100, 100]))
    same("Repeat 3 with a rest", am(model.SMOOTH, repeat=3, rhythm=[100, 0, 100, 100]))
    m.write(settings + RESTS, bytes([1]))
    same("Repeat 3, Move note", am(model.SMOOTH, repeat=3, rhythm=[100, 0, 100, 100], rests="Move note"))
    m.write(settings + RESTS, bytes([0]))
    m.write(settings + RHYTHM_LENGTH, bytes([1]))
    m.write(settings + LEVEL, bytes([100]))
    m.write(settings + ORDER_AT, bytes([6]))                    # Random
    for seed, repeat in ((1, 1), (7, 1), (7, 2), (999, 1)):
        m.write(settings + SEED_AT, struct.pack("<H", seed))
        m.write(settings + REPEAT, bytes([repeat]))
        same(f"Random, Seed {seed}, Repeat {repeat}", am(model.SMOOTH, order="Random", seed=seed, repeat=repeat))
    m.write(settings, kept)
    rewrite_at(kept[0])


def test_ui(axf: Path) -> None:
    probe = tl.Machine(axf) if hasattr(tl, "Machine") else None
    if probe is not None and "_ZN4mods7arpfill4openEv" not in probe.elf.symbols:
        print(f"skip {axf.name}: no Arp Fill")
        return
    u = Ui(axf)
    r, m = u.r, u.m
    r.clear(16)
    # the existing track: a note with instrument 3 on step 5, Chance on step 2, a Volume FX on step 3
    r.put(0, 0, 5, note=40)
    m.write(r.step_at(0, 0, 5) + 1, bytes([3]))
    r.put(0, 0, 2, fx=(FX_CHANCE, 50))
    r.put(0, 0, 3, fx=(FX_CHANCE, 40), fx2=(FX_VOLUME, 30))
    original = r.image(0)
    u.s.set_track(0)
    # the pads laid out as a new project's (Chromatic, offset 11, root C3), as Project Settings does
    pad_note = next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard14getNoteFromPad"))
    board = m.addr("mtPadBoard")
    m.call(next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard11setPadNotes")), board, 0, 11, 24)
    u.lights.clear()
    check(u.open(), "(a) the button opens Arp Fill on the cursor's track")
    # Root, the first column, takes a pad: its pads lit as CE lights a step's note, CE's own light cleared
    root_pads = [p for p in range(48) if m.call(pad_note, board, p, 0) & 0xFF == 48]
    lit = sorted(p & 0xFF for k, p in u.lights if k == "back")
    check(("clear" in [k for k, _ in u.lights]) and lit == root_pads,
          "(a) on Root the pads of the root (C4) are lit, and nothing else", f"lit {lit}, C4's pads {root_pads}")
    buf = 0 if r.image(0) != original else 1
    check(r.image(0) != original, "(a) the preview is written into the workspace pattern at once")
    before = original[tl.TRACK0 + 1: tl.TRACK0 + 1 + 16 * 8]
    w = expect(model.Settings(), 16)
    bad = matches(u, buf, 0, 0, 16, w, 3, before)
    check(not bad, "(b) the region holds the model's arp: notes, m, V, the fill's instrument (the first "
          "note's), each note's step replaced whole (q in FX 1, Chance and Volume gone)", "; ".join(bad[:4]))

    u.jog(2)            # Key & Timing, Root: C4 -> D4
    w2 = expect(model.Settings(root=50), 16)
    bad = matches(u, buf, 0, 0, 16, w2, 3, before)
    check(not bad, "(c) a jog on Root rewrites the region from the copy", "; ".join(bad[:4]))

    # Project Settings' Rests and ties (Settings::rests, its last byte: arpfill.h) with a rhythm of
    # play, rest, play, play: Move note gives every note of the order, as the model does
    st = m.elf.symbols.get("_ZN4mods7arpfill13settingsStoreE")
    check(st is not None and st.size == SETTINGS_SIZE, f"(c) Settings is {SETTINGS_SIZE} bytes",
          str(st.size if st else None))
    if st is not None and st.size == SETTINGS_SIZE:
        m.write(st.addr + RHYTHM_LENGTH, bytes([4]))
        m.write(st.addr + LEVEL, bytes([100, 0, 100, 100]))
        m.write(st.addr + RESTS, bytes([1]))
        u.jog(1)
        u.jog(-1)       # a rewrite, Root D4 again
        wm = expect(model.Settings(root=50, rhythm=[100, 0, 100, 100], rests="Move note"), 16)
        bad = matches(u, buf, 0, 0, 16, wm, 3, before)
        check(not bad and wm != expect(model.Settings(root=50, rhythm=[100, 0, 100, 100]), 16),
              "(c) Rests and ties Move note: the firmware's fill is the model's (and not Mute note's)",
              "; ".join(bad[:4]))
        m.write(st.addr + RESTS, bytes([0]))
        m.write(st.addr + RHYTHM_LENGTH, bytes([1]))
        m.write(st.addr + LEVEL, bytes([100]))
        u.jog(1)
        u.jog(-1)
        bad = matches(u, buf, 0, 0, 16, w2, 3, before)
        check(not bad, "(c) back to Mute note and Straight: the arp as before", "; ".join(bad[:4]))
        test_v12(u, buf, before, st.addr)

    u.right(2)          # Time
    u.jog(6)            # Time 1/4: notes on steps 0, 4, 8, 12, OFFs on 2, 6, ...; 1, 3, 5 ... empty
    w8 = expect(model.Settings(root=50, time="1/4"), 16)
    bad = matches(u, buf, 0, 0, 16, w8, 3, before)
    check(not bad and r.get(buf, 0, 3)[2:4] == (FX_CHANCE, 40),
          "(b) a step left empty between notes keeps its own FX (Chance) but loses q, m and V",
          "; ".join(bad[:4]) + f" step 3 {r.get(buf, 0, 3)}")
    u.jog(-6)           # back to 1/16

    u.changed = 0
    u.lights.clear()
    u.button(6)         # Cancel
    check(not u.is_open() and r.image(0) == original, "(c) Cancel puts the pattern back, byte for byte")
    check(("ce", 0) in u.lights, "(c) closing gives the pads back to CE (lightUpPadBoard)", str(u.lights[-3:]))
    check(u.undo == 0 and u.changed == 1, "(c) Cancel stores no Undo revision and marks the pattern changed",
          f"undo {u.undo} changed {u.changed}")

    u.open()
    u.button(7)         # Fill
    bad = matches(u, buf, 0, 0, 16, w2, 3, before)
    check(not u.is_open() and not bad, "(c) Fill keeps the arp for the settings shown (Root D4 kept)",
          "; ".join(bad[:4]))
    check(u.undo == 1, "(c) Fill stores one Undo revision", str(u.undo))

    # the pattern-load guard (8.2)
    r.clear(16)
    original = r.image(0)
    u.open()
    m.call(u.fn["17beforePatternLoadEv"], max_insns=50_000_000)
    check(not u.is_open() and r.image(0) == original, "(e) a pattern load closes Arp Fill as Cancel, before "
          "the pattern is saved")

    # Rhythm page: More four times; Instrument (column 4) to MIDI 2 on step 1
    r.clear(16)
    u.s.set_track(0)
    u.open()
    for _ in range(4):
        u.button(5)
    u.right(4)
    u.jog(SYNTHS + MIDI_INSTR + 2)  # Default, the synths, the samples, then MIDI 1 and 2
    ins = r.get(buf, 0, 0)[1]
    check(ins == MIDI_INSTR + 1, "(b) a rhythm step's Instrument gives its note that instrument", str(ins))
    u.button(5, shift=True)     # back to Note Order
    u.button(5)                 # and on to Rhythm again
    u.jog(-(MIDI_INSTR + 2) + 6)  # 6 samples in: instrument 6 (a sample instrument, index 5)
    ins = r.get(buf, 0, 0)[1]
    check(ins == 5, "(o) Shift + More goes back a page and More forward: Instrument is still the column jogged",
          str(ins))
    u.button(6)

    # a selection: tracks 8 and 9 (a sample track and a MIDI one), steps 4-11; nothing else changes
    r.clear(16)
    original = r.image(0)
    base = u.s.tp + tl.TP_ACTUAL_TRACK
    m.write(base + 16, bytes([2]))                       # selectState: a selection
    m.write(base + 19, bytes([7]))                       # selectStartTrack
    m.write(base + 20, struct.pack("<h", 4))             # selectStartStep
    m.write(base + 22, bytes([8]))                       # selectEndTrack
    m.write(base + 24, struct.pack("<h", 11))            # selectEndStep
    m.write(base + 26, bytes([0]))                       # selectColumn
    u.open()
    w = expect(model.Settings(root=50, instruments=[5]), 8)
    now = r.image(0)
    stride, size = tl.TRACK_STRIDE, 8
    outside = []
    for t in range(16):
        for st in range(16):
            o = tl.TRACK0 + t * stride + 1 + st * size
            inside = t in (7, 8) and 4 <= st <= 11
            if not inside and now[o:o + size] != original[o:o + size]:
                outside.append((t, st))
    check(not outside, "(a) a selection fills only its tracks and steps", str(outside[:4]))
    first_notes = [r.get(buf, t, 4) for t in (7, 8)]
    check(first_notes[0][0] == w[0].num and first_notes[0][1] == 5,
          "(b) the selection's first step plays the arp's first note on the step's own instrument",
          str(first_notes[0]))
    check(first_notes[1][0] == w[0].num and first_notes[1][1] >= MIDI_INSTR,
          "(b) on tracks 9-16 a sample instrument falls back to the fill's (a MIDI or synth one)",
          str(first_notes[1]))
    u.button(6)
    m.write(base + 16, bytes([1]))

    # Track Length: a track 6 steps long in a 16-step pattern is filled only to its own length
    r.clear(16)
    r.set_switch(True)
    r.set_pattern(1)
    ok_len = r.set_length(0, 6, 16)
    original = r.image(0)
    u.s.set_track(0)
    u.open()
    written = [st for st in range(16) if r.get(buf, 0, st)[0] != -1]
    check(ok_len and written and max(written) < 6,
          "(a) with Track Length, a 6-step track is filled on its steps 0x00-0x05 only", str(written))
    u.button(6)
    check(r.image(0) == original, "(c) and Cancel puts it back")
    r.set_switch(False)


# ---- (m) the Library on the fake card ------------------------------------------------------------
LIB = "Mods/Arp Fill"


def test_library(axf: Path) -> None:
    probe = tl.Machine(axf) if hasattr(tl, "Machine") else None
    if probe is not None and "_ZN4mods7arpfill4openEv" not in probe.elf.symbols:
        return
    u = Ui(axf)
    r, m, sd = u.r, u.m, u.sd
    # The firmware lists one folder by several suffixes; its filter is a std::function the stub
    # can't call. Its lambda's one capture, the suffix, is the first word of the function object.
    plain_list = sd.list_dir

    def list_dir():
        folder = tl.card_path(m.cstr(m.arg(1))) if hasattr(tl, "card_path") else m.cstr(m.arg(1)).strip("/")
        if folder.startswith(LIB):
            suffix = m.cstr(m.r32(m.arg(3))).lower()
            sd.list_filters[folder] = lambda name, x=suffix: name.lower().endswith(x) and len(name) > len(x)
        return plain_list()
    sd.list_dir = list_dir
    impl_vt = sd.vtable
    # re-point the vtable's listDirContents slot at the wrapper
    for i in range(m.sym("_ZTV14FileSystemImpl").size // 4 - 2):
        target = m.r32(m.addr("_ZTV14FileSystemImpl") + 8 + 4 * i) & ~1
        name = next((n for n, sy in m.elf.symbols.items()
                     if sy.addr & ~1 == target and n.startswith("_ZN14FileSystemImpl")), "")
        if "listDirContents" in name:
            m.w32(impl_vt + 4 * i, m.add_stub(lambda mm: sd._log("listDirContents", list_dir)))

    popups: list[tuple] = []
    # the keyboard's drawing and LEDs (the compiler may split or inline some of them)
    for name in ("_ZN17mtKeyboardManager12showKeyboardEv", "_ZN17mtKeyboardManager12showKeyboardEv.part.0",
                 "_ZN17mtKeyboardManager12hideKeyboardEv", "_ZN17mtKeyboardManager20showKeyboardEditNameEv",
                 "_ZN17mtKeyboardManager12hideEditNameEv", "_ZN14cPatternEditor20showKeyboardNameEditEPKcb",
                 "_ZN14cPatternEditor12showTitleBarEv", "_ZN15InterfacePopups13hideInfoPopupEv"):
        if name in m.elf.symbols:
            m.stub_function(m.addr(name), lambda mm: 0)
    m.stub_function(m.addr("_ZN15InterfacePopups13showInfoPopupEPKcS1_"),
                    lambda mm: popups.append((mm.cstr(mm.arg(1)), mm.cstr(mm.arg(2)) if mm.arg(2) else "")))
    kb = m.addr("_ZN14cModuleBase15keyboardManagerE") if "_ZN14cModuleBase15keyboardManagerE" in m.elf.symbols \
        else None
    fill_name = m.addr("_ZN17mtKeyboardManager8fillNameEPKc")
    get_state = m.addr("_ZN17mtKeyboardManager8getStateEv")
    if kb is None:
        kb = next(sy.addr for n, sy in m.elf.symbols.items() if n.endswith("15keyboardManagerE"))
    text = m.alloc(64, 4)

    def typed(name: str) -> None:
        m.write(text, name.encode() + b"\0")
        m.call(fill_name, kb, text)

    def keyboard() -> bool:
        return m.call(get_state, kb) & 0xFF != 0

    chords = f"{LIB}/Chords"
    for d in ("Mods", LIB, chords):                 # the folders, as a card that has saved before has them
        sd.dirs.add(d)
    sd.files[f"{chords}/Old.bak"] = bytes(8)        # a Save cut short: the old file, renamed
    sd.files[f"{chords}/Half.tmp"] = bytes(3)       # a Save cut short while writing
    r.clear(16)
    u.s.set_track(0)
    u.open()
    u.update()
    check(f"{chords}/Old.afc" in sd.files and f"{chords}/Old.bak" not in sd.files
          and f"{chords}/Half.tmp" not in sd.files,
          "(m) a power cut's leftovers: the .bak with no file becomes the file again, the .tmp goes",
          str(sorted(sd.files)))
    for _ in range(5):
        u.button(5)                                  # More to the Library page
    u.button(3)                                      # Save: the Library opens on the chords
    check(keyboard(), "(m) Save opens CE's name keyboard")
    typed("Verse 1")
    u.button(7)                                      # the keyboard's Save
    u.update()
    check(not keyboard(), "(m) the keyboard's Save closes it")
    f = sd.files.get(f"{chords}/Verse 1.afc")
    check(f is not None and bytes(f)[:5] == b"AFC1\x02" and len(f) == 103,
          "(m) the progression is written as Verse 1.afc, 103 bytes, AFC1 version 2",
          str(None if f is None else (bytes(f)[:4], len(f))))
    check(not [p for p in sd.files if p.endswith((".tmp", ".bak"))], "(m) nothing is left behind")

    u.button(3)
    typed("Verse 1")
    u.button(7)
    u.update()
    check(popups and popups[-1][0] == "This name already exists.",
          "(m) saving over a name asks first, with CE's question", str(popups[-1:]))
    before = bytes(sd.files[f"{chords}/Verse 1.afc"])
    u.button(6)                                      # No: back to the name
    check(keyboard(), "(m) No goes back to the keyboard")
    u.button(6)                                      # the keyboard's Cancel
    u.update()
    check(bytes(sd.files[f"{chords}/Verse 1.afc"]) == before, "(m) No and Cancel write nothing")

    u.button(3)
    typed("Verse 1")
    u.button(7)
    u.update()
    u.button(7)                                      # Yes
    u.update()
    check(f"{chords}/Verse 1.afc" in sd.files and not [p for p in sd.files if p.endswith((".tmp", ".bak"))],
          "(m) Yes replaces it, with nothing left behind")

    u.button(4)                                      # Delete: the chords are shown
    check(popups and popups[-1][0] == "Do you want to delete file:", "(m) Delete asks first",
          str(popups[-1:]))
    deleted = popups[-1][1]
    u.button(7)
    u.update()
    check(deleted and f"{chords}/{deleted}.afc" not in sd.files, f"(m) Yes deletes {deleted}.afc",
          str(sorted(sd.files)))

    m.call(u.fn["6updateEb"], 1, max_insns=50_000_000)   # the card lent as USB storage
    u.button(3)
    check(not keyboard(), "(m) Save does nothing while the card is lent")
    u.update()
    u.button(6)


# ---- (p) a column's button again, the frame and the Delete key ------------------------------------
# Each page's columns that are settings, not buttons: (what Note Order's Chord is on, the columns)
# Edit Chord's Chord has All too (1.2): on All only Chord and Voicing
SETTINGS = [(KEY, None, [0, 1, 2, 3, 4]), (CHORDS, None, [0, 1, 2]), (EDIT, "1/2", [1, 2, 3, 4]), (EDIT, "All", [3]),
            (EDIT, None, [0]), (ORDER, "All", [1, 3, 4]), (ORDER, "1/2", [1, 2]), (ORDER, None, [0]),
            (RHYTHM, None, [0, 1, 2, 3, 4]), (PATTERN, None, [0, 1, 2, 3, 4])]
CHORD_COUNT, CHORD_AT, CHORD_SIZE = 15, 16, 12   # offsets in Settings, and sizeof(Chord)
INSTRUMENT = 145                # offsetof(Settings, instrument): after rhythmLength (112) and 32 levels
INSTRUMENTS = 1 + 67            # Default, 3 synths, 48 samples, 16 MIDI channels


class AnyCase(step0.CardFiles):
    """The fake card's files, found whatever the capitals, as FatFs finds them (step0.card_path says the
    rig's card doesn't model that). A file that's written over keeps the name it has."""

    def _as_on_card(self, key):
        path = step0.card_path(key)
        return next((k for k in self if k.lower() == path.lower()), path)

    def __setitem__(self, key, value):
        super().__setitem__(self._as_on_card(key), value)

    def __getitem__(self, key):
        return super().__getitem__(self._as_on_card(key))

    def __contains__(self, key):
        return isinstance(key, str) and super().__contains__(self._as_on_card(key))

    def get(self, key, default=None):
        return super().get(self._as_on_card(key), default)

    def pop(self, key, *default):
        return super().pop(self._as_on_card(key), *default)


def test_buttons(axf: Path) -> None:
    probe = tl.Machine(axf) if hasattr(tl, "Machine") else None
    if probe is not None and "_ZN4mods7arpfill4openEv" not in probe.elf.symbols:
        return
    u = Ui(axf)
    r, m, sd = u.r, u.m, u.sd

    class BySuffix(dict):
        """the listing's filter: its lambda's one capture, the suffix, is the function object's first word"""
        def get(self, folder, default=None):
            if folder.startswith(LIB):
                suffix = m.cstr(m.r32(m.arg(3))).lower()
                return lambda name: name.lower().endswith(suffix) and len(name) > len(suffix)
            return dict.get(self, folder, default)
    sd.list_filters = BySuffix(sd.list_filters)
    popups: list[tuple] = []
    for name in ("_ZN17mtKeyboardManager12showKeyboardEv", "_ZN17mtKeyboardManager12showKeyboardEv.part.0",
                 "_ZN17mtKeyboardManager12hideKeyboardEv", "_ZN17mtKeyboardManager20showKeyboardEditNameEv",
                 "_ZN17mtKeyboardManager12hideEditNameEv", "_ZN14cPatternEditor20showKeyboardNameEditEPKcb",
                 "_ZN14cPatternEditor12showTitleBarEv", "_ZN15InterfacePopups13hideInfoPopupEv"):
        if name in m.elf.symbols:
            m.stub_function(m.addr(name), lambda mm: 0)
    m.stub_function(m.addr("_ZN15InterfacePopups13showInfoPopupEPKcS1_"),
                    lambda mm: popups.append((mm.cstr(mm.arg(1)), mm.cstr(mm.arg(2)) if mm.arg(2) else "")))
    anon = "_ZN4mods7arpfill12_GLOBAL__N_1"
    own = {n: next(sy.addr for s, sy in m.elf.symbols.items() if s.startswith(anon + f"{len(n)}{n}E"))
           for n in ("page", "column", "dialog", "valueTexts")}
    settings = m.addr("_ZN4mods7arpfill13settingsStoreE")
    kb = next(sy.addr for n, sy in m.elf.symbols.items() if n.endswith("15keyboardManagerE"))
    fill_name = m.addr("_ZN17mtKeyboardManager8fillNameEPKc")
    get_state = m.addr("_ZN17mtKeyboardManager8getStateEv")
    get_name = m.addr("_ZN17mtKeyboardManager7getNameEv")
    text = m.alloc(64, 4)

    def typed(name: str) -> None:
        m.write(text, name.encode() + b"\0")
        m.call(fill_name, kb, text)

    def column() -> int:
        return m.r8(own["column"])

    def value(c: int) -> str:
        if m.r8(own["page"]) == RHYTHM and c == 4:      # Instrument: this rig has no instrument names
            return str(m.r8(settings + INSTRUMENT))     # step 1's: Step is back on 1 by then
        return m.cstr(own["valueTexts"] + 24 * c)

    def delete_key() -> None:
        m.call(m.addr("_ZN4mods7arpfill9deleteKeyEv"), max_insns=50_000_000)
        u.update()

    def to_page(p: int) -> None:
        for _ in range(7):
            if m.r8(own["page"]) == p:
                return
            u.button(5)

    r.clear(16)
    u.s.set_track(0)
    u.open()
    # two chords, so Chord has somewhere to go
    to_page(CHORDS)
    u.right()
    u.button(3)                             # Add Chord
    check(column() == 1 and value(1) == "2/2", "(p) Add Chord adds one and the frame stays on Chord",
          f"column {column()}, {value(1)}")
    u.right(4)
    check(column() == 2, "(p) Right stops at Steps, the last setting before Add and Delete Chord", str(column()))

    def order_chord(text: str) -> None:
        """Note Order's Chord, from any column, back to the column"""
        if value(0) != text:
            at = column()
            while column() != 0:
                m.call(u.fn["5arrowEaa"], 0xFFFFFFFF, 0)
            u.jog(-1000)
            for _ in range(9):
                if value(0) == text:
                    break
                u.jog(1)
            if at:
                u.button(at)

    # every setting: its button pressed again and again gives what the jog gives, then the first again
    bad = []
    for p, chord, columns in SETTINGS:
        to_page(p)
        other = 1 if p in (ORDER, KEY, CHORDS, EDIT, RHYTHM, PATTERN) else 0
        for c in columns:
            if chord:
                order_chord(chord)
            away = other if c == 0 else 0
            if column() == c:               # put the frame elsewhere, so the press below only selects
                u.button(away)
            if (p, c) == (RHYTHM, 2):       # Length is back on 1: 3 steps, so Step has somewhere to go
                u.button(1)
                u.jog(2)
            u.button(c)
            if column() != c:
                bad.append(f"page {p} column {c}: the press didn't select it")
                continue
            u.jog(-1000)
            first_text = value(c)
            by_jog = []
            for _ in range(200):
                u.jog(1)
                if value(c) == (by_jog[-1] if by_jog else first_text):
                    break
                by_jog.append(value(c))
            u.button(away)                  # away and back: a first press
            held = by_jog[-1] if by_jog else first_text
            u.button(c)
            if value(c) != held:
                bad.append(f"page {p} column {c}: the first press changed {held} to {value(c)}")
            u.jog(-1000)
            by_button = []
            for _ in range(len(by_jog)):
                u.button(c)
                by_button.append(value(c))
            u.button(c)
            if not by_jog or by_button != by_jog or value(c) != first_text:
                bad.append(f"page {p} column {c}: jog {first_text} {by_jog[:4]}..{by_jog[-1:]}, "
                           f"button {by_button[:4]}..{by_button[-1:]}, then {value(c)}")
            if p == CHORDS and c == 0:      # it ends on Custom with the last progression's chords: 2 again
                while m.r8(settings + CHORD_COUNT) > 2:
                    delete_key()
    check(not bad, "(p) a framed column's button goes one value on, as the jog, and from the last to the first, "
          "on every setting; the first press only selects", "; ".join(bad[:4]))

    # the picked column is kept past a page where it's a button or empty
    to_page(EDIT)
    u.button(4)                             # Notes
    u.button(5)
    order_chord("All")
    on_order = column()
    u.button(5)
    on_rhythm = column()
    u.button(5, shift=True)
    u.button(5, shift=True)
    u.button(5, shift=True)
    check((on_order, on_rhythm, column()) == (4, 4, 2),
          "(p) picked Notes, the frame is on Repeat on Note Order, Instrument on Rhythm and Steps on Chords",
          f"{on_order}, {on_rhythm}, {column()}")
    to_page(ORDER)
    order_chord("1/2")
    u.button(3)
    u.button(4)
    check(column() not in (3, 4), "(p) an empty column's button does nothing", str(column()))

    # the Delete key on Chords: as Delete Chord; on the other pages, nothing
    to_page(CHORDS)
    u.button(2)
    before = value(1)
    u.button(3)
    added = value(1)
    delete_key()
    check(added.endswith(f"/{int(before.split('/')[1]) + 1}") and value(1).endswith("/" + before.split("/")[1])
          and column() == 2, "(p) the Delete key removes the chord on Chords, as Delete Chord, and the frame stays",
          f"{before}, Add {added}, the key {value(1)}, column {column()}")
    for _ in range(9):
        delete_key()
    check(value(1) == "1/1", "(p) and stops at one chord", value(1))
    bad = []
    for p in (KEY, EDIT, ORDER, RHYTHM, PATTERN):
        to_page(p)
        if p == EDIT:
            u.button(2)                     # Type: not on the notes
        image, kept = r.image(0), bytes(m.read(settings, SETTINGS_SIZE))
        delete_key()
        if r.image(0) != image or bytes(m.read(settings, SETTINGS_SIZE)) != kept or m.r8(own["dialog"]) or not u.is_open():
            bad.append(f"page {p}")
    check(not bad, "(p) on the other pages the Delete key does nothing", str(bad))

    test_pads(u, own, to_page, value, column, delete_key)
    test_held(u, own, to_page, value, column, delete_key)
    test_step_fx(u, own, to_page, column, delete_key)

    # the Library: a progression and a rhythm saved, the frame, and the buttons on the list that's shown
    to_page(LIBRARY)
    u.button(1)
    at = column()
    u.button(3)
    typed("Some chords")
    u.button(7)
    u.update()
    u.button(3)                             # the keyboard again, with the saved name in it, all selected
    name = m.cstr(m.call(get_name, kb))
    delete_key()
    cleared = m.cstr(m.call(get_name, kb))
    check(name == "Some chords" and cleared == "" and not popups,
          "(p) the Delete key is backspace on the name keyboard", f"{name!r}, then {cleared!r}")
    u.button(6)                             # its Cancel
    check(at == 1 and column() == 1, "(p) Save leaves the frame on the names", f"column {at}, {column()}")
    u.right()
    check(column() == 1, "(p) Right doesn't go on to Load, Save or Delete", str(column()))
    u.button(0)
    u.button(0)                             # Show: Rhythms
    check(value(0) == "Rhythms", "(p) Show's button again: Rhythms", value(0))
    u.button(2)
    u.button(4)
    check(not popups and not u.messages, "(p) with no rhythm saved, Load and Delete do nothing", f"{popups} {u.messages}")
    u.button(3)
    typed("A rhythm")
    u.button(7)
    u.update()
    files = sorted(p for p in sd.files if p.startswith(LIB))
    check(files == [f"{LIB}/Chords/Some chords.afc", f"{LIB}/Rhythms/A rhythm.afr"], "(p) both are on the card",
          str(files))
    u.button(4)
    asked = popups[-1:]
    u.button(6)                             # No
    delete_key()
    check(asked == [("Do you want to delete file:", "A rhythm")] and popups[-1:] == asked and len(popups) == 2,
          "(p) Delete and the Delete key ask about the list that's shown, the rhythms", str(popups))
    delete_key()
    check(len(popups) == 2, "(p) the Delete key does nothing while the question is on screen", str(popups))
    u.button(7)                             # Yes
    u.update()
    files = sorted(p for p in sd.files if p.startswith(LIB))
    check(files == [f"{LIB}/Chords/Some chords.afc"] and column() == 0,
          "(p) Yes deletes the rhythm, the progression stays, and so does the frame", f"{files}, column {column()}")
    delete_key()
    check(len(popups) == 2, "(p) with the list empty, the Delete key does nothing", str(popups))
    u.jog(-1)                               # Show: Chords
    delete_key()
    check(popups[-1] == ("Do you want to delete file:", "Some chords"), "(p) back on Chords, it asks about them",
          str(popups[-1:]))
    u.button(6)

    # Load: a saved progression with a chord of the user's own notes comes back whole, under its name
    to_page(EDIT)
    u.button(4)
    u.pad(u.pads.index(55))                 # G4 out of C4 E4 G4
    mine = bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE))
    to_page(LIBRARY)
    u.button(3)
    typed("My own")
    u.button(7)
    u.update()
    check(bytes(sd.files[f"{LIB}/Chords/My own.afc"])[4] == 2, "(p) a progression with own notes is saved")
    to_page(CHORDS)
    u.button(0)
    u.pad(2)
    changed = bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE))
    to_page(LIBRARY)
    u.button(1)
    u.jog(-100)
    u.messages.clear()
    u.button(2)
    u.update()
    to_page(CHORDS)
    check(changed != mine and bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE)) == mine and value(0) == "My own"
          and u.messages == ["Loaded"], "(p) Load brings it back, own notes and all, and says Loaded",
          f"{value(0)}, {u.messages}")
    sd.files.pop(f"{LIB}/Chords/My own.afc")
    to_page(LIBRARY)
    u.button(2)                             # gone from the card since it was listed
    u.update()
    check(u.messages[-1:] == ["Couldn't load"] and bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE)) == mine,
          "(p) a file that's gone says Couldn't load, and the chords stay", str(u.messages))

    # (q) names: every character CE's keyboard types, and a name the card already has
    sd.files = AnyCase(sd.files)
    folder = f"{LIB}/Chords"
    exists = ("This name already exists.", "Do you want to overwrite it?")

    def on_card() -> list[str]:
        return sorted(p[len(folder) + 1:] for p in list(sd.files) if p.startswith(folder))

    def open_keyboard() -> bool:
        return m.call(get_state, kb) & 0xFF != 0

    def save(name: str) -> None:
        """Save, the name, the keyboard's Save; the main loop runs on"""
        u.button(3)
        typed(name)
        u.button(7)
        u.update()

    def leave() -> None:
        """No and Cancel, back to the page"""
        for _ in range(2):
            if m.r8(own["dialog"]):
                u.button(6)
        u.update()

    for name in ("A.B", "me@home", "1+1", "a-b", "a.afc", " lead", ".dot", "32 characters, all of them kept.".replace(",", "+")):
        save(name)
        check(f"{name}.afc" in on_card() and not m.r8(own["dialog"]), f"(q) {name!r} is saved under that name",
              f"dialog {m.r8(own['dialog'])}, {on_card()}")
        leave()
    for name in ("", "   "):
        before = on_card()
        save(name)
        check(open_keyboard() and on_card() == before, f"(q) {name!r} is no name: the keyboard stays, as CE's does",
              str(on_card()))
        leave()

    files = on_card()
    old = bytes(sd.files[f"{folder}/Some chords.afc"])
    asked = len(popups)
    save("some CHORDS")
    check(popups[asked:] == [exists] and on_card() == files, "(q) a name that differs only in capitals asks first",
          f"{popups[asked:]}, {on_card()}")
    leave()
    check(on_card() == files and bytes(sd.files[f"{folder}/Some chords.afc"]) == old,
          "(q) No and Cancel leave the old one as it was", str(on_card()))
    asked = len(popups)
    save("some CHORDS")
    if popups[asked:] == [exists]:
        u.button(7)                         # Yes
        u.update()
    check(on_card() == sorted(["some CHORDS.afc"] + [f for f in files if f != "Some chords.afc"]),
          "(q) Yes replaces it, under the new capitals, with nothing left behind", str(on_card()))

    u.button(3)                             # Save while the card is lent: it waits, and Cancel drops it
    typed("Waiting")
    u.down(7)                               # not u.button, which runs update() with the card free
    m.call(u.fn["6updateEb"], 1, max_insns=50_000_000)
    check(open_keyboard() and "Waiting.afc" not in on_card(), "(q) with the card lent, Save waits on the keyboard",
          str(on_card()))
    leave()
    check("Waiting.afc" not in on_card(), "(q) and Cancel drops it", str(on_card()))

    # a Save that has to wait for the card writes what was there when it was pressed, not what came after
    def busy(button: int) -> None:
        """A button, then the main loop with the card lent (not u.button, whose update() has it free)"""
        u.down(button)
        m.call(u.fn["6updateEb"], 1, max_insns=50_000_000)

    save("wait")
    pressed = bytes(sd.files[f"{folder}/wait.afc"])
    sd.files[f"{folder}/wait.afc"] = old[:6] + bytes(len(old) - 6)      # so the write below shows
    u.button(3)
    typed("wait")
    u.button(7)                             # it's there: the question
    busy(7)                                 # Yes, with the card busy
    held = bytes(sd.files[f"{folder}/wait.afc"])
    asked = len(popups)
    for b in (2, 3, 4):                     # Load, Save and Delete are off until it's done
        busy(b)
    check(held != pressed and not m.r8(own["dialog"]) and len(popups) == asked and not open_keyboard(),
          "(q) with a Save waiting, Load, Save and Delete do nothing", f"dialog {m.r8(own['dialog'])}, {popups[asked:]}")
    were = [m.r8(settings + at) for at in (2, 15)]
    later = [1, 1 if were[1] != 1 else 2]   # Settings::chords and chordCount, as another project could have them
    for at, v in zip((2, 15), later):
        m.write(settings + at, bytes([v]))
    u.update()
    check(bytes(sd.files[f"{folder}/wait.afc"]) == pressed, "(q) the waiting Save writes what Save was pressed on")
    check([m.r8(settings + at) for at in (2, 15)] == later, "(q) and leaves the settings that came after alone")
    for at, v in zip((2, 15), were):
        m.write(settings + at, bytes([v]))

    for i in range(70):                     # more than the 64 the list takes; the last isn't in it
        sd.files[f"{folder}/n{i:02}.afc"] = old
    sd.files[f"{folder}/zz last.afc"] = old
    save("b")                               # reads the list again
    asked = len(popups)
    save("zz last")
    check(popups[asked:] == [exists], "(q) a name past the 64 listed asks too", str(popups[asked:]))
    leave()

    # (t) what the audit after diag13 found by reading (2026-12-16)
    saved_count = next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith(anon + "16savedChordsCountE"))

    def lend() -> None:
        """USB storage and back: the computer can have changed the files"""
        m.call(u.fn["6updateEb"], 1, max_insns=50_000_000)
        u.update()
        u.update()

    def frame(c: int) -> None:
        u.button(c if column() != c else (1 if c == 0 else 0))
        if column() != c:
            u.button(c)

    def set_to(c: int, text: str) -> bool:
        frame(c)
        u.jog(-1000)
        for _ in range(130):
            if value(c) == text:
                return True
            u.jog(1)
        return False

    for name in [p for p in list(sd.files) if p.startswith(folder)]:
        sd.files.pop(name)
    sd.files[f"{folder}/a1.afc"] = old
    sd.files[f"{folder}/b2.afc"] = old[:20]             # damaged
    sd.files[f"{folder}/c3.afc"] = old
    lend()
    check(m.r8(saved_count) == 3, "(t) the list is read again after USB storage", str(m.r8(saved_count)))
    to_page(CHORDS)
    frame(0)
    u.jog(-1000)
    seen = []
    for _ in range(30):
        u.jog(1)
        u.update()
        seen.append(value(0))
    check(seen[-1] == "c3" and "a1" in seen, "(t) the jog goes past a damaged file, one step at a time", str(seen[-18:]))
    u.button(0)                                         # at the last one: round to the first
    check(value(0) == "Custom", "(t) and the button goes round from the last", value(0))

    check(set_to(0, "1-5-6-4"), "(t) 1-5-6-4", value(0))
    to_page(KEY)
    check(set_to(1, "Major"), "(t) Major", value(1))
    chords_were = bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE))
    for way in (1, -1):
        for _ in range(40):
            u.jog(way)
    set_to(1, "Major")
    to_page(CHORDS)
    check(bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE)) == chords_were and value(0) == "1-5-6-4",
          "(t) Scale through the short scales and back leaves the progression as it was",
          f"{value(0)}, {bytes(m.read(settings + CHORD_AT, 8 * CHORD_SIZE)).hex()}")
    frame(1)
    u.jog(-1000)
    u.jog(-5)
    frame(2)
    u.jog(0)
    check(value(0) == "1-5-6-4", "(t) a turn that changes nothing leaves the progression's name", value(0))

    to_page(EDIT)                                       # Chord, Degree, Type, Inversion, Notes
    set_to(2, "7th")                                    # four notes
    frame(3)
    u.jog(3)
    seventh = value(3)
    frame(2)
    u.jog(-1)                                           # Triad, next to it: not by way of Custom, which
    check(value(2) == "Triad", "(t) Triad", value(2))   # takes the notes as they are, in Root inversion
    check((seventh, value(3)) == ("3rd", "2nd"), "(t) a triad shows the inversion that plays, after a 7th's 3rd",
          f"{seventh}, {value(3)}")
    frame(3)
    u.jog(-1000)

    to_page(ORDER)
    set_to(0, "All")
    frame(3)
    u.jog(1000)                                         # 4 octaves
    set_to(0, f"1/{m.r8(settings + CHORD_COUNT)}")
    frame(2)
    u.jog(1000)                                         # the last of them
    to_page(RHYTHM)
    frame(0)
    u.jog(-1000)
    u.jog(1)                                            # the first ready-made rhythm: no rest on step 1
    to_page(ORDER)
    set_to(0, "All")
    frame(3)
    u.jog(-1000)                                        # 1 octave: the start is past its notes now
    set_to(0, f"1/{m.r8(settings + CHORD_COUNT)}")
    plays = max(r.get(buf, 0, 0)[0] for buf in (0, 1))  # the RAM pattern the arp isn't in is empty
    notes_at = m.addr("_ZL7mtNotes")                    # CE's note names, 5 characters each
    size = 5
    check(value(2) == m.cstr(notes_at + size * plays), "(t) Start shows the note that plays first",
          f"{value(2)}, note {plays}")
    u.button(6)


# ---- (r) the pads ---------------------------------------------------------------------------------
def test_pads(u: Ui, own, to_page, value, column, delete_key) -> None:
    r, m = u.r, u.m
    settings = m.addr("_ZN4mods7arpfill13settingsStoreE")
    f = next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard14getNoteFromPad"))
    board = m.addr("mtPadBoard")
    m.call(next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard11setPadNotes")), board, 0, 11, 24)
    u.pads = [m.call(f, board, p, 0) & 0xFF for p in range(48)]
    plays = lambda: next(buf for buf in (0, 1) if any(r.get(buf, 0, st)[0] >= 0 for st in range(16)))  # noqa: E731

    def select(c: int) -> None:
        if column() != c:
            u.button(c)

    # every list, bar and number: what the jog reaches on the pad's row, and nothing past the end
    def by_jog() -> list[str]:
        u.jog(-1000)
        out = [value(column())]
        while True:
            u.jog(1)
            if value(column()) == out[-1]:
                return out
            out.append(value(column()))

    bad = []
    for p, c, rows in ((KEY, 1, None), (KEY, 2, None), (CHORDS, 0, None), (EDIT, 1, None), (EDIT, 2, None),
                       (EDIT, 3, None), (ORDER, 1, 12), (ORDER, 3, None), (ORDER, 4, 8), (RHYTHM, 1, None), (RHYTHM, 2, None),
                       (RHYTHM, 3, None), (RHYTHM, 0, None), (RHYTHM, 4, INSTRUMENTS), (CHORDS, 2, 128)):
        to_page(p)
        if (p, c) == (RHYTHM, 2):
            select(1)
            u.pad(9)                            # Length 10
        select(c)
        want = by_jog()
        if rows and len(want) != rows:
            bad.append(f"page {p} column {c}: {len(want)} rows")
        u.jog(-1000)
        for pad in range(47, -1, -1):
            was = value(c)
            u.pad(pad)
            if value(c) != (want[pad] if pad < len(want) else was):
                bad.append(f"page {p} column {c} pad {pad}: {value(c)}, want {want[pad] if pad < len(want) else was}")
    check(not bad, "(r) a pad picks the row in its place, and nothing past a list's end", "; ".join(bad[:5]))

    to_page(KEY)
    select(0)
    u.pad(u.pads.index(50))
    d4 = m.r8(settings)
    u.pad(u.pads.index(48))
    check((d4, m.r8(settings)) == (50, 48), "(r) on Root a pad is the root", f"{d4}, {m.r8(settings)}")
    ends = []
    for c in (3, 4):
        select(c)
        seen = []
        for pad in range(48):
            u.pad(pad)
            seen.append(value(c))
        ends.append((seen[0], seen[23], seen[-1], sorted(seen, key=seen.index) == seen))
    check(ends == [("5%", "55%", "Hold", True), ("Inst", "49", "100", True)],
          "(r) Gate and Velocity go from their least on the first pad to their most on the last", str(ends))
    select(3)
    u.jog(-1000)
    u.jog(9)                                    # 50%
    select(4)
    u.jog(-1000)

    # Edit Chord's notes, against the model
    to_page(CHORDS)
    select(0)
    u.pad(1)                                    # "1": one chord
    select(2)
    u.pad(15)                                   # its Steps back to 16: the check above left 1
    to_page(KEY)
    select(1)
    u.pad(2)                                    # Major
    to_page(EDIT)
    select(4)
    rhythm = model.Settings(root=48, scale=2)

    def arp(own_notes) -> list[str]:
        rhythm.chords = [model.Chord(1, "Custom", own=tuple(own_notes))]
        w = expect(rhythm, 16)
        buf = plays()
        return [f"{st}: {r.get(buf, 0, st)[0]} want {w[st].num if st in w else -1}" for st in range(16)
                if r.get(buf, 0, st)[0] != (w[st].num if st in w else -1)]
    kind = lambda: m.r8(settings + CHORD_AT + 1)  # noqa: E731
    u.lights.clear()
    u.pad(u.pads.index(52))
    lit = sorted({u.pads[p & 0xFF] for k, p in u.lights[max(i for i, x in enumerate(u.lights) if x[0] == "clear"):] if k == "back"})
    check(kind() == 36 and not arp([0, 7]) and lit == [48, 55] and m.r8(settings + 2) == 0,
          "(r) the E4 pad takes E4 out of C4 E4 G4: the arp is C4 G4, those pads are lit, and the progression is Custom",
          f"type {kind()}, {arp([0, 7])[:4]}, lit {lit}")
    u.pad(u.pads.index(52))
    check(not arp([0, 4, 7]) and value(4) == "E4", "(r) again: it's back, and the list is on it", value(4))
    delete_key()
    check(not arp([0, 7]), "(r) the Delete key takes out the note the list is on", str(arp([0, 7])[:4]))
    for n in (45, 47, 59, 62):
        u.pad(u.pads.index(n))
    six = [-3, -1, 0, 7, 11, 14]
    check(not arp(six), "(r) notes below and above, up to 6", str(arp(six)[:4]))
    u.pad(u.pads.index(64))
    check(not arp(six), "(r) a 7th isn't added", str(arp(six)[:4]))
    select(1)
    u.pad(1)
    check(not [x for x in [0] if r.get(plays(), 0, 0)[0] != 45 + 2], "(r) Degree 2 moves them all",
          str(r.get(plays(), 0, 0)[0]))
    u.pad(0)
    select(4)
    for n in (45, 47, 55, 59, 62):
        u.pad(u.pads.index(n))
    u.pad(u.pads.index(48))
    delete_key()
    check(not arp([0]) and value(4) == "C4", "(r) the last note stays, whether by its pad or the Delete key", value(4))
    select(2)
    u.pad(1)                                    # Triad
    check(kind() == 0 and value(4) == "C4", "(r) Triad in the Type list is a triad again", str(kind()))
    u.pad(0)
    check(kind() == 36 and not arp([0]), "(r) and Custom the user's own notes again", str(arp([0])[:4]))
    u.pad(1)


# ---- (s) the Rhythm page's held lists --------------------------------------------------------------
def test_held(u: Ui, own, to_page, value, column, delete_key) -> None:
    r, m = u.r, u.m
    settings = m.addr("_ZN4mods7arpfill13settingsStoreE")
    anon = "_ZN4mods7arpfill12_GLOBAL__N_1"
    flag = {n: next(sy.addr for s, sy in m.elf.symbols.items() if s.startswith(anon + f"{len(n)}{n}E"))
            for n in ("heldOpen", "heldBy")}
    is_open = lambda: m.r8(flag["heldOpen"]) != 0  # noqa: E731
    instrument = lambda: m.r8(settings + INSTRUMENT)  # noqa: E731
    INSTRUMENT_KEY = 8

    def press(b: int) -> None:
        u.key(PRESS) if b == INSTRUMENT_KEY else u.down(b)

    def let_go(b: int) -> None:
        u.key(RELEASE) if b == INSTRUMENT_KEY else u.up(b)
        u.update()

    to_page(RHYTHM)
    u.button(1)
    for b, c, title in ((0, 0, "Rhythm"), (4, 4, "Instruments"), (INSTRUMENT_KEY, 4, "Instruments")):
        who = "the Instrument key" if b == INSTRUMENT_KEY else f"button {b + 1}"
        u.button(1)
        u.held_list.clear()
        was = value(c)
        press(b)
        u.wait(100)
        short = is_open()
        u.wait(100)
        check(not short and is_open() and column() == c and u.held_list[0] == ("show", title),
              f"(s) holding {who} 180 ms opens the {title} list", f"{u.held_list}, column {column()}")
        u.jog(-1000)
        u.jog(3)
        third = value(c)
        u.pad(1)
        first = value(c)
        m.call(u.fn["5arrowEaa"], 0, 0xFFFFFFFF)        # Down: the next row
        u.update()
        down = value(c)
        m.call(u.fn["5arrowEaa"], 1, 0)                 # Right: nothing, the list has one column
        u.update()
        check(len({third, first, down}) == 3 and column() == c and is_open()
              and [x for x in u.held_list if x[0] == "value"][-1] == ("value", 2),
              "(s) the jog, a pad and Down pick in it", f"{third}, {first}, {down}, {u.held_list[-3:]}")
        page = m.r8(own["page"])
        for other in (1, 5, 6, 7):
            u.button(other)
        delete_key()
        check(u.is_open() and is_open() and m.r8(own["page"]) == page and value(c) == down,
              "(s) the other buttons and Delete do nothing under it")
        let_go(b)
        check(not is_open() and u.held_list[-1] == ("hide",) and value(c) == down,
              f"(s) letting {who} go closes it and keeps the pick", f"{value(c)}, {u.held_list[-2:]}")
        # taps
        u.button(1)
        press(b)
        let_go(b)
        once = value(c)
        press(b)
        let_go(b)
        twice = value(c)
        check(once == down and (twice == down) == (b == INSTRUMENT_KEY) and column() == c,
              f"(s) a tap on {who} selects it" + ("" if b == INSTRUMENT_KEY else ", and the next goes one value on"),
              f"{down}, {once}, {twice}")
        press(b)
        u.jog(1)
        turned = value(c)
        let_go(b)
        check(value(c) == turned, "(s) a turn while it's held, before the list is up: letting go adds nothing",
              f"{turned}, {value(c)}")
        u.jog(-1000)
        del was

    # a pad in the instrument list is the list's row, whatever the number of the instrument
    for pad, want in ((0, 0), (1, 1 + 64), (3, 1 + 66), (4, 1), (9, 6)):
        press(INSTRUMENT_KEY)
        u.wait(200)
        u.pad(pad)
        let_go(INSTRUMENT_KEY)
        check(instrument() == want, f"(s) the instrument list's row {pad} is Settings' {want}", str(instrument()))
    u.pad(0)

    # every way it can end with the button still down: nothing of it stays, and the late release does nothing
    def after(name: str, buttons_back: bool = True) -> None:
        closed = not is_open() and m.r8(flag["heldBy"]) == 255 and u.held_list[-1] == ("hide",)
        image = r.image(0)
        let_go(4)
        check(closed and r.image(0) == image, f"(s) {name} with the list up: it's gone, and the release does nothing",
              f"{u.held_list[-2:]}")

    press(4)
    u.wait(200)
    m.call(u.fn["17beforePatternLoadEv"], max_insns=50_000_000)
    after("a pattern load")
    check(not u.is_open(), "(s) and Arp Fill closed")
    u.open()
    to_page(RHYTHM)
    press(4)
    u.wait(200)
    m.call(u.fn["6updateEb"], 1, max_insns=50_000_000)  # lent as USB storage and back: the names are read again
    u.update()
    after("the Library read again")
    press(4)
    u.button(5)                                         # More while it's held, before the list is up
    u.wait(1000)
    check(not is_open() and m.r8(own["page"]) == LIBRARY, "(s) More while a button is held: the next page, no list",
          str(m.r8(own["page"])))
    let_go(4)
    for p in (KEY, CHORDS, EDIT, ORDER, LIBRARY, PATTERN):
        to_page(p)
        before = column(), bytes(m.read(settings, SETTINGS_SIZE))
        u.key(PRESS)
        u.wait(1000)
        u.key(RELEASE)
        if (column(), bytes(m.read(settings, SETTINGS_SIZE))) != before or is_open():
            check(False, f"(s) the Instrument key does nothing on page {p}", str(column()))
    to_page(KEY)


# ---- (f) an FX per rhythm step ----------------------------------------------------------------------
FX_NAMES = 45                       # None and CE's 44, in its list's order
CHANCE, MACRO_A, TEMPO, PANNING, MICROTUNE, REVERSE, MIDI_CHORD, OFF_FX, BREAK = 4, 8, 15, 31, 34, 26, 14, 1, 13


def test_fx_ranges(axf: Path) -> None:
    """CE's getFxMin and getFxMax against the model's copy, which the host tests' fxRange() is too"""
    r = Rig(axf)
    m = r.m
    low, high = (m.addr(next(n for n in m.elf.symbols if n.startswith(f"_ZN9Sequencer8{f}"))) for f in ("getFxMin", "getFxMax"))
    got = {t: (m.call(low, r.seq, t, 0) & 0xFFFF, m.call(high, r.seq, t, 0) & 0xFFFF) for t in range(1, 46) if t != BREAK}
    want = {t: (model.FX_MIN.get(t, 0), model.FX_MAX[t]) for t in model.FX_MAX}
    check(got == want and len(got) == 44, "(f) CE's value range for each of its 44 FX is the model's",
          str({t: (got.get(t), want.get(t)) for t in set(got) | set(want) if got.get(t) != want.get(t)}))


def test_step_fx(u: Ui, own, to_page, column, delete_key) -> None:
    r, m = u.r, u.m
    settings = m.addr("_ZN4mods7arpfill13settingsStoreE")
    anon = "_ZN4mods7arpfill12_GLOBAL__N_1"
    flag = {n: next(sy.addr for s, sy in m.elf.symbols.items() if s.startswith(anon + f"{len(n)}{n}E"))
            for n in ("heldOpen", "heldBy", "fxView", "stepAt", "rewritePending")}
    view = lambda: m.r8(flag["fxView"])  # noqa: E731
    fx = lambda st=0: (m.r8(settings + FX_TYPE + st), m.r8(settings + FX_VALUE + st))  # noqa: E731
    label = lambda c: m.cstr(own["valueTexts"] + 24 * c)  # noqa: E731
    rhythm = lambda: m.r8(settings + 8)  # noqa: E731  Settings::rhythm
    plays = lambda: next(buf for buf in (0, 1) if any(r.get(buf, 0, st)[0] >= 0 for st in range(16)))  # noqa: E731

    to_page(RHYTHM)
    u.button(0)
    u.jog(-1000)
    u.jog(1)                                            # Straight: one step
    u.button(1)
    u.jog(3)                                            # 4 steps
    # into the view and out of it
    u.fx_key(PRESS)
    in_by_key = view(), column()
    u.fx_key(RELEASE)
    check(in_by_key == (1, 3) and (view(), column()) == (1, 3) and label(3) == "None" and label(4) == "--",
          "(f) a tap on an FX key: the step FX view, the frame on FX, which reads None; Value has nothing to set",
          f"{in_by_key}, {view()}, {column()}, {label(3)!r}, {label(4)!r}")
    u.left()
    back = view(), column()
    u.right()
    again = view(), column()
    u.key(PRESS)
    u.key(RELEASE)
    check((back, again, (view(), column())) == ((0, 4), (1, 3), (0, 4)),
          "(f) Left from FX is Instrument, Right from Instrument is FX, the Instrument key is Level and Instrument",
          f"{back}, {again}, {view()}, {column()}")
    u.left()
    check((view(), column()) == (0, 3), "(f) Left from Instrument is Level, as before", f"{view()}, {column()}")
    u.button(0)
    u.jog(-1000)
    u.jog(1)
    u.button(1)
    u.jog(3)
    u.button(0)
    u.jog(-1000)                                        # Custom, 4 steps

    # every FX by the jog on FX: CE's list, its short names, each at CE's default value
    default = m.addr(next(n for n in m.elf.symbols if n.startswith("_ZN9Sequencer12getFxDefault")))
    u.fx_key(PRESS)
    u.fx_key(RELEASE)
    u.jog(-1000)
    order, names, off = [fx()[0]], [label(3)], []
    for _ in range(60):
        u.jog(1)
        t, v = fx()
        if t == order[-1]:
            break
        order.append(t)
        names.append(label(3))
        if v != m.call(default, r.seq, t) & 0xFF:
            off.append((t, v))
    check(len(order) == FX_NAMES and sorted(order) == [0] + sorted(model.FX_MAX) and len(set(names)) == FX_NAMES and not off,
          "(f) the jog on FX goes through CE's list, None and 44 FX, each at CE's first value for it",
          f"{len(order)}: {order}, {names}, {off}")
    u.button(3)
    check(fx() == (0, 0), "(f) the button under FX goes from the last round to None", str(fx()))
    bad = []
    for p in range(47, -1, -1):
        was = fx()[0]
        u.pad(p)
        if fx()[0] != (order[p] if p < FX_NAMES else was):
            bad.append((p, fx()))
    check(not bad, "(f) a pad picks the FX in its place in CE's list, and nothing past its end", str(bad[:5]))

    # the value: CE's range, by the jog, the button and the pads, and CE's text for it
    fn = m.addr("_ZN9Sequencer23makeFxValLabelWithAlginEPcihhNS_17enFxValLabelAlignE")
    sp_text = m.alloc(8, 4)

    def ce_text(t: int, v: int) -> str:
        m.write(sp_text, bytes(8))
        m.call(fn, r.seq, sp_text, 4, t, v, 1)
        return m.cstr(sp_text)
    bad = []
    for t in model.FX_MAX:
        lo, hi = model.FX_MIN.get(t, 0), model.FX_MAX[t]
        if column() != 3:
            u.button(3)
        u.pad(order.index(t)) if order.index(t) < 48 else None
        u.button(4)
        u.jog(-1000)
        first, text = fx(), label(4)
        u.jog(1000)
        last, end = fx(), label(4)
        u.button(4)
        round_ = fx()
        if (first, last) != ((t, lo), (t, hi)) or round_ != (t, lo) or (text, end) != (ce_text(t, lo), ce_text(t, hi)):
            bad.append((t, first, last, round_, text, end))
        reach = min(47, hi - lo)
        for p in (47, 0, 1, 23, reach):
            u.pad(p)
            want = lo + (int(min(p, reach) * (hi - lo) / reach + 0.5) if reach else 0)
            if fx() != (t, want):
                bad.append((t, p, fx(), want))
    check(not bad, "(f) each FX's value: CE's smallest to its largest, the button round to the first, CE's pads, CE's text",
          str(bad[:4]))

    # the held list: an FX key and the button under FX
    u.button(3)
    u.jog(-1000)
    for who, press, let_go, frame in (("an FX key", lambda: u.fx_key(PRESS), lambda: u.fx_key(RELEASE), 4),
                                      ("the button under FX", lambda: u.down(3), lambda: (u.up(3), u.update()), 3)):
        u.button(1)
        u.held_list.clear()
        press()
        u.wait(100)
        short = m.r8(flag["heldOpen"])
        u.wait(100)
        shown = u.held_list[:1]
        u.pad(order.index(CHANCE))
        m.call(u.fn["5arrowEaa"], 0, 0xFFFFFFFF)        # Down: the next row, and Up back
        u.update()
        down = fx()[0]
        m.call(u.fn["5arrowEaa"], 0, 1)
        u.update()
        at = [x for x in u.held_list if x[0] == "value"][-1]
        for other in (1, 5, 6, 7):
            u.button(other)
        delete_key()
        let_go()
        check(not short and shown == [("show", "Fx")] and down == order[order.index(CHANCE) + 1]
              and at == ("value", order.index(CHANCE)) and fx()[0] == CHANCE and u.held_list[-1] == ("hide",)
              and column() == frame and u.is_open(),
              f"(f) holding {who} opens CE's Fx list; a pad, Up and Down pick; letting go keeps it, the frame on "
              f"{'Value' if frame == 4 else 'FX'}",
              f"{shown}, {down}, {at}, {fx()}, {u.held_list[-2:]}, column {column()}")
    u.button(4)
    u.jog(50)
    check(fx() == (CHANCE, 50) and label(4) == "50" and rhythm() == 0, "(f) then the jog sets Chance 50", str(fx()))
    u.button(2)
    delete_key()
    check(fx() == (0, 0) and label(4) == "--", "(f) the Delete key takes the step's FX out, from any column", str(fx()))
    u.button(4)
    u.jog(5)
    u.pad(20)
    u.button(4)
    check(fx() == (0, 0), "(f) with None, Value has nothing to change", str(fx()))

    # a ready-made rhythm has none, and an FX makes it Custom
    u.button(0)
    u.pad(1)
    named = rhythm()
    u.fx_key(PRESS)
    u.pad(order.index(MACRO_A))                         # before the list is up
    u.fx_key(RELEASE)
    made = rhythm(), fx()[0], column()
    u.button(0)
    u.pad(1)
    check(named == 1 and made == (0, MACRO_A, 4) and rhythm() == 1 and fx() == (0, 0),
          "(f) an FX makes Rhythm read Custom, and a ready-made rhythm clears the FX", f"{named}, {made}, {rhythm()}, {fx()}")

    # what each FX leaves in the pattern: x rest tie x, with the step's own instrument on the tie and at gates
    # that end the note with q, with an OFF on the rest, and on the tie
    def put(levels, effects, instruments, gate, velocity=0) -> None:
        m.write(settings + RHYTHM_LENGTH, bytes([len(levels)]))
        m.write(settings + LEVEL, bytes(levels))
        m.write(settings + INSTRUMENT, bytes(0 if i is None else i + 1 for i in instruments))
        m.write(settings + FX_TYPE, bytes(e[0] if e else 0 for e in effects))
        m.write(settings + FX_VALUE, bytes(e[1] if e else 0 for e in effects))
        m.write(settings + 6, bytes([gate, velocity]))
        m.write(flag["rewritePending"], b"\x01")
        u.update()
    # the rest of the settings as they are now, for the model
    s = model.Settings(root=m.r8(settings), scale=m.r8(settings + 1))
    n = m.r8(settings + CHORD_COUNT)
    s.chords = []
    for i in range(n):
        d, kind, inv, steps, _, start = (m.r8(settings + CHORD_AT + CHORD_SIZE * i + b) for b in range(6))
        s.chords.append(model.Chord(d, next(x for x in model.TYPE_NAMES if model.stored_type(x) == kind), inv, steps,
                                    start=start + 1))
    s.octaves, s.order = m.r8(settings + 3), model.ORDERS[m.r8(settings + 4)]
    kept_time = m.r8(settings + 5)
    m.write(settings + 5, bytes([0]))
    put([100], [None], [None], 50)
    buf = plays()
    instr = r.get(buf, 0, 0)[1]
    blank = bytes(16 * 8)
    levels, instruments = [100, 0, model.TIE, 60], [None, None, 9, None]
    bad, cases = [], 0
    for gate in (50, 100, 25):
        for place in ((0, 1, 2, 3), (1,), (2,)):
            for t in model.FX_MAX:
                effects = [(t, model.FX_MAX[t]) if i in place else None for i in range(4)]
                put(levels, effects, instruments, gate)
                s.gate, s.rhythm, s.instruments, s.fx = gate, levels, instruments, effects
                w = expect(s, 16)
                before = bytes([0xFF, 0, 0, 0, 0, 0, 0xFF, 0xFF] * 16)
                wrong = matches(u, buf, 0, 0, 16, w, instr, before)
                cases += 1
                if wrong:
                    bad.append(f"FX {t} gate {gate} on {place}: {wrong[0]}")
    check(not bad, f"(f) every FX on notes, rests, ties and OFFs is in the pattern as the model has it ({cases} rhythms)",
          "; ".join(bad[:4]))
    del blank

    # Cancel takes it all out again
    put(levels, [(CHANCE, 50), (MACRO_A, 90), (PANNING, 10), None], instruments, 50)
    full = r.image(buf)
    u.button(6)
    empty = all(r.get(buf, 0, st)[:6] == (-1, r.get(buf, 0, st)[1], 0, 0, 0, 0) for st in range(16))
    check(r.image(buf) != full and empty, "(f) Cancel puts the steps back, FX and all", str([r.get(buf, 0, st) for st in range(4)]))
    u.open()
    check(view() == 0, "(f) Arp Fill opens on Level and Instrument")
    put([100], [None], [None], 50)
    m.write(settings + 5, bytes([kept_time]))
    to_page(KEY)


def test_fx_played(axf: Path) -> None:
    """The model's steps, which (f) above found in the pattern, played by CE's sequencer"""
    r = Rig(axf)
    m = r.m
    sent: list[tuple] = []
    for name in m.elf.symbols:
        if name.startswith(("_ZN11audioEngine10seqSynthFx", "_Z6sendCChhhb", "_ZN12playerEngine5seqFx")):
            kind = "synth" if "seqSynthFx" in name else "cc" if "sendCC" in name else "sample"
            m.stub_function(m.addr(name), lambda mm, k=kind: (sent.append((k, *[mm.arg(i) & 0xFF for i in range(5 if k == "synth" else 4)])), 0)[1])
    synth1, synth2, midi3 = 64, 65, MIDI1 + 2

    def play(s: model.Settings, fill_instrument: int) -> tuple[list, list]:
        r.clear(16)
        for st, w in model.fill(s, 16).items():
            r.put(st, note=NOTE_OFF if w.num == -4 else w.num, fx=w.fx or (0, 0),
                  instrument=fill_instrument if w.instrument is None else w.instrument,
                  fx2=(FX_GATE, w.q) if w.q is not None else (0, 0), volume=-1 if w.v is None else w.v,
                  micromove=-1 if w.m is None else w.m)
        sent.clear()
        log = r.take(15)
        return log, list(sent)

    base = dict(rhythm=[100, model.REST, model.REST, model.TIE], gate=100)
    for who, own, want in (("the fill's synth", None, 0), ("the step's own synth", synth2, 1),
                           ("the step's own MIDI channel", midi3, 3)):
        _, got = play(model.Settings(**base, fx=[None, None, (MACRO_A, 99), None], instruments=[None, None, own, None]), synth1)
        # seqSynthFx(engine, type, value, which FX column, part); sendCC(cc, value, channel, ...)
        hit = [g for g in got if (g[0] == "synth" and g[2:4] == (MACRO_A, 99) and g[5] == want) or (g[0] == "cc" and g[2:4] == (99, want))]
        print(f"  macro a on a rest, {who}: {sorted(set(got))}")
        check(len(hit) == len(got) == 4 and len(set(hit)) == 1, f"(f) a macro on a rest reaches {who}, once each time round", str(got[:6]))

    plain, _ = play(model.Settings(**base), synth1)
    ends = [(k, n) for _, k, n, _, _ in plain]
    bad = []
    for t in model.FX_MAX:
        for v in {model.FX_MIN.get(t, 0), model.FX_MAX[t]}:
            # on the rest where the note's OFF falls, and on the one after it
            log, _ = play(model.Settings(**base, fx=[None, (t, v), None, None]), synth1)
            got = [(k, n) for _, k, n, _, _ in log]
            if t == TEMPO:                              # STP stops CE's sequencer; another tempo moves the rest
                on = [e for e in got if e[0] == "on"]
                if len(on) > 2 and got[:6] != ends[:6]:
                    bad.append((t, v, got[:6]))
                continue
            if t == 17:                                 # Swing moves the steps, not their order
                got, want = got[:len(ends) - 4], ends[:len(ends) - 4]
            else:
                want = ends
            if got != want:
                bad.append((t, v, got[:8]))
    check(not bad, "(f) no FX on the rest where a note ends changes the order of its notes and OFFs", str(bad[:4]))


# ---- (n) the control's display list -------------------------------------------------------------
CONTROL_LIMIT = 8192                # kFragmentWords * 4


def test_display(axf: Path) -> None:
    probe = tl.Machine(axf) if hasattr(tl, "Machine") else None
    if probe is not None and "_ZN4mods7arpfill4openEv" not in probe.elf.symbols:
        return
    u = Ui(axf)
    r, m = u.r, u.m
    count = [0]

    def counted(name):
        short = name.split("API_")[1]

        def f(mm):
            if short.startswith("CMD_TEXT"):
                count[0] += 24 + 12 * len(mm.cstr(mm.arg(4), 128))
            else:
                count[0] += 4
            return 0
        return f
    for name, sy in m.elf.symbols.items():
        if name.startswith("_Z") and "API_" in name and sy.is_func:
            m.stub_function(sy.addr, counted(name))
    update = next(sy.addr for n, sy in m.elf.symbols.items() if "11cArpFillRow6updateEv" in n and sy.is_func)
    obj = m.alloc(256, 8)

    def drawn() -> int:
        count[0] = 0
        m.call(update, obj, max_insns=50_000_000)
        return count[0]

    r.clear(16)
    u.s.set_track(0)
    u.open()
    names = {n: next(sy.addr for s, sy in m.elf.symbols.items()
                     if s.startswith(f"_ZN4mods7arpfill12_GLOBAL__N_1{len(n)}{n}E")) for n in ("page", "column")}

    def to_page(p: int) -> None:
        while m.r8(names["page"]) != p:
            u.button(5)

    def select(c: int) -> None:
        if m.r8(names["column"]) != c:
            u.button(c)
    f = next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard14getNoteFromPad"))
    board = m.addr("mtPadBoard")
    m.call(next(sy.addr for n, sy in m.elf.symbols.items() if n.startswith("_ZN11cMtPadBoard11setPadNotes")), board, 0, 11, 24)
    pads = [m.call(f, board, p, 0) & 0xFF for p in range(48)]
    to_page(CHORDS)
    for _ in range(7):
        u.button(3)                             # Add Chord: 8 chords
    to_page(EDIT)
    for i in range(8):
        select(0)
        u.pad(i)                                # chord i
        select(4)
        for n in (49, 51, 54):                  # C4 E4 G4 and three sharps: 6 notes
            u.pad(pads.index(n))
    to_page(ORDER)
    for i in range(8):
        select(0)
        u.pad(1 + i)
        select(1)
        u.pad(3)                                # an Order of its own
        select(2)
        u.pad(2)                                # and a Start
    chords = drawn()
    to_page(RHYTHM)
    select(1)
    u.pad(31)                                   # Length 32
    for i in range(32):
        select(2)
        u.pad(i)
        select(4)
        u.jog(1000)                             # M16: three characters
    u.fx_key(PRESS)
    u.fx_key(RELEASE)
    for i in range(32):
        select(2)
        u.pad(i)
        select(3)
        u.pad(1 + i)
    steps = drawn()
    worst = max(chords, steps)
    print(f"  Arp Fill's control: the chord pages {chords} B, Rhythm with step FX {steps} B (upper bounds)")
    check(worst < CONTROL_LIMIT, f"(n) the control's list is under one control's limit: {worst} of {CONTROL_LIMIT} B")

    u.button(6)


def main() -> int:
    for a in sys.argv[1:]:
        test_micromove_off(Path(a))
        test_fx_ranges(Path(a))
        test_fx_played(Path(a))
        test_ui(Path(a))
        test_library(Path(a))
        test_buttons(Path(a))
        test_display(Path(a))
    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
