# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Acid Fill on the Pattern screen (docs/mt/ACIDFILL_DESIGN.md, "Using it" and "How it becomes Tracker steps"), in
the boot rig: the device test's project (make_arpfill_test_projects.py, 0x40 steps, a C4 on Synth 1 at track 1's
step 0x00) with Acid Fill on and Arp Fill off, opened with the buttons a user presses.

What the region holds is checked against tools/docs/acidfill_model.py (generate + steps, the same results as
acidfill.cpp), from the settings the firmware holds (acidfill::current()), which the labels must show:

1. Open on the cursor's track (0x40 steps, the whole track) and on an 8-step selection: Length starts at the
   region's length and the region holds the line at once. A two-track selection: both get the same line.
2. Generate: a new seed, Pitch back to 0, the carry the old settings generated as the new carry-in.
3. Density changed by the jog rewrites the preview. Length shorter than the region repeats the line.
   Pitch and Shift share button 5: a press switches which one the jog changes.
4. Cancel puts the steps back byte for byte. Fill keeps them with one Undo revision; Undo takes them back.
5. A sample instrument as the last used one: still filled, on that instrument (sample tracks).
6. Leaving the screen, a pattern switch, an autosave while open: the preview is never stored.
7. A MIDI note and a pad while open write no note.

    python tools/emu/test_acidfill.py <axf> <source project>
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docs"))
import acidfill_model as model  # noqa: E402
import make_arpfill_test_projects as projects  # noqa: E402
import my_settings  # noqa: E402
import test_arpfill_screen as screen  # noqa: E402
import test_tracklen as tl  # noqa: E402
from machine import MT_VALUES  # noqa: E402
from test_arpfill_screen import BUTTON, LABELS, PATTERN, REC, SONG, labels  # noqa: E402

ACIDFILL, MOD_COUNT = 20, 21
TYPES = ("RANDOM", "xANDOM", "RxNDOM", "RAxDOM", "RANxOM", "RANDxM", "RANDOx", "AANDxO", "ACNxOM", "ACxEOM",
         "AxEEOM", "xACEOM", "AxCEEM", "AAxIEM", "AACxxx", "xACIDx")
FX_VOLUME, FX_GLIDE, FX_GATE = 18, 19, 20
GLIDE_VALUE = 4                             # acidfillCe.cpp's kGlideValue
SYNTH1, SAMPLE3, MIDI1 = 64, 2, 48
EDIT_MODE, FILL_STATE = 20, 344             # cPatternEditor's fields (test_arpfill_keys.py)
ACTUAL_PATTERN = MT_VALUES + 4
LAST_INSTRUMENT = MT_VALUES + 1             # strMtValues.lastUsedInstrument
PATTERN_SIZE = 16432
TRACKS_AT = 28
TRACK_BYTES = 1 + 128 * 8
OUTSIDE = 20                                # Sequencer::GRID_OUTSIDE_PATTERN
ROOT, CHROMATIC = 0, 0xFFF                  # the project: C3 (root % 12 = 0), Chromatic

failures = 0


def check(cond: bool, name: str, detail: str = "") -> bool:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""), flush=True)
    if not cond:
        failures += 1
    return cond


def switches(*mods: int) -> bytes:
    on = bytearray(MOD_COUNT)
    for mod in mods:
        on[mod] = 1
    return bytes(on)


