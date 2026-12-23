#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Does a test project play the same after a power-on as after a File open?

    python tools/emu/test_power_on_sound.py <firmware.axf> <project folder> [<project folder> ...]

A device test opens its project from File once, and every power-on after that opens it from the Workspace.
The two loads differ: CE resets a synth part's six macro values only when the part opens without a
Workspace patch (WorkspaceProjectLoad.cpp, loadProjectFromWorkspaceFinish), which is the File open of a
project that has no patch files, as our generated ones have none. So a project whose stored macros aren't
the Init patch's plays one sound on the first open and another on every power-on. Arp Fill's AF1 Arp did:
it kept the source project's macros, and every power-on played ACD loud and noisy (2026-12-13, on the
unit and on this rig).

For each project, on the boot rig:
  1. An empty card with the project, File > Open (CE writes the Workspace). The parts' macros in RAM then
     have to be the ones the project stores.
  2. A power-on with that card (the boot opens the Workspace), Play, BLOCKS blocks recorded.
  3. A power-on with that card, File > Open again, Play, recorded.
2 and 3 have to sound the same: the difference between them under 3 % of the signal's RMS (-30 dB).
What this can't show: anything inside the closed engines, the unit's output stage, or a project with its
own patch files (CE keeps the stored macros on both paths then).
"""
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from boot_rig import BootRig  # noqa: E402
from make_masterfx_test_project import ce  # noqa: E402
from test_templates import InstrumentLists  # noqa: E402

PLAY = 23
BLOCKS = 300
SLOT_KEY = 0x30                 # SynthPartSettings up to the sends: gain, voices, engine, pan, patch name
SLOT_TYPE = 8                   # synthType: not part of the key (part_macros)
SLOT_MACROS, MACROS = 0x38, 6   # macroValue[kSynthMacrosCount]
PARTS = 3
MOST_DIFFERENCE = 0.03

failures = 0


def check(ok, what):
    global failures
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    failures += 0 if ok else 1


def rig(axf, card=None, name=None, folder=None):
    """A booted rig on the Pattern screen. card: the card's files and folders; folder: a project put on an
    empty card instead. name: File > Open of that project after the boot."""
    r = BootRig(axf)
    if card:
        r.sd.files, r.sd.dirs = dict(card[0]), set(card[1])
    if folder:
        r.card_from(folder, name, workspace=False)
    updates, notes = [0], [0]
    r.watch(r.m.addr("_ZN14cPatternEditor6updateEv"), lambda mm: updates.__setitem__(0, updates[0] + 1))
    r.watch(r.m.addr("_ZN9Sequencer10sendNoteOnEhPNS_9strPlayer14strPlayerTrack11strSendStepE"),
            lambda mm: notes.__setitem__(0, notes[0] + 1))
    lists = InstrumentLists(r)
    r.boot()
    for _ in range(3000):
        r.loop()
        r.interrupt()
        if updates[0] > 5:
            break
    else:
        raise RuntimeError("the Pattern screen never came up")
    quiet(r)
    if name:
        lists.refill()
        r.open_project(name)
        quiet(r)
    return r, notes


def quiet(r):
    """Main loops until the card has been left alone for 200 of them: the load and its saves are done."""
    before, still = len(r.sd.calls), 0
    for _ in range(20000):
        r.loop()
        r.interrupt()
        still = still + 1 if len(r.sd.calls) == before else 0
        before = len(r.sd.calls)
        if still > 200:
            return
    raise RuntimeError("the card never went quiet")


def part_macros(r, stored):
    """Each part's macros in mtProject, found by the start of its record as the project file stores it.
    The engine field is left out: a part with a patch file takes its engine from the patch, and a project
    saved before CE's 95333a0 stores the engines by another numbering (a copy of a real project: 6, 0, 2
    in the file, 1, 3, 8 in RAM)."""
    project = r.m.sym("mtProject")
    ram = r.m.read(project.addr, project.size)
    out = []
    for part in range(PARTS):
        record = stored[ce.SLOT_RECORDS + part * ce.SLOT_RECORD_SIZE:][:SLOT_KEY]
        found = re.search(re.escape(record[:SLOT_TYPE]) + b".{4}" + re.escape(record[SLOT_TYPE + 4:]), ram, re.S)
        if not found:
            return None
        at = found.start()
        out.append(bytes(ram[at + SLOT_MACROS:at + SLOT_MACROS + MACROS]))
    return out


def play(r, notes):
    # the delay and reverb returns (CC 79, 80) at 0: CE's reverb runs from boot, and the two runs reach
    # Play a different time after it, so with the reverb they differ in plain CE too
    for cc in (79, 80):
        r.m.call(r.m.addr("_Z19changeMixerOnMidiCChh"), cc, 0, max_insns=10_000_000)
    r.press(PLAY)
    r.loop()
    r.interrupt()
    r.release(PLAY)
    samples = []
    for _ in range(BLOCKS):
        r.loop()
        left, right = r.interrupt()
        samples += left
        samples += right
    return samples, notes[0]


def rms(values):
    return (sum(v * v for v in values) / max(len(values), 1)) ** 0.5


def project(axf, folder):
    name = folder.name
    stored = (folder / "project.mt").read_bytes()
    want = [stored[ce.SLOT_RECORDS + p * ce.SLOT_RECORD_SIZE + SLOT_MACROS:][:MACROS] for p in range(PARTS)]

    r, _ = rig(axf, name=name, folder=folder)
    opened = part_macros(r, stored)
    check(opened is not None and not r.failures, f"{name}: File > Open on an empty card ({r.failures})")
    check(opened == want, f"{name}: the macros a File open leaves are the ones the project stores "
                          f"({[list(m) for m in opened or []]} against {[list(m) for m in want]})")
    card = (dict(r.sd.files), set(r.sd.dirs))
    del r

    r, notes = rig(axf, card)
    boot, boot_notes = play(r, notes)
    boot_failures = r.failures
    del r
    r, notes = rig(axf, card, name)
    reopen, reopen_notes = play(r, notes)
    check(not boot_failures and not r.failures and boot_notes and reopen_notes,
          f"{name}: both play notes ({boot_notes}, {reopen_notes}), no failures ({boot_failures}, {r.failures})")
    difference = rms([a - b for a, b in zip(boot, reopen)]) / max(rms(reopen), 1)
    check(difference < MOST_DIFFERENCE,
          f"{name}: a power-on plays as a File open does: peak {max(map(abs, boot))} against "
          f"{max(map(abs, reopen))}, RMS {rms(boot):.0f} against {rms(reopen):.0f}, "
          f"difference {100 * difference:.1f} % of the signal")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    axf = sys.argv[1]
    for folder in sys.argv[2:]:
        project(axf, Path(folder))
    print(f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
