#!/usr/bin/env python3
"""The Slice Loop device test's projects (docs/mt/SLICETHRU_PORT_PLAN.md, hardware checks).

    python tools/emu/make_slicethru_test_projects.py "<project>" "<out folder>"

From a project with a Beat Slice instrument (read only), writes into "<out folder>":

- "SL1 Slice Loop": instrument 11, a 2 s sample in memory, and 12, a 4 s sample CE streams from the
  card (its stream mark set). Both Beat Slice, 4 slices, each slice a steady tone: 220, 330, 440 and
  550 Hz, so where the play position is can be heard. Play Thru and Loop On, Slice Loop On. Every
  pattern: at 60 BPM, track 1 plays slice 3 of 11 at 0x00 with an OFF at 0x1F, then slice 3 of 12 at
  0x20 with an OFF at 0x3F.
- "SL2 import from 1.2.0": the project given, renamed, every file byte for byte: a 1.2.0 project's
  slicethru.bin is imported the first time it opens.
- "SL3 8 loops On": 8 tracks, each a looping note from 0x00 (tracks 1 to 4 instrument 11, 5 to 8
  instrument 12, slices 1 to 4), no OFF: the Profiler's case. "SL4 8 loops Off" is the same with
  Slice Loop Off, so the notes play once to the sample's end and stop.

Every project's other side files (*.bin) are removed, and mods.bin holds only the switches (Slice Loop
as said) and record 11, so no importer has anything to do.
"""
from __future__ import annotations

import math
import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import make_masterfx_test_project as mfx  # noqa: E402
from make_masterfx_test_project import ce  # noqa: E402

SLICETHRU = 10                          # Mod::slicethru: its switch in record 0
RECORD = SLICETHRU + 1                  # the Loop mask, then the pending-Thru mask, 8 bytes each
MOD_COUNT = 17                          # Mod::kCount
RATE = 44100
PTI_HEADER, PTI_DATA = 16, 392
FILE_NAME, FILE_NAME_SIZE = 5, 32      # strInstrument::sample.file_name
LENGTH, NAME3, PLAY_MODE, TUNE, FINE_TUNE, GLIDE = 44, 59, 60, 254, 255, 258
PLAY_THRU, SLICES, SLICE_NUMBER, SELECTED_SLICE, TUNE_RESAMPLE = 263, 264, 360, 361, 371
PLAY_MODE_BEAT_SLICE = 5
STREAM_MARK = ord("S")                  # strInstrument::kStreamPrefMagic in name[3]
FIRST_BEAT_SLICE_NOTE = 24              # the note that plays slice 1
TONES = (220.0, 330.0, 440.0, 550.0)
TEMPO = 60.0
RAM, STREAM = 10, 11                    # slots (0-based): instruments 11 and 12
SAMPLES = {RAM: ("11 SL RAM.pti", 2 * RATE, False),
           STREAM: ("12 SL stream.pti", 4 * RATE, True)}
LOOPS = (1 << RAM) | (1 << STREAM)


