#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The synth parts of my-settings.h (core/mods/moresynths.h) on the whole firmware (boot_rig.py, screen_rig.py):
what a new project starts with, all of them on at once, USB audio (Synths 1 to 3), the Global Mixer's pages, a save
and a restart, and a project from a three-synth firmware. The image must be built with the my-settings.h the test
reads (MT_MY_SETTINGS, my_settings.py): with three MY_SYNTH_n lines it checks a true three-synth build.

  python tools/emu/test_moresynths.py <axf> <three-synth project folder> [three-synth build's axf]"""
import re
import struct
import sys
from pathlib import Path

from screen_rig import ScreenRig
from sound_rig import PlayRig
from vtables import slots
import my_settings

SETTINGS = "_ZN18SynthPartsSettings5extraE"
SIZE = 64                       # one part's settings
PARTS = my_settings.SYNTHS      # MT_SYNTH_PARTS
START = my_settings.START       # a new project's synths: engine, voices
VALUES, VALUES_PARTS = 18116, 19712     # mtProject.values, and its first three parts' settings
MASTER, BUTTON0 = None, None    # set from the enum in main
PLAY = 23
FRAME_BYTES = 8172              # kFrameControlBytes: a control past it isn't drawn
POOL = 80                       # AudioMemory's blocks (mtAudioEngine.cpp, CE's)
CARD_ENGINES = 9                # the fake card's engines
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


def model(r, engine):
    """my-settings.h's engine as the Model list names it: a place there (1 = the first; past its end, the first),
    or a name (one not on the card: the first)."""
    names = []
    for i in range(64):  # getInstrumentTypeName clamps a place past the list to the last
        result = r.m.alloc(32, 8)
        r.m.call(r.m.addr("_ZN5Synth21getInstrumentTypeNameB5cxx11Ei"), result, r.synth, i)
        name = r.m.read(r.m.r32(result), r.m.r32(result + 4)).decode()
        if names and name == names[-1]:
            break
        names.append(name)
    if isinstance(engine, int):
        return names[engine - 1] if engine <= len(names) else names[0]
    return engine if engine in names else names[0]


def song(axf, project, blocks=700):
    """The project's first pattern from Play, on the rig made for sound."""
    r = PlayRig(axf)
    loaded = r.open_project(project)
    r.count_notes()
    r.press_play()
    left, right = r.interrupts_run(blocks)
    return left, right, r.notes, loaded, r.failures


def update_to_settings(m):
    """Synth::updateToSettings: mods builds hand it the settings to write each part's voices back into."""
    return m.addr(next(n for n in ("_ZN5Synth16updateToSettingsER11strMtValuesb",
                                   "_ZN5Synth16updateToSettingsERK11strMtValuesb") if n in m.elf.symbols))


def part_settings(m, part):
    return m.addr("mtProject") + VALUES_PARTS + SIZE * part if part < 3 else m.addr(SETTINGS) + SIZE * (part - 3)


def voices_in_reach(axf):
    """A saved project whose Synth 3 CE's check finds out of range, while Synths 1 and 2 have every voice: Synth 3
    starts afresh with my-settings.h's voices, within what the parts before it leave, as a new engine's voices are
    (Synth::setInstrumentType), and each part within its patch's maxVoices (Synth::getMaxVoiceCount)."""
    r = start(axf)
    m = r.m
    first = min(my_settings.VOICES_PER_SYNTH, my_settings.TOTAL_VOICES)
    m.write(part_settings(m, 0) + 4, struct.pack("<i", first))
    m.write(part_settings(m, 1) + 4, struct.pack("<i", my_settings.TOTAL_VOICES - first))
    m.write(part_settings(m, 2) + 4, struct.pack("<i", 99))
    for part in range(3, PARTS):
        m.write(part_settings(m, part) + 4, struct.pack("<i", 0))
    fm = m.addr("newFileManager")
    m.call(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=900_000_000)
    again = start(axf, r.sd.files, r.sd.dirs)
    voices = [struct.unpack("<i", again.m.read(part_settings(again.m, p) + 4, 4))[0] for p in range(PARTS)]
    reach = [again.m.call(again.m.addr("_ZN5Synth16getMaxVoiceCountEi"), again.synth, p) for p in range(PARTS)]
    check(not again.failures and sum(voices) <= my_settings.TOTAL_VOICES and
          all(v <= most for v, most in zip(voices, reach)),
          f"Synth 3 out of range with Synths 1 and 2 at {my_settings.TOTAL_VOICES} voices: the voices stay within "
          f"MY_TOTAL_VOICES and each patch's", f"{voices}, at most {reach}, {again.failures[:1]}")


def every_engine(axf):
    """Each engine on the card in a part of its own, saved, and a restart. The engines' Tracker and Wave
    IDs overlap (PHZ's Tracker ID is DIRT's Wave ID), so a patch can look like another engine's."""
    r = start(axf)
    m, kept = r.m, []
    for part in range(PARTS):
        at = m.addr("mtProject") + VALUES_PARTS + SIZE * part if part < 3 else m.addr(SETTINGS) + SIZE * (part - 3)
        m.write(at + 4, struct.pack("<ii", 1, part % CARD_ENGINES))
    m.call(update_to_settings(m), r.synth, m.addr("mtProject") + VALUES, 1,
           max_insns=900_000_000)
    for part in range(PARTS):
        m.call(m.addr("_ZN5Synth20savePatchToWorkspaceEi"), r.synth, part, max_insns=400_000_000)
        kept.append(engine(r, part))
    fm = m.addr("newFileManager")
    m.call(m.addr("_ZN12cFileManager23setProjectStructChangedEv"), fm)
    m.call(m.addr("_ZN12cFileManager18flushWorkspaceSaveEv"), fm, max_insns=900_000_000)
    again = start(axf, r.sd.files, r.sd.dirs)
    got = [engine(again, part) for part in range(PARTS)]
    different = min(PARTS, CARD_ENGINES)
    check(len({n.split("(")[1] for n in kept}) == different, f"{different} different engines in {PARTS} parts", f"{kept}")
    check(got == kept, "after a restart: every engine as saved", f"{got}")


def all_on(axf, files, dirs):
    """All of them on, a voice each, over the engines of the fake card; then what each part does."""
    r = start(axf, files, dirs)
    names = [engine(r, p) for p in range(PARTS)]
    check(not any("Off" in n or "Missing" in n for n in names), f"{PARTS} synths on at once", f"{names}")
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)
    for part in range(PARTS):
        r.take_usb()
        top = peak_of_note(r, part)
        usb = r.take_usb()
        if part < 3:                    # CE's three synth pairs
            pair = 22 + 2 * part
            others = [c for c in range(22, 28) if c not in (pair, pair + 1)]
            check(top > 100 and max(usb[pair:pair + 2]) > 100 and all(usb[c] < 20 for c in others),
                  f"Synth {part + 1} sounds, on USB {pair + 1}/{pair + 2} only", f"peak {top}, usb {usb[22:28]}")
        else:
            check(top > 100 and all(usb[c] < 20 for c in range(22, 28)),
                  f"Synth {part + 1} sounds, in the master mix and on no synth pair", f"peak {top}, usb {usb[22:28]}")
    test = r.m.addr("_ZN5Synth15triggerTestNoteEiib")
    for part in range(PARTS):
        r.m.call(test, r.synth, part, 48 + part, 1)
    tops = []
    for _ in range(150):
        r.loop()
        tops.append(max(map(abs, r.interrupt()[0])))
    for part in range(PARTS):
        r.m.call(test, r.synth, part, 48 + part, 0)
    check(max(tops) > 200, "all together", f"peak {max(tops)}")
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)
    for _ in range(300):
        r.loop()
        r.interrupt()

    total = 3 + (PARTS - 3 + 7) // 8    # page 3 holds CE's three synths, each page after it eight
    pages = []
    overflows = r.m.addr("_ZN11displayList9overflowsE")
    before = r.m.r32(overflows)
    for page in range(1, total + 2):
        r.press(MASTER)
        r.loop()
        r.release(MASTER)
        frame = r.shoot(12)
        frame.save(SHOTS / f"mixer{page}.png")
        pages.append(frame.strings())
        size = 4 * len(r.frames[-1])
        print(f"     page {page}, {size} bytes of {FRAME_BYTES}", pages[-1], flush=True)
        check(size <= FRAME_BYTES, f"page {page} fits a frame", f"{size} bytes")
    check(r.m.r32(overflows) == before, "no control left out or thrown away for size",
          f"{r.m.r32(overflows) - before}")
    titles = [next((t for t in p if f"/{total}" in t and t[0].isalpha()), "?") for p in pages]
    want = ["Master 1/%d" % total, titles[1], "Global Mixer 3/%d" % total] + \
           [f"Synth Mixer {k}/{total}" for k in range(4, total + 1)] + ["Master 1/%d" % total]
    check(titles == want, f"Master steps through {total} pages and round", f"{titles}")

    def shown(page):
        return {int(n) for n in re.findall(r"\bSynth (\d+)\b", " ".join(page))}

    check(shown(pages[2]) == {1, 2, 3}, "page 3: Synths 1 to 3", f"{pages[2]}")
    for k in range(4, total + 1):
        first = 4 + 8 * (k - 4)
        want_shown = set(range(first, min(first + 7, PARTS) + 1))
        check(shown(pages[k - 1]) == want_shown, f"page {k}: Synths {min(want_shown)} to {max(want_shown)}",
              f"{pages[k - 1]}")
    if PARTS > 3:
        r.m.write(r.m.addr("_ZN4mods8defaultsE") + PNEMQOL_ID, b"\x01")
        r.m.write(r.m.addr("_ZN4mods7pnemqol5itemsE"), b"\x01")      # Synth Mute on
        for _ in range(total - 1):      # round to the last page, and mute the last synth
            r.press(MASTER)
            r.loop()
            r.release(MASTER)
            r.shoot(4)
        last = PARTS - 1
        column = (last - 3) % 8
        before = peak_of_note(r, last)
        r.press(BUTTON0 + column)
        r.loop()
        r.release(BUTTON0 + column)
        muted = r.shoot(12)
        muted.save(SHOTS / "mixer_muted.png")
        after = peak_of_note(r, last)
        check(before > 100 and after < 20 and "Unmute" in muted.strings(),
              f"page {total}'s button {column + 1} mutes Synth {PARTS}", f"{before} then {after}")
        if column < 7:
            r.press(BUTTON0 + 7)        # past the last synth: nothing
            r.loop()
            r.release(BUTTON0 + 7)
            check(muted.strings().count("Unmute") == r.shoot(6).strings().count("Unmute"),
                  f"page {total}'s last button: nothing")
    check(not r.failures, "no failures", str(r.failures))


