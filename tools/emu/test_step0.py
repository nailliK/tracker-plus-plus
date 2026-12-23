# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Step 0 checks on a full Tracker+ build, with the synth libraries in:

1. Config menu: the real static constructors build Config -> Mods as the 8th top-level
   group, just before Info, starting with the "Mods in build" line and then one line per
   mod; and Project Settings -> Mods as the last item of Project Settings, a group with
   one line per mod and then the "Defaults" line. Each mod's own lines are checked by
   its test (test_humanize.py, test_swing.py).
2. Settings files through CE's FileSystem interface: mods::init reads Mods/mods.cfg on a fake SD card wired into a FileSystem vtable whose
   slots are taken from the image's own FileSystemImpl vtable.

Usage: python tools/emu/test_step0.py build/emu/TrackerPlus_MT_full.axf
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import Machine  # noqa: E402

failures = 0


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures += 1


# -- 1. Config menu ---------------------------------------------------------------------------
# cMenuGroup since CE's 01c190b/ca039dc keeps its children in std::vectors (begin, end, capacity),
# configMenu.h: type@0, parentMenu@4, childs@8, childsNames@20, childsValues@32, groupName@44,
# selectedItem@48, slot@49 (52 bytes, as the image's symbols say)
# cMenuItem:  type@0, itemName@4, itemDesc@8, itemType@12, itemSetup@16
MENU_TYPE_GROUP = 1
MENU_TYPE_ITEM_LABEL = 5
GROUP_CHILDS = 8
GROUP_NAMES = 20
EXPECTED_GROUPS = ["Project Settings", "General", "MIDI", "USB", "Metronome", "Firmware",
                   "Mods", "Info"]


def group_children(m: Machine, a: int) -> list:
    """A group's children (cMenuGroup::childs), in order"""
    return [m.r32(p) for p in range(m.r32(a + GROUP_CHILDS), m.r32(a + GROUP_CHILDS + 4), 4)]


def group_names(m: Machine, a: int) -> list:
    """The names the group lists for its children (cMenuGroup::childsNames)"""
    return [m.cstr(m.r32(p)) for p in range(m.r32(a + GROUP_NAMES), m.r32(a + GROUP_NAMES + 4), 4)]


def menu_item(m: Machine, group: str, index: int) -> int:
    return group_children(m, m.addr(group))[index]


def menu_item_named(m: Machine, group: str, name: str) -> int:
    """A group's item by its name, wherever other mods' lines have put it."""
    return next(i for i in group_children(m, m.addr(group)) if m.cstr(m.r32(i + 4)) == name)


