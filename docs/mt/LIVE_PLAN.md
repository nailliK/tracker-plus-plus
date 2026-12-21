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
    delayed that once. Not repeated until the next power-on (switching Off and On again doesn't run it again).
* Live on and off (Task 16, `live.cpp`, `liveHost.*`), against the build before it: DTCM and ITCM free unchanged
  (4,224 B and about 31.5 KB: its three bytes, `gSilenceSong`, `gState` and `checked`, fit in padding); flash
  4,136 B; `sizeof(Parts)` 1,020,640 B to 1,024,280 B (the host's copy of the project's names, 3.6 KB), in the
  same block. With the switch Off: one flag read for each track and tick of the song (after CE's mute test). The song hook is in ITCM.
  * `live::update()` a pass, in instructions (rig, test-project, `update budget` in test_live.py): 16,662 with
    nothing to play (the guard's scan and the project's poll included); with 16 patterns of 32 notes a bar at
    156 BPM median 15,389, longest 711,642 (1.35 ms at 528 MHz and one instruction a cycle; budget 2 ms). On a
    clock 8 times slower the budget cuts passes: longest 2.97 ms, as a pass ends after the query it has begun.
    (Task 16's figures, 8,172 and 7,448, missed code the emulator had translated before the count began.)
  * An `eval` isn't in that budget: it runs whole when its body has arrived (14.75M instructions for the deepest
    start-up pattern, about 28 ms or more).
* The clock (Task 17, `liveClock.*`, called after `sequencer.tick()` in each audio interrupt), in instructions
  (rig, `interrupt_cost` in test_live.py; the host only counts notes): Live off a flag read; on with nothing to
  play 648 a block; 1 pattern of 32 notes a bar longest 1,190; 16 patterns median 2,584, longest 9,159, 2.4 % of
  a block at 4 cycles each (3,800 instructions are 1 % of the CPU, from device readings); the gate is 5 %, 19,000.
  DTCM: 16 B free less (4,224 B to 4,208 B). Task 18's notes add CE's own note-ons to that (see there).
* The notes (Task 18, `liveHost.*`, `livePlayer.*`), same rig and section, a bar of 300 blocks: 16 patterns of 32
  notes a bar all starting in one block, longest 43,404 instructions with CE's own note-ons in it (11.4 % of a block
  at 4 cycles each), 12,960 without (3.4 %); average 1.3 %. The song's sequencer with a note on all 16 tracks takes
  59,277 in its longest block by the same count, so a block with Live's notes costs no more than one of the song's.
  1 pattern: longest 5,995 (1.6 %). DTCM and ITCM as before it; `sizeof(Parts)` 1,025,312 B.
* The song back after Live (the review of Task 16): a nudged note that waits, an arp and a roll are reset on every
  track when Live goes on and off; `setcps` ends a Tempo effect of the song, and changes nothing during an export; an
  import or delete of many instruments is one `library` event, at its end. No RAM, 248 B of flash.
* The serial port shared with the console (Task 19, `livePort.*`, `DevConsole.*`): flash 12,864 B; SDRAM 4,224 B (the
  bytes that wait for the server, 1,024 B, and for the computer, 2,048 B, a console line, `.noinit`); DTCM 8 B
  (4,208 B to 4,200 B free, floor 4,096 B); ITCM the same. The server is read, polled and sent in Live mode's pass, on
  its own stack, and takes no new request once 2 ms of the pass are gone.
* The screen (Task 20, `liveScreen.*`): flash 3,896 B; SDRAM 1,440 B (what is shown, and the last reading); DTCM 8 B
  (4,200 B to 4,192 B free, floor 4,096 B: the screen's object); ITCM the same; `sizeof(Parts)` grows by the last
  instrument of each pattern and the load and memory figures, in the same block. A frame with 16 rows in use and the
  longest names is 4,508 B of the 8,172 B that a frame's controls may take (screen_rig.py). The screen is read ten
  times a second, only while it is open, and drawn when something in it changed.
  * Load is the share of the last second that the main-loop passes took, with the interrupts that came in between; the
    interrupt's own part (the clock and the notes) isn't in it. The editor's `status` gives the same figure.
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
* With 16 patterns playing (Task 21, `cost16` and `downbeat` in test_live.py; `cost16` on the images the release tier ran,
  `downbeat` on the final ones): the project `LV2 sixteen patterns` (make_live_test_projects.py; synths 1 to 4 at 8
  voices) and its `LV2.tidal`, 8 sample patterns and 8 synth patterns, chords among them, 19 notes starting together on
  each bar line; 276 BPM (a bar in 300 blocks), 4 bars, 266 notes. Instructions of the image's own code: the closed
  synth engines are left out, as everywhere here. Times are at 528 MHz and one instruction a cycle; shares of a block
  at 4.0 cycles an instruction (test_bundle_cost.py's rule from device readings), as in Task 17's figures.
  * The longest main-loop pass (`TrackerImpl::update`, all of it, Live's pass inside): 331,391 (0.63 ms); median 16,490.
  * `live::update()`, Live's pass: longest 308,877 (0.58 ms, budget 2 ms), median 15,284; its `Runtime::queue`
    longest 294,166.
  * Live's part of an audio block (`audioBlock`: the clock and the notes): with CE's own note-ons median 3,536,
    longest 68,231 = 17.9 % of a block (the bar line's 19 notes), average 0.99 %; Live's own work without CE's note-ons
    longest 17,047 = 4.5 % (the gate is 5 %), average 0.82 %. Task 17's 11.4 % was 16 single notes; 19 notes with
    chords on synths cost more than the song's own 16 notes at once (15.6 %). The device's Profiler decides
    (DEVICE_TEST_LADDER.md, the Live mode set, step 8).
  * `eval` of the start-up check's patterns as `d16`, while the 16 play: pattern 0 `Runtime::eval` 407,309,
    `Scheduler::trial` 355,378; pattern 1 (the deepest) `Runtime::eval` 7,655,999 (about 14.5 ms, in the main loop),
    `Scheduler::trial` 7,430,126 of it. (The start-up check's 14.35M is the same pattern with its first cycles queued
    on the check's fake clock.)
  * The queue that `eval()` and `silence()` run with no time limit (the review's deferred minor (9)): `Runtime::queue`
    inside `eval` 10,016 instructions, `Runtime::silence` whole 10,588; right after a Stop and Play, when every ring
    is empty, 10,030 and 10,796. So it stays near 10,000 instructions (19 us): the rings hold a short window, and the
    time an `eval` takes is the parse and the trial, not the queue.
  * The downbeat after a quick Stop and Play (Task 11's ruling: the rings are filled afresh by the main loop after a
    Play), LV2's bar line of 19 notes, the main loop's next pass k blocks after Play. With passes while it is stopped
    (any Stop and Play pressed on the unit: each is its own pass), all 19 play on time for every k up to 58 ms: the
    rings are filled while stopped. With no pass between Stop and Play (both in one pass: MIDI Stop and Start, or Play
    while playing), the notes wait for the pass: k = 3 (8.7 ms) and 6 (17.4 ms), all 19 come k blocks late; k = 7
    (20.3 ms), 17 come late and 2 are lost; k = 10 (29 ms) and 20 (58 ms), the whole downbeat is lost (the first note
    comes at block 19 and 37, the next step), and the host's drop count stays 0 (they are past the 20 ms the engine
    allows, so never queued). So Task 11's ruling holds: one main-loop pass of silence, and past 20 ms the first beat
    is gone. A pass that long comes with an `eval` of a deep pattern (14.5 ms above, 28 ms at start-up) or a card load.
    Not changed here; the ladder's step 8 presses Stop and Play quickly on the unit.
  * Live's stack (PSP) high-water: 21,928 B of 32,768 (the start-up check at power-on included); the main stack
    8,124 B (ceiling 12,288 B), as without Live.
  * The playing of LV2 for 20 cycles at 480 BPM (`projects`): 1,577 notes, none dropped, no load warning.
* Live mode Off, in the song's sequencer (the release tier's `cost`, test_bundle_cost.py, the worst-case project):
  the mods' extra in the worst block is 14,464 instructions, against 14,048 on the image before Live mode (9f01f95,
  built and run the same way here), so Live adds 416 to the worst block and 362 on average (1,859 against 1,497):
  `silencesSong()`, read for each track at each tick of the song. About 0.1 % of a block. The job fails either way
  (its limit is 3,800; the 14,048 is the other mods').
* Memory of the final image (mem_budget.py, `TrackerPlus_MT_full`): flash 14,801,712 B free, ITCM 31,552, OCRAM 2,940,
  SDRAM 347,728 (floor 262,144), DTCM 4,192 (floor 4,096); sample pool 54,067,200 B.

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

## Gate

The gate firmware: `live` at `7fb23c1` (firmware sources unchanged since; the build ran at `890708d`, which only
adds test-project tooling), release build with Live mode compiled in, switch Off by default. The `.ptf` for the
device check is `build/device/live-gate/TrackerPlus_MT_1.2.0b_live-gate_890708d.ptf` (4,953,315 B, sha256
`4d40776269a036eb4268bcd458da5c7f90fe96c1ad0aa5ef973c0e4b2d1dc9be`). The device steps are DEVICE_TEST_LADDER.md's
"Live mode gate".

### On the unit, 2026-12-21

Build `f9acf01` (`modular`; the firmware sources are those of `7fb23c1`), `/.develop` on the card, Live mode On:

* It boots, and `ping` answers `@tracker-dev plus f9acf01`.
* After a power cycle: `live: selftest ok parts=1020520 stack=21864 events=77 sdram=1280K`, the boot rig's figures
  exactly. So the PSP stack and the engine's SDRAM work on the real chip.
* A demo song plays fine with the check passed (the user's report).
* Not read yet: Config's free heap, max stack and audio CPU. To read at the next device test.
* The line is sent as soon as the port opens. pyserial clears its input while opening and can lose it: open the port
  without a flush, or read it from a terminal that doesn't.

### What ran

Images rebuilt from this branch with NPROC=18 after `make clean`: the full image (`make plus`), the reference
(`-DMT_NO_MODS EDITION_NAME=CE`), the diagnostic (`-DMT_LOCKUP_RECORDER=1 EDITION_NAME=CE`) and the live-test image
(`-DMT_LIVE_TEST_HOOKS`). Then `tools/run_tests.py --tier release --project test-project` (the user's Beat Slice
project, read only), `--jobs 18 --no-cache`, through a wrapper that skips jobs whose inputs don't exist here
(8 skipped: sai start, dco6 level a, synthfx, masterfx pack, masterfx sdk, masterfx guards, masterfx cost, boot
synthfx hang: the d9a6795/p1 images, sy9's sources and the masterfx/synthfx packs and cards are not on this Mac).

The release tier's `boot`/`preempt` jobs need a real project, and `test-project`'s `project.mt` is file version 16
(2,320 B); the project maker only took version 17 (2,324 B). It now makes a clean version 17 file from a 16
(`project_v16_to_v17` in `tools/emu/make_masterfx_test_project.py`; `tools/emu/test_project_v16.py`, job `project v16`),
with the fields the firmware's recovery steps set: `recoveryProjectVersion16` sets `recorderGainUsb` = 0 and 17 sets
`maxTracksMode` to its default, so 4 bytes (0) go in at file offset 0x80C (the end of `strMtValues`, where the 16
already had the project name), the header says 17 and size 0x914, the name, path and CRC follow 4 B later, and the
maker clears the CRC as before. This is not what the firmware does with the 2,320 B file: its loader reads the file
as it is into the larger struct, runs the recovery steps, and since the header's size is not `sizeof(strProjectFile)`
discards the stored name and path ("Unsaved Project", `projectNotSavedFlag` = 3). The makers set the name themselves
and clear the CRC, and no rig reads the unsaved flag from these projects, so the difference does not reach a test; a
real v16 load on the unit is the device's to show. The slice and template makers read the source's `project.mt` themselves
and use the same conversion. `test-project` itself is never written.

### The comparison with `modular`

The reference is `be46978` (`modular` 9f01f95 plus cpu_limit.py), built and run the same way with the same tools
(same project-maker change) on this Mac. Release tier, 77 jobs run there:

| | `modular` (baseline) | `live` |
|---|---|---|
| jobs run | 77 | 79 (adds `live`, `project v16`) |
| pass | 43 | 46 |
| fail | 34 | 33 |

Every job fails or passes as on the baseline, with the same failing lines, except:
* `live` and `project v16`: new jobs, both pass (`live`: 46 checks, the start-up check, the stack, the console).
* `synths`: fails on the baseline (WAVE 8 voices, longest clip run 14), passes on `live`. The baseline
  investigation traced that failure to where the voices land in memory (the open engine seeds each oscillator's
  start phase from the voice's address), which Live mode's extra SDRAM moves. Not a fix of anything.
* Numbers that depend on memory addresses or junk differ in failing jobs that fail either way (`power-on sound
  engines` N5 WTFM peak 16 against 6, resample's `0x83424560` against `0x83564560`).

The 33 that fail on both (class as in tracker-live's `baseline-investigation.md` where it covers them):

| job | failing lines, both | cause |
|---|---|---|
| humanize, swing, colorsong, resample, copypattern, tracklen | crash in `mods::onWorkspaceLoaded` | rigs never run `Synth::init` (d211c26) |
| legato (3), arpfill (6) | | rig read-before-write; `kSynthInstrumentsCount` 12 |
| synthfx page (14), masterfx ui (2), masterfx ducks (4) | | tests' premises (12 synths, Global Mixer page 4) |
| synthfx pack | not an ELF | the stub `synths_level_a.axf` (sy9's sources missing) |
| arpfill keys 1,668 / keys 2 1,546 / keys playing 1,108 | identical line for line | not investigated (not in the quick tier, so not in the baseline investigation) |
| boot synthfx, preempt synthfx | `Synth FX isn't in play` | not investigated; the same on the baseline |
| cost | `the mods add at most 3,800 to the worst block (14,048)` | not investigated; the same |
| power-on sound engines (8), dco6 (1), songloop (1) | | a power-on plays unlike a File open; not investigated |
| resample sound (5), trk record (5), instruments (23), preempt (1) | | not investigated; the same |
| slicethru (1), templates (IndexError) | `the project has a slicethru.bin from 1.2.0`; `IndexError` reading a pattern | the test-project's own files, not what the rigs expect; the same on the baseline |
| junk diff held mods, sim boot held mods and reference, sim songstop none / colorsong / copytonew | `vtables.Unmodelled: UsbImpl` | the simulator's model lacks 4 `UsbImpl` slots |

New failure from Live mode: none found. The rows marked "not investigated" fail identically on `modular`, so they
are the baseline's; a later task or the user decides on them.

### What did not run, and the risk

* No clock: the rigs count instructions, not time. Live mode's `evalUs` and `updateUs` are 0 there. The device
  reads them. The start-up check's one-time stall (pattern 1's eval is about 14.35M instructions, about 27 ms
  or more at 528 MHz) is an estimate.
* No USB host: the console's replies and `ping` are checked on the rig's model of the serial port, not
  against a real USB stack and `miniterm`.
* No real SDRAM timing: the 1,280 KiB block and the 173,176 B of engine buffers sit in SDRAM, with its latency
  and cache behaviour unmodelled. The engine's speed on the device is unknown until the device check.
* No PSP on real silicon: the stack switch is checked on Unicorn's Cortex-M model. The faults on the PSP, an
  interrupt frame landing on it and the guard are modelled, not measured.
* A pass is not "safe on the unit". The risks are in "Risks" above (the 4 KB guard is checked after a call,
  not an MPU region; what lies under the block depends on the link). The device check is the next gate; if the
  line says `FAILED` or the unit hangs, stop and diagnose before anything else.

### Figures

| | `modular` 9f01f95 | `live` 7fb23c1 | change |
|---|---|---|---|
| `sizeof(Parts)` on ARM | | 1,020,520 B | `Runtime` 1,004,424, `Server` 16,008, report 88 |
| the same, engine with follow mode and protocol 2 (tracker-live f8f3144) | | 1,020,640 B | fits the same block; start-up line on the rig: `live: selftest ok parts=1020640 stack=21912 events=114 sdram=1280K` |
| the same, with Live on and off (Task 16) | | 1,024,280 B | `Host` and two times added; fits the same block |
| `MT_LIVE_SDRAM_KIB` | | 1,280 KiB | block 1,088 KiB + engine buffers 192 KiB |
| sample memory (`SAMPLE_MEMORY_SIZE`) | 55,377,920 B | 54,067,200 B | -1,310,720 B (1,280 KiB, under the user's 2 MB) |
| engine stack, PSP high-water | | pattern 0: 9,472 B; pattern 1: 21,864 B of 32,768 | 11 KB short of the guard |
| main stack high-water (boot rig) | 8,124 B | 8,124 B | 0 (ceiling 12,288 B) |
| flash free | 15,004,324 B | 14,833,120 B | -171,204 B |
| ITCM free | 31,552 B | 31,552 B | 0 |
| DTCM free (floor 4,096 B) | 4,864 B | 4,224 B | -640 B (96 B Live, 512 B the console's send buffer and ring) |
| OCRAM free | 2,940 B | 2,940 B | 0 |
| SDRAM free (floor 262,144 B) | 334,184 B | 353,368 B | +19,184 B (memory.log's figure; not explained here, the sample pool is 1,310,720 B smaller) |

`memory.log` has no `LOW`. Start-up line on the rig: `live: selftest ok parts=1020520 stack=21864 events=77 sdram=1280K`.
The instruction counts of the start-up check (`Runtime::eval` 1,203,289 and 14,353,761; `update()` at most 270,232 a
call; `tick()` at most 1,003 a block) are in "Cost".

## Task 21: the release tier, what ran, what didn't

Images built from scratch from `modular` at 5c79744 (img.sh: the diagnostic with `-DMT_LOCKUP_RECORDER=1`, the live-test
image with `-DMT_LIVE_TEST_HOOKS`, the full image), then `tools/run_tests.py <full> TrackerPlus_ref_full.axf --tier
release --diag <diagnostic> --project test-project` at the runner's own parallelism (12 jobs here), through a wrapper
that skips the jobs whose inputs are not on this Mac. Skipped, 5 of 132: `sai start`, `masterfx pack`, `masterfx cost`
(TrackerPlus_MT_d9a6795.axf), `dco6 level a` (dco6_level_a.axf), `synthfx` (TrackerPlus_MT_p1.axf), `masterfx guards`
(build/device/masterfx_card). Run: 127; pass 94, fail 33. Every failure is one of the baseline's above, with the same
failing lines and counts, except `cost`, whose number moved:

| job | this run | baseline |
|---|---|---|
| humanize, swing, colorsong, resample, tracklen, copypattern | crash; pc in `Synth::getInstrumentTypeName` (via `mods::onWorkspaceLoaded`), copypattern's at a bad pc after it | the same (rigs never run `Synth::init`) |
| legato 3, arpfill 6, synthfx page 14, masterfx ui 2, masterfx ducks 4 | same counts and lines | same |
| synthfx pack | not an ELF | same |
| templates | `IndexError` | same |
| resample instruments 23, sound 5, trk record 5, preempt 1; slicethru 1 | same | same |
| power-on sound engines 8, dco6 1, songloop 1 | same | same |
| boot synthfx, preempt synthfx | `Synth FX isn't in play` | same |
| arpfill keys 1,668, keys 2 1,546, keys playing 1,108 | same | same |
| sim boot held mods and reference, sim songstop none / colorsong / copytonew, junk diff held mods | `Unmodelled: UsbImpl` | same |
| cost | the mods add 14,464 to the worst block | 14,048: the image before Live mode (9f01f95), built and run here, gives 14,048 again; the 416 more are Live mode's song check with the switch Off ("Cost") |

The new jobs of this task, run alone on the same images (they were added after the tier began): `live projects`
passes on the final images (each project opened through CE's Open; LV4 at 8 tracks refuses d9), `live cost16`
passes (its figures are in "Cost"), `live downbeat` passes on the final images.

After the tier, this task changed no code that runs: comments in live.h and modsRegistry.cpp, an `// MT:` marker in
DevConsole.cpp, and `USB_SerialIsOn` moved behind `ENABLE_DEV_CONSOLE` in composite.c. Rebuilt, the full and live-test
images differ from the tested ones only in the order of `USB_SerialIsOn` and `USB_PollFromFault` (40 bytes); the
diagnostic image has every symbol at the same address and size (only the linker's veneers are in another order). The
`MT_NO_MODS` image built with and without the composite.c change: every symbol at the same address and size, the bytes
differ in the veneers' order only (2,031 B); two builds of the same tree are identical byte for byte.

What did not run, and the risk:
* No clock: every figure is instructions. The Load on the Live screen, the Profiler's audio CPU and Config's heap and
  stack are the device's (DEVICE_TEST_LADDER.md, "The Live mode set").
* No USB in the rigs: the port's requests go through the test image's hooks or the rig's model of virtual_com.c; the
  USB bye and reconnection are the ladder's step 6.
* No real SDRAM cache timing: the engine's block, its buffers and the port's rings are in SDRAM, whose latency and
  cache misses the emulator doesn't have. A pass that is 0.6 ms here can take longer on the unit.
* The closed synth engines' cost is not measured here (they are a black box): LV2's and LV3's voices are the ladder's
  steps 8 and 9, with the Profiler. 19 notes at once cost 17.9 % of a block with CE's note-ons in the emulator, more than
  the song's 16 notes at once; the Profiler decides whether that matters.
* An external MIDI clock, pads and a MIDI keyboard on the unit, an export, USB Storage Mode with the editor connected,
  and a power-on with 12 synths loaded: the ladder's steps 1 to 6; the rigs cover each in instructions only.