def busy(axf, project):
    """The most the block pool can be asked for: a song on eight tracks, every synth on top, all sending."""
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
    print(f"     {PARTS} synths and a song: {r.pool_peak()} audio blocks at most, of {POOL}", flush=True)
    check(r.pool_peak() < POOL and not r.failures, "a song and every synth: the audio blocks fit",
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
    names = [engine(r, p) for p in range(PARTS)]
    if PARTS > 3:
        voices = [settings(r, p)["voices"] for p in range(3, PARTS)]
        check(voices == [v for _, v in START[3:]], f"new project: Synths 4 to {PARTS} with my-settings.h's voices",
              f"{voices} {names}")
    else:
        check(SETTINGS not in r.m.elf.symbols, "three synths: no settings outside the project file")
    wants = [model(r, want) for want, _ in START]
    check(len(names) == len(START) and all(name.endswith(f"({want})") == (v > 0)
                                           for want, (_, v), name in zip(wants, START, names)),
          "its engines: " + ", ".join(f"{want} {v}" for want, (_, v) in zip(wants, START)), f"{names}")
    quiet = max(max(map(abs, r.interrupt()[0])) for _ in range(20))
    check(quiet < 20, "silent before a note", str(quiet))
    for part in [p for p, (_, v) in enumerate(START) if v > 0]:
        top = peak_of_note(r, part)
        check(top > 200, f"Synth {part + 1} sounds", f"peak {top}")
    check(not r.failures, "no failures", str(r.failures))
    print("     free heap", r.free_heap(), "audio blocks", r.pool_peak(), f"of {POOL};", r.stack_text(), flush=True)

    if PARTS > 3:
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

    voices_in_reach(axf)
    every_engine(axf)

    if PARTS > 3:
        for i in range(PARTS - 3):
            at = again.m.addr(SETTINGS) + SIZE * i
            again.m.write(at + 4, struct.pack("<ii", 1, i % CARD_ENGINES))
        again.m.call(again.m.addr("_ZN4mods16onWorkspaceSavedEv"), max_insns=100_000_000)
        for name in [n for n in again.sd.files if n.endswith(".patch") and n.lstrip("/").startswith("Workspace/")]:
            if int(n_part(name)) > 2:
                del again.sd.files[name]    # else the saved patch's engine (WTFM, VAP, DIRT)
        all_on(axf, again.sd.files, again.sd.dirs)
    else:
        all_on(axf, None, None)

    busy(axf, old)

    three = start(axf, project=old, workspace=False)
    check(three.open_project("Old") & 0xFF == 1, "File > Open takes the project")
    settle(three)
    if PARTS > 3:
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
