#!/usr/bin/env python3
"""Run the mods' emulator tests at a chosen depth, in parallel, skipping what already passed.

    python tools/run_tests.py <mods.axf> <reference.axf> [--tier quick|release|deep] [--rig 120_rig.elf]
        [--diag diagnostic.axf] [--project "<project>"] [--jobs N] [--no-cache] [--only name]

Carried over from Modular-Trackular's runner, for CE: there are no patch mixes here, one firmware to test.

  quick    Each mod's tests, the UI and the graph. A few minutes.
  release  Quick, plus what no firmware goes to the device without: the real boot, Open and Play with
           the audio interrupt firing inside main-loop code, the worst-case project, the cost limits,
           long stress and the lockup recorder. --project is a real project to build the test projects
           from (read only) and --diag the diagnostic build. About an hour.
  deep     Release, with more seeds and longer runs, and nothing from the cache. Hours.

The cache (build/test_cache.json, local only): a job's key is the SHA-256 of the firmware files it runs on,
its arguments, and the code of the test and every module of tools/ it imports. A key that passed before
doesn't run again.

What these can't tell you, whatever they say: anything that depends on real time (overload, what a long
interrupt does to the screen, the card and the buttons), the real screen, the card's own timing, or the
cache. That's what docs/mt/DEVICE_TEST_LADDER.md is for. A pass here isn't "safe on the unit".
"""
import argparse
import ast
import concurrent.futures
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMU = ROOT / "tools" / "emu"
LIVETEST = ROOT / "build" / "emu" / "TrackerPlus_MT_livetest.axf"   # MT_LIVE_TEST_HOOKS (make livetest): test_live.py
sys.path.insert(0, str(EMU))
import cpu_limit  # noqa: E402
CACHE = ROOT / "build" / "test_cache.json"
TIMES = ROOT / "build" / "test_times.json"       # each job's last time in seconds: the longest start first
SLOW = 600                                      # s: a job over this is named at the end, to be split
# Built in WSL, not by this runner: the Synth FX plugins' rig (tools/synthfx/rig/build.sh), the pack
# (tools/synthfx/build_pack.py) and the synths' Level A (tools/synths/level_a/build.sh)
SYNTHFX_RIG = ROOT / "build" / "emu" / "synthfx_rig.axf"
SYNTHFX_PACK = ROOT / "build" / "synthfx" / "pack"
LEVEL_A = ROOT / "build" / "emu" / "synths_level_a.axf"
# DCO6's engine alone (tools/synths/dco6_level_a/build.sh, in WSL), against its Python model
DCO6_LEVEL_A = ROOT / "build" / "emu" / "dco6_level_a.axf"
# The Synth FX device test's plugins (tools/synthfx/device/build.sh, in WSL too): the SDK's examples
# and the guard tests, which test_synthfx.py's guards and the hang's boot put on the card
SYNTHFX_CARD = ROOT / "build" / "device" / "synthfx_card" / "SynthFX"
# Synth FX phase 1's firmware (commit 42a415e, built with `make plus EDITION_NAME=MT`): the built-in
# effects a version 1 project played, which test_synthfx.py's as_before compares the plugins with
SYNTHFX_BEFORE = ROOT / "build" / "emu" / "TrackerPlus_MT_p1.axf"
# Master FX's default pack (tools/masterfx/build_pack.py, in WSL) and the firmware from before the
# plugins (commit d9a6795, built with `make plus EDITION_NAME=MT`): the built-in effects that
# tools/masterfx/test_pack.py compares the pack with
MASTERFX_PACK = ROOT / "build" / "masterfx" / "pack"
MASTERFX_BEFORE = ROOT / "build" / "emu" / "TrackerPlus_MT_d9a6795.axf"
# The Master FX SDK's examples, built by build_pack.py with the pack, and the guard tests' card
# (tools/masterfx/device/build.sh, in WSL), which test_guards.py runs
MASTERFX_EXAMPLES = ROOT / "build" / "masterfx" / "examples"
MASTERFX_CARD = ROOT / "build" / "device" / "masterfx_card" / "MasterFX"
OUT = ROOT / "build" / "test_out"


