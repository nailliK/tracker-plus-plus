#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The six synth parts (core/mods/moresynths.h) on the whole firmware (boot_rig.py, screen_rig.py): what a
new project starts with, all six on at once, the USB pairs they share, the Global Mixer's two pages, a
save and a restart, the four-synth build's record, a project from a three-synth firmware, and with
--twelve a project from the twelve-synth build both ways: its Synths 4 to 6 kept, 7 to 12 dropped, the
voices within this build's total, and its pattern steps on S7 to S12 playing nothing.

  python tools/emu/test_moresynths.py <axf> <three-synth project folder> [three-synth build's axf] [four-synth build's axf]
      [--twelve twelve-synth build's axf]"""
import struct
import sys
from pathlib import Path

from screen_rig import ScreenRig
from sound_rig import PlayRig
from vtables import slots

SETTINGS = "_ZN18SynthPartsSettings5extraE"
SIZE = 64                       # one part's settings
PARTS = 6                       # MT_SYNTH_PARTS
START = ("PERC", "ACD", "FAT", "WTFM", "VAP", "DIRT")   # my-settings.h: a new project's synths, 1 voice each
SYNTH_START = 64                # SYNTH_INSTRUMENTS_START_IDX: S1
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
    for part in range(PARTS):
        at = m.addr("mtProject") + VALUES_PARTS + SIZE * part if part < 3 else m.addr(SETTINGS) + SIZE * (part - 3)
        m.write(at + 4, struct.pack("<ii", 1, part))
    m.call(m.addr("_ZN5Synth16updateToSettingsERK11strMtValuesb"), r.synth, m.addr("mtProject") + VALUES, 1,
           max_insns=900_000_000)
    for part in range(PARTS):
        m.call(m.addr("_ZN5Synth20savePatchToWorkspaceEi"), r.synth, part, max_insns=400_000_000)
        kept.append(engine(r, part))
    fm = m.addr("newFileManager")
    m.call(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=900_000_000)
    again = start(axf, r.sd.files, r.sd.dirs)
    got = [engine(again, part) for part in range(PARTS)]
    check(len({n.split("(")[1] for n in kept}) == PARTS, "six different engines in six parts", f"{kept}")
    check(got == kept, "after a restart: every engine as saved", f"{got}")


def six(axf, files, dirs):
    """All six on, a voice each, over the engines of the fake card; then what each part does."""
    r = start(axf, files, dirs)
    names = [engine(r, p) for p in range(PARTS)]
    check(not any("Off" in n or "Missing" in n for n in names), "six synths on at once", f"{names}")
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)
    for part in range(PARTS):
        r.take_usb()
        top = peak_of_note(r, part)
        usb = r.take_usb()
        pair = 22 + 2 * (part % 3)
        others = [c for c in range(22, 28) if c not in (pair, pair + 1)]
        check(top > 100 and max(usb[pair:pair + 2]) > 100 and all(usb[c] < 20 for c in others),
              f"Synth {part + 1} sounds, on USB {pair + 1}/{pair + 2} only", f"peak {top}, usb {usb[22:28]}")
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    for part in range(PARTS):
        r.m.call(test, r.synth, part, 48 + part, 1)
    tops = []
    for _ in range(150):
        r.loop()
        tops.append(max(map(abs, r.interrupt()[0])))
    for part in range(PARTS):
        r.m.call(test, r.synth, part, 48 + part, 0)
    check(max(tops) > 200, "all six together", f"peak {max(tops)}")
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
    check(all(f"Synth {n}" in " ".join(pages[3]) for n in (5, 6)) and not any(f"Synth {n}" in " ".join(pages[3]) for n in (7, 8)),
          "page 4: Synths 5 and 6, and no other synth", f"{pages[3]}")
    r.m.write(r.m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID, b"\x01")
    r.m.write(r.m.addr("_ZN4mods7pnemqol5itemsE"), b"\x01")      # Synth Mute on
    for _ in range(3):                  # back to page 4, and mute Synth 6
        r.press(MASTER)
        r.loop()
        r.release(MASTER)
        r.shoot(4)
    before = peak_of_note(r, 5)
    r.press(BUTTON0 + 1)
    r.loop()
    r.release(BUTTON0 + 1)
    muted = r.shoot(12)
    muted.save(SHOTS / "mixer_muted.png")
    after = peak_of_note(r, 5)
    check(before > 100 and after < 20 and "Unmute" in muted.strings(), "page 4's second button mutes Synth 6",
          f"{before} then {after}")
    r.press(BUTTON0 + 7)                # past the last synth: nothing
    r.loop()
    r.release(BUTTON0 + 7)
    check(muted.strings().count("Unmute") == r.shoot(6).strings().count("Unmute"), "page 4's last button: nothing")
    check(not r.failures, "no failures", str(r.failures))