def test_menu(m: Machine) -> None:
    m.call(m.addr("_GLOBAL__sub_I_menuBase"))

    base = m.addr("menuBase")
    children, names = group_children(m, base), group_names(m, base)
    check(len(children) == 8 and len(names) == 8, "Config has 8 top-level groups",
          f"{len(children)} children, {len(names)} names")
    check(names == EXPECTED_GROUPS, "Mods sits just before Info", str(names))

    mods = m.addr("menuMods")
    check(len(children) > 6 and children[6] == mods, "slot 6 is the menuMods object")
    mods_children = group_children(m, mods)
    item = mods_children[0]
    check(m.cstr(m.r32(item + 4)) == "Mods in build", "first item: Mods in build")
    check(m.r32(item + 12) == MENU_TYPE_ITEM_LABEL, "item is a label")
    built = m.cstr(m.r32(m.r32(item + 16)))
    check(built.isdigit(), "label shows a count", built)
    if not built.isdigit():
        return
    built = int(built)
    check(len(mods_children) == 1 + built and len(group_names(m, mods)) == 1 + built,
          "Mods holds the count and one item per mod", f"{len(mods_children)} items, mods {built}")

    project = m.addr("menuProject")
    project_children = group_children(m, project)
    # CE's 11 items since its 6ff1eaa (Max tracks, the last of them); PNEM QoL's Transpose group
    # comes last when it's built (configMenu.cpp, menuProjectPnemqol).
    # Arp Fill's group (Bar length) comes after Global Swing when it's built: configMenu.cpp
    # defines menuProjectArpfill between menuProjectSwing and menuProjectHumanize.
    pnemqol = "menuProjectPnemqol" in m.elf.symbols
    arpfill = "menuProjectArpfill" in m.elf.symbols
    after_mods = ["menuProjectSwing"] + (["menuProjectArpfill"] if arpfill else []) \
        + ["menuProjectHumanize", "menuProjectMasterfx"] + (["menuProjectPnemqol"] if pnemqol else [])
    want = 12 + len(after_mods)
    check(len(project_children) == want and len(group_names(m, project)) == want,
          "Project Settings has CE's 11 items plus Mods, Global Swing, "
          + ("Arp Fill, " if arpfill else "") + "Humanize, Master FX"
          + (" and PNEM QoL" if pnemqol else ""), f"{len(project_children)} items")
    if pnemqol:
        check(project_children[want - 1:want] == [m.addr("menuProjectPnemqol")]
              and group_names(m, project)[want - 1:want] == ["PNEM QoL"], "then PNEM QoL")
    check(project_children[10:11] == [m.addr("melMaxTracks")], "CE's last item is Max tracks")
    project_mods = m.addr("menuProjectMods")
    check(project_children[11:12] == [project_mods], "after CE's items comes the Mods group")
    check(group_names(m, project)[11:12] == ["Mods"], "its name")
    check(project_children[12:12 + len(after_mods)] == [m.addr(n) for n in after_mods],
          "then Global Swing, " + ("Arp Fill, " if arpfill else "") + "Humanize and Master FX")
    if arpfill:
        check(group_names(m, project)[13:14] == ["Arp Fill"], "Arp Fill's group is named Arp Fill")
        arp_group = m.addr("menuProjectArpfill")
        check(group_names(m, arp_group) == ["Bar length", "Rests and ties", "Note placement"]
              and group_children(m, arp_group) == [m.addr("melArpfillBar"), m.addr("melArpfillRests"),
                                                    m.addr("melArpfillPlace")],
              "Arp Fill's group: Bar length, Rests and ties, then Note placement", str(group_names(m, arp_group)))
    check(m.r32(project_mods) == MENU_TYPE_GROUP and m.r32(project_mods + 4) == project,
          "a group inside Project Settings")
    pm_children = group_children(m, project_mods)
    # Templates, PNEM QoL and Live mode are one switch for the whole unit (docs/mt/TEMPLATES_PLAN.md,
    # docs/mt/PNEM_QOL_PORT_PLAN.md), so each has a line in Config -> Mods and none in Project
    # Settings -> Mods. PNEM QoL's line is a group, so the names come from the list the screen
    # shows (childsNames), not from each child's own name.
    device_wide = sum(1 for n in group_names(m, mods) if n in ("Templates", "PNEM QoL", "Live mode"))
    per_project = built - device_wide
    check(len(pm_children) == per_project + 1 and len(group_names(m, project_mods)) == per_project + 1,
          "Project Settings -> Mods holds one item per project mod and Defaults",
          f"{len(pm_children)} items, {device_wide} device-wide")
    item = pm_children[per_project]
    check(m.cstr(m.r32(item + 4)) == "Defaults", "last item: Defaults")
    check(m.r32(item + 12) == MENU_TYPE_ITEM_LABEL, "item is a label")
    check(m.cstr(m.r32(m.r32(item + 16))) == "Config > Mods", "label points at Config -> Mods")


# -- 2. Settings files through FileSystem -----------------------------------------------------
def card_path(path: str) -> str:
    """A path as FatFs on the unit finds it. CE's FileSystemImpl hands paths to FatFs as they are
    (platforms/imx/sdmmc/sd: f_open, f_stat, f_mkdir, f_unlink, f_rename, f_opendir), and FatFs's
    follow_path and create_name (platforms/imx/fatfs/source/ff.c) take '/' and '\\' both as a
    separator (IsSeparator), skip a run of them as one, and ignore one at the end. A path with or
    without a leading one starts at the root: FF_FS_RPATH is 2, so one without starts at the current
    folder, and nothing calls f_chdir, so that is the root. Written as "Workspace/0.patch".
    Not modeled: FatFs matches names without regard to case, and "." and ".." step through folders."""
    return "/".join(part for part in path.replace("\\", "/").split("/") if part)


class CardFiles(dict):
    """The fake card's files, keyed by card_path: every spelling of a path that finds a file on the
    unit finds the same one here, from the firmware's stubs and the tests alike."""

    def __init__(self, *args, **kwargs):
        super().__init__()
        self.update(*args, **kwargs)

    def __setitem__(self, key, value):
        super().__setitem__(card_path(key), value)

    def __getitem__(self, key):
        return super().__getitem__(card_path(key))

    def __delitem__(self, key):
        super().__delitem__(card_path(key))

    def __contains__(self, key):
        return isinstance(key, str) and super().__contains__(card_path(key))

    def get(self, key, default=None):
        return super().get(card_path(key), default)

    def pop(self, key, *default):
        return super().pop(card_path(key), *default)

    def setdefault(self, key, default=None):
        return super().setdefault(card_path(key), default)

    def update(self, *args, **kwargs):
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def copy(self):
        return CardFiles(self)