def imported_files(path, seen=None):
    """The file and every module of tools/ it imports, at any depth."""
    seen = set() if seen is None else seen
    if path in seen:
        return seen
    seen.add(path)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            for folder in (EMU, ROOT / "tools"):
                f = folder / (name.split(".")[0] + ".py")
                if f.exists():
                    imported_files(f, seen)
    return seen


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Job:
    def __init__(self, name, script, *args, inputs=()):
        self.name = name
        self.script = script
        self.args = [str(a) for a in args]
        self.inputs = [Path(p) for p in inputs]

    def key(self):
        parts = [self.name, " ".join(Path(a).name if Path(a).exists() else a for a in self.args)]
        for f in sorted(imported_files(self.script)):
            parts.append(sha(f.read_bytes()))
        for f in self.inputs:
            if f.is_dir():
                for g in sorted(p for p in f.rglob("*") if p.is_file()):
                    parts.append(sha(g.read_bytes()))
            else:
                parts.append(sha(f.read_bytes()))
        return sha("\n".join(parts).encode())

    def run(self):
        OUT.mkdir(parents=True, exist_ok=True)
        log = OUT / (self.name.replace(" ", "_") + ".log")
        started = time.time()
        with open(log, "w", encoding="utf-8") as out:
            code = subprocess.run([sys.executable, str(self.script), *self.args], stdout=out,
                                  stderr=subprocess.STDOUT, cwd=ROOT).returncode
        return code, time.time() - started, log


