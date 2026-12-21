# Live mode: plan notes

Live mode is a device-wide mod (`mods::Mod::live` = 21, never renumbered): its Config -> Mods
switch is `mods::defaults[Mod::live]`, read by `mods::liveOn()`. Off, nothing of it runs and its
memory is unused. The engine is tracker-live's, copied into `core/mods/live/engine/` by
tracker-live's `scripts/refresh-firmware-engine.sh`; `SOURCE` there names the commit.

## Cost

* Flash: 167,592 B for the engine and the stack code (memory.log, free 15,004,060 B before Task 6,
  14,836,468 B after), now that `live::update()` calls it.
* SDRAM, all taken from `SAMPLE_MEMORY_SIZE` (54,067,200 B, was 55,377,920 B before Live mode):
  `MT_LIVE_SDRAM_KIB` = 1,280 KiB (modsBuild.h), in two parts, each rounded up to 64 KB:
  * the block, `mods::live::memory::block` (liveMemory.h), `MT_LIVE_BLOCK_KIB` = 1,088 KiB
    (1,114,112 B). Layout `[guard 4,096 B][stack 32,768 B][Parts]`. `sizeof(Parts)` on ARM is
    1,020,520 B (`Runtime` 1,004,424 B, `Server` 16,008 B, the report 88 B); on a 64-bit Mac `Runtime`
    is 1,005,392 B. 1,020,520 + 36,864 = 1,057,384 B, rounded up to 64 KB = 1,088 KiB. The engine is
    made there by placement new on the first `construct()` (main loop), never by a static constructor.
  * the engine's own buffers, 173,176 B (192 KiB): the event arena 61,440 B, the control pool
    65,536 B, the parameter stack 8,192 B, the checker 35,960 B and the function table 2,048 B. They
    were static arrays in DTCM; core/makefile places them in SDRAM's `.noinit` with the engine's
    `TC_ENGINE_ARENA_ATTR`, `TC_CHECKER_ATTR` and `TC_FNINFO_ATTR` (raw storage the engine writes
    before reading; tracker-live's `docs/firmware-notes.md` lists every `TC_*_ATTR`). In DTCM they
    overflowed it by 168,568 B.
  The user's limit is 2 MB (`static_assert` in liveMemory.cpp). With the switch Off none of it is
  written (test_live.py).
* DTCM: 96 B more (memory.log: 4,832 B free before Task 6, 4,736 B after; floor 4,096 B). The
  engine's small state (its pointers, counters, the function table's init flag) and the mod's own:
  the per-pattern
  stack figures (8 B), `made`, the stack's paint and stop flags and peak, the check's flag. Some of
  this was in the build already (`--gc-sections` kept parts of the engine before), so the net is
  smaller than the sum.
* `TC_EVENT_SRC=1` (core/makefile, engine builds only) gives the engine's steps their source for
  lit steps on ARM. It makes each arena event 8 B larger (tracker-live `firmware-notes.md`): `sizeof(Runtime)` is
  1,004,424 B with it and 1,001,352 B without, so it costs 3,072 B of the block.
* Stack: the engine runs on its own 32 KB (liveStack.h), so the main stack is not deeper with Live
  mode On: 8,124 B in the boot rig with the start-up check run, as with it Off (ceiling 12,288 B).
  The start-up check's figures on ARM (boot rig, tools/emu/test_live.py):
  * pattern 0 (`d1 $ every 2 (fast 2) $ s "bd*2 [sn bd] sn"`): deepest 9,472 B of the 32 KB;
    `Runtime::eval` 1,203,289 instructions.
  * pattern 1 (the deep chord inside `arp`): deepest 21,864 B; `Runtime::eval` 14,353,761
    instructions; `Runtime::update()` at most 270,232 instructions a call (16 blocks a call).
  * Both evaluate and play (report `ok` 1, 77 notes queued). The engine before tracker-live 4f83c25
    printed numbers with `%lld`, which newlib-nano prints as `ld`; the start-up check found it.
  * `Runtime::tick()` at most 1,003 instructions a block (417 typical) for these patterns.
  * Instructions, not time: the rig has no clock. At 528 MHz and about one instruction a cycle
    pattern 1's eval would be about 27 ms; the report's `evalUs` and `updateUs` are the device's
    reading (0 in the rig).
  * A one-time stall: the check runs in the first `live::update()` after boot with the switch On, or
    when the switch is turned On. Pattern 1's `Runtime::eval` alone is about 14.35M instructions
    (about 27 ms or more at 528 MHz), and the 4 cycles of both patterns add `update()` and `tick()` work
    on top. The main loop stalls that once: audio (the interrupt) is unaffected, SD streaming may be
    delayed that once. Not repeated until the next power-on or switching Off and On again.
