# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Checks the TimeSting model (acidfill_model.py) against clips exported from the device.

The clips: one .mid file per Generation Type, in file-name order (0017_STING.mid = Type 0 RANDOM ...
0032_STING.mid = Type 15 xACIDx), made with Density 16, Length 16, Note Variations 0, Pitch 0. Each holds
the 16 steps and the loop's step 1 again at step 16 (ignored). A step is a 16th note (ppq / 4 ticks).

Per Type it prints, for the clip and for the model:
- odd: on the odd steps (1, 3, ... 15, from 0), the most that share one pitch class (Type 8 up: the
  home note N), and for the model the share of lines where all 8 do;
- the shares of rests, 80s and 110s among the 16 steps;
- the shares of each gate among the notes, a note's length read back to TimeSting's gate (it plays
  (gate + 5) / 127 of a step: 30 ~ 28 %, 70 ~ 59 %, 100 ~ 83 %, 127 ~ 104 %).

The model's numbers are averages over 1,000 runs of 16 Generates in a row, starting with an empty
`zl group`: "same" repeats the clip's Type 16 times; "in order" runs Types 0-15 once each, as if the
clips were made in one pass, and gives the odd-step numbers only.

    python3 tools/docs/acidfill_clips.py ~/Projects/tracker/sting-clips

