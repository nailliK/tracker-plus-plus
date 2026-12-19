# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""PNEM QoL checks on a full Tracker+ build, with CE's .psyn engines on the fake card. The second build
is the same source with MT_NO_MODS, as plain CE.

1. Config: Config -> Mods -> PNEM QoL holds the switch (the mod's default byte) and the six items;
   Project Settings -> PNEM QoL -> Transpose is the project's setting. Where the mod's memory is: the
   mute state in DTCM, the fade in ITCM.
2. Sound, through CE's own synth host (sound_rig.py); the closed engines stay a black box, only what
   leaves the firmware is checked:
   a. nothing muted: the mods build sounds as plain CE, sample for sample, with the sends on;
   b. a mute mid-note fades over one block (no step bigger than the note's own) and then the output
      is silent, exactly;
   c. a synth muted before its note never sounds, its delay and reverb sends included (CE skips a
      silent part; the mute takes effect then, so nothing leaks in the note's first block);
   d. the unmute fades in, without a step bigger than the note's own;
   e. another synth playing beside a muted one sounds as it does alone in plain CE, sample for sample;
   f. the rules: no malloc in the audio blocks, interrupts turned back on, the heap held.
3. Global Mixer's synth buttons (fMasterParams.cpp's handlers, called as the buttons call them):
   release mutes and unmutes, Shift solos and unsolos, a gain change while held doesn't toggle, the
   item Off or another page leaves them alone; the labels and grays the drawing asks for; the headers
   from CE's own getSynthName.
4. Pattern screen (fPatternEdit.cpp's handlers): Shift + the buttons under the screen mute (and Rec
   arms) the tracks on screen with Align mute keys on, CE's tracks with it off, in both views and with
   Max tracks 4 and 12; the labels say which; Track wrap; Navigate within track; 8 track view's tap,
   and no switch on Shift + Pattern; Delete on a synth note.

What only the unit shows: clicks, the CPU (Profiler with all 8 voices), the feel of the keys, and the
screen itself (the rig stubs the display).

Usage: python tools/emu/test_pnemqol.py build/emu/TrackerPlus_MT_full.axf build/emu/TrackerPlus_ref_full.axf
       [--only SECTION]
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import MAX_TRACKS_MODE, MT_VALUES, Machine  # noqa: E402
from sound_rig import BLOCK, PlayRig, SoundRig, peak  # noqa: E402
from test_step0 import FakeSd, menu_item_named  # noqa: E402
import test_tracklen as tracklen  # noqa: E402
from test_tracklen import TP_ACTUAL_TRACK, Rig as SeqRig, Screen  # noqa: E402

PNEMQOL_ID = 17                         # Mod::pnemqol
ITEMS = ("Synth Mute", "Align mute keys", "Track wrap", "Navigate within track", "8 track view",
         "Delete note: full row")
SYNTH_MUTE, ALIGN, WRAP, NAVIGATE, EIGHT, DELETE_ROW = range(6)
ACD, PERC = 1, 6
LATENCY = 2                             # a change before block b first shows at b + 2 (test_synthfx.py)
BUTTON_PRESS, BUTTON_RELEASE = 1, 0
SHIFT = 29                              # interfaceButtonShift
TRACK_MUTE = MT_VALUES + 28             # strMtValues::trackMute (test_visualizer.py)
TP_FIRST_VISIBLE = TP_ACTUAL_TRACK + 8
TP_SELECTED_PARAM = TP_ACTUAL_TRACK + 17
SPAN = MAX_TRACKS_MODE + 1         # strMtValues up to Max tracks: both mute arrays are before it
DTCM = (0x20000000, 0x20080000)
ITCM = (0x00000000, 0x00080000)

failures: list[str] = []
checks = 0


def check(ok: bool, what: str, detail: str = "") -> None:
    global checks
    checks += 1
    print(("ok   " if ok else "FAIL ") + what + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(what)


def first(m: Machine, prefix: str) -> int:
    hits = [n for n in m.elf.symbols if n.startswith(prefix) and not n.endswith("_veneer")]
    assert hits, prefix
    return m.elf.symbols[hits[0]].addr


# ---- 1. Config and memory ------------------------------------------------------------------------

def config(mt: Path) -> None:
    m = Machine(mt)
    m.call(m.addr("_GLOBAL__sub_I_menuBase"))
    item = menu_item_named(m, "menuModsPnemqol", "PNEM QoL")
    check(m.r32(m.r32(item + 16)) == m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID,
          "Config -> Mods -> PNEM QoL -> PNEM QoL is the mod's default byte (the unit's switch)")
    items = m.addr("_ZN4mods7pnemqol5itemsE")
    for i, name in enumerate(ITEMS[1:], 1):
        it = menu_item_named(m, "menuModsPnemqol", name)
        check(m.r32(m.r32(it + 16)) == items + i, f"Config -> Mods -> PNEM QoL -> {name} is item {i}")
    it = menu_item_named(m, "menuModsPnemqol", ITEMS[0])
    check(m.r32(m.r32(it + 16)) == items, "Config -> Mods -> PNEM QoL -> Synth Mute is item 0")
    it = menu_item_named(m, "menuProjectPnemqol", "Transpose")
    check(m.r32(m.r32(it + 16)) == m.addr("_ZN4mods7pnemqol8settingsE"),
          "Project Settings -> PNEM QoL -> Transpose is the project's setting")

    state = m.sym("_ZN4mods7pnemqol4mute5stateE")
    check(DTCM[0] <= state.addr < DTCM[1] and state.size == 60,
          "the mute state is in DTCM, 60 bytes (12 synth parts)", f"{state.addr:#x} {state.size}")
    ramp = first(m, "_ZN4mods7pnemqol4mute4ramp")
    check(ITCM[0] <= ramp < ITCM[1], "the fade is in ITCM", f"{ramp:#x}")


# ---- 2. Sound ------------------------------------------------------------------------------------

def mute(r: SoundRig, part: int, on: bool) -> None:
    """What the Global Mixer's button sets (main loop): the part's flag."""
    r.m.write(r.m.addr("_ZN4mods7pnemqol4mute5stateE") + part, bytes([1 if on else 0]))


def rig(axf: Path, sends: float) -> SoundRig:
    r = SoundRig(axf)
    r.malloc_calls = 0
    for name in ("malloc", "_malloc_r", "calloc", "_calloc_r", "realloc", "_realloc_r"):
        if name in r.syms and r.syms[name].addr:
            r.watch(r.syms[name].addr, lambda mm, rr=r: setattr(rr, "malloc_calls", rr.malloc_calls + 1))
    for part in range(3):
        r.reverb_send(part, sends)
        r.delay_send(part, sends)
    return r


def jump(x: list[int]) -> int:
    return max((abs(x[i + 1] - x[i]) for i in range(len(x) - 1)), default=0)


def blk(x: list[int], b: int, n: int = 1) -> list[int]:
    return x[b * BLOCK:(b + n) * BLOCK]


def sound(mt: Path, ref: Path) -> None:
    for engine, name in ((ACD, "ACD"), (PERC, "PERC")):
        note = 48 if engine == PERC else 60

        # a. nothing muted
        out = []
        for axf in (ref, mt):
            r = rig(axf, 0.4)
            r.set_instrument(0, engine)
            r.note(0, note, True)
            out.append(r.blocks(30))
        check(out[0] == out[1] and peak(out[0][0]) > 100,
              f"{name}: nothing muted, sends on: as plain CE, sample for sample")

        # b. a mute mid-note, sends off so nothing lingers in the master's effects
        r = rig(mt, 0.0)
        r.set_instrument(0, engine)
        r.note(0, note, True)
        steady = r.blocks(10)
        heap0 = r.heap_brk
        r.malloc_calls = 0
        mute(r, 0, True)
        after = r.blocks(12)
        fade = blk(after[0], LATENCY - 1, 3) + blk(after[1], LATENCY - 1, 3)
        check(jump(blk(after[0], LATENCY - 1, 3)) <= jump(steady[0]) and
              jump(blk(after[1], LATENCY - 1, 3)) <= jump(steady[1]),
              f"{name}: the mute fades, no step bigger than the note's own",
              f"{jump(blk(after[0], LATENCY - 1, 3))} vs {jump(steady[0])}")
        check(peak(fade) > 0 and peak(blk(after[0], LATENCY + 2, 8)) == 0 and peak(blk(after[1], LATENCY + 2, 8)) == 0,
              f"{name}: then silent, exactly, both sides")
        check(r.malloc_calls == 0 and r.heap_brk == heap0 and r.interrupts["disable"] == r.interrupts["enable"]
              and not r.failures, f"{name}: no malloc in the blocks, the heap held, interrupts back on")

        # d. the unmute
        mute(r, 0, False)
        back = r.blocks(10)
        check(peak(blk(back[0], LATENCY + 1, 5)) > 100, f"{name}: unmuted, it sounds again")
        check(jump(blk(back[0], 0, LATENCY + 2)) <= jump(steady[0]) and
              jump(blk(back[1], 0, LATENCY + 2)) <= jump(steady[1]),
              f"{name}: the unmute fades in, no step bigger than the note's own")

        # c. muted before the note, with the sends on
        r = rig(mt, 0.5)
        r.set_instrument(0, engine)
        mute(r, 0, True)
        r.blocks(2)
        r.note(0, note, True)
        silent = r.blocks(40)
        check(peak(silent[0]) == 0 and peak(silent[1]) == 0,
              f"{name}: muted before its note, sends on: never heard, delay and reverb included")
        mute(r, 0, False)
        check(peak(r.blocks(6)[0]) > 100, f"{name}: unmuted, the held note sounds")

    # e. another synth beside a muted one
    out = []
    for axf, muted in ((ref, False), (mt, True)):
        r = rig(axf, 0.4)
        r.set_instrument(0, ACD)
        r.set_instrument(1, PERC)
        if muted:
            mute(r, 0, True)
        # Two blocks first, in both builds: on the unit the mute is pressed while blocks run, and the
        # silent part's skip in them takes it at once. Pressed in the very block a note starts, the
        # part would fade out over that one block instead (2.9 ms).
        r.blocks(2)
        if muted:
            r.note(0, 60, True)
        r.note(1, 48, True)
        out.append(r.blocks(30))
    check(out[0] == out[1] and peak(out[0][0]) > 100,
          "PERC beside a muted ACD sounds as PERC alone in plain CE, sample for sample")


# ---- 3. Global Mixer ----------------------------------------------------------------------------

class Mixer:
    """fMasterParams.cpp's synth buttons on the third page, the screen's drawing stubbed."""

    def __init__(self, axf: Path):
        self.r = r = PlayRig(axf)       # the file manager knows the Synth, as on the unit
        m = self.m = r.m
        self.mp = m.addr("masterParams")
        self.state = m.addr("_ZN4mods7pnemqol4mute5stateE")
        self.solo = m.addr("_ZN4mods7pnemqol9synthSoloE")
        self.items = m.addr("_ZN4mods7pnemqol5itemsE")
        self.defaults = m.addr("_ZN4mods8defaultsE")
        self.held: set[int] = set()
        self.redraws = 0
        m.stub_function(m.addr("_ZN7Buttons15isButtonPressedEi"), lambda mm: 1 if mm.arg(1) in self.held else 0)
        m.stub_function(m.addr("_ZN13cMasterParams26showMixerDelayReverbScreenEv"), self._redraw)
        for name in ("_ZN13cMasterParams13showSynthGainEi",):
            m.stub_function(m.addr(name), lambda mm: 0)
        m.stub_function(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), lambda mm: None)
        self.buttons = [m.addr(f"_ZL17functSelectSynth{n}h") for n in (1, 2, 3)]
        self.encoder = None
        self._find_fields()

    def _redraw(self, m: Machine) -> None:
        self.redraws += 1

    def _find_fields(self) -> None:
        """displayType and isSolo, by what CE's own functions change."""
        m = self.m
        size = m.sym("masterParams").size
        for name in m.elf.symbols:      # the page's buttons and the keyboard: not this rig's
            if name.startswith(("_ZN14InputProcessor", "_ZN17mtKeyboardManager")) and m.elf.symbols[name].is_func:
                m.stub_function(m.addr(name), lambda mm: 0)
        # the third page (switchToMixerDelayReverb) sets displayType to mixerDelayReverb, 2
        before = bytes(m.read(self.mp, size))
        m.call(m.addr("_ZN13cMasterParams24switchToMixerDelayReverbEv"), self.mp, max_insns=20_000_000)
        after = bytes(m.read(self.mp, size))
        moved = [i for i in range(size) if before[i] != after[i] and after[i] == 2]
        check(len(moved) == 1, "the rig finds displayType", str(moved))
        self.display_type = self.mp + moved[0]
        # Shift on the third page sets isSolo (functSoloMuteDelayReverb)
        shift = m.addr("_ZL24functSoloMuteDelayReverbh")
        before = bytes(m.read(self.mp, size))
        m.call(shift, BUTTON_PRESS)
        after = bytes(m.read(self.mp, size))
        moved = [i for i in range(size) if before[i] != after[i] and after[i] == 1]
        check(len(moved) == 1, "the rig finds isSolo", str(moved))
        self.is_solo = self.mp + moved[0]
        m.call(shift, BUTTON_RELEASE)
        self.redraws = 0

    def page(self, third: bool) -> None:
        self.m.write(self.display_type, bytes([2 if third else 0]))

    def on(self, switch: bool, synth_mute: bool = True) -> None:
        self.m.write(self.defaults + PNEMQOL_ID, bytes([1 if switch else 0]))
        self.m.write(self.items + SYNTH_MUTE, bytes([1 if synth_mute else 0]))

    def muted(self) -> tuple[int, int, int]:
        return tuple(self.m.read(self.state, 3))

    def soloed(self) -> int:
        return struct.unpack("<b", self.m.read(self.solo, 1))[0]

    def tap(self, part: int, shift: bool = False, turn: bool = False) -> None:
        m = self.m
        if shift:
            self.held.add(SHIFT)
            m.write(self.is_solo, b"\x01")
        m.call(self.buttons[part], BUTTON_PRESS)
        if turn:
            m.call(m.addr("_ZN13cMasterParams15changeSynthGainEis"), self.mp, part, 1)
        m.call(self.buttons[part], BUTTON_RELEASE)
        if shift:
            self.held.discard(SHIFT)
            m.write(self.is_solo, b"\x00")

    def label(self, part: int, solo: bool) -> str | None:
        a = self.m.call(self.m.addr("_ZN4mods7pnemqol10synthLabelEib"), part, 1 if solo else 0)
        return self.m.cstr(a) if a else None

    def grey(self, part: int) -> bool:
        return self.m.call(self.m.addr("_ZN4mods7pnemqol9synthGreyEi"), part) & 0xFF != 0

    def header(self, part: int) -> str | None:
        out = self.m.alloc(10, 4)
        ok = self.m.call(self.m.addr("_ZN4mods7pnemqol15synthHeaderTextEiPcj"), part, out, 10,
                         max_insns=50_000_000) & 0xFF
        return self.m.cstr(out) if ok else None


def mixer(mt: Path) -> None:
    x = Mixer(mt)
    x.on(True)
    x.tap(1)
    check(x.muted() == (0, 1, 0) and x.redraws == 1, "Synth 2's button: muted, the page redrawn", str(x.muted()))
    check(x.label(1, False) == "Unmute" and x.label(0, False) == "Mute", "labels: Unmute under it, Mute under Synth 1")
    check(x.grey(1) and not x.grey(0), "Synth 2 grays, Synth 1 doesn't")
    x.tap(1)
    check(x.muted() == (0, 0, 0), "again: unmuted")
    x.tap(0, shift=True)
    check(x.muted() == (0, 1, 1) and x.soloed() == 0, "Shift + Synth 1: soloed, the others muted")
    check(x.label(0, True) == "Unsolo" and x.label(2, True) == "Solo", "with Shift: Unsolo under Synth 1, Solo under 3")
    x.tap(0, shift=True)
    check(x.muted() == (0, 0, 0) and x.soloed() == -1, "Shift + Synth 1 again: unsoloed")
    x.tap(2, turn=True)
    check(x.muted() == (0, 0, 0), "the gain turned while held: the release mutes nothing")
    x.tap(2)
    check(x.muted() == (0, 0, 1), "the next release mutes as usual")
    x.tap(2)

    x.on(True, synth_mute=False)
    redraws = x.redraws
    x.tap(0)
    check(x.muted() == (0, 0, 0) and x.redraws == redraws, "Synth Mute Off: the button mutes nothing (CE)")
    check(x.label(0, False) is None and not x.grey(0) and x.header(0) is None,
          "Synth Mute Off: CE's label, color and header")
    x.on(False)
    x.tap(0)
    check(x.muted() == (0, 0, 0), "the switch Off: the button mutes nothing (CE)")

    x.on(True)
    x.page(False)
    x.tap(0)
    check(x.muted() == (0, 0, 0), "another page (masterValues): no mute")
    x.page(True)

    x.r.set_instrument(0, ACD)
    x.r.set_instrument(1, ACD)
    x.r.set_voices(2, 0)                # no voices: CE's getSynthName says "(Off)"
    heads = [x.header(p) for p in range(3)]
    check(heads == ["ACD 1", "ACD 2", "Off"], "headers: the model, numbered when shared, Off", str(heads))
    check(x.grey(2) and not x.grey(0), "an empty synth grays")
    x.r.set_instrument(1, PERC)
    heads = [x.header(p) for p in range(3)]
    check(heads == ["ACD", "PERC", "Off"], "headers: own models without numbers", str(heads))

    mute_reset = x.m.addr("_ZN4mods7pnemqol5resetEv")
    x.tap(1)
    x.m.call(mute_reset)
    check(x.muted() == (0, 0, 0) and x.soloed() == -1, "a project loaded (reset): every synth plays")


# ---- 4. Pattern screen --------------------------------------------------------------------------

class Pattern:
    """cPatternEditor's handlers on the tracklen rig's Screen."""

    def __init__(self, axf: Path):
        self.r = SeqRig(axf)
        # Screen checks strTrackerPattern's size against Track Length's layout. The plain CE build
        # has no pastLengthRows[16] (trackerControl.h, MT_HAS_TRACKLEN), its last 32 B, and this rig
        # uses nothing past them, so that build is checked against its own size.
        has_tracklen = any(n.startswith("_ZN4mods8tracklen") for n in self.r.m.elf.symbols)
        saved = tracklen.TP_SIZE
        tracklen.TP_SIZE = saved if has_tracklen else saved - 16 * 2
        try:
            self.s = s = Screen(self.r)
        finally:
            tracklen.TP_SIZE = saved
        m = self.m = self.r.m
        self.has_mod = "_ZN4mods7pnemqol5itemsE" in m.elf.symbols
        if self.has_mod:
            m.call(m.addr("_GLOBAL__sub_I__ZN4mods4initEP10FileSystem"))
            m.call(m.addr("_ZN4mods4initEP10FileSystem"), FakeSd(m).obj)
            self.items = m.addr("_ZN4mods7pnemqol5itemsE")
        self.values = m.addr("mtProject") + MT_VALUES
        for name in ("_ZN14cPatternEditor19setProjectSaveFlagsEv", "_ZN8cDisplay18synchronizeRefreshEv",
                     "_ZN14cPatternEditor17showDefaultScreenEv", "_ZN14cPatternEditor14refreshPatternEv",
                     "_ZN14cPatternEditor11showFxInfoEv", "_ZN14cPatternEditor15lightUpPadBoardEv",
                     "_ZN14cPatternEditor20showActualParamOnBarEb"):
            # GCC can split a function and call its second half directly (".part.0"): stub that too. Arp
            # Fill's guard in lightUpPadBoard does it, and this rig's padsBacklight has no Leds
            for symbol in (name, name + ".part.0"):
                if symbol in m.elf.symbols:
                    m.stub_function(m.addr(symbol), lambda mm: 0)
        m.stub_function(first(m, "_ZN11audioEngine9muteTrack"), lambda mm: 0)
        self.mute_fn = m.addr("_ZL14functMuteTrackhh")
        self.editor = s.editor
        self._find_view_mode()

    def _find_view_mode(self) -> None:
        m = self.m
        size = m.sym("patternEditor").size
        before = bytes(m.read(self.editor, size))
        m.call(m.addr("_ZN14cPatternEditor18setPatternViewModeEh"), self.editor, 3)
        after = bytes(m.read(self.editor, size))
        mode = [i for i in range(size) if before[i] != after[i] and after[i] == 4]
        changed = [i for i in range(size) if before[i] != after[i] and after[i] == 1]
        check(len(mode) == 1 and len(changed) == 1, "the rig finds patternViewMode and patternViewChanged",
              f"{mode} {changed}")
        self.view = self.editor + mode[0]
        self.view_changed = self.editor + changed[0]
        self.set_view(0)
        m.write(self.view_changed, b"\x00")

    def on(self, switch: bool, *items: int) -> None:
        if not self.has_mod:
            return
        self.m.write(self.m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID, bytes([1 if switch else 0]))
        self.m.write(self.items, bytes(1 if i in items else 0 for i in range(6)))

    def set_view(self, mode: int) -> None:
        self.m.write(self.view, bytes([mode]))

    def max_tracks(self, n: int) -> None:
        self.m.write(self.values + MAX_TRACKS_MODE, bytes([n // 4 - 1]))

    def place(self, track: int, first_visible: int) -> None:
        self.s.set_track(track)
        self.m.write(self.s.tp + TP_FIRST_VISIBLE, bytes([first_visible]))

    def mutes(self) -> bytes:
        """trackMute 0-7, then midiTrackMute 0-7 once found"""
        return bytes(self.m.read(self.values + TRACK_MUTE, 8))

    def press_mute(self, button: int) -> None:
        self.s.held = {SHIFT}
        self.m.call(self.mute_fn, button, BUTTON_PRESS)
        self.s.held = set()


def mute_targets(p: Pattern, midi_at: int | None) -> list[int]:
    """Which track each button 0-7 mutes now: its press, read back, then undone."""
    out = []
    values = p.values
    span = SPAN
    for b in range(8):
        before = bytes(p.m.read(values, span))
        p.press_mute(b)
        after = bytes(p.m.read(values, span))
        moved = [i for i in range(span) if before[i] != after[i]]
        if not moved:
            out.append(-1)
            continue
        at = moved[0]
        track = at - 28 if 28 <= at < 36 else (8 + at - midi_at if midi_at is not None and midi_at <= at < midi_at + 8
                                                 else 100 + at)
        out.append(track)
        p.m.write(values, before)
    return out


def find_midi_mutes(p: Pattern) -> int:
    """midiTrackMute's place in strMtValues, from CE's own handler with the cursor on track 9."""
    p.on(False)
    p.place(8, 8)
    span = SPAN
    before = bytes(p.m.read(p.values, span))
    p.press_mute(0)
    after = bytes(p.m.read(p.values, span))
    moved = [i for i in range(span) if before[i] != after[i]]
    p.m.write(p.values, before)
    check(len(moved) == 1, "the rig finds midiTrackMute", str(moved))
    return moved[0] if moved else 0


def pattern(mt: Path, ref: Path) -> None:
    # Off is CE: the same buttons mute the same tracks as in the plain CE build
    got = {}
    for axf in (ref, mt):
        p = Pattern(axf)
        midi_at = find_midi_mutes(p)
        p.on(False)
        rows = []
        for max_tracks in (16, 12, 4):
            p.max_tracks(max_tracks)
            for track, first_visible in ((0, 0), (6, 6), (9, 8), (13, 12)):
                p.place(track, first_visible)
                rows.append(mute_targets(p, midi_at))
        got[axf] = rows
    check(got[ref] == got[mt], "Align mute keys Off: every button mutes CE's track", str(got[mt][:3]))

    p = Pattern(mt)
    midi_at = find_midi_mutes(p)
    p.on(True, ALIGN)
    p.max_tracks(16)
    cases = (
        (0, 0, 0, list(range(8))),                      # 4 tracks on screen from 1: 1-8
        (8, 6, 0, [2, 3, 4, 5, 6, 7, 8, 9]),            # 7-10 on screen: 3-10, MIDI 9 and 10 on 7 and 8
        (14, 12, 0, list(range(8, 16))),                # 13-16: 9-16
        (9, 8, 3, list(range(8, 16))),                  # 8 view, 9-16
        (6, 5, 3, list(range(5, 13))),                  # 8 view, 6-13
    )
    for track, first_visible, view, want in cases:
        p.set_view(view)
        p.place(track, first_visible)
        got_t = mute_targets(p, midi_at)
        check(got_t == want, f"Align on: {'8' if view else '4'} tracks from {first_visible + 1}: buttons mute "
                             f"{[t + 1 for t in want]}", str(got_t))
    p.set_view(0)
    p.max_tracks(4)
    p.place(0, 0)
    got_t = mute_targets(p, midi_at)
    check(got_t == [0, 1, 2, 3, -1, -1, -1, -1], "Align on, Max tracks 4: buttons 5-8 mute nothing", str(got_t))
    p.max_tracks(12)
    p.set_view(3)
    p.place(11, 4)
    got_t = mute_targets(p, midi_at)
    check(got_t == list(range(4, 12)), "Align on, Max tracks 12, 8 view from 5: tracks 5-12", str(got_t))

    # the labels: drawn for the tracks the buttons mute
    m = p.m
    p.max_tracks(16)
    p.set_view(0)
    p.place(8, 6)
    m.write(p.values + midi_at + 1, b"\x01")           # track 10 muted
    p.s.text2.clear()
    m.call(m.addr("_ZN14cPatternEditor15showMuteButtonsEhb"), p.editor, 1, 1)
    texts = [t for _, t in p.s.text2][-8:]
    check(texts == ["Mute"] * 7 + ["Unmute"], "the labels: Unmute under the last button (track 10, muted)",
          str(texts))
    m.write(p.values + midi_at + 1, b"\x00")

    # the labels follow a scroll with Shift held
    p.s.held = {SHIFT}
    p.place(9, 6)
    p.s.text2.clear()
    m.call(m.addr("_ZN14cPatternEditor9nextTrackEv"), p.editor)
    p.s.held = set()
    first_visible = m.r8(p.s.tp + TP_FIRST_VISIBLE)
    check(first_visible == 7 and len(p.s.text2) >= 8, "Shift + Right scrolls: the labels are drawn again",
          f"first {first_visible}, {len(p.s.text2)} texts")
    m.call(m.addr("_ZN4mods7pnemqol17softkeyLabelsGoneEv"))

    # Track wrap
    nxt, prv = m.addr("_ZN14cPatternEditor9nextTrackEv"), m.addr("_ZN14cPatternEditor13previousTrackEv")
    p.set_view(0)
    for items, want_r, want_l, what in (((WRAP,), 0, 15, "On"), ((), 15, 0, "Off")):
        p.on(True, *items)
        p.place(15, 12)
        m.call(nxt, p.editor)
        right = m.r8(p.s.tp + TP_ACTUAL_TRACK)
        p.place(0, 0)
        m.call(prv, p.editor)
        left = m.r8(p.s.tp + TP_ACTUAL_TRACK)
        check(right == want_r and left == want_l, f"Track wrap {what}: Right on 16 goes to {want_r + 1}, Left on 1 "
                                                  f"to {want_l + 1}", f"{right} {left}")
    p.on(True, WRAP)
    p.max_tracks(12)
    p.place(11, 8)
    m.call(nxt, p.editor)
    check(m.r8(p.s.tp + TP_ACTUAL_TRACK) == 0 and m.r8(p.s.tp + TP_FIRST_VISIBLE) == 0,
          "Max tracks 12: Right on 12 goes to 1, the screen with it")
    p.s.held = {SHIFT}
    p.place(11, 8)
    m.call(nxt, p.editor)
    p.s.held = set()
    check(m.r8(p.s.tp + TP_ACTUAL_TRACK) == 11, "Shift + Right on the last track: CE's selection, no wrap")
    p.max_tracks(16)

    # Navigate within track (the mod's own entry, as changeActualStep calls it)
    nav = m.addr("_ZN4mods7pnemqol11navigateNowEb")
    p.on(True, NAVIGATE)
    p.place(2, 0)
    m.write(p.s.tp + TP_SELECTED_PARAM, b"\x00")
    seen = []
    for _ in range(5):
        m.call(nav, 1)
        seen.append((m.r8(p.s.tp + TP_ACTUAL_TRACK), m.r8(p.s.tp + TP_SELECTED_PARAM)))
    check(seen == [(2, 1), (2, 2), (2, 3), (3, 0), (3, 1)],
          "Right: Instr, FX1, FX2, then the next track's Note", str(seen))
    m.call(nav, 0)
    m.call(nav, 0)
    check((m.r8(p.s.tp + TP_ACTUAL_TRACK), m.r8(p.s.tp + TP_SELECTED_PARAM)) == (2, 3),
          "Left from Instr: Note, then the previous track's FX2")
    p.set_view(3)
    p.place(2, 0)
    m.call(nav, 0)                      # from FX2, off this view: Instr, then Note
    m.call(nav, 0)
    check((m.r8(p.s.tp + TP_ACTUAL_TRACK), m.r8(p.s.tp + TP_SELECTED_PARAM)) == (2, 0),
          "8 view (Note, Instr): Left from FX2, a column off screen, goes to Instr, then Note")
    seen = []
    for _ in range(3):
        m.call(nav, 1)
        seen.append((m.r8(p.s.tp + TP_ACTUAL_TRACK), m.r8(p.s.tp + TP_SELECTED_PARAM)))
    check(seen == [(2, 1), (3, 0), (3, 1)], "8 view (Note, Instr): Right walks those two only", str(seen))
    p.on(True)
    check(m.call(nav, 1) & 0xFF == 0, "Navigate within track Off: CE's move")
    p.on(True, NAVIGATE)
    p.s.held = {SHIFT}
    check(m.call(nav, 1) & 0xFF == 0, "Shift + arrow: CE's selection")
    p.s.held = set()

    # 8 track view: a tap on Pattern
    pat = m.addr("_ZL12functPatternh")
    stub_seq = [n for n in m.elf.symbols if n.startswith("_ZN9Sequencer24sequencialSwitch_GetNext")]
    for n in stub_seq:
        m.stub_function(m.addr(n), lambda mm: 0)
    m.stub_function(m.addr("_ZN14cPatternEditor12cancelPopupsEv"), lambda mm: 0)

    def tap(shift: bool = False) -> int:
        p.s.held = {SHIFT} if shift else set()
        m.call(pat, BUTTON_PRESS)
        p.s.held = set()
        m.call(pat, BUTTON_RELEASE)
        return m.r8(p.view)

    p.on(True, EIGHT)
    p.set_view(0)
    tap()                                   # CE's first release only arms the next
    p.set_view(0)
    check(tap() == 3, "8 track view: a tap on Pattern in the 4-track view: 8 tracks (Note, Instr)")
    check(tap() == 0, "a tap in the 8-track view: 4 tracks (CE)")
    check(tap(shift=True) == 0, "Shift + Pattern (the Visualizer's): no switch")
    p.on(True)
    check(tap() == 0, "8 track view Off: CE's tap keeps 4 tracks")


# ---- 5. Transpose, through CE's jog (Sequencer::changeSelectionNote) -----------------------------

PAD_SCALE, PAD_ROOT = 5, 7              # strMtValues::padBoardScale, padBoardRootNote
MAJOR = 2                               # scaleNames: "Major"


def transpose(mt: Path, ref: Path) -> None:
    def run(axf: Path, in_scale: bool, scale: int, notes: list[int], value: int, octave: bool = False) -> list[int]:
        r = SeqRig(axf)
        m = r.m
        for name in ("_ZN12cFileManager24storePatternUndoRevisionEv", "_ZN12cFileManager29setActualPatternStructChangedEv",
                     "_ZN9Sequencer13playSelectionEb"):
            m.stub_function(m.addr(name), lambda mm: 0)
        values = m.addr("mtProject") + MT_VALUES
        m.write(values + PAD_SCALE, bytes([scale]))
        m.write(values + PAD_ROOT, bytes([24]))       # C
        if "_ZN4mods7pnemqol5itemsE" in m.elf.symbols:
            m.write(m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID, b"\x01")
            m.write(m.addr("_ZN4mods7pnemqol8settingsE"), bytes([1 if in_scale else 0]))
        r.clear(16)
        for index in range(2):          # whichever buffer is the sequencer's current one
            for t, n in enumerate(notes):
                r.put(index, t, 0, note=n)
        m.call(m.addr("_ZN9Sequencer12setSelectionEhhhh"), r.seq, 0, 0, 0, len(notes) - 1)
        m.call(m.addr("_ZN9Sequencer19changeSelectionNoteEsb"), r.seq, value & 0xFFFFFFFF, 1 if octave else 0)  # int16_t: the caller sign-extends
        got = [[r.get(index, t, 0)[0] for t in range(len(notes))] for index in range(2)]
        return got[0] if got[0] != notes else got[1]

    check(run(mt, True, MAJOR, [60], 1) == [62], "In scale, C major: C up one: D")
    check(run(mt, True, MAJOR, [64], 1) == [65], "E up one: F")
    check(run(mt, True, MAJOR, [60, 64, 67], 1) == [62, 65, 69], "the chord C E G up one: D F A")
    check(run(mt, True, MAJOR, [60, 64, 67], -1) == [59, 62, 65], "down one: B D F")
    check(run(mt, True, MAJOR, [61], 1) == [62], "C# (outside the scale) up: D")
    check(run(mt, True, MAJOR, [60], 1, octave=True) == [72], "an octave stays an octave")
    for notes, value, octave in (([60], 1, False), ([60, 64, 67], 1, False), ([61], -1, False), ([60], 1, True)):
        want = run(ref, False, MAJOR, notes, value, octave)
        check(run(mt, False, MAJOR, notes, value, octave) == want, f"Chromatic: {notes} {value:+d}: as CE ({want})")
    check(run(mt, True, 0, [60, 64], 1) == run(ref, False, 0, [60, 64], 1),
          "In scale with the Chromatic scale: as CE, semitones")


SECTIONS = {"config": config, "sound": sound, "mixer": mixer, "pattern": pattern, "transpose": transpose}


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("mods", type=Path)
    a.add_argument("ref", type=Path)
    a.add_argument("--only", choices=sorted(SECTIONS))
    args = a.parse_args()
    for name, fn in SECTIONS.items():
        if args.only and name != args.only:
            continue
        print(f"-- {name}")
        if fn in (config, mixer):
            fn(args.mods)
        else:
            fn(args.mods, args.ref)
    # the tracklen rig's own checks (Screen's layout, for one) count apart, in test_tracklen.failures
    if tracklen.failures:
        failures.append(f"{tracklen.failures} of the tracklen rig's own checks (FAIL lines above)")
    print(f"{checks} checks, {len(failures)} failures")
    for f in failures:
        print("  FAIL " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