def jobs_for(args, projects):
    mods, ref = args.mods, args.reference
    both = (mods, ref)
    e = EMU
    # test_live.py's sections, with what each needs: the release image, the test image, or a project too
    listed = subprocess.run([sys.executable, str(e / "test_live.py"), "--list"], capture_output=True, text=True,
                            check=True).stdout.split("\n")
    live_sections = [ln.split() for ln in listed if ln]

    def live_job(section, project=None):
        return Job(f"live {section.replace('_', ' ')}", e / "test_live.py", mods, LIVETEST, "--ref", ref,
                   "--only", section, *(["--project", project] if project else []),
                   inputs=[mods, ref, LIVETEST, *([project] if project else [])])

    jobs = [
        Job("step0", e / "test_step0.py", mods, inputs=[mods]),
        # no static constructor may touch SDRAM, and no data or bss section may be in it
        Job("static init", e / "test_static_init.py", mods, inputs=[mods]),
        # the audio endpoints' numbers: other devices on the hub mustn't have them (NXP's erratum ERR050101)
        Job("usb endpoints", e / "test_usb_endpoints.py", mods, inputs=[mods]),
        # Live mode's sections that need no project, each a job of its own: its memory, its stack, the console
        # and a fault (the rest play the project, below)
        *[live_job(section) for section, needs in live_sections if needs != "project"],
        # the unit's own start up to SDRAM's set-up, with all RAM junk: nothing may touch SDRAM before it
        # (the boot, play and simulator rigs all start this way too: machine.py's power-on mode)
        Job("power on", e / "test_power_on.py", mods, inputs=[mods]),
        Job("colorsong", e / "test_colorsong.py", mods, ref, inputs=both),
        Job("humanize", e / "test_humanize.py", mods, inputs=[mods]),
        Job("swing", e / "test_swing.py", mods, ref, inputs=both),
        Job("tracklen", e / "test_tracklen.py", mods, ref, inputs=both),
        Job("copypattern", e / "test_copypattern.py", mods, ref, inputs=both),
        Job("songloop", e / "test_songloop.py", mods, ref, inputs=both),
        Job("legato", e / "test_legato.py", mods, ref, inputs=both),
        Job("legato sound", e / "test_legato_sound.py", mods, inputs=[mods, ROOT / "build" / "Synths"]),
        Job("visualizer", e / "test_visualizer.py", mods, ref, inputs=both),
        Job("resample", e / "test_resample.py", mods, ref, inputs=both),
        Job("pnemqol", e / "test_pnemqol.py", mods, ref, inputs=[mods, ref, ROOT / "build" / "Synths"]),
        Job("arpfill", e / "test_arpfill.py", mods, ref, inputs=both),
        # CE's audio start against SAI1 as documented (sai_model.py): the fix's interrupt is set up and
        # clears the start-up race; firmware from before the fix stays silent with the unit's reading
        Job("sai start", e / "test_sai_start.py", mods, "--stock", MASTERFX_BEFORE, inputs=[mods, MASTERFX_BEFORE]),
        Job("sound rig", e / "test_sound_rig.py", mods, ref, inputs=both),
        # the simulator's clock on synthetic code, no firmware (docs/mt/SIMULATOR_STAGE1.md 2.4)
        Job("sim kernel", e / "test_sim_kernel.py"),
        Job("synths", e / "test_synths.py", mods, inputs=[mods]),
        Job("dco6", e / "test_dco6.py", mods, inputs=[mods, ROOT / "build" / "Synths"]),
        Job("dco6 level a", e / "test_dco6_dsp.py", DCO6_LEVEL_A,
            inputs=[DCO6_LEVEL_A, ROOT / "tools" / "synths" / "dco6_proto.py"]),
        Job("synthfx", e / "test_synthfx.py", mods, ref, "--before", SYNTHFX_BEFORE,
            inputs=both + (SYNTHFX_BEFORE, SYNTHFX_CARD)),
        Job("synthfx page", e / "test_synthfx_page.py", mods, ref, inputs=both),
        Job("synthfx plugins", ROOT / "tools" / "synthfx" / "test_runtime.py", SYNTHFX_RIG,
            inputs=[SYNTHFX_RIG, SYNTHFX_PACK, ROOT / "build" / "synthfx" / "rig"]),
        Job("synthfx pack", ROOT / "tools" / "synthfx" / "test_pack.py", LEVEL_A, SYNTHFX_PACK,
            inputs=[LEVEL_A, SYNTHFX_PACK]),
        Job("masterfx pack", ROOT / "tools" / "masterfx" / "test_pack.py", MASTERFX_BEFORE, MASTERFX_PACK,
            inputs=[MASTERFX_BEFORE, MASTERFX_PACK]),
        Job("masterfx sdk", ROOT / "tools" / "masterfx" / "check_ptmfx.py", MASTERFX_EXAMPLES, MASTERFX_PACK,
            "--firmware", mods, inputs=[mods, MASTERFX_EXAMPLES, MASTERFX_PACK]),
        Job("masterfx guards", ROOT / "tools" / "masterfx" / "test_guards.py", mods, MASTERFX_CARD,
            inputs=[mods, MASTERFX_CARD]),
        Job("masterfx objects", e / "test_masterfx.py", mods, ref, *([args.rig] if args.rig else []),
            inputs=both + ((args.rig,) if args.rig else ())),
    ]
    for section in ("ui", "graph", "dynamics", "ducks", "bus", "stress", "debounce", "project"):
        jobs.append(Job(f"masterfx {section}", e / "test_masterfx_rig.py", mods, ref, section, inputs=both))
    if args.tier == "quick":
        return jobs

    boot = e / "boot_rig.py"
    # Each interrupt renders a whole block, so closer gaps cost time and nothing a device does: it takes
    # one per block. 100,1500 made a 300 block run about 9,500 blocks, and about an hour each. On the
    # worst project one main loop is long enough for about 220 interrupts even at 300,3000, so that
    # project gets fewer main loops: 20 of them is about 4,400 blocks, and 300 would be over 5 hours.
    play_gaps = "300,3000" if args.tier == "release" else "100,1500"
    worst_loops = {"held": 300, "worst": 20 if args.tier == "release" else 60}
    jobs.append(Job("masterfx play", e / "test_masterfx_rig.py", mods, ref, "play", inputs=both))
    # USB audio with a computer attached, unplugged and attached again (CE's 7482cc8 sends only while
    # one listens): the mods' master, reverb, delay and synth parts on USB as on the speaker
    jobs.append(Job("usb audio", e / "test_usb_audio.py", mods, ref, inputs=both))
    # Each slot's cost against today's release, in instructions (tools/masterfx/compare_cost.py)
    # Stock against plain CE from the same commit (ref): CE's own costs move with each CE merge
    jobs.append(Job("masterfx cost", ROOT / "tools" / "masterfx" / "compare_cost.py", mods, MASTERFX_BEFORE,
                    "--reference", ref, inputs=[mods, MASTERFX_BEFORE, ref]))
    seeds = (1,) if args.tier == "release" else (1, 2, 3, 4)
    blocks = 20000 if args.tier == "release" else 100000
    jobs.append(Job("masterfx long stress", e / "stress_masterfx.py", mods, "--blocks", blocks,
                    *[x for s in seeds for x in ("--seed", s)], inputs=[mods]))
    if args.diag:
        jobs.append(Job("lockup recorder", e / "test_lockup_recorder.py", args.diag, inputs=[args.diag]))
        jobs.append(Job("static init diag", e / "test_static_init.py", args.diag, inputs=[args.diag]))
        jobs.append(Job("power on diag", e / "test_power_on.py", args.diag, inputs=[args.diag]))
        if projects:
            jobs.append(Job("diagnostic build, worst case", boot, args.diag, projects["worst"], "--blocks", worst_loops["worst"],
                            "--preempt", "3000,120000", "--preempt-play", play_gaps,
                            inputs=[args.diag, projects["worst"]]))
    if projects:
        for label, folder in projects.items():
            if label in ("tracklen", "synthfx", "synthfx hang") or label in POWER_ON_SOUND:
                continue
            for firmware, axf in (("mods", mods), ("reference", ref)):
                jobs.append(Job(f"boot {label} {firmware}", boot, axf, folder, "--blocks", 300, inputs=[axf, folder]))
                jobs.append(Job(f"preempt {label} {firmware}", boot, axf, folder, "--blocks", worst_loops[label],
                                "--preempt", "3000,120000", "--preempt-play", play_gaps, inputs=[axf, folder]))
        # Live mode's sections that play the project (test_live.py's top says what each checks)
        jobs += [live_job(section, Path(args.project)) for section, needs in live_sections if needs == "project"]
        # page 4 of the Pattern screen's buttons: the mods' sixth button, and Live's own place
        for name, part in (("pattern page 4", "mods"), ("live pattern page 4", "live")):
            jobs.append(Job(name, e / "test_patternpage4.py", mods, args.project, part,
                            inputs=[mods, Path(args.project)]))
        jobs.append(Job("send leak", e / "test_send_leak.py", mods, ref, projects["held"],
                        inputs=[mods, ref, projects["held"]]))
        # Resample's Trk Audio on the real boot: the recorder's gates against normal playback, the
        # take's place, the mix (docs/mt/RESAMPLE_PORT_PLAN.md step 3)
        jobs.append(Job("resample sound", e / "test_resample_sound.py", mods, ref, args.project,
                        inputs=[mods, ref, Path(args.project)]))
        # Shift+Rec and the count-in's Play: what starts with the take (step 4)
        jobs.append(Job("resample shift+rec", e / "test_resample_shiftrec.py", mods, ref, args.project,
                        inputs=[mods, ref, Path(args.project)]))
        # Trk Record: the take holds the Line In and the tracker's own sound, before the metronome (step 5)
        jobs.append(Job("resample trk record", e / "test_resample_record.py", mods, ref, args.project,
                        inputs=[mods, ref, Path(args.project)]))
        # Any instrument: the full list, the instrument kept, the track rule, no pattern write (step 6)
        jobs.append(Job("resample instruments", e / "test_resample_instruments.py", mods, ref, args.project,
                        inputs=[mods, ref, Path(args.project)]))
        # The recorder's keys, pads and MIDI with the audio interrupt firing inside them; 20 takes;
        # the pool and the tap's own instructions with 8 synth voices (step 7)
        jobs.append(Job("resample preempt", e / "test_resample_preempt.py", mods, args.project,
                        "--seeds", "1" if args.tier == "release" else "1,2,3",
                        inputs=[mods, Path(args.project)]))
        # A project's own synth patches, opened and copied by CE's code with its backslash paths
        synths = ROOT / "build" / "Synths"
        # the project maker takes a version 16 project.mt (the user's Beat Slice project), made into a clean version 17 one
        jobs.append(Job("project v16", e / "test_project_v16.py", args.project, inputs=[Path(args.project)]))
        jobs.append(Job("project patches", e / "test_project_patches.py", mods, args.project, synths,
                        inputs=[mods, Path(args.project), synths]))
        # Project Templates: Save as Template (Leave out, Include) and New from Template through CE's
        # file manager on the fake card
        jobs.append(Job("templates", e / "test_templates.py", mods, args.project, synths,
                        inputs=[mods, Path(args.project), synths]))
        # Slice Loop: looping slice notes in RAM and streamed from the card, mod Off against CE bit for
        # bit, page 2's Loop button, and the 1.2.0 slicethru.bin import (docs/mt/SLICETHRU_PORT_PLAN.md)
        jobs.append(Job("slicethru", e / "test_slicethru.py", mods, ref, args.project,
                        inputs=[mods, ref, Path(args.project)]))
        # Arp Fill's pages as CE's display code draws them, after the Pattern screen was left once: the
        # labels' values, its own control, every page saved as a picture (screen_rig.py)
        jobs.append(Job("arpfill screen", e / "test_arpfill_screen.py", mods, args.project,
                        inputs=[mods, Path(args.project)]))
        # every button and three pads on each of Arp Fill's pages, and with a question, the note list or a held
        # list up, tapped, held and with Shift, then MIDI, saves,
        # pattern switches and the card with it open: the diag13 unit run opened CE's Fill over it
        # Each press starts from the same snapshot, so every page is a job of its own; in one job, the presses
        # with the pattern playing took an hour
        def keys_job(name, *what):
            return Job(f"arpfill keys {name}", e / "test_arpfill_keys.py", mods, args.project, *what,
                       inputs=[mods, Path(args.project)])
        jobs.append(keys_job("events", "--events", "only"))
        places = subprocess.run([sys.executable, str(e / "test_arpfill_keys.py"), "--count"], capture_output=True,
                                text=True, check=True).stdout
        for page in range(int(places)):
            jobs.append(keys_job(f"page {page}", "--pages", page, "--states", "stopped"))
            for part in ("1/2", "2/2"):
                jobs.append(keys_job(f"page {page} playing {part[0]}", "--pages", page, "--states", "playing",
                                     "--how", "hold", "--part", part))
        # Acid Fill's page, saves, Undo and Cancel; Weighted Random's voices and page; my-settings.h's synths.
        # The first two skip when my-settings.h leaves their mod out
        ours = [mods, Path(args.project), ROOT / "my-settings.h"]
        jobs.append(Job("acidfill", e / "test_acidfill.py", mods, args.project,
                        inputs=ours + [ROOT / "tools" / "docs" / "acidfill_model.py"]))
        for part in ("voices", "screen"):
            jobs.append(Job(f"weighted random {part}", e / "test_wr2.py", mods, args.project, "--only", part,
                            inputs=ours))
        jobs.append(Job("more synths", e / "test_moresynths.py", mods, args.project, inputs=ours + [synths]))
        # Arp Fill's device test projects play the same after a power-on (the Workspace) as after a File
        # open: AF1 Arp once kept the source's synth macros, and every power-on played noise
        # The same for every generator that puts parts on an engine's Init patch without patch files:
        # make_masterfx_test_project.set_engine gives them the Init macros (2026-12-14)
        for label in POWER_ON_SOUND:
            for folder in projects[label]:
                jobs.append(Job(f"power-on sound {label} {folder.name}", e / "test_power_on_sound.py", mods, folder,
                                inputs=[mods, folder]))
        # The simulator (docs/mt/SIMULATOR_STAGE1.md): the whole firmware on a virtual clock, booting as
        # the unit boots with the audio interrupt on; then an 800 BPM song of 48 patterns that must play
        # through its pattern loads, with the card mods at work. Placeholder card timing: this compares
        # builds, it doesn't say a real card keeps up.
        held = projects["held"]
        for firmware, axf in (("mods", mods), ("reference", ref)):
            jobs.append(Job(f"sim boot held {firmware}", e / "sim_boot.py", axf, held, "--play", "1.0",
                            inputs=[axf, held]))
        for mod, axf in (("none", ref), ("colorsong", mods), ("copytonew", mods)):
            jobs.append(Job(f"sim songstop {mod}", e / "sim_songstop.py", axf, held, "--patterns", 48,
                            "--mod", mod, "--expect-play", inputs=[axf, held]))
        # The same boot, Open and Play with other power-on junk in RAM must play, save and time the same:
        # a difference means something read memory before writing it (test_junk_diff.py). Deep: two more
        # seeds, and every read of .noinit memory before anything wrote it, by symbol (shadow_read.py)
        seeds = "0x4D54,0x5354" if args.tier == "release" else "0x4D54,0x5354,1,2"
        jobs.append(Job("junk diff held mods", e / "test_junk_diff.py", mods, held, "--seeds", seeds,
                        inputs=[mods, held]))
        if args.tier == "deep":
            for firmware, axf in (("mods", mods), ("reference", ref)):
                jobs.append(Job(f"shadow held {firmware}", boot, axf, held, "--blocks", 100, "--shadow",
                                inputs=[axf, held]))
        jobs.append(Job("cost", e / "test_bundle_cost.py", mods, ref, projects["worst"], inputs=[mods, ref, projects["worst"]]))
        short = projects["tracklen"]
        jobs.append(Job("boot tracklen", boot, mods, short, "--blocks", 300, "--expect-tracklen", inputs=[mods, short]))
        jobs.append(Job("preempt tracklen", boot, mods, short, "--blocks", worst_loops["worst"], "--expect-tracklen",
                        "--preempt", "3000,120000", "--preempt-play", play_gaps, inputs=[mods, short]))
        jobs.append(Job("cost tracklen", e / "test_bundle_cost.py", mods, ref, short, inputs=[mods, ref, short]))
        # Synth FX at its heaviest on three PERC parts (1 voice each, PERC's limit), under the worst
        # pattern: mods only (CE has no insert)
        fx = projects["synthfx"]
        jobs.append(Job("boot synthfx", boot, mods, fx, "--blocks", 300, "--expect-synthfx", "--expect-usb",
                        inputs=[mods, fx]))
        jobs.append(Job("preempt synthfx", boot, mods, fx, "--blocks", worst_loops["worst"], "--expect-synthfx",
                        "--preempt", "3000,120000", "--preempt-play", play_gaps, inputs=[mods, fx]))
        # A project whose plugin never returns (GuardHang): the Open hangs with the start marker on
        # the card, and a second start from that card is in safe mode and plays
        hang = projects["synthfx hang"]
        jobs.append(Job("boot synthfx hang", boot, mods, hang, "--blocks", 100, "--card-files", SYNTHFX_CARD,
                        "--expect-hang", inputs=[mods, hang, SYNTHFX_CARD]))
    return jobs


