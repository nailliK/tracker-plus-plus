#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The twelve synth parts (core/mods/moresynths.h) on the whole firmware (boot_rig.py, screen_rig.py): what a
new project starts with, all twelve on at once, the USB pairs they share, the Global Mixer's two pages, a
save and a restart, the four-synth build's record, and a project from a three-synth firmware.

  python tools/emu/test_moresynths.py <axf> <three-synth project folder> [three-synth build's axf] [four-synth build's axf]"""
import struct
import sys
from pathlib import Path

from screen_rig import ScreenRig
from sound_rig import PlayRig
from vtables import slots

SETTINGS = "_ZN18SynthPartsSettings5extraE"
SIZE = 64                       # one part's settings
VALUES, VALUES_PARTS = 18116, 19712     # mtProject.values, and its first three parts' settings
MASTER, BUTTON0 = None, None    # set from the enum in main
PLAY = 23
POOL = 112                      # AudioMemory's blocks
PNEMQOL_ID = 17                 # Mod::pnemqol
SHOTS = Path("build/emu")
failures = 0


def check(ok, what, detail=""):
    global failures
    failures += not ok
    print(("ok   " if ok else "FAIL ") + what + (f" ({detail})" if detail else ""), flush=True)


class UsbRig(ScreenRig):
    """ScreenRig with a computer listening on USB: each channel's peak, since take_usb."""

    def _fake_platform(self):
        super()._fake_platform()
        m = self.m
        self.usb = [0] * 28

        def fill(mm):
            count, channel = mm.arg(2), mm.arg(3)
            data = struct.unpack(f"<{count}h", mm.read(mm.arg(1), 2 * count))
            self.usb[channel] = max(self.usb[channel], *map(abs, data))
            return 0

        active = m.add_stub(lambda mm: 1)
        vtable, audio = m.alloc(64, 4), m.alloc(16, 4)
        for i in range(16):
            m.w32(vtable + 4 * i, active)
        fills = [s.index for s in slots(m.elf, "UsbAudioImpl") if s.method == "fillChannelData"]
        m.w32(vtable + 4 * fills[0], m.add_stub(fill))
        m.w32(audio, vtable)
        gets = [s.index for s in slots(m.elf, "PlatformImpl") if s.method == "getUsbAudio"]
        m.w32(m.r32(self.platform) + 4 * gets[0], m.add_stub(lambda mm: audio))

    def take_usb(self):
        out, self.usb = self.usb, [0] * 28
        return out


def settle(r, quiet_for=200, most=20000):
    """Main loops and audio blocks until the card has been quiet for a while."""
    quiet, before = 0, len(r.sd.calls)
    for _ in range(most):
        r.loop()
        r.interrupt()
        quiet = quiet + 1 if len(r.sd.calls) == before else 0
        before = len(r.sd.calls)
        if quiet > quiet_for:
            return
    raise RuntimeError("the card never went quiet")


def start(axf, files=None, dirs=None, project=None, workspace=True):
    r = UsbRig(axf)
    if files is not None:
        r.sd.files, r.sd.dirs = dict(files), set(dirs)
    if project:
        r.card_from(project, "Old", workspace=workspace)
    shown = [0]
    r.watch(r.m.addr("_ZN14cPatternEditor6updateEv"), lambda mm: shown.__setitem__(0, shown[0] + 1))
    r.boot()
    for _ in range(5000):
        r.loop()
        r.interrupt()
        if shown[0] > 5:
            break
    else:
        raise RuntimeError("the Pattern screen never came up")
    settle(r)
    return r


def settings(r, part=3):
    gain, voices, kind, pan = struct.unpack("<fiif", r.m.read(r.m.addr(SETTINGS) + SIZE * (part - 3), 16))
    return {"gain": gain, "voices": voices, "type": kind, "pan": pan}


def engine(r, part):
    """The part's name as the popups show it: "Synth 4 (ACD)", or (Off) with no voices."""
    result = r.m.alloc(32, 8)
    r.m.call(r.m.addr("_ZN5Synth12getSynthNameB5cxx11Ei"), result, r.synth, part)
    return r.m.read(r.m.r32(result), r.m.r32(result + 4)).decode()


def song(axf, project, blocks=700):
    """The project's first pattern from Play, on the rig made for sound."""
    r = PlayRig(axf)
    loaded = r.open_project(project)
    r.count_notes()
    r.press_play()
    left, right = r.interrupts_run(blocks)
    return left, right, r.notes, loaded, r.failures


