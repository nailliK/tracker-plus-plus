#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Slice Weighted Random (wr2) on the real boot: the voices and the Sample Playback screen's page 3.

Usage: python tools/emu/test_wr2.py <mods.axf> <project folder> [--only SECTION] [--notes N]

The project given is only read. The test makes a copy with Slice Loop's test instruments (noise, so
the slice a voice plays can be found from what it plays: tools/emu/test_slicethru.py) and a mods.bin
with Weighted Random On and one group on the stereo RAM instrument (slot 11): master slice 1 at 60 %,
slice 2 at 30 %, slice 4 at 10 %; slice 3 in no group.

1. voices: notes on the master play slices 1, 2 and 4 in about those shares, never 3, and a stereo
   voice's two channels always start on the same slice. A member and an ungrouped slice play
   themselves; a Slice FX (S) plays its own slice; the mod Off plays the master; back-to-back notes
   with no note off (CE's stacked play) keep both channels on one slice.
2. screen: More from page 2 opens page 3 (Slice, Group, Add, Remove, Weight); Group, Add, Weight
   and Remove edit the group and store the record; More goes back to page 1; the frame's controls
   fit (no display-list overflow).

What doesn't run here: the pads' lights as seen, real time, the screen itself.
"""
import argparse
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import my_settings  # noqa: E402
import test_slicethru as sl  # noqa: E402
from test_slicethru import (BUTTON, DELETE, DOWN, INSTRUMENTS, RAM, Run, Screen, UP, channels,  # noqa: E402
                            joined, last)

WR2 = 19                                # Mod::wr2
RECORD = WR2 + 1
SWITCHES = "_ZN4mods8switchesE"
MASK = "_ZN4mods3wr29groupMaskE"
FX_SLICE = 25                           # FX_TYPE_SAMPLE_SLICE
FIRST = 24                              # FIRST_BEAT_SLICE_NOTE
MODS_MAGIC = b"MTP1"
GROUP = {0: 60, 1: 30, 3: 10}           # slice (0-based) -> weight; master 0
MASTER, FREE = 0, 2
RELEASE = 200                           # blocks after a note off (the template's release)
WINDOW = 96                             # samples matched to find a voice's slice

failures = 0


def check(ok, what, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + what + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        failures += 1


def mods_bin(on=True, group=GROUP, slot=RAM, master=MASTER):
    switches = bytearray(WR2 + 1)
    switches[WR2] = 1 if on else 0
    entries = b"".join(bytes([slot, s, master, w]) for s, w in sorted(group.items()))
    record = struct.pack("<H", len(group)) + entries
    records = [(0, 1, bytes(switches)), (RECORD, 1, record)]
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return MODS_MAGIC + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def records(data):
    if len(data) < 12 or data[:4] != MODS_MAGIC:
        return {}
    _, length, _crc = struct.unpack_from("<HHI", data, 4)
    payload, out, at = data[12:12 + length], {}, 0
    while at + 4 <= len(payload):
        rid, _v, size = struct.unpack_from("<BBH", payload, at)
        out[rid] = payload[at + 4:at + 4 + size]
        at += 4 + size
    return out


def make(source, out, **kw):
    project = sl.make_project(source, out)
    (project / "mods.bin").write_bytes(mods_bin(**kw))
    return project


class Voices(Run):
    def slice_of(self, out, data):
        """The slice (0-based) the voice started on, or None. CE starts a slice at a zero crossing near
        it and interpolates (the pitch isn't exactly 1), so this finds, near each slice's start, where
        the voice's first samples lie between the sample's neighbouring frames; noise fits only there."""
        import numpy as np
        while out and out[0] is None:   # the blocks before the voice starts
            out = out[1:]
        if len(out) < WINDOW or None in out[:WINDOW]:
            return None
        o = np.array(out[:WINDOW], dtype=np.int64)
        d = np.array(data, dtype=np.int64)
        best, best_fit = None, 0.0
        for k, near in enumerate(INSTRUMENTS[RAM][5]):
            lo, hi = max(0, near - 2000), min(len(d) - WINDOW - 2, near + 2000)
            if hi <= lo:
                continue
            idx = np.arange(lo, hi)[:, None] + np.arange(WINDOW)[None, :]
            a = np.minimum(np.minimum(d[np.maximum(idx - 1, 0)], d[idx]), d[idx + 1]) - 1
            b = np.maximum(np.maximum(d[np.maximum(idx - 1, 0)], d[idx]), d[idx + 1]) + 1
            fit = ((o >= a) & (o <= b)).mean(axis=1).max()
            if fit > best_fit:
                best, best_fit = k, fit
        return best if best_fit >= 0.9 else None

    def note(self, slot, slice_, fx=None, blocks=3, off=True):
        """(left slice, right slice) a note on slice_ starts on"""
        # the step's FX go in the note on, as the sequencer sends them (noteOn applies them itself)
        v = self.play(0, slot, FIRST + slice_, blocks, fx=fx or (0, 0))
        data = channels(slot)
        if self.headroom():             # CE halves the voice's blocks with the project's Headroom on
            data = [[x >> 1 for x in c] for c in data]
        got = tuple(self.slice_of(joined(b), d) for b, d in zip(v, data))
        if off:
            self.note_off(0)
            self.blocks(RELEASE)        # the release ends: no stacked play holding the next note
        return got

    def set_mod(self, on):
        self.m.write(self.m.addr(SWITCHES) + WR2, bytes([1 if on else 0]))


def test_voices(axf, project, notes):
    print("-- voices --")
    r = Voices(axf, project, name="WR test")
    check(r.m.r8(r.m.addr(SWITCHES) + WR2) == 1, "the project's mods.bin turns Weighted Random On")
    mask = struct.unpack("<II", r.m.read(r.m.addr(MASK), 8))
    check(mask[0] == 1 << RAM and mask[1] == 0, f"groupMask has slot {RAM + 1} only ({mask})")

    counts, split = {}, 0
    for _ in range(notes):
        left, right = r.note(RAM, MASTER)
        counts[left] = counts.get(left, 0) + 1
        split += left != right
    print(f"   {notes} notes on the master: " + ", ".join(f"slice {k + 1 if k is not None else '?'}: {n}"
                                                       for k, n in sorted(counts.items(), key=str)))
    check(None not in counts, "every note's slice found in what the voice played")
    check(FREE not in counts, "slice 3 (no group) never drawn")
    check(set(counts) <= set(GROUP), "only the group's slices drawn")
    check(split == 0, f"both channels start on the same slice ({split} split)")
    for s, w in GROUP.items():
        share = counts.get(s, 0) / notes
        # binomial: 4 standard deviations either side
        sd = (w / 100 * (1 - w / 100) / notes) ** 0.5
        check(abs(share - w / 100) <= 4 * sd + 0.01, f"slice {s + 1}: {share:.0%} for a weight of {w} %")

    check(all(r.note(RAM, 1) == (1, 1) for _ in range(10)), "a member plays itself")
    check(all(r.note(RAM, FREE) == (FREE, FREE) for _ in range(10)), "an ungrouped slice plays itself")
    check(all(r.note(RAM, MASTER, fx=(FX_SLICE, 2)) == (2, 2) for _ in range(10)),
          "a Slice FX plays its slice, not a drawn one")
    r.set_mod(False)
    check(all(r.note(RAM, MASTER) == (MASTER, MASTER) for _ in range(10)), "the mod Off: the master plays")
    r.set_mod(True)

    # Back to back, no note off: CE's stacked play holds the note until the old one has faded.
    stacked_split, seen = 0, set()
    for _ in range(20):
        left, right = r.note(RAM, MASTER, blocks=6, off=False)
        seen.add(left)
        stacked_split += left != right
    r.note_off(0)
    r.blocks(12)
    check(stacked_split == 0, f"stacked notes: both channels on one slice ({stacked_split} split, {seen})")
    check(not r.r.failures, f"no failures: {r.r.failures[:4]}")


def test_screen(axf, project):
    print("-- screen --")
    s = Screen(axf, project)
    s.set_mod = lambda on: s.m.write(s.m.addr(SWITCHES) + WR2, bytes([1 if on else 0]))
    page1 = s.open_page2(RAM)
    names = {}
    for e in page1:
        if e[0] == "text" and e[2] in ("Slice", "Adjust", "Add", "Remove", "Zoom"):
            names.setdefault(e[2], e[1])
    handles = [names.get(n) for n in ("Slice", "Adjust", "Add", "Remove", "Zoom")]
    check(None not in handles, f"page 1's labels found ({handles})")
    s.log = []
    s.keys([BUTTON[5]])                     # page 2 -> page 3
    texts = [last(s.log, "text", h) for h in handles]
    check(texts == ["Slice", "Group", "Add", "Remove", "Weight"], f"page 3's labels: {texts}")
    check(s.m.r32(s.overflows) == 0, "page 3 draws: no display-list overflow")
    nbytes = s.frame_bytes()
    check(nbytes <= 8172, f"page 3's frame: {nbytes} bytes of controls, under 8,172")

    def value(i):
        return last(s.log, "text2", handles[i])

    def workspace_record():
        # the project's mods.bin as it would be written now: its header is made at finalize()
        s.m.call(s.m.addr("_ZN4mods5Store8finalizeEv"), s.m.addr("_ZN4mods12_GLOBAL__N_112projectStoreE"),
                 max_insns=5_000_000)
        return records(bytes(s.m.read(s.m.addr("_ZN4mods12_GLOBAL__N_113projectBufferE"), 10496)))

    # The project's group: slice 1 is its master; Remove on it takes the whole group.
    s.m.write(s.project + RAM * sl.INSTRUMENT_SIZE + sl.SELECTED_SLICE, bytes([MASTER]))
    s.keys([BUTTON[0]])
    check(value(1) == "Master" and value(3) == "Group" and value(4) == "60%",
          f"slice 1: Master, Remove Group, 60 % ({value(1)}, {value(3)}, {value(4)})")
    s.keys([BUTTON[3]])
    check(value(1) == "-", f"Remove on the master: no group ({value(1)})")
    check(RECORD not in workspace_record(), "and no record left, with no groups")

    # The pad for slice 3 (index 2), then Group: a new group with it as master.
    s.m.write(s.project + RAM * sl.INSTRUMENT_SIZE + sl.SELECTED_SLICE, bytes([2]))
    s.keys([BUTTON[1]])
    check(value(1) == "Edit 3", f"Group on slice 3: editing its new group ({value(1)})")
    check(value(4) == "100%", f"the master alone at 100 % ({value(4)})")
    # Slice 4 joins it.
    s.m.write(s.project + RAM * sl.INSTRUMENT_SIZE + sl.SELECTED_SLICE, bytes([3]))
    s.keys([BUTTON[0]])                     # refresh the values for the slice now selected
    check(value(2) == "to 3", f"Add offers slice 3's group ({value(2)})")
    s.keys([BUTTON[2]])
    check(value(4) == "10%", f"Add: slice 4 at 10 % ({value(4)})")
    s.keys([BUTTON[4], UP, UP, UP])
    check(value(4) == "13%", f"Weight Up x3: 13 % ({value(4)})")
    rec = workspace_record().get(RECORD)
    groups = {} if rec is None else {(e[0], e[1]): (e[2], e[3]) for e in
                                     (rec[2 + 4 * k:6 + 4 * k] for k in range(rec[0] | rec[1] << 8))}
    check(groups.get((RAM, 2)) == (2, 87) and groups.get((RAM, 3)) == (2, 13),
          f"the record holds the new group, 87/13 ({groups})")
    s.keys([DOWN])
    check(value(4) == "12%", f"Down: 12 % ({value(4)})")
    s.keys([BUTTON[1]])
    check(value(1) == "In 3", f"Group again ends editing; slice 4 shows its group ({value(1)})")
    s.keys([DELETE])
    check(value(3) == "-" and value(1) == "-", f"Delete removes slice 4 ({value(1)}, {value(3)})")
    s.m.write(s.project + RAM * sl.INSTRUMENT_SIZE + sl.SELECTED_SLICE, bytes([2]))
    s.keys([BUTTON[0], BUTTON[3]])
    check(value(1) == "-", f"Remove on a master takes its group ({value(1)})")
    rec = workspace_record().get(RECORD)
    left = [] if rec is None else [tuple(rec[2 + 4 * k:6 + 4 * k]) for k in range(rec[0] | rec[1] << 8)]
    check(not left, f"the record lost slice 3's group ({left})")

    s.log = []
    s.keys([BUTTON[5]])                     # page 3 -> page 1
    check(last(s.log, "text", handles[1]) == "Adjust", "More from page 3: page 1")
    check(s.m.r32(s.overflows) == 0 and not s.r.failures, f"no overflow, no failures: {s.r.failures[:4]}")

    off = Screen(axf, project)
    off.m.write(off.m.addr(SWITCHES) + WR2, b"\0")
    off.open_page2(RAM)
    off.log = []
    off.keys([BUTTON[5]])
    check(last(off.log, "text", handles[1]) == "Adjust", "the mod Off: More from page 2 goes to page 1")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mods", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("--only")
    ap.add_argument("--notes", type=int, default=200)
    args = ap.parse_args()
    if not my_settings.MODS["WEIGHTED_RANDOM"]:
        print("skip: my-settings.h leaves Weighted Random out")
        return 0
    temp = Path(tempfile.mkdtemp(prefix="mt_wr2_"))
    try:
        project = make(args.project, temp / "WR test")
        sections = {"voices": lambda: test_voices(args.mods, project, args.notes),
                    "screen": lambda: test_screen(args.mods, project)}
        for name, fn in sections.items():
            if not args.only or args.only == name:
                fn()
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    total = failures + sl.failures
    print("failures:", total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
