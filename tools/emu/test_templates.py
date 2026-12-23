# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Project Templates through CE's own file manager on the boot rig's fake card.

1. Save as Template, Notes Leave out, with unsaved changes: /Templates/T1 has project.mt with its own
   name, one pattern (pattern 1, every step empty, each track's length kept), every instrument whole,
   pattern 1's name only, and mods.bin trimmed (Track Length's pattern 1 only, no Color Song record).
   The open project keeps its name, path and unsaved flag, and its own folder is unchanged.
2. Save as Template, Notes Include: /Templates/T2's patterns are the Workspace's, byte for byte.
3. New from Template T1: the open project is New Project, with no path and the never-saved flag;
   Workspace/project.mt says so; every Workspace instrument has its sample; /Templates/T1 is unchanged.
4. The File screen, through its buttons: with Config -> Mods -> Templates Off, no Templates label;
   On, Templates on button 6; pressing it shows New from / Template, Save as / Template, Notes / Leave
   out and Cancel; Notes switches to Include; Cancel brings the File bar back with Templates.

    python tools/emu/test_templates.py <mods.axf> "<project>" <Synths folder>

The project given is only read. What the rig can't show: the real card's timing and its folder
removal (removeOnlyDirFiles and removeDirWithFiles are stubs here), the screen, and the buttons.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_rig import BootRig  # noqa: E402
from machine import MT_VALUES  # noqa: E402

NAME = "TPL source"
LISTS: list = []
failures: list[str] = []

# The build's DWARF (CE 1e9a9e5 + templates): strMtValues::projectNotSavedFlag, and cFileManager's
# currentProjectPatch (the path) and currentProjectName. Each is checked against the open project first.
NOT_SAVED_FLAG = 48
FM_PATH = 896
FM_NAME = 1151
PROJECT_NAME = 0x810            # project.mt: the name, 33 bytes (tools/ce_to_120.py)
PROJECT_NAME_SIZE = 33
PATTERN_HEADER = 0x1C
TRACKS, STEPS, STEP = 16, 128, 8
INSTRUMENT_HEADER_FILE = 0x10 + 372 + 4     # a header-only .pti: header, strInstrument, CRC
METADATA_RECORD = 64                        # kMaxFileMemoryPerPatternMetadata
METADATA_HEADER = 12
COLORSONG_RECORD, TRACKLEN_RECORD = 1, 13   # mods.bin record ids: the mod's id + 1
FILE_BUTTON, PATTERN_BUTTON = 10, 22        # interfaceButtonFile, interfaceButtonPattern


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def settle(r: BootRig, limit: int = 40000) -> None:
    """Main loop and interrupt until the card has been quiet for a while."""
    sd = r.sd
    before, quiet = len(sd.calls), 0
    for _ in range(limit):
        r.loop()
        r.interrupt()
        quiet = quiet + 1 if len(sd.calls) == before else 0
        before = len(sd.calls)
        if quiet > 300:
            return


def fm_state(r: BootRig) -> tuple[str, str, int]:
    m = r.m
    fm = m.addr("newFileManager")
    flag = m.r8(m.addr("mtProject") + MT_VALUES + NOT_SAVED_FLAG)
    return m.cstr(fm + FM_NAME), m.cstr(fm + FM_PATH), flag


def files_under(sd, folder: str) -> dict[str, bytes]:
    prefix = folder.rstrip("/") + "/"
    out = {}
    for key, data in sd.files.items():
        k = key.lstrip("/")
        if k.startswith(prefix):
            out[k[len(prefix):]] = bytes(data)
    return out


def mt_name(data: bytes) -> str:
    return data[PROJECT_NAME:PROJECT_NAME + PROJECT_NAME_SIZE].split(b"\0")[0].decode("latin-1")


def step_size(pattern: bytes) -> int:
    """8 bytes a step in CE's pattern files (0x4030), 6 in the older ones (0x3030, tools/ce_to_120.py)."""
    return STEP if len(pattern) == 0x4030 else 6


