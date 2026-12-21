# Live mode: plan notes

Live mode is a device-wide mod (`mods::Mod::live` = 21, never renumbered): its Config -> Mods
switch is `mods::defaults[Mod::live]`, read by `mods::liveOn()`. Off, nothing of it runs and its
memory is unused. The engine is tracker-live's, copied into `core/mods/live/engine/` by
tracker-live's `scripts/refresh-firmware-engine.sh`; `SOURCE` there names the commit.

## Cost

* Flash, ITCM, DTCM: Task 4 builds the engine in but nothing calls it yet, so `--gc-sections`
  removes it (see the task report for the memory.log deltas).
* SDRAM: one block, `mods::live::memory::block` (liveMemory.h), `MT_LIVE_SDRAM_KIB` = 1,088 KiB
  (1,114,112 B) in modsBuild.h, taken from `SAMPLE_MEMORY_SIZE` (54,263,808 B, was 55,377,920 B
  before Live mode). Layout `[guard 4,096 B][stack 32,768 B][Parts]`. `sizeof(Parts)` on ARM is
  1,020,464 B (`Runtime` 1,004,424 B, `Server` 16,008 B, the report 32 B); on a 64-bit Mac `Runtime`
  is 1,005,392 B. 1,020,464 + 36,864 = 1,057,328 B, rounded up to 64 KB = 1,088 KiB. The user's
  limit is 2 MB (`static_assert`s in liveMemory.cpp). The engine is made there by placement new on
  the first `construct()` (main loop), never by a static constructor. With the switch Off the block
  is never written.
* DTCM: 4 B (`made`, the pointer `construct()` keeps).
* `TC_EVENT_SRC=1` (core/makefile, engine builds only) gives the engine's steps their source for
  lit steps on ARM. It makes each arena event 8 B larger (tracker-live `firmware-notes.md`): `sizeof(Runtime)` is
  1,004,424 B with it and 1,001,352 B without, so it costs 3,072 B of the block.