* The serial port in release builds (Task 7): `-DENABLE_DEV_CONSOLE` is on in the Tracker+ mods builds
  (platforms/imx/makefile and core/makefile; not with `MT_NO_MODS`, so the plain-CE reference has none).
  The port is still turned on only by `/.develop`; without it the USB descriptors are as before
  (the serial interface is added only when `isSerialEnabled` is set, which only `/.develop` does).
  Cost against Task 6's build: flash 3,324 B more (free 14,836,468 B to 14,833,144 B); DTCM 512 B
  (free 4,736 B to 4,224 B, floor 4,096 B): the USB serial send buffer `s_currSendBuf`, which the
  linker now keeps, and the ring's indices; SDRAM 4,224 B (the output ring `txBuffer` 4,096 B, the
  line buffer 96 B and the firmware name 32 B, in `.noinit` EXTERNAL_RAM; free 357,592 B to 353,368 B).
  Fault behaviour (the dev console's handlers replace the startup file's endless loops and the semihosting
  handler's `B .`): without `/.develop` (serial port off) `DevConsole_Fault` spins (`USB_SerialIsOn()` false),
  exactly as before; nothing is served from the fault, and a semihosting breakpoint is still stepped over.
  With `/.develop` the fault is reported and the USB controller is polled from the handler (docs/developer_guide.md,
  Fault Reports). test_live.py's `fault` section checks all four handlers, port off and on.
  DTCM is 128 B over the 4,096 floor (4,224 free): the CDC task's reference to `s_currSendBuf` (512 B,
  virtual_com.c) keeps it from `--gc-sections` now that `DevConsole_TxRead` is linked.
  The lockup recorder build (`MT_LOCKUP_RECORDER`) leaves the console out (makefiles): its own fault handlers
  (BusFault and the others) would be replaced by the console's, and test_lockup_recorder failed that way; with
  the console in it had 4,072 B of DTCM free, under the floor. live.cpp has a weak do-nothing `DevConsole_Printf` for it.
  Start-up line: `live: selftest ok parts=1020520 stack=21864 events=77 sdram=1280K`, or
  `live: selftest FAILED <reason>`: `stack overflow`, `pattern N: <the engine's text>` (cut to 56 B) or
  `no notes queued`. The check's fake clock plays at most 4,096 blocks (0 for a cps not above 0).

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
  Fill's `settingsBytes` and the effect list `mtFxItems`, all SDRAM `.noinit` (see Risks).
* Fault handlers: CE's `HardFault_Handler` (semihost_hardfault.c), DevConsole's MemManage, BusFault
  and UsageFault handlers and the lockup recorder's handlers (diagnostic image) all pick the frame by
  EXC_RETURN bit 2, so a fault on the PSP finds its frame. DevConsole's `isOnStack` and the lockup
  recorder's `frameIsGood` accept only frames inside the main stack, so for a fault on the PSP they
  report no PC or LR (nothing is read from a bad address). The diagnostic image's `SysTick_Handler`
  (TimeControl.cpp, `MT_LOCKUP_RECORDER`) took the MSP as the frame (`mov r0, sp`), so a tick
  inside the engine sampled a word of the main stack as the PC; it now picks MSP or PSP by
  EXC_RETURN bit 2 as the fault handlers do (`// MT:`). A stall caught while the engine runs then
  records no PC (the frame is outside the main stack), not a wrong one.

## Risks

* An overflow past the 4 KB guard. The guard is painted and checked when the engine's call returns,
  not an MPU region, so an overflow of more than 4,096 B below the stack writes past the block
  before it is found. In this link that is Copy Pattern's `snapshot` (16,432 B directly below the
  block at 0x83e35c40; its copy of a pattern while a paste waits), then Copy Pattern's `job`, Acid
  Fill's `settingsBytes` and `mtFxItems`: a pending paste would be corrupted first. The linker picks
  the order, so another build can put something else there. The deepest engine stack measured is
  21,864 B of the 32 KB (start-up pattern 1, its interrupts' 104-byte frames included), 11 KB short
  of the guard, so an overflow needs a pattern far deeper than the deepest known one, plus 4 KB.
  An MPU region on the guard would catch it at the first write; not done.
