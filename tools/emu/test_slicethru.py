#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Slice Loop (slicethru) on the real boot: the voices, the Sample Playback screen and the import.

Usage: python tools/emu/test_slicethru.py <mods.axf> <plain CE.axf> <project folder> [--only SECTION]

docs/mt/SLICETHRU_PORT_PLAN.md. The project given is only read. The test makes a copy of it with four
instruments of its own in slots 11 to 14 (made of noise, so where a voice reads can be found from what
it plays), and no side files or mods.bin, then boots each firmware on it:

1. loop (mods build, the mod On): a note's voice, caught before the envelope, plays its slice to the
   sample's end and then the whole sample again and again, sample for sample, on both channels of a
   stereo instrument in RAM, on a streamed one (past its RAM head, where the slice's cache ends, with
   CE's stream told of each wrap) and on Slice mode. Loop turned Off mid-note ends at the sample's end;
   a note off ends the note.
2. ce: the same notes on plain CE, on the mods build with the mod Off and every Loop bit set, and with
   the mod On where no note may loop (Loop off, Play Thru off with Loop set, Reverse with Loop set):
   the same output, bit for bit.
3. screen: the Sample Playback screen's page 2 with the keys. The mod Off makes the same display calls
   as plain CE, which leaves the 5th button blank there. The mod On: "Loop" with Off or On, the keys
   move to it and toggle it, Loop On turns Play Thru On, Play Thru Off turns Loop Off, Delete turns it
   Off; the frame's controls fit (no display-list overflow).
4. import: the project as it is, with 1.2.0's slicethru.bin. Opening it turns the mod On, sets Play
   Thru in the instruments that had Thru and Loop where it was set, and saves the instruments.

What doesn't run here: real time (the stream keeping up on the card), the real card's sectors (the
stream reads through the file, as CE does without a cluster map), the screen itself.
"""
import argparse
import random
import shutil
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from boot_rig import BootRig  # noqa: E402
from make_masterfx_test_project import PROJECT_V16_SIZE, project_v16_to_v17, store_records  # noqa: E402
from test_templates import mt_name  # noqa: E402

SLICETHRU = 10                          # Mod::slicethru
SWITCHES = "_ZN4mods8switchesE"
LOOP_MASK = "_ZN4mods9slicethru8loopMaskE"
NOTE_ON = "_ZN12playerEngine6noteOnEhaahhhh"
NOTE_OFF = "_ZN12playerEngine7noteOffEa"
ENVELOPE = "_ZN15AudioPlayMemory14envelopeUpdateEP18audio_block_struct"
HEADROOM = "_ZN15AudioPlayMemory17isHeadroomEnabledE"
NOTIFY = "_ZN18VoiceStreamManager12notifyNoteOnEiimmmmhbfm"
SAMPLE_PLAY, PATTERN, LEFT, RIGHT, UP, DOWN, DELETE = 14, 22, 30, 32, 26, 31, 27
BUTTON = list(range(8))
BLOCK = 128
LOOP_EVERY = 4                          # a main loop every 4 blocks: the stream's reads are in it
FX_REVERSE = 26                         # FX_TYPE_REVERSE_PLAYBACK
FIRST_BEAT_SLICE_NOTE = 24
PLAY_MODE_LOOP_FORWARD, PLAY_MODE_SLICE, PLAY_MODE_BEAT_SLICE = 1, 4, 5

# strInstrument (372 bytes) after the .pti's 16-byte header; its CRC after it; then the sample, the
# left channel's frames and then the right's
PTI_HEADER, PTI_DATA = 16, 392
LENGTH, NAME3, PLAY_MODE, TUNE, FINE_TUNE, GLIDE = 44, 59, 60, 254, 255, 258
PLAY_THRU, SLICES, SLICE_NUMBER, SELECTED_SLICE, TUNE_RESAMPLE = 263, 264, 360, 361, 371
INSTRUMENT_SIZE = 372
SONG = 48 * INSTRUMENT_SIZE + 2
VALUES = (SONG + 256 + 3) & ~3
LAST_USED_INSTRUMENT = VALUES + 1       # strMtValues.lastUsedInstrument

# The test's instruments: slot (0-based), file, mode, frames, stereo, streamed, slice starts, Play Thru
RAM, STREAM, SLICE, NO_THRU = 10, 11, 12, 13
INSTRUMENTS = {
    RAM: ("11 SL RAM.pti", PLAY_MODE_BEAT_SLICE, 20000, True, False, (0, 5000, 10000, 15000), 1),
    STREAM: ("12 SL stream.pti", PLAY_MODE_BEAT_SLICE, 40000, True, True, (0, 10000, 20000, 34000), 1),
    SLICE: ("13 SL slice.pti", PLAY_MODE_SLICE, 20000, False, False, (0, 5000, 10000, 15000), 1),
    NO_THRU: ("14 SL no thru.pti", PLAY_MODE_BEAT_SLICE, 20000, False, False, (0, 5000, 10000, 15000), 0),
}
SELECTED = 2                            # Slice mode plays its selected slice

failures = 0


def check(ok, what, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + what + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        failures += 1


# -- the test project -------------------------------------------------------------------------------
def noise(seed, frames):
    rnd = random.Random(seed)
    return [rnd.randint(-20000, 20000) for _ in range(frames)]


def channels(slot):
    _file, _mode, frames, stereo, _stream, _starts, _thru = INSTRUMENTS[slot]
    left = noise(100 + slot, frames)
    return (left, noise(200 + slot, frames)) if stereo else (left,)


def pti(template, slot):
    _file, mode, frames, stereo, stream, starts, thru = INSTRUMENTS[slot]
    head = bytearray(template[:PTI_DATA])
    i = PTI_HEADER
    struct.pack_into("<I", head, i + LENGTH, frames)
    head[i + NAME3] = ord("S") if stream else 0
    head[i + PLAY_MODE] = mode
    head[i + TUNE] = head[i + FINE_TUNE] = head[i + TUNE_RESAMPLE] = 0
    struct.pack_into("<H", head, i + GLIDE, 0)
    head[i + PLAY_THRU] = thru
    for k in range(48):
        position = starts[k] * 65535 // frames if k < len(starts) else 0
        struct.pack_into("<H", head, i + SLICES + 2 * k, position)
    head[i + SLICE_NUMBER] = len(starts)
    head[i + SELECTED_SLICE] = SELECTED
    head[PTI_DATA - 4:PTI_DATA] = bytes(4)
    data = b"".join(struct.pack(f"<{frames}h", *c) for c in channels(slot))
    return bytes(head) + data


def make_project(source, out):
    """The source's patterns, patches and other instruments, with the test's in slots 11 to 14, and no
    mods.bin or side files: every mod Off as on a card that never had them."""
    shutil.copytree(source, out)
    for f in out.glob("*.bin"):
        f.unlink()
    instruments = out / "instruments"
    template = next(f for f in instruments.glob("*.pti")
                    if f.read_bytes()[PTI_HEADER + PLAY_MODE] == PLAY_MODE_BEAT_SLICE).read_bytes()
    for f in list(instruments.glob("*.pti")):
        if int(f.name.split()[0]) - 1 in INSTRUMENTS:
            f.unlink()
    for slot, spec in INSTRUMENTS.items():
        (instruments / spec[0]).write_bytes(pti(template, slot))
    return out


# -- the rig ----------------------------------------------------------------------------------------
class Run:
    def __init__(self, axf, project, name="SL test", card=None):
        r = self.r = BootRig(axf)
        m = self.m = r.m
        self.mods = SWITCHES in m.elf.symbols
        self.project = m.addr("mtProject")
        self.engines = m.addr("instrumentPlayer")
        self.engine_size = m.sym("instrumentPlayer").size // 8
        self.counts = {"pattern": 0, "play": 0}
        r.watch(m.addr("_ZN14cPatternEditor6updateEv"), lambda mm: self._count("pattern"))
        r.watch(m.addr("_ZN15cSamplePlayback6updateEv"), lambda mm: self._count("play"))
        self.capturing = False
        self.voice = {}                 # AudioPlayMemory* -> its blocks (128 samples, or None)
        r.watch(m.addr(ENVELOPE), self._envelope)
        self.notes = []                 # notifyNoteOn: (voice, instrument, start frame, play mode, slice cache)
        r.watch(m.addr(NOTIFY), lambda mm: self.notes.append(
            (mm.arg(1), mm.arg(2), mm.arg(3), mm.arg(7) & 0xFF, mm.arg(9))))
        r.card_from(project, name)
        if card is not None:
            card(r)
        r.boot()
        for _ in range(3000):
            self.loop_block()
            if self.counts["pattern"] > 5:
                break
        check(self.counts["pattern"] > 5, f"{Path(axf).name}: the project opens on the Pattern screen")

    def _count(self, name):
        self.counts[name] += 1

    def _envelope(self, mm):
        if not self.capturing:
            return
        this, block = mm.arg(0), mm.arg(1)
        data = struct.unpack(f"<{BLOCK}h", mm.read(block + 4, 2 * BLOCK)) if block else None
        self.voice.setdefault(this, []).append(data)

    def headroom(self):
        """CE halves every voice's block before its envelope while the project's Headroom is on
        (AudioPlayMemory::lowerVolume3dB, inlined in update(), so this rig can't catch the block before
        it): what the voice reads is then half the sample."""
        return self.m.r8(self.m.addr(HEADROOM)) != 0

    # -- time -----------------------------------------------------------------------------------
    def loop_block(self):
        self.r.loop()
        return self.r.interrupt()

    def blocks(self, n):
        out = []
        for i in range(n):
            if i % LOOP_EVERY == 0:
                self.r.loop()
            left, right = self.r.interrupt()
            out.append((left, right))
        return out

    def press(self, button):
        self.r.press(button)
        self.loop_block()
        self.r.release(button)
        self.loop_block()

    # -- the mod --------------------------------------------------------------------------------
    def set_mod(self, on):
        if self.mods:
            self.m.write(self.m.addr(SWITCHES) + SLICETHRU, bytes([1 if on else 0]))

    def set_loops(self, slots):
        if LOOP_MASK in self.m.elf.symbols:
            mask = sum(1 << s for s in slots)
            self.m.write(self.m.addr(LOOP_MASK), struct.pack("<II", mask & 0xFFFFFFFF, mask >> 32))

    def loops(self):
        lo, hi = struct.unpack("<II", self.m.read(self.m.addr(LOOP_MASK), 8))
        return lo | hi << 32

    def instrument(self, slot, offset):
        return self.m.r8(self.project + slot * INSTRUMENT_SIZE + offset)

    # -- notes ----------------------------------------------------------------------------------
    def engine(self, track):
        return self.engines + track * self.engine_size

    def note_on(self, track, slot, note, fx=(0, 0)):
        self.m.call(self.m.addr(NOTE_ON), self.engine(track), slot, note & 0xFF, 100, fx[0], fx[1], 0, 0,
                    max_insns=50_000_000)

    def note_off(self, track):
        self.m.call(self.m.addr(NOTE_OFF), self.engine(track), 0xFC, max_insns=50_000_000)

    def play(self, track, slot, note, n, fx=(0, 0)):
        """A note on the track, n blocks: each of the track's voices' blocks, joined (None: no block)"""
        self.voice = {}
        self.capturing = True
        self.note_on(track, slot, note, fx)
        self.blocks(n)
        self.capturing = False
        return self.voices(track)

    def voices(self, track):
        mine = sorted(a for a in self.voice if self.engine(track) <= a < self.engine(track + 1))
        return [self.voice[a] for a in mine]


def joined(blocks):
    out = []
    for b in blocks:
        out.extend(b if b is not None else [None] * BLOCK)
    return out


def follow(out, data, start, end, wraps_allowed):
    """Follows the voice's read position through data. CE's pitch at note 60 isn't exactly 1, so the
    voice interpolates: each sample has to lie between data[p] and data[p + 1] (just data[p] at the
    sample's last frame), p moving on by 1, 0 or 2 a sample. Past end it goes back to the sample's first
    frame (p - end) while wraps are allowed, and after that the voice has to be silent.
    Returns (ok, wraps, index of the first sample that doesn't fit)."""
    if not out or out[0] != data[start]:
        return False, 0, 0
    p, wraps = start, 0
    for k in range(1, len(out)):
        v = out[k]
        for step in (1, 0, 2):
            q = p + step
            wrapped = q >= end
            if wrapped:
                if wraps >= wraps_allowed:
                    rest = out[k:]
                    return all(x is None or x == 0 for x in rest), wraps, k
                q -= end
            if v is None:
                break
            a = data[q]
            b = data[q + 1] if q + 1 < end else a
            if min(a, b) <= v <= max(a, b):
                p = q
                wraps += wrapped
                break
        else:
            return False, wraps, k
        if v is None:
            return False, wraps, k
    return True, wraps, None


def start_of(out, data, near):
    """The frame the note started at: CE snaps a slice's start to a zero crossing near it."""
    for at in sorted(range(max(0, near - 2000), min(len(data), near + 2000)), key=lambda x: abs(x - near)):
        if data[at] == out[0] and follow(out[:64], data, at, len(data), 0)[0]:
            return at
    return None


def loops(out, data, near, end=None):
    """(ok, start, wraps, first bad index) for a looping voice"""
    start = start_of(out, data, near) if out and out[0] is not None else None
    if start is None:
        return False, None, 0, 0
    ok, wraps, at = follow(out, data, start, end or len(data), 10 ** 6)
    return ok, start, wraps, at


# -- 1. the loop ------------------------------------------------------------------------------------
def test_loop(mods_axf, project):
    print("-- loop --")
    run = Run(mods_axf, project)
    run.set_mod(True)
    run.set_loops([RAM, STREAM, SLICE])
    check(all(run.instrument(s, PLAY_THRU) == INSTRUMENTS[s][6] for s in INSTRUMENTS),
          "the instruments loaded with their Play Thru")
    half = run.headroom()
    data = {s: [[x >> 1 for x in c] if half else c for c in channels(s)] for s in INSTRUMENTS}
    starts = {s: INSTRUMENTS[s][5] for s in INSTRUMENTS}
    print(f"     (the project's Headroom is {'on: the voices play half the sample' if half else 'off'})")

    # RAM, stereo, slice 3 (index 2): 10,000 frames to the end, then 20,000 frames a pass
    voices = run.play(0, RAM, FIRST_BEAT_SLICE_NOTE + 2, 450)
    run.note_off(0)
    run.blocks(LOOP_EVERY)
    check(len(voices) == 2, f"RAM: two voices for a stereo instrument ({len(voices)})")
    for ch, blocks in enumerate(voices[:2]):
        ok, start, wraps, at = loops(joined(blocks), data[RAM][ch], starts[RAM][2])
        check(ok and wraps >= 2, f"RAM, channel {ch}: from the slice ({start}) to the sample's end, then the whole "
              f"sample, read for read, {wraps} wraps", f"first sample that doesn't fit: {at}")

    # streamed: its RAM head and the slice's cache, then the card, again after each wrap
    run.notes = []
    voices = run.play(1, STREAM, FIRST_BEAT_SLICE_NOTE + 3, 750)
    notes = list(run.notes)
    run.note_off(1)
    run.blocks(LOOP_EVERY)
    memory = run.project + run.m.sym("mtProject").size - 36 - 4 - 48 * 36      # sampleMemory[0]
    check(run.m.r8(memory + STREAM * 36 + 8) == 1, "the stream instrument is streamed")
    head = run.m.r32(memory + STREAM * 36 + 16)                                 # its preCacheFrames
    check(0 < head < starts[STREAM][3], f"its RAM head ({head} frames) ends before the slice's start, so the "
          "second pass reads frames from the card that the note's own stream never fetched")
    results = [loops(joined(b), data[STREAM][ch], starts[STREAM][3]) for ch, b in enumerate(voices[:2])]
    for ch, (ok, start, wraps, at) in enumerate(results):
        check(ok and wraps >= 2, f"streamed, channel {ch}: from the slice ({start}) to the end, then the whole "
              f"sample from RAM and the card, read for read, {wraps} wraps", f"first sample that doesn't fit: {at}")
    wraps = results[0][2] if results else 0
    at_wrap = [n for n in notes if n[1] == STREAM and n[2] == 0 and n[3] == PLAY_MODE_LOOP_FORWARD and n[4] == 0]
    # each wrap is told at the start of the next block, so one in the last block isn't told yet
    check(len(notes) == 1 + len(at_wrap) and wraps - 1 <= len(at_wrap) <= wraps,
          f"the stream told of the note and of each wrap, from frame 0: {len(notes)} calls, {len(at_wrap)} for "
          f"{wraps} wraps")
    check(bool(notes) and notes[0][4] > 0,
          f"the note itself read the slice's cache first ({notes[0][4] if notes else None} frames)")

    # Slice mode, mono, its selected slice
    voices = run.play(2, SLICE, 60, 450)
    run.note_off(2)
    run.blocks(LOOP_EVERY)
    ok, start, wraps, at = loops(joined(voices[0]), data[SLICE][0], starts[SLICE][SELECTED])
    check(ok and wraps >= 2, f"Slice mode: from the selected slice ({start}) to the end, then the whole sample, "
          f"{wraps} wraps", f"first sample that doesn't fit: {at}")

    # Loop Off after a wrap: the pass it's in ends at the sample's end
    run.voice = {}
    run.capturing = True
    run.note_on(0, RAM, FIRST_BEAT_SLICE_NOTE + 2)
    run.blocks(100)                                         # 10,000 + 2,800 frames: one wrap
    run.set_loops([STREAM, SLICE])
    run.blocks(250)
    run.capturing = False
    out = joined(run.voices(0)[0])
    start = start_of(out, data[RAM][0], starts[RAM][2])
    ok, wraps, at = follow(out, data[RAM][0], start, len(data[RAM][0]), 1) if start is not None else (False, 0, 0)
    check(ok and wraps == 1, f"Loop turned Off mid-note: the pass it's in ends at the sample's end, then silence "
          f"({wraps} wrap)", f"first sample that doesn't fit: {at}")
    run.note_off(0)
    run.set_loops([RAM, STREAM, SLICE])

    # note off: the note ends while Loop is On
    run.voice = {}
    run.capturing = True
    run.note_on(0, RAM, FIRST_BEAT_SLICE_NOTE + 2)
    run.blocks(50)
    run.note_off(0)
    after = run.blocks(2000)
    run.capturing = False
    tail = run.voices(0)[0][-50:]
    check(all(b is None for b in tail), "a note off ends a looping note")
    check(not run.r.failures, f"no failures in the run: {run.r.failures[:4]}")
    del after


# -- 2. as CE ---------------------------------------------------------------------------------------
NOTES = ((0, RAM, FIRST_BEAT_SLICE_NOTE + 2, (0, 0)),          # Loop off below
         (1, STREAM, FIRST_BEAT_SLICE_NOTE + 3, (0, 0)),       # Loop off below
         (2, SLICE, 60, (FX_REVERSE, 1)),                      # Reverse, Loop set
         (3, NO_THRU, FIRST_BEAT_SLICE_NOTE + 1, (0, 0)))      # Play Thru off, Loop set
CE_BLOCKS = 700


def ce_output(axf, project, mod, loops, voices=None):
    run = Run(axf, project)
    run.set_mod(mod)
    run.set_loops(loops)
    run.voice = {}
    run.capturing = voices is not None
    for track, slot, note, fx in NOTES:
        run.note_on(track, slot, note, fx)
    out = run.blocks(CE_BLOCKS)
    run.capturing = False
    for track, *_ in NOTES:
        run.note_off(track)
    out += run.blocks(100)
    if voices is not None:
        half = run.headroom()
        for track, slot, *_ in NOTES:
            data = [x >> 1 if half else x for x in channels(slot)[0]]
            voices[track] = ([x for x in joined(run.voices(track)[0]) if x is not None], data)
    ok = not run.r.failures
    return out, ok


def test_ce(mods_axf, ref_axf, project):
    print("-- ce --")
    ref, ok_ref = ce_output(ref_axf, project, False, [])
    peak = max(max(map(abs, l + r)) for l, r in ref)
    check(peak > 1000, f"plain CE: the notes sound (peak {peak})")
    off, ok_off = ce_output(mods_axf, project, False, list(INSTRUMENTS))
    differ = [i for i in range(len(ref)) if ref[i] != off[i]]
    check(not differ, f"the mod Off, every Loop bit set: plain CE's {len(ref)} blocks, bit for bit",
          f"{len(differ)} differ, first {differ[:5]}")
    voices = {}
    on, ok_on = ce_output(mods_axf, project, True, [SLICE, NO_THRU], voices)
    played, data = voices[2]
    check(bool(played) and played[0] in (data[-1], data[-2]) and played[1] != played[0],
          f"the Reverse note starts at the sample's end and moves ({played[:2]}, end {data[-2:]})")
    played, data = voices[3]
    sounding = len(played) - next((i for i, x in enumerate(reversed(played)) if x != 0), len(played))
    slice_frames = INSTRUMENTS[NO_THRU][5][2] - INSTRUMENTS[NO_THRU][5][1]
    check(0 < sounding <= slice_frames + 2 * BLOCK,
          f"the Play Thru off note stops at the next slice: {sounding} samples sound (slice {slice_frames})")
    differ = [i for i in range(len(ref)) if ref[i] != on[i]]
    check(not differ, "the mod On, notes that don't loop (Loop off, Reverse, Play Thru off): plain CE's blocks, "
          "bit for bit", f"{len(differ)} differ, first {differ[:5]}")
    check(ok_ref and ok_off and ok_on, "no failures in the runs")


# -- 3. the screen ----------------------------------------------------------------------------------
class Screen(Run):
    def __init__(self, axf, project):
        super().__init__(axf, project)
        m, r = self.m, self.r
        self.log = []

        def add(kind, fn):
            r.watch(m.addr(f"_ZN8cDisplay{kind}"), lambda mm: self.log.append(fn(mm)))
        add("14setControlShowEa", lambda mm: ("show", mm.arg(1)))
        add("14setControlHideEa", lambda mm: ("hide", mm.arg(1)))
        add("14setControlTextEaPKc", lambda mm: ("text", mm.arg(1), mm.cstr(mm.arg(2)) if mm.arg(2) else None))
        add("15setControlText2EaPKc", lambda mm: ("text2", mm.arg(1), mm.cstr(mm.arg(2)) if mm.arg(2) else None))
        add("15setControlValueEai", lambda mm: ("value", mm.arg(1), mm.arg(2)))
        self.display = m.addr("display")
        self.overflows = m.addr("_ZN11displayList9overflowsE")

    def open_page2(self, slot):
        # Leaving the Pattern screen sets the instrument from its cursor, so it's set as the screen starts,
        # as if picked in the Instr list
        self.slot = slot
        if not getattr(self, "start_watched", False):
            self.r.watch(self.m.addr("_ZN15cSamplePlayback5startEm"),
                         lambda mm: mm.write(self.project + LAST_USED_INSTRUMENT, bytes([self.slot])))
            self.start_watched = True
        self.press(PATTERN)
        self.log = []
        self.press(SAMPLE_PLAY)
        for _ in range(50):
            if self.counts["play"] > 3:
                break
            self.loop_block()
        page1 = list(self.log)
        self.press(BUTTON[5])
        self.blocks(LOOP_EVERY * 2)
        return page1

    def frame_bytes(self):
        """The controls' bytes in the frame composeFrame puts together now (its words, less the four of
        its own)"""
        return (self.m.call(self.m.addr("_ZN8cDisplay12composeFrameEv"), self.display, max_insns=20_000_000) - 4) * 4

    def keys(self, names):
        for k in names:
            self.press(k)
            self.blocks(LOOP_EVERY)


def last(log, kind, handle):
    texts = [e[2] for e in log if e[0] == kind and e[1] == handle]
    return texts[-1] if texts else None


WALK = (BUTTON[3], BUTTON[3], BUTTON[4], BUTTON[4], RIGHT, LEFT, LEFT, RIGHT, RIGHT, UP, DOWN, DELETE, BUTTON[3])


def test_screen(mods_axf, ref_axf, project):
    print("-- screen --")
    ref = Screen(ref_axf, project)
    page1 = ref.open_page2(RAM)
    label4 = next((e[1] for e in page1 if e[0] == "text" and e[2] == "Zoom"), None)
    check(label4 is not None, "page 1: the 5th button reads Zoom (label[4] found)")
    label3 = next((e[1] for e in ref.log if e[0] == "text" and e[2] == "Play Thru"), None)
    check(label3 is not None, "plain CE: page 2 has Play Thru")
    check(last(ref.log, "text", label4) == "", "plain CE leaves the 5th button blank on page 2")
    ref.log = []
    ref.keys(WALK)
    ref_walk = list(ref.log)

    off = Screen(mods_axf, project)
    off.set_mod(False)
    off.set_loops(list(INSTRUMENTS))
    off.open_page2(RAM)
    off_page = list(off.log)
    off.log = []
    off.keys(WALK)
    ref_page = None
    ref2 = Screen(ref_axf, project)
    ref2.open_page2(RAM)
    ref_page = list(ref2.log)
    check(off_page == ref_page, f"the mod Off: page 2 makes plain CE's {len(ref_page)} display calls")
    check(off.log == ref_walk, f"the mod Off: the keys make plain CE's {len(ref_walk)} display calls")
    check(off.loops() == (1 << RAM) | (1 << STREAM) | (1 << SLICE) | (1 << NO_THRU), "the mod Off: the Loop bits kept")

    on = Screen(mods_axf, project)
    on.set_mod(True)
    on.set_loops([])
    on.m.write(on.project + RAM * INSTRUMENT_SIZE + PLAY_THRU, b"\0")
    on.open_page2(RAM)
    check(last(on.log, "text", label4) == "Loop" and last(on.log, "text2", label4) == "Off",
          f"the mod On: the 5th button reads Loop, Off ({last(on.log, 'text', label4)}, {last(on.log, 'text2', label4)})")
    check(on.m.r32(on.overflows) == 0, "page 2 draws: no display-list overflow")
    on_bytes = on.frame_bytes()
    ref_bytes = ref2.frame_bytes()
    check(on_bytes <= 8172, f"page 2's frame: {on_bytes} bytes of controls (plain CE {ref_bytes}), under 8,172")

    def state():
        return (on.instrument(RAM, PLAY_THRU), bool(on.loops() >> RAM & 1), last(on.log, "text2", label4),
                last(on.log, "text2", label3))
    on.log = []
    on.keys([BUTTON[4]])
    check(not (on.loops() >> RAM & 1), "the 5th button's first press selects Loop and changes nothing")
    on.keys([BUTTON[4]])
    s = state()
    check(s[0] == 1 and s[1] and s[2] == "On" and s[3] == "On", f"pressed again: Loop On, and Play Thru On with it {s}")
    on.keys([BUTTON[4]])
    s = state()
    check(s[0] == 1 and not s[1] and s[2] == "Off", f"again: Loop Off, Play Thru stays On {s}")
    on.keys([UP])
    s = state()
    check(s[1] and s[2] == "On", f"Up on Loop: On {s}")
    on.keys([DOWN])
    check(not state()[1], "Down: Off")
    on.encoder = on.m.addr("_Z11onPotChangehs")
    on.m.call(on.encoder, 0, 1, max_insns=50_000_000)
    on.blocks(LOOP_EVERY)
    check(state()[1], "the encoder up: On")
    on.keys([DELETE])
    check(not state()[1], "Delete: Off")
    on.keys([UP, LEFT])
    on.keys([BUTTON[3]])                                    # Left went to Play Thru: this turns it Off
    s = state()
    check(s[0] == 0 and not s[1] and s[2] == "Off" and s[3] == "Off", f"Play Thru Off turns Loop Off {s}")
    on.keys([RIGHT])
    on.keys([UP])
    s = state()
    check(s[0] == 1 and s[1], f"Right from Play Thru is Loop; Up turns it On, and Play Thru {s}")
    on.keys([RIGHT, LEFT])
    check(on.counts["play"] > 0 and not on.r.failures, f"no failures: {on.r.failures[:4]}")
    check(on.m.r32(on.overflows) == 0, "after the keys: no display-list overflow")

    # another slot: its own bit
    on.press(BUTTON[5])
    on.blocks(LOOP_EVERY)
    s = on.open_page2(SLICE)
    check(last(on.log, "text2", label4) == "Off", "another instrument shows its own Loop (Off)")


# -- 4. the import ----------------------------------------------------------------------------------
def test_import(mods_axf, source):
    print("-- import --")
    side = source / "slicethru.bin"
    if not side.exists():
        # The project without one: a copy with the file as 1.2.0 wrote it (slicethru.cpp's parseSideFile),
        # Thru and Loop on every Beat Slice instrument
        with tempfile.TemporaryDirectory() as folder:
            # From an older project.mt the firmware drops the stored folder, and the Workspace then names none
            mt = (source / "project.mt").read_bytes()
            if len(mt) == PROJECT_V16_SIZE:
                mt = project_v16_to_v17(mt)
            copy = Path(folder) / mt_name(mt)       # the folder is the name the project stores
            shutil.copytree(source, copy)
            (copy / "project.mt").write_bytes(mt)
            beat = sum(1 << int(f.name.split(" ")[0]) - 1 for f in (source / "instruments").glob("*.pti")
                       if f.read_bytes()[PTI_HEADER + PLAY_MODE] == PLAY_MODE_BEAT_SLICE)
            check(beat, "the project has a Beat Slice instrument")
            masks = struct.pack("<QQ", beat, beat)
            fnv = 2166136261
            for b in masks:
                fnv = ((fnv ^ b) * 16777619) & 0xFFFFFFFF
            (copy / side.name).write_bytes(b"BTS2" + masks + struct.pack("<I", fnv))
            if beat:
                test_import(mods_axf, copy)
        return
    raw = side.read_bytes()
    thru = struct.unpack_from("<II", raw, 4)
    loop = struct.unpack_from("<II", raw, 12) if raw[:4] == b"BTS2" else (0, 0)
    thru, loop = thru[0] | thru[1] << 32, loop[0] | loop[1] << 32
    loop &= thru
    # The import reads the side file from the folder the Workspace's project file names
    mt = (source / "project.mt").read_bytes()
    at = mt.find(b"Projects/")
    parent = mt[at:mt.index(b"\0", at)].decode() if at >= 0 else "Projects"
    folder = f"{parent}/{source.name}"
    asked = []

    def there(r):
        for f in source.rglob("*"):
            if f.is_file():
                r.sd.files[f"{folder}/{f.relative_to(source).as_posix()}"] = f.read_bytes()
        r.sd.dirs |= {parent, folder, f"{folder}/patterns", f"{folder}/instruments"}
        r.watch(r.m.addr("_ZN4mods9slicethru14importSideFileERNS_6FileIoEPKcRNS_5StoreE"),
                lambda mm: asked.append(mm.cstr(mm.arg(1))))
    run = Run(mods_axf, source, name=source.name, card=there)
    m = run.m
    check(asked == [folder], f"opening the project ran the import once, on its folder ({len(asked)} calls)")
    run.blocks(LOOP_EVERY * 50)
    beat = [s for s in range(48) if thru >> s & 1 and run.instrument(s, PLAY_MODE) == PLAY_MODE_BEAT_SLICE]
    check(beat, f"the side file has Thru on Beat Slice instruments: {beat}")
    check(all(run.instrument(s, PLAY_THRU) == 1 for s in beat), "Play Thru set in those instruments")
    check(run.loops() == loop, f"the Loop bits from the file: {run.loops():#x} (file {loop:#x})")
    check(m.r8(m.addr(SWITCHES) + SLICETHRU) == (1 if loop else 0), "the mod On, as the file had Loop set")
    for _ in range(1500):                                  # CE autosaves every 10 s
        run.blocks(LOOP_EVERY)
        saved = [run.r.sd.files.get(f"Workspace/instruments/instrument_{s + 1:02d}.pti", b"") for s in beat]
        records = {i: (v, d) for i, v, d in store_records(run.r.sd.files.get("Workspace/mods.bin", b""))}
        record = records.get(SLICETHRU + 1)
        # the save writes the instruments first and mods.bin when it finishes (onWorkspaceSaved)
        if all(len(f) > PTI_HEADER + PLAY_THRU and f[PTI_HEADER + PLAY_THRU] == 1 for f in saved)                 and record is not None and record[1][8:] == bytes(8):
            break
    check(all(len(f) > PTI_HEADER + PLAY_THRU and f[PTI_HEADER + PLAY_THRU] == 1 for f in saved),
          "the instruments saved with Play Thru (Workspace)")
    records = {i: (v, d) for i, v, d in store_records(run.r.sd.files.get("Workspace/mods.bin", b""))}
    record = records.get(SLICETHRU + 1)
    check(record is not None and record[0] == 1 and record[1] == struct.pack("<IIII", loop & 0xFFFFFFFF, loop >> 32, 0, 0),
          f"the Workspace's mods.bin holds record {SLICETHRU + 1}: the Loop bits, nothing pending ({record})")
    check(not run.r.failures, f"no failures: {run.r.failures[:4]}")

    # the next start, from that card: the Loop bits back from the record, and no import again
    files, dirs = dict(run.r.sd.files), set(run.r.sd.dirs)
    run.r.sd.files.clear()
    del run
    asked.clear()

    def same_card(r):
        r.sd.files.clear()
        r.sd.files.update(files)
        r.sd.dirs |= dirs
        r.watch(r.m.addr("_ZN4mods9slicethru14importSideFileERNS_6FileIoEPKcRNS_5StoreE"),
                lambda mm: asked.append(mm.cstr(mm.arg(1))))
    again = Run(mods_axf, source, name=source.name, card=same_card)
    again.blocks(LOOP_EVERY * 10)
    check(not asked, f"the next start doesn't import again ({len(asked)} calls)")
    check(again.loops() == loop and again.m.r8(again.m.addr(SWITCHES) + SLICETHRU) == (1 if loop else 0),
          f"the next start: the mod On and the Loop bits from the record ({again.loops():#x})")
    check(all(again.instrument(s, PLAY_THRU) == 1 for s in beat), "the next start: Play Thru in the instruments")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mods", type=Path)
    ap.add_argument("ref", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("--only")
    args = ap.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="mt_slicethru_"))
    try:
        project = make_project(args.project, temp / "SL test")
        sections = {"loop": lambda: test_loop(args.mods, project),
                    "ce": lambda: test_ce(args.mods, args.ref, project),
                    "screen": lambda: test_screen(args.mods, args.ref, project),
                    "import": lambda: test_import(args.mods, args.project)}
        for name, fn in sections.items():
            if not args.only or args.only == name:
                fn()
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    print("failures:", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
