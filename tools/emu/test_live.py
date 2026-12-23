# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode, on the boot rig (the unit's own power-on start, junk RAM, SDRAM locked until main sets it up).

Sections, each on its own boots (--only runs some; without it, all; each prints PASS/FAIL lines):

memory (Task 5): the engine's memory is one raw block in SDRAM, taken from sample memory.
  - mods::live::memory::block is in SDRAM, in the .noinit region (EXTERNAL_RAM), not in a data or bss
    section, and nothing before main touches SDRAM (the boot rig's power-on mode stops a run that does).
  - The block is the 4 KB guard + the 32 KB stack + sizeof(Parts) + the engine's pools (tl::Pools: its checker,
    function table, nodes, events and controls), which fill the rest of MY_LIVE_MEMORY_KIB; the engine has no
    buffer of its own outside it.
  - SAMPLE_MEMORY_SIZE is the baseline's minus my-settings.h's MY_LIVE_MEMORY_KIB, and the block fits in it. The baseline is the mods build's formula without Live mode, ((60 * 1024 - 64 - 96 - 32 -
    MY_MODS_MEMORY_KIB) * 1024) - 6 MiB, which is what the build without MT_HAS_LIVE has (core/source/mtStructs.h).
  - Live mode Off in Mods/mods.cfg: after boot and 300 blocks not one byte of the block was written, and
    its switch (what mods::liveOn() reads, an inline read) is Off. With it On, it reads On.

stack (Task 6, the test image only: MT_LIVE_TEST_HOOKS): Live mode's own 32 KB stack on the PSP.
  - mods::live::testDeepCall(depth) recurses depth times with 1 KB frames through callOnStack: 20 is ok
    and its high-water mark is 20 to 32 KB; 34 runs into the guard and returns overflow (caught, not
    hung); after that a call returns stopped without running.
  - The main stack's high-water mark is the boot's: the calls don't use the MSP beyond a few words.
  - With the audio interrupt fired inside the call (the boot rig's preempt, modelling the CPU: its frame
    on the PSP, the handler on the MSP), the handler runs on the main stack and the call finishes ok.

console (Task 7): the dev console's serial port is in release builds (still turned on only by /.develop), and its
  output ring is in SDRAM.
  - DevConsole_RxBytes is in the mods image and not in the MT_NO_MODS reference image (plain CE).
  - txBuffer is in the .noinit SDRAM region (EXTERNAL_RAM), not DTCM; DTCM keeps tools/mem_budget.py's floor.
  - With Live mode On or Off the console holds no Live text.

fault (Task 7 fix): a fault in the mods image with the serial port off (no /.develop) is a plain spin, as
  before the console was in release builds: forced MemManage, BusFault, UsageFault and HardFault (not a
  semihosting breakpoint) never reach USB_PollFromFault. With the port on they do.

The sections of Task 16 (Live on and off) open the project given with --project, on the livetest image, whose
testReceive and testSend hooks stand for the serial port. The rig calls tl::Runtime::tick itself, as the audio
interrupt will from Task 17 on: until then the engine's notes reach the host (mods::live::Host::counts), not the ear.

switch: setLive(true) and (false) from the main loop: the state, `@! live on=` events, hello with Live
  off, err code=off; the transport (isPlay, getSeqTimer) and the project's bytes and files untouched; Live off after a
  power-on; the switch turned Off in Config while Live is on turns Live off; refused with the switch Off and during a
  project open and an export; the synths and instruments as the project has them; a change of a synth's voices or an
  instrument's name reaches the engine; setcps sets the project's tempo.
silence: the song plays on with Live, as a sequencer does next to Tidal: Live on and off stop none of its notes, and its
  steps play while Live is on.
open_while_on, new_while_on: File > Open, and New Project, with Live on and a pattern playing: Live is off and its notes stopped
  before the first byte of mtProject changes, no live note starts after, and the project in RAM and in the Workspace is
  the same as when it is opened without Live.
update_time: 16 dense patterns, a clock that runs with the instructions: update()'s longest pass, against the
  engine's lookahead.
The sections of Task 18, the host's notes, on LV1 (make_live_test_projects.py), made afresh from --project:

notes: which player plays which instrument and note, in the engine's block; Stop; the controls, held for one note.
synths: a chord, its note-offs, a synth on a sample track, one pitch from two patterns, controls a synth doesn't take.
mute: a muted sample track, a synth track muted while its note sounds (note-off in the next block), CE's synths' mute.
finished: a one-shot's end is reported once, by its own id; a loop's never.
instrument_replaced: through CE's own code while Live plays, a .wav and a .pti into instrument 1 (the Sample Loader's
  importSamplesToProject), a synth patch loaded (Synth::loadPatch) and the instrument deleted: Live plays the new sound by
  its new name and nothing to an empty slot, and the editor is told.
track_mode_lowered, synth_off: no note to a hidden track, a synth without voices.
lit: the events of `lit on`: slot, hash, the range of the sound's name in the body, a step for each note.
carried_nudge, carried_arp, carried_roll: the song after Live off, note for note as without Live, with one under way when Live came on;
  the same with the audio interrupt fired inside setLive.
tempo_effect: setcps ends the song's Tempo effect; during an export it changes nothing.
library_once: an import or delete of many instruments gives the editor one library event, at its end.
colours_live, colours_song: compared as sound, sample by sample: the song's effects left on a track against Live's notes,
  and Live's controls, held note and release against the song after Live off.
export: also cuts Live's held sample and synth releases before the first rendered block (All Notes Off to the synth's part).
export_stopped: play with Live on, Stop, then export as the Project screen does: track 1's player gets the song's notes as in an
  export without Live (held controls, volume, ends), also with Live off during the export.
pads, pads_midi: a pad, or a note from the MIDI jack, held on a track that Live uses: Live's notes leave it alone, and Live's
  end of a note the pad has taken isn't sent to it.
fine_tune: a fractional note or speed adds to the instrument's Fine Tune, whole semitones past +-100 cents into the note.
ext_clock, ext_slower, ext_faster, ext_ramp, ext_stall: an external MIDI clock (24 a beat, in the interrupt): every Live note
  in the block in which the song plays its step, from Start on, steady, after a tempo jump or in a ramp, and standing still
  with the song while the clock pauses without a Stop; the engine is told of pulses of 96 ticks, and of none on the internal clock.
port, port_off, port_failed: the USB serial port with a computer on it (virtual_com.c's task and callback run, the USB
  stack under them is the test's): requests answered by the server, or by the port itself (the switch Off, the engine
  stopped); every other line by the console as before; whole lines only; a computer that doesn't read; an editor that quits
  in the middle of a request; `live on=0` after the switch went Off; bye before a USB reset. port_reset: the bus configured
  afresh while a packet waits for room: the new program's first request is answered.
screen, screen_states, screen_leave, screen_failed, screen_full: Live mode's screen as CE's display code draws it
  (screen_rig.py): Off, On with an editor and every state a row has; another screen and back, the button twice, Play and Stop, Back, the switch Off;
  an engine that has stopped; 16 rows with the widest names against the frame's limit, and a project of 8 tracks.
  Pictures go to build/test_out/live_screens. screen_states also checks that the screen's own code calls nothing that
  takes the heap.
projects (Task 21): the device ladder's projects (make_live_test_projects.py) opened through CE's Open: track mode,
  samples and synth voices as written; each one's pattern file evaluated (LV4's d9 refused) and played, LV2's 16 patterns
  for 20 cycles, with no note dropped and no load warning.
cost16 (Task 21): LV2's 16 patterns: the longest main-loop pass, Live's part of an audio block, update()'s longest call,
  eval of two heavy patterns, the queue of eval() and silence(), the PSP and main stack's high-water
  (LIVE_PLAN.md's Cost).
downbeat (Task 21): LV2's 16 patterns, Stop and Play with the main loop's next pass up to 58 ms late: what becomes of the
  first bar's notes.
overflow: a stack overflow inside update(): State::failed, every Live note stopped, the song plays on, one log line,
  no hang, and Live can't be turned on again.

    python tools/emu/test_live.py <mods.axf> [livetest.axf] [--ref reference.axf] [--project folder] [--only section[,section]]
"""
from __future__ import annotations

import argparse
import math
import re
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import NamedTuple

from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_S0,
                               UC_ARM_REG_SP)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_rig import STACK_CEILING, BootRig  # noqa: E402
from machine import STACK_TOP  # noqa: E402
from my_settings import LIVE_MEMORY_KIB, MODS_MEMORY_KIB, SYNTHS, TOTAL_VOICES  # noqa: E402
from test_templates import InstrumentLists  # noqa: E402

TOOLCHAIN = Path(__file__).resolve().parents[2] / "toolchain" / "gcc-arm-none-eabi-10.3-2021.10" / "bin"
LIVE = 21                       # mods::Mod::live
MOD_COUNT = 22                  # Mod::kCount
SDRAM = (0x80000000, 0x84000000)
PSYN_RAM_POOL_SIZE = 6 * 1024 * 1024
GUARD, STACK = 4096, 32 * 1024
STACK_RESULT = {0: "ok", 1: "overflow", 2: "stopped"}
BLOCKS = 300
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def mods_cfg(live_on: bool) -> bytes:
    switches = bytearray(MOD_COUNT)
    switches[LIVE] = 1 if live_on else 0
    payload = struct.pack("<BBH", 0, 1, len(switches)) + bytes(switches)
    return b"MTC1" + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def baseline_sample_memory_size() -> int:
    """The formula without Live mode (mtStructs.h's mods build)."""
    return ((60 * 1024 - 64 - 96 - 32 - MODS_MEMORY_KIB) * 1024) - PSYN_RAM_POOL_SIZE


def boot(axf: Path, live_on: bool, blocks: int = BLOCKS):
    """Power-on start with Mods/mods.cfg on the card, then boot and BLOCKS audio blocks, with every write to
    the block counted (the hook is on from the first instruction, ResetISR's constructors included)."""
    writes: list[int] = []
    state: dict = {}

    def before_reset(rig):
        sym = rig.m.elf.symbols.get("_ZN4mods4live6memory5blockE")
        if sym is None:
            return
        state["sym"] = sym
        lo, hi = sym.addr, sym.addr + sym.size
        rig.m.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, access, address, size, value, user: writes.append(address),
                          begin=lo, end=hi - 1)

    r = BootRig(axf, before_reset=before_reset)
    sym = state.get("sym")
    before = bytes(r.m.read(sym.addr, sym.size)) if sym else b""     # SDRAM is up: main set it up in reset()
    r.sd.dirs.add("Mods")
    r.sd.files["Mods/mods.cfg"] = mods_cfg(live_on)
    r.boot()
    for _ in range(blocks):
        r.loop()
        r.interrupt()
    if sym and bytes(r.m.read(sym.addr, sym.size)) != before:
        writes.append(-1)                                           # changed with no store seen
    return r, writes, sym


def memory(axf: Path) -> None:
    # -- memory --------------------------------------------------------------------------------
    r, writes, sym = boot(axf, live_on=False)
    m = r.m
    check(sym is not None, "mods::live::memory::block is in the image")
    if sym is None:
        return
    section = next((n for n, (a, s) in m.elf.sections.items() if a <= sym.addr < a + s), "")
    check(SDRAM[0] <= sym.addr and sym.addr + sym.size <= SDRAM[1], f"block is in SDRAM ({sym.addr:#010x})")
    check(section.startswith(".noinit") and "RAM4" in section,
          f"block is in the .noinit SDRAM region, EXTERNAL_RAM ({section!r})")
    check(sym.addr % 32 == 0, "block is 32-byte aligned")
    # (a data or bss section in SDRAM, and a constructor touching it, are test_static_init.py's)

    parts, block, sample = gdb_int(axf, "sizeof(mods::live::Parts)"), sym.size, m.sym("externalRamSampleMemory").size
    pools = gdb_int(axf, "sizeof(mods::live::memory::Pools)")
    pools_at = (GUARD + STACK + parts + 7) // 8 * 8
    taken = baseline_sample_memory_size() - sample
    print(f"sizeof(Parts) {parts} B, the engine's pools {pools} B, block {block} B of MY_LIVE_MEMORY_KIB's {taken} B")
    check(block == pools_at + pools, "the block is guard + stack + Parts + the engine's pools")
    check(taken == LIVE_MEMORY_KIB * 1024, f"SAMPLE_MEMORY_SIZE is the baseline's {baseline_sample_memory_size()} minus "
          f"my-settings.h's MY_LIVE_MEMORY_KIB ({sample}: {taken // 1024} KiB taken)")
    check(block <= taken, f"the block fits in it ({block} of {taken})")

    # all of the engine's memory is in the block: no buffer of its own elsewhere
    engine = [y for n, y in m.elf.symbols.items()
              if (n.startswith("_ZN2tc") or n.startswith("_ZZN2tc")) and y.size > 8 and not y.is_func  # not a pointer or count
              and next((s for s, (a, z) in m.elf.sections.items() if a <= y.addr < a + z), "").startswith((".bss", ".data", ".noinit"))]
    check(not engine, f"the engine has no buffer outside the block ({[(y.name, y.size) for y in engine][:4]})")

    live = m.r8(m.addr("_ZN4mods8defaultsE") + LIVE)
    check(live == 0, "Live mode Off in mods.cfg: its switch reads Off")
    check(not writes, f"switch Off: not one byte of the block was written in boot and {BLOCKS} blocks "
          f"({len(writes)} writes, first {writes[:1] and hex(writes[0])})")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    r, writes, sym = boot(axf, live_on=True, blocks=3)
    check(r.m.r8(r.m.addr("_ZN4mods8defaultsE") + LIVE) == 1, "Live mode On in mods.cfg: its switch reads On (mods::liveOn())")
    check(not r.failures, f"no rig failures with it On ({r.failures[:1]})")


def thumb_count(m, address: int, size: int, cache: dict) -> int:
    """Instructions in a Thumb block: a halfword whose top five bits are 11101, 11110 or 11111 starts a
    32-bit instruction."""
    n = cache.get((address, size))
    if n is None:
        code = m.uc.mem_read(address, size)
        n, i = 0, 0
        while i + 1 < size:
            hw = code[i] | code[i + 1] << 8
            i += 4 if (hw >> 11) in (0b11101, 0b11110, 0b11111) else 2
            n += 1
        cache[(address, size)] = n
    return n


def hook_open_blocks(r, func) -> None:
    """A block hook on the image's own code (ITCM and flash), never in the .psyn pool, where the closed engines are."""
    for begin, end in ((0x0, 0x1FFFF), (0x60000000, 0x61FFFFFF)):
        r.guard.check(begin, end)
        r.m.uc.hook_add(UC_HOOK_BLOCK, func, begin=begin, end=end)
    r.m.uc.ctl_flush_tb()


def stack(axf: Path) -> None:
    # -- stack (the test image) ---------------------------------------------------------------
    r, _writes, sym = boot(axf, live_on=False, blocks=3)
    m = r.m
    deep = m.addr("_ZN4mods4live12testDeepCallEm")
    high = m.addr("_ZN4mods4live14stackHighWaterEv")

    def call(depth: int) -> str:
        return STACK_RESULT.get(m.call(deep, depth, max_insns=20_000_000) & 0xFF, "?")

    msp = r.max_stack()
    res = call(20)
    hw = m.call(high)
    check(res == "ok" and 20_000 <= hw <= STACK, f"depth 20: {res}, high-water mark {hw} B (20,000 to 32,768)")
    check(r.max_stack() == msp, f"the main stack's high-water mark is the boot's ({msp} -> {r.max_stack()})")

    # the audio interrupt fired inside the call: its frame on the PSP, the handler on the MSP
    lo, hi = m.stack_bounds()
    sps = []
    isr = m.addr("_ZN11TrackerImpl18updateAudioBuffersEPvS0_i") & ~1
    h = m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: sps.append(uc.reg_read(UC_ARM_REG_SP)), begin=isr, end=isr)
    r.psp_frames = []
    fired = r.call_preempted(deep, (20,), 2_000, 6_000)
    m.uc.hook_del(h)
    res = STACK_RESULT.get(r.preempt_last & 0xFF, "?")
    block = (sym.addr, sym.addr + GUARD + STACK)
    check(res == "ok" and fired > 0, f"preempted: the call finished ok with {fired} interrupts inside it")
    # (those that fire before the switch, or after it, stack theirs on the MSP as before)
    check(len(r.psp_frames) >= 5 and all(block[0] + GUARD <= f < block[1] for f in r.psp_frames),
          f"the interrupts taken inside fn stacked their frames on Live mode's stack ({len(r.psp_frames)} of {fired})")
    check(sps and all(lo <= sp < hi for sp in sps), f"the handler ran on the main stack each time "
          f"({[hex(x) for x in sps[:3]]}, MSP {lo:#x}..{hi:#x})")
    check(r.max_stack() <= STACK_CEILING, f"main stack {r.max_stack()} B <= {STACK_CEILING} B with the interrupts")

    msp = r.max_stack()
    res = call(34)
    check(res == "overflow", f"depth 34 runs into the guard: {res} (caught, not hung)")
    res = call(1)
    check(res == "stopped", f"then depth 1: {res} (never runs again)")
    check(r.max_stack() == msp, f"the main stack's high-water mark unchanged by these calls ({msp} -> {r.max_stack()})")
    check(m.uc.reg_read(UC_ARM_REG_SP) == STACK_TOP - 0x100, "back on the MSP after the calls")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")


def has_symbol(path: Path, name: str) -> bool:
    """name is in the image's symbol table (nm, so a function that --gc-sections dropped is not)."""
    from machine import Machine
    return name in Machine(path).elf.symbols


def console_text(m) -> str:
    """What the dev console's ring holds: nothing reads it on the rig (no host on the serial port), so it is
    from the first byte up to txHead."""
    head = m.r32(m.addr("_ZN12_GLOBAL__N_16txHeadE"))
    tail = m.r32(m.addr("_ZN12_GLOBAL__N_16txTailE"))
    size = 4096
    buf = m.read(m.addr("_ZN12_GLOBAL__N_18txBufferE"), size)
    return bytes(buf[(tail + i) % size] for i in range(min(head - tail, size))).decode("ascii", "replace")


def live_lines(text: str) -> list[str]:
    return [ln for ln in text.split("\n") if ln.startswith("live:")]


def console(axf: Path, ref: Path | None) -> None:
    from machine import Machine
    # -- console: in the build, not in the reference ----------------------------------------------
    syms = Machine(axf).elf.symbols
    check("DevConsole_RxBytes" in syms, "DevConsole_RxBytes is in the mods image: the console is compiled in")
    tx = syms.get("_ZN12_GLOBAL__N_18txBufferE")
    check(tx is not None, "txBuffer is in the image")
    if ref is not None:
        check(not has_symbol(ref, "DevConsole_RxBytes"), "the MT_NO_MODS reference image has no console (plain CE)")
    else:
        print("SKIP reference: no --ref given")
    if tx is None:
        return
    m = Machine(axf)
    sec = next((n for n, (a, z) in m.elf.sections.items() if a <= tx.addr < a + z), "")
    check(SDRAM[0] <= tx.addr and tx.addr + tx.size <= SDRAM[1] and sec.startswith(".noinit") and "RAM4" in sec,
          f"txBuffer is {tx.size} B in the .noinit SDRAM region, EXTERNAL_RAM ({tx.addr:#010x}, {sec!r})")
    budget = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve().parents[1] / "mem_budget.py"), str(axf)],
                            capture_output=True, text=True)
    row = next((ln for ln in budget.stdout.splitlines() if ln.startswith("DTCM")), "")
    gap = re.findall(r"\d[\d,]*", row)
    free = int(gap[1].replace(",", "")) if len(gap) > 1 else -1
    check(budget.returncode == 0 and free >= 4096, f"DTCM free {free} B >= mem_budget's floor 4,096 ({row.strip()})")

    # -- console: nothing of Live mode's on the log ----------------------------------------------------
    for on in (True, False):
        r, _w, _s = boot(axf, live_on=on, blocks=3)
        check(not live_lines(console_text(r.m)), f"Live mode {'On' if on else 'Off'}: no Live text on the console")
        check(not r.failures, f"no rig failures ({r.failures[:1]})")


def fault(axf: Path) -> None:
    """Forced faults with the serial port off and on: does the handler reach USB_PollFromFault?"""
    frame_sp = 0x20050000
    for name in ("MemManage_Handler", "BusFault_Handler", "UsageFault_Handler", "HardFault_Handler"):
        for serial in (False, True):
            r, _w, _s = boot(axf, live_on=False, blocks=3)
            m = r.m
            m.write(m.addr("g_UsbState") + 4, bytes([1 if serial else 0]))     # isSerialEnabled (composite.h)
            polls = []
            poll = m.addr("USB_PollFromFault") & ~1
            h = m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: polls.append(a), begin=poll, end=poll)
            m.write(frame_sp, struct.pack("<16I", *([0] * 6), 0x60030000, 0x61000000, *([0] * 8)))
            try:
                m.call(m.addr(name), stack=frame_sp, max_insns=300_000)
            except RuntimeError:
                pass                                                          # it never returns: that is the point
            m.uc.hook_del(h)
            if serial:
                check(len(polls) > 0, f"{name}, serial port on: the fault serves USB ({len(polls)} polls)")
            else:
                check(not polls, f"{name}, serial port off: a plain spin, USB_PollFromFault never reached ({len(polls)})")


# -- Task 16: Live on and off ------------------------------------------------------------------------

OFF, ON, FAILED = 0, 1, 2       # mods::live::State
PLAY = 23
FM_IDLE_BLOCKS = 200
PROJECT = "LIVE"
PROJECT_NAME_AT = 0x810, 0x830  # strMtProjectRemote::projectName in project.mt
EXPORT_PATTERN = 2             # mtAudioExport::enExportType
CLOCK_MHZ = 528


def pattern_screen(r) -> None:
    """The start-up's screens and its Workspace load, up to the Pattern screen."""
    updates = [0]
    r.watch(r.m.addr("_ZN14cPatternEditor6updateEv"), lambda mm: updates.__setitem__(0, updates[0] + 1))
    r.m.uc.ctl_flush_tb()
    for _ in range(3000):
        r.loop()
        r.interrupt()
        if updates[0] > 5:
            return
    raise RuntimeError("the Pattern screen never came up")