def busy(axf, project):
    """The most the block pool can be asked for: a song on eight tracks, six synths on top, all sending."""
    r = start(axf, project=project)
    for i in range(PARTS - 3):
        r.m.write(r.m.addr(SETTINGS) + SIZE * i + 4, struct.pack("<ii", 1, i))
    r.m.call(r.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    r = start(axf, r.sd.files, r.sd.dirs)
    r.press(PLAY)
    r.loop()
    r.release(PLAY)
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    for n in range(700):
        if n % 60 == 0:
            for part in range(PARTS):
                r.m.call(test, r.synth, part, 48 + part, 1)
        r.loop()
        r.interrupt()
    check(r.pool_peak() < POOL - 8 and not r.failures, "a song and six synths: audio blocks to spare",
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


def voices_of(r):
    """Each part's voices, from the settings CE hands the synth."""
    m = r.m
    first = [struct.unpack("<i", m.read(m.addr("mtProject") + VALUES_PARTS + SIZE * p + 4, 4))[0] for p in range(3)]
    return first + [settings(r, p)["voices"] for p in range(3, PARTS)]


def saved(r):
    """The project and its records into the Workspace, as CE's save does."""
    m = r.m
    m.call(m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    fm = m.addr("newFileManager")
    m.call(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=900_000_000)
    return r.sd.files, r.sd.dirs


def from_twelve(axf, twelve_axf):
    """A project saved by the twelve-synth build (its record has nine parts): Synths 4 to 6 keep their settings,
    7 to 12 are dropped, and the voices stay within this build's total, from Synth 1 on. Then the other way: what
    the twelve-synth build makes of a project this build saved (its record has three parts)."""
    for first, extra in (((2, 2, 2), (2,) * 9), ((8, 8, 8), (1,) * 8 + (0,))):
        old = start(twelve_axf)
        m = old.m
        for part, v in enumerate(first):
            m.write(m.addr("mtProject") + VALUES_PARTS + SIZE * part + 4, struct.pack("<i", v))
        for i, v in enumerate(extra):
            m.write(m.addr(SETTINGS) + SIZE * i, struct.pack("<fi", -1.0 - i, v))
        files, dirs = saved(old)
        record = [n for n in files if n.endswith("mods.bin")]
        now = start(axf, files, dirs)
        got, gains = voices_of(now), [settings(now, p)["gain"] for p in range(3, PARTS)]
        print(f"     twelve-synth project {first}+{extra}: voices here {got}, Synth 4-6 gains {gains} ({record})", flush=True)
        check(gains == [-1.0, -2.0, -3.0], "a twelve-synth project: Synths 4 to 6 keep their settings", f"{gains}")
        want = [2] * 6 if first == (2, 2, 2) else [8, 8, 0, 0, 0, 0]
        check(got == want and sum(got) <= 16, f"its voices within the 16, from Synth 1 on: {want}", f"{got}")
        check(not now.failures, "no failures", str(now.failures))
    # the other way: this build's record of three parts, on the twelve-synth build
    files, dirs = saved(now)
    back = start(twelve_axf, files, dirs)
    there = [settings(back, p)["voices"] for p in range(3, 12)]
    print(f"     this build's project on the twelve-synth build {twelve_axf}: Synth 4-12 voices {there}, Synth 4-6 gains "
          f"{[settings(back, p)['gain'] for p in range(3, 6)]}, Synth 4 {engine(back, 3)}", flush=True)
    return there


def old_steps(axf):
    """Pattern steps on S7 to S12 (instruments 70 to 75), as a twelve-synth project has them: nothing plays them,
    the Pattern screen shows them as they are, and the cursor on one, the title bar and the Instrument screen
    pick a synth this build has."""
    r = start(axf)
    m = r.m
    seq = m.addr("sequencer")
    pattern = m.call(m.addr("_ZN9Sequencer22getPatternToSaveToFileEv"), seq)  # currentPattern, as getPatternToUI
    header, track_bytes, step_bytes = 28, 1025, 8
    def put(track, step, note, instrument, fx=(0, 0)):
        m.write(pattern + header + track * track_bytes + 1 + step * step_bytes,
                struct.pack("<bB2B2Bbb", note, instrument, *fx, 0, 0, -1, -1))
    put(0, 0, 60, SYNTH_START + 6)                  # S7 on track 1, the cursor's step
    put(0, 4, 62, SYNTH_START + 11, (6, 5))         # S12 with Random Instrument (FX_TYPE_RANDOM_INSTRUMENT)
    put(1, 0, 64, SYNTH_START + 7, (8, 50))         # S8 with a synth's macro A (FX_TYPE_SEND_CC_A)
    put(2, 8, 65, SYNTH_START)                      # S1: played, the control
    m.call(m.addr("_ZN14cPatternEditor14refreshPatternEv"), m.addr("patternEditor"), max_insns=50_000_000)
    frame = r.shoot(12)
    frame.save(SHOTS / "old_steps.png")
    shown = frame.strings()
    check("S7" in shown and "S12" in shown and "S8" in shown, "the Pattern screen shows S7, S8 and S12 as they are",
          f"{[t for t in shown if t.startswith('S')]}")
    m.call(m.addr("_ZN14cPatternEditor25refreshLastUsedInstrumentEv"), m.addr("patternEditor"), max_insns=10_000_000)
    last = m.r8(m.addr("mtProject") + VALUES + 1)
    check(SYNTH_START <= last < SYNTH_START + PARTS, "the cursor on S7: a synth this build has", f"{last}")
    sent = []
    r.watch(m.addr("_Z14sendMidiNoteOnhhhb"), lambda mm: sent.append((mm.arg(0) & 0xFF, mm.arg(2) & 0xFF)))
    started = []
    r.watch(m.addr("_ZN12playerEngine6noteOnEhaahhhh"), lambda mm: started.append(mm.arg(1) & 0xFF))
    m.uc.ctl_flush_tb()
    r.press(PLAY)
    r.loop()
    r.release(PLAY)
    for _ in range(900):                            # past the pattern's 16 steps at 120 BPM
        r.loop()
        r.interrupt()
    r.press(PLAY)
    r.loop()
    r.release(PLAY)
    settle(r)
    check(sent and all(channel == 1 for _, channel in sent) and not any(i >= SYNTH_START + PARTS for i in started),
          "playing: S1's note only, nothing for S7, S8 or S12", f"synth notes {sent[:4]}, sample notes {started[:4]}")
    titled = r.shoot(6).strings()
    r.press(enum_value("interfaceButtonInstr"))
    r.loop()
    r.release(enum_value("interfaceButtonInstr"))
    screen = r.shoot(12)
    screen.save(SHOTS / "old_steps_instrument.png")
    print("     title bar", [t for t in titled if "Synth" in t], "Instrument screen", screen.strings()[:12], flush=True)
    check(not r.failures, "no failures", str(r.failures))


def main():
    global MASTER, BUTTON0
    MASTER, BUTTON0 = enum_value("interfaceButtonMaster"), enum_value("interfaceButton0")
    args = sys.argv[1:]
    twelve_axf = None
    if "--twelve" in args:
        at = args.index("--twelve")
        twelve_axf = args[at + 1]
        del args[at:at + 2]
    sys.argv[1:] = args
    axf, old = sys.argv[1], Path(sys.argv[2])

    old_steps(axf)
    if twelve_axf:
        from_twelve(axf, twelve_axf)

    r = start(axf)
    s = settings(r)
    names = [engine(r, p) for p in range(PARTS)]
    check(all(settings(r, p)["voices"] == 1 for p in range(3, PARTS)) and not any("Off" in name for name in names),
          "new project: all six on, Synths 4 to 6 at 1 voice each", f"{[settings(r, p) for p in range(3, PARTS)]} {names}")
    check(len(names) == len(START) and all(name.endswith(f"({want})") for want, name in zip(START, names)),
          "its engines: " + ", ".join(START), f"{names}")
    quiet = max(max(map(abs, r.interrupt()[0])) for _ in range(20))
    check(quiet < 20, "silent before a note", str(quiet))
    for part in range(PARTS):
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
    for i in range(PARTS - 3):
        at = again.m.addr(SETTINGS) + SIZE * i
        again.m.write(at + 4, struct.pack("<ii", 1, i % count))
    again.m.call(again.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
    for name in [n for n in again.sd.files if n.endswith(".patch") and n.lstrip("/").startswith("Workspace/")]:
        if int(n_part(name)) > 2:
            del again.sd.files[name]    # else the saved patch's engine (WTFM, VAP, DIRT)
    six(axf, again.sd.files, again.sd.dirs)

    busy(axf, old)

    if len(sys.argv) > 4:               # a project saved by the four-synth build
        four = start(sys.argv[4])
        four.m.write(four.m.addr(SETTINGS), struct.pack("<fi", -5.5, 2))
        four.m.call(four.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
        was, names = settings(four), [engine(four, p) for p in range(4)]
        now = start(axf, four.sd.files, four.sd.dirs)
        check(settings(now) == was and [engine(now, p) for p in range(4)] == names
              and all("Off" in engine(now, p) for p in range(4, PARTS)) and not now.failures,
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