# The device test projects test_power_on_sound.py checks, by generator. "engines": one Init project per
# engine of make_masterfx_test_project's ladders (OXIDE is in none); "dco6": E1-E3, the DCO6 set's
# projects without patch files (E4 and E5 ship patches, made on the rig); "slicethru": SL1-SL4, whose
# instruments 11 and 12 once named the template's sample, not their own, and played silence there
POWER_ON_SOUND = ("arpfill", "pnemqol", "songloop", "engines", "dco6", "slicethru")


def make_projects(source, parent):
    """The test projects, in a temporary folder: 8 voices held, and the worst case. Both with their effects.
    The third is the worst case with a track length on every track of every pattern, from a 1.2.0 tracklen.bin.
    The fourth is the worst case on PERC with Synth FX at its heaviest on every part. The fifth is one ACD
    voice with GuardHang in FX1, the plugin that never returns. Last, the device test projects of POWER_ON_SOUND."""
    import make_arpfill_test_projects
    import make_dco6_test_projects
    import make_masterfx_test_project as maker
    import make_pnemqol_test_projects
    import make_slicethru_test_projects
    import make_songloop_test_projects
    from test_tracklen import side_file
    short = maker.make(source, parent, "tracklen", keep_masterfx=True, worst=True)
    (short / "mods.bin").unlink(missing_ok=True)
    (short / "tracklen.bin").write_bytes(side_file([(p, {t: t % 7 + 1 for t in range(16)}) for p in range(1, 256)]))
    return {"held": maker.make(source, parent, "held", keep_masterfx=True),
            "worst": maker.make(source, parent, "worst", keep_masterfx=True, worst=True),
            "tracklen": short,
            "synthfx": maker.make_synthfx(source, parent),
            "synthfx hang": maker.make_plugin_project(source, parent, maker.PLUGIN_LADDER[-1], "synthfx hang"),
            "arpfill": make_arpfill_test_projects.make_all(Path(source), parent / "arpfill"),
            "pnemqol": make_pnemqol_test_projects.make_all(Path(source), parent / "pnemqol"),
            "songloop": [make_songloop_test_projects.make(Path(source), parent / "songloop")],
            "engines": [maker.make(source, parent / "engines", name, voices, engine=engine)
                        for name, voices, _, engine in (maker.ENGINE_LADDER[:7] + maker.SYNTHS_LADDER[:2])],
            "dco6": [maker.make(source, parent / "dco6", name, voices, engine="DCO6")
                     for name, voices, values in make_dco6_test_projects.DCO6_LADDER if values is None],
            "slicethru": make_slicethru_test_projects.make(Path(source), parent / "slicethru")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mods", type=Path)
    ap.add_argument("reference", type=Path)
    ap.add_argument("--tier", default="quick", choices=("quick", "release", "deep"))
    ap.add_argument("--rig", type=Path)
    ap.add_argument("--diag", type=Path)
    ap.add_argument("--project", type=Path)
    ap.add_argument("--jobs", type=int, default=cpu_limit.allowed())
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--only")
    args = ap.parse_args()
    cpu_limit.apply()
    args.jobs = min(args.jobs, cpu_limit.allowed())

    missing = [f"{p.relative_to(ROOT)}: build it (see SYNTHFX_RIG in tools/run_tests.py)"
               for p in (SYNTHFX_RIG, SYNTHFX_PACK, LEVEL_A) if not p.exists()]
    if not LIVETEST.exists():
        missing.append(f"{LIVETEST.relative_to(ROOT)}: build it with make livetest")
    if args.tier != "quick":
        if not args.diag:
            missing.append("--diag: the lockup recorder wouldn't be tested")
        if not args.project:
            missing.append("--project: the real Play path wouldn't be tested")
    if missing:
        print("The tests need:\n  " + "\n  ".join(missing))
        return 2

    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    use_cache = not args.no_cache and args.tier != "deep"
    temp = Path(tempfile.mkdtemp(prefix="mt_tests_"))
    try:
        projects = make_projects(args.project, temp) if args.project else {}
        jobs = jobs_for(args, projects)
        if args.only:
            jobs = [j for j in jobs if args.only in j.name]
        to_run = []
        for job in jobs:
            job.cache_key = job.key()
            if use_cache and cache.get(job.cache_key) == "pass":
                print(f"  cached   {job.name}")
            else:
                to_run.append(job)
        print(f"{len(to_run)} to run of {len(jobs)}, tier {args.tier}", flush=True)
        # The longest first, so that no long one is left running alone at the end; one with no time yet before them
        times = json.loads(TIMES.read_text()) if TIMES.exists() else {}
        to_run.sort(key=lambda j: -times.get(j.name, float("inf")))
        failed, slow = [], []
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            running = {pool.submit(j.run): j for j in to_run}
            for done in concurrent.futures.as_completed(running):
                job = running[done]
                code, seconds, log = done.result()
                print(f"  {'pass' if code == 0 else 'FAIL'}     {job.name} ({seconds:.0f} s)", flush=True)
                times[job.name] = round(seconds)
                TIMES.parent.mkdir(parents=True, exist_ok=True)
                TIMES.write_text(json.dumps(times, indent=0))
                if seconds > SLOW:
                    slow.append(f"{job.name} ({seconds / 60:.0f} min)")
                if code == 0:
                    cache[job.cache_key] = "pass"
                    CACHE.parent.mkdir(parents=True, exist_ok=True)
                    CACHE.write_text(json.dumps(cache, indent=0))
                else:
                    failed.append((job.name, log))
    finally:
        shutil.rmtree(temp, ignore_errors=True)

    for name, log in failed:
        print(f"\n--- {name}: {log}")
        print("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]))
    print(f"\n{len(failed)} failed of {len(to_run)} run" if to_run else "\nAll cached.")
    if slow:
        print(f"Over {SLOW // 60} min, split them: " + ", ".join(sorted(slow)))
    print("A pass here says nothing about real time. See docs/mt/DEVICE_TEST_LADDER.md.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