class LiveRig:
    """A power-on with the project in the Workspace and on the card, the switch as asked, and the load done."""

    def __init__(self, axf: Path, project: Path, live_on: bool = True, rig=BootRig):
        self.axf = axf
        self.r = r = rig(axf)
        self.m = m = r.m
        r.card_from(project, PROJECT)
        r.sd.dirs.add("Mods")
        r.sd.files["Mods/mods.cfg"] = mods_cfg(live_on)
        self.lists = InstrumentLists(r)
        self.tempo_at = None
        self.block = 0                  # audio blocks so far
        self.notes = []                 # the song's note-ons and offs, as the sequencer sends them: ("on", track)
        r.boot()
        pattern_screen(r)
        self.quiet()
        for kind, name in (("on", "_ZN9Sequencer10sendNoteOnEhPNS_9strPlayer14strPlayerTrack11strSendStepE"),
                           ("off", "_ZN9Sequencer11sendNoteOffEhPNS_9strPlayer14strPlayerTrack11strSendStepEa")):
            r.watch(m.addr(name), lambda mm, k=kind: self.notes.append((k, mm.arg(1) & 0xFF)))
        m.uc.ctl_flush_tb()
        # the host's calls, as the engine and live.cpp make them. GCC copies a function whole into the thunk
        # the engine's calls go through (_ZThn4_), so both are watched.
        self.calls = dict.fromkeys(("starts", "stops", "drops", "allOffs"), 0)
        for key, name in (("starts", "5startERKN2tl9NoteStartE"), ("stops", "4stopEbim"), ("drops", "7droppedEic"),
                          ("allOffs", "11allNotesOffEb")):
            for symbol in (f"_ZN4mods4live4Host{name}", f"_ZThn4_N4mods4live4Host{name}"):
                if symbol in m.elf.symbols:
                    r.watch(m.addr(symbol), lambda mm, k=key: self.calls.__setitem__(k, self.calls[k] + 1))
        self.buffer = m.alloc(4096, 4)
        self.id = 0
        self.text = b""
        self.starts = []                # the engine's notes as the host gets them (Start)
        self.stops = []                 # (block, synth, target, id)
        self.ticks = []                 # (block, playing, ticks, bpm, pulse) of each Runtime::tick
        # as the engine calls them, through its Sink (the host's second base)
        r.watch(m.addr("_ZThn4_N4mods4live4Host5startERKN2tl9NoteStartE"), self._on_start)
        r.watch(m.addr("_ZThn4_N4mods4live4Host4stopEbim"),
                lambda mm: self.stops.append((self.block, mm.arg(1) & 0xFF, mm.arg(2), mm.arg(3))))
        r.watch(m.addr("_ZN2tl7Runtime4tickERKN2tc9TransportE"), self._on_tick)
        m.uc.ctl_flush_tb()

    def _on_start(self, mm) -> None:
        slot, synth, target, ident, entry = struct.unpack("<iB3xiII", mm.read(mm.arg(1), 20))
        _block, dur, offset, _kind, chan, note, vel, nmods = struct.unpack("<II6B", mm.read(entry, 14))
        self.starts.append(Start(self.block, slot + 1, bool(synth), target, ident, dur, offset, chan, note, vel, nmods))

    def _on_tick(self, mm) -> None:
        self.ticks.append((self.block, *struct.unpack("<B7xqfi", mm.read(mm.arg(1), 24))))  # tc::Transport

    # the unit's loop and interrupt
    def step(self, blocks: int = 1) -> None:
        for _ in range(blocks):
            self.r.loop()
            self.interrupt()

    def interrupt(self) -> None:
        self.r.interrupt()
        self.block += 1

    def quiet(self) -> None:
        """Until the card has been left alone for a while: the load and its saves are done."""
        before, still = len(self.r.sd.calls), 0
        for _ in range(20000):
            self.step()
            still = still + 1 if len(self.r.sd.calls) == before else 0
            before = len(self.r.sd.calls)
            if still > FM_IDLE_BLOCKS:
                return
        raise RuntimeError("the card never went quiet")

    def play(self) -> None:
        self.r.press(PLAY)
        self.step()
        self.r.release(PLAY)

    # the firmware's own functions
    def set_live(self, on: bool) -> bool:
        return self.m.call(self.m.addr("_ZN4mods4live7setLiveEb"), int(on), max_insns=50_000_000) & 0xFF != 0

    def state(self) -> int:
        return self.m.call(self.m.addr("_ZN4mods4live5stateEv")) & 0xFF

    def transport_now(self) -> tuple[int, int]:
        seq = self.m.addr("sequencer")
        return (self.m.call(self.m.addr("_ZN9Sequencer6isPlayEv"), seq) & 0xFF,
                self.m.call(self.m.addr("_ZN9Sequencer11getSeqTimerEv"), seq))

    def counts(self) -> dict:
        return dict(self.calls)

    def project(self) -> bytes:
        y = self.m.sym("mtProject")
        return bytes(self.m.read(y.addr, y.size))

    def files(self) -> dict[str, bytes]:
        return {k.strip("/"): bytes(v) for k, v in self.r.sd.files.items()
                if k.strip("/").startswith(("Projects/", "Workspace/"))}

    def switch(self, on: bool) -> None:
        """The Config -> Mods switch: the value, then the item's action."""
        self.m.write(self.m.addr("_ZN4mods8defaultsE") + LIVE, bytes((int(on),)))
        self.m.call(self.m.addr("_ZN4mods15defaultsChangedEv"), max_insns=50_000_000)

    # the serial port, through the test image's hooks
    def ask(self, words: str, body: str | None = None) -> str:
        """One request; its reply line (events are kept in self.text)."""
        self.id += 1
        data = f"{self.id} {words}".encode()
        data += b"\n" if body is None else f" {len(body)}\n{body}".encode()
        self.m.write(self.buffer, data)
        took = self.m.call(self.m.addr("_ZN4mods4live11testReceiveEPKhi"), self.buffer, len(data), max_insns=100_000_000)
        if took != len(data):
            raise RuntimeError(f"the server took {took} of {len(data)} bytes")
        return "\n".join(ln for ln in self.received() if ln.split(" ")[0] in (f"@{self.id}", f"@{self.id}+"))

    def received(self) -> list[str]:
        """The lines the server has to send now."""
        out = b""
        while True:
            n = self.m.call(self.m.addr("_ZN4mods4live8testSendEPhi"), self.buffer, 4096, max_insns=10_000_000)
            if n == 0 or n > 4096:
                break
            out += bytes(self.m.read(self.buffer, n))
        self.text += out
        return out.decode("utf-8", "replace").splitlines()

    def bpm(self) -> float:
        self.m.call(self.m.addr("_ZN9Sequencer15getCurrentTempoEv"), self.m.addr("sequencer"))
        return struct.unpack("<f", struct.pack("<I", self.m.uc.reg_read(UC_ARM_REG_S0)))[0]

    def set_bpm(self, bpm: float) -> float:
        """The project's tempo, as the knob sets it. Returns the one before."""
        before = self.bpm()
        if self.tempo_at is None:           # wherever getCurrentTempo reads it from
            y = self.m.sym("mtProject")
            image, want = bytes(self.m.read(y.addr, y.size)), struct.pack("<f", before)
            for at in range(0, y.size, 4):
                if image[at:at + 4] == want:
                    self.m.write(y.addr + at, struct.pack("<f", 321.0))
                    if self.bpm() == 321.0:
                        self.tempo_at = y.addr + at
                        break
                    self.m.write(y.addr + at, want)
            if self.tempo_at is None:
                raise RuntimeError("no tempo found in mtProject")
        self.m.write(self.tempo_at, struct.pack("<f", bpm))
        return before

    def play_from(self, step: int) -> None:
        """CE's Play from a step (Sequencer::playPattern), also while it plays."""
        self.m.call(self.m.addr("_ZN9Sequencer11playPatternEh"), self.m.addr("sequencer"), step, max_insns=20_000_000)

    def stop(self) -> None:
        self.m.call(self.m.addr("_ZN9Sequencer4stopEv"), self.m.addr("sequencer"), max_insns=20_000_000)

    def pattern(self) -> int:
        """The song's pattern in play."""
        at = self.m.addr("sequencer") + gdb_int_once(self, "&((Sequencer*)0)->currentPattern")
        return struct.unpack("<I", self.m.read(at, 4))[0]

    def play_live(self, blocks: int, bpm: float | None = None) -> None:
        """The Tracker plays, from step 0 if it is stopped, at a tempo of its own if asked."""
        before = self.set_bpm(bpm) if bpm else None
        if not self.transport_now()[0]:
            self.play_from(0)
        self.step(blocks)
        if before:
            self.set_bpm(before)


class Start(NamedTuple):
    """tl::NoteStart, with the audio block it came in and its tc::Entry."""
    block: int
    slot: int       # dN
    synth: bool
    target: int
    id: int
    dur: int        # samples
    offset: int
    chan: int
    note: int
    vel: int
    nmods: int


def switch(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    m = q.m
    check(q.state() == OFF, "after a power-on with the switch On: Live is off")
    hello = q.ask("hello 3")
    print("hello:", hello)
    check(" live=off" in hello and f" voicetotal={TOTAL_VOICES}" in hello and f" synths={SYNTHS}" in hello,
          "hello is answered with Live off")
    check("code=off" in q.ask("eval", "d1 $ s \"bd\""), "eval with Live off: err code=off")

    q.play()
    q.step(40)
    before, files = q.project(), q.files()
    where = q.transport_now()
    check(where[0] == 1, "the song plays")
    q.received()
    check(q.set_live(True) and q.state() == ON, "setLive(true): on")
    check(q.transport_now() == where, f"the transport untouched ({where} -> {q.transport_now()})")
    check("@! live on=1" in q.received(), "the event live on=1")
    check(" live=on" in q.ask("hello 3"), "hello says live=on")
    check(q.set_live(True) and q.state() == ON, "setLive(true) again: still on")
    synths, instruments = q.ask("list synths"), q.ask("list instruments")
    print("list synths:", synths, "\nlist instruments:", instruments)
    check(synths.count("item") >= 1 and "voices=" in synths, "list synths gives the project's synths")
    check("name=" in instruments and "bass_drum_1" in instruments.replace(" ", "_"), "list instruments gives the project's samples")

    reply = q.ask("eval", 'd1 $ s "syn1*4"')
    check(" ok slot=1" in reply, f"eval plays a pattern ({reply})")
    q.play_live(1400, bpm=600.0)                            # 10 cycles at 2.5 a second
    check(q.counts()["starts"] >= 36, f"10 cycles: its notes reach the host ({q.counts()})")
    running = q.transport_now()
    check(running[0] == 1 and running[1] != where[1], "the transport ran on")
    offs = q.counts()["allOffs"]
    check(q.set_live(False) and q.state() == OFF, "setLive(false): off")
    check(q.transport_now() == running, "the transport untouched")
    check(q.counts()["allOffs"] == offs + 1, "every live note was stopped")
    check("@! live on=0" in q.received(), "the event live on=0")
    check(" err code=off" in q.ask("status"), "status with Live off: err code=off")
    q.step(20)
    check(q.files() == files, "no project file changed")
    after = q.project()
    diff = [i for i in range(len(before)) if before[i] != after[i]]
    check(not diff, f"mtProject byte for byte as before ({len(diff)} differ, {diff[:6]})")

    # an empty start each time
    check(q.set_live(True) and "playing" not in q.ask("status"), "on again: no pattern of the last time")

    # changes in the project reach the engine and the editor
    q.received()
    kinds = {}
    for name in ("instrumentsChanged", "synthsChanged"):
        kinds[name] = 0
        q.r.watch(m.addr(f"_ZN2tl7Runtime{len(name)}{name}Ev"), lambda mm, n=name: kinds.__setitem__(n, kinds[n] + 1))
    m.uc.ctl_flush_tb()
    q.step(3)
    check(not any(kinds.values()), f"nothing changed: the engine isn't told ({kinds})")
    at = m.addr("mtProject") + 4                            # instrument 1's sample: type, file_name
    was = bytes(m.read(at, 40))
    named = was.find(b"Funky")
    check(named >= 0, f"instrument 1's name is where the test looks ({was})")
    m.write(at + named, b"Punky")
    q.step(2)
    check(kinds == {"instrumentsChanged": 1, "synthsChanged": 1}, f"a sample's new name: told once ({kinds})")
    events = q.received()
    check(any(ln.startswith("@! tracks tracks=") and ln.endswith(f"voicetotal={TOTAL_VOICES}") for ln in events), "the event tracks")
    check(events.count("@! library") == 1, f"the event library: the editor asks for the names again ({events})")
    check("punky_drum" in q.ask("list instruments"), "and the list has it")
    m.write(at + named, b"Funky")
    q.step(2)

    # synth 1's voices, as the instrument editor writes them: 0, and as they were
    voices = m.addr("mtProject") + SYNTH_PARTS_AT + gdb_int(q, "&((SynthPartSettings*)0)->voiceCount")
    had = m.r32(voices)
    before = len([ln for ln in q.ask("list synths").splitlines() if " item" in ln])
    check(had > 0, f"synth 1 has voices ({had})")
    for count, listed in ((0, before - 1), (had, before)):
        kinds.update(instrumentsChanged=0, synthsChanged=0)
        q.received()
        m.write(voices, struct.pack("<i", count))
        q.step(3)
        check(kinds["synthsChanged"] == 1 and q.received().count("@! library") == 1, f"synth 1 to {count} voices: the engine and the "
              f"editor are told once ({kinds})")
        now = [ln for ln in q.ask("list synths").splitlines() if " item" in ln]
        check(len(now) == listed, f"list synths has {listed} ({len(now)})")

    reply = q.ask("eval", "setcps 1")
    tempo = m.call(m.addr("_ZN9Sequencer15getCurrentTempoEv"), m.addr("sequencer"))
    tempo = struct.unpack("<f", struct.pack("<I", m.uc.reg_read(UC_ARM_REG_S0)))[0]
    check(" cps=1" in reply and tempo == 240.0, f"setcps 1 sets the project's tempo to 240 BPM ({reply}, {tempo})")
    reply = q.ask("eval", "setcps 9")
    print("setcps 9:", reply)
    check(" err code=check" in reply and q.bpm() == 240.0, f"a tempo over CE's 800 BPM is refused, and the tempo stays "
          f"({q.bpm()})")

    # refusals
    check(q.set_live(False), "off")
    render = m.addr("_ZN9Sequencer15detachFromTimerEv"), m.addr("_ZN9Sequencer13attachToTimerEv")
    m.call(render[0], m.addr("sequencer"))
    check(not q.set_live(True) and q.state() == OFF, "refused during an export")
    m.call(render[1], m.addr("sequencer"))
    check(q.set_live(True), "on once it is over")
    cfg = bytes(q.r.sd.files["Mods/mods.cfg"])
    q.switch(False)
    check(q.state() == OFF, "the switch turned Off in Config while on: Live is off")
    check(bytes(q.r.sd.files["Mods/mods.cfg"]) != cfg, "and mods.cfg is saved")
    check(not q.set_live(True) and q.state() == OFF, "with the switch Off it can't be turned on")
    q.step(5)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")
    del q

    # the switch Off at power-on, with a project: the block is never touched, by the load's reset neither
    r = BootRig(axf)
    r.card_from(project, PROJECT)
    r.sd.dirs.add("Mods")
    r.sd.files["Mods/mods.cfg"] = mods_cfg(False)
    y = r.m.sym("_ZN4mods4live6memory5blockE")
    was = bytes(r.m.read(y.addr, y.size))
    r.boot()
    pattern_screen(r)
    for _ in range(100):
        r.loop()
        r.interrupt()
    check(bytes(r.m.read(y.addr, y.size)) == was, "switch Off, a project loaded: not one byte of the block was written")


def silence(axf: Path, project: Path) -> None:
    """The song plays on with Live, as a sequencer does next to Tidal: Live on and off stop none of its notes."""
    q = LiveRig(axf, project)
    q.play()
    for _ in range(3000):                                   # to a block that leaves one of the song's notes open
        q.step()
        if q.notes and q.notes[-1][0] == "on":
            break
    check(any(k == "on" for k, _ in q.notes), f"the song plays notes ({len(q.notes)})")
    q.notes.clear()
    check(q.set_live(True), "Live on")
    check(not [t for k, t in q.notes if k == "off"], f"Live on stops none of the song's notes ({q.notes[:4]})")
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"600 blocks with Live on: the song plays ({len(q.notes)} notes)")
    check(q.transport_now()[0] == 1, "the song's transport still plays")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")

    q.notes.clear()
    check(q.set_live(False), "Live off")
    check(not [t for k, t in q.notes if k == "off"], f"Live off stops none of the song's notes ({q.notes[:4]})")
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"after Live off the song plays on ({len(q.notes)} notes)")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def open_while_on(axf: Path, project: Path) -> None:
    replaced_while_on(axf, project, new=False)


def new_while_on(axf: Path, project: Path) -> None:
    replaced_while_on(axf, project, new=True)


def saved(files: dict[str, bytes]) -> dict[str, bytes]:
    """The card's files, without what CE leaves behind the name in a project.mt: bytes of the stack
    (cFileManager::writeProjectFileToFileStruct copies the name into a buffer it never clears)."""
    out = {}
    for path, data in files.items():
        if path.endswith("/project.mt") and len(data) > PROJECT_NAME_AT[1]:
            name = data[slice(*PROJECT_NAME_AT)].split(b"\0")[0]
            data = data[:PROJECT_NAME_AT[0]] + name.ljust(PROJECT_NAME_AT[1] - PROJECT_NAME_AT[0], b"\0") + data[PROJECT_NAME_AT[1]:]
        out[path] = data
    return out


def replaced_while_on(axf: Path, project: Path, new: bool) -> None:
    def run(live: bool):
        q = LiveRig(axf, project)
        m = q.m
        seen: dict = {}
        if live:
            check(q.set_live(True), "Live on")
            check(" ok slot=1" in q.ask("eval", 'd1 $ s "syn1*16"'), "a pattern of 16 notes a bar")
            q.play_live(1000)
            seen["starts"] = q.counts()["starts"]
            check(seen["starts"] > 0, f"it plays ({seen['starts']} notes)")
        offs = q.counts()["allOffs"] if live else 0
        y = m.sym("mtProject")

        def first_write(uc, access, address, size, value, user):
            if "state" not in seen and m.uc.mem_read(address, size) != (value & ((1 << 8 * size) - 1)).to_bytes(size, "little"):
                seen["state"] = m.r8(m.addr("_ZN4mods4live12_GLOBAL__N_16gStateE"))
                seen["offs"] = q.counts()["allOffs"] if live else 0
        if live:
            # the first store that changes the instruments: they are the new project's from there on
            hook = m.uc.hook_add(UC_HOOK_MEM_WRITE, first_write, begin=y.addr, end=y.addr + 48 * 372 - 1)
        q.lists.refill()
        if new:
            m.call(m.addr("_ZN12cFileManager27createNewProjectInWorkspaceEv"), m.addr("newFileManager"), max_insns=300_000_000)
            m.call(m.addr("_ZN12cFileManager24openProjectFromWorkspaceEv"), m.addr("newFileManager"), max_insns=300_000_000)
        else:
            check(q.r.open_project(PROJECT) != 0, "File > Open starts")
        if live:
            check(q.state() == OFF, "Live is off as soon as it starts")
            check(not q.set_live(True) and q.state() == OFF, "and can't be turned on during it")
        q.quiet()
        if live:
            m.uc.hook_del(hook)
            check("state" in seen, "the open project's data was replaced")
            check(seen.get("state", OFF) == OFF and seen.get("offs", offs + 1) == offs + 1,
                  f"off, its notes stopped, before the first byte of the project changed ({seen})")
            q.play_from(0)
            q.step(50)
            q.stop()
            check(q.counts()["starts"] == seen["starts"], f"no live note after the open ({q.counts()})")
            check(q.state() == OFF, "after it: off")
            check(q.set_live(True), "and it can be turned on again")
            q.set_live(False)
        check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
        return q.project(), saved(q.files())

    what = "New Project" if new else "File > Open"
    plain, live = run(False), run(True)
    diff = [i for i in range(len(plain[0])) if plain[0][i] != live[0][i]]
    check(not diff, f"{what}: the project in RAM is the one opened without Live ({len(diff)} bytes differ, {diff[:6]})")
    names = sorted(k for k in set(plain[1]) | set(live[1]) if plain[1].get(k) != live[1].get(k))
    check(not names, f"{what}: so are the card's files ({names[:4]})")


