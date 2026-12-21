# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode, on the boot rig (the unit's own power-on start, junk RAM, SDRAM locked until main sets it up).

Sections (one run does them all; each prints PASS/FAIL lines):

memory (Task 5): the engine's memory is one raw block in SDRAM, taken from sample memory.
  - mods::live::memory::block is in SDRAM, in the .noinit region (EXTERNAL_RAM), not in a data or bss
    section, and nothing before main touches SDRAM (the boot rig's power-on mode stops a run that does).
  - sizeof(Parts) + the 4 KB guard + the 32 KB stack fit in the block, and the block is at most 2 MB.
  - SAMPLE_MEMORY_SIZE is the baseline's minus the block. The baseline is the mods build's formula
    without Live mode, ((60 * 1024 - 64 - 96 - 32 - 1024) * 1024) - 6 MiB, which is what the build
    without MT_HAS_LIVE has (core/source/mtStructs.h).
  - Live mode Off in Mods/mods.cfg (and nothing calling construct() yet, whatever the switch): after
    boot and 300 blocks not one byte of the block was written, and its switch (what mods::liveOn() reads, an
    inline read) is Off. With it On, it reads On and the boot is as clean.

    python tools/emu/test_live.py <mods.axf>
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_rig import BootRig  # noqa: E402

LIVE = 21                       # mods::Mod::live
MOD_COUNT = 22                  # Mod::kCount
SDRAM = (0x80000000, 0x84000000)
PSYN_RAM_POOL_SIZE = 6 * 1024 * 1024
GUARD, STACK = 4096, 32 * 1024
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


def boot(axf: Path, live_on: bool):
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
    for _ in range(BLOCKS):
        r.loop()
        r.interrupt()
    if sym and bytes(r.m.read(sym.addr, sym.size)) != before:
        writes.append(-1)                                           # changed with no store seen
    return r, writes, sym


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    axf = Path(sys.argv[1])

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

    check(sample == baseline_sample_memory_size() - block,
          f"SAMPLE_MEMORY_SIZE is the baseline's {baseline_sample_memory_size()} minus the block ({sample})")

    live = m.r8(m.addr("_ZN4mods8defaultsE") + LIVE)
    check(live == 0, "Live mode Off in mods.cfg: its switch reads Off")
    check(not writes, f"switch Off: not one byte of the block was written in boot and {BLOCKS} blocks "
          f"({len(writes)} writes, first {writes[:1] and hex(writes[0])})")
    check(not r.failures, f"no rig failures ({r.failures[:1]})")

    r, writes, sym = boot(axf, live_on=True)
    check(r.m.r8(r.m.addr("_ZN4mods8defaultsE") + LIVE) == 1, "Live mode On in mods.cfg: its switch reads On (mods::liveOn())")
    check(not writes, f"switch On, nothing calls construct() yet: the block is untouched ({len(writes)} writes)")
    check(not r.failures, f"no rig failures with it On ({r.failures[:1]})")

    print(f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