class CardDirs(set):
    """The fake card's folders, as card_path writes them"""

    def __init__(self, items=()):
        super().__init__(card_path(p) for p in items)

    def add(self, path):
        super().add(card_path(path))

    def discard(self, path):
        super().discard(card_path(path))

    def remove(self, path):
        super().remove(card_path(path))

    def __contains__(self, path):
        return isinstance(path, str) and super().__contains__(card_path(path))

    def update(self, *others):
        for other in others:
            super().update(card_path(p) for p in other)

    def __ior__(self, other):
        self.update(other)
        return self


def fake_clock(m: Machine, ms: int = 1000) -> None:
    """The unit's clock for a rig that doesn't boot: the platform's timer is made at start-up, and Weighted
    Random's random seed reads it when a project is loaded. Images without mods have no nowMs."""
    if "_ZN4mods5nowMsEv" in m.elf.symbols:
        m.stub_function(m.addr("_ZN4mods5nowMsEv"), lambda mm: ms)


class FakeSd:
    """Files and folders, served through stubs placed in a FileSystem vtable. Paths are matched as
    FatFs matches them (card_path), whoever writes them and however they are assigned."""

    @property
    def files(self) -> CardFiles:
        return self._files

    @files.setter
    def files(self, value) -> None:
        self._files = value if isinstance(value, CardFiles) else CardFiles(value)

    @property
    def dirs(self) -> CardDirs:
        return self._dirs

    @dirs.setter
    def dirs(self, value) -> None:
        self._dirs = value if isinstance(value, CardDirs) else CardDirs(value)

    def __init__(self, m: Machine):
        self.m = m
        self.files = CardFiles()
        self.dirs = CardDirs()
        self.handles: dict[int, list] = {}   # id -> [path, mode, position]
        self.next_handle = 0x100
        self.unexpected: list[str] = []
        self.calls: list[str] = []
        # listDirContents' name filter is a std::function, which a stub can't call: the firmware's
        # filter for each folder listed, in Python (Synth FX lists only .ptsfx files, Master FX only
        # .ptmfx: mods.cpp's ModsFileIo::list); others keep all
        self.list_filters = {"SynthFX": lambda name: name.lower().endswith(".ptsfx"),
                             "MasterFX": lambda name: name.lower().endswith(".ptmfx")}

        impl_vt = m.addr("_ZTV14FileSystemImpl") + 8
        slots = m.sym("_ZTV14FileSystemImpl").size // 4 - 2
        handlers = {
            "exists": self.exists, "mkdir": self.mkdir, "remove": self.remove,
            "openFile": self.open_file, "readFile": self.read_file,
            "writeFile": self.write_file, "closeFile": self.close_file,
            "getFileSizeEPv": self.size_of_handle,
            "getFileSizeEPKc": self.size_of_path,
            "listDirContents": self.list_dir,
            "rename": self.rename,
        }
        self.vtable = m.alloc(4 * slots, 4)
        for i in range(slots):
            target = m.r32(impl_vt + 4 * i) & ~1
            name = next((n for n, s in m.elf.symbols.items()
                         if s.addr & ~1 == target and n.startswith("_ZN14FileSystemImpl")), "?")
            func = next((h for key, h in handlers.items() if key in name), None)
            if func is None:
                func = self._unexpected(name)
            m.w32(self.vtable + 4 * i, m.add_stub(lambda mm, f=func, n=name: self._log(n, f)))
        self.obj = m.alloc(16, 4)
        m.w32(self.obj, self.vtable)

    def _log(self, name, func):
        self.calls.append(name)
        return func()

    def _unexpected(self, name):
        def f():
            self.unexpected.append(name)
            return 0
        return f

    def exists(self):
        p = self.m.cstr(self.m.arg(1))
        return int(p in self.files or p in self.dirs)

    def mkdir(self):
        self.dirs.add(self.m.cstr(self.m.arg(2)))
        return 1

    def remove(self):
        return int(self.files.pop(self.m.cstr(self.m.arg(1)), None) is not None)

    def rename(self):
        # CE's FileSystemImpl::rename is SD.rename (SdFat): the file moves; false if it isn't
        # there or the new name is taken (the mods' CeFileIo::rename checks both first)
        old, new = self.m.cstr(self.m.arg(1)), self.m.cstr(self.m.arg(2))
        if old not in self.files or new in self.files:
            return 0
        self.files[new] = self.files.pop(old)
        return 1

    def open_file(self):
        # std::tuple<bool, FileHandle> openFile(path, mode, FileHandle*): returned in
        # memory (r0), this in r1. libstdc++ lays the tuple out as {FileHandle, bool}.
        ret, path, mode = self.m.arg(0), self.m.cstr(self.m.arg(2)), self.m.arg(3)
        ok = path in self.files or mode != 0
        handle = 0
        if ok:
            handle = self.next_handle
            self.next_handle += 1
            if mode == 3:            # kWriteCreateNew
                self.files[path] = b""
            self.handles[handle] = [path, mode, 0]
            if self.m.arg(4):        # the caller's handle, for files kept open
                self.m.w32(self.m.arg(4), handle)
        self.m.w32(ret, handle)
        self.m.w32(ret + 4, int(ok))
        return ret

    def size_of_handle(self):
        return len(self.files[self.handles[self.m.arg(1)][0]])

    def size_of_path(self):
        return len(self.files[self.m.cstr(self.m.arg(1))])

    def read_file(self):
        buf, n, h = self.m.arg(1), self.m.arg(2), self.m.arg(3)
        path, _mode, pos = self.handles[h]
        data = self.files[path][pos:pos + n]
        self.m.write(buf, data)
        self.handles[h][2] += len(data)
        return len(data)

    def write_file(self):
        data, n, h = self.m.arg(1), self.m.arg(2), self.m.arg(3)
        path = self.handles[h][0]
        self.files[path] += self.m.read(data, n)
        return n

    def close_file(self):
        self.handles.pop(self.m.arg(1), None)
        return 0

    def list_dir(self):
        """listDirContents(dir, type, filter, names, namesSize, maxNameLen, int& count, char** list), as
        FileSystemImpl's: up to count names, packed into names, each at most maxNameLen long, sorted;
        kFiles (1) only, the files directly in dir."""
        m = self.m
        folder = card_path(m.cstr(m.arg(1)))
        kind, names, room, longest, count_at, entries = (m.arg(2), m.arg(4), m.arg(5), m.arg(6), m.arg(7),
                                                         m.arg(8))
        want = m.r32(count_at)
        found = []
        if kind == 1:
            for path in self.files:
                head, _, name = path.rpartition("/")
                if head == folder and name and self.list_filters.get(folder, lambda n: True)(name):
                    found.append(name)
        n = 0
        for name in sorted(found, key=str.lower):
            data = name.encode() + b"\0"
            if n == want or len(data) > room:
                break
            if len(data) - 1 > longest:
                continue
            m.write(names, data)
            m.w32(entries + 4 * n, names)
            names += len(data)
            room -= len(data)
            n += 1
        m.w32(count_at, n)
        return 0