class Acid:
    def __init__(self, axf: Path, folder: Path, name: str):
        self.u = u = screen.Ui(axf, folder)
        self.m = m = u.m
        self.ok = u.start(name)
        syms = u.r.syms
        one = lambda end: next((s.addr for n, s in syms.items() if n.endswith(end)), 0)  # noqa: E731
        self.opened = one("acidfill12_GLOBAL__N_16openedE")
        self.settings = one("acidfill12_GLOBAL__N_113settingsBytesE")
        self.editor = m.addr("patternEditor")
        self.tp = m.addr("_ZN14cPatternEditor14trackerPatternE")
        self.fm, self.seq = m.addr("newFileManager"), m.addr("sequencer")
        seq = bytes(m.read(self.seq, 2416))
        words = struct.unpack(f"<{len(seq) // 4}I", seq)
        at = [i for i in range(len(words) - 1) if words[i] > 0x20000000 and abs(words[i] - words[i + 1]) == PATTERN_SIZE]
        self.current = self.seq + 4 * at[0]

    # ---- state ----
    def pattern(self) -> bytes:
        return bytes(self.m.read(self.m.r32(self.current) + TRACKS_AT, PATTERN_SIZE - TRACKS_AT))

    def step(self, pattern: bytes, track: int, s: int) -> tuple:
        o = track * TRACK_BYTES + 1 + s * 8
        return struct.unpack("<bBBBBBbb", pattern[o:o + 8])

    def is_open(self) -> bool:
        return self.m.r8(self.opened) == 1 and self.m.r8(self.editor + FILL_STATE) == 3

    def closed(self) -> bool:
        return self.m.r8(self.opened) == 0 and self.m.r8(self.editor + FILL_STATE) == 0

    def read_settings(self) -> dict:
        b = bytes(self.m.read(self.settings, 9 + 127))
        seed, typ, density, variations, length, pitch, shift, count = struct.unpack("<HBBBBbBB", b[:9])
        return dict(seed=seed, type=typ, density=density, variations=variations, length=length, pitch=pitch,
                    shift=shift, carry=list(b[9:9 + count]))

    def number(self) -> int:
        return self.m.r8(self.m.addr("mtProject") + ACTUAL_PATTERN)

    # ---- the user ----
    def tap(self, b: int) -> None:
        self.u.press(b)

    def settle(self) -> None:
        self.u.loops(12)

    def undo(self) -> None:
        """More to the page with Undo (page 1 in edit mode), then Undo"""
        for _ in range(5):
            if "Undo" in shown(self).get(5, []):
                break
            self.tap(BUTTON[7])
        self.tap(BUTTON[5])
        self.settle()

    def open(self) -> bool:
        """From the Pattern screen, as a user: Rec if edit mode is off, More to Acid Fill's button, press it"""
        if not self.m.r8(self.editor + EDIT_MODE):
            self.tap(REC)
        at = []
        for _ in range(5):
            f = self.u.r.shoot()
            at = [x // 100 for x, y, _, t, _ in f.texts if t == "Acid Fill" and y >= LABELS[1]]
            if at:
                break
            self.tap(BUTTON[7])
        if not at:
            return False
        self.tap(BUTTON[at[0]])
        self.settle()
        return self.is_open()

    def select(self, first_track: int, last_track: int, first: int, last: int) -> None:
        base = self.tp + tl.TP_ACTUAL_TRACK
        self.m.write(base, bytes([first_track]))
        self.m.write(base + 16, bytes([2]))                       # selectState: a selection
        self.m.write(base + 19, bytes([first_track]))             # selectStartTrack
        self.m.write(base + 20, struct.pack("<h", first))         # selectStartStep
        self.m.write(base + 22, bytes([last_track]))              # selectEndTrack
        self.m.write(base + 24, struct.pack("<h", last))          # selectEndStep
        self.m.write(base + 26, bytes([0]))                       # selectColumn

    def no_selection(self, track: int) -> None:
        base = self.tp + tl.TP_ACTUAL_TRACK
        self.m.write(base + 16, bytes([0]))
        self.m.write(base, bytes([track]))

    def workspace(self, number: int) -> bytes:
        return bytes(self.u.r.sd.files[f"Workspace/patterns/pattern_{number:02d}.mtp"])[TRACKS_AT:]


def line(s: dict) -> list[model.Step]:
    t, _ = model.generate(s["seed"], s["type"], s["density"], s["variations"], s["length"], s["carry"])
    return model.steps(t, ROOT, CHROMATIC, s["pitch"], s["shift"])


def want_step(x: model.Step, before: tuple, instr: int) -> tuple:
    """What Acid Fill writes on a step: (note, instrument, fx[0], fx[1], volume, micromove) as the pattern holds
    them. FX 1 (fx[1]) is Volume, FX 2 (fx[0]) Glide or Gate. A rest keeps its instrument and its FX but those
    Acid Fill writes."""
    note, ins, f0t, f0v, f1t, f1v, vol, mm = before
    if x.note >= 0:
        fx2 = (FX_GLIDE, GLIDE_VALUE) if x.glide else ((FX_GATE, x.gate) if x.gate >= 0 else (0, 0))
        return (x.note, instr, fx2, (FX_VOLUME, x.volume), -1, -1)
    if x.note == model.NOTE_OFF:
        return (x.note, ins, (0, 0), (0, 0), -1, -1)
    kept = [(t, v) if t not in (2, FX_VOLUME, FX_GLIDE, FX_GATE) else (0, 0) for t, v in ((f0t, f0v), (f1t, f1v))]
    return (-1, ins, kept[0], kept[1], -1, -1)


def region_bad(a: Acid, now: bytes, before: bytes, track: int, first: int, count: int, instr: int,
               steps: list[model.Step]) -> list[str]:
    bad = []
    for i in range(count):
        got = a.step(now, track, first + i)
        want = want_step(steps[i % len(steps)], a.step(before, track, first + i), instr)
        got = (got[0], got[1], (got[2], got[3]), (got[4], got[5]), got[6], got[7])
        if got != want:
            bad.append(f"track {track} step {first + i}: {got}, want {want}")
    return bad


def outside_bad(a: Acid, now: bytes, before: bytes, inside) -> list[tuple]:
    out = []
    for t in range(16):
        for s in range(128):
            if not inside(t, s) and a.step(now, t, s) != a.step(before, t, s):
                out.append((t, s))
    return out


def shown(a: Acid) -> dict:
    """The labels' texts by column (0-7)"""
    f = a.u.r.shoot()
    cols: dict[int, list[str]] = {}
    for x, y, _, t, _ in f.texts:
        if LABELS[1] <= y < LABELS[3]:
            cols.setdefault(int(x) // 100, []).append(t)
    return cols


def run(axf: Path, source: Path) -> None:
    name = "AC1 Acid"
    with tempfile.TemporaryDirectory() as tmp:
        folder = projects.make(source, Path(tmp), name, 0x40, [(0, 1, switches(ACIDFILL))])
        a = Acid(axf, folder, name)
    m, u = a.m, a.u
    check(a.ok, "the project opens on the Pattern screen")
    if not check(a.opened != 0 and a.settings != 0, "Acid Fill's screen is in the image"):
        return
    a.tap(SONG)
    a.tap(PATTERN)
    a.settle()
    original = a.pattern()
    m.write(m.addr("mtProject") + LAST_INSTRUMENT, bytes([SYNTH1]))

    # 1. the cursor's whole track
    a.no_selection(0)
    if not check(a.open(), "the Acid Fill button opens it on the cursor's track", str(a.m.r8(a.editor + FILL_STATE))):
        return
    s = a.read_settings()
    check(s["length"] == 0x40, "Length starts at the region's length (the whole track, 0x40)", str(s["length"]))
    now = a.pattern()
    bad = region_bad(a, now, original, 0, 0, 0x40, SYNTH1, line(s))
    check(not bad, "the region holds the line for the settings at once (notes, Volume, Gate, Glide, OFF)",
          "; ".join(bad[:4]))
    check(not outside_bad(a, now, original, lambda t, st: t == 0), "nothing outside the track changes")
    cols = shown(a)
    check(TYPES[s["type"]] in cols.get(1, []) and str(s["density"]) in cols.get(2, []) and
          str(s["length"]) in cols.get(4, []), "the labels show Type, Density and Length", str(cols))
    check({"Generate"} <= set(cols.get(0, [])) and "Cancel" in cols.get(6, []) and "Fill" in cols.get(7, []),
          "Generate, Cancel and Fill are on buttons 0, 6 and 7", str(cols))

    # 2. Generate
    old = s
    _, carry_out = model.generate(old["seed"], old["type"], old["density"], old["variations"], old["length"],
                                  old["carry"])
    m.write(a.settings + 6, bytes([3]))                        # Pitch +3, which Generate puts back to 0
    a.tap(BUTTON[0])
    a.settle()
    s = a.read_settings()
    check(s["seed"] != old["seed"] and s["pitch"] == 0 and s["carry"] == carry_out,
          "Generate: a new seed, Pitch 0, the old settings' carry-out as the carry-in",
          f"seed {old['seed']} -> {s['seed']}, pitch {s['pitch']}, carry {s['carry']} want {carry_out}")
    bad = region_bad(a, a.pattern(), original, 0, 0, 0x40, SYNTH1, line(s))
    check(not bad, "after Generate the region holds the new line", "; ".join(bad[:4]))

    # 3. Density, Length, Pitch/Shift
    a.tap(BUTTON[2])                                           # the frame to Density
    before_density = s["density"]
    u.jog(-5)
    a.settle()
    s = a.read_settings()
    bad = region_bad(a, a.pattern(), original, 0, 0, 0x40, SYNTH1, line(s))
    check(s["density"] == before_density - 5 and not bad, "a jog on Density rewrites the preview",
          f"density {s['density']}; " + "; ".join(bad[:4]))
    check(str(s["density"]) in shown(a).get(2, []), "Density's label shows the new value", str(shown(a).get(2)))
    a.tap(BUTTON[4])
    u.jog(-(0x40 - 12))                                        # Length 12 in a 0x40 region: the line repeats
    a.settle()
    s = a.read_settings()
    bad = region_bad(a, a.pattern(), original, 0, 0, 0x40, SYNTH1, line(s))
    check(s["length"] == 12 and not bad, "Length 12 repeats the line over the 0x40 steps",
          f"length {s['length']}; " + "; ".join(bad[:4]))
    a.tap(BUTTON[5])                                           # the frame to Pitch
    u.jog(2)
    a.settle()
    s = a.read_settings()
    check(s["pitch"] == 2 and s["shift"] == 0, "button 5, then the jog: Pitch", str(s))
    check(any("Pitch" in t for t in shown(a).get(5, [])), "the label names Pitch", str(shown(a).get(5)))
    a.tap(BUTTON[5])                                           # again: Shift
    u.jog(3)
    a.settle()
    s = a.read_settings()
    check(s["pitch"] == 2 and s["shift"] == 3, "button 5 again, then the jog: Shift", str(s))
    check(any("Shift" in t for t in shown(a).get(5, [])), "the label names Shift", str(shown(a).get(5)))
    bad = region_bad(a, a.pattern(), original, 0, 0, 0x40, SYNTH1, line(s))
    check(not bad, "Pitch and Shift rewrite the preview", "; ".join(bad[:4]))

    # 7. a pad and a MIDI note write no note
    a.tap(BUTTON[3])                                           # Variations
    u.pad(5)
    a.settle()
    s = a.read_settings()
    bad = region_bad(a, a.pattern(), original, 0, 0, 0x40, SYNTH1, line(s))
    check(s["variations"] == 5 and not bad, "a pad sets Variations and writes nothing but the line",
          f"variations {s['variations']}; " + "; ".join(bad[:4]))
    preview = a.pattern()
    for note in ("_ZN9Sequencer12handleNoteOnEhhas", "_ZN9Sequencer13handleNoteOffEhhhs"):
        m.call(m.addr("_Z13sendSelectionv"))
        m.call(m.addr(note), a.seq, OUTSIDE, 60, 100, 160)
        u.loops(8)
    m.call(m.addr("_ZN14cPatternEditor24moveCursorByStepParallelEv"), a.editor)
    u.loops(4)
    check(a.is_open() and a.pattern() == preview, "a MIDI note while open writes nothing")
    for key in (18, 19, 20, 21):                               # Note, Instrument, FX1, FX2: swallowed
        a.tap(key)
    a.settle()
    check(a.is_open() and a.pattern() == preview and m.r8(a.editor + FILL_STATE) == 3,
          "the four step keys change nothing while open")

    # 4. Cancel
    a.tap(BUTTON[6])
    a.settle()
    check(a.closed() and a.pattern() == original, "Cancel puts the steps back byte for byte")

    # 4. Fill, Undo
    check(a.open(), "it opens again")
    s = a.read_settings()
    check(s["shift"] < s["length"], "Shift stays inside Length", str(s))
    filled_want = line(s)
    a.tap(BUTTON[7])
    a.settle()
    filled = a.pattern()
    bad = region_bad(a, filled, original, 0, 0, 0x40, SYNTH1, filled_want)
    check(a.closed() and not bad, "Fill keeps the line for the settings shown", "; ".join(bad[:4]))
    a.undo()
    check(a.pattern() == original, "Undo after Fill puts the steps back in one go")

    # 1. an 8-step selection, and two tracks
    a.select(0, 0, 8, 15)
    check(a.open(), "it opens on an 8-step selection")
    s = a.read_settings()
    now = a.pattern()
    bad = region_bad(a, now, original, 0, 8, 8, SYNTH1, line(s))
    check(s["length"] == 8 and not bad, "8 steps: Length 8, the region holds the line", f"{s['length']} " + "; ".join(bad[:4]))
    check(not outside_bad(a, now, original, lambda t, st: t == 0 and 8 <= st <= 15), "nothing outside the selection")
    a.tap(BUTTON[6])
    a.settle()
    check(a.closed() and a.pattern() == original, "and Cancel puts it back")

    # 5. two tracks with a sample instrument as the last used one
    m.write(m.addr("mtProject") + LAST_INSTRUMENT, bytes([SAMPLE3]))
    a.select(1, 2, 0, 15)
    check(a.open(), "it opens on a two-track selection with a sample instrument last used")
    s = a.read_settings()
    now = a.pattern()
    for t in (1, 2):
        bad = region_bad(a, now, original, t, 0, 16, SAMPLE3, line(s))
        check(not bad, f"track {t + 1} gets the line, on the sample instrument", "; ".join(bad[:4]))
    check(not outside_bad(a, now, original, lambda t, st: t in (1, 2) and st <= 15), "nothing outside the selection")
    a.tap(BUTTON[7])
    a.settle()
    check(a.closed() and any(a.step(a.pattern(), 1, i)[0] >= 0 for i in range(16)), "Fill keeps it")
    a.undo()
    check(a.pattern() == original, "Undo takes it back")
    m.write(m.addr("mtProject") + LAST_INSTRUMENT, bytes([SYNTH1]))
    a.no_selection(0)

    # 6. leaving the screen
    check(a.open(), "it opens")
    a.tap(SONG)
    a.settle()
    check(a.closed() and a.pattern() == original, "leaving the screen closes it as Cancel")
    a.tap(PATTERN)
    a.settle()

    # 6. an autosave while open: the file gets the pattern without the preview
    check(a.open(), "it opens for the autosave")
    m.call(m.addr("_ZN12cFileManager29setActualPatternStructChangedEv"), a.fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), a.fm, max_insns=2_000_000_000)
    check(a.workspace(1)[:16 * TRACK_BYTES] == original[:16 * TRACK_BYTES],
          "an autosave while open writes the pattern without the preview")
    check(a.is_open(), "and leaves Acid Fill open")
    a.tap(BUTTON[6])
    a.settle()

    # 6. a pattern switch while open (a MIDI Program Change while stopped)
    check(a.open(), "it opens for the pattern switch")
    m.call(m.addr("_ZN12cFileManager29setActualPatternStructChangedEv"), a.fm)
    m.call(m.addr("_ZN9Sequencer27requestStoppedPatternSwitchEh"), a.seq, 2)
    u.loops(40)
    check(a.number() == 2 and a.closed(), "a pattern switch closes it", f"pattern {a.number()}")
    check(a.workspace(1)[:16 * TRACK_BYTES] == original[:16 * TRACK_BYTES], "pattern 1's file has no preview")
    if "Workspace/patterns/pattern_02.mtp" in a.u.r.sd.files:     # a pattern with no file starts empty
        check(a.pattern()[:16 * TRACK_BYTES] == a.workspace(2)[:16 * TRACK_BYTES], "pattern 2 is its file")
    else:
        check(all(a.step(a.pattern(), t, i)[0] == -1 for t in range(16) for i in range(128)),
              "pattern 2, which has no file, is empty")
    check(len(u.r.failures) == 0, "no assert and no failed malloc", str(u.r.failures[-2:]))


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    if not my_settings.MODS["ACID_FILL"]:
        print("skip: my-settings.h leaves Acid Fill out")
        return 0
    run(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
