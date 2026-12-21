# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode, on the boot rig (the unit's own power-on start, junk RAM, SDRAM locked until main sets it up).

Sections, each on its own boots (--only runs some; without it, all; each prints PASS/FAIL lines):

memory (Task 5): the engine's memory is one raw block in SDRAM, taken from sample memory.
  - mods::live::memory::block is in SDRAM, in the .noinit region (EXTERNAL_RAM), not in a data or bss
    section, and nothing before main touches SDRAM (the boot rig's power-on mode stops a run that does).
  - sizeof(Parts) + the 4 KB guard + the 32 KB stack fit in the block, and the block is at most 2 MB.
  - The engine's own buffers (arena, control pool, parameter stack, checker, function table) are in SDRAM's
    .noinit too.
  - SAMPLE_MEMORY_SIZE is the baseline's minus the block and those buffers (rounded up to 64 KB), at most
    2 MB. The baseline is the mods build's formula without Live mode, ((60 * 1024 - 64 - 96 - 32 - 1024) *
    1024) - 6 MiB, which is what the build without MT_HAS_LIVE has (core/source/mtStructs.h).
  - Live mode Off in Mods/mods.cfg: after boot and 300 blocks not one byte of the block was written, and
    its switch (what mods::liveOn() reads, an inline read) is Off. With it On, it reads On, and only the
    start-up check (selftest, below) writes the block.

stack (Task 6, the test image only: MT_LIVE_TEST_HOOKS): Live mode's own 32 KB stack on the PSP.
  - mods::live::testDeepCall(depth) recurses depth times with 1 KB frames through callOnStack: 20 is ok
    and its high-water mark is 20 to 32 KB; 34 runs into the guard and returns overflow (caught, not
    hung); after that a call returns stopped without running.
  - The main stack's high-water mark is the boot's: the calls don't use the MSP beyond a few words.
  - With the audio interrupt fired inside the call (the boot rig's preempt, modelling the CPU: its frame
    on the PSP, the handler on the MSP), the handler runs on the main stack and the call finishes ok.

selftest (Task 6): with Live mode On at power-on, the first main-loop pass runs the engine's start-up
  check: Parts made in the block, both tl::kSelfTestPatterns evaluated and played 4 cycles on the PSP.
  The report (magic "LIVE", ok, no overflow, notes queued, high-water mark under 32 KB) is read from
  Parts, and the main stack's high-water mark stays under the boot rig's ceiling. Then Off at power-on
  and switched On after boot: the next pass runs the check, counted in instructions (Runtime::eval,
  Runtime::update, Runtime::tick), the figures LIVE_PLAN.md's Cost gives.

console (Task 7): the dev console's serial port is in release builds (still turned on only by /.develop), its
  output ring is in SDRAM, and Live mode's start-up check writes one log line to it.
  - DevConsole_RxBytes is in the mods image and not in the MT_NO_MODS reference image (plain CE).
  - txBuffer is in the .noinit SDRAM region (EXTERNAL_RAM), not DTCM; DTCM keeps tools/mem_budget.py's floor.
  - With Live mode On at power-on the console's text starts "live: selftest ok parts=<bytes> stack=<n> events=<n>
    sdram=<MT_LIVE_SDRAM_KIB>K", the figures the report holds, whole line, nothing else of Live mode's.
  - With Live mode Off the console holds no Live text.
  - Test image: a stack overflow before the check gives "live: selftest FAILED stack overflow"; a pattern the
    engine rejects gives "FAILED pattern 1: <the engine's text>" cut to one line; the report holds the same reason.
  - The check's block count for the fake clock is clamped (0 for a cps that is 0, negative or NaN; at most 4,096).

fault (Task 7 fix): a fault in the mods image with the serial port off (no /.develop) is a plain spin, as
  before the console was in release builds: forced MemManage, BusFault, UsageFault and HardFault (not a
  semihosting breakpoint) never reach USB_PollFromFault. With the port on they do.

The sections of Task 16 (Live on and off) open the project given with --project, on the livetest image, whose
testReceive and testSend hooks stand for the serial port. The rig calls tl::Runtime::tick itself, as the audio
interrupt will from Task 17 on: until then the engine's notes reach the host (mods::live::Host::counts), not the ear.

