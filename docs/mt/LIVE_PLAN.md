# Live mode: plan notes

Live mode is a device-wide mod (`mods::Mod::live` = 21, never renumbered): its Config -> Mods
switch is `mods::defaults[Mod::live]`, read by `mods::liveOn()`. Off, nothing of it runs and its
memory is unused. The engine is tracker-live's, copied into `core/mods/live/engine/` by
tracker-live's `scripts/refresh-firmware-engine.sh`; `SOURCE` there names the commit.

## Cost

* Flash, ITCM, DTCM: Task 4 builds the engine in but nothing calls it yet, so `--gc-sections`
  removes it (see the task report for the memory.log deltas).
* SDRAM: `MT_LIVE_SDRAM_KIB` (modsBuild.h) starts at 2048, up to the user's 2 MB from
  `SAMPLE_MEMORY_SIZE`; Task 5 lowers it to the measured figure.
* `TC_EVENT_SRC=1` (core/makefile, engine builds only) gives the engine's steps their source for
  lit steps on ARM. It makes each arena event 8 B larger (tracker-live `firmware-notes.md`).
  Task 5 measures what it costs.