def update_time(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    m = q.m
    cache: dict = {}
    n = [0]
    # a clock that runs with the instructions, one a cycle at 528 MHz: a query's deadline works as on the unit
    per_us = [CLOCK_MHZ]
    vtable = m.r32(q.r.timer)
    m.w32(vtable + 4, m.add_stub(lambda mm: (int(q.r.now * 1000) + n[0] // per_us[0]) & 0xFFFFFFFF))
    inside = {"ret": 0}
    spent: list[int] = []
    start = [0]
    entry = m.addr("_ZN4mods4live6updateEv") & ~1

    def enter(uc, address, size, user):
        inside["ret"], start[0] = uc.reg_read(UC_ARM_REG_LR) & ~1, n[0]

    def block(uc, address, size, user):
        if inside["ret"] and address == inside["ret"]:
            spent.append(n[0] - start[0])
            inside["ret"] = 0
        n[0] += thumb_count(m, address, size, cache)

    check(q.set_live(True), "Live on")
    q.ask("hello 3")
    m.uc.hook_add(UC_HOOK_CODE, enter, begin=entry, end=entry)
    hook_open_blocks(q.r, block)
    q.step(3)
    print(f"update() with nothing to play: {max(spent):,} instructions")
    for i in range(1, 17):
        reply = q.ask("eval", f'd{i} $ fast 2 $ s "syn1*16" # n "<0 3 5 7>*8"')
        if " ok" not in reply:
            print(f"d{i}: {reply}")
            check(i > 8 and "code=range" in reply, f"d{i} plays, or the project has no such track")
    spent.clear()
    q.play_from(0)
    q.step(700)                                             # over a bar at 138 BPM (1.74 s = 599 blocks)
    longest = max(spent)
    late = q.counts()
    limit = LOOKAHEAD_US * CLOCK_MHZ
    order = sorted(spent)
    print(f"update() with the patterns: longest {longest:,} instructions, median {order[len(order) // 2]:,}, "
          f"99th percentile {order[len(order) * 99 // 100]:,}; notes {late}")
    check(late["starts"] > 16 * 16, f"the patterns played ({late})")
    check(longest <= limit, f"the longest update() {longest:,} <= the engine's lookahead, {limit:,.0f} instructions "
          f"({LOOKAHEAD_US / 1000:g} ms at {CLOCK_MHZ} MHz and one a cycle)")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def overflow(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    m = q.m
    q.play()
    check(q.set_live(True), "Live on")
    check(" ok slot=1" in q.ask("eval", 'd1 $ s "syn1*8"'), "a pattern")
    q.play_live(300)
    before = q.counts()
    lines = len(live_lines(console_text(m)))
    m.write(m.addr("_ZN4mods4live14testDeepUpdateE"), bytes((34,)))
    q.r.loop()                                              # returns: no hang
    check(q.state() == FAILED, "a stack overflow inside update(): State::failed")
    check(q.counts()["allOffs"] == before["allOffs"] + 1, "every live note was stopped, by the host itself")
    log = live_lines(console_text(m))[lines:]
    check(log == ["live: stopped: its stack overflowed"], f"one log line ({log})")
    q.notes.clear()
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"the firmware runs on and the song plays ({len(q.notes)} notes)")
    check(q.counts()["starts"] == before["starts"], "no live note after it")
    check(not q.set_live(True) and q.state() == FAILED, "Live can't be turned on again")
    check(q.set_live(False) and q.state() == FAILED, "turning it off leaves it failed")
    check(live_lines(console_text(m))[lines:] == log, "nothing more on the console")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


# -- Task 17: the sequencer's clock ------------------------------------------------------------------

STEP = 576                      # ticks of the sequencer's timer
NOTE_AT = 13                    # the timer when CE plays step 0's notes (tick_uStep: timerTicks % 12 == 1)
BAR = 16 * STEP
BLOCK_CYCLES = 128 / 44100 * CLOCK_MHZ * 1e6
# the engine's lookahead (scheduler.h): notes are queued this far ahead, so a main-loop pass longer than it makes them late
LOOKAHEAD_US = float(re.search(r"kLookaheadS = ([\d.]+)f", (Path(__file__).resolve().parents[2] / "core" / "mods" / "live" /
                                                          "engine" / "core" / "scheduler.h").read_text())[1]) * 1e6
CYCLES_PER_INSTRUCTION = 15300 / 3800   # test_bundle_cost.py's rule, from device readings


def timers(q, blocks: int) -> list[tuple[int, int]]:
    """Plays blocks; (block, the sequencer's timer after it) of each."""
    out = []
    for _ in range(blocks):
        q.step()
        out.append((q.block - 1, q.transport_now()[1]))
    return out


def step_blocks(seen: list[tuple[int, int]], every: int = STEP, first: int = NOTE_AT) -> list[int]:
    """The blocks in which CE plays the steps: the timer passes 13, 589, ..."""
    out, before = [], 1
    for block, timer in seen:
        if (timer - first) // every > (before - first) // every:
            out.append(block)
        before = timer
    return out


def transports(lines: list[str]) -> list[int]:
    return [int(ln.split("play=")[1][0]) for ln in lines if ln.startswith("@! transport ")]


def clock(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    m = q.m
    own = q.bpm()
    song: list[int] = []
    q.r.watch(m.addr("_ZN9Sequencer10sendNoteOnEhPNS_9strPlayer14strPlayerTrack11strSendStepE"),
              lambda mm: song.append(q.block))
    m.uc.ctl_flush_tb()

    # CE's own step 0, with Live off
    for bpm in (40.0, own, 800.0):
        q.set_bpm(bpm)
        song.clear()
        q.play_from(0)
        want = step_blocks(timers(q, 12))[:1]
        check(song[:1] == want, f"{bpm:g} BPM: the song's step 0 sounds in the block where the timer passes 13 ({song[:1]}, {want})")
        q.stop()
        q.step(3)

    check(q.set_live(True), "Live on")
    check(" ok" in q.ask("eval", 'd1 $ s "syn1*16"'), "16 notes a bar on d1")
    q.step(10)
    check(not q.starts, "nothing plays while the Tracker is stopped")
    for bpm in (40.0, own, 800.0):
        q.set_bpm(bpm)
        q.step(3)
        q.starts.clear()
        q.play_from(0)
        blocks = int(20 * STEP / (bpm / 240 * BAR * 128 / 44100))
        want = step_blocks(timers(q, blocks))
        got = [s.block for s in q.starts]
        off = [a - b for a, b in zip(got, want)]
        check(got[:1] == want[:1], f"{bpm:g} BPM: Live's first note is in the block of CE's step 0 ({got[:1]}, {want[:1]})")
        check(len(got) == len(want) and all(abs(d) <= 1 for d in off) and off.count(0) >= len(off) * 8 // 10,
              f"{bpm:g} BPM: {len(got)} notes for {len(want)} steps, {off.count(0)} in the step's own block, the rest one away")
        q.stop()
        q.step(3)

    # beats
    q.ask("eval", 'd1 $ s "syn1*4"')
    q.set_bpm(120.0)
    q.step(10)
    q.starts.clear()
    q.play_from(0)
    at = dict(timers(q, 1500))
    beats = [at[s.block] for s in q.starts]
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    check(len(gaps) >= 7 and all(abs(g - 2304) <= 14 for g in gaps[:7]), f"120 BPM, 4 a bar: 2,304 ticks apart, to a block ({gaps[:7]})")
    q.received()

    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def clock_play(axf: Path, project: Path) -> None:
    """Play, Stop, Play from a step, the tempo moved, Live on in the middle of a song."""
    q = LiveRig(axf, project)
    q.set_bpm(120.0)
    check(q.set_live(True), "Live on")
    q.ask("eval", 'd1 $ s "syn1*4"')
    q.play_from(0)
    q.step(300)
    check(transports(q.received()) == [1], "Play: one event play=1")
    # Play while playing: a new Play, from the first step again
    q.ticks.clear()
    q.starts.clear()
    q.play_from(0)
    began = q.block
    q.step(2)
    check(transports(q.received()) == [1], "Play while playing: one event play=1")
    # the engine asks its patterns afresh in the main loop's next pass, so the first note is a block late here
    check([s.block - began in (0, 1) for s in q.starts] == [True],
          f"and the pattern starts again at once ({[s.block for s in q.starts]}, {began})")
    check([t[2] for t in q.ticks[:1]] == [-12], f"the engine's position: 12 ticks before CE's step 0 ({q.ticks[:1]})")

    # Stop, with a note sounding
    q.step(5)
    sounding = {s.id for s in q.starts} - {i for *_, i in q.stops}
    check(len(sounding) == 1, f"a note sounds ({sounding})")
    q.stop()
    began = q.block
    q.starts.clear()
    q.step(200)
    check([b for b, _s, _t, i in q.stops if i in sounding] == [began], "Stop: it stops in the next block")
    check(not q.starts, "and none starts after")
    check(transports(q.received()) == [0], "one event play=0")
    # Stop and Play between two blocks, and between two passes of the main loop
    q.play_from(0)
    q.step(100)
    q.received()
    q.stop()
    q.play_from(0)
    q.starts.clear()
    began = q.block
    q.step(3)
    check(transports(q.received()) == [1], "Stop and Play before the interrupt sees the Stop: a new Play")
    check([s.block - began in (0, 1) for s in q.starts] == [True], "the pattern starts again")
    q.step(50)
    q.received()
    q.stop()
    q.interrupt()
    q.play_from(0)
    q.interrupt()
    q.r.loop()
    check(transports(q.received()) == [0, 1], "Stop and Play in one main-loop pass: play=0, then play=1")

    # from step 5: at the next bar line
    q.stop()
    q.step(5)
    q.starts.clear()
    q.play_from(5)
    first = 1 + 11 * STEP
    want = step_blocks(timers(q, 900), every=1 << 30, first=first + 12)
    check([s.block for s in q.starts][:1] == want, f"Play from step 5: the first note at the bar line, tick {first} and CE's 12 "
          f"({[s.block for s in q.starts][:1]}, {want})")

    # the tempo moved while it plays: the position never steps back
    q.ticks.clear()
    for bpm in (40.0, 800.0, 41.5, 333.0, 120.0):
        q.set_bpm(bpm)
        q.step(120)
    back = [(a[2], b[2]) for a, b in zip(q.ticks, q.ticks[1:]) if b[2] < a[2]]
    check(len(q.ticks) == 600 and not back, f"tempo changes: the position only goes on ({len(q.ticks)} blocks, {back[:3]})")
    check(bool(q.ticks) and q.ticks[-1][3] == 120.0 and all(t[1] for t in q.ticks), "the block's tempo goes with it")

    # Live on in the middle of a song: on its bars
    check(q.set_live(False), "Live off")
    count = len(q.ticks)
    q.step(40)
    check(len(q.ticks) == count, "Live off: the engine isn't called")
    q.stop()
    q.step(2)
    q.play_from(0)
    q.step(300)
    q.received()
    check(q.set_live(True), "Live on while the song plays")
    q.ask("eval", 'd1 $ s "syn1"')
    q.starts.clear()
    seen = timers(q, 2000)
    bars = step_blocks([(0, seen[0][1])] + seen, every=BAR)
    got = [s.block for s in q.starts]
    check(len(got) >= 2 and all(min(abs(g - b) for b in bars) <= 1 for g in got), f"one note a bar, on the song's bars ({got}, {bars})")
    check(transports(q.received())[:1] == [1], "and the editor is told that it plays")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


class Midi:
    """Runs a function in the audio interrupt, in place of its midiUpdate(): what a MIDI message there does."""

    def __init__(self, q):
        self.q, self.next = q, None
        a = q.m.addr("_Z10midiUpdatev") & ~1
        q.r.guard.check(a, a)
        q.m.uc.hook_add(UC_HOOK_CODE, self._enter, begin=a, end=a)
        q.m.uc.ctl_flush_tb()

    def _enter(self, uc, address, size, user):
        if self.next is None:
            return
        name, args, method = self.next
        self.next = None
        for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (self.q.m.addr("sequencer"), *args) if method else args):
            uc.reg_write(reg, v)
        uc.reg_write(UC_ARM_REG_PC, self.q.m.addr(name) | 1)

    def __call__(self, name: str, *args, method: bool = True) -> None:
        """At the next interrupt. method: a Sequencer's, with `this` first; otherwise a plain function's arguments."""
        self.next = (name, args, method)


def midi_start(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    midi = Midi(q)
    check(q.set_live(True) and " ok" in q.ask("eval", 'd1 $ s "syn1*4"'), "Live on, a pattern")
    q.step(10)
    q.received()
    for song in (0, 1):
        what = "Song mode" if song else "Pattern mode"
        midi("_ZN9Sequencer17handleMidiInStartEbb", 0, song)
        q.starts.clear()
        began = q.block
        seen = timers(q, 1)
        check(q.transport_now()[0] == 1, f"{what}: MIDI Start in the interrupt plays")
        want = step_blocks(seen + timers(q, 100))[:1]
        check([s.block for s in q.starts][:1] == want, f"{what}: the pattern starts with it ({[s.block for s in q.starts][:1]}, {want})")
        check(transports(q.received()) == [1], f"{what}: the event play=1")
        midi("_ZN9Sequencer17handleMidiInStartEbb", 0, song)    # again while it plays
        q.starts.clear()
        q.step(3)
        check(len(q.starts) == 1 and transports(q.received()) == [1], f"{what}: MIDI Start while it plays: a new Play")
        q.step(100)
        midi("_ZN9Sequencer16handleMidiInStopEv")
        began = q.block
        q.starts.clear()
        stops = len(q.stops)
        q.step(100)
        check(not q.starts and q.transport_now()[0] == 0, f"{what}: MIDI Stop: no note after it")
        check(all(b == began for b, *_ in q.stops[stops:]), f"{what}: what sounded stopped in its block")
        check(transports(q.received()) == [0], f"{what}: the event play=0")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


SECOND = 128 / 44100            # an audio block


class Clock24:
    """An external MIDI clock, 24 pulses a beat, at most one a block (each one in the interrupt, as midiUpdate gets it)."""

    def __init__(self, q, midi):
        self.q, self.midi, self.phase, self.t = q, midi, 0.0, 0.0
        self.pulses = 0

    def run(self, seconds: float, bpm=lambda t: 120.0, on: bool = True) -> list[tuple[int, int]]:
        """Plays; (block, the sequencer's timer after it) of each. bpm(t): the clock's tempo, t from the first run."""
        seen = []
        for _ in range(int(seconds / SECOND)):
            b = bpm(self.t)
            if on and b > 0:
                self.phase += b * 24 / 60 * SECOND
                if self.phase >= 1:
                    self.phase -= 1
                    self.pulses += 1
                    self.midi("_ZN9Sequencer17handleMidiInClockEv")
            self.q.step()
            self.t += SECOND
            seen.append((self.q.block - 1, self.q.transport_now()[1]))
        return seen


def external_rig(axf: Path, project: Path):
    """Live on, 16 synth notes a bar on d1, the Tracker on an external clock (Config's Clock In: MIDI)."""
    q = LiveRig(axf, project)
    midi = Midi(q)
    q.m.write(q.m.addr("mtConfig") + gdb_int(q, "&((strMtConfig*)0)->midi.clkIn"), b"\x01")
    check(q.set_live(True) and " ok" in q.ask("eval", 'd1 $ s "syn1*16"'), "Live on, 16 notes a bar")
    q.step(10)
    return q, midi


def against_steps(q, seen: list[tuple[int, int]], began: int) -> tuple[list[float], list[int], list[int]]:
    """Live's notes since block `began` against the blocks in which the song plays its steps: each note's distance from the
    start of the nearest step's block in ms (its offset in its block too), the steps without a note in their block, and
    the notes' blocks."""
    want = step_blocks(seen)
    notes = [s for s in q.starts if s.block >= began]
    got = [s.block for s in notes]
    off = [((s.block - min(want, key=lambda w: abs(w - s.block))) * 128 + s.offset) / 44.1 for s in notes] if want else [1e9] * len(got)
    lonely = [i for i, w in enumerate(want) if w not in got]
    return off, lonely, got


def report_external(what: str, q, seen, began: int, *, skip=()) -> None:
    off, lonely, got = against_steps(q, seen, began)
    want = step_blocks(seen)
    worst = max((abs(x) for x in off), default=0.0)
    print(f"   {what}: {len(got)} notes, {len(want)} steps; ms from the start of the step's block, per note: {[round(x, 1) for x in off]}")
    check(len(got) == len(want) and not lonely and all(0 <= x < SECOND * 1000 for x in off),
          f"{what}: a note with every step, in the step's own block ({len(got)} notes, {len(want)} steps, "
          f"steps without one {lonely[:8]}, worst {worst:.1f} ms)")


def start_external(q, midi) -> int:
    midi("_ZN9Sequencer17handleMidiInStartEbb", 0, 0)
    q.step()
    q.starts.clear()
    return q.block


def ext_clock(axf: Path, project: Path) -> None:
    """Live's notes with an external clock against the song's steps: steady, and from Start on, with Start and the first
    pulse in different blocks, with and without a clock before Start (the tempo known, or not yet)."""
    q, midi = external_rig(axf, project)
    clk = Clock24(q, midi)
    # no clock before Start: the Tracker knows no tempo until its second pulse
    began = start_external(q, midi)
    q.ticks.clear()
    clk.run(0.05, on=False)
    check(not q.starts, "Start, no pulse yet: no note")
    check(q.ticks and all(t[4] == 96 for t in q.ticks), f"the engine is told of pulses of 96 ticks ({q.ticks[:1]})")
    seen = clk.run(3.0, lambda t: 120.0)
    report_external("120 BPM, no clock before Start", q, seen, began)
    midi("_ZN9Sequencer16handleMidiInStopEv")
    q.step(50)
    # a clock running before Start
    clk.run(1.0, lambda t: 137.0)
    began = start_external(q, midi)
    clk.phase = 0.5                                     # the first pulse a few blocks after Start
    seen = clk.run(4.0, lambda t: 137.0)
    report_external("137 BPM, steady, the clock running before Start", q, seen, began)
    q.ticks.clear()
    clk.run(0.1, lambda t: 137.0)
    check(all(t[4] == 96 and t[1] for t in q.ticks), "pulses of 96 ticks while it plays")
    midi("_ZN9Sequencer16handleMidiInStopEv")
    q.step(5)
    # back on the internal clock: pulse 0
    q.m.write(q.m.addr("mtConfig") + gdb_int(q, "&((strMtConfig*)0)->midi.clkIn"), b"\x00")
    q.set_bpm(120.0)
    q.play_from(0)
    q.ticks.clear()
    q.step(20)
    check(q.ticks and all(t[4] == 0 for t in q.ticks), f"internal clock: pulse 0 ({q.ticks[:1]})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def ext_tempo(q, what: str, bpm) -> None:
    midi = q.midi
    clk = Clock24(q, midi)
    clk.run(1.0, bpm)
    clk.t = 0.0
    began = start_external(q, midi)
    seen = clk.run(7.0, bpm)
    report_external(what, q, seen, began)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def ext_slower(axf: Path, project: Path) -> None:
    """An external clock's tempo jumps from 120 to 100 BPM: every Live note with the song's step."""
    q, q.midi = external_rig(axf, project)
    ext_tempo(q, "120 then 100 BPM", lambda t: 120.0 if t < 3 else 100.0)


def ext_faster(axf: Path, project: Path) -> None:
    """From 100 to 130 BPM."""
    q, q.midi = external_rig(axf, project)
    ext_tempo(q, "100 then 130 BPM", lambda t: 100.0 if t < 3 else 130.0)


def ext_ramp(axf: Path, project: Path) -> None:
    """A ramp from 120 down to 100 BPM over 5 s."""
    q, q.midi = external_rig(axf, project)
    ext_tempo(q, "a ramp 120 to 100 BPM", lambda t: 120.0 - min(max(t - 1, 0), 5) * 4.0)


def ext_stall(axf: Path, project: Path) -> None:
    """The external clock stops for 2 s without a Stop: Live stands still with the song, and goes on with it."""
    q, midi = external_rig(axf, project)
    clk = Clock24(q, midi)
    clk.run(1.0)
    began = start_external(q, midi)
    seen = clk.run(3.0)
    stalled = q.block
    timer = q.transport_now()[1]
    gap = clk.run(2.0, on=False)
    check(all(t == timer for _b, t in gap), "the song stands still")
    early = [s.block for s in q.starts if s.block >= stalled]
    check(not early, f"no Live note while the clock is stopped ({len(early)} notes, at blocks {[b - stalled for b in early][:8]} after it)")
    seen += gap + clk.run(3.0)
    report_external("120 BPM, 2 s without a pulse in the middle", q, seen, began)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def overloads(lines: list[str]) -> int:
    return sum(ln.startswith("@! warn code=overload ") for ln in lines)


def overload(axf: Path, project: Path) -> None:
    dump = subprocess.run([str(TOOLCHAIN / "arm-none-eabi-objdump"), "-d", "--disassemble=_ZN9PolySynth6updateEv", str(axf)],
                          capture_output=True, text=True).stdout
    calls = [ln for ln in dump.splitlines() if re.search(r"\tb(l|\.w)\t.*synthOverloaded", ln)]    # one is a tail call
    check(len(calls) == 2, f"PolySynth::update calls synthOverloaded where it starts a cooldown: 2 places ({len(calls)})")
    q = LiveRig(axf, project)
    m = q.m

    def over():
        m.call(m.addr("_ZN4mods4live15synthOverloadedEv"))

    q.play_from(0)                                          # the engine's milliseconds count the blocks it plays in
    over()
    q.step(3)
    check(overloads(q.received()) == 0, "Live off: no warning")
    check(q.set_live(True), "Live on")
    q.step(3)
    check(overloads(q.received()) == 0, "nor of what was before it went on")
    over()
    q.step(1)
    lines = q.received()
    check(overloads(lines) == 1, f"an overload: one warning ({[ln for ln in lines if 'overload' in ln]})")
    for _ in range(10):                                     # 32 blocks apart, as the cooldown has them
        q.step(32)
        over()
    q.step(1)
    check(overloads(q.received()) == 10, "ten more: ten warnings, one for each pass that has one (protocol section 5)")
    over()
    over()
    q.step(1)
    check(overloads(q.received()) == 1, "two in one pass: one")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def sixteen(q, count: int = 16) -> None:
    """Patterns on d1.. of 32 notes a bar: samples on the sample tracks, synths on the others."""
    for i in range(1, count + 1):
        sound = "bass_drum_1*16" if i <= 8 else f"syn{(1, 2, 4)[i % 3]}*16"
        reply = q.ask("eval", f'd{i} $ fast 2 $ s "{sound}"')
        check(" ok" in reply, f"d{i} plays ({reply})")


CE_NOTES = ("_ZN12playerEngine6noteOnEhaahhhh", "_ZN12playerEngine7noteOffEa", "_Z14sendMidiNoteOnhhhb", "_Z15sendMidiNoteOffhhhb")


class Cost:
    """The instructions of each call of a function, the closed engines left out: all, and without CE's own note-ons and
    note-offs, which the song's notes cost too."""

    def __init__(self, q, name: str):
        self.q, m = q, q.m
        self.ret = self.inner = self.n = self.ce = 0
        self.all, self.own = [], []
        self.cache: dict = {}
        self.entry = m.addr(name) & ~1
        self.end = self.entry + m.sym(name).size
        self.outside: set[int] = set()                      # the blocks of other functions it called
        self.notes = {m.addr(n) & ~1 for n in CE_NOTES}
        m.uc.hook_add(UC_HOOK_CODE, self._enter, begin=self.entry, end=self.entry)
        hook_open_blocks(q.r, self._block)

    def _enter(self, uc, address, size, user):
        self.ret, self.inner, self.n, self.ce = uc.reg_read(UC_ARM_REG_LR) & ~1, 0, 0, 0

    def _block(self, uc, address, size, user):
        if not self.ret:
            return
        if address == self.inner:
            self.inner = 0
        if address == self.ret and not self.inner:
            self.all.append(self.n)
            self.own.append(self.n - self.ce)
            self.ret = 0
            return
        if not self.inner and address in self.notes:
            self.inner = uc.reg_read(UC_ARM_REG_LR) & ~1
        n = thumb_count(self.q.m, address, size, self.cache)
        self.n += n
        self.ce += n if self.inner else 0
        if not self.entry <= address < self.end:
            self.outside.add(address)

    def text(self) -> str:
        out = []
        for name, counts in (("with CE's note-ons", self.all), ("without", self.own)):
            order, average = sorted(counts), sum(counts) / len(counts)
            shares = [100 * n * CYCLES_PER_INSTRUCTION / BLOCK_CYCLES for n in (order[-1], average)]
            out.append(f"{name}: median {order[len(order) // 2]:,}, longest {order[-1]:,} = {shares[0]:.2f} % of a block, "
                       f"average {average:,.0f} = {shares[1]:.2f} %")
        return "; ".join(out)

    def clear(self) -> None:
        self.all.clear()
        self.own.clear()


def interrupt_cost(axf: Path, project: Path) -> None:
    """Live's instructions in each audio block: audioBlock and all it calls; and the song's, of as many notes."""
    q = LiveRig(axf, project)
    live, song = Cost(q, "_ZN4mods4live10audioBlockEv"), Cost(q, "_ZN9Sequencer4tickEf")
    q.set_bpm(276.0)                                        # a bar in 300 blocks
    q.play_from(0)
    q.step(20)
    state = q.m.sym("_ZN4mods4live5stateEv")
    others = sorted(a for a in live.outside if not state.addr & ~1 <= a < (state.addr & ~1) + state.size)
    check(live.all and not others, f"Live off: audioBlock reads the state and returns, with no other call "
          f"({max(live.all)} instructions; elsewhere: {[hex(a) for a in others][:4]})")
    # the reference: the song's own sequencer, 16 tracks with a note on every step, as many notes at once as Live's 16
    empty_song(q)
    for track in range(16):
        for step in range(16):
            put(q, track, step, 60, 5 if track < 8 else SYNTH1 + (1, 2, 4)[track % 3] - 1)
    q.step(20)
    song.clear()
    q.step(320)
    empty_song(q)
    q.step(20)
    check(q.set_live(True), "Live on")
    for patterns in (0, 1, 16):
        if patterns:
            sixteen(q, patterns)
        q.step(20)
        live.clear()
        q.starts.clear()
        q.step(320)                                         # over a bar
        print(f"{patterns} patterns, {len(q.starts)} notes, {live.text()}")
    most = max(live.all)
    check(most <= max(song.all), f"16 patterns: Live's longest block {most:,} instructions <= the song's own with 16 "
          f"notes at once, {max(song.all):,} (CE's note-ons in both)")
    check(q.set_live(False), "Live off")
    print(f"the song, 16 tracks with a note on every step: {song.text()}")
    print(f"16 of Live's notes at once: {most:,} instructions, the song's {max(song.all):,}")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def preempt(axf: Path, project: Path) -> None:
    """The audio interrupt inside the main loop's work, 16 patterns playing, without the song's notes."""
    q = LiveRig(axf, project)
    empty_song(q)
    check(q.set_live(True), "Live on")
    sixteen(q)
    q.play_from(0)
    fired, began, plain = 0, q.block, q.r.interrupt

    def interrupt(stack=None):
        out = plain(stack)
        q.block += 1
        return out

    q.r.interrupt = interrupt
    passes = 0
    while q.block - began < 700:
        fired += q.r.loop_preempted(3000, 60000)
        q.r.interrupt()
        passes += 1
        if passes % 40 == 0:                                # and new patterns meanwhile
            q.ask("eval", f'd{1 + passes // 40 % 16} $ fast 2 $ s "syn1*16"')
    q.r.interrupt = plain
    check(fired > 50, f"{fired} interrupts inside the main loop, {q.block - began} blocks")
    check(len(q.starts) > 300, f"the patterns play ({len(q.starts)} notes)")
    alive = {s.id for s in q.starts} - {i for *_, i in q.stops}
    q.stop()
    q.step(1)
    left = {s.id for s in q.starts} - {i for *_, i in q.stops}
    check(len(alive) > 0 and not left, f"at Stop every note that sounded ends ({len(alive)}, {len(left)} left)")
    ids = [s.id for s in q.starts]
    check(len(set(ids)) == len(ids), "no note was started twice")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def export(axf: Path, project: Path) -> None:
    """CE exports a pattern while Live is on and plays: the song alone. Cancelled after two seconds of it."""
    q = LiveRig(axf, project)
    m = q.m
    check(q.set_live(True) and " ok" in q.ask("eval", 'd1 $ s "syn1"') and
          " ok" in q.ask("eval", 'd3 $ s "strings-1" # release 1.5'), "Live on, a synth and a sample")
    q.play_from(0)
    q.step(20)
    held = {s.id for s in q.starts} - {i for *_, i in q.stops}
    check(len(held) == 2 and playing(q, 2), f"a note of each sounds ({held})")
    q.received()
    q.starts.clear()
    q.notes.clear()
    count = len(q.ticks)
    check(m.call(m.addr("_ZN12cFileManager11exportSoundEh"), m.addr("newFileManager"), EXPORT_PATTERN,
                 max_insns=100_000_000) & 0xFF == 1, "CE's export starts")
    rendered = []                                           # the notes stopped by each rendered block
    q.r.watch(m.addr("_Z14artificial_isrv"), lambda mm: rendered.append({i for *_, i in q.stops}))
    silenced = []                                           # parts told All Notes Off by CE's host (Synth::silencePart)
    q.r.watch(m.addr("_ZN11MidiAdapter17sendControlChangeEhhh"),
              lambda mm: silenced.append(mm.arg(3) - 1) if mm.arg(1) & 0xFF == 123 else None)
    m.uc.ctl_flush_tb()
    # The screens call exportSound from mtInterface.update(); the same main-loop pass goes on to this.
    m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
    check(not rendered and not playing(q, 2), "before it renders, the sample is cut, its release too")
    check(0 in silenced, f"and synth 1's: All Notes Off to its part ({silenced})")
    for _ in range(400):
        q.step()
        if len(rendered) > 700:
            break
    check(len(rendered) > 700, f"it renders ({len(rendered)} blocks)")
    check(bool(rendered) and held <= rendered[0], "the notes stop before the first block is rendered")
    check(transports(q.received()) == [0], "the editor is told play=0")
    check(any(kind == "on" for kind, _t in q.notes), "the song's notes are in it")
    check(not q.starts, "none of Live's")
    check(len(q.ticks) == count + 1 or all(not t[1] for t in q.ticks[count + 1:]), "for the engine the Tracker is stopped")
    check(m.call(m.addr("_ZN12cFileManager17exportSoundCancelEv"), m.addr("newFileManager"), max_insns=100_000_000) & 0xFF == 1,
          "the export is cancelled")
    q.step(50)
    q.play_from(0)
    q.notes.clear()
    q.step(20)
    check(len(q.starts) > 0 and any(kind == "on" for kind, _t in q.notes), "after it Live plays again, with the song")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def export_stopped(axf: Path, project: Path) -> None:
    """Play with Live on, Stop, then export as the Project screen does (it stops first): the song's notes start as in an
    export without Live (no control of Live's held, the same volume, the same ends), also with Live off during it."""
    q, p = lv1_rig(axf, project)
    m = q.m
    empty_song(q)
    dry(q)
    put(q, 0, 0, 60, 3)
    put(q, 0, 8, 60, 3)
    q.set_bpm(240.0)
    rendered = [0]
    events = []                                             # track 1's player during a render: (block, what, ...)
    q.r.watch(m.addr("_Z14artificial_isrv"), lambda mm: rendered.__setitem__(0, rendered[0] + 1))
    base = m.addr("instrumentPlayer")                       # track 1's

    def on(mm):
        if mm.arg(0) == base and m.r8(m.addr("_ZN11AudioStream10renderModeE")):
            flags = m.read(base + gdb_layout(q)[1], gdb_layout(q)[2])
            names = {n for n, i in gdb_layout(q)[0].items() if i < len(flags) and flags[i]}
            events.append((rendered[0], "on", mm.arg(2) & 0xFF, ((mm.arg(3) & 0xFF) ^ 0x80) - 0x80, tuple(sorted(names))))
    q.r.watch(m.addr("_ZN12playerEngine6noteOnEhaahhhh"), on)
    for name, what in (("_ZN12playerEngine7noteOffEa", "off"), ("_ZN12playerEngine10noteOffCutEv", "cut")):
        q.r.watch(m.addr(name), lambda mm, w=what: events.append((rendered[0], w)) if mm.arg(0) == base and
                  m.r8(m.addr("_ZN11AudioStream10renderModeE")) else None)
    m.uc.ctl_flush_tb()

    def render(live_off_at: int | None = None) -> list:
        events.clear()
        rendered[0] = 0
        check(m.call(m.addr("_ZN12cFileManager11exportSoundEh"), m.addr("newFileManager"), EXPORT_PATTERN,
                     max_insns=100_000_000) & 0xFF == 1, "CE's export starts")
        # the export window calls exportSound from mtInterface.update(); the same main-loop pass goes on to mods::update()
        # (Tracker.cpp), and the next one's exporter.update() renders the first blocks
        m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
        for _ in range(6000):
            q.step()
            if live_off_at is not None and rendered[0] >= live_off_at:
                check(q.set_live(False), f"Live off in the export, after {rendered[0]} blocks")
                live_off_at = None
            if not m.r8(m.addr("_ZN11AudioStream10renderModeE")):
                break
        q.step(50)
        # from the song's first note on: Live's own notes, cut before the first block is rendered, aren't the song's
        first = next((i for i, e in enumerate(events) if e[1] == "on"), len(events))
        return [e for e in events[:first] if e[0] > 0] + events[first:]

    alone = render()
    print(f"   the song alone: {alone}")
    check(sum(e[1] == "on" for e in alone) >= 2 and all(e[4] == () for e in alone if e[1] == "on"),
          "without Live: the song's notes, with nothing held")
    check(q.set_live(True), "Live on")
    evaluate(q, 'd1 $ s "lofi_pluck_c_3*4" # pan 1 # lpf 300 # crush 4 # shape 0.6')
    q.play_from(0)
    q.step(100)
    check(held(q, 0) >= {"panning", "filterCutoff", "bitDepth", "overdrive"}, f"Live's controls held on track 1 ({held(q, 0)})")
    q.stop()                                                # the Project screen's Stop before its export
    q.step(5)
    after = render()
    print(f"   after Live and Stop: {after}")
    check(after == alone, "after Live and a Stop, the export's track 1 is the song's alone: the same notes, held controls, "
          "volumes and ends")
    check(not held(q, 0), f"and after it nothing of Live's is held ({held(q, 0)})")
    q.play_from(0)
    q.step(100)
    q.stop()
    q.step(5)
    first_on = next(e[0] for e in alone if e[1] == "on")
    off = render(live_off_at=first_on + 20)
    print(f"   Live off during it: {off}")
    check(off == alone, "Live off during the export: the song's sounding note isn't cut, the rest as the song alone")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def pad_held(axf: Path, project: Path, midi_in: bool) -> None:
    q, p = lv1_rig(axf, project)
    m = q.m
    midi = Midi(q)
    empty_song(q)
    dry(q)
    what = "a MIDI note" if midi_in else "a pad"
    if midi_in:                                             # notes from the MIDI jack, all channels, to the sequencer
        config = m.addr("mtConfig")
        m.write(config + gdb_int(q, "&((strMtConfig*)0)->midi.notesInMode"), b"\x02")
        m.write(config + gdb_int(q, "&((strMtConfig*)0)->midi.notesInChannel"), b"\x00")

    def press(down: bool) -> None:
        if midi_in:
            midi("_Z16handleJackNoteOnhhh" if down else "_Z17handleJackNoteOffhhh", 1, 60, 100 if down else 0, method=False)
            q.step()
        else:
            seq = m.addr("sequencer")
            outside = gdb_int_once(q, "Sequencer::GRID_OUTSIDE_PATTERN")
            if down:
                m.call(m.addr("_ZN9Sequencer12handleNoteOnEhhas"), seq, outside, 60, 100, 5, max_insns=20_000_000)
            else:
                m.call(m.addr("_ZN9Sequencer13handleNoteOffEhhhs"), seq, outside, 60, 0, 5, max_insns=20_000_000)

    check(q.set_live(True), "Live on")
    evaluate(q, 'd1 $ s "strings-1"')                     # a loop on track 1, a note a bar
    fresh_play(q, p, 100, bpm=240.0)
    m.write(m.addr("mtProject") + gdb_int_once(q, "&((strMtProject*)0)->values.lastUsedInstrument"), b"\x02")
    p.clear()                                               # strings-1, a loop: it sounds as long as it is held
    began = q.block
    press(True)
    pad = [n for n in p.on if n[1] == 1]
    check([n[2:4] for n in pad] == [(2, 60)], f"{what} on track 1: instrument 3 ({pad})")
    starts = len(q.starts)
    while len(q.starts) < starts + 1:
        q.step()
    q.step(20)
    later = [n for n in p.on if n[1] == 1 and n[0] > began + 1] + [o for o in p.off if o[1] == 1 and o[0] > began + 1]
    check(not later, f"held: Live's next note doesn't start on track 1, nor end what plays there ({later})")
    check(playing(q, 0), "the held note sounds")
    p.clear()
    press(False)
    q.step(2)
    check([o[1] for o in p.off] == [1], f"released: its own note-off, once ({p.off})")
    starts = len(q.starts)
    while len(q.starts) < starts + 1:
        q.step()
    q.step(20)
    check([n[1:3] for n in p.on] == [(1, 2)] and playing(q, 0), f"Live's next note plays on track 1 again ({p.on})")
    # a pad pressed while Live's note sounds takes the player: Live's end of that note isn't sent to the pad's
    q.ask("hush")
    evaluate(q, 'd1 $ s "strings-1" # legato 0.5')
    fresh_play(q, p, 30, bpm=240.0)
    check(playing(q, 0), "Live's note sounds")
    p.clear()
    stops = len(q.stops)
    press(True)
    q.step(250)                                             # past the end of Live's note, half a bar
    check([o for o in p.off if o[0] > p.on[0][0]] == [] if p.on else False,
          f"Live's note ends while {what} holds the player: no note-off to it ({p.on}, {p.off}, {q.stops[stops:]})")
    check(playing(q, 0), "the held note sounds on")
    press(False)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def pads(axf: Path, project: Path) -> None:
    """A pad held on a track that Live uses: Live's notes leave it alone, and its release is its own."""
    pad_held(axf, project, midi_in=False)


def pads_midi(axf: Path, project: Path) -> None:
    """The same with a note from the MIDI jack."""
    pad_held(axf, project, midi_in=True)


PATTERN_HEADER, TRACK_BYTES, STEP_BYTES = 28, 1025, 8     # strPattern: a length and 128 steps a track
SYNTH1 = 64                     # an instrument number in the song: synth 1
FX_TEMPO, FX_PAN, FX_REVERSE, FX_LOWPASS, FX_HIGHPASS, FX_SLICE, FX_BITS = 15, 31, 26, 27, 28, 25, 39
FX_ARP, FX_CHORD, FX_ROLL = 21, 14, 3
INSTRUMENT_BYTES, DELAY_SEND_AT, REVERB_SEND_AT = 372, 0x106, 0x170   # strInstrument
SYNTH_PARTS_AT = 0x4D00         # in mtProject: values.synthPart, synths 1 to 3
MUTE_AT = {"sample": 0x46E0, "midi": 0x4CF6, "tracks": 0x4DC1}  # in mtProject


class Players:
    """What the sample tracks' players and the synths are told, by audio block."""

    def __init__(self, q):
        self.q, m = q, q.m
        self.on = []                    # (block, track, instrument, note, volume or -1)
        self.off = []                   # (block, track)
        self.synth_on = []              # (block, note, velocity, channel)
        self.synth_off = []             # (block, note, channel)
        self.finished = []              # the ids given to Runtime::finished
        y = m.sym("instrumentPlayer")
        self.base, self.size = y.addr, y.size // 8
        signed = lambda v: ((v & 0xFF) ^ 0x80) - 0x80  # noqa: E731
        q.r.watch(m.addr("_ZN12playerEngine6noteOnEhaahhhh"), lambda mm: self.on.append(
            (q.block, self.track(mm.arg(0)), mm.arg(1) & 0xFF, signed(mm.arg(2)), signed(mm.arg(3)))))
        q.r.watch(m.addr("_ZN12playerEngine7noteOffEa"), lambda mm: self.off.append((q.block, self.track(mm.arg(0)))))
        q.r.watch(m.addr("_Z14sendMidiNoteOnhhhb"), lambda mm: self.synth_on.append(
            (q.block, mm.arg(0) & 0xFF, mm.arg(1) & 0xFF, mm.arg(2) & 0xFF)))
        q.r.watch(m.addr("_Z15sendMidiNoteOffhhhb"), lambda mm: self.synth_off.append(
            (q.block, mm.arg(0) & 0xFF, mm.arg(2) & 0xFF)))
        q.r.watch(m.addr("_ZN2tl7Runtime8finishedEm"), lambda mm: self.finished.append(mm.arg(1)))
        m.uc.ctl_flush_tb()

    def track(self, this: int) -> int:
        return (this - self.base) // self.size + 1

    def clear(self) -> None:
        for told in (self.on, self.off, self.synth_on, self.synth_off, self.finished):
            told.clear()


def lv1(project: Path) -> Path:
    """The project LV1 (make_live_test_projects.py), made afresh from the given one."""
    import make_live_test_projects
    return make_live_test_projects.make_lv1(project, Path(tempfile.mkdtemp(prefix="live-")))


def lv1_rig(axf: Path, project: Path):
    """LV1 with an empty pattern in play: the song plays on with Live, and these sections count Live's notes alone."""
    q = LiveRig(axf, lv1(project))
    empty_song(q)
    return q, Players(q)


def evaluate(q, *lines: str) -> None:
    for line in lines:
        reply = q.ask("eval", line)
        check(" ok" in reply, f"{line} ({reply})")


def fresh_play(q, p, blocks: int, bpm: float = 480.0) -> None:
    """Play from the top, at a bar of 172 blocks unless said."""
    q.stop()
    q.set_bpm(bpm)
    q.step(20)
    p.clear()
    q.starts.clear()
    q.stops.clear()
    q.play()
    q.step(blocks)


def empty_song(q, length: int = 16) -> None:
    """The pattern in play, without a note."""
    at = q.pattern()
    for t in range(16):
        q.m.write(at + PATTERN_HEADER + t * TRACK_BYTES, bytes([length - 1]))
        for s in range(128):
            put(q, t, s, -1)


def dry(q) -> None:
    """No instrument sends to the delay and reverb: their tails are long, and would tell two runs apart."""
    for i in range(4):
        for send in (DELAY_SEND_AT, REVERB_SEND_AT):
            q.m.write(q.m.addr("mtProject") + i * INSTRUMENT_BYTES + send, b"\x00")


def put(q, track: int, step: int, note: int, instrument: int = 0, fx=(0, 0), fx2=(0, 0), volume: int = -1, nudge: int = -1):
    q.m.write(q.pattern() + PATTERN_HEADER + track * TRACK_BYTES + 1 + step * STEP_BYTES,
              struct.pack("<bB4Bbb", note, instrument, *fx, *fx2, volume, nudge))


def notes(axf: Path, project: Path) -> None:
    """Samples: which player plays which instrument, at which note and volume, and the controls."""
    q, p = lv1_rig(axf, project)
    listed = q.ask("list instruments")
    print(listed)
    check(q.set_live(True), "Live on")
    evaluate(q, 'd3 $ s "hi_hat_3*4"')
    fresh_play(q, p, 172 * 4)
    check(len(p.on) in (16, 17) and {n[1:3] for n in p.on} == {(3, 0)}, f"d3 hi_hat_3*4: 4 notes a bar on track 3 ({len(p.on)} in 4)")
    check(not p.synth_on, "and none to a synth")
    check([n[0] for n in p.on] == [s.block for s in q.starts], "in the block the engine starts them in")
    q.ask("hush")
    evaluate(q, 'd1 $ n "0 2 4 7" # s "lofi_pluck_c_3"')
    fresh_play(q, p, 172)
    check([n[1:3] for n in p.on[:4]] == [(1, 3)] * 4, f"track 1 plays instrument 4 ({p.on[:4]})")
    check([n[3] - p.on[0][3] for n in p.on[:4]] == [s.note - q.starts[0].note for s in q.starts[:4]], "at the engine's notes")

    # two notes of a sample track: each ends the one before
    q.ask("hush")
    evaluate(q, 'd1 $ s "strings-1*4"')
    fresh_play(q, p, 172 * 2)
    check(len(p.on) >= 8 and len(q.stops) >= len(p.on) - 1, f"a loop: {len(p.on)} notes, {len(q.stops)} stops")
    q.stop()
    q.step(2)
    check(p.off and p.off[-1][1] == 1, "Stop ends the last one")
    q.step(400)
    check(not playing(q, 0), "and it falls silent")

    # the controls, in the player itself
    q.ask("hush")
    evaluate(q, 'd1 $ s "lofi_pluck_c_3" # pan 0.25 # crush 8 # lpf 500 # speed "-1"')
    fresh_play(q, p, 20)
    check(len(p.on) == 1, "a note with pan, crush, lpf and speed -1")
    check(held(q, 0) >= {"panning", "bitDepth", "filterCutoff", "samplePlaybeckDirection"}, f"the player holds them ({held(q, 0)})")
    check(" code=ignored" not in "".join(q.received()), "none is ignored")
    evaluate(q, 'd1 $ s "lofi_pluck_c_3"')
    fresh_play(q, p, 20)
    check(not held(q, 0), f"a plain note after it has none ({held(q, 0)})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def playing(q, track: int) -> bool:
    m, y = q.m, q.m.sym("instrumentPlayer")
    return m.call(m.addr("_ZN12playerEngine14modsLiveSoundsEv"), y.addr + track * y.size // 8) & 0xFF != 0


def held(q, track: int) -> set[str]:
    """The controls that the sequencer's side (the song's step or Live) holds on a track's player."""
    names, at, size = gdb_layout(q)
    y = q.m.sym("instrumentPlayer")
    flags = q.m.read(y.addr + track * y.size // 8 + at, size)
    return {n for n, i in names.items() if i < size and flags[i]}


def gdb_layout(q) -> tuple[dict[str, int], int, int]:
    """parameterList's names, and where playerEngine keeps the sequencer's flags and their count."""
    if not hasattr(gdb_layout, "is"):
        names = ("panning", "filterCutoff", "filterType", "filterEnable", "bitDepth", "overdrive", "delaySend", "reverbSend",
                 "fineTune", "samplePlaybeckDirection", "slice", "startPoint", "volume", "tune", "ampAttack", "lfoAmp",
                 "lfoCutoff", "lfoPanning")
        out = subprocess.run([str(TOOLCHAIN / "arm-none-eabi-gdb"), "-batch"] +
                             [a for n in names for a in ("-ex", f"print (int)playerEngine::{n}")] +
                             ["-ex", "print (int)&((playerEngine*)0)->trackControlParameter",
                              "-ex", "print (int)playerEngine::sequencerMode",
                              "-ex", "print sizeof(((playerEngine*)0)->trackControlParameter[0])", str(q.axf)],
                             capture_output=True, text=True, check=True)
        values = [int(v) for v in re.findall(r"^\$\d+ = (\d+)", out.stdout, re.M)]
        if len(values) != len(names) + 3:
            raise RuntimeError(f"gdb: {out.stdout} {out.stderr}")
        at, mode, size = values[-3:]
        setattr(gdb_layout, "is", (dict(zip(names, values)), at + mode * size, size))
    return getattr(gdb_layout, "is")


def gdb_int(q, expression: str) -> int:
    """An expression's value in the image's debug info; q: a LiveRig or the image's path."""
    axf = getattr(q, "axf", q)
    out = subprocess.run([str(TOOLCHAIN / "arm-none-eabi-gdb"), "-batch", "-ex", f"print (int)({expression})", str(axf)],
                         capture_output=True, text=True, check=True)
    return int(re.findall(r"= (-?\d+)", out.stdout)[0])


PANNING, DELAY, REVERB, MACRO1 = 0, 1, 2, 4             # audioEngine::SynthParam
FX1 = 1                                                 # audioEngine::SynthValuesSource::kFx1


def synths(axf: Path, project: Path) -> None:
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    evaluate(q, "d9 $ n \"c'maj\" # s \"syn1\"")
    fresh_play(q, p, 172 * 2 + 20)
    first = [(note, channel) for block, note, _v, channel in p.synth_on if block == p.synth_on[0][0]]
    check(sorted(first) == [(60, 1), (64, 1), (67, 1)], f"d9 c'maj: a chord on synth 1 ({first})")
    check({v for _b, _n, v, _c in p.synth_on} == {50}, f"at velocity 50, SuperDirt's for a MIDI note ({p.synth_on[:3]})")
    check(len(p.synth_on) == 9 and len(p.synth_off) == 6, f"three bars: 9 note-ons, 6 note-offs ({len(p.synth_on)}, {len(p.synth_off)})")
    check(not p.on, "no sample track is told")
    q.stop()
    q.step(2)
    check(len(p.synth_off) == 9, f"Stop ends the last three ({len(p.synth_off)})")

    q.ask("hush")
    evaluate(q, 'd2 $ s "syn2"')
    fresh_play(q, p, 20)
    check([n[3] for n in p.synth_on] == [2] and q.starts[0].slot == 2, f"d2 syn2: channel 2 from a sample track ({p.synth_on})")
    check(not p.on, "whose player isn't told")

    # the same pitch from two patterns: the part's one note-off comes with the second end
    q.ask("hush")
    evaluate(q, 'd9 $ note "0" # s "syn1"', 'd10 $ note "0" # s "syn1" # legato 0.5')
    fresh_play(q, p, 150)
    check(len(p.synth_on) == 2 and not p.synth_off, f"one of two equal notes has ended: no note-off ({p.synth_on}, {p.synth_off})")
    q.ask("hush")
    q.step(200)
    check(len(p.synth_off) == 1, f"both have: one note-off ({p.synth_off})")

    # a synth note's pan, room, delay and macros on its part, as a step's synth effects set them (kFx1), and given
    # back to the part's own at the next note without them and at Live off
    params: list[tuple] = []
    set_at, clean_at = q.m.addr("_ZN11audioEngine13setSynthParamENS_10SynthParamEifNS_17SynthValuesSourceE"), \
        q.m.addr("_ZN11audioEngine15cleanSynthParamENS_10SynthParamEiNS_17SynthValuesSourceE")
    q.r.watch(set_at, lambda mm: params.append(("set", mm.arg(1), mm.arg(2), round(struct.unpack("<f", struct.pack("<I", mm.uc.reg_read(UC_ARM_REG_S0)))[0], 2), mm.arg(3))))
    q.r.watch(clean_at, lambda mm: params.append(("clean", mm.arg(1), mm.arg(2), mm.arg(3))))
    q.m.uc.ctl_flush_tb()
    q.ask("hush")
    q.received()
    evaluate(q, 'd9 $ s "syn1*8" # macro1 0.5 # pan 0.2 # room 0.3 # delay 0.4')
    fresh_play(q, p, 172 * 2)
    told = [ln for ln in q.received() if "code=ignored" in ln]
    sets = {(kind, param, part, value, source) for kind, param, part, value, source in
            [x for x in params if x[0] == "set"]}
    check(len(p.synth_on) >= 8, f"it plays ({len(p.synth_on)})")
    want = {("set", PANNING, 0, -60.0, FX1), ("set", REVERB, 0, 30.0, FX1), ("set", DELAY, 0, 40.0, FX1)}
    macro = [x for x in sets if x[1:3] == (MACRO1, 0) and x[4] == FX1]
    check(want <= sets and macro and abs(macro[0][3] - 63.5) <= 0.01, f"synth 1's Panning -60, Reverb Send 30, Delay "
          f"Send 40 and Macro 1 at half of 0 to 127, as the first effect ({sorted(sets)[:6]})")
    check(not told, f"none of them is ignored ({told[:1]})")
    params.clear()
    check(q.set_live(False), "Live off")
    cleaned = {(param, part) for kind, param, part, *_ in params if kind == "clean"}
    check({(x, 0) for x in (PANNING, REVERB, DELAY, MACRO1)} <= cleaned, f"Live off: synth 1's own settings back ({cleaned})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


SYNTH_INSTRUMENT = 64                                   # SYNTH_INSTRUMENTS_START_IDX: synth 1 in a song step


def fx1(q, part: int, param: int):
    """audioEngine::synthParams[part][param][kFx1]: the value a step's first effect holds on the part, or None."""
    at = q.m.addr("engine") + gdb_int_once(q, "&((audioEngine*)0)->synthParams")
    params = gdb_int_once(q, "sizeof(((audioEngine*)0)->synthParams[0])") // 8
    sources = gdb_int_once(q, "sizeof(((audioEngine*)0)->synthParams[0][0])") // 8
    value, has = struct.unpack("<f?3x", q.m.read(at + ((part * params + param) * sources + FX1) * 8, 8))
    return round(value, 2) if has else None


def damp(q, track: int) -> int:
    """The track's filter's damp (AudioFilterStateVariable::setting_damp, from its resonance)."""
    y = q.m.sym("instrumentPlayer")
    vector = y.addr + track * y.size // 8 + gdb_int_once(q, "&((playerEngine*)0)->filterPtr")
    first = struct.unpack("<I", q.m.read(struct.unpack("<I", q.m.read(vector, 4))[0], 4))[0]
    return struct.unpack("<i", q.m.read(first + gdb_int_once(q, "&((AudioFilterStateVariable*)0)->setting_damp"), 4))[0]


def until_step(q, step: float) -> None:
    """On from where the song is, to the block where it is at that step."""
    while (q.transport_now()[1] - 1) / STEP < step:
        q.step()


def shared(axf: Path, project: Path) -> None:
    """The song and Live on one sample track and on one synth part, each with its own notes and controls, as two
    sources play beside each other in SuperDirt: the newest note takes the track's one player, as in CE, and nothing
    of one changes the other's. Each is checked against the song alone, played the same way."""
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    evaluate(q, 'd1 $ s "strings-1"')
    fresh_play(q, p, 20)
    strings = p.on[0][2]                                    # its instrument, for the song's note

    def sample(live: bool, off_at: float | None = None) -> dict:
        q, p = lv1_rig(axf, project)
        if live:
            check(q.set_live(True), "Live on")
            evaluate(q, 'd1 $ s "strings-1 ~ ~ ~" # pan 0.1 # lpf 800 # resonance 0.6')
        put(q, 0, 2, 48, instrument=strings)                # the song's note on track 1 while Live's sounds
        fresh_play(q, p, 0)
        until_step(q, 2.5)
        out = {"song_on": len([n for n in p.on if n[1] == 1 and n[3] == 48]), "held": held(q, 0), "damp": damp(q, 0)}
        p.off.clear()
        if off_at is not None:
            until_step(q, off_at)
            check(q.set_live(False), f"Live off at step {off_at}")
        until_step(q, 15.5)
        out.update(offs=[t for _b, t in p.off if t == 1], playing=playing(q, 0), held_late=held(q, 0),
                   damp_late=damp(q, 0))
        check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
        return out

    alone = sample(False)
    check(alone["song_on"] == 1 and alone["playing"], f"the song alone: its note on track 1 plays on ({alone})")
    both = sample(True)
    check(both["song_on"] == 1 and both["held"] == alone["held"] and both["damp"] == alone["damp"],
          f"the song's note takes track 1 from Live's: none of Live's pan, lpf and resonance stays on it "
          f"({both['held']}, damp {both['damp']}; alone {alone['held']}, {alone['damp']})")
    check(both["offs"] == alone["offs"] and both["playing"],
          f"Live's note ending at step 4 doesn't end the song's that took its track ({both['offs']}, alone {alone['offs']})")
    off = sample(True, off_at=3.0)
    check(off["offs"] == alone["offs"] and off["playing"] and off["held_late"] == alone["held_late"] and
          off["damp_late"] == alone["damp_late"], f"Live off after it: the song's note plays on, as it was "
          f"({off['offs']}, playing {off['playing']}, {off['held_late']}; alone {alone['offs']}, {alone['held_late']})")

    def synth(live: bool) -> dict:
        q, p = lv1_rig(axf, project)
        if live:
            check(q.set_live(True), "Live on")
            evaluate(q, 'd9 $ n "~ 0 ~ ~" # s "syn1" # pan 0')     # pitch 60 on synth 1, steps 4 to 8, hard left
        put(q, 9, 0, 60, instrument=SYNTH_INSTRUMENT, fx=(FX_PAN, 90))  # the song's 60 on synth 1, panned right
        put(q, 9, 12, 62, instrument=SYNTH_INSTRUMENT)                   # and its next note, without an effect
        fresh_play(q, p, 0)
        out = {}
        for name, step in (("song", 2.5), ("live", 6.0), ("live ended", 10.0), ("next", 13.0)):
            until_step(q, step)
            out[name] = fx1(q, 0, PANNING)
        until_step(q, 15.5)
        out["offs"] = [(n, c) for _b, n, c in p.synth_off]
        check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
        return out

    alone = synth(False)
    check(alone["song"] is not None, f"the song alone: its step's pan on synth 1 ({alone})")
    both = synth(True)
    check(both["live"] == -100.0, f"Live's note on synth 1: its pan 0 on the part ({both['live']})")
    check(both["live ended"] == alone["live ended"] and both["next"] == alone["next"],
          f"after it, the song's own pan as alone ({both}, alone {alone})")
    check(both["offs"].count((60, 1)) == alone["offs"].count((60, 1)),
          f"Live's 60 ending sends no note-off while the song holds 60 ({both['offs']}, alone {alone['offs']})")

    # hush: Live's controls go with its patterns
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    evaluate(q, 'd9 $ s "syn1*4" # pan 0 # room 0.5')
    fresh_play(q, p, 100)
    check(fx1(q, 0, PANNING) == -100.0, "Live's pan on synth 1")
    q.ask("hush")
    q.step(172)
    check(fx1(q, 0, PANNING) is None and fx1(q, 0, REVERB) is None, f"after hush: synth 1's own again "
          f"({fx1(q, 0, PANNING)}, {fx1(q, 0, REVERB)})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def held_before(axf: Path, project: Path) -> None:
    """A synth pitch the song holds when Live goes on: Live's note of the same pitch ending leaves the song's sounding,
    as the song alone plays it."""
    def run(live: bool) -> list[tuple]:
        q, p = lv1_rig(axf, project)
        empty_song(q, 32)
        put(q, 9, 0, 60, instrument=SYNTH_INSTRUMENT)       # the song's 60 on synth 1, from step 1 to its 62 at 29
        put(q, 9, 28, 62, instrument=SYNTH_INSTRUMENT)
        fresh_play(q, p, 0)
        until_step(q, 2.5)
        if live:
            check(q.set_live(True), "Live on, the song holding 60 on synth 1")
            evaluate(q, 'd9 $ n "0 ~ ~ ~" # s "syn1"')       # Live's 60 from the next bar line, steps 17 to 20
        until_step(q, 27.5)
        check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
        return [(n, c) for _b, n, c in p.synth_off]

    alone, both = run(False), run(True)
    check(both.count((60, 1)) == alone.count((60, 1)),
          f"Live's 60 ending sends no note-off while the song still holds its 60 ({both}, alone {alone})")


def mute(axf: Path, project: Path) -> None:
    q, p = lv1_rig(axf, project)
    m = q.m
    flags = m.addr("mtProject")
    check(q.set_live(True), "Live on")
    evaluate(q, 'd3 $ s "hi_hat_3*8"', 'd9 $ s "syn1"')
    m.write(flags + MUTE_AT["sample"] + 2, b"\x01")
    fresh_play(q, p, 172 * 2)
    check(not p.on and len(q.starts) > 8, f"track 3 muted: none of {len(q.starts)} notes reaches its player ({p.on[:3]})")
    m.write(flags + MUTE_AT["sample"] + 2, b"\x00")
    q.step(172)
    check(len(p.on) >= 7, f"unmuted: it plays again ({len(p.on)})")

    fresh_play(q, p, 30)
    check(len(p.synth_on) == 1 and not p.synth_off, "track 9 holds a synth note")
    m.write(flags + MUTE_AT["midi"], b"\x01")
    at = q.block
    q.interrupt()
    check([n[0] for n in p.synth_off] == [at], f"track 9 muted: its note-off is in the next block ({p.synth_off}, {at})")
    q.step(172 * 2)
    check(len(p.synth_off) == 1 and len(p.synth_on) == 1, f"once, and no new note ({len(p.synth_on)}, {len(p.synth_off)})")
    m.write(flags + MUTE_AT["midi"], b"\x00")
    q.step(172)
    check(len(p.synth_on) == 2, "unmuted: it plays again")

    # CE's synths' own mute (Sequencer::setSynthMute)
    unmuted, muted = 0, 1                                   # Sequencer::MuteState
    call = m.addr("_ZN9Sequencer12setSynthMuteENS_9MuteStateE")
    m.call(call, m.addr("sequencer"), muted)
    p.clear()
    at = q.block
    q.interrupt()
    check([n[0] for n in p.synth_off] == [at], f"all synths muted: the note-off in the next block ({p.synth_off})")
    q.step(172 * 2)
    check(not p.synth_on, "and no synth note")
    m.call(call, m.addr("sequencer"), unmuted)
    q.step(172)
    check(len(p.synth_on) == 1, "unmuted: they play again")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def finished(axf: Path, project: Path) -> None:
    """A one-shot that plays to its end is reported once, whoever ends it; one that is stopped isn't."""
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    evaluate(q, 'd1 $ s "hi_hat_3"')
    fresh_play(q, p, 800, bpm=240.0)
    ids = [s.id for s in q.starts]
    check(len(ids) >= 2 and p.finished == ids[:len(p.finished)] and len(p.finished) >= len(ids) - 1,
          f"the ids reported are those started ({p.finished}, {ids})")
    ended = {i for *_, i in q.stops}
    check(not ended & set(p.finished), f"none of them is stopped too ({ended})")

    # a loop never finishes by itself
    q.ask("hush")
    evaluate(q, 'd1 $ s "strings-1"')
    fresh_play(q, p, 172 * 3)
    check(len(q.starts) >= 3 and not p.finished, f"a loop: {len(q.starts)} notes, none finished ({p.finished})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def instrument_replaced(axf: Path, project: Path) -> None:
    """The Tracker's own screens change the project while Live plays, through CE's own code: Live follows."""
    q, p = lv1_rig(axf, project)
    m = q.m
    fm = m.addr("newFileManager")
    busy = fm + gdb_int(q, "&((cFileManager*)0)->currentOperation")

    def until_idle(what: str) -> None:
        passes = 0
        while m.r8(busy) or passes == 0:
            q.step()
            passes += 1
            if passes > 4000:
                break
        check(passes <= 4000, f"{what}: CE's file manager is done ({passes} passes)")

    def text(value: str) -> int:
        at = m.alloc(len(value) + 1)
        m.write(at, value.encode() + b"\0")
        return at

    check(q.set_live(True), "Live on")
    evaluate(q, 'd1 $ s "hi_hat_3*8"', 'd2 $ note "0 7" # s "syn1"')
    fresh_play(q, p, 172)
    check(len(p.on) >= 8 and p.synth_on, f"it plays ({len(p.on)}, {len(p.synth_on)})")

    # a sample, then a .pti, into instrument 1, as the Sample Loader does
    import io
    import wave
    tone = io.BytesIO()
    with wave.open(tone, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", 8000 if (i // 50) % 2 else -8000) for i in range(4410)))
    q.r.sd.dirs.add("Samples")
    q.r.sd.files["Samples/square.wav"] = tone.getvalue()
    q.r.sd.files["Samples/kick.pti"] = (project / "instruments" / "6 bass drum 1.pti").read_bytes()
    for name in ("square.wav", "kick.pti"):
        q.received()
        listed = set(re.findall(r"[\w']+", q.ask("list instruments")))
        names = m.alloc(4)
        m.write(names, struct.pack("<I", text(name)))
        started = m.call(m.addr("_ZN12cFileManager22importSamplesToProjectEPKcPKPctthttbN20FileManagerOperation14"
                                "SampleLoadModeE"), fm, text("/Samples"), names, 0, 0, 0, 0, 0xFFFF, 0, 0,
                         max_insns=100_000_000) & 0xFF      # the Sample Loader's: one file into slot 1, all of it, RAM
        until_idle(f"{name} loaded into instrument 1")
        q.step(3)
        check(any(ln.startswith("@! library") for ln in q.received()), f"{name}: the editor is told")
        q.step(172)                                         # the cycle Live had asked for before the change
        p.clear()
        q.step(172)
        check(started and not p.on, f"{name} loaded into instrument 1: hi_hat_3 is gone, no note ({started}, {len(p.on)})")
        new = sorted(w for w in set(re.findall(r"[\w']+", q.ask("list instruments"))) - listed if not w.isdigit())
        check(len(new) == 1, f"{name}: the editor's list has its name ({new})")
        word = new[0] if new else "?"
        evaluate(q, f'd1 $ s "{word}*8"')
        p.clear()
        q.step(172 * 2)
        check(len(p.on) >= 8, f"and Live plays {word}, by its new name ({len(p.on)})")

    # a synth's patch, as the Instrument screen's Load does
    q.received()
    patches = sorted(n for n in q.r.sd.files if n.lower().endswith(".patch") and "Workspace" not in n)
    check(bool(patches), f"the card has a patch to load ({patches[:1]})")
    m.call(m.addr("_ZN5Synth9loadPatchEiPKc"), q.r.synth, 0, text(patches[0].rsplit("/", 1)[-1].rsplit(".", 1)[0]),
           max_insns=400_000_000)
    p.clear()
    q.step(172 * 2)
    check(len(p.synth_on) >= 2, f"Synth 1's patch changed: Live plays it ({len(p.synth_on)})")

    # instrument 1 deleted, as the Instrument list's Delete does (it plays the .pti's sound now)
    q.received()
    started = m.call(m.addr("_ZN12cFileManager17deleteInstrumentsEhh"), fm, 0, 0, max_insns=100_000_000) & 0xFF
    until_idle("instrument 1 deleted")
    at = q.block
    q.step(172 * 3)
    late = [n for n in p.on if n[0] > at]
    check(started and not late, f"instrument 1 is gone: no note to its empty slot ({started}, {late[:3]})")
    said = q.received()
    check(any("code=name" in ln for ln in said), f"the editor is told ({[ln for ln in said if 'warn' in ln][:2]})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def track_mode_lowered(axf: Path, project: Path) -> None:
    q, p = lv1_rig(axf, project)
    m = q.m
    check(q.set_live(True), "Live on")
    evaluate(q, *(f'd{i} $ note "{i}" # s "syn{i % 3 + 1}"' for i in range(9, 17)), 'd1 $ s "hi_hat_3*4"')
    fresh_play(q, p, 30)
    check(len(p.synth_on) == 8 and not p.synth_off, f"tracks 9 to 16 each hold a synth note ({len(p.synth_on)})")
    q.received()
    m.write(m.addr("mtProject") + MUTE_AT["tracks"], b"\x01")
    m.call(m.addr("_Z21applyProjectMaxTracksv"), max_insns=100_000_000)
    q.step(3)
    check(len(p.synth_off) == 8, f"8 tracks: every one of them gets its note-off ({len(p.synth_off)})")
    p.clear()
    q.step(172 * 2)
    check(not p.synth_on, f"no note on a hidden track ({p.synth_on[:3]})")
    check(len(p.on) >= 7, f"track 1 plays on ({len(p.on)})")
    check(any(ln.startswith("@! tracks tracks=8") for ln in q.received()), "the event tracks=8")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def synth_off(axf: Path, project: Path) -> None:
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    m, last = q.m, SYNTHS - 1
    at = (m.addr("mtProject") + 19712 + 64 * last if last < 3     # strMtValues' parts in the project file, 64 B each
          else m.addr("_ZN18SynthPartsSettings5extraE") + 64 * (last - 3))
    m.write(at + 4, struct.pack("<i", 0))                         # SynthPartSettings::voiceCount: the last synth Off
    q.received()
    print(q.ask("eval", f'd1 $ s "syn{SYNTHS}"'))
    fresh_play(q, p, 172 * 2)
    said = q.received()
    print([ln for ln in said if "warn" in ln])
    check(not p.synth_on and any("code=nopatch" in ln for ln in said),
          f"synth {SYNTHS} has no voices: no note, warn nopatch ({p.synth_on[:2]})")
    print(q.ask("eval", f'd1 $ s "syn{SYNTHS + 1}"'))
    fresh_play(q, p, 172 * 2)
    check(not p.synth_on and not p.on, f"there is no synth {SYNTHS + 1}: no note ({p.synth_on[:2]})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def fine_tune(axf: Path, project: Path) -> None:
    """A fractional note, or a speed, adds to the instrument's own Fine Tune; whole semitones past +-100 cents go into the
    note. Each Live note's pitch is compared with the song's way to the same pitch: a whole note, the Fine Tune set."""
    q, p = lv1_rig(axf, project)
    m = q.m
    fine_at = m.addr("mtProject") + 3 * INSTRUMENT_BYTES + gdb_int(q, "&((strInstrument*)0)->fineTune")
    vector = m.addr("instrumentPlayer") + gdb_int(q, "&((playerEngine*)0)->playMemPtr")
    pitch_at = gdb_int(q, "&((AudioPlayMemory*)0)->pitchControl")
    cents_at = gdb_int(q, "&((AudioPlayMemory*)0)->currentFineTune")
    check(q.set_live(True), "Live on")

    def play(fine: int, control: str) -> tuple[int, int, float]:
        """The note given to track 1's player, its fine tune and its pitch."""
        m.write(fine_at, struct.pack("<b", fine))
        q.ask("hush")
        evaluate(q, f'd1 $ {control} # s "lofi_pluck_c_3"')
        fresh_play(q, p, 4)
        player = struct.unpack("<I", m.read(struct.unpack("<I", m.read(vector, 4))[0], 4))[0]
        note = p.on[0][3] if p.on else None
        return note, ((m.r8(player + cents_at) ^ 0x80) - 0x80), struct.unpack("<f", m.read(player + pitch_at, 4))[0]

    for fine, control, note, cents in ((60, 'note "0"', 60, 60), (60, 'note "0.1"', 60, 70), (0, 'note "0.1"', 60, 10),
                                       (60, 'note "0.4"', 60, 100), (60, 'note "0.45"', 61, 5), (60, 'note "-0.5"', 60, 10),
                                       (-60, 'note "-0.45"', 59, -5), (-60, 'note "0.45"', 60, -15), (100, 'note "0.5"', 61, 50),
                                       (-100, 'note "-0.5"', 59, -50), (60, 'speed "1.0293"', 61, 10)):
        got = play(fine, control)
        want = play(cents, f'note "{note - 60}"')
        check(got[:2] == (note, cents) and abs(got[2] - want[2]) <= abs(want[2]) * 1e-6,
              f"Fine Tune {fine:+d}, {control}: note {note}, {cents:+d} cents, the pitch of the song's note {note} with Fine Tune "
              f"{cents:+d} (note, cents, pitch: {got[0]}, {got[1]}, {got[2]:.6f}; the song's way {want[2]:.6f})")
    m.write(fine_at, b"\x00")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def lit(axf: Path, project: Path) -> None:
    """`lit on`: each step's slot, the hash of the body it came from, the byte range of its sound in that body, and when
    it sounds: a step every 125 ms (4 a bar at 480 BPM), one for each of Live's notes."""
    q, p = lv1_rig(axf, project)
    check(q.set_live(True), "Live on")
    body = 'd1 $ s "hi_hat_3*4"'
    reply = q.ask("eval", body)
    check(" ok" in reply, f"{body} ({reply})")
    hashed = re.search(r"hash=([0-9a-f]{8})", reply)
    fresh_play(q, p, 172)
    check(not [ln for ln in q.received() if ln.startswith("@! lit ")], "no lit events unasked")
    check(" ok" in q.ask("lit on"), "lit on")
    q.starts.clear()
    got = []
    for _ in range(172 * 2):                                # read every pass, as the editor does: a step that is
        q.step()                                            # over by the time it would go out is dropped
        got += [ln for ln in q.received() if ln.startswith("@! lit ")]
    check(len(got) > 0, f"lit events ({len(got)}; {got[:1]})")
    steps = []
    for ln in got:
        for step in re.search(r" steps=(\S+)", ln).group(1).split(","):
            slot, digest, span, at, dur = step.split(":")
            start, end = map(int, span.split("-"))
            steps.append((int(slot), digest, start, end, int(at), int(dur)))
    words = {body.encode()[a:b].decode() for _s, _h, a, b, _t, _d in steps}
    check(steps and all(s[0] == 1 for s in steps), f"slot 1 ({sorted({s[0] for s in steps})})")
    check(hashed is not None and all(s[1] == hashed.group(1) for s in steps),
          f"the body's hash ({sorted({s[1] for s in steps})}, {hashed and hashed.group(1)})")
    check(words == {"hi_hat_3"}, f"the range is the sound's name in the body ({words})")
    at = sorted({s[4] for s in steps})
    gaps = [b - a for a, b in zip(at, at[1:])]
    check(len(at) >= len(q.starts) - 2 and all(abs(g - 125) <= 3 for g in gaps),
          f"a step every 125 ms, one for each note ({len(at)} steps for {len(q.starts)} notes, {gaps[:8]})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def sound(q, blocks: int) -> list[float]:
    """The next blocks as they are heard, left and right one after the other."""
    out = []
    for _ in range(blocks):
        q.r.loop()
        left, right = q.r.interrupt()
        q.block += 1
        out += left + right
    return out


def unlike(a: list[float], b: list[float]) -> float:
    """The difference's power, as a share of a's (0 = the same sound)."""
    return sum((x - y) ** 2 for x, y in zip(a, b)) / (sum(x * x for x in a) or 1.0)


SONG_COLOURS = {                # what a song's last step left on track 1
    "filter": dict(fx=(FX_LOWPASS, 10)),
    "reverse": dict(fx=(FX_REVERSE, 1)),
    "volume": dict(volume=8),
    "pan": dict(fx=(FX_PAN, 0)),
    "bit depth and high-pass": dict(fx=(FX_BITS, 4), fx2=(FX_HIGHPASS, 60)),
}
LIVE_COLOURS = 'd1 $ s "strings-1*8" # pan 1 # lpf 300 # resonance 0.9 # crush 4 # shape 0.6 # attack 0.1 # release 1.5'


def colours_live(axf: Path, project: Path) -> None:
    """The effects that the song's last step left on a track don't colour Live's notes there, nor end their own."""
    q, p = lv1_rig(axf, project)
    empty_song(q)
    dry(q)
    q.set_bpm(480.0)

    def live_note(pattern: str) -> list[float]:
        on, reply = q.set_live(True), q.ask("eval", pattern)
        check(on and " ok" in reply, f"Live on, {pattern} ({on}, {reply})")
        q.starts.clear()
        while not q.starts:                                 # its next bar, the transport left alone
            q.step()
        out = sound(q, 130)
        check(q.set_live(False), "Live off")
        q.stop()
        q.step(200)
        return out

    def after(pattern: str, **step) -> tuple[list[float], list[float]]:
        """The song's note, and Live's while that one still sounds (a new note waits for its fade)."""
        put(q, 0, 0, 60, 3, **step)
        q.play_from(0)
        q.step(2)
        heard = sound(q, 60)
        put(q, 0, 0, -1)                                    # and plays on: a Stop would end the effect
        return heard, live_note(pattern)

    for pattern in ('d1 $ s "lofi_pluck_c_3"', 'd1 $ s "lofi_pluck_c_3" # pan 1 # lpf 900 # crush 8 # speed "-1"'):
        bare, plain = after(pattern)
        again = unlike(plain, after(pattern)[1])
        check(any(plain) and again < 1e-3, f"it sounds, and the same each time (difference {again:.2g})")
        for name, step in SONG_COLOURS.items():
            heard, live = after(pattern, **step)
            check(unlike(bare, heard) > 0.1, f"{name}: the song's note has it ({unlike(bare, heard):.2g})")
            d = unlike(plain, live)
            check(d < 1e-3, f"{name}: Live's note after it is as without it (difference {d:.2g})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def colours_song(axf: Path, project: Path) -> None:
    """Live's own settings don't colour the song's notes after Live off, held notes and tails neither."""
    q, p = lv1_rig(axf, project)
    empty_song(q)
    dry(q)
    put(q, 0, 0, 60, 3)
    put(q, 0, 4, 60, 3, fx=(FX_LOWPASS, 30))                # CE leaves the resonance here to what the filter has
    put(q, 0, 8, 60, 2)                                     # with its own filter on

    def song_notes() -> list[float]:
        q.set_bpm(120.0)
        q.step(400)
        q.play_from(0)
        out = sound(q, 600)
        q.stop()
        q.step(400)
        return out

    def by_note(a: list[float], b: list[float]) -> str:
        third = len(a) // 6
        return ", ".join(f"{unlike(a[i:i + third], b[i:i + third]):.2g}" for i in range(0, len(a), third))

    song_notes()                                            # step 8 leaves its resonance for step 4 of the next time
    plain = song_notes()
    second = song_notes()
    again = unlike(plain, second)
    print("again, by sixths:", by_note(plain, second))
    check(any(plain) and again < 1e-4, f"the song sounds, the same each time (difference {again:.2g})")
    check(q.set_live(True), "Live on")
    evaluate(q, LIVE_COLOURS)
    fresh_play(q, p, 200)
    check(len(p.on) >= 8, f"Live's notes on track 1, with every setting ({len(p.on)})")
    check(playing(q, 0), "one of them sounds")
    q.received()
    check(q.set_live(False), "Live off")
    check(not held(q, 0), f"the player holds none of the settings ({held(q, 0)})")
    q.stop()
    q.step(20)
    check(not playing(q, 0), "nor the note, nor its long release")
    after = song_notes()
    d = unlike(plain, after)
    print("after Live, by sixths:", by_note(plain, after))
    check(d < 1e-3, f"the song sounds as before Live (difference {d:.2g})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


# The song's steps that carry something into later ones: (what is on track 1, the place for Live on, for Live
# off, and of the first step after it that starts afresh)
CARRIED = {
    "nudge": ({0: dict(note=60, nudge=50), 4: dict(note=64), 8: dict(note=64), 12: dict(note=64)}, 0.2, 34.2, 35.9),
    "arp": ({0: dict(note=60, fx=(FX_ARP, 14), fx2=(FX_CHORD, 3)), 8: dict(note=72)}, 2.2, 20.2, 23.95),
    "roll": ({0: dict(note=60, fx=(FX_ROLL, 5)), 8: dict(note=72)}, 2.2, 20.2, 23.95),
}


def carried_nudge(axf: Path, project: Path) -> None:
    carried(axf, project, "nudge")


def carried_arp(axf: Path, project: Path) -> None:
    carried(axf, project, "arp")


def carried_roll(axf: Path, project: Path) -> None:
    carried(axf, project, "roll")


def carried(axf: Path, project: Path, name: str) -> None:
    """The song after Live off, note for note as if Live had never been on: a nudged note that waited when Live came on,
    an arp and a roll under way. Also with the audio interrupt fired inside setLive, and after a Stop and Play."""
    q = LiveRig(axf, project)
    m = q.m
    told: list[tuple] = []
    where = [0.0]

    def place() -> float:
        return (q.transport_now()[1] - 1) / STEP

    def note(kind):
        return lambda mm: told.append((round(where[0], 1), kind, mm.arg(1) & 0xFF, mm.read(mm.arg(2), 1)[0]))

    for kind, symbol in (("on", "_ZN9Sequencer10sendNoteOnEhPNS_9strPlayer14strPlayerTrack11strSendStepE"),
                         ("off", "_ZN9Sequencer11sendNoteOffEhPNS_9strPlayer14strPlayerTrack11strSendStepEa")):
        q.r.watch(m.addr(symbol), note(kind))
    m.uc.ctl_flush_tb()
    set_live, plain_interrupt, inside = m.addr("_ZN4mods4live7setLiveEb"), q.r.interrupt, [0]

    def interrupt(stack=None):
        """One that fires inside setLive."""
        out = plain_interrupt(stack)
        q.block += 1
        return out

    def switch_live(on: bool, preempted: bool) -> None:
        if not preempted:
            check(q.set_live(on), f"Live {'on' if on else 'off'} at step {where[0]:.2f}")
            return
        q.r.interrupt = interrupt
        inside[0] += q.r.call_preempted(set_live, (int(on),), 20, 900)
        q.r.interrupt = plain_interrupt
        check(q.r.preempt_last & 0xFF != 0, f"Live {'on' if on else 'off'} at step {where[0]:.2f}, the interrupt inside")

    def song(steps: dict, on_at: float, off_at: float, afresh: float, live: bool, preempted: bool = False) -> list[tuple]:
        """The song's notes from that step on, and those of a new Play."""
        empty_song(q)
        for step, what in steps.items():
            put(q, 0, step, what["note"], 0, what.get("fx", (0, 0)), what.get("fx2", (0, 0)), nudge=what.get("nudge", -1))
        q.stop()
        q.step(4)
        q.play_from(0)
        todo = [(on_at, True), (off_at, False)] if live else []
        began = False
        bars = 0        # the song plays on through setLive: the whole bars it went past its place while the interrupt fired inside
        while where[0] < off_at + 30 + 16 * bars:
            where[0] = place()
            if todo and where[0] > todo[0][0] + 16 * bars:
                switch_live(todo[0][1], preempted)
                todo = todo[1:]
                late = place() - (on_at if todo else off_at) - 16 * bars
                bars += max(0, math.ceil(late / 16 - 0.1))
            if not began and where[0] > afresh + 16 * bars:
                told.clear()                                # what was under way, a roll or an arp, the song alone plays on
                began = True
            q.step()
        after = [(n[0] - 16 * bars, *n[1:]) for n in told[[n[1] for n in told].index("on"):]]
        q.stop()
        q.step(4)
        told.clear()
        where[0] = 0.0
        q.play_from(0)
        while where[0] < 14:
            q.step()
            where[0] = place()
        again = list(told)
        where[0] = 0.0
        return after + [("play again",)] + again

    def only(notes: list[tuple], what: str) -> list:
        return [n[2:] for n in notes if n[1:2] == (what,)]

    q.set_bpm(200.0)
    steps, on_at, off_at, afresh = CARRIED[name]
    want = song(steps, on_at, off_at, afresh, live=False)
    check(len(only(want, "on")) >= 5, f"{name}: the song without Live plays {len(only(want, 'on'))} notes")
    for preempted in (False, True):
        got = song(steps, on_at, off_at, afresh, live=True, preempted=preempted)
        check(only(got, "on") == only(want, "on"), f"{name}: after Live off the same notes ({len(only(got, 'on'))} of "
              f"{len(only(want, 'on'))}; {only(got, 'on')[:6]}, {only(want, 'on')[:6]})")
        check(len(only(got, "off")) == len(only(want, "off")), f"{name}: and as many note-offs")
        near = [abs(a[0] - b[0]) for a, b in zip([n for n in got if n[1:2] == ("on",)], [n for n in want if n[1:2] == ("on",)])]
        check(not near or max(near) <= 0.2, f"{name}: at the same steps (at most {max(near, default=0):.2f} away)")
    check(inside[0] >= 2, f"{inside[0]} interrupts fired inside setLive")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def tempo_effect(axf: Path, project: Path) -> None:
    """setcps against a Tempo effect of the song: the tempo asked for is in force, but an export's song keeps its own."""
    q = LiveRig(axf, project)
    m = q.m
    empty_song(q)
    put(q, 0, 0, 60, 0, fx=(FX_TEMPO, 60))
    own = q.set_bpm(150.0)
    q.play_from(0)
    q.step(60)
    fx = q.bpm()
    check(fx != 150.0, f"the song's Tempo effect is in force ({fx} BPM; the project's was {own})")
    check(q.set_live(True) and q.bpm() == fx, "Live on: it still is")
    reply = q.ask("eval", "setcps 1")
    check(" ok" in reply and " cps=1" in reply and q.bpm() == 240.0, f"setcps 1: 240 BPM in force ({reply}, {q.bpm()})")
    q.step(200)
    check(q.bpm() == 240.0, "and stays")
    bar = (q.transport_now()[1] - 1) // (16 * STEP)
    for _ in range(3000):                                   # to the next bar: the song's step 0 with its Tempo effect
        q.step()
        if (q.transport_now()[1] - 1) // (16 * STEP) > bar:
            break
    q.step(20)
    check(q.bpm() == fx, f"until the song plays its Tempo effect again, as CE's Tempo effect does ({q.bpm()} BPM)")
    q.stop()
    check(q.bpm() == 240.0, "after a Stop: the project's, as setcps set it")

    # an export renders the song with its own tempo, whatever the editor asks for meanwhile
    seq = m.addr("sequencer")
    m.call(m.addr("_ZN9Sequencer15detachFromTimerEv"), seq)
    reply = q.ask("eval", "setcps 0.5")
    check(q.bpm() == 240.0 and " cps=1" in reply, f"setcps during an export changes nothing, and says so ({reply}, {q.bpm()})")

    # and Live turned off meanwhile leaves the song's waiting nudged note to it
    empty_song(q)
    put(q, 0, 0, 60, 0, nudge=50)
    q.play_from(0)
    for _ in range(200):
        q.step()
        if q.transport_now()[1] > 20:
            break
    q.notes.clear()
    where = q.transport_now()
    check(where[1] < 250 and q.set_live(False), f"Live off in an export, a nudged note waits ({where})")
    q.step(60)
    check([n[0] for n in q.notes][:1] == ["on"], f"it is in the export ({q.notes[:2]}, {q.transport_now()})")
    m.call(m.addr("_ZN9Sequencer13attachToTimerEv"), seq)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def library_once(axf: Path, project: Path) -> None:
    """A file operation that changes many instruments, over many main-loop passes: one library event, once it is over."""
    q, p = lv1_rig(axf, project)
    m = q.m
    fm = m.addr("newFileManager")
    check(q.set_live(True), "Live on")
    q.step(3)
    q.received()
    active = m.addr("mtProject")                            # strInstrument::isActive is its first byte
    at = fm + gdb_int(q, "&((cFileManager*)0)->currentOperation")
    for name in ("fmImportModFile", "fmImportSamplesToWorkspace", "fmDeleteInstruments", "fmCopyInstrumentsInWorkspace",
                 "fmImportSampleFromSampleEditor"):
        was = [m.r8(active + i * INSTRUMENT_BYTES) for i in range(4)]
        during = []
        for i in range(4):                                  # as the operation's steps do, one a pass
            m.write(at, bytes([gdb_int(q, name)]))
            m.write(active + i * INSTRUMENT_BYTES, bytes([1 - was[i]]))
            m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
            during += q.received()
        check(during.count("@! library") == 0, f"{name}: none while it runs ({during.count('@! library')})")
        m.write(at, bytes([0]))
        m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
        m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
        check(q.received().count("@! library") == 1, f"{name}: one when it is over")
        for i in range(4):
            m.write(active + i * INSTRUMENT_BYTES, bytes([was[i]]))
        q.step(3)
        q.received()
    check(q.set_live(False), "off")
    m.write(at, bytes([gdb_int(q, "fmImportModFile")]))
    check(not q.set_live(True), "refused while a module is imported")
    m.write(at, bytes([0]))
    check(q.set_live(True), "on once it is over")

    # CE's own: two instruments deleted, from its first step to its last
    q.step(3)
    q.received()
    started = m.call(m.addr("_ZN12cFileManager17deleteInstrumentsEhh"), fm, 0, 1, max_insns=100_000_000) & 0xFF
    passes = 0
    while m.r8(at) or passes == 0:
        q.step()
        passes += 1
        if passes > 4000:
            break
    q.step(3)
    events = q.received().count("@! library")
    check(started and events == 1, f"CE's delete of two instruments, {passes} passes: one library event ({started}, {events})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


# -- Task 19: the serial port, shared with the console --------------------------------------------------

ACM_IN, ACM_NOTIFY = 6, 5               # USB_CDC_VCOM_DIC_BULK_IN_ENDPOINT and _CIC_INTERRUPT_IN_ENDPOINT
CONFIG_OFF = 'err code=off msg="Live mode is off in Config > Mods"'
STOPPED = 'err code=off msg="Live mode has stopped: switch the Tracker off and on again"'


class Computer:
    """A computer on the USB serial port. The firmware's own CDC task and callback run (virtual_com.c); the USB
    stack under them is this: a packet of at most 512 bytes each way at a time, each sent once the one before is done."""

    def __init__(self, q: LiveRig):
        self.q, m = q, q.m
        self.reading = True             # the program reads what comes
        self.armed = False              # the firmware can take a packet
        self.packets: list[bytes] = []  # to send
        self.text = b""                 # what came
        self.seen = 0
        self.resets: list[int] = []     # len(text) at each USB_DeviceReset
        self.events = {n: gdb_int(q, f"kUSB_DeviceCdcEvent{n}") for n in ("SendResponse", "RecvResponse", "SetControlLineState")}
        self.recv_buffer = m.addr("_ZL12s_currRecvBuf") if "_ZL12s_currRecvBuf" in m.elf.symbols else m.addr("s_currRecvBuf")
        self.callback, self.task = m.addr("USB_DeviceCdcVcomCallback"), m.addr("_ZN7UsbImpl6updateEv")
        self.param, self.scratch = m.alloc(32, 8), m.alloc(64, 8)
        m.stub_function(m.addr("USB_DeviceCdcAcmSend"), self._send)
        m.stub_function(m.addr("USB_DeviceCdcAcmRecv"), self._recv)
        m.stub_function(m.addr("USB_DeviceTaskFunction") if "USB_DeviceTaskFunction" in m.elf.symbols
                        else m.addr("USB_DeviceEhciTaskFunction"), lambda mm: 0)
        m.stub_function(m.addr("USB_DeviceReset"), self._reset)
        m.uc.ctl_flush_tb()
        m.call(m.addr("_Z15DevConsole_InitP12PlatformImpl"), q.r.platform)
        m.call(m.addr("USB_DeviceCdcVcomInit"), m.addr("g_composite"))
        self.pong = "@tracker-dev plus " + m.cstr(m.r32(m.addr("_ZN12PlatformImpl10systemInfoE")))
        self.connect()

    def _send(self, mm) -> int:
        if mm.arg(1) == ACM_IN and mm.arg(3):
            self.in_flight = bytes(mm.read(mm.arg(2), mm.arg(3)))
        return 0

    def _recv(self, mm) -> int:
        self.armed = True
        return 0

    def _reset(self, mm) -> int:
        self.resets.append(len(self.text))
        return 0

    def _event(self, name: str) -> None:
        self.q.m.call(self.callback, 0, self.events[name], self.param)

    def connect(self) -> None:
        """The USB device is set up, after a start or a reset."""
        self.in_flight = None
        self.q.m.call(self.q.m.addr("USB_DeviceCdcVcomSetConfigure"), 0, 1)

    def dtr(self, on: bool) -> None:
        m = self.q.m
        m.write(self.param, struct.pack("<IIHHB", self.scratch, self.scratch + 4, 0, 3 if on else 0, 1))
        self._event("SetControlLineState")

    def open(self) -> None:
        self.packets.clear()
        self.text, self.seen = b"", 0
        self.dtr(True)
        self.dtr(True)                  # pyserial sets DTR, then RTS: two of them

    def close(self) -> None:
        self.dtr(False)

    def write(self, data: bytes | str) -> None:
        data = data.encode() if isinstance(data, str) else data
        self.packets += [data[i:i + 512] for i in range(0, len(data), 512)]

    def step(self, passes: int = 1) -> None:
        """Main-loop passes as main() has them: the USB, then the Tracker; and the audio interrupt."""
        m = self.q.m
        for _ in range(passes):
            if self.in_flight is not None and self.reading:
                self.text += self.in_flight
                length, self.in_flight = len(self.in_flight), None
                m.write(self.param, struct.pack("<III", 0, length, 0))
                self._event("SendResponse")
            if self.armed and self.packets:
                packet = self.packets.pop(0)
                self.armed = False
                m.write(self.recv_buffer, packet)
                m.write(self.param, struct.pack("<III", 0, len(packet), 0))
                self._event("RecvResponse")
            m.call(self.task, m.addr("g_UsbState"), max_insns=100_000_000)
            self.q.step()

    def lines(self, passes: int = 6) -> list[str]:
        """The whole lines that came since the last call, after a few passes."""
        self.step(passes)
        end = self.text.rfind(b"\n") + 1
        got, self.seen = self.text[self.seen:end], max(self.seen, end)
        return got.decode("utf-8", "replace").splitlines()

    def ask(self, words: str, body: str | None = None, passes: int = 6) -> list[str]:
        self.q.id += 1
        self.write(f"{self.q.id} {words}" + ("\n" if body is None else f" {len(body)}\n{body}"))
        return self.lines(passes)

    def usb_reset(self) -> None:
        self.q.m.call(self.q.m.addr("_ZN7UsbImpl5resetEv"), self.q.m.addr("g_UsbState"))


def answered(lines: list[str], ident: int) -> list[str]:
    return [ln for ln in lines if ln.startswith(f"@{ident} ")]


def port(axf: Path, project: Path) -> None:
    """The switch On: requests go to the server and every other line to the console; whole lines only come back."""
    q = LiveRig(axf, project)
    m = q.m
    pc = Computer(q)
    pc.open()
    first = pc.lines()
    check(not live_lines("\n".join(first)), f"the log so far, nothing of Live mode's ({first[-1:]})")
    pc.write("ping\n")
    got = pc.lines()
    check(got == [pc.pong], f"ping, and nothing of Live mode's for a terminal ({got})")
    pc.write("help\nstorage maybe\nwhat\n" + "x" * 200 + "\n")
    got = pc.lines()
    check(got == ["@ok commands: ping, storage on|off, flash <name>, reboot, help", "@err usage: storage on|off",
                  "@err unknown command: what", "@err line too long"], f"the console's other answers ({got})")
    connected = m.addr("_ZN4mods4live4port13hostConnectedEv")
    check(m.call(connected) & 0xFF == 0, "a terminal isn't an editor")
    got = pc.ask("hello 3")
    check(len(got) == 1 and " ok proto=3 " in got[0] and "live=off" in got[0], f"hello ({got})")
    check(m.call(connected) & 0xFF == 1, "now an editor is connected")
    got = pc.ask("eval", 'd1 $ s "syn1*4"')
    check(got == [f'@{q.id} err code=off msg="Live mode is off on the Tracker"'], f"an eval with Live off ({got})")

    check(q.set_live(True), "Live on")
    check("@! live on=1" in pc.lines(), "the event live on=1 comes by itself")
    got = pc.ask("eval", 'd1 $ s "syn1*4"')
    check(got and re.fullmatch(rf"@{q.id} ok slot=1 hash=[0-9a-f]{{8}}", got[0]) is not None and got[1].startswith("@! slot slot=1 "),
          f"an eval: its reply, then its events ({got})")
    # a body of 3,000 bytes with lines like commands in it, and a ping right behind it
    q.id += 1
    body = 'd2 $ s "syn1"\n' + "-- 7 hush\nping\n".replace("ping", "-- ping") * 170
    pc.write(f"{q.id} eval {len(body)}\n{body}ping\n")
    got = pc.lines(12)
    check(len(answered(got, q.id)) == 1 and " ok slot=2" in answered(got, q.id)[0] and got.count(pc.pong) == 1,
          f"a body of {len(body)} bytes over many packets, then ping ({got})")

    # the lists, longer than every buffer, with log text written all the while, also from the interrupt's side
    log = m.addr("DevConsole_Printf")
    text = m.put_str("log %d and ")
    rest = m.put_str("its end\n")
    q.id += 1
    pc.write(f"{q.id} list functions\n")
    whole = []
    for i in range(60):
        m.call(log, text, i)
        whole += pc.lines(1)
        m.call(log, rest)
    whole += pc.lines(60)
    items = [ln for ln in whole if ln.startswith(f"@{q.id} item name=")]
    logs = [ln for ln in whole if ln.startswith("log ")]
    others = [ln for ln in whole if ln not in items and ln not in logs and not ln.startswith("@! ")]
    check(len(items) > 100 and others == [f"@{q.id} ok"], f"a list of {len(items)} items, every line whole ({others[:3]})")
    check(logs == [f"log {i} and its end" for i in range(60)], f"60 log lines written in halves, each whole ({logs[:2]})")

    # nobody reads: the music goes on, the computer has to wait, and nothing is lost
    q.play()
    pc.reading = False
    before = len(q.starts)
    first_id = q.id + 1
    for _ in range(300):
        q.id += 1
        pc.write(f"{q.id} status\n")
    pc.packets = [b"".join(pc.packets)[i:i + 512] for i in range(0, len(b"".join(pc.packets)), 512)]
    pc.step(700)
    check(len(pc.packets) > 0, f"the computer's writes wait ({len(pc.packets)} packets)")
    check(len(q.starts) > before, "the patterns play on")
    pc.reading = True
    got = pc.lines(900)
    ends = [ln.split(" ")[0] for ln in got if re.match(r"@\d+ ok", ln)]
    check(ends == [f"@{i}" for i in range(first_id, q.id + 1)], f"then all 300 are answered, in order ({len(ends)})")

    # a body stops: a time limit, and quiet, both in real milliseconds
    q.id += 1
    pc.write(f"{q.id} eval 50\nd1 $")
    got = pc.lines(330)                                     # 0.96 s
    check(not answered(got, q.id), "a body may stop for a second")
    got = pc.lines(40)
    check("err code=timeout" in "".join(answered(got, q.id)), f"then it is given up ({answered(got, q.id)})")
    pc.step(100)
    check(" ok " in pc.ask("status")[-1], "and the next request is answered")

    # Review Focus 3: the editor quits in the middle of a body
    pc.write("90 eval 50\nd1 $ s")
    pc.step(3)
    pc.close()
    pc.step(3)
    check(m.call(connected) & 0xFF == 0, "closed: no editor")
    pc.open()
    pc.write("ping\n")
    got = pc.lines()
    check(got == [pc.pong], f"half a body, then a terminal: ping goes to the console ({got})")
    pc.close()
    pc.open()
    got = pc.ask("hello 3")
    check(len(got) == 1 and "live=on" in got[0], f"and the next editor's hello is answered ({got})")
    got = pc.ask("status")
    slots = [ln for ln in got if " item slot=" in ln]
    check(not slots, f"the patterns ended with the editor that went, as Tidal's end with its process: status lists "
          f"none ({slots[:1]})")

    # bye, before the reset that waits for the port to be closed
    lines = len(pc.text)
    pc.usb_reset()
    got = pc.lines(4)
    check("@! bye" in got and not pc.resets, f"bye, and the reset waits ({got})")
    pc.close()
    pc.step(2)
    check(len(pc.resets) == 1 and b"@! bye\n" in pc.text[lines:pc.resets[0]], "the port closed: the reset, after bye")
    pc.connect()
    pc.open()
    pc.write("ping\n")
    got = pc.lines()
    check(got == [pc.pong], f"after it no bye is left for the next program ({got})")
    pc.usb_reset()
    check("@! bye" not in pc.lines(4), "a terminal, as a script that turns storage on, gets no bye")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def port_reset(axf: Path, project: Path) -> None:
    """The bus is configured afresh (USB_DeviceCdcVcomSetConfigure) while a packet waits for room in the port: it is the
    old program's and is forgotten there, and the new program's first request is answered."""
    q = LiveRig(axf, project)
    pc = Computer(q)
    pc.open()
    check(any(" ok" in ln for ln in pc.ask("hello 3")), "an editor")
    pc.reading = False                                      # it stops reading: the replies fill the port, then its input
    pc.write("".join(f"{q.id + i} list instruments\n" for i in range(1, 200)))
    q.id += 199
    waited = 0
    for _ in range(400):
        pc.step()
        waited = waited + 1 if pc.packets and not pc.armed else 0
        if waited > 20:
            break
    check(waited > 20, f"a packet waits for room ({len(pc.packets)} to send)")
    pc.connect()                                            # a bus reset: configured afresh
    pc.reading = True
    pc.open()
    got = pc.ask("hello 3", passes=20)
    check(any(ln.startswith(f"@{q.id} ok") for ln in got), f"the new program's hello is answered ({[ln for ln in got if ln.startswith('@')][-3:]})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def port_off(axf: Path, project: Path) -> None:
    """The switch Off: the port answers by itself, nothing of the engine runs, and the console is as it was."""
    q = LiveRig(axf, project, live_on=False)
    m = q.m
    block = m.sym("_ZN4mods4live6memory5blockE")
    was = bytes(m.read(block.addr, block.size))
    pc = Computer(q)
    pc.open()
    first = pc.lines()
    check(not [ln for ln in first if ln.startswith("@") or "live" in ln], f"Off: nothing of Live mode's ({first[-2:]})")
    pc.write("ping\n")
    check(pc.lines(2) == [pc.pong], "ping")
    check(pc.ask("hello 3", passes=2) == [f"@{q.id} {CONFIG_OFF}"], "hello: err code=off")
    q.id += 1
    pc.write(f"{q.id} ev")
    pc.step()
    pc.write("al 18\nd1 $ s")
    pc.step()
    pc.write(' "x"\n9 hush\nping\n')
    got = pc.lines(3)
    check(got == [f"@{q.id} {CONFIG_OFF}", pc.pong], f"an eval over three reads, a request in its body: "
          f"one answer, then the console ({got})")
    pc.usb_reset()
    check("@! bye" in pc.lines(4), "the editor that waits gets bye too")
    pc.close()
    pc.step(2)
    pc.connect()
    check(bytes(m.read(block.addr, block.size)) == was, "not one byte of Live mode's memory was written")

    # On, Live on, a pattern; then Off in Config, half a request under way
    q.switch(True)
    pc.open()
    pc.ask("hello 3", passes=8)
    check(q.set_live(True) and "@! live on=1" in pc.lines(), "switched On, Live on")
    check(" ok slot=1" in "".join(pc.ask("eval", 'd1 $ s "syn1*4"')), "a pattern")
    pc.lines()
    q.id += 2
    pc.write(f"{q.id - 1} list functions\n{q.id} eval 13\nd1 $ s")
    pc.step(2)
    q.switch(False)
    check(q.state() == OFF, "switched Off in Config")
    pc.write(' "syn1"')
    got = pc.lines(80)
    check(got.count("@! live on=0") == 1, f"the editor is told, though nothing of Live mode runs any more ({got[-2:]})")
    check(answered(got, q.id - 1)[-1:] == [f"@{q.id - 1} ok"], "the list it asked for before came to its end")
    check(answered(got, q.id) == [f"@{q.id} {CONFIG_OFF}"], f"and the request that was under way was answered ({answered(got, q.id)})")
    wants = m.addr("_ZN4mods4live11wantsUpdateEv")
    check(m.call(wants) & 0xFF == 0, "then no pass of Live mode runs")
    check(pc.ask("status") == [f"@{q.id} {CONFIG_OFF}"], "a request: err code=off")
    q.switch(True)
    pc.step(3)
    got = pc.ask("hello 3")
    check(any("live=off" in ln for ln in answered(got, q.id)), f"On again: the server answers ({got})")
    check(q.set_live(True) and "@! live on=1" in pc.lines(), "and Live on is told")
    check("slot=1" not in " ".join(pc.ask("status")), "no pattern of before")

    # Off with the port closed: done at once
    pc.close()
    pc.step(2)
    q.switch(False)
    pc.step(2)
    check(m.call(wants) & 0xFF == 0, "Off with the port closed: no pass runs")
    pc.open()
    pc.write("ping\n")
    got = pc.lines()
    check(got == [pc.pong], f"and the next program gets nothing of it ({got})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def port_failed(axf: Path, project: Path) -> None:
    """After a stack overflow, and after a fault, the port still answers."""
    q = LiveRig(axf, project)
    m = q.m
    pc = Computer(q)
    pc.open()
    pc.ask("hello 3")
    check(q.set_live(True), "Live on")
    pc.ask("eval", 'd1 $ s "syn1*8"')
    pc.lines()
    m.write(m.addr("_ZN4mods4live14testDeepUpdateE"), bytes((34,)))
    got = pc.lines()
    check(q.state() == FAILED, "a stack overflow")
    check("@! live on=0" in got and "live: stopped: its stack overflowed" in got, f"the editor is told, and the log ({got})")
    for words, body in (("status", None), ("eval", "d1 $ silence"), ("hello 3", None)):
        got = pc.ask(words, body, passes=2)
        check(got == [f"@{q.id} {STOPPED}"], f"{words}: answered at once ({got})")
    pc.write("ping\n")
    check(pc.lines() == [pc.pong], "the console too")

    # a fault: the console's report, polled from its handler, also with a line of Live mode's cut
    pc.write("5 hello 3\n")
    m.write(m.addr("_ZN12_GLOBAL__N_17faultedE"), b"\x01")
    pc.write("ping\n")
    got = pc.lines(3)
    check(any(ln.startswith("@fault ") for ln in got) and not answered(got, 5), f"after a fault every line gets the report ({got})")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


# -- Task 21: the device ladder's projects, and the figures with 16 patterns ---------------------------

def tidal_blocks(text: str) -> list[str]:
    """A .tidal file's blocks as the editor's Ctrl+A sends them: each begins with dN or setcps and ends at a blank line
    or the next one; comment lines between blocks are left out."""
    blocks: list[list[str]] = []
    open_ = False
    for line in text.splitlines():
        if re.match(r"(d\d+|setcps)\b", line):
            blocks.append([line])
            open_ = True
        elif not line.strip():
            open_ = False
        elif open_:
            blocks[-1].append(line)
    return ["\n".join(b) for b in blocks]


def ladder(project: Path) -> tuple[dict[str, Path], Path]:
    """The ladder's projects and pattern files (make_live_test_projects.py), made afresh from the given one."""
    import make_live_test_projects
    parent = Path(tempfile.mkdtemp(prefix="live-ladder-"))
    return make_live_test_projects.make_all(project, parent), parent / "patterns"


def loads(lines: list[str]) -> list[str]:
    return [ln for ln in lines if " code=load" in ln or " code=overload" in ln]


def projects(axf: Path, project: Path) -> None:
    """Each project of the ladder opened through CE's Open: its track mode, samples and synths as written, and its
    pattern file evaluated and played (LV2's 16 patterns for 20 cycles) with no note dropped and no load warning."""
    import make_live_test_projects as mk
    made, patterns = ladder(project)
    for name, folder in made.items():
        voices, mode, count = mk.PROJECTS[name]
        tracks = (mode + 1) * 4
        q = LiveRig(axf, folder)
        q.lists.refill()                                    # the file lists' names, as replaced_while_on
        check(q.r.open_project(PROJECT) != 0, f"{name}: File > Open starts")
        q.quiet()
        check(q.set_live(True), f"{name}: Live on")
        hello = q.ask("hello 3")
        check(f" tracks={tracks} " in hello + " " and f" voicetotal={mk.TOTAL_VOICES}" in hello,
              f"{name}: {tracks} tracks, voicetotal {mk.TOTAL_VOICES} ({hello})")
        listed = q.ask("list synths")
        got = [int(v) for v in re.findall(r" voices=(\d+)", listed)]
        check(got == [v for v in voices if v], f"{name}: the synths that are on, with their voices {list(voices)} ({got})")
        words = mk.sample_words(folder)
        names = re.findall(r' name="([^"]*)"', q.ask("list instruments"))
        check(len(words) == count and names == words, f"{name}: {count} samples, named as the pattern file has them "
              f"({names}, {words})")
        text = (patterns / f"{name.split()[0]}.tidal").read_text()
        blocks = tidal_blocks(text)
        check(all(len(w) <= mk.WORD for b in blocks for t in re.findall(r'"([^"]*)"', b) for w in re.findall(r"[\w.-]+", t)),
              f"{name}: every word of the pattern file is at most {mk.WORD} characters")
        q.set_bpm(480.0)                                    # a bar in 172 blocks
        q.play_from(0)
        q.step(5)
        q.received()
        for b in blocks:
            reply = q.ask("eval", b)
            refused = name == mk.LV4 and b.startswith("d9 ")
            want = f"code=range" if refused else " ok"
            check(want in reply and (not refused or "the project has 8 tracks: d9 can't play" in reply),
                  f"{name}: {b.splitlines()[0]} -> {reply}")
        before = q.counts()
        cycles = 20 if name == mk.LV2 else 4
        q.step(172 * cycles + 10)
        after = q.counts()
        lines = q.received()
        played = after["starts"] - before["starts"]
        print(f"{name}: {len(blocks)} blocks, {cycles} cycles, {played} notes, counts {after}")
        # each pattern has a note in every cycle, from the first bar line after its eval, up to a cycle in
        check(played >= (cycles - 1) * len([b for b in blocks if not b.startswith("d9 ") or name != mk.LV4]),
              f"{name}: the patterns play ({played} notes)")
        check(after["drops"] == before["drops"], f"{name}: no note dropped ({after['drops'] - before['drops']})")
        check(not loads(lines), f"{name}: no load warning ({loads(lines)[:2]})")
        warned = [ln for ln in lines if " warn " in ln and "code=ignored" not in ln]
        check(not warned or name == mk.LV2, f"{name}: no warning but `ignored` ({warned[:2]})")
        check(not q.r.failures, f"{name}: no rig failures ({q.r.failures[:1]})")
        check(q.r.max_stack() <= STACK_CEILING, f"{name}: main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


def cost16(axf: Path, project: Path) -> None:
    """LV2 with its 16 patterns: the figures of LIVE_PLAN.md's Cost, in instructions (the closed engines left out)."""
    import make_live_test_projects as mk
    made, patterns = ladder(project)
    q = LiveRig(axf, made[mk.LV2])
    m = q.m
    blocks = tidal_blocks((patterns / "LV2.tidal").read_text())
    check(q.set_live(True), "Live on")
    q.ask("hello 3")
    total = [0]
    cache: dict = {}
    hook_open_blocks(q.r, lambda uc, address, size, user: total.__setitem__(0, total[0] + thumb_count(m, address, size, cache)))
    live, update = Cost(q, "_ZN4mods4live10audioBlockEv"), Cost(q, "_ZN4mods4live6updateEv")
    ev = Cost(q, "_ZN2tl7Runtime4evalEPKci")
    queue, silence = Cost(q, "_ZN2tl7Runtime5queueEPFmvEm"), Cost(q, "_ZN2tl7Runtime7silenceEi")
    passes: list[int] = []

    def step(n: int) -> None:
        for _ in range(n):
            before = total[0]
            q.r.loop()
            passes.append(total[0] - before)
            q.interrupt()

    q.set_bpm(276.0)                                        # a bar in 300 blocks
    q.play_from(0)
    step(5)
    for b in blocks:
        check(" ok" in q.ask("eval", b), f"{b.splitlines()[0]}")
    step(20)
    for c in (live, update, queue):
        c.clear()
    passes.clear()
    q.starts.clear()
    step(300 * 4)                                           # 4 bars
    n = lambda c: max(c.all)                                # noqa: E731
    print(f"16 patterns, 4 bars, {len(q.starts)} notes")
    print(f"  main-loop pass: longest {max(passes):,} instructions, median {sorted(passes)[len(passes) // 2]:,}")
    print(f"  Live's part of an audio block (audioBlock): {live.text()}")
    print(f"  live::update(): longest {n(update):,}, median {sorted(update.all)[len(update.all) // 2]:,}")
    print(f"  Runtime::queue in update(): longest {n(queue):,}")
    longest_pass, block_all, block_own, longest_update = max(passes), max(live.all), max(live.own), n(update)
    check(longest_update <= LOOKAHEAD_US * CLOCK_MHZ, f"update() {longest_update:,} <= the engine's lookahead, "
          f"{LOOKAHEAD_US / 1000:g} ms at {CLOCK_MHZ} MHz")

    # eval of each heavy pattern while the 16 play, and the queue of eval() and silence(), which has no
    # time limit: steady, and right after a Stop and Play (every ring empty, so the most it queues at once)
    for i, text in enumerate(HEAVY_PATTERNS):
        ev.clear()
        reply = q.ask("eval", text.replace("d1 $", "d16 $", 1))
        check(" ok" in reply, f"heavy pattern {i} on d16 ({reply})")
        print(f"  heavy pattern {i}: Runtime::eval {max(ev.all):,} instructions")
        step(20)
    check(" ok" in q.ask("eval", blocks[-1]), "d16 back")
    step(20)
    queued = {}
    for when in ("steady", "after Stop and Play"):
        if when != "steady":
            q.stop()
            q.play_from(0)
        queue.clear()
        silence.clear()
        q.ask("eval", blocks[0])
        in_eval = max(queue.all)
        q.ask("silence 2")
        queued[when] = (in_eval, max(silence.all))
        print(f"  {when}: Runtime::queue in eval {in_eval:,} instructions, Runtime::silence {max(silence.all):,}")
        q.ask("eval", blocks[1])
        step(20)

    psp = m.call(m.addr("_ZN4mods4live14stackHighWaterEv"))
    print(f"  PSP high-water {psp:,} B of {STACK:,}; main stack {q.r.max_stack():,} B (ceiling {STACK_CEILING:,})")
    check(0 < psp < STACK, f"Live's stack {psp:,} B < {STACK:,} B")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def downbeat(axf: Path, project: Path) -> None:
    """LV2's 16 patterns: Stop and Play, then the main loop's next pass k blocks late (a long pass). The rings are filled
    afresh by the main loop after a Play (Task 11's epoch), so a pass that comes late may lose the first bar's notes.
    Two ways: Stop, passes while stopped, Play; and Stop and Play with no pass between (one block)."""
    import make_live_test_projects as mk
    made, patterns = ladder(project)
    q = LiveRig(axf, made[mk.LV2])
    check(q.set_live(True), "Live on")
    q.ask("hello 3")
    q.set_bpm(276.0)
    q.play_from(0)
    q.step(5)
    for b in tidal_blocks((patterns / "LV2.tidal").read_text()):
        check(" ok" in q.ask("eval", b), f"{b.splitlines()[0]}")
    q.step(320)
    q.stop()
    q.step(5)
    q.play_from(0)
    began = q.block
    q.starts.clear()
    q.step(40)
    whole = len([s for s in q.starts if s.block - began <= 1])
    print(f"the downbeat with no late pass: {whole} notes in its first 2 blocks")
    q.step(300)
    for how in ("no pass between Stop and Play", "passes while stopped"):
        for k in (0, 3, 6, 7, 10, 20):
            q.stop()
            if how == "passes while stopped":
                q.step(3)
            else:
                q.interrupt()
            q.play_from(0)
            began, drops = q.block, q.counts()["drops"]
            q.starts.clear()
            for _ in range(k):
                q.interrupt()
            q.step(40)
            first = [s.block - began for s in q.starts]
            dropped = q.counts()["drops"] - drops
            on_time = sum(1 for b in first if b <= 1)
            late = sum(1 for b in first if 1 < b <= k + 1)
            print(f"  {how}, next pass {k} blocks ({k * 128 / 44.1:.1f} ms) late: {on_time} of the downbeat's {whole} on time, "
                  f"{late} late, {dropped} dropped, first at block {min(first) if first else None}")
            if how == "passes while stopped":
                check(on_time == whole and not dropped, f"{how}, {k} blocks: the downbeat whole and on time")
            q.step(300)
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


HEAVY_PATTERNS = (
    'd1 $ every 2 (fast 2) $ s "bd*2 [sn bd] sn"',
    "d1 $ every 2 (fast 2) $ every 3 rev $ off 0.25 (|+ n 12) $ arp \"<up down>\" $ "
    "n \"c'<maj min>'<[4 5] 6>'[i ii]'<o [o o]>'<d1 d2>'[5 <6 7>]'<i i>'<3 [4 5]>\" "
    "# s \"bd\" # gain \"<1 0.5>\"",
)                                                           # a plain one, and one with most of the language's functions


SECTIONS = ("memory", "stack", "console", "fault", "switch", "silence", "open_while_on",
            "new_while_on", "update_time", "overflow", "clock", "clock_play", "midi_start", "ext_clock", "ext_slower", "ext_faster", "ext_ramp", "ext_stall",
            "overload", "interrupt_cost", "preempt",
            "export", "export_stopped", "pads", "pads_midi", "notes", "fine_tune", "synths", "mute", "finished", "instrument_replaced", "track_mode_lowered", "synth_off",
            "shared", "held_before", "lit", "colours_live", "colours_song", "carried_nudge", "carried_arp",
            "carried_roll", "tempo_effect", "library_once", "port", "port_off", "port_reset", "port_failed", "screen",
            "screen_states", "screen_leave", "screen_failed", "screen_full", "projects", "cost16", "downbeat")

RELEASE_IMAGE = ("memory", "console", "fault")  # the rest are on the test image (MT_LIVE_TEST_HOOKS)
NO_PROJECT = RELEASE_IMAGE + ("stack",)           # the rest open --project


BUTTON = range(8)               # interfaceButton0-7, under the screen
SONG, PATTERN_KEY = 17, 22
FRAME_BYTES = 8172              # kFrameControlBytes: a control past it isn't drawn
ROW_GREEN, ROW_YELLOW, ROW_GREY90, ROW_RED, ROW_GREY57 = 0x30CB3F, 0xFEF749, 0x909090, 0xCD1818, 0x575757
STATE_COLOUR = {"playing": ROW_GREEN, "waiting": ROW_YELLOW, "muted": ROW_GREY90, "failed": ROW_RED, "empty": ROW_GREY57,
                "no track": ROW_GREY57}


def tap(q, button: int, blocks: int = 5) -> None:
    q.r.press(button)
    q.step(2)
    q.r.release(button)
    q.step(blocks)


def rows_of(frame) -> list[tuple]:
    """The 16 rows: (name, state, the state's colour, what it plays)"""
    out = []
    for i in range(16):
        x, y = 300 * (i // 8), 33 + 47 * (i % 8)
        inside = sorted(frame.find("", (x, y, x + 300, y + 47)), key=lambda t: (t[0] > x + 45, t[1]))
        texts = [t[3] for t in inside]
        out.append((texts[0], texts[1], inside[1][4], texts[2] if len(texts) > 2 else "") if len(texts) > 1 else (*texts, "", "", "", "")[:4])
    return out


def side_of(frame) -> list[str]:
    return [t[3] for t in sorted(frame.find("", (600, 30, 800, 425)), key=lambda t: (t[1], t[0]))]


def bar_of(frame) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for x, y, _, s, _ in sorted(frame.find("", (0, 425, 800, 480)), key=lambda t: t[1]):
        out.setdefault(x // 100, []).append(s)
    return out


class Screen:
    """LV1 opened, and what a user does to get at the Live screen; pictures of what CE's display code draws."""
    OUT = Path(__file__).resolve().parents[2] / "build" / "test_out" / "live_screens"

    def __init__(self, axf: Path, project: Path):
        from screen_rig import ScreenRig
        self.q = q = LiveRig(axf, lv1(project), rig=lambda a: ScreenRig(str(a)))
        self.r, m = q.r, q.m
        self.lost_at = m.addr("_ZN11displayList9overflowsE"), m.addr("_ZN11displayList15droppedCommandsE")
        self.lost = self.lost_now()

    def lost_now(self) -> tuple[int, int]:
        """Controls left out of a frame or thrown away, and commands dropped, since power-on"""
        return self.q.m.r32(self.lost_at[0]), self.q.m.r32(self.lost_at[1])

    def shot(self, name: str = ""):
        f = self.r.shoot(40)                                # 0.12 s: the rows are read ten times a second
        if name:
            f.save(self.OUT / f"{name}.png")
        return f

    def to_button(self):
        """The Pattern screen's page 4"""
        tap(self.q, SONG)
        tap(self.q, PATTERN_KEY)
        for _ in range(4):
            f = self.shot()
            if bar_of(f).get(6) == ["Live"]:
                return f
            tap(self.q, BUTTON[7])
        return f

    def open(self) -> None:
        self.to_button()
        tap(self.q, BUTTON[6])

    def editor(self) -> Computer:
        pc = Computer(self.q)
        pc.open()
        pc.ask("hello 3")
        return pc

    def evaluate(self, pc: Computer, *lines: str) -> None:
        for line in lines:
            got = pc.ask("eval", line)
            check(any(" ok " in ln for ln in answered(got, self.q.id)), f"{line} ({got[:1]})")

    def end(self) -> None:
        check(self.lost_now() == self.lost, "nothing left out, thrown away or dropped since power-on")
        check(not self.r.failures, f"no rig failures ({self.r.failures[:1]})")
        check(self.r.max_stack() <= STACK_CEILING, f"main stack {self.r.max_stack()} B <= {STACK_CEILING} B")


FAST, FAST_BAR = 800.0, 104     # CE's fastest tempo, and a bar's blocks at it


def mockup_labels(name: str) -> set[str]:
    svg = (Path(__file__).resolve().parents[2] / "docs" / "mods" / "img" / f"{name}.svg").read_text()
    return set(re.findall(r'<text class="lbl"[^>]*>([^<]*)<', svg))


def screen(axf: Path, project: Path) -> None:
    s = Screen(axf, project)
    q, m, r = s.q, s.q.m, s.r
    f = s.to_button()
    f.save(s.OUT / "live-button.png")
    check(bar_of(f).get(6) == ["Live"] and bar_of(f).get(7) == ["More"], f"the button Live left of More ({bar_of(f)})")
    saves = []
    save = next(y.addr for n, y in r.syms.items() if "saveWorkspacePatternNow" in n and y.is_func)
    r.watch(save, lambda mm: saves.append(mm.arg(1)))
    m.uc.ctl_flush_tb()
    tap(q, BUTTON[6])
    check(len(saves) == 1, f"the pattern is saved before the screen is left ({saves})")
    f = s.shot("live-off")
    check(f.find("Live mode", (0, 0, 300, 28)) != [], f"it opens the screen ({f.strings()[:6]})")
    check(not f.find("", (280, 0, 800, 28)), "with nothing else in the title bar")
    rows = rows_of(f)
    check([x[0] for x in rows] == [f"d{i}" for i in range(1, 17)], f"16 rows ({rows})")
    check({x[1:] for x in rows} == {("empty", ROW_GREY57, "")}, "all empty")
    check(side_of(f)[:2] == ["No editor", "Tempo"] and re.fullmatch(r"\d+\.\d BPM", side_of(f)[2]) is not None
          and side_of(f)[3:] == ["Memory", "--", "Load", "--"], f"no editor, the tempo, no figures ({side_of(f)})")
    check(bar_of(f) == {0: ["Live", "Off"], 7: ["Back"]}, f"Live Off, Back ({bar_of(f)})")
    check(f.pixel(770, 109) == 0xFFFFFF and f.pixel(780, 119) == 0xFFFFFF, "the square: stopped")

    # an editor, and Live on from the screen
    pc = s.editor()
    tap(q, BUTTON[0])
    f = s.shot()
    check(q.state() == 1 and bar_of(f)[0] == ["Live", "On"], f"the button turns Live on ({bar_of(f)})")
    check(side_of(f)[0] == "Editor connected", f"the editor shows ({side_of(f)})")
    check(not q.transport_now()[0], "the transport isn't touched")
    s.end()


HEAP = ("malloc", "_malloc_r", "realloc", "_realloc_r", "calloc", "_calloc_r", "_Znwj", "_Znaj")


def screen_calls(axf: Path) -> set[str]:
    """Every function that the Live screen's own code (mods::live::screen) calls or jumps to, by name."""
    nm = subprocess.run([str(TOOLCHAIN / "arm-none-eabi-nm"), "-S", str(axf)], capture_output=True, text=True, check=True).stdout
    called = set()
    for ln in nm.splitlines():
        parts = ln.split()
        if len(parts) != 4 or not parts[3].startswith("_ZN4mods4live6screen") or parts[2].lower() != "t":
            continue
        start, size = int(parts[0], 16), int(parts[1], 16)
        dump = subprocess.run([str(TOOLCHAIN / "arm-none-eabi-objdump"), "-d", f"--start-address={start & ~1}",
                               f"--stop-address={(start & ~1) + size}", str(axf)], capture_output=True, text=True).stdout
        called |= set(re.findall(r"\tb(?:l|\.w|)\s+[0-9a-f]+ <([^>+]+)", dump))
    return called


def screen_states(axf: Path, project: Path) -> None:
    calls = screen_calls(axf)
    bad = sorted(c for c in calls if c in HEAP or "getSynthName" in c or "basic_string" in c)
    check(calls and not bad, f"the screen's code calls nothing that takes the heap, nor Synth::getSynthName ({bad})")
    s = Screen(axf, project)
    q, r = s.q, s.r
    pc = s.editor()
    s.open()
    tap(q, BUTTON[0])
    names = re.findall(r'name="([^"]*)"', "\n".join(pc.ask("list instruments", passes=20)))
    check(len(names) >= 4, f"LV1's instruments ({names})")
    q.set_bpm(FAST)
    q.play_from(0)
    late = 'd5 $ n "<0 0 0 0 0 c\'mni7>" # s "%s"' % names[3]     # its sixth cycle fails, while it plays
    s.evaluate(pc, *(f'd{i} $ s "{names[i - 1]}*2"' for i in (1, 2, 3, 4)), late)
    q.stop()
    f = s.shot()
    check([x[1] for x in rows_of(f)[:5]] == ["waiting"] * 5, f"stopped, the patterns wait ({rows_of(f)[:5]})")
    tap(q, PLAY)
    check(q.transport_now()[0] == 1, "the Play button plays")
    q.step(FAST_BAR * 2)
    pc.ask("mute 4 on")
    q.step(FAST_BAR)
    s.evaluate(pc, 'd9 $ s "syn1*2"', 'd10 $ s "syn2*2"')
    q.step(FAST_BAR * 5 // 2)
    # one that waits for the bar line
    for _ in range(400):
        pc.step(1)
        if q.starts and q.starts[-1].block == q.block - 1 and q.starts[-1].slot == 1 and q.block - bar_block(q) < 40:
            break
    got = pc.ask("eval", f'd6 $ s "{names[0]}"')
    f = s.shot("live-on")
    rows = rows_of(f)
    print("   ", rows)
    inst = [sample_name(q, i) for i in range(4)]
    check([x[1] for x in rows] == ["playing"] * 3 + ["muted", "failed", "waiting"] + ["empty"] * 2 + ["playing"] * 2 + ["empty"] * 6,
          "playing, muted, failed, waiting and empty")
    check(all(x[2] == STATE_COLOUR[x[1]] for x in rows), "each in its colour")
    check([x[3] for x in rows[:4]] == [f"{i + 1}. {n}" for i, n in enumerate(inst)], f"the instruments they played ({inst})")
    check(rows[4][3] == f"4. {inst[3]}" and rows[5][3] == "", "the failed one's too, and none for the one that waits")
    check(all(re.fullmatch(rf"Synth {i} \(\w+\)", rows[8 + i - 1][3]) for i in (1, 2)), f"the synths, as the title bar names them ({rows[8:10]})")
    check(side_of(f)[2] == "800.0 BPM" and re.fullmatch(r"\d+%", side_of(f)[4]) is not None and side_of(f)[4] != "0%"
          and re.fullmatch(r"\d+%", side_of(f)[6]) is not None, f"the tempo and the figures ({side_of(f)})")
    check(f.pixel(769, 114) == 0xFFFFFF and f.pixel(781, 107) != 0xFFFFFF, "the triangle: playing")
    check(mockup_labels("live-on") <= set(f.strings()) and mockup_labels("live-off") - {"No editor"} <= set(f.strings()),
          f"every label of the mockups is there ({mockup_labels('live-on') - set(f.strings())})")
    s.end()


def screen_leave(axf: Path, project: Path) -> None:
    s = Screen(axf, project)
    q, m, r = s.q, s.q.m, s.r
    pc = s.editor()
    s.open()
    tap(q, BUTTON[0])
    q.set_bpm(FAST)
    s.evaluate(pc, *(f'd{i} $ s "syn{i}*2"' for i in (1, 2, 3)))
    tap(q, PLAY)
    q.step(FAST_BAR * 2)
    f = s.shot()
    rows = rows_of(f)
    check([x[1] for x in rows[:4]] == ["playing"] * 3 + ["empty"], f"three patterns ({rows[:4]})")
    # another screen, and back: Live plays on, and the same is drawn
    tap(q, SONG)
    at = len(q.starts)
    q.step(FAST_BAR * 2)
    check(q.state() == 1 and len(q.starts) > at + 8, f"on the Song screen the patterns play on ({len(q.starts) - at} notes)")
    s.open()
    again = s.shot()
    check(rows_of(again) == rows and side_of(again)[:3] == side_of(f)[:3] and bar_of(again) == bar_of(f),
          f"back on it, the same is drawn ({rows_of(again)[:4]})")

    # the button twice, Stop, and Back
    tap(q, BUTTON[0])
    f = s.shot()
    check(q.state() == 0 and bar_of(f)[0] == ["Live", "Off"] and {x[1] for x in rows_of(f)} == {"empty"}, "the button: Live off, nothing left")
    tap(q, BUTTON[0])
    f = s.shot()
    check(q.state() == 1 and bar_of(f)[0] == ["Live", "On"] and {x[1:] for x in rows_of(f)} == {("empty", ROW_GREY57, "")}, "again: on, and empty")
    tap(q, PLAY)
    check(not q.transport_now()[0], "the Play button stops")
    tap(q, BUTTON[7])
    f = s.shot()
    check(f.find("Pattern", (0, 0, 300, 28)) != [] and q.state() == 1, "Back: the Pattern screen, Live still on")
    s.open()

    # the switch goes Off while the screen is open: there is no such screen then
    q.switch(False)
    q.step(4)
    f = s.shot()
    check(q.state() == 0 and f.find("Pattern", (0, 0, 300, 28)) != [], "the switch Off: back on the Pattern screen")
    s.end()


def screen_failed(axf: Path, project: Path) -> None:
    s = Screen(axf, project)
    q, m, r = s.q, s.q.m, s.r
    s.open()
    tap(q, BUTTON[0])
    check(q.state() == 1, "Live on")
    m.write(m.addr("_ZN4mods4live14testDeepUpdateE"), bytes((34,)))
    q.step(2)
    f = s.shot()
    check(q.state() == FAILED and bar_of(f)[0] == ["Live", "Off"] and {x[1] for x in rows_of(f)} == {"empty"},
          "Live mode stopped by itself: the screen says Off, and nothing is left")
    tap(q, BUTTON[0])
    f = s.shot("live-failed")
    check(q.state() == FAILED and f.find("Live mode has stopped:") != [] and f.find("switch the Tracker off and on") != [],
          f"the button says why it can't turn it on ({f.strings()[-4:]})")
    s.end()


def screen_full(axf: Path, project: Path) -> None:
    s = Screen(axf, project)
    q, m, r = s.q, s.q.m, s.r
    pc = s.editor()
    s.open()
    tap(q, BUTTON[0])
    # 16 rows in use, with the widest names there can be
    long_names = [b"W" * 31, b"The longest name an instrument h", b"mmmmmmmmmmmmmmmmmmmmmmmmmmmmmmm", b"a jungle string orig 2 lower -12"]
    for i, n in enumerate(long_names):
        m.write(sample_name_at(q, i), n[:32].ljust(32, b"\0"))
    q.step(4)
    names = re.findall(r'name="([^"]*)"', "\n".join(pc.ask("list instruments", passes=20)))
    for i in range(1, 17):
        pc.ask("eval", f'd{i} $ s "{names[(i - 1) % 4] if i < 9 else "syn1"}*2"')
    q.set_bpm(FAST)
    tap(q, PLAY)
    q.step(FAST_BAR * 3)
    f = s.shot("live-full")
    rows = rows_of(f)
    frame = 4 * len(r.frames[-1])
    print(f"    16 rows with long names: {frame} bytes of {FRAME_BYTES} for the frame")
    check([x[1] for x in rows] == ["playing"] * 16 and all(x[3] for x in rows), f"16 rows play ({rows})")
    check(all(x[3].startswith(f"{i % 4 + 1}. ") for i, x in enumerate(rows[:8])), "with their instruments")
    fonts = r.fonts()
    ends = [x + sum(fonts[h]["widths"][ord(c)] for c in s) for x, y, h, s, _ in f.find("", (45, 30, 300, 425))]
    check(max(ends) <= 288, f"a long name ends inside its row ({max(ends)} px, the row's line at 288)")
    check(frame < FRAME_BYTES, "the frame's limit")

    # a project of 8 tracks
    m.write(m.addr("mtProject") + MUTE_AT["tracks"], b"\x01")
    m.call(m.addr("_Z21applyProjectMaxTracksv"), max_insns=100_000_000)
    f = s.shot("live-8-tracks")
    print("   ", rows_of(f)[7:10])
    check([x[1:] for x in rows_of(f)[8:]] == [("no track", ROW_GREY57, "")] * 8, "rows without a track say so")
    s.end()


def bar_block(q) -> int:
    """The block the last bar began in: pattern 1's first note of it."""
    ones = [s.block for s in q.starts if s.slot == 1]
    return ones[-1] if ones else 0


def sample_name_at(q, i: int) -> int:
    return q.m.addr("mtProject") + gdb_int_once(q, "(int)&((strMtProject*)0)->instrument[0].sample.file_name") + i * INSTRUMENT_BYTES


def sample_name(q, i: int) -> str:
    return q.m.cstr(sample_name_at(q, i))


def gdb_int_once(q, expression: str) -> int:
    known = gdb_int_once.__dict__
    if expression not in known:
        known[expression] = gdb_int(q, expression)
    return known[expression]


def main() -> int:
    ap = argparse.ArgumentParser(description="Live mode on the boot rig (see this file's top)")
    ap.add_argument("axf", type=Path)
    ap.add_argument("livetest", type=Path, nargs="?")
    ap.add_argument("--ref", type=Path)
    ap.add_argument("--project", type=Path)
    ap.add_argument("--only", help="section[,section] of: " + ", ".join(SECTIONS))
    ap.add_argument("--list", action="store_true", help="the sections, one a line, with what each needs")
    if "--list" in sys.argv[1:]:
        for name in SECTIONS:
            print(name, "release" if name in RELEASE_IMAGE else "test" if name in NO_PROJECT else "project")
        return 0
    args = ap.parse_args()
    only = args.only.split(",") if args.only is not None else list(SECTIONS)
    unknown = [s for s in only if s not in SECTIONS]
    if unknown:
        ap.error(f"no such section: {', '.join(map(repr, unknown))} (there are: {', '.join(SECTIONS)})")

    for name in SECTIONS:
        if name not in only:
            continue
        began = time.time()
        print(f"-- {name}", flush=True)
        if name == "console":
            console(args.axf, args.ref)
        elif name in RELEASE_IMAGE:
            globals()[name](args.axf)
        elif args.livetest is None:
            check(False, f"{name}: needs the test image (MT_LIVE_TEST_HOOKS: make livetest)")
        elif name == "stack":
            stack(args.livetest)
        elif args.project is None:
            check(False, f"{name}: needs --project")
        else:
            globals()[name](args.livetest, args.project)
        print(f"-- {name}: {time.time() - began:.0f} s", flush=True)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
