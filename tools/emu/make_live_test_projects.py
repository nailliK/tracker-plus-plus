#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode's test projects (docs/mt/LIVE_PLAN.md).

    python tools/emu/make_live_test_projects.py "<project>" "<out folder>"

From a project (read only), writes into "<out folder>":

- "LV1": 16 tracks; 4 samples, copies of the source's: 1 a one-shot, 2 a sliced one, 3 a loop, 4 a one-shot
  (the shortest of each kind with a name that a pattern can give); synths 1 to 3 on with 4 voices each, their engines and
  patches the source's, synth 4 and up at 0 voices. The patterns are the source's.
"""
from __future__ import annotations

import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_masterfx_test_project as mfx  # noqa: E402
from make_masterfx_test_project import ce  # noqa: E402

VOICES = (4, 4, 4)
SYNTHS = 12
MORESYNTHS_RECORD, MORESYNTHS_VERSION = 239, 2  # core/mods/moresynths.h: synths 4 to 12, 64 B each
MAX_TRACKS_MODE = 0x80D                         # strMtValues::maxTracksMode; 3 = 16 tracks
PLAY_MODE = ce.INSTRUMENT + 60                  # strInstrument::playMode
WORD = 15                                       # the mini-notation's longest word: what a pattern can name
ONE_SHOT, LOOPS, SLICES = 0, (1, 2, 3), (4, 5)  # single shot; loops; slice and beat slice


def mods_file(records) -> bytes:
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return mfx.MODS_MAGIC + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def samples(folder: Path) -> list[Path]:
    """The instruments LV1 keeps, in their order there."""
    files = sorted((f for f in folder.glob("*.pti") if len(f.stem.split(" ", 1)[1]) <= WORD),
                   key=lambda p: (p.stat().st_size, p.name))
    mode = {f: f.read_bytes()[PLAY_MODE] for f in files}
    shots = [f for f in files if mode[f] == ONE_SHOT]
    sliced = [f for f in files if mode[f] in SLICES]
    loops = [f for f in files if mode[f] in LOOPS]
    if len(shots) < 2 or not sliced or not loops:
        raise ce.Refused(f"{folder}: I need two one-shots, a sliced sample and a loop.")
    return [shots[0], sliced[0], loops[0], shots[1]]


def make_lv1(source: Path, parent: Path) -> Path:
    out = parent / "LV1"
    if out.exists():
        raise ce.Refused(f"{out} already exists, and I won't write over it.")
    project = bytearray(mfx.project_file((source / "project.mt").read_bytes(), "LV1", VOICES))
    project[MAX_TRACKS_MODE] = 3
    kept = samples(source / "instruments")
    parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, out)
    (out / "project.mt").write_bytes(project)
    for f in (out / "instruments").glob("*.pti"):
        f.unlink()
    for i, f in enumerate(kept, 1):
        shutil.copyfile(f, out / "instruments" / f"{i} {f.stem.split(' ', 1)[1]}.pti")
    part = bytearray(project[ce.SLOT_RECORDS:ce.SLOT_RECORDS + ce.SLOT_RECORD_SIZE])
    struct.pack_into("<i", part, mfx.SLOT_VOICES, 0)
    old = out / "mods.bin"
    records = [r for r in mfx.store_records(old.read_bytes() if old.exists() else b"") if r[0] != MORESYNTHS_RECORD]
    old.write_bytes(mods_file(records + [(MORESYNTHS_RECORD, MORESYNTHS_VERSION, bytes(part) * (SYNTHS - 3))]))
    return out


def make_all(source: Path, parent: Path) -> dict[str, Path]:
    return {"LV1": make_lv1(Path(source), Path(parent))}


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    try:
        for name, folder in make_all(Path(sys.argv[1]), Path(sys.argv[2])).items():
            print(f"{name}: {folder}")
    except ce.Refused as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
