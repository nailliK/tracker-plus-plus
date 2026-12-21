# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode, on the boot rig (the unit's own power-on start, junk RAM, SDRAM locked until main sets it up).

Sections (one run does them all; each prints PASS/FAIL lines):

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

    python tools/emu/test_live.py <mods.axf> [livetest.axf] [--ref reference.axf]
"""
from __future__ import annotations

import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_S0, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_rig import STACK_CEILING, BootRig  # noqa: E402
from machine import STACK_TOP  # noqa: E402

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


def main() -> int:
    args = sys.argv[1:]
    ref = None
    if "--ref" in args:
        i = args.index("--ref")
        ref = Path(args[i + 1])
        del args[i:i + 2]
    if len(args) not in (1, 2):
        print(__doc__)
        return 2
    axf = Path(args[0])

    # -- memory --------------------------------------------------------------------------------
    r, writes, sym = boot(axf, live_on=False)
    m = r.m
    check(sym is not None, "mods::live::memory::block is in the image")
    if sym is None:
        print(f"{len(failures)} failures")
        return 1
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

    selftest(axf, r, writes, sym)
    if len(args) == 2:
        stack(Path(args[1]))
    else:
        print("SKIP stack: no test image (MT_LIVE_TEST_HOOKS) given")
    console(axf, Path(args[1]) if len(args) == 2 else None, ref)
    fault(axf)

    print(f"{len(failures)} failures")
    return 1 if failures else 0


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


def selftest(axf: Path, r, writes, sym) -> None:
    # -- selftest: On at power-on -------------------------------------------------------------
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
    counts = count_engine(m)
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


def count_engine(m) -> dict:
    """Instructions inside each call of Runtime::eval, update and tick (and everything they call), from
    here on: a code hook at each entry notes its return address, a block hook counts until it comes back."""
    funcs = {"eval": "_ZN2tl7Runtime4evalEPKci", "update": "_ZN2tl7Runtime6updateEPFmvEm",
             "tick": "_ZN2tl7Runtime4tickERKN2tc9TransportE"}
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
    m.uc.hook_add(UC_HOOK_BLOCK, block)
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


if __name__ == "__main__":
    sys.exit(main())
