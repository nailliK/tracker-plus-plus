#!/usr/bin/env python3
"""The Project Templates device test's project: a renamed copy of a real project.

    python tools/emu/make_template_test_projects.py "<project>" "<out folder>"

Writes "<out folder>/TP1 template source", a copy of the project given (read only) with project.mt's
name changed to the folder's and its CRC cleared (0 means "no CRC", as older firmware wrote it). Every
other file is copied byte for byte: samples, synth patches, patterns and mods.bin, so the templates
made from it on the unit have real content to keep or leave out.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ce_to_120 as ce  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_masterfx_test_project as mfx  # noqa: E402

NAME = "TP1 template source"
PROJECT_CRC = ce.PROJECT_SIZE - 4


def make(source: Path, out: Path) -> Path:
    mt = bytearray(mfx.current_project((source / "project.mt").read_bytes()))  # a version 16 one is converted
    if len(mt) != ce.PROJECT_SIZE or mt[:2] != b"MT":
        raise ce.Refused(f"project.mt: {len(mt)} bytes, not a project file this script knows.")
    folder = out / NAME
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(source, folder)
    mt[ce.PROJECT_NAME:ce.PROJECT_NAME + ce.PROJECT_NAME_SIZE] = NAME.encode("ascii").ljust(ce.PROJECT_NAME_SIZE, b"\0")
    mt[PROJECT_CRC:PROJECT_CRC + 4] = bytes(4)
    (folder / "project.mt").write_bytes(bytes(mt))
    return folder


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    folder = make(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"wrote {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
