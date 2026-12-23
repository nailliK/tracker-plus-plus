# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Visualizer checks on a full Tracker+ build, with the synth libraries in. The second build is the
same source with MT_NO_MODS, as plain CE.

The pads are CE's own code all the way down: cMtPadsBacklight, LedsImpl and mtLED, whose I2C goes to a
fake IS31FL3731 (a page register and its pages, as the chip keeps them). What a check calls "the pads"
is what that chip would show: each pad's enable bit and PWM byte, read back as a level through CE's
gamma32. The sequencer is CE's own, ticking in blocks as the audio interrupt runs it.

1. Config: the switch in Config -> Mods and in Project Settings -> Mods. Where the mod's memory is.
2. The button: Visual on page 3 when the switch is on, held-type, its second line On and Off, and the
   press turning the smoke off and on.
3. Off = CE: with the switch Off, Visual Off, stopped, or the pads in use, every I2C byte is what the
   no-mods build sends for the same pad writes. The no-mods build has none of the mod.
4. Seed: Play starts the firmware's model from the project name's seed, as the Python model
   (tools/docs/mockups_visualizer.py) does; another name, another smoke; every Play starts it again.
5. Showing: fade in from dark, at most one level a frame, the top no more than 3/4 of the pads
   brightness, every pad enabled; after CE's first full flush only changed PWM bytes go out, with
   CE's register check once a second; the chip's pads always equal what the mod drew.
6. While it shows, the pads show only the smoke and the pads held down: CE's own lights (the playing
   note, instrument or FX) stay in its layers; a pad pressed through CE's Interface::padPressed lights
   at once at the pads brightness and goes back to the smoke on release.
