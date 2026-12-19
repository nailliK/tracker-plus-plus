# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The Arp Fill device test's projects (docs/mt/ARPFILL_PLAN.md 12.4).

    python tools/emu/make_arpfill_test_projects.py "<project>" "<out folder>"

From a project (read only), writes into "<out folder>"/Projects:

- "AF1 Arp": every pattern 0x40 steps, track 1 holds one C4 on Synth 1 at step 0x00 (so Arp Fill takes
  Synth 1 as the track's instrument), the rest empty. All three parts ACD with its Init patch, 1 voice
  each. Project Settings' Scale, pad offset and Root note at CE's defaults (Chromatic, 11, C3: newProject's), so the pads
  are laid out as on a new project and Arp Fill opens on Root C4 and Scale Chromatic (setProjectKey).
  Each opens on pattern 0x01 (the source project's own was 0x08).
  Arp Fill On in the project's mods.bin; no Arp Fill record, so its settings are the defaults.
- "AF2 Lengths": the same with every pattern 0x10 steps, Variable Track Length On too, and track 1 of
  pattern 0x01 6 steps long (Trk Len 0x06).
- "AF3 Chords": AF1 again under a name no card has had, so its settings are the defaults on a card that
  still has AF1 with a fill's settings saved in it. For the pages of 2026-12-16.
- "AF4 Step FX": the same again, for 1.1's FX per rhythm step.
- "AF5 Voicing": the same again, for 1.2's Voicing, orders, Repeat and Seed (docs/mt/ARPFILL_1_2_PLAN.md 7).

Each part's six macro values are the Init patch's (ACD: all 0, read on the rig through
Synth::initSynthPartMacrosValues). The source project's would stay otherwise: CE resets them only when a
part opens without a Workspace patch, so a power-on after the first open played ACD with the source's
macros, loud and noisy.

The other mods' switches are Off in mods.bin. Side files (*.bin) of the source are removed, and the
Workspace patches (*.patch), so each part opens on its engine's Init patch.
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

VALUES = 0x110                          # strMtValues in project.mt (sim_songstop.py)
ACTUAL_PATTERN = VALUES + 4             # values.actualPattern: the pattern the project opens on
SCALE, OFFSET, ROOT = VALUES + 5, VALUES + 6, VALUES + 7  # padBoardScale, padBoardNoteOffset, padBoardRootNote
CHROMATIC = 0                           # scaleNames: Chromatic, Minor, Major, ...
C3 = 24                                 # padBoardRootNote: CE's default (fileManagerProject.cpp)
NOTE_OFFSET = 11                        # padBoardNoteOffset: CE's default, the same place
MOD_COUNT = 19                          # Mod::kCount
MOD_TRACKLEN, MOD_ARPFILL = 12, 18
TRACKLEN_RECORD = MOD_TRACKLEN + 1      # version 1: entries of (pattern number, 16 lengths)
SYNTH1 = 64
C4 = 48                                 # mtNotes[48] is "C4" on the screen
VOLUME = 60
SLOT_MACROS, MACROS = 0x38, 6           # SynthPartSettings::macroValue[kSynthMacrosCount]
ACD_INIT_MACROS = bytes(MACROS)         # ACD's Init patch: no bipolar macro, so each at kCCMinValue


def mods_file(records) -> bytes:
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return mfx.MODS_MAGIC + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def switches(*mods: int) -> bytes:
    on = bytearray(MOD_COUNT)
    for mod in mods:
        on[mod] = 1
    return bytes(on)


def pattern(steps: int) -> bytes:
    data = bytearray(mfx.pattern((0, 0, 0)))
    for track in range(ce.TRACKS):
        data[ce.PATTERN_HEADER + track * (1 + ce.STEPS * ce.STEP_V6)] = steps - 1
    at = ce.PATTERN_HEADER + 1
    data[at:at + 2] = bytes((C4, SYNTH1))
    data[at + mfx.STEP_VOLUME_AT] = VOLUME
    return bytes(data)


def make(source: Path, out: Path, name: str, steps: int, records) -> Path:
    folder = out / "Projects" / name
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(source, folder)
    for f in list(folder.glob("*.bin")) + list(folder.glob("*.patch")):
        f.unlink()
    mt = bytearray(mfx.project_file((folder / "project.mt").read_bytes(), name, voices=(1, 1, 1), engine="ACD"))
    mt[SCALE], mt[OFFSET], mt[ROOT] = CHROMATIC, NOTE_OFFSET, C3
    mt[ACTUAL_PATTERN] = 1              # pattern 0x01, the one AF2's Trk Len record sets
    for part in range(3):
        at = ce.SLOT_RECORDS + part * ce.SLOT_RECORD_SIZE + SLOT_MACROS
        mt[at:at + MACROS] = ACD_INIT_MACROS
    (folder / "project.mt").write_bytes(bytes(mt))
    (folder / "patterns").mkdir(exist_ok=True)
    data = pattern(steps)
    for f in list((folder / "patterns").glob("pattern_*.mtp")) + [folder / "patterns" / "pattern_01.mtp"]:
        f.write_bytes(data)
    (folder / "mods.bin").write_bytes(mods_file(records))
    return folder


def make_all(source: Path, out: Path) -> list[Path]:
    """Both projects, in out/Projects. tools/run_tests.py checks them with test_power_on_sound.py."""
    lengths = bytes([1, 6]) + bytes(15)  # pattern 0x01: track 1 is 6 steps, the others the pattern's
    return [make(source, out, "AF1 Arp", 0x40, [(0, 1, switches(MOD_ARPFILL))]),
            make(source, out, "AF2 Lengths", 0x10, [(0, 1, switches(MOD_ARPFILL, MOD_TRACKLEN)),
                                                  (TRACKLEN_RECORD, 1, lengths)])]


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    source, out = Path(sys.argv[1]), Path(sys.argv[2])
    fresh = [make(source, out, name, 0x40, [(0, 1, switches(MOD_ARPFILL))]) for name in ("AF3 Chords", "AF4 Step FX",
                                                                                       "AF5 Voicing")]
    for folder in make_all(source, out) + fresh:
        print(f"wrote {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
