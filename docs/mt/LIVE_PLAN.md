# Live mode: plan notes

Live mode is a device-wide mod (`mods::Mod::live` = 21, never renumbered): its Config -> Mods
switch is `mods::defaults[Mod::live]`, read by `mods::liveOn()`. Off, nothing of it runs and its
memory is unused. The engine is tracker-live's, copied into `core/mods/live/engine/` by
tracker-live's `scripts/refresh-firmware-engine.sh`; `SOURCE` there names the commit.

## Cost

* Flash: 169,512 B for the engine and the stack code (memory.log, free 15,004,060 B before Task 6,
  14,834,548 B after), now that `live::update()` calls it.
* SDRAM, all taken from `SAMPLE_MEMORY_SIZE` (54,067,200 B, was 55,377,920 B before Live mode):
  `MT_LIVE_SDRAM_KIB` = 1,280 KiB (modsBuild.h), in two parts, each rounded up to 64 KB:
  * the block, `mods::live::memory::block` (liveMemory.h), `MT_LIVE_BLOCK_KIB` = 1,088 KiB
    (1,114,112 B). Layout `[guard 4,096 B][stack 32,768 B][Parts]`. `sizeof(Parts)` on ARM is
    1,020,464 B (`Runtime` 1,004,424 B, `Server` 16,008 B, the report 32 B); on a 64-bit Mac `Runtime`
    is 1,005,392 B. 1,020,464 + 36,864 = 1,057,328 B, rounded up to 64 KB = 1,088 KiB. The engine is
    made there by placement new on the first `construct()` (main loop), never by a static constructor.
  * the engine's own buffers, 171,128 B (192 KiB): the event arena 61,440 B, the control pool
    65,536 B, the parameter stack 8,192 B and the checker 35,960 B. They were static arrays in DTCM;
    core/makefile places them in SDRAM's `.noinit` with the engine's `TC_ENGINE_ARENA_ATTR` and
    `TC_CHECKER_ATTR` (raw storage the engine writes before reading). In DTCM they overflowed it by
    168,568 B.
  The user's limit is 2 MB (`static_assert` in liveMemory.cpp). With the switch Off none of it is
  written (test_live.py).
* DTCM: 2,144 B more (memory.log: 4,832 B free before Task 6, 2,688 B after, under the 4,096 B floor).
  2,048 B of it is the engine's `fnInfo` table (engine.cpp, a function-local `static FnInfo
  table[256]` with default member values, so `.data`), about 100 B other engine state, and the mod's
  own, about 150 B: the stub host of the start-up check (128 B, constant-initialised), the per-pattern
  stack figures (8 B), `made`, the stack's paint and stop flags and peak, the check's flag.
* `TC_EVENT_SRC=1` (core/makefile, engine builds only) gives the engine's steps their source for
  lit steps on ARM. It makes each arena event 8 B larger (tracker-live `firmware-notes.md`): `sizeof(Runtime)` is
  1,004,424 B with it and 1,001,352 B without, so it costs 3,072 B of the block.
* Stack: the engine runs on its own 32 KB (liveStack.h), so the main stack is not deeper with Live
  mode On: 8,124 B in the boot rig with the start-up check run, as with it Off (ceiling 12,288 B).
  The start-up check's figures on ARM (boot rig, tools/emu/test_live.py):
  * pattern 0 (`d1 $ every 2 (fast 2) $ s "bd*2 [sn bd] sn"`): deepest 9,344 B of the 32 KB;
    `Runtime::eval` 1,201,555 instructions.
  * pattern 1 (the deep chord inside `arp`): deepest 21,736 B; `Runtime::eval` 14,352,618
    instructions; `Runtime::update()` at most 270,232 instructions a call (16 blocks a call).
    Measured with `render.cpp`'s `%lld` replaced by `%ld` for the run (an experiment, not
    committed): newlib-nano has no `long long` in printf, so the engine as copied prints `ld` for
    every number it renders, and pattern 1 fails its check on the device (`'ld' is not a chord
    modifier`). Until tracker-live fixes that, the check reports `ok` 0.
  * `Runtime::tick()` at most 1,003 instructions a block (417 typical) for these patterns.
  * Instructions, not time: the rig has no clock. At 528 MHz and about one instruction a cycle
    pattern 1's eval would be about 27 ms; the report's `evalUs` and `updateUs` are the device's
    reading (0 in the rig).

## The stack on the PSP

* The main loop runs in privileged Thread mode on the MSP, with no RTOS: `ResetISR` sets the MSP,
  nothing writes CONTROL or the PSP, and the build is `SDK_OS_BAREMETAL` (FreeRTOS files in the SDK
  are not built). `callOnStack` sets the PSP to the stack's top, sets CONTROL.SPSEL, ISB, calls the
  function, clears SPSEL, ISB (`modsLiveSwitchStack`, naked, in flash). Interrupts stay enabled.
* An interrupt while the engine runs stacks its frame (up to 104 B with the FPU's extended frame)
  on the PSP, below whatever the engine uses, and then runs on the MSP. So the engine's 32 KB must
  hold its deepest call plus 104 B, and the guard below catches a frame pushed into it: the paint
  check after the call sees it and the engine stops (`overflow`, then `stopped`).
* The guard is painted and checked after each call, not an MPU region: an overflow is found when
  the call returns, so an overflow of more than 4,096 B writes past the block before it is found.
  What lies below the block depends on the link; in this build (0x83e35c40) it is Copy Pattern's
  `snapshot` (16,432 B, its copy of a pattern while a paste waits), then Copy Pattern's `job`, Acid
  Fill's `settingsBytes` and the effect list `mtFxItems`, all SDRAM `.noinit`. Nothing that holds
  code or the interrupt's state; a write there corrupts a pending Copy Pattern paste first. The
  deepest pattern measured uses 21,736 B, 11 KB short of the guard.
* Fault handlers: CE's `HardFault_Handler` (semihost_hardfault.c), DevConsole's MemManage, BusFault
  and UsageFault handlers and the lockup recorder's handlers (diagnostic image) all pick the frame by
  EXC_RETURN bit 2, so a fault on the PSP finds its frame. DevConsole's `isOnStack` and the lockup
  recorder's `frameIsGood` accept only frames inside the main stack, so for a fault on the PSP they
  report no PC or LR (nothing is read from a bad address). The diagnostic image's `SysTick_Handler`
  passes the MSP as the frame (`mov r0, sp`): a tick taken while the engine runs reads a word of the
  main stack as the PC sample, and a stall caught there records a wrong PC and LR.