def every_engine(axf):
    """Each engine on the card in a part of its own, saved, and a restart. The engines' Tracker and Wave
    IDs overlap (PHZ's Tracker ID is DIRT's Wave ID), so a patch can look like another engine's."""
    r = start(axf)
    m, kept = r.m, []
    for part in range(9):
        at = m.addr("mtProject") + VALUES_PARTS + SIZE * part if part < 3 else m.addr(SETTINGS) + SIZE * (part - 3)
        m.write(at + 4, struct.pack("<ii", 1, part))
    m.call(m.addr("_ZN5Synth16updateToSettingsERK11strMtValuesb"), r.synth, m.addr("mtProject") + VALUES, 1,
           max_insns=900_000_000)
    for part in range(9):
        m.call(m.addr("_ZN5Synth20savePatchToWorkspaceEi"), r.synth, part, max_insns=400_000_000)
        kept.append(engine(r, part))
    fm = m.addr("newFileManager")
    m.call(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=900_000_000)
    again = start(axf, r.sd.files, r.sd.dirs)
    got = [engine(again, part) for part in range(9)]
    check(len({n.split("(")[1] for n in kept}) == 9, "nine different engines in nine parts", f"{kept}")
    check(got == kept, "after a restart: every engine as saved", f"{got}")


def twelve(axf, files, dirs):
    """All twelve on, a voice each, over the engines of the fake card; then what each part does."""
    r = start(axf, files, dirs)
    names = [engine(r, p) for p in range(12)]
    check(not any("Off" in n or "Missing" in n for n in names), "twelve synths on at once", f"{names}")
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)
    for part in range(12):
        r.take_usb()
        top = peak_of_note(r, part)
        usb = r.take_usb()
        pair = 22 + 2 * (part % 3)
        others = [c for c in range(22, 28) if c not in (pair, pair + 1)]
        check(top > 100 and max(usb[pair:pair + 2]) > 100 and all(usb[c] < 20 for c in others),
              f"Synth {part + 1} sounds, on USB {pair + 1}/{pair + 2} only", f"peak {top}, usb {usb[22:28]}")
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    for part in range(12):
        r.m.call(test, r.synth, part, 48 + part, 1)
    tops = []
    for _ in range(150):
        r.loop()
        tops.append(max(map(abs, r.interrupt()[0])))
    for part in range(12):
        r.m.call(test, r.synth, part, 48 + part, 0)
    check(max(tops) > 200, "all twelve together", f"peak {max(tops)}")
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)
    for _ in range(300):
        r.loop()
        r.interrupt()

    pages = []
    for page in range(1, 6):
        r.press(MASTER)
        r.loop()
        r.release(MASTER)
        frame = r.shoot(12)
        frame.save(SHOTS / f"mixer{page}.png")
        pages.append(frame.strings())
    titles = [next((t for t in p if "/4" in t and t[0].isalpha()), "?") for p in pages]
    check(titles[:4] == ["Master 1/4", titles[1], "Global Mixer 3/4", "Synth Mixer 4/4"] and titles[4] == "Master 1/4",
          "Master steps through four pages and round", f"{titles}")
    print("     page 3", pages[2], "\n     page 4", pages[3], flush=True)
    r.m.write(r.m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID, b"\x01")
    r.m.write(r.m.addr("_ZN4mods7pnemqol5itemsE"), b"\x01")      # Synth Mute on
    for _ in range(3):                  # back to page 4, and mute Synth 12
        r.press(MASTER)
        r.loop()
        r.release(MASTER)
        r.shoot(4)
    before = peak_of_note(r, 11)
    r.press(BUTTON0 + 7)
    r.loop()
    r.release(BUTTON0 + 7)
    muted = r.shoot(12)
    muted.save(SHOTS / "mixer_muted.png")
    after = peak_of_note(r, 11)
    check(before > 100 and after < 20 and "Unmute" in muted.strings(), "page 4's last button mutes Synth 12",
          f"{before} then {after}")
    check(not r.failures, "no failures", str(r.failures))