The clip folder isn't in the repo: the user's 16 clips, exported from TimeSting on the device. It ran on
2026-12-20 and settled the design's Open question 1.
"""
from __future__ import annotations

import sys
from pathlib import Path

from acidfill_model import generate

NAMES = ["RANDOM", "xANDOM", "RxNDOM", "RAxDOM", "RANxOM", "RANDxM", "RANDOx", "AANDxO", "ACNxOM", "ACxEOM",
         "AxEEOM", "xACEOM", "AxCEEM", "AAxIEM", "AACxxx", "xACIDx"]
RUNS, IN_A_ROW = 1000, 16
GATES = (30, 70, 100, 127)


def read_notes(path: Path) -> tuple[int, list[tuple[int, int, int, int]]]:
    """A minimal SMF reader: (ticks per quarter, [(start tick, pitch, velocity, length in ticks)])"""
    b = path.read_bytes()
    if b[:4] != b"MThd":
        raise ValueError(f"{path}: not a MIDI file")
    head = int.from_bytes(b[4:8], "big")
    ppq = int.from_bytes(b[12:14], "big")
    i = 8 + head
    out = []
    while i + 8 <= len(b):
        kind, size = b[i:i + 4], int.from_bytes(b[i + 4:i + 8], "big")
        trk, i = b[i + 8:i + 8 + size], i + 8 + size
        if kind != b"MTrk":
            continue
        j = t = status = 0
        on: dict[int, list[tuple[int, int]]] = {}

        def vlq() -> int:
            nonlocal j
            v = 0
            while True:
                c = trk[j]
                j += 1
                v = v << 7 | c & 0x7F
                if c < 0x80:
                    return v

        while j < len(trk):
            t += vlq()
            if trk[j] == 0xFF:                  # meta: type, length, data
                j += 2
                skip = vlq()
                j += skip
                continue
            if trk[j] in (0xF0, 0xF7):          # sysex
                j += 1
                skip = vlq()
                j += skip
                continue
            if trk[j] & 0x80:
                status = trk[j]
                j += 1
            kind_ = status & 0xF0
            if kind_ in (0xC0, 0xD0):
                j += 1
                continue
            d1, d2 = trk[j], trk[j + 1]
            j += 2
            if kind_ == 0x90 and d2 > 0:
                on.setdefault(d1, []).append((t, d2))
            elif kind_ in (0x80, 0x90) and on.get(d1):
                t0, v = on[d1].pop(0)
                out.append((t0, d1, v, t - t0))
    return ppq, sorted(out)


def gate_of(percent: float) -> int:
    """A note's length, as % of a step, back to TimeSting's gate"""
    if percent < 45:
        return 30
    if percent < 70:
        return 70
    if percent < 92:
        return 100
    return 127


def stats(lines: list[tuple[list, list, list]]) -> dict:
    """lines: per line, 16 (pitch class or None, velocity, gate or None)"""
    odd_sum = all8 = 0
    vel = {0: 0, 80: 0, 110: 0}
    gates = {g: 0 for g in GATES}
    for pcs, vels, gs in lines:
        counts: dict[int, int] = {}
        for k in range(1, 16, 2):
            if pcs[k] is not None:
                counts[pcs[k]] = counts.get(pcs[k], 0) + 1
        best = max(counts.values(), default=0)
        odd_sum += best
        all8 += best == 8
        for v in vels:
            vel[v] += 1
        for g in gs:
            if g is not None:
                gates[g] += 1
    n = len(lines)
    steps = 16 * n
    notes = sum(gates.values()) or 1
    return {"odd": odd_sum / n, "all8": all8 / n, "vel": {v: c / steps for v, c in vel.items()},
            "gate": {g: c / notes for g, c in gates.items()}}


def clip_line(path: Path) -> tuple[list, list, list]:
    ppq, notes = read_notes(path)
    step = ppq // 4
    pcs, vels, gs = [None] * 16, [0] * 16, [None] * 16
    for t0, pitch, v, ln in notes:
        k = round(t0 / step)
        if k >= 16:                             # the loop's step 1 again
            continue
        pcs[k], vels[k], gs[k] = pitch % 12, v, gate_of(100 * ln / step)
    return pcs, vels, gs


def model_line(t) -> tuple[list, list, list]:
    pcs = [None if v == 0 else n % 12 for n, v in zip(t.notes, t.vel)]   # octaves and +36 keep the class
    gs = [None if v == 0 else g for g, v in zip(t.gate, t.vel)]
    return pcs, list(t.vel), gs


def model_runs(types_of_run: list[int]) -> dict[int, list]:
    """RUNS runs of len(types_of_run) Generates, each with a new seed; the lines per Type"""
    by_type: dict[int, list] = {}
    seed = 1
    for _ in range(RUNS):
        carry: list[int] = []
        for ty in types_of_run:
            t, carry = generate(seed, ty, 16, 0, 16, carry)
            by_type.setdefault(ty, []).append(model_line(t))
            seed += 1
    return by_type


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "~/Projects/tracker/sting-clips").expanduser()
    files = sorted(folder.glob("*.mid"))
    if len(files) != 16:
        sys.exit(f"{folder}: expected 16 .mid files, found {len(files)}")
    in_order = model_runs(list(range(16)))
    clips_all, model_all = [], []
    print("Type          | odd steps on one pitch class        | rest / 80 / 110 %             "
          "| gate 30 / 70 / 100 / 127 % of notes")
    print("              | clip  same (all 8)  in order (all 8)| clip           model          "
          "| clip              model")
    for ty, f in enumerate(files):
        clip = stats([clip_line(f)])
        lines = []
        seed = 2                                # the same seeds for every Type
        for _ in range(RUNS):
            carry: list[int] = []
            for _ in range(IN_A_ROW):
                t, carry = generate(seed, ty, 16, 0, 16, carry)
                lines.append(model_line(t))
                seed += 1
        same = stats(lines)
        order = stats(in_order[ty])
        clips_all.append(clip_line(f))
        model_all += lines
        vel = lambda s: " ".join(f"{100 * s['vel'][v]:4.0f}" for v in (0, 80, 110))
        gate = lambda s: " ".join(f"{100 * s['gate'][g]:3.0f}" for g in GATES)
        print(f"{ty:2} {NAMES[ty]:7} {f.name[:4]} | {clip['odd']:4.0f}  {same['odd']:4.2f} ({100 * same['all8']:3.0f} %)"
              f"   {order['odd']:4.2f} ({100 * order['all8']:3.0f} %)  | {vel(clip)}  {vel(same)} "
              f"| {gate(clip)}   {gate(same)}")
    c, m = stats(clips_all), stats(model_all)
    print(f"{'all 16':15}|{'':37}| {' '.join(f'{100 * c['vel'][v]:4.1f}' for v in (0, 80, 110))}  "
          f"{' '.join(f'{100 * m['vel'][v]:4.1f}' for v in (0, 80, 110))} "
          f"| {' '.join(f'{100 * c['gate'][g]:4.1f}' for g in GATES)}   "
          f"{' '.join(f'{100 * m['gate'][g]:4.1f}' for g in GATES)}")


if __name__ == "__main__":
    main()