switch: setLive(true) and (false) from the main loop: the state, gSilenceSong, `@! live on=` events, hello with Live
  off, err code=off; the transport (isPlay, getSeqTimer) and the project's bytes and files untouched; Live off after a
  power-on; the switch turned Off in Config while Live is on turns Live off; refused with the switch Off and during a
  project open and an export; the synths and instruments as the project has them; a change of a synth's voices or an
  instrument's name reaches the engine; setcps sets the project's tempo.
silence: the song's open notes stop as Live goes on, no step of the song starts one while it is on (the transport
  runs on), and they do again after it goes off. An export (render mode) plays the song all the same.
open_while_on, new_while_on: File > Open, and New Project, with Live on and a pattern playing: Live is off and its notes stopped
  before the first byte of mtProject changes, no live note starts after, and the project in RAM and in the Workspace is
  the same as when it is opened without Live.
update_budget: 16 dense patterns, a clock that runs with the instructions: update()'s longest pass.
overflow: a stack overflow inside update(): State::failed, every note stopped, the song heard again, one log line,
  no hang, and Live can't be turned on again.

    python tools/emu/test_live.py <mods.axf> [livetest.axf] [--ref reference.axf] [--project folder] [--only section[,section]]
"""
from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys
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
from test_templates import InstrumentLists  # noqa: E402

TOOLCHAIN = Path(__file__).resolve().parents[2] / "toolchain" / "gcc-arm-none-eabi-10.3-2021.10" / "bin"
LIVE = 21                       # mods::Mod::live
MOD_COUNT = 22                  # Mod::kCount
SDRAM = (0x80000000, 0x84000000)
PSYN_RAM_POOL_SIZE = 6 * 1024 * 1024
GUARD, STACK = 4096, 32 * 1024
MAGIC = 0x4C495645                # "LIVE"
REPORT = "<IBBxxIIIII56s"         # SelfTestReport (liveMemory.h)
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
    return ((60 * 1024 - 64 - 96 - 32 - 1024) * 1024) - PSYN_RAM_POOL_SIZE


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

    parts, block, sample = struct.unpack("<3I", m.read(m.addr("_ZN4mods4live6memory6kSizesE"), 12))
    kib = block // 1024
    print(f"sizeof(Parts) {parts} B, block {block} B = {kib} KiB, needs {parts + GUARD + STACK} B")
    check(block == sym.size, f"the block's symbol size is its length ({sym.size})")
    check(parts + GUARD + STACK <= block, "guard + stack + Parts fit in the block")
    check(block <= 2 * 1024 * 1024, f"the block is at most 2 MB ({block})")
    check(block % (64 * 1024) == 0, "the block is a whole number of 64 KB")
    check(parts + GUARD + STACK + 64 * 1024 > block, "the block is no more than 64 KB over what it needs")

    # the engine's own buffers (core/makefile's TC_ENGINE_ARENA_ATTR, TC_CHECKER_ATTR, TC_FNINFO_ATTR): SDRAM's .noinit
    engine = [y for n, y in m.elf.symbols.items()
              if (n.startswith("_ZN2tc") or n.startswith("_ZZN2tc")) and y.size and SDRAM[0] <= y.addr < SDRAM[1]]
    buffers = sum(y.size for y in engine)
    rounded = -(-buffers // (64 * 1024)) * 64 * 1024
    print(f"engine buffers in SDRAM: {buffers} B ({', '.join(sorted(y.name for y in engine))}), {rounded // 1024} KiB")
    check(len(engine) == 5, f"the arena, control pool, parameter stack, checker and function table are in SDRAM "
          f"({len(engine)})")
    for y in engine:
        sec = next((n for n, (a, z) in m.elf.sections.items() if a <= y.addr < a + z), "")
        check(sec.startswith(".noinit") and "RAM4" in sec, f"{y.name} is in the .noinit SDRAM region ({sec!r})")
    dtcm = [n for n, y in m.elf.symbols.items() if n in ("_ZN2tcL9gArenaRawE", "_ZN2tcL8gCtlPoolE") and y.addr < SDRAM[0]]
    check(not dtcm, f"none of them in DTCM ({dtcm})")
    taken = baseline_sample_memory_size() - sample
    check(taken == block + rounded, f"SAMPLE_MEMORY_SIZE is the baseline's {baseline_sample_memory_size()} minus the "
          f"block and the engine's buffers rounded up to 64 KB ({sample}: {taken // 1024} KiB taken)")
    check(taken <= 2 * 1024 * 1024, f"Live mode takes at most 2 MB of sample memory ({taken})")

    live = m.r8(m.addr("_ZN4mods8defaultsE") + LIVE)
    check(live == 0, "Live mode Off in mods.cfg: its switch reads Off")
    check(not writes, f"switch Off: not one byte of the block was written in boot and {BLOCKS} blocks "
          f"({len(writes)} writes, first {writes[:1] and hex(writes[0])})")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    r, writes, sym = boot(axf, live_on=True, blocks=3)
    check(r.m.r8(r.m.addr("_ZN4mods8defaultsE") + LIVE) == 1, "Live mode On in mods.cfg: its switch reads On (mods::liveOn())")
    check(not r.failures, f"no rig failures with it On ({r.failures[:1]})")


def report(m) -> dict:
    """SelfTestReport, in Parts after the guard and the stack (kSizes gives its place)."""
    sizes = struct.unpack("<4I", m.read(m.addr("_ZN4mods4live6memory6kSizesE"), 16))
    at = m.addr("_ZN4mods4live6memory5blockE") + GUARD + STACK + sizes[3]
    names = ("magic", "ok", "stackOverflow", "partsBytes", "stackHighWater", "queryEvents", "evalUs", "updateUs",
             "reason")
    rep = dict(zip(names, struct.unpack(REPORT, m.read(at, struct.calcsize(REPORT)))))
    rep["reason"] = rep["reason"].split(b"\0")[0].decode("ascii", "replace")
    return rep


def pattern_stacks(m) -> list[int]:
    return list(struct.unpack("<2I", m.read(m.addr("_ZN4mods4live13selfTestStackE"), 8)))


def selftest(axf: Path) -> None:
    # -- selftest: On at power-on -------------------------------------------------------------
    r, writes, sym = boot(axf, live_on=True, blocks=3)
    m = r.m
    rep = report(m)
    print("report (On at power-on):", rep, "per pattern stack", pattern_stacks(m))
    check(rep["magic"] == MAGIC, f"the start-up check ran in the first passes: magic {rep['magic']:#x}")
    check(rep["ok"] == 1 and rep["stackOverflow"] == 0, "both start-up patterns evaluated and played, no overflow")
    check(rep["queryEvents"] > 0, f"the patterns queued notes ({rep['queryEvents']})")
    check(0 < rep["stackHighWater"] < STACK, f"its stack's high-water mark is under 32 KB ({rep['stackHighWater']})")
    check(rep["partsBytes"] == struct.unpack("<I", m.read(m.addr("_ZN4mods4live6memory6kSizesE"), 4))[0],
          "the report's partsBytes is sizeof(Parts)")
    check(any(w >= 0 for w in writes), f"switch On: the check wrote the block ({len(writes)} writes)")
    check(r.max_stack() <= STACK_CEILING, f"main stack {r.max_stack()} B <= the boot rig's ceiling {STACK_CEILING} B")

    # -- selftest: Off at power-on, switched On after boot, counted in instructions ---------------
    r, writes, sym = boot(axf, live_on=False, blocks=3)
    m = r.m
    check(not writes, "Off: three passes after boot wrote nothing in the block")
    counts = count_engine(r)
    m.write(m.addr("_ZN4mods8defaultsE") + LIVE, b"\x01")       # the switch turned On in Config
    r.loop()
    rep = report(m)
    print("report (switched On after boot):", rep, "per pattern stack", pattern_stacks(m))
    check(rep["magic"] == MAGIC and rep["ok"] == 1, "switched On after boot: the next pass ran the check, ok")
    check(counts["tick"]["calls"] > 0, f"played with the Tracker's transport ({counts['tick']['calls']} blocks)")
    for name, c in counts.items():
        print(f"instructions {name}: calls {c['calls']}, max {c['max']:,}, each {c['each'][:4]}")
    check(len(counts["eval"]["each"]) == 2, f"Runtime::eval ran once for each pattern ({counts['eval']['each']})")
    check(r.max_stack() <= STACK_CEILING, f"main stack {r.max_stack()} B <= {STACK_CEILING} B")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")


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


def count_engine(r) -> dict:
    """Instructions inside each call of Runtime::eval, update and tick (and everything they call), from
    here on: a code hook at each entry notes its return address, a block hook counts until it comes back."""
    funcs = {"eval": "_ZN2tl7Runtime4evalEPKci", "update": "_ZN2tl7Runtime6updateEPFmvEm",
             "tick": "_ZN2tl7Runtime4tickERKN2tc9TransportE"}
    m = r.m
    counts = {k: {"calls": 0, "max": 0, "each": []} for k in funcs}
    state = {"name": None, "ret": 0, "n": 0}
    cache: dict = {}

    def enter(uc, address, size, name):
        if state["name"] is None:
            state.update(name=name, ret=uc.reg_read(UC_ARM_REG_LR) & ~1, n=0)

    def block(uc, address, size, user):
        if state["name"] is None:
            return
        if address == state["ret"]:
            c = counts[state["name"]]
            c["calls"] += 1
            c["max"] = max(c["max"], state["n"])
            c["each"].append(state["n"])
            state["name"] = None
            return
        state["n"] += thumb_count(m, address, size, cache)

    for name, sym in funcs.items():
        a = m.addr(sym) & ~1
        m.uc.hook_add(UC_HOOK_CODE, enter, name, begin=a, end=a)
    hook_open_blocks(r, block)
    return counts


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


HDR = "live: selftest "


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


def console(axf: Path, livetest: Path | None, ref: Path | None) -> None:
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

    # -- console: the start-up line -----------------------------------------------------------------
    r, _w, _s = boot(axf, live_on=True, blocks=3)
    rep = report(r.m)
    text = console_text(r.m)
    print("console (On at power-on):", repr(text))
    lines = live_lines(text)
    check(len(lines) == 1 and text.endswith("\n"), f"one whole Live line ({len(lines)})")
    want = (f"{HDR}ok parts={rep['partsBytes']} stack={rep['stackHighWater']} events={rep['queryEvents']} "
            f"sdram=1280K")
    check(bool(lines) and lines[0] == want, f"the line is the report's figures: {lines[:1]} == {want!r}")
    check(rep["reason"] == "", f"the report has no reason ({rep['reason']!r})")
    r, _w, _s = boot(axf, live_on=False, blocks=3)
    check(not live_lines(console_text(r.m)), "Live mode Off: no Live text on the console")
    r.m.write(r.m.addr("_ZN4mods8defaultsE") + LIVE, b"\x01")
    r.loop()
    check(len(live_lines(console_text(r.m))) == 1, "switched On after boot: the check writes its line then")
    r.loop()
    r.loop()
    check(len(live_lines(console_text(r.m))) == 1, "and only once")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    if livetest is None:
        print("SKIP console failure paths: no test image (MT_LIVE_TEST_HOOKS) given")
        return
    # -- console: the failure lines (test image) -----------------------------------------------------
    r, _w, _s = boot(livetest, live_on=False, blocks=3)
    m = r.m
    res = STACK_RESULT.get(m.call(m.addr("_ZN4mods4live12testDeepCallEm"), 34, max_insns=20_000_000) & 0xFF, "?")
    check(res == "overflow", f"the stack overflowed first ({res})")
    m.write(m.addr("_ZN4mods8defaultsE") + LIVE, b"\x01")
    r.loop()
    lines = live_lines(console_text(m))
    print("console (after an overflow):", lines)
    check(lines == [HDR + "FAILED stack overflow"], f"overflow: {lines}")
    rep = report(m)
    check(rep["ok"] == 0 and rep["stackOverflow"] == 1 and rep["reason"] == "stack overflow", f"its report: {rep}")

    r, _w, _s = boot(livetest, live_on=False, blocks=3)
    m = r.m
    m.write(m.addr("_ZN4mods4live14testBadPatternE"), b"\x01")
    m.write(m.addr("_ZN4mods8defaultsE") + LIVE, b"\x01")
    r.loop()
    lines = live_lines(console_text(m))
    print("console (a pattern the engine rejects):", lines)
    ok = len(lines) == 1 and lines[0].startswith(HDR + "FAILED pattern 1: ") and len(lines[0]) > len(HDR + "FAILED pattern 1: ")
    check(ok, f"rejected pattern: {lines}")
    check(bool(lines) and len(lines[0]) <= 100 and "\n" not in lines[0], "the line fits on one line")
    rep = report(m)
    check(rep["ok"] == 0 and rep["stackOverflow"] == 0 and rep["reason"].startswith("pattern 1: "), f"its report: {rep}")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    # -- the fake clock's block count ---------------------------------------------------------------
    r, _w, _s = boot(livetest, live_on=False, blocks=3)
    m = r.m
    fn = m.addr("_ZN4mods4live10testBlocksEf")

    def blocks(x: float) -> int:
        m.uc.reg_write(UC_ARM_REG_S0, struct.unpack("<I", struct.pack("<f", x))[0])
        return m.call(fn) & 0xFFFFFFFF

    check(blocks(0.0) == 0 and blocks(-1.0) == 0 and blocks(float("nan")) == 0, "cps 0, negative or NaN: no blocks")
    check(blocks(1e-30) == 4096 and blocks(1e-6) == 4096, f"cps near 0 is clamped to 4,096 ({blocks(1e-30)})")
    check(abs(blocks(0.5625) - 4 / 0.5625 * 44100 / 128) <= 2, f"a normal cps is unchanged ({blocks(0.5625)})")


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

    def __init__(self, axf: Path, project: Path, live_on: bool = True):
        self.r = r = BootRig(axf)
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
        sizes = struct.unpack("<7I", m.read(m.addr("_ZN4mods4live6memory6kSizesE"), 28))
        self.parts = m.addr("_ZN4mods4live6memory5blockE") + GUARD + STACK
        self.counts_at = self.parts + sizes[6]
        self.buffer = m.alloc(4096, 4)
        self.id = 0
        self.text = b""
        self.starts = []                # the engine's notes as the host gets them (Start)
        self.stops = []                 # (block, synth, target, id)
        self.ticks = []                 # (block, playing, ticks, bpm) of each Runtime::tick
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
        self.ticks.append((self.block, *struct.unpack("<B3xif", mm.read(mm.arg(1), 12))))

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

    def silent(self) -> bool:
        return self.m.r8(self.m.addr("_ZN4mods4live12gSilenceSongE")) != 0

    def transport_now(self) -> tuple[int, int]:
        seq = self.m.addr("sequencer")
        return (self.m.call(self.m.addr("_ZN9Sequencer6isPlayEv"), seq) & 0xFF,
                self.m.call(self.m.addr("_ZN9Sequencer11getSeqTimerEv"), seq))

    def counts(self) -> dict:
        return dict(zip(("starts", "stops", "drops", "allOffs"), struct.unpack("<4I", self.m.read(self.counts_at, 16))))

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
    check(q.state() == OFF and not q.silent(), "after a power-on with the switch On: Live is off, the song isn't silent")
    hello = q.ask("hello 2")
    print("hello:", hello)
    check(" live=off" in hello and " voicetotal=32" in hello and " synths=12" in hello,
          "hello is answered with Live off")
    check("code=off" in q.ask("eval", "d1 $ s \"bd\""), "eval with Live off: err code=off")

    q.play()
    q.step(40)
    before, files = q.project(), q.files()
    where = q.transport_now()
    check(where[0] == 1, "the song plays")
    q.received()
    check(q.set_live(True) and q.state() == ON and q.silent(), "setLive(true): on, the song silent")
    check(q.transport_now() == where, f"the transport untouched ({where} -> {q.transport_now()})")
    check("@! live on=1" in q.received(), "the event live on=1")
    check(" live=on" in q.ask("hello 2"), "hello says live=on")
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
    check(q.set_live(False) and q.state() == OFF and not q.silent(), "setLive(false): off, the song heard again")
    check(q.transport_now() == running, "the transport untouched")
    check(q.counts()["allOffs"] == offs + 1, "every live note was stopped")
    check("@! live on=0" in q.received(), "the event live on=0")
    check("state=stopped" in q.ask("hello 2") or "code=off" in q.ask("status"), "status with Live off: err code=off")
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
    check(any(ln.startswith("@! tracks tracks=") and ln.endswith("voicetotal=32") for ln in events), "the event tracks")
    check(events.count("@! library") == 1, f"the event library: the editor asks for the names again ({events})")
    check("punky_drum" in q.ask("list instruments"), "and the list has it")
    m.write(at + named, b"Funky")
    q.step(2)

    reply = q.ask("eval", "setcps 1")
    tempo = m.call(m.addr("_ZN9Sequencer15getCurrentTempoEv"), m.addr("sequencer"))
    tempo = struct.unpack("<f", struct.pack("<I", m.uc.reg_read(UC_ARM_REG_S0)))[0]
    check(" cps=1" in reply and tempo == 240.0, f"setcps 1 sets the project's tempo to 240 BPM ({reply}, {tempo})")
    reply = q.ask("eval", "setcps 9")
    print("setcps 9:", reply)
    check(" ok" not in reply or "cps=3.3333" in reply, "a tempo over 800 BPM is held to it or refused")

    # refusals
    check(q.set_live(False), "off")
    render = m.addr("_ZN9Sequencer15detachFromTimerEv"), m.addr("_ZN9Sequencer13attachToTimerEv")
    m.call(render[0], m.addr("sequencer"))
    check(not q.set_live(True) and q.state() == OFF and not q.silent(), "refused during an export")
    m.call(render[1], m.addr("sequencer"))
    check(q.set_live(True), "on once it is over")
    cfg = bytes(q.r.sd.files["Mods/mods.cfg"])
    q.switch(False)
    check(q.state() == OFF and not q.silent(), "the switch turned Off in Config while on: Live is off")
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
    q = LiveRig(axf, project)
    m = q.m
    stop_all = m.addr("_ZN9Sequencer16stopAllOpenNotesEv")
    q.play()
    for _ in range(3000):                                   # to a block that leaves one of the song's notes open
        q.step()
        if q.notes and q.notes[-1][0] == "on":
            break
    check(any(k == "on" for k, _ in q.notes), f"the song plays notes ({len(q.notes)})")
    q.notes.clear()
    check(q.set_live(True), "Live on")
    offs = [t for k, t in q.notes if k == "off"]
    check(len(offs) > 0, f"the song's open notes stopped at once (tracks {offs})")
    q.notes.clear()
    m.call(stop_all, m.addr("sequencer"), max_insns=20_000_000)
    check(not q.notes, "none is left open")
    q.step(600)
    check(not [n for n in q.notes if n[0] == "on"], f"600 blocks with Live on: no note of the song ({q.notes[:4]})")
    check(q.transport_now()[0] == 1, "the song's transport still plays")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")

    # an export while Live is on (CE's render mode: the sequencer ticked from the main loop) plays the song
    q.notes.clear()
    seq = m.addr("sequencer")
    m.call(m.addr("_ZN9Sequencer13attachToTimerEv"), seq)
    m.call(m.addr("_ZN9Sequencer15detachFromTimerEv"), seq)
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"an export's song isn't silent ({len(q.notes)} notes)")
    m.call(m.addr("_ZN9Sequencer13attachToTimerEv"), seq)

    check(q.set_live(False), "Live off")
    q.notes.clear()
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"after Live off the song plays again ({len(q.notes)} notes)")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def open_while_on(axf: Path, project: Path) -> None:
    replaced_while_on(axf, project, new=False)


def new_while_on(axf: Path, project: Path) -> None:
    replaced_while_on(axf, project, new=True)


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
            check(q.state() == OFF and not q.silent(), "Live is off as soon as it starts")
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
            check(q.state() == OFF and not q.silent(), "after it: off")
            check(q.set_live(True), "and it can be turned on again")
            q.set_live(False)
        check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
        return q.project(), q.files()

    what = "New Project" if new else "File > Open"
    plain, live = run(False), run(True)
    diff = [i for i in range(len(plain[0])) if plain[0][i] != live[0][i]]
    check(not diff, f"{what}: the project in RAM is the one opened without Live ({len(diff)} bytes differ, {diff[:6]})")
    names = sorted(k for k in set(plain[1]) | set(live[1]) if plain[1].get(k) != live[1].get(k))
    check(not names, f"{what}: so are the card's files ({names[:4]})")


def update_budget(axf: Path, project: Path) -> None:
    q = LiveRig(axf, project)
    m = q.m
    cache: dict = {}
    n = [0]
    # a clock that runs with the instructions, one a cycle at 528 MHz: update()'s budget works as on the unit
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
    q.ask("hello 2")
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
    budget = 2000 * CLOCK_MHZ
    order = sorted(spent)
    print(f"update() with the patterns: longest {longest:,} instructions, median {order[len(order) // 2]:,}, "
          f"99th percentile {order[len(order) * 99 // 100]:,}, budget {budget:,}; notes {late}")
    check(late["starts"] > 16 * 16, f"the patterns played ({late})")
    check(longest <= budget, f"the longest update() {longest:,} <= {budget:,} instructions "
          f"(2,000 us at {CLOCK_MHZ} MHz and one a cycle)")
    us = m.call(m.addr("_ZN4mods4live12lastUpdateUsEv"))
    check(0 < us <= longest // CLOCK_MHZ + 1, f"lastUpdateUs() {us} us, the clock's longest "
          f"{longest // CLOCK_MHZ} us")
    # The same patterns on a slower chip (8 cycles an instruction): the budget now ends passes early, a pass can go
    # over by the one query it had begun and what it delivers, and the notes still come.
    per_us[0] = CLOCK_MHZ // 8
    spent.clear()
    before = q.counts()
    q.step(700)
    slow = max(spent)
    print(f"at 8 cycles an instruction: longest {slow:,} instructions = {slow // per_us[0]:,} us, notes {q.counts()}")
    check(slow < longest * 3 // 4, f"the budget cuts the long passes ({longest:,} -> {slow:,} instructions)")
    check(slow // per_us[0] <= 4000, f"a pass goes over its 2,000 us by less than as much again ({slow // per_us[0]:,} us)")
    check(q.counts()["starts"] - before["starts"] >= late["starts"] * 9 // 10, "and the notes still come")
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
    check(not q.silent(), "the song isn't silent any more")
    log = live_lines(console_text(m))[lines:]
    check(log == ["live: stopped: its stack overflowed"], f"one log line ({log})")
    q.notes.clear()
    q.step(600)
    check(any(k == "on" for k, _ in q.notes), f"the firmware runs on and the song plays ({len(q.notes)} notes)")
    check(q.counts()["starts"] == before["starts"], "no live note after it")
    check(not q.set_live(True) and q.state() == FAILED and not q.silent(), "Live can't be turned on again")
    check(q.set_live(False) and q.state() == FAILED, "turning it off leaves it failed")
    check(live_lines(console_text(m))[lines:] == log, "nothing more on the console")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")
    check(q.r.max_stack() <= STACK_CEILING, f"main stack {q.r.max_stack()} B <= {STACK_CEILING} B")


# -- Task 17: the sequencer's clock ------------------------------------------------------------------

STEP = 576                      # ticks of the sequencer's timer
NOTE_AT = 13                    # the timer when CE plays step 0's notes (tick_uStep: timerTicks % 12 == 1)
BAR = 16 * STEP
BLOCK_CYCLES = 128 / 44100 * CLOCK_MHZ * 1e6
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
        name, args = self.next
        self.next = None
        for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (self.q.m.addr("sequencer"), *args)):
            uc.reg_write(reg, v)
        uc.reg_write(UC_ARM_REG_PC, self.q.m.addr(name) | 1)

    def __call__(self, name: str, *args) -> None:
        """At the next interrupt."""
        self.next = (name, args)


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
    check(overloads(q.received()) == 0, "ten more within the second: none")
    q.step(30)
    over()
    q.step(1)
    check(overloads(q.received()) == 1, "after a second: one again")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def sixteen(q, count: int = 16) -> None:
    """Patterns on d1.. of 32 notes a bar: samples on the sample tracks, synths on the others."""
    for i in range(1, count + 1):
        sound = "bass_drum_1*16" if i <= 8 else f"syn{(1, 2, 4)[i % 3]}*16"
        reply = q.ask("eval", f'd{i} $ fast 2 $ s "{sound}"')
        check(" ok" in reply, f"d{i} plays ({reply})")


def interrupt_cost(axf: Path, project: Path) -> None:
    """Live's instructions in each audio block: audioBlock and all it calls but the closed engines."""
    q = LiveRig(axf, project)
    m = q.m
    cache: dict = {}
    entry, state, spent = m.addr("_ZN4mods4live10audioBlockEv") & ~1, {"ret": 0, "n": 0}, []

    def enter(uc, address, size, user):
        state.update(ret=uc.reg_read(UC_ARM_REG_LR) & ~1, n=0)

    def block(uc, address, size, user):
        if not state["ret"]:
            return
        if address == state["ret"]:
            spent.append(state["n"])
            state["ret"] = 0
            return
        state["n"] += thumb_count(m, address, size, cache)

    m.uc.hook_add(UC_HOOK_CODE, enter, begin=entry, end=entry)
    hook_open_blocks(q.r, block)
    q.play_from(0)
    q.step(20)
    check(max(spent) <= 30, f"Live off: next to nothing ({max(spent)} instructions)")
    limit = 0.05 * BLOCK_CYCLES / CYCLES_PER_INSTRUCTION
    check(q.set_live(True), "Live on")
    for patterns in (0, 1, 16):
        if patterns:
            sixteen(q, patterns)
        q.step(20)
        spent.clear()
        q.starts.clear()
        q.step(700)                                         # over a bar at 138 BPM (599 blocks)
        order, average = sorted(spent), sum(spent) / len(spent)
        shares = [100 * n * CYCLES_PER_INSTRUCTION / BLOCK_CYCLES for n in (order[-1], average)]
        print(f"{patterns} patterns, {len(q.starts)} notes: median {order[len(order) // 2]:,}, 99th percentile "
              f"{order[len(order) * 99 // 100]:,}, longest {order[-1]:,} instructions a block = {shares[0]:.2f} % of it; "
              f"average {average:,.0f} = {shares[1]:.2f} %")
        check(order[-1] <= limit, f"{patterns} patterns: the longest {order[-1]:,} <= {limit:,.0f} instructions, 5 % of a block "
              f"at {CYCLES_PER_INSTRUCTION:.1f} cycles each")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