def busy(axf, project):
    """The most the block pool can be asked for: a song on eight tracks, twelve synths on top, all sending."""
    r = start(axf, project=project)
    for i in range(9):
        r.m.write(r.m.addr(SETTINGS) + SIZE * i + 4, struct.pack("<ii", 1, i))
    r.m.call(r.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    r = start(axf, r.sd.files, r.sd.dirs)
    r.press(PLAY)
    r.loop()
    r.release(PLAY)
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    for n in range(700):
        if n % 60 == 0:
            for part in range(12):
                r.m.call(test, r.synth, part, 48 + part, 1)
        r.loop()
        r.interrupt()
    check(r.pool_peak() < POOL - 8 and not r.failures, "a song and twelve synths: audio blocks to spare",
          f"{r.pool_peak()} of {POOL}, {r.failures}")
    print("     free heap", r.free_heap(), r.stack_text(), flush=True)


def n_part(name):
    return name.rsplit("/", 1)[1].split(".")[0]


def enum_value(name):
    import re
    text = (Path(__file__).parents[2] / "core/interface/core/interfaceDefs.h").read_text(errors="replace")
    values = {}
    for body in re.findall(r"enum[^{;]*\{(.*?)\}", text, re.S):
        at = -1
        for item in re.sub(r"//[^\n]*|/\*.*?\*/", "", body, flags=re.S).split(","):
            m = re.match(r"\s*(\w+)\s*(?:=\s*(\w+))?", item)
            if m:
                at = at + 1 if m[2] is None else (int(m[2], 0) if m[2][0].isdigit() else values[m[2]])
                values[m[1]] = at
    return values[name]


def peak_of_note(r, part, blocks=60):
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    r.m.call(test, r.synth, part, 60, 1)
    top = 0
    for _ in range(blocks):
        r.loop()
        left, right = r.interrupt()
        top = max(top, *map(abs, left), *map(abs, right))
    r.m.call(test, r.synth, part, 60, 0)
    for _ in range(3000):               # until its release is over
        r.loop()
        if max(map(abs, r.interrupt()[0])) < 3:
            break
    return top


def main():
    global MASTER, BUTTON0
    MASTER, BUTTON0 = enum_value("interfaceButtonMaster"), enum_value("interfaceButton0")
    axf, old = sys.argv[1], Path(sys.argv[2])

    r = start(axf)
    s = settings(r)
    check(s["voices"] == 1 and "Off" not in engine(r, 3), "new project: Synth 4 on, 1 voice", f"{s} {[engine(r, p) for p in range(4)]}")
    names = [engine(r, p) for p in range(4)]
    check(all(f"({want})" in name for want, name in zip(("ACD", "FAT", "WTFM", "PERC"), names)),
          "its engines: ACD, FAT, WTFM, PERC", f"{names}")
    check(all("Off" in engine(r, p) for p in range(4, 12)), "Synths 5 to 12 Off")
    quiet = max(max(map(abs, r.interrupt()[0])) for _ in range(20))
    check(quiet < 20, "silent before a note", str(quiet))
    for part in range(4):
        top = peak_of_note(r, part)
        check(top > 200, f"Synth {part + 1} sounds", f"peak {top}")
    check(not r.failures, "no failures", str(r.failures))
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)

    r.m.call(r.m.addr("_ZN5Synth13setVoiceCountEii"), r.synth, 3, 2)
    at = r.m.addr(SETTINGS)
    r.m.write(at, struct.pack("<fi", -7.5, 2))
    r.m.write(at + 12, struct.pack("<f", 0.25))
    r.m.call(r.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    r.m.call(r.m.addr("_ZN5Synth20savePatchToWorkspaceEi"), r.synth, 3, max_insns=400_000_000)
    check(any(n.lstrip("/") == "Workspace/3.patch" for n in r.sd.files), "its patch is in the Workspace")
    want = settings(r)
    again = start(axf, r.sd.files, r.sd.dirs)
    check(settings(again) == want and "Off" not in engine(again, 3), "after a restart: its settings as saved",
          f"{settings(again)}")

    every_engine(axf)

    count = 9                           # the fake card's engines
    for i in range(9):
        at = again.m.addr(SETTINGS) + SIZE * i
        again.m.write(at + 4, struct.pack("<ii", 1, i % count))
    again.m.call(again.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    for name in [n for n in again.sd.files if n.endswith(".patch") and n.lstrip("/").startswith("Workspace/")]:
        if int(n_part(name)) > 2:
            del again.sd.files[name]    # else the saved patch's engine (PERC, and eight times ACD)
    twelve(axf, again.sd.files, again.sd.dirs)

    busy(axf, old)

    if len(sys.argv) > 4:               # a project saved by the four-synth build
        four = start(sys.argv[4])
        four.m.write(four.m.addr(SETTINGS), struct.pack("<fi", -5.5, 2))
        four.m.call(four.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
        was, names = settings(four), [engine(four, p) for p in range(4)]
        now = start(axf, four.sd.files, four.sd.dirs)
        check(settings(now) == was and [engine(now, p) for p in range(4)] == names
              and all("Off" in engine(now, p) for p in range(4, 12)) and not now.failures,
              "a four-synth build's project: its four as they were, the others Off", f"{was} {names}")

    three = start(axf, project=old, workspace=False)
    check(three.open_project("Old") & 0xFF == 1, "File > Open takes the project")
    settle(three)
    parts = [engine(three, p) for p in range(4)]
    check(settings(three)["voices"] == 0 and "Off" in parts[3], "a three-synth project: Synth 4 Off", f"{parts}")
    if len(sys.argv) > 3:
        mine, before = song(axf, old), song(sys.argv[3], old)
        loud = max(map(abs, mine[0]))
        check(mine == before and loud > 200, "and it plays sample for sample as on the three-synth build", f"peak {loud}, {mine[2]} notes, patches {mine[3]}, {mine[4]}")
    check(not three.failures, "no failures", str(three.failures))

    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
