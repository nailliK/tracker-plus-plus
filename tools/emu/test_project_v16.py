"""The project maker takes a version 16 project.mt (2,320 B) and makes
a clean version 17 one (2,324 B) (the fields the firmware's recovery steps set; not what its loader does with the
2,320 B file, which keeps the size and drops the name). Needs only Python.

    python tools/emu/test_project_v16.py [project]

With a project folder (the release tier passes the one it was given), its own project.mt is converted too
when it is version 16. The project itself is only read.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ce_to_120 as ce  # noqa: E402
import make_masterfx_test_project as mfx  # noqa: E402

failures = 0


def check(ok, what):
    global failures
    print(("PASS " if ok else "FAIL ") + what)
    failures += not ok


def made_up_v16() -> bytes:
    mt = bytearray(mfx.PROJECT_V16_SIZE)
    mt[:14] = b"MT" + bytes(2) + bytes((1, 9, 0, 0xFF)) + bytes((16,)) * 4 + struct.pack("<H", mfx.PROJECT_V16_SIZE)
    for at in range(14, mfx.PROJECT_V16_VALUES_END):
        mt[at] = at % 251 + 1                      # strMtValues: every byte distinct enough to see it move
    mt[mfx.PROJECT_V16_VALUES_END:mfx.PROJECT_V16_VALUES_END + 4] = b"Name"
    mt[-4:] = b"\xaa\xbb\xcc\xdd"                  # the CRC
    return bytes(mt)


def check_conversion(old: bytes, label: str) -> None:
    new = mfx.project_v16_to_v17(old)
    cut = mfx.PROJECT_V16_VALUES_END
    check(len(new) == ce.PROJECT_SIZE, f"{label}: {len(new)} bytes")
    check(new[ce.HEADER_VERSION:ce.HEADER_VERSION + 4] == bytes((17,)) * 4, f"{label}: the header says version 17")
    check(struct.unpack_from("<H", new, 12)[0] == ce.PROJECT_SIZE, f"{label}: the header's size is 0x914")
    check(new[14:cut] == old[14:cut] and new[:8] == old[:8], f"{label}: everything before the values' end is kept")
    check(new[cut:cut + 4] == bytes(4), f"{label}: recorderGainUsb 0, maxTracksMode and padding 0")
    check(new[cut + 4:] == old[cut:], f"{label}: name, path and CRC follow, 4 B later")
    check(new[ce.PROJECT_NAME:ce.PROJECT_NAME + 4] == old[cut:cut + 4], f"{label}: the name is at 0x810")
    out = mfx.project_file(old, "Gate", (1, 1, 1))
    check(len(out) == ce.PROJECT_SIZE and out[ce.PROJECT_NAME:ce.PROJECT_NAME + 4] == b"Gate", f"{label}: project_file takes it")


def main() -> int:
    check_conversion(made_up_v16(), "made-up v16")
    for bad, what in ((bytes(10), "short data"), (made_up_v16()[:-1], "one byte short")):
        try:
            mfx.project_v16_to_v17(bad)
            check(False, f"refused: {what}")
        except ce.Refused:
            check(True, f"refused: {what}")
    try:
        mfx.project_file(bytes(ce.PROJECT_SIZE), "x")
        check(False, "refused: a version 0 file of 2,324 B")
    except ce.Refused:
        check(True, "refused: a version 0 file of 2,324 B")
    if len(sys.argv) > 1:
        mt = (Path(sys.argv[1]) / "project.mt").read_bytes()
        if len(mt) == mfx.PROJECT_V16_SIZE and mt[ce.HEADER_VERSION] == 16:
            check_conversion(mt, "the given project")
        import tempfile
        import make_slicethru_test_projects as slicethru
        import make_template_test_projects as templates
        with tempfile.TemporaryDirectory() as out:
            made = [slicethru.copy(Path(sys.argv[1]), Path(out), "SL copy"), templates.make(Path(sys.argv[1]), Path(out))]
            for folder in made:
                mt = (folder / "project.mt").read_bytes()
                check(len(mt) == ce.PROJECT_SIZE and mt[ce.HEADER_VERSION] == 17, f"{folder.name}: a version 17 project.mt")
    print(f"{failures} failed" if failures else "All passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
