# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Acid Fill's rules (docs/mt/ACIDFILL_DESIGN.md) on plain numbers: the reference the firmware
(core/mods/acidfill.cpp) is checked against, through the vectors acidfill_vectors.py writes.

The generator is a port of Skinnerbox's TimeSting (Time & Timbre pack, Max for Live), read from the
device's own patch: the `p STING CORE` subpatcher (with `p variations`) builds the tables, `p MIDIOUT`
plays them. Every number below was re-read from that patch (2026-12-20); where the spec says otherwise,
a comment says so.

Max facts used: `random N` gives 0..N-1, here `next() % N`; `uzi N` counts 1..N; `scale a b c d` with
int arguments is int(c + (x-a)*(d-c)/(b-a)), which for the non-negative values here is the integer
c + (x-a)*(d-c)//(b-a); `random 100 -> < t` is a test that is true with odds t/100; `zl group N`
collects values and outputs every N, keeping the rest.

Port rulings (the SDD ledger): the device's one-step trigger/fan-out lags and the off-by-one row of
its variations are ignored (they don't change any step's odds). Everything else is integer maths, so
the C++ port can match this model exactly. The only float in the device (the gate table's exponent)
is a fixed table here.

RNG: xorshift32 and seedStart exactly as core/mods/arpfill.cpp. Each table draws from its own stream
(see `streams`), so changing Type, Note Variations or Density with the same seed keeps the other
tables: the same Generate seen through other settings, as on the device, where Density only picks
another of the 16 rows it already built.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# ---- RNG ------------------------------------------------------------------------------------------------


def seed_start(seed: int) -> int:
    """arpfill.cpp's seedStart (its argument is a uint16_t there)"""
    seed &= 0xFFFF
    if seed <= 1:
        return 1
    x = (seed * 0x9E3779B1) & 0xFFFFFFFF
    x ^= x >> 16
    return x or 1


class Xorshift32:
    """xorshift32, as arpfill.cpp's nextRandom"""

    def __init__(self, seed: int):
        self.x = seed & 0xFFFFFFFF or 1

    def next(self) -> int:
        x = self.x
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        self.x = x
        return x

    def below(self, n: int) -> int:
        """Max's `random n`"""
        return self.next() % n


# One stream per table, in this order. Stream k starts at seedStart(seed) + k * 0x9E3779B1 (mod 2^32;
# 0 becomes 1).
NOTES, VARIATIONS, VELOCITY, GATE, OCTAVE = range(5)


def streams(seed: int) -> list[Xorshift32]:
    base = seed_start(seed)
    return [Xorshift32((base + k * 0x9E3779B1) & 0xFFFFFFFF) for k in range(5)]


# ---- the device's numbers ------------------------------------------------------------------------------

ROWS = 16           # one row per Density value, 1-16
NOTE_VALUES = 13    # `random 13`: 0-12, an octave including its top
STEP_VALUES = 16    # the Type pairs' step numbers: `random 16` + 1, 1-16, whatever the length
MAX_LENGTH = 128    # the Tracker's longest pattern

# Velocity, row r (1-16): `scale 1 16 5 90` and `scale 1 16 10 80` feed the two `< 50` tests


def vel_t1(r: int) -> int:
    return 5 + (r - 1) * 85 // 15


def vel_t2(r: int) -> int:
    return 10 + (r - 1) * 70 // 15


VEL_BY_SUM = (0, 80, 110)   # `sel 0 1 2` -> 0 (a rest), 80, 110 (an accent)

# Gate, row r (1-16, from uzi, into `scale 0 15 ...`: row 16 goes past the range's top, as on the device)


def gate_a(r: int) -> int:
    """`scale 0 15 5 50`"""
    return 5 + r * 45 // 15


# `scale 0 15 10 40 1.2`: c + (d-c)*((x-a)/(b-a))**e = 10 + 30*(r/15)**1.2, truncated by the `< 50`
# int inlet it feeds. A fixed table, so the port needs no pow(); gate_b_formula checks it.
GATE_B = (11, 12, 14, 16, 18, 19, 22, 24, 26, 28, 30, 32, 35, 37, 40, 42)


def gate_b(r: int) -> int:
    return GATE_B[r - 1]


def gate_b_formula(r: int) -> int:
    return int(10 + 30 * (r / 15) ** 1.2)


GATE_BY_SUM = (30, 70, 127)  # `sel 0 1 2` -> 30, 70, 127
FIRST_GATES = (100, 70)      # `random 2` -> `sel 0 1`: 0 -> 100, 1 -> 70; step 1 of every row


def oct_t(r: int) -> int:
    """`scale 0 15 10 30`"""
    return 10 + r * 20 // 15


# ---- generate -------------------------------------------------------------------------------------------


@dataclass
class Tables:
    notes: list[int] = field(default_factory=list)   # 0-16: 0-12 note values, 1-16 also as Type's step numbers
    vel: list[int] = field(default_factory=list)     # 0 (rest), 80, 110
    gate: list[int] = field(default_factory=list)    # 30, 70, 100 (step 1 only), 127
    oct: list[int] = field(default_factory=list)     # -2..+2 octaves


def half_up_div(a: int, b: int) -> int:
    """round(a / b), halves up, for a >= 0, b > 0"""
    return (2 * a + b) // (2 * b)


def line_length(length: int) -> int:
    """How many steps a row has: TimeSting's 16 up to Length 16 (the first Length are used), else Length"""
    return max(16, length)


def notes(rnd: Xorshift32, type_: int, length: int, carry: list[int]) -> tuple[list[int], list[int]]:
    """The line and the `zl group` leftovers.

    Patch: `t b b b b b` fires right to left: `uzi 16` -> `random 13` -> `zl group 16`; then the home note
    N = `random 13` (pack's cold inlet); then `uzi` (its count set by Generation Type 0-15; 0 sends none)
    -> `random 16` -> `+ 1` -> `pack i i` with N -> the same `zl group 16`; then `zl reg` sends the last
    list the group put out. The group is never cleared, so its leftovers stay for the next Generate.

    Any length: past 16 the group and the random notes are L long and Type adds round(Type*L/16) pairs.
    Leftovers are pushed first, one value at a time, so a carry from a longer line is used up in whole
    groups before the new values.
    """
    size = line_length(length)
    pairs = type_ if length <= 16 else half_up_div(type_ * length, 16)
    group: list[int] = []
    line: list[int] = []

    def push(v: int) -> None:
        nonlocal line
        group.append(v)
        if len(group) == size:
            line = list(group)
            group.clear()

    for v in carry:
        push(v)
    for _ in range(size):
        push(rnd.below(NOTE_VALUES))
    home = rnd.below(NOTE_VALUES)
    for _ in range(pairs):
        push(rnd.below(STEP_VALUES) + 1)
        push(home)
    # at least `size` values went in, so `line` is set
    return line, list(group)


def variations(rnd: Xorshift32, line: list[int], amount: int, length: int) -> list[list[int]]:
    """`p variations`: each row 1-16 is a copy of the line with `amount` substitutions `nsub row (random 16
    + 1) (random 13)` (coll's positions count from 1). The device applies a row's substitutions to the row
    before (the off-by-one row): ruled out. Past 16 steps: round(amount*L/16) at random L + 1."""
    size = len(line)
    count = amount if length <= 16 else half_up_div(amount * length, 16)
    rows = []
    for _ in range(ROWS):
        row = list(line)
        for _ in range(count):
            at = rnd.below(size)            # (random size) + 1, 1-based
            row[at] = rnd.below(NOTE_VALUES)
        rows.append(row)
    return rows


def velocity(rnd: Xorshift32, r: int, size: int) -> list[int]:
    """Row r: per step two tests (`random 100 < t2`, then `random 100 < t1`), their sum 0/1/2 -> 0/80/110.
    Then step 1: rows 1-15 get a rest when `random 10 > 7` (20 %), else `random 2` -> 80 or 110; row 16's
    step 1 is always `random 2` -> 80 or 110 (the uzi's done outlet writes it after the loop)."""
    t1, t2 = vel_t1(r), vel_t2(r)
    out = []
    for _ in range(size):
        a = rnd.below(100) < t2
        b = rnd.below(100) < t1
        out.append(VEL_BY_SUM[a + b])
    if r < ROWS and rnd.below(10) > 7:
        out[0] = 0
    else:
        out[0] = (80, 110)[rnd.below(2)]
    return out


def gate(rnd: Xorshift32, size: int) -> list[list[int]]:
    """All 16 rows (they share a `zl group`, so they are built together).

    One first-step gate for the whole Generate: `random 2` -> 100 or 70. Then rows 1-16 in turn: per
    step two tests (`random 100 < ga`, then `random 100 < gb`), their sum 0/1/2 -> 30/70/127, into a
    `zl group 15` (L - 1 past 16 steps). Each time the group outputs, the row being built is stored as
    [first-step gate, the group's values]; a later output in the same row overwrites it. The leftovers
    move on into the next row. Every row gets at least one output, as it puts in one more value than
    the group holds.

    Ruling: the group starts empty on every Generate and what is left after row 16 is dropped. (The
    device never clears it, so on the device they reach the next Generate's row 1.)
    """
    first = FIRST_GATES[rnd.below(2)]
    group: list[int] = []
    rows: list[list[int]] = []
    for r in range(1, ROWS + 1):
        ga, gb = gate_a(r), gate_b(r)
        row = None
        for _ in range(size):
            a = rnd.below(100) < ga
            b = rnd.below(100) < gb
            group.append(GATE_BY_SUM[a + b])
            if len(group) == size - 1:
                row = [first] + group
                group = []
        assert row is not None
        rows.append(row)
    return rows


def octave(rnd: Xorshift32, r: int, size: int) -> list[int]:
    """Row r: per step (`random 3` - 1) x (`random 100 < t` + `random 100 < t`): -2..+2 octaves. The draws
    in `t b b b`'s order: random 3, then the two tests."""
    t = oct_t(r)
    out = []
    for _ in range(size):
        sign = rnd.below(3) - 1
        a = rnd.below(100) < t
        b = rnd.below(100) < t
        out.append(sign * (a + b))
    return out


def generate(seed: int, type_: int, density: int, variations_: int, length: int,
             carry: list[int]) -> tuple[Tables, list[int]]:
    """One Generate: the Density row (1-16) of the four tables, `length` steps (1-128), and the notes'
    `zl group` leftovers for the next Generate. All 16 rows are always drawn, so Density picks a row of the
    same Generate."""
    assert 0 <= type_ <= 15 and 1 <= density <= ROWS and 0 <= variations_ <= 16 and 1 <= length <= MAX_LENGTH
    rnd = streams(seed)
    size = line_length(length)
    line, left = notes(rnd[NOTES], type_, length, carry)
    note_rows = variations(rnd[VARIATIONS], line, variations_, length)
    vel_rows = [velocity(rnd[VELOCITY], r, size) for r in range(1, ROWS + 1)]
    gate_rows = gate(rnd[GATE], size)
    oct_rows = [octave(rnd[OCTAVE], r, size) for r in range(1, ROWS + 1)]
    d = density - 1
    t = Tables(note_rows[d][:length], vel_rows[d][:length], gate_rows[d][:length], oct_rows[d][:length])
    return t, left


# ---- to Tracker steps -----------------------------------------------------------------------------------

# core/source/scales.h, scaleDef: bit n = n semitones above the root (bit 0 is the root)
SCALE_DEF = [
    0b111111111111, 0b010110101101, 0b101010110101, 0b011010101101, 0b101011010101, 0b010111010101,
    0b010101101011, 0b010110101011, 0b010110110011, 0b011010110101, 0b101010101101, 0b100110101101,
    0b101110110101, 0b011010111101, 0b111010110101, 0b010011101001, 0b001010011101, 0b010010101001,
    0b001010010101, 0b100111001101, 0b011011001101, 0b101011010011, 0b010110101011, 0b010101010101,
    0b101101101101, 0b010101011011, 0b000110001101, 0b010010100011, 0b001010100101, 0b010001100011,
    0b101101101101, 0b001010001101, 0b011011010101, 0b100110110011, 0b010110110001, 0b100111001101,
    0b101010101011, 0b100110101011, 0b110101010011,
]

# Note value 0 is the root in TimeSting's register: MIDIOUT adds 36 (MIDI C2 in scientific pitch). The
# Tracker sends its note number as the MIDI note and names 0 "C0" (mtStructs.h mtNotes), so this is the
# Tracker's "C3" + the root's semitone.
BASE_NOTE = 36
NOTE_MIN, NOTE_MAX = 0, 127     # mtSequencer.h STEP_NOTE_MIN / STEP_NOTE_MAX
NOTE_EMPTY, NOTE_OFF = -1, -4   # STEP_NOTE_EMPTY, STEP_NOTE_OFF_DEFAULT
MICRO = 48                      # micro-steps in a step (mtSequencer.cpp)
VOLUME_FX = {110: 100, 80: 73}  # Volume FX, keeping 80 : 110 (80 * 100 / 110 = 72.7)


@dataclass
class Step:
    note: int = NOTE_EMPTY   # a Tracker note 0-127, NOTE_EMPTY or NOTE_OFF
    volume: int = -1         # the Volume FX value, or -1
    gate: int = -1           # the Gate Length FX value, or -1
    glide: bool = False      # a Glide FX


def scale_steps(mask: int) -> list[int]:
    return [i for i in range(12) if mask >> i & 1]


def floor_div(a: int, b: int) -> int:
    """a / b rounded down, also for negative a (C++'s / truncates: port it as this)"""
    return a // b


def note_for(value: int, octave_: int, root: int, mask: int, pitch: int) -> int:
    """Values 0-12 map evenly onto the scale's notes from the root up to the root an octave higher (degree =
    round(value * n / 12), halves up); 13-16 continue up the scale one note each. Pitch moves in scale steps
    (in Chromatic, n = 12, that is semitones, and value v is v semitones up: TimeSting exactly). Then the
    octave, then clamped into the Tracker's range."""
    steps = scale_steps(mask)
    n = len(steps)
    degree = half_up_div(value * n, 12) if value <= 12 else n + value - 12
    degree += pitch
    octs = floor_div(degree, n)
    semis = 12 * octs + steps[degree - octs * n]
    note = BASE_NOTE + root % 12 + semis + 12 * octave_
    return min(NOTE_MAX, max(NOTE_MIN, note))


def gate_fx_for(g: int) -> int:
    """TimeSting plays a note (g + 5) / 127 of a step (MIDIOUT: `+ 5` -> `scale 0 127 0 62.5` x 2, with
    62.5 ms set to half a step by `p TIME`). CE's Gate Length FX v ends a note v * 47 / 100 micro-steps
    after it starts: the smallest v that reaches the length, rounded to micro-steps (as arpfill's gateFxFor).
    30 -> 28, 70 -> 60, 100 -> 86."""
    want = min(half_up_div((g + 5) * MICRO, 127), MICRO - 1)
    v = 0
    while v * 47 // 100 < want:
        v += 1
    return v


def rotate(xs: list[int], shift: int) -> list[int]:
    """Shift to the right (later) by shift steps, as TimeSting's Shift Right (`zl rot`), within the line"""
    n = len(xs)
    s = shift % n
    return [xs[(i - s) % n] for i in range(n)]


def steps(tables: Tables, root: int, scale_mask: int, pitch: int, shift: int) -> list[Step]:
    """The line as Tracker steps (the spec's "How it becomes Tracker steps"):

    - a rest is empty, but the first rest after a note is an OFF; a gate-127 note holds through that first rest
      and the second consecutive rest gets the OFF;
    - a note gets Volume FX (110 -> 100, 80 -> 73) and, unless its gate is 127, Gate FX (gate_fx_for);
    - after a note with gate 127, the next step's note glides into it (Glide FX), or, when it is the same
      Tracker note, is a tie: the step is left empty and the held note goes on, with the tied step's gate
      deciding what happens after it;
    - a note needing Volume, Gate and Glide drops Gate (a step has two FX slots).

    The line wraps for OFFs only: the state at the end of the (rotated) line primes the start, so a rest at
    step 0 (or 1, after a held gate-127 note) ends a note still sounding from the line's end. The first step
    never glides or ties from the last: the first play-through has no preceding note.
    """
    n = len(tables.notes)
    notes_, vel, gate_, oct_ = (rotate(t, shift) for t in (tables.notes, tables.vel, tables.gate, tables.oct))
    out: list[Step] = []
    sounding = False    # a note (or a tie) is still sounding, unended
    held_note = -1
    held_gate = 0
    rests = 0           # consecutive rests since that note
    for p in range(2):  # pass 0 only primes the state from the line's end; pass 1 writes the steps
      for i in range(n):
        st = Step()
        if vel[i] == 0:
            if sounding and not (held_gate == 127 and rests == 0):
                st.note = NOTE_OFF
                sounding = False
            rests += 1
            # after gate 127 the note holds through the first rest (no OFF), but only the very next step can
            # glide or tie into it
            held_note = -1
            if p:
                out.append(st)
            continue
        note = note_for(notes_[i], oct_[i], root, scale_mask, pitch)
        from_127 = sounding and held_gate == 127 and held_note >= 0
        rests = 0
        if from_127 and note == held_note:
            held_gate = gate_[i]        # a tie: empty
            if p:
                out.append(st)
            continue
        st.note = note
        st.volume = VOLUME_FX[vel[i]]
        st.glide = from_127
        if gate_[i] != 127 and not st.glide:    # Volume is always there: with Glide, Gate is the one dropped
            st.gate = gate_fx_for(gate_[i])
        sounding, held_note, held_gate = True, note, gate_[i]
        if p:
            out.append(st)
      held_note = -1
    return out