def track_lengths(pattern: bytes) -> list[int]:
    """Of the tracks the file has: a 1.2.0 pattern can have 8 (0x1828)."""
    size = step_size(pattern)
    tracks = min(TRACKS, (len(pattern) - PATTERN_HEADER) // (1 + STEPS * size))
    return [pattern[PATTERN_HEADER + t * (1 + STEPS * size)] for t in range(tracks)]


def steps_empty(pattern: bytes) -> bool:
    """Every step as CE's clearStep leaves it: no note, no instrument, both FX types none, volume and
    micro-move not set. CE leaves the FX values as they were."""
    for t in range(TRACKS):
        start = PATTERN_HEADER + t * (1 + STEPS * STEP) + 1
        for s in range(STEPS):
            step = pattern[start + s * STEP:start + (s + 1) * STEP]
            if step[0] != 0xFF or step[1] != 0 or step[2] != 0 or step[4] != 0 or step[6] != 0xFF or step[7] != 0xFF:
                return False
    return True


def records(mods_bin: bytes) -> dict[int, bytes]:
    out, at = {}, 12
    if mods_bin[:4] != b"MTP1":
        return out
    length = struct.unpack_from("<H", mods_bin, 6)[0]
    end = 12 + length
    while at + 4 <= end:
        rid, _version, size = mods_bin[at], mods_bin[at + 1], struct.unpack_from("<H", mods_bin, at + 2)[0]
        out[rid] = mods_bin[at + 4:at + 4 + size]
        at += 4 + size
    return out


class InstrumentLists:
    """FileSystemImpl::createInstrumentsList as the IMX code answers it (platforms/imx/sdmmc/sd/SD.cpp,
    SdDir::createInstrumentsList): each "<n> <name>.pti" in the folder, n 1 to 48, at list[n - 1], the
    name without number and extension in a new char[], the files' sizes added to *sizeOut. The boot rig
    answers 0 (no instruments), so without this no Open or Save there copies one. The names go in
    buffers taken from the firmware's own heap (operator new[]) before each operation, so CE's
    delete[] frees them as on the unit: a stub can't call into the firmware itself."""

    NAME_SIZE = 64

    def __init__(self, r: BootRig):
        self.r, self.pool = r, []
        m, sd = r.m, r.sd
        impl_vt = m.addr("_ZTV14FileSystemImpl") + 8
        for i in range(m.sym("_ZTV14FileSystemImpl").size // 4 - 2):
            target = m.r32(impl_vt + 4 * i) & ~1
            if any(y.addr & ~1 == target and n.startswith("_ZN14FileSystemImpl21createInstrumentsList")
                   for n, y in m.elf.symbols.items()):
                m.w32(sd.vtable + 4 * i, m.add_stub(self._list))

    def refill(self, count: int = 3 * 48) -> None:
        m = self.r.m
        new = m.addr("_Znaj")
        while len(self.pool) < count:
            self.pool.append(m.call(new, self.NAME_SIZE))

    def _list(self, mm) -> int:
        folder = mm.cstr(mm.arg(1)).strip("/")
        out, length, size_out = mm.arg(2), mm.arg(3), mm.arg(4)
        found = 0
        for key in sorted(self.r.sd.files):
            k = key.strip("/")
            if not k.startswith(folder + "/") or "/" in k[len(folder) + 1:] or found >= length:
                continue
            name = k[len(folder) + 1:]
            number, _, rest = name.partition(" ")
            if not name.lower().endswith(".pti") or not number.isdigit() or len(number) > 2 or not rest:
                continue
            idx = int(number)
            if not 1 <= idx <= 48 or mm.r32(out + 4 * (idx - 1)) or not self.pool:
                continue
            text = rest[:-4].encode("latin-1")[:self.NAME_SIZE - 1] + bytes(1)
            buffer = self.pool.pop()
            mm.write(buffer, text)
            mm.w32(out + 4 * (idx - 1), buffer)
            if size_out:
                mm.w32(size_out, mm.r32(size_out) + len(self.r.sd.files[key]))
            found += 1
        return found


def save_copy(r: BootRig, name: str, with_notes: bool) -> int:
    m = r.m
    LISTS[0].refill()
    ok = m.call(m.addr("_ZN12cFileManager15saveProjectCopyEPKcS1_b"), m.addr("newFileManager"),
                m.put_str("Templates"), m.put_str(name), 1 if with_notes else 0, max_insns=100_000_000)
    settle(r)
    return ok


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    axf, source, synths = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])

    r = BootRig(axf)
    m, sd = r.m, r.sd
    r.card_from(source, NAME, workspace=False)
    sd.dirs.add("System")
    for folder in ("System/Synths", "Synths"):
        sd.dirs.add(folder)
        for f in synths.glob("*.psyn"):
            sd.files[f"{folder}/{f.name}"] = f.read_bytes()
    r.boot()
    for _ in range(3000):
        r.loop()
        r.interrupt()
    lists = InstrumentLists(r)
    LISTS.append(lists)
    lists.refill()
    r.open_project(NAME)
    settle(r)

    name, path, flag = fm_state(r)
    check(name == NAME and path == "Projects", f"the open project is the source ({name!r}, {path!r})")
    m.write(m.addr("mtProject") + MT_VALUES + NOT_SAVED_FLAG, bytes((flag | 1,)))   # an unsaved change
    own_before = files_under(sd, f"Projects/{NAME}")
    source_tracklen = records(own_before.get("mods.bin", b"")).get(TRACKLEN_RECORD, b"")

    # 1. Leave out
    check(save_copy(r, "T1", False) == 1, "Save as Template T1 (Leave out) starts")
    t1 = files_under(sd, "Templates/T1")
    check("project.mt" in t1 and mt_name(t1["project.mt"]) == "T1", "T1: project.mt names the template")
    patterns = sorted(k for k in t1 if k.startswith("patterns/") and k.endswith(".mtp"))
    check(patterns == ["patterns/pattern_01.mtp"], f"T1: one pattern, pattern 1 ({patterns[:4]})")
    p1 = t1.get("patterns/pattern_01.mtp", b"")
    src1 = own_before.get("patterns/pattern_01.mtp", b"")
    check(len(p1) == 0x4030, f"T1: pattern 1 is a whole pattern file in CE's format ({len(p1)} bytes)")
    check(len(p1) == 0x4030 and steps_empty(p1), "T1: every step of pattern 1 is empty")
    kept = track_lengths(src1)
    check(len(p1) == 0x4030 and len(kept) in (8, TRACKS) and track_lengths(p1)[:len(kept)] == kept,
          f"T1: pattern 1's track lengths kept ({track_lengths(p1) if p1 else None})")
    src_instruments = sorted(k for k in own_before if k.startswith("instruments/") and k.endswith(".pti"))
    t1_instruments = sorted(k for k in t1 if k.startswith("instruments/") and k.endswith(".pti"))
    check(t1_instruments == src_instruments, f"T1: the same instruments ({len(t1_instruments)} of {len(src_instruments)})")
    check(all(len(t1[k]) == len(own_before[k]) for k in t1_instruments if k in own_before),
          "T1: every instrument whole, sample included (sizes match the source's)")
    meta = t1.get("patterns/patternsMetadata", b"")
    if meta:
        others = [i for i in range(256) if i != 1 and
                  any(meta[METADATA_HEADER + i * METADATA_RECORD:METADATA_HEADER + (i + 1) * METADATA_RECORD])]
        check(not others, f"T1: no pattern names but pattern 1's ({others[:4]})")
    else:
        check(False, "T1: patterns metadata written")
    recs = records(t1.get("mods.bin", b""))
    check(bool(recs), "T1: mods.bin written")
    check(COLORSONG_RECORD not in recs, "T1: no Color Song record")
    tl = recs.get(TRACKLEN_RECORD)
    check(tl is None or (len(tl) == 17 and tl[0] == 1), f"T1: Track Length holds pattern 1 only ({None if tl is None else len(tl)})")
    if source_tracklen and any(source_tracklen[i] == 1 for i in range(0, len(source_tracklen), 17)):
        check(tl is not None, "T1: pattern 1's track lengths are in its record")
    name, path, flag = fm_state(r)
    check((name, path) == (NAME, "Projects"), f"after T1: still the source project ({name!r}, {path!r})")
    check(flag & 1 == 1, f"after T1: the unsaved change still shows ({flag})")
    check(files_under(sd, f"Projects/{NAME}") == own_before, "after T1: the project's own folder is unchanged")

    # 2. Include
    check(save_copy(r, "T2", True) == 1, "Save as Template T2 (Include) starts")
    t2 = files_under(sd, "Templates/T2")
    ws_now = {k: v for k, v in files_under(sd, "Workspace/patterns").items() if k.endswith(".mtp")}
    t2_patterns = {k[len("patterns/"):]: v for k, v in t2.items() if k.startswith("patterns/") and k.endswith(".mtp")}
    check(t2_patterns == ws_now and len(ws_now) > 1, f"T2: the Workspace's {len(ws_now)} patterns, byte for byte")
    check(mt_name(t2.get("project.mt", b"")) == "T2", "T2: project.mt names the template")
    name, path, flag = fm_state(r)
    check((name, path) == (NAME, "Projects") and flag & 1 == 1, "after T2: still the source project, unsaved")

    # The open project itself is refused as a copy's target.
    m.write(m.addr("mtProject") + MT_VALUES + NOT_SAVED_FLAG, bytes((0,)))
    ok = m.call(m.addr("_ZN12cFileManager15saveProjectCopyEPKcS1_b"), m.addr("newFileManager"),
                m.put_str("Projects"), m.put_str(NAME), 0, max_insns=100_000_000)
    settle(r, 2000)
    check(ok == 0, "a copy onto the open project's own folder is refused")

    # 3. New from Template
    t1_before = files_under(sd, "Templates/T1")
    lists.refill()
    ok = m.call(m.addr("_ZN12cFileManager16openProjectAsNewEPcS0_"), m.addr("newFileManager"),
                m.put_str("Templates"), m.put_str("T1"), max_insns=100_000_000)
    check(ok == 1, "New from Template T1 starts")
    settle(r)
    name, path, flag = fm_state(r)
    check(name == "New Project" and path == "" and flag == 2,
          f"New from Template: New Project, no path, never saved ({name!r}, {path!r}, {flag})")
    check(mt_name(sd.files.get("Workspace/project.mt", b"")) == "New Project", "Workspace/project.mt says New Project")
    ws_instruments = {k: v for k, v in files_under(sd, "Workspace/instruments").items() if k.endswith(".pti")}
    check(len(ws_instruments) == len(t1_instruments) and
          all(len(v) > INSTRUMENT_HEADER_FILE for v in ws_instruments.values()),
          f"New from Template: every Workspace instrument has its sample ({len(ws_instruments)})")
    check(files_under(sd, "Templates/T1") == t1_before, "New from Template: the template is unchanged")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    # 4. The File screen
    texts: list[tuple[str, int, str]] = []
    for symbol, kind in (("_ZN8cDisplay14setControlTextEaPKc", "text"), ("_ZN8cDisplay15setControlText2EaPKc", "text2")):
        r.watch(m.addr(symbol), lambda mm, k=kind: texts.append(
            (k, mm.arg(1) & 0xFF, mm.cstr(mm.arg(2)) if mm.arg(2) else "")))
    m.uc.ctl_flush_tb()

    def press(button: int) -> list[tuple[str, int, str]]:
        texts.clear()
        r.press(button)
        r.release(button)
        for _ in range(60):
            r.loop()
            r.interrupt()
        return list(texts)

    def shown(got, label, kind="text"):
        return [t for k, l, t in got if l == label and k == kind]

    templates = m.addr("_ZN4mods8defaultsE") + 16
    m.write(templates, bytes((0,)))
    got = press(FILE_BUTTON)
    # The bar's eight labels, as showDefaultScreen sets them in order: New, Open, ... "", File.
    bar = [l for k, l, t in got if k == "text"]
    first = [t for k, _, t in got if k == "text"].index("New")
    labels = bar[first:first + 8]
    label6 = labels[6]
    check("Templates" not in [t for _, _, t in got], "Templates Off: no Templates label on the File screen")
    check(len(set(labels)) == 8 and shown(got, labels[7])[-1:] == ["File"], f"the File bar's eight labels ({labels})")
    press(PATTERN_BUTTON)                       # leave the File screen
    m.write(templates, bytes((1,)))
    got = press(FILE_BUTTON)
    check(shown(got, label6)[-1:] == ["Templates"], f"Templates On: Templates on button 6 ({shown(got, label6)[-2:]})")
    got = press(6)
    pairs = {(t, k) for k, _, t in got}
    want = {("New from", "text"), ("Template", "text2"), ("Save as", "text"), ("Notes", "text"),
            ("Leave out", "text2"), ("Cancel", "text")}
    check(want <= pairs, f"the Templates bar: {sorted(t for t, _ in want - pairs) or 'all labels'}")
    got = press(2)
    check("Include" in [t for k, _, t in got if k == "text2"], "Notes: one press shows Include")
    got = press(2)
    check("Leave out" in [t for k, _, t in got if k == "text2"], "Notes: a second press shows Leave out")
    got = press(6)
    check(shown(got, label6)[-1:] == ["Templates"], f"Cancel: the File bar again, with Templates ({shown(got, label6)[-2:]})")
    press(6)                                    # Templates
    got = press(0)                              # New from Template: the browser in /Templates
    line1 = {l for k, l, t in got if k == "text" and t == "Load from"}
    line2 = {l for k, l, t in got if k == "text2" and t == "Template"}
    check(len(line1 & line2) >= 1, f"New from Template: the confirm button says Load from / Template "
          f"(labels {sorted(line1)} and {sorted(line2)})")
    check(not r.failures, f"no rig failures after the File screen ({r.failures[:1]})")

    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