7. Hiding: the pads in use (edit mode, Rec, a bottom button's pads, a popup, the name keyboard: the
   screen's own check, where the build keeps it), Visual Off, the switch Off, Stop (after the fade),
   leaving the screen: the chip shows CE's layers, and CE's own flush is back.
8. Inputs: notes, FX1 and FX2 move the targets the way the plan says; empty steps and muted tracks
   don't.
9. Main loop only: no Visualizer code runs while the sequencer ticks, and the notes the sequencer
   sends and the pattern are the same with it showing as with it Off.

What only the unit shows: the real I2C timing and the bus shared with the keys, the look of the smoke,
the CPU cost (Profiler), and the pad keys while the smoke shows.

Usage: python tools/emu/test_visualizer.py build/emu/TrackerPlus_MT_full.axf build/emu/TrackerPlus_ref_full.axf
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs"))
from machine import MT_VALUES, Machine  # noqa: E402
from test_step0 import menu_item_named  # noqa: E402
from test_swing import Projects  # noqa: E402
from test_tracklen import PLAIN, Rig, Screen  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402

import mockups_visualizer as model  # noqa: E402

VISUALIZER_ID = 5
MENU_LIST_TEXT_ACTION = 4
BUTTON_PRESS = 1
BUTTON_RELEASE = 0
SHIFT = 29                          # interfaceButtonShift
FX_CHANCE = 4                       # any FX type counts; Chance at 70-100 leaves the notes playing
PADS = 48
GAMMA32 = model.GAMMA32
PADS_LIGHT_FRONT = 55               # strMtConfig: firmware (36 bytes), midi (16), then global's size, back, front
FRAME_MS = 40
ISSI_COMMAND = 0xFD
FUNCTION_PAGE = 0x0B
TRACK_MUTE = MT_VALUES + 28            # strMtValues::trackMute (the build's DWARF); the muted take checks it
PARAMS = ("scale", "warp", "density", "soft", "speed", "boil")

# mods::visualizer::Model and State (visualizer.h / .cpp): checked against the symbols' sizes below
M_LATTICE, M_O, M_BASE, M_CUR, M_TGT = 0, 256, 272, 296, 320
M_BASE_ANGLE, M_CHURN, M_ENERGY, M_GAIN, M_FADING, M_SENT = 344, 364, 368, 372, 376, 377
MODEL_SIZE = 428
S_WRITTEN, S_VISUAL_ON = MODEL_SIZE, 536
STATE_SIZE = 540

failures = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures += 1


def slot(pad: int) -> int:
    return pad + pad // 12 * 4


class Chip:
    """The IS31FL3731 as the bus sees it: a command register picking a page, and 8 + 1 pages."""

    def __init__(self):
        self.page = 0
        self.pages = {p: bytearray(0xB4) for p in list(range(8)) + [FUNCTION_PAGE]}
        self.log: list[tuple] = []          # ("w"|"r", reg, bytes), every transfer

    def send(self, reg: int, data: bytes) -> None:
        self.log.append(("w", reg, bytes(data)))
        if reg == ISSI_COMMAND:
            self.page = data[0]
            return
        mem = self.pages.setdefault(self.page, bytearray(0xB4))
        mem[reg:reg + len(data)] = data

    def receive(self, reg: int, n: int) -> bytes:
        self.log.append(("r", reg, n))
        return bytes(self.pages[self.page][reg:reg + n])

    def pads(self, frame: int = 0) -> list[int]:
        """Each pad's level as the chip shows it: 0 when off, else its PWM through gamma32."""
        mem = self.pages[frame]
        out = []
        for p in range(PADS):
            s = slot(p)
            enabled = (mem[s >> 3] >> (s & 7)) & 1
            pwm = mem[0x24 + s]
            out.append(GAMMA32.index(pwm) if enabled and pwm in GAMMA32 else (0 if not enabled else -pwm))
        return out

    def enabled(self, frame: int = 0) -> list[int]:
        mem = self.pages[frame]
        return [(mem[slot(p) >> 3] >> (slot(p) & 7)) & 1 for p in range(PADS)]


class Pads:
    """CE's padsBacklight on a LedsImpl whose mtLED talks to a Chip."""

    def __init__(self, m: Machine):
        self.m = m
        self.chip = Chip()
        self.fail_next = 0
        for name in m.elf.symbols:      # mtLED::begin waits 10 ms for the chip
            if "delay" in name.lower() and "imeControl" in name and m.elf.symbols[name].is_func:
                m.stub_function(m.addr(name), lambda mm: 0)
        # the bus controller: init, setTimeout, isBusIdle, sendData, receiveData, unblockBus
        vtable = m.alloc(4 * 8, 4)
        slots = [lambda mm: 0, lambda mm: 0, lambda mm: 1, self._send, self._receive, lambda mm: 0]
        for i, fn in enumerate(slots):
            m.w32(vtable + 4 * i, m.add_stub(fn))
        self.bus = m.alloc(16, 4)
        m.w32(self.bus, vtable)
        # a LedsImpl: its vtable, then its mtLED
        self.impl = m.alloc(1024, 8)
        m.w32(self.impl, m.addr("_ZTV8LedsImpl") + 8)
        self.led = self.impl + 4
        m.call(m.addr(self._ctor()), self.led)
        m.w32(self.led + 4, self.bus)       # I2cDevice::i2cBusController
        m.call(m.addr("_ZN5mtLED5beginEh"), self.led, 0x74)
        self.backlight = m.addr("padsBacklight")
        # cMtPadsBacklight::init's leds: its last field (init also starts the blink timer, which needs
        # the platform's clock); checked below by CE's setters reaching the chip
        m.w32(self.backlight + m.sym("padsBacklight").size - 4, self.impl)
        self.front_at = self._find_layer(self.front)
        self.back_at = self._find_layer(self.back)
        self.flush()                        # what finding the layers left to send
        if self.chip.pads() != [0] * PADS or not self.chip.log:
            raise RuntimeError("CE's pad writes don't reach the fake chip")
        self.chip.log.clear()

    def _find_layer(self, write) -> int:
        """Where cMtPadsBacklight keeps a layer: the byte CE's own setter changes for pad 0."""
        m, size = self.m, self.m.sym("padsBacklight").size
        before = m.read(self.backlight, size)
        write(0, True, 17)
        after = m.read(self.backlight, size)
        moved = [i for i in range(size) if before[i] != after[i]]
        write(0, False, 0)
        if len(moved) != 1 or after[moved[0]] != 17:
            raise RuntimeError(f"no layer found: {moved}")
        return self.backlight + moved[0]

    def _ctor(self) -> str:
        for name in ("_ZN5mtLEDC1Ev", "_ZN5mtLEDC2Ev"):
            if name in self.m.elf.symbols:
                return name
        raise KeyError("mtLED's constructor")

    def _send(self, m: Machine) -> int:
        reg, size, data = m.arg(2), m.arg(5), m.arg(4)
        if self.fail_next:
            self.fail_next -= 1
            self.chip.log.append(("fail", reg, size))
            return 1
        self.chip.send(reg, m.read(data, size))
        return 0

    def _receive(self, m: Machine) -> int:
        reg, data, size = m.arg(2), m.arg(4), m.arg(5)
        m.write(data, self.chip.receive(reg, size))
        return 0

    def front(self, pad: int, on: bool, level: int) -> None:
        self.m.call(self.m.addr("_ZN16cMtPadsBacklight13setFrontLayerEhhh"), self.backlight, int(on), level, pad)

    def back(self, pad: int, on: bool, level: int) -> None:
        self.m.call(self.m.addr("_ZN16cMtPadsBacklight12setBackLayerEhhh"), self.backlight, int(on), level, pad)

    def flush(self) -> list[tuple]:
        """mtLED::update, as CE's I2C bus runs it from the main loop; what went over the bus."""
        start = len(self.chip.log)
        self.m.call(self.m.addr("_ZN5mtLED6updateEv"), self.led)
        return self.chip.log[start:]

    def layers(self) -> list[int]:
        """What CE would light on each pad: the brighter of its front and back layers."""
        front, back = self.m.read(self.front_at, PADS), self.m.read(self.back_at, PADS)
        return [max(a, b) for a, b in zip(front, back)]


def wire_bytes(log: list[tuple]) -> int:
    """Bytes on the wire: the address byte, the register byte and the data of each transfer (a read
    also sends the address again)."""
    n = 0
    for kind, _reg, data in log:
        if kind == "w":
            n += 2 + len(data)
        elif kind == "r":
            n += 2 + 1 + data
    return n


class Vis:
    """The mod in a rig: CE's sequencer, CE's pads, a project name and a clock."""

    def __init__(self, axf: Path, name: str = "Demo", visual: bool = True):
        self.r = r = Rig(axf)
        self.m = m = r.m
        self.p = Projects(r, clock=False)
        self.p.set_project("Demo", name)
        self.switches = m.addr("_ZN4mods8switchesE")
        for i in range(32):
            if i != VISUALIZER_ID:
                m.write(self.switches + i, b"\x00")
        m.write(self.switches + VISUALIZER_ID, b"\x01")
        self.config = m.addr("mtConfig")
        m.write(self.config + PADS_LIGHT_FRONT, bytes([31]))
        self.now = 1000
        timer = self._fake_object(lambda mm: self.now)
        platform = self._fake_object(lambda mm: timer)
        tracker = self._fake_object(lambda mm: platform)
        m.stub_function(m.addr("_ZN7Tracker11getInstanceEv"), lambda mm: tracker)
        self.pads = Pads(m)
        self.state = m.addr("_ZN4mods10visualizer12_GLOBAL__N_15stateE")
        self.owned_at = m.addr("_ZN4mods10visualizer5ownedE")
        m.call(m.addr("_ZN4mods10visualizer4initEv"))
        m.call(m.addr("_ZN4mods10visualizer5applyEv"))
        if visual:                          # turned on, as Shift + Pattern does (section 2 checks the combo)
            m.call(m.addr("_ZN4mods10visualizer13visualPressedEv"))

    def visual_text(self) -> str:
        return self.m.cstr(self.m.call(self.m.addr("_ZN4mods10visualizer10visualTextEv")))

    def _fake_object(self, fn) -> int:
        m = self.m
        vtable = m.alloc(4 * 32, 4)
        stub = m.add_stub(fn)
        for i in range(32):
            m.w32(vtable + 4 * i, stub)
        obj = m.alloc(16, 4)
        m.w32(obj, vtable)
        return obj

    # -- the main loop ------------------------------------------------------------------
    def update(self, pads_free: bool = True) -> None:
        """One pass: mods::update's tick, then the Pattern screen's update."""
        m = self.m
        m.call(m.addr("_ZN4mods10visualizer4tickEv"))
        m.call(m.addr("_ZN4mods10visualizer13patternUpdateEb"), int(pads_free))

    def frames(self, count: int, pads_free: bool = True, flush: bool = True, blocks: bool = True) -> list:
        """`count` frames: the clock moves 40 ms, the sequencer plays that long, the main loop runs,
        CE's bus flushes the LEDs. Each frame's (chip pads, the bus's transfers)."""
        out = []
        for _ in range(count):
            self.now += FRAME_MS
            if blocks and self.playing():
                self.r.run_blocks(round(0.040 / 0.0005))
            self.update(pads_free)
            log = self.pads.flush() if flush else []
            out.append((self.pads.chip.pads(), log))
        return out

    def playing(self) -> bool:
        return self.m.call(self.m.addr("_ZN9Sequencer6isPlayEv"), self.r.seq) & 0xFF != 0

    def play(self) -> None:
        self.r.block = 0
        self.r.play()

    def stop(self) -> None:
        self.r.stop()

    # -- the mod's state ----------------------------------------------------------------
    def owned(self) -> bool:
        return self.m.r8(self.owned_at) != 0

    def f(self, off: int) -> float:
        return struct.unpack("<f", self.m.read(self.state + off, 4))[0]

    def params(self, which: int) -> dict[str, float]:
        return {k: self.f(which + 4 * i) for i, k in enumerate(PARAMS)}

    def sent(self) -> list[int]:
        return list(self.m.read(self.state + M_SENT, PADS))

    def written(self) -> list[int]:
        return list(self.m.read(self.state + S_WRITTEN, PADS))


# ---- 1: Config and memory ---------------------------------------------------------------------

def test_config(mt: Path) -> None:
    m = Machine(mt)
    m.call(m.addr("_GLOBAL__sub_I_menuBase"))
    item = menu_item_named(m, "menuMods", "Visualizer")
    check(m.r32(item + 12) == MENU_LIST_TEXT_ACTION and m.r32(m.r32(item + 16)) == m.addr("_ZN4mods8defaultsE") + VISUALIZER_ID,
          "Config -> Mods: Visualizer sets the default for new projects")
    item = menu_item_named(m, "menuProjectMods", "Visualizer")
    check(m.r32(item + 12) == MENU_LIST_TEXT_ACTION and m.r32(m.r32(item + 16)) == m.addr("_ZN4mods8switchesE") + VISUALIZER_ID,
          "Project Settings -> Mods: Visualizer is the project's switch")

    state = m.sym("_ZN4mods10visualizer12_GLOBAL__N_15stateE")
    owned = m.sym("_ZN4mods10visualizer5ownedE")
    check(state.addr >= 0x80000000, "its state is in SDRAM", hex(state.addr))
    check(state.size == STATE_SIZE, "the rig knows the state's layout", str(state.size))
    check(0x20000000 <= owned.addr < 0x20058000 and owned.size == 1, "`owned` is one byte in DTCM (.bss)", hex(owned.addr))
    check(all(not (0x20200000 <= s.addr < 0x20208000) for n, s in m.elf.symbols.items() if "visualizer" in n),
          "nothing of it in OCRAM")


# ---- 2: the button ----------------------------------------------------------------------------

def test_button(mt: Path) -> None:
    v = Vis(mt, visual=False)
    m = v.m
    s = Screen(v.r)
    get = m.addr("_ZN4mods19patternEditorButtonEj")
    m.write(v.switches + VISUALIZER_ID, b"\x00")
    check(m.call(get, 0) == 0, "Off: no button")
    m.write(v.switches + VISUALIZER_ID, b"\x01")
    button = m.call(get, 0)
    check(button != 0 and m.cstr(m.r32(button + 4)) == "Visual", "On: a Visual button on the first free slot")
    check(m.r32(button + 8) == 0 and m.r32(button + 12) != 0 and m.r32(button + 16) != 0,
          "held-type (bound outside edit mode) with a second line")
    text2, hold = m.r32(button + 16), m.r32(button + 12)
    check(m.cstr(m.call(text2)) == "Off", "the second line: Off when the project opens", m.cstr(m.call(text2)))

    s.text2.clear()
    m.call(hold, BUTTON_PRESS)
    check(m.cstr(m.call(text2)) == "On", "a press: On", m.cstr(m.call(text2)))
    check(any(t[1] == "On" for t in s.text2), "and the label shows it at once", str(s.text2))
    m.call(hold, 0)
    m.call(hold, 2)
    check(m.cstr(m.call(text2)) == "On", "the release and the hold change nothing")
    m.call(hold, BUTTON_PRESS)
    check(m.cstr(m.call(text2)) == "Off", "another press: Off")
    m.call(hold, BUTTON_PRESS)

    s.binds.clear()
    m.call(m.addr("_ZN14cPatternEditor25setActionButtonPage3FunctEv"), s.editor)
    check(("hold", 2) in s.binds, "bound outside edit mode too", str(s.binds))

    # page 3 with every mod button (Humanize, Copy to, Trk Len, Visual), against page 2, which CE draws
    texts: list[str] = []
    m.stub_function(m.addr("_ZN8cDisplay14setControlTextEaPKc"), lambda mm: texts.append(mm.cstr(mm.arg(2))))
    for mod in (1, 9, 12, VISUALIZER_ID):
        m.write(v.switches + mod, b"\x01")

    def page(name: str) -> int:
        texts.clear()
        s.text2.clear()
        m.call(m.addr(name), s.editor, max_insns=5_000_000)
        return sum(len(t) for t in texts) + sum(len(t) for _, t in s.text2)

    page2 = page("_ZN14cPatternEditor27showActionButtonPage2LabelsEv")
    page3 = page("_ZN14cPatternEditor27showActionButtonPage3LabelsEv")
    check("Visual" in texts and any(t == "On" for _, t in s.text2), "page 3 shows Visual / On with the other three",
          str(texts))
    check(0 < page3 < page2, "page 3's label text is less than page 2's", f"page 3 {page3}, page 2 {page2}")


def test_combo(mt: Path) -> None:
    """Shift + Pattern on the Pattern screen, edit mode off: CE's own functPattern, Shift held."""
    v = Vis(mt, visual=False)
    m = v.m
    s = Screen(v.r)
    popups: list[str] = []
    m.stub_function(m.addr("_ZN15InterfacePopups4showEhPKch"), lambda mm: popups.append(mm.cstr(mm.arg(2))) and None)
    pattern = m.addr("_ZL12functPatternh")
    is_edit = m.addr("_Z10isEditModev")

    # edit mode: the one byte of the editor that CE's isEditMode reads
    found = []
    for offset in range(m.sym("patternEditor").size):
        before = m.read(s.editor + offset, 1)
        if before != b"\0":
            continue
        m.write(s.editor + offset, b"\x01")
        hit = m.call(is_edit) & 0xFF
        m.write(s.editor + offset, before)
        if hit:
            found.append(offset)
    check(len(found) == 1, "the rig finds CE's edit mode flag", str(found))
    edit_mode = s.editor + found[0]

    def press(held: set[int]) -> tuple[str, list[str]]:
        popups.clear()
        s.held = set(held)
        m.call(pattern, BUTTON_PRESS)
        m.call(pattern, BUTTON_RELEASE)
        s.held = set()
        return v.visual_text(), list(popups)

    check(v.visual_text() == "Off", "a project opens: Visual Off")
    check(press({SHIFT}) == ("On", []), "Shift + Pattern: On, and no message")
    check(press({SHIFT}) == ("Off", []), "again: Off, and no message")
    check(press(set()) == ("Off", []), "Pattern alone: nothing")
    m.write(edit_mode, b"\x01")
    check(press({SHIFT}) == ("Off", []), "edit mode: nothing (CE's paste is there)")
    m.write(edit_mode, b"\0")
    m.write(v.switches + VISUALIZER_ID, b"\0")
    check(press({SHIFT}) == ("Off", []), "the switch Off: nothing")
    m.write(v.switches + VISUALIZER_ID, b"\x01")

    # it really turns the smoke on, and a project opening turns it off
    check(press({SHIFT})[0] == "On", "On again")
    v.r.put(0, 0, 0, 48)
    v.r.put(1, 0, 0, 48)
    v.play()
    v.frames(20)
    check(v.owned() and max(v.pads.chip.pads()) > 0, "and playing: the smoke shows")
    press({SHIFT})
    v.frames(1)
    check(not v.owned(), "Shift + Pattern while playing: Off, the pads are CE's")
    v.frames(20)
    press({SHIFT})
    out = v.frames(10)
    check(v.owned() and max(out[0][0]) <= 1 and max(out[-1][0]) > 0, "and On again: it fades up straight away")
    m.call(m.addr("_ZN4mods10visualizer5applyEv"))
    check(v.visual_text() == "Off", "a project opens: Off again")
    v.frames(1)
    check(not v.owned(), "and the pads are CE's")


# ---- 3: Off = CE ------------------------------------------------------------------------------

def ce_script(pads: Pads, between) -> list[list[tuple]]:
    """CE's own pad writes, a flush after each; `between` runs the main loop in between."""
    out = []
    steps = [lambda: pads.back(3, True, 20), lambda: pads.front(3, True, 31), lambda: pads.front(17, True, 12),
             lambda: pads.front(3, False, 0), lambda: pads.back(40, True, 8), lambda: pads.back(3, False, 0)]
    for step in steps:
        step()
        between()
        out.append(pads.flush())
        between()
        out.append(pads.flush())
    return out


def test_off(mt: Path, ref: Path) -> None:
    rm = Machine(ref)
    check(not any("visualizer" in n.lower() or "mtLevel" in n for n in rm.elf.symbols),
          "the no-mods build has none of the mod")
    rig = Rig(ref)
    pads_ref = Pads(rig.m)
    want = ce_script(pads_ref, lambda: None)
    check(sum(len(f) for f in want) > 0, "the reference sends something")

    cases = {
        "the switch Off": dict(switch=0, visual=True, play=True, free=True),
        "Visual Off": dict(switch=1, visual=False, play=True, free=True),
        "stopped": dict(switch=1, visual=True, play=False, free=True),
        "the pads in use": dict(switch=1, visual=True, play=True, free=False),
    }
    for name, c in cases.items():
        v = Vis(mt, visual=c["visual"])       # Visual Off: as a project opens
        m = v.m
        m.write(v.switches + VISUALIZER_ID, bytes([c["switch"]]))
        if c["play"]:
            v.play()

        def between():
            v.now += FRAME_MS
            v.update(c["free"])
        got = ce_script(v.pads, between)
        check(got == want, f"{name}: every I2C byte as CE's", f"{sum(map(len, got))} vs {sum(map(len, want))} transfers")
        check(not v.owned(), f"{name}: it never takes the pads")


# ---- 4: the seed --------------------------------------------------------------------------------

def test_seed(mt: Path) -> None:
    v = Vis(mt, "Demo")
    v.play()
    v.frames(1)
    py = model.Smoke("Demo")
    lattice = list(v.m.read(v.state + M_LATTICE, 256))
    check(lattice == py.lattice, "Play: the lattice from the name's seed, as the Python model's")
    base = v.params(M_BASE)
    check(all(abs(base[k] - py.base[k]) < 1e-5 for k in PARAMS), "and the project's own values",
          str({k: (round(base[k], 5), round(py.base[k], 5)) for k in PARAMS}))
    check(abs(v.f(M_BASE_ANGLE) - py.base_angle) < 1e-5, "and the wind's direction")

    w = Vis(mt, "Night Drive")
    w.play()
    w.frames(1)
    check(list(w.m.read(w.state + M_LATTICE, 256)) != lattice, "another name: another smoke")
    check(w.params(M_BASE) == {k: w.params(M_BASE)[k] for k in PARAMS} and
          all(abs(w.params(M_BASE)[k] - model.Smoke("Night Drive").base[k]) < 1e-5 for k in PARAMS),
          "its values as the Python model's for that name")

    # every Play starts it again
    put_busy(v)
    v.frames(150)
    moved = v.params(M_TGT)
    check(any(abs(moved[k] - base[k]) > 1e-3 for k in PARAMS), "the steps moved it", str(moved))
    v.stop()
    v.frames(40)
    v.play()
    v.frames(1)
    again = v.params(M_TGT)
    check(all(abs(again[k] - base[k]) < 0.02 for k in PARAMS) and v.f(M_ENERGY) < 0.5,
          "Stop, Play: from the seed again", str(again))
    check(list(v.m.read(v.state + M_LATTICE, 256)) == lattice, "the same lattice")


def put_busy(v: Vis) -> None:
    r = v.r
    for track, steps in model.BUSY.items():
        for s, (note, fx1, fx2) in steps.items():
            r.put(1, track, s, note, fx=(FX_CHANCE, fx1) if fx1 is not None else (0, 0),
                  fx2=(FX_CHANCE, fx2) if fx2 is not None else (0, 0))
    for index in range(2):
        for track, steps in model.BUSY.items():
            for s, (note, fx1, fx2) in steps.items():
                r.put(index, track, s, note, fx=(FX_CHANCE, fx1) if fx1 is not None else (0, 0),
                      fx2=(FX_CHANCE, fx2) if fx2 is not None else (0, 0))


# ---- 5, 6: showing ------------------------------------------------------------------------------

def test_showing(mt: Path) -> None:
    v = Vis(mt)
    m = v.m
    v.frames(5)
    check(not v.owned() and v.pads.chip.log == [], "stopped: nothing shown, nothing sent")

    v.r.put(0, 0, 0, 48)
    v.r.put(1, 0, 0, 48)
    v.play()
    frames = v.frames(60)
    check(v.owned(), "Play: it shows")
    first = frames[0][1]
    check(len(first) >= 2 and any(len(t[2]) == 180 for t in first if t[0] == "w"),
          "the first flush is CE's own: enables, blink and PWM, 180 bytes", str([len(t[2]) if t[0] == "w" else t for t in first]))
    check(all(e == 1 for e in v.pads.chip.enabled()), "every pad enabled while it shows")

    match = True
    prev = [0] * PADS
    worst = 0
    tops = []
    for chip, _log in frames:
        if any(x < 0 for x in chip):
            match = False
        worst = max(worst, max(abs(a - b) for a, b in zip(chip, prev)))
        prev = chip
        tops.append(max(chip))
    check(match, "the chip's levels are gamma32 levels")
    check(v.pads.chip.pads() == v.written(), "the chip shows what the mod drew")
    check(worst <= 1, "at most one level a frame on any pad", str(worst))
    check(frames[0][0] == [0] * PADS or max(frames[0][0]) <= 1, "it starts dark", str(max(frames[0][0])))
    check(max(tops) <= int(31 * 0.75 + 0.5) and max(tops) >= 8, "its brightest: up to 3/4 of the pads brightness",
          str(max(tops)))

    # the short flush
    later = [f[1] for f in frames[1:]]
    sizes = [wire_bytes(lg) for lg in later]
    full = wire_bytes(first)
    check(all(lg[0][0] == "w" and lg[0][1] == ISSI_COMMAND for lg in later if lg),
          "each short flush selects the page first")
    check(all(not any(t[0] == "w" and t[1] < 0x24 and t[1] != ISSI_COMMAND for t in lg) for lg in later),
          "and sends only PWM bytes (no enables, no blink)")
    checks = [i for i, lg in enumerate(later) if any(t[0] == "r" for t in lg)]
    check(1 <= len(checks) <= 3, "CE's register check once a second (60 frames: 2.4 s)", str(checks))
    plain = [s for i, s in enumerate(sizes) if i not in checks]
    print(f"  bytes on the wire: CE's full flush {full}, short flushes {min(plain)}-{max(plain)}, "
          f"mean {sum(plain) / len(plain):.0f}; with the check {[sizes[i] for i in checks]}")
    check(max(plain) < full, "a short flush sends less than CE's", f"{max(plain)} vs {full}")

    # top follows the brightness setting
    m.write(v.config + PADS_LIGHT_FRONT, bytes([12]))
    tail = v.frames(40)
    check(max(max(c) for c, _ in tail[-10:]) <= 9, "a lower pads brightness: a dimmer top",
          str(max(max(c) for c, _ in tail[-10:])))
    m.write(v.config + PADS_LIGHT_FRONT, bytes([31]))

    # CE's own pad lights while it shows (the playing note, instrument or FX): kept, never shown
    v.frames(30)
    v.pads.front(20, True, 31)
    v.pads.back(21, True, 31)
    log = v.pads.flush()
    check(all(t[1] >= 0x24 or t[1] == ISSI_COMMAND for t in log if t[0] == "w"),
          "CE's write while it shows: kept in CE's layer, not sent at once")
    out = v.frames(5)
    check(all(c[20] == s[20] and c[21] == s[21] for (c, _), s in zip(out[-1:], [v.sent()])),
          "CE's lights don't show over the smoke: only the smoke", f"{out[-1][0][20:22]} vs {v.sent()[20:22]}")
    v.pads.front(20, False, 0)
    v.pads.back(21, False, 0)

    # a pad held down: through CE's Interface::padPressed / padReleased, lit at once at CE's level
    def pad(n: int, pressed: bool) -> None:
        if pressed:
            m.call(m.addr("_ZN9Interface10padPressedEhaah"), m.addr("mtInterface"), n, 0, 0, 100)
        else:
            m.call(m.addr("_ZN9Interface11padReleasedEh"), m.addr("mtInterface"), n)

    pad(33, True)
    v.pads.flush()
    check(v.pads.chip.pads()[33] == 31, "a pressed pad lights at once, at CE's level", str(v.pads.chip.pads()[33]))
    out = v.frames(10)
    check(all(c[33] == 31 for c, _ in out), "and stays lit while held")
    pad(33, False)
    v.pads.flush()
    check(v.pads.chip.pads()[33] == v.sent()[33], "released: back to the smoke at once",
          f"{v.pads.chip.pads()[33]} vs {v.sent()[33]}")
    m.write(v.config + PADS_LIGHT_FRONT, bytes([12]))
    pad(34, True)
    v.pads.flush()
    check(v.pads.chip.pads()[34] == 12, "a pressed pad follows the pads brightness", str(v.pads.chip.pads()[34]))
    pad(34, False)
    m.write(v.config + PADS_LIGHT_FRONT, bytes([31]))

    # a failed write: CE's flush recovers
    v.pads.fail_next = 1
    v.frames(1)
    v.frames(1)
    check(v.pads.chip.pads() == v.written(), "after a failed write the chip catches up", "")


# ---- 7: hiding ----------------------------------------------------------------------------------

def shows(v: Vis, held: tuple = ()) -> None:
    for pad, level in held:
        v.pads.front(pad, True, level)
    if not v.playing():
        v.play()
    v.frames(50)


def back_to_ce(v: Vis, name: str) -> None:
    check(not v.owned(), f"{name}: the pads go back")
    layers = v.pads.layers()
    got = v.pads.chip.pads()
    check(got == layers, f"{name}: the chip shows CE's layers", f"{[(i, a, b) for i, (a, b) in enumerate(zip(got, layers)) if a != b][:6]}")
    check(v.pads.chip.enabled() == [1 if x else 0 for x in layers], f"{name}: and CE's enables")


def test_hiding(mt: Path) -> None:
    # the screen's own check
    v = Vis(mt)
    m = v.m
    free = "_ZL18visualizerPadsFreev"
    if free in m.elf.symbols:
        print("  (visualizerPadsFree is a function in this build; the screen's fields are read in place)")
    else:
        print("  (visualizerPadsFree is inlined into cPatternEditor::update: its conditions are checked on the unit)")

    for name, act in (
        ("pads in use", lambda v: v.frames(1, pads_free=False)),
        ("Visual Off", lambda v: (v.m.call(v.m.addr("_ZN4mods10visualizer13visualPressedEv")), v.frames(1))),
        ("the switch Off", lambda v: (v.m.write(v.switches + VISUALIZER_ID, b"\x00"), v.frames(1))),
        ("leaving the screen", lambda v: (v.m.call(v.m.addr("_ZN4mods10visualizer4hideEv")), v.pads.flush())),
    ):
        v = Vis(mt)
        shows(v, held=((5, 31),))
        v.pads.back(30, True, 10)
        act(v)
        back_to_ce(v, name)
        before = len(v.pads.chip.log)
        v.pads.front(7, True, 20)
        v.pads.flush()
        check(any(len(t[2]) == 180 for t in v.pads.chip.log[before:] if t[0] == "w"), f"{name}: CE's own flush is back")

    # Stop: the smoke fades out, then the pads go back
    v = Vis(mt)
    shows(v, held=((5, 31),))
    v.stop()
    out = v.frames(10)
    check(v.owned() and max(max(c) for c, _ in out) > 0, "Stop: it fades")
    v.frames(30)
    back_to_ce(v, "Stop, a second later")

    # the pads in use while playing, then free again: from dark
    v = Vis(mt)
    shows(v)
    v.frames(1, pads_free=False)
    out = v.frames(3)
    check(v.owned() and max(out[0][0]) <= 1, "free again: it shows again, from dark", str(max(out[0][0])))

    # performance mode: CE's pads
    v = Vis(mt)
    v.m.call(v.m.addr("_ZN9Sequencer20enterPerformanceModeEv"), v.r.seq)
    v.play()
    v.frames(10)
    check(not v.owned(), "performance mode: it doesn't show")


def test_song(mt: Path) -> None:
    """A song plays across a pattern's end: the smoke carries on, it doesn't start again or fade."""
    v = Vis(mt)
    m = v.m
    ends = [0]
    m.stub_function(m.addr("_ZN12cFileManager23switchNextPatternInSongEv"), lambda mm: (ends.__setitem__(0, ends[0] + 1), 1)[1])
    put_busy(v)
    m.call(m.addr("_ZN9Sequencer20playSongFromPositionEh"), v.r.seq, 0)
    v.frames(30)
    check(v.owned(), "a song plays: it shows")
    gains, energies, churns = [], [], []
    start_ends = ends[0]
    for _ in range(110):                    # 16 steps at 120 BPM: a pattern's end every 50 frames
        v.frames(1)
        gains.append(v.f(M_GAIN))
        energies.append(v.f(M_ENERGY))
        churns.append(v.f(M_CHURN))
    check(v.playing() and ends[0] - start_ends >= 2, "the song went past two pattern ends", str(ends[0] - start_ends))
    check(v.owned() and all(b >= a - 1e-6 for a, b in zip(gains, gains[1:])) and gains[-1] > 0.99,
          "it kept showing, no fade at a pattern's end", f"{min(gains):.3f}..{gains[-1]:.3f}")
    # a new start would set the fade and the smoke's churn back to 0 (Model reset)
    check(all(b > a for a, b in zip(churns, churns[1:])), "no new start: the smoke churned on through each end",
          f"{churns[0]:.3f}..{churns[-1]:.3f}")
    check(min(energies) > 0.0, "the steps kept moving it", f"{min(energies):.3f}")


# ---- 8: inputs ----------------------------------------------------------------------------------

def test_inputs(mt: Path) -> None:
    def take(fill, frames: int = 250, mute: bool = False) -> dict:
        v = Vis(mt)
        fill(v.r)
        if mute:
            mute_track0(v)
        v.play()
        v.frames(frames)
        return {"tgt": v.params(M_TGT), "base": v.params(M_BASE), "energy": v.f(M_ENERGY)}

    def notes(note, fx1=None, fx2=None):
        def fill(r):
            for index in range(2):
                for s in range(0, 16, 2):
                    r.put(index, 0, s, note, fx=(FX_CHANCE, fx1) if fx1 is not None else (0, 0),
                          fx2=(FX_CHANCE, fx2) if fx2 is not None else (0, 0))
        return fill

    empty = take(lambda r: None)
    check(empty["energy"] < 1e-6 and all(abs(empty["tgt"][k] - empty["base"][k]) < 1e-4 for k in ("scale", "warp", "soft")),
          "an empty pattern: nothing moves", str(empty))
    high, low = take(notes(96)), take(notes(24))
    check(high["energy"] > 0.3, "notes add energy", str(high["energy"]))
    check(high["tgt"]["scale"] > high["base"]["scale"] + 0.05, "high notes: finer smoke", str(high["tgt"]))
    check(low["tgt"]["scale"] < low["base"]["scale"] - 0.02, "low notes: bigger billows", str(low["tgt"]))
    fx1 = take(notes(-1, fx1=100))
    check(fx1["tgt"]["warp"] > fx1["base"]["warp"] + 0.2, "FX1 high: more swirl", str(fx1["tgt"]))
    check(abs(fx1["tgt"]["scale"] - fx1["base"]["scale"]) < 1e-3, "an FX without a note leaves the scale")
    fx2 = take(notes(-1, fx2=100))
    check(fx2["tgt"]["soft"] < fx2["base"]["soft"] - 0.1, "FX2 high: sharper wisps", str(fx2["tgt"]))
    muted = take(notes(96), mute=True)
    check(muted["energy"] < 1e-6, "a muted track moves nothing", str(muted["energy"]))


def mute_track0(v: Vis) -> None:
    """mtProject.values.trackMute[0]. A wrong offset fails the muted take's check: the notes would count."""
    v.m.write(v.m.addr("mtProject") + TRACK_MUTE, b"\x01")


# ---- 9: main loop only --------------------------------------------------------------------------

def visualizer_ranges(m: Machine) -> list[tuple[int, int]]:
    out = []
    for name, s in m.elf.symbols.items():
        if s.is_func and s.size and ("visualizer" in name or "mtVisualizer" in name or "mtShortFlush" in name
                                     or "mtSetLed" in name or "mtLevel" in name):
            out.append((s.addr & ~1, (s.addr & ~1) + s.size))
    return out


def test_main_loop_only(mt: Path) -> None:
    logs = {}
    for showing in (True, False):
        v = Vis(mt)
        m = v.m
        if not showing:
            m.write(v.switches + VISUALIZER_ID, b"\x00")
        put_busy(v)
        hits = []
        outside = [0]
        in_tick = [False]

        def seen(uc, a, s, u):
            if in_tick[0]:
                hits.append(a)
            else:
                outside[0] += 1
        for lo, hi in visualizer_ranges(m):
            m.uc.hook_add(UC_HOOK_CODE, seen, begin=lo, end=hi - 1)
        v.play()
        for _ in range(100):
            in_tick[0] = True
            v.r.run_blocks(round(0.040 / 0.0005))
            in_tick[0] = False
            v.now += FRAME_MS
            v.update()
            v.pads.flush()
        logs[showing] = (v.r.log, v.r.image(0), v.r.image(1))
        if showing:
            check(v.owned(), "it showed while the sequencer played")
            check(outside[0] > 10000, "the hook sees the Visualizer's code in the main loop", str(outside[0]))
            check(hits == [], "no Visualizer code runs in the sequencer's tick", f"{len(hits)} instructions")
    check(logs[True][0] == logs[False][0] and len(logs[True][0]) > 50, "the notes sent are the same with it showing as Off",
          f"{len(logs[True][0])} vs {len(logs[False][0])}")
    check(logs[True][1:] == logs[False][1:], "and the patterns are untouched")


def main() -> None:
    mt, ref = Path(sys.argv[1]), Path(sys.argv[2])
    only = sys.argv[3:] or None
    tests = [("config", lambda: test_config(mt)), ("button", lambda: test_button(mt)),
             ("off", lambda: test_off(mt, ref)), ("seed", lambda: test_seed(mt)),
             ("showing", lambda: test_showing(mt)), ("hiding", lambda: test_hiding(mt)),
             ("inputs", lambda: test_inputs(mt)), ("song", lambda: test_song(mt)),
             ("combo", lambda: test_combo(mt)), ("mainloop", lambda: test_main_loop_only(mt))]
    for name, fn in tests:
        if only and name not in only:
            continue
        print(f"-- {name}")
        fn()
    print(f"{failures} failures")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