def store_image(magic: bytes, records: list[tuple[int, int, bytes]]) -> bytes:
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return magic + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def test_files(m: Machine) -> None:
    # Boot reads mods.cfg. Saving it (mods::defaultsChanged) and the project's set
    # (mods::projectSwitchChanged) are linked in only once a mod adds a switch; until
    # then the host tests cover those paths.
    m.call(m.addr("_GLOBAL__sub_I__ZN4mods4initEP10FileSystem"))
    sd = FakeSd(m)
    init = m.addr("_ZN4mods4initEP10FileSystem")

    m.call(init, sd.obj)
    check(not sd.files and not sd.unexpected, "boot without mods.cfg: nothing read or written",
          f"{sd.files} {sd.unexpected}")

    newer = store_image(b"MTC1", [(0, 1, b"\x01\x00\x01"), (42, 1, b"\x05\x06")])
    sd.files["Mods/mods.cfg"] = newer
    m.call(init, sd.obj)
    check(any("readFile" in c for c in sd.calls), "boot reads mods.cfg through FileSystem")
    check(sd.files["Mods/mods.cfg"] == newer, "boot leaves mods.cfg untouched")
    check(not sd.unexpected, "only expected FileSystem calls", str(sd.unexpected))

    for name, data in (("damaged", newer[:-1]), ("oversized", b"MTC1" + b"\0" * 4000)):
        sd.files["Mods/mods.cfg"] = data
        m.call(init, sd.obj)
        check(not sd.unexpected and sd.files["Mods/mods.cfg"] == data,
              f"{name} mods.cfg read safely", str(sd.unexpected))
    check(not sd.handles, "every file closed", str(sd.handles))


def main() -> int:
    axf = Path(sys.argv[1])
    m = Machine(axf)
    test_menu(m)
    test_files(m)
    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