def tones(frames: int) -> bytes:
    out = []
    slice_frames = frames // len(TONES)
    for i in range(frames):
        f = TONES[min(i // slice_frames, len(TONES) - 1)]
        out.append(int(12000 * math.sin(2 * math.pi * f * (i % slice_frames) / RATE)))
    return struct.pack(f"<{frames}h", *out)


def pti(template: bytes, name: str, frames: int, streamed: bool) -> bytes:
    """name: the file's, "<n> <name>.pti". It goes in the header too, as CE saves it: a power-on finds an
    instrument's sample in the project by that name (resolveProjectInstrumentPtiPath). With the
    template's there, only the folder list could find it, and the emulator's card answers none then:
    SL1, SL3 and SL4 played silence after a power-on there (2026-12-14)."""
    head = bytearray(template[:PTI_DATA])
    i = PTI_HEADER
    head[i + FILE_NAME:i + FILE_NAME + FILE_NAME_SIZE] = name.encode("ascii").ljust(FILE_NAME_SIZE, b"\0")
    struct.pack_into("<I", head, i + LENGTH, frames)
    head[i + NAME3] = STREAM_MARK if streamed else 0
    head[i + PLAY_MODE] = PLAY_MODE_BEAT_SLICE
    head[i + TUNE] = head[i + FINE_TUNE] = head[i + TUNE_RESAMPLE] = 0
    struct.pack_into("<H", head, i + GLIDE, 0)
    head[i + PLAY_THRU] = 1
    for k in range(48):
        position = k * 65535 // len(TONES) if k < len(TONES) else 0
        struct.pack_into("<H", head, i + SLICES + 2 * k, position)
    head[i + SLICE_NUMBER] = len(TONES)
    head[i + SELECTED_SLICE] = 0
    head[PTI_DATA - 4:PTI_DATA] = bytes(4)      # no CRC
    return bytes(head) + tones(frames)


def mods_file(on: bool) -> bytes:
    switches = bytearray(MOD_COUNT)
    switches[SLICETHRU] = 1 if on else 0
    records = [(0, 1, bytes(switches)), (RECORD, 1, struct.pack("<IIII", LOOPS, 0, 0, 0))]
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return mfx.MODS_MAGIC + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def step_at(track: int, step: int) -> int:
    return ce.PATTERN_HEADER + track * (1 + ce.STEPS * ce.STEP_V6) + 1 + step * ce.STEP_V6


def note(data: bytearray, track: int, step: int, slot: int, slice_: int):
    at = step_at(track, step)
    data[at:at + 2] = bytes((FIRST_BEAT_SLICE_NOTE + slice_, slot))


def off(data: bytearray, track: int, step: int):
    data[step_at(track, step)] = mfx.NOTE_OFF_DEFAULT


def sl1_pattern() -> bytes:
    data = bytearray(mfx.pattern((0, 0, 0)))
    note(data, 0, 0x00, RAM, 2)
    off(data, 0, 0x1F)
    note(data, 0, 0x20, STREAM, 2)
    off(data, 0, 0x3F)
    return bytes(data)


def eight_pattern() -> bytes:
    data = bytearray(mfx.pattern((0, 0, 0)))
    for track in range(8):
        note(data, track, 0x00, RAM if track < 4 else STREAM, track % 4)
    return bytes(data)


def copy(source: Path, out: Path, name: str) -> Path:
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(source, folder)
    mt = bytearray(mfx.current_project((folder / "project.mt").read_bytes()))
    mt[ce.PROJECT_NAME:ce.PROJECT_NAME + ce.PROJECT_NAME_SIZE] = name.encode("ascii").ljust(ce.PROJECT_NAME_SIZE, b"\0")
    mt[mfx.PROJECT_CRC:mfx.PROJECT_CRC + 4] = bytes(4)
    (folder / "project.mt").write_bytes(bytes(mt))
    return folder


def loop_project(source: Path, out: Path, name: str, pattern: bytes, on: bool) -> Path:
    folder = copy(source, out, name)
    mt = (folder / "project.mt").read_bytes()
    (folder / "project.mt").write_bytes(mfx.project_file(mt, name, voices=(0, 0, 0), tempo=TEMPO))
    for f in folder.glob("*.bin"):
        f.unlink()
    (folder / "mods.bin").write_bytes(mods_file(on))
    instruments = folder / "instruments"
    template = next(f for f in sorted(instruments.glob("*.pti"))
                    if f.read_bytes()[PTI_HEADER + PLAY_MODE] == PLAY_MODE_BEAT_SLICE).read_bytes()
    for f in list(instruments.glob("*.pti")):
        if int(f.name.split()[0]) - 1 in SAMPLES:
            f.unlink()
    for slot, (file, frames, streamed) in SAMPLES.items():
        (instruments / file).write_bytes(pti(template, file[:-len(".pti")].partition(" ")[2], frames, streamed))
    for f in (folder / "patterns").glob("pattern_*.mtp"):
        f.write_bytes(pattern)
    return folder


def make(source: Path, out: Path) -> list:
    out.mkdir(parents=True, exist_ok=True)
    return [loop_project(source, out, "SL1 Slice Loop", sl1_pattern(), True),
            copy(source, out, "SL2 import from 1.2.0"),
            loop_project(source, out, "SL3 8 loops On", eight_pattern(), True),
            loop_project(source, out, "SL4 8 loops Off", eight_pattern(), False)]


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    for folder in make(Path(sys.argv[1]), Path(sys.argv[2])):
        print(f"wrote {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