def preempt(axf: Path, project: Path) -> None:
    """The audio interrupt inside the main loop's work, 16 patterns playing."""
    q = LiveRig(axf, project)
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
    check(q.set_live(True) and " ok" in q.ask("eval", 'd1 $ s "syn1"'), "Live on, a pattern")
    q.play_from(0)
    q.step(20)
    held = {s.id for s in q.starts} - {i for *_, i in q.stops}
    check(len(held) == 1, f"a note of it sounds ({held})")
    q.received()
    q.starts.clear()
    q.notes.clear()
    count = len(q.ticks)
    check(m.call(m.addr("_ZN12cFileManager11exportSoundEh"), m.addr("newFileManager"), EXPORT_PATTERN,
                 max_insns=100_000_000) & 0xFF == 1, "CE's export starts")
    rendered = []                                           # the notes stopped by each rendered block
    q.r.watch(m.addr("_Z14artificial_isrv"), lambda mm: rendered.append({i for *_, i in q.stops}))
    m.uc.ctl_flush_tb()
    # The screens call exportSound from mtInterface.update(); the same main-loop pass goes on to this.
    m.call(m.addr("_ZN4mods6updateEv"), max_insns=100_000_000)
    for _ in range(400):
        q.step()
        if len(rendered) > 700:
            break
    check(len(rendered) > 700, f"it renders ({len(rendered)} blocks)")
    check(bool(rendered) and held <= rendered[0], "the note stops before the first block is rendered")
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
    check(len(q.starts) > 0 and not q.notes, "after it Live plays again, and the song doesn't")
    check(not q.r.failures, f"no rig failures ({q.r.failures[:1]})")


SECTIONS = ("memory", "selftest", "stack", "console", "fault", "switch", "silence", "open_while_on",
            "new_while_on", "update_budget", "overflow", "clock", "clock_play", "midi_start", "overload", "interrupt_cost", "preempt",
            "export")


def main() -> int:
    ap = argparse.ArgumentParser(description="Live mode on the boot rig (see this file's top)")
    ap.add_argument("axf", type=Path)
    ap.add_argument("livetest", type=Path, nargs="?")
    ap.add_argument("--ref", type=Path)
    ap.add_argument("--project", type=Path)
    ap.add_argument("--only", help="section[,section] of: " + ", ".join(SECTIONS))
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
        if name in ("memory", "selftest", "fault"):
            globals()[name](args.axf)
        elif name == "console":
            console(args.axf, args.livetest, args.ref)
        elif args.livetest is None:
            print(f"SKIP {name}: no test image (MT_LIVE_TEST_HOOKS) given")
        elif name == "stack":
            stack(args.livetest)
        elif args.project is None:
            print(f"SKIP {name}: no --project given")
        else:
            globals()[name](args.livetest, args.project)
        print(f"-- {name}: {time.time() - began:.0f} s", flush=True)
    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
