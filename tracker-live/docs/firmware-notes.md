# Notes for the firmware design

The editor, the protocol and the simulated Tracker are done; the firmware is a project of its own, with a design that is
still to be written. This file holds what was learned and decided on the way and that the design must know. It is for a
reader who was not there.

- `docs/protocol.md` is normative. What is said here about the protocol only points to it.
- `docs/superpowers/specs/2026-12-18-tracker-live-editor-design.md` is the design of the editor. Its "Known risks" are
  also about the firmware.
- `engine/UPSTREAM.md` lists what was changed in the pattern engine of Tracker Cycles.

Nothing here was measured on a Tracker+. All numbers are from a Mac.

## Before planning

**Read the current state of the base firmware first.** The firmware will be built on another custom firmware for the
Tracker+, which is being worked on at the same time. Its synths, their voices and the total of voices are what `my-settings.h` sets. It has limits of its own on the number of
synths and on the total of voices, which all synths share, and these limits are changing. So no number from this file, or
from any older note, may be used to plan for them.

- `hello` reports the total as `voicetotal` and the most a synth can have as `voices` (`LiveHost::voicesPerSynth`).
- `VoicePool` (`engine/live/voices.h`) has room for 16 synths and 8 sample tracks, with at most 8 voices for a synth.
  Synths above 16 are ignored. Its place numbers must stay below 256, as a note's tag holds one in a byte.
- The engine keeps each synth to its own voices and doesn't enforce the total: the project does, as its synths' voices
  can't add up to more.

## The protocol

- **Versions.** The protocol has one version number, and both sides compare it for equality. So every addition means that
  editor and firmware change together. That is fine while both are built together. Before others use it, think of optional
  fields that an older side can ignore.
- **Numbers.** The editor takes the numbers in `hello` as they come.
- **The times were never tried on hardware:** 2 seconds for a reply, 200 ms of silence that end the discarding of input and
  250 ms that the host waits, and a `lit` event in every main-loop pass that has steps.
- **Two Trackers:** if one with another protocol version is plugged in, it can hide a good one, as the editor takes the
  first by name.

- **The host of the engine** tells the server what changes on the device:
  `Server::tracksChanged`, `transportChanged`, `liveChanged` and `bye`, all from the main loop. `midRequest` and `midLine` are for
  sharing the port with the developer console. `LiveHost::liveOn` false makes the server answer `off`. `hello` answered by
  `off`, when the mod is off in Config, is not the server's: the port does that.
- **What the editor does** (`src/tracker_live/tracker.py`, `link.py`):
  - It shows the slots above `tracks` as unavailable, as `dN` plays on track N.
  - After `err code=off` to `hello` it keeps the port open and sends `hello` again every 2 s. After `live=off` it sends
    nothing by itself and waits for `@! live on=1`; then it asks for `lit on`, the lists and `status`. So that event must not
    be lost. If the mod is switched off in Config while an editor is connected, `@! live on=0` should be sent too, and
    `on=1` only when Live is on again.
  - After `bye` it closes the port and searches again, as for any port that is lost.
  - It learns the tempo from `status` and `setcps` only. If the tempo is changed on the Tracker, the header shows the old one
    until the next connection: there is no event for it.

These decisions bind the firmware:

- A `slot` event is sent for each slot whose reported fields changed, exactly one, and none if nothing changed. The mute
  belongs to the slot, also to an empty one (section 5).
- `hash` is always the version that plays now. The version that failed is `errhash`, and `pos` belongs to it.
- `silence` works from the next cycle on, as Tidal's `dN silence` does, and the slot is `playing` until then. `hush` works at
  once. An error of a slot is cleared by its next accepted `eval`, its `silence` or a `hush`.
- `jumpMod` and `jumpIn` are patterns for a slot that start later. They are answered like `dN`.
- `status` also lists a slot that is muted or has an error but no pattern, so that a host that reconnects learns of it.
- `setcps` takes 0.01 to 50. A slower tempo would block the next change of it for a minute and more, and a much faster one
  uses up the processor.
- A voice count in `synth` is loaded exactly, or refused with `range`. The `synth` event reports the same number. The order
  of the checks is fixed, as the editor concludes from `check` that the synth isn't loading (section 4.5).
- The device stops discarding input after 200 ms of silence, and the host waits 250 ms. The margin is needed, as neither
  main loop is exact.
- A sample that plays to its end is lit for its event (Tidal's `delta`): `Entry::whole`, which the scheduler sets.
- The names in the lists are shortened by the rule of section 8. The editor's copy of the rule is tested against the
  engine's (`tests/test_agreement.py`), so use `patchToken` and `sampleToken` and no other rule.

## Memory

- **The engine's pools fill what `MY_LIVE_MEMORY_KIB` leaves them.** `tl::Pools<kBytes>` (`engine/live/pools.h`) holds the
  nodes of the two programs, their source ranges, the checker's terms and the query's events, controls and parameter
  values, in upstream's proportions, and makes as many as fit in `kBytes`. The firmware gives it what its block has left:
  `MY_LIVE_MEMORY_KIB * 1024` less its guard and stack (`kGuardBytes`, `kStackBytes`, `core/mods/live/liveMemory.h`) and
  less the rest of `Parts` (Runtime, Server, Host, ...), and hands `pools.storage()` to `Runtime::init`. Raw bytes: nothing
  constructs it. The simulator and the tests use `tl::SimPools`, which keeps no stack or host there, so their pools are a
  little larger than the device's.
- Outside the pools the engine has fixed globals of its own: the checker without its terms (`TC_CHECKER_ATTR`) and the
  function table (`TC_FNINFO_ATTR`, 2 KB).
- The memory figures for the screen: `tc::engineEventCapacity()` and `tc::engineCtlCapacity()` give the pools' sizes.
- `tick()` works in two members of a `Runtime` in every audio block, the scheduler (7.3 KB, measured on the host) and the
  voice pool (0.8 KB with three synths of 8 voices, 24 bytes a place more: 19.6 KB with 99).
  These should be in fast memory; the rest of it (hundreds of KB) can't be. The comment at `Runtime` in
  `engine/live/runtime.h` says more.
- The scheduler itself takes about 7 KB and the mapper 5 KB, more than upstream, where the interrupt reads them from internal
  memory.
- ~~`snprintf` with `%g` may call `malloc` in newlib.~~ Done: `tc::formatG` (`engine/core/numfmt.cpp`) formats
  numbers with integers only, and `engine/core` and `engine/live` have no float format left.
- **newlib-nano's printf has no `long long`** (`%lld` prints `ld`), no `%z`, `%j`, `%t`, `%L`, and no float conversions.
  `engine/core` and `engine/live` use only `%s %c %d %u %x %ld` with their plain flags/widths; `render.cpp` writes its
  digits itself (`Renderer::putDigits`). A test (`scanBadFormat` in `tests/test_numfmt.cpp`) fails if one returns.
- **Writable static storage.** Everything bigger than 256 bytes that the engine writes is behind a `TC_*_ATTR` macro (default
  empty; the firmware defines each, e.g. as `__NOINIT(EXTERNAL_RAM)`, so it lands in SDRAM, not DTCM). Constants are `const`
  and sit in flash. What the firmware must know:

  | Macro | Storage | Size | Needs |
  |---|---|---|---|
  | `TC_ENGINE_ARENA_ATTR` | `gArenaRaw`, `gCtlPool`, `gParamsRaw` (`core/engine.cpp`) | 60 KB, 64 KB, 8 KB | write-before-read: not zeroed, no static constructor |
  | `TC_CHECKER_ATTR` | `gCheckerStorage` (`core/check.cpp`) | 35 KB | write-before-read: placement-new on every check |
  | `TC_FNINFO_ATTR` | `table` of `fnInfo` (`core/engine.cpp`) | 2 KB | write-before-read: every entry is set on first use |

  Only small flags and counters (`init` in `fnInfo`, `gArenaTop`-style indexes, all under 256 bytes) need zeroed `.bss`.
  The `fnInfo` table could not be a compile-time `const` table: it is indexed by library id and built by matching names
  against `lib(id)` in another file.
- On a Mac the deepest stack seen was 21 KB, for a chord with eight patterned modifiers in six groups inside `arp`. `tl::kSelfTestPatterns[1]` (`engine/live/selftest.h`) is
  such a pattern, with wrappers, which used 22.7 KB; the firmware checks it at start-up. There was
  no compiler for the device to measure with.

## Processor time

- **The device silences all synths when they take too long.** Tracker CE gives the synths about 2.1 ms of each audio block
  of 2.9 ms, and silences all of them for about 93 ms when they take longer; the firmware then sends `warn code=overload`.
  The engine drops no notes for load: each synth has the voices the project gives it. How many notes the Tracker+ can
  play is unknown and depends on the engines. Older custom engines may take time even when they are silent.
- **A query ends 250 ms after it started** (the lookahead, by `SchedulerHooks::clockUs`, the host's clock), so that no
  pattern can hang the device: its notes would be late by then anyway, so the scheduler tries no shorter window after it. Without
  the clock in the hooks a query has no end.
- `Runtime::update(clockUs, budgetUs)` starts no new query after `budgetUs`; one query more can still run over it. Without a
  clock it has no limit.
- `lit` can be turned off and may be dropped under load, if the device can't keep up.

## Following the Tracker's clock

The host calls `Runtime::tick(Transport)` in every audio block, also while stopped.

- `ticks` (64 bits) counts from the first bar line after Play and is negative before it, with no limit: a step back is a
  Play, so the host keeps counting past CE's 32-bit timer (`getSeqTimer`, which runs over after 2^32 ticks, 258 h at
  120 BPM) rather than going back. Patterns go on until their cycle passes what `Q` holds (2^31 cycles, less a
  pattern's own factor: `fast 16` at cycle 2^27, 8.5 years at 120 BPM). The engine runs evenly at `bpm` and takes the
  host's position over at bar lines only, so swing doesn't move live notes. With swing that position is up to about 4 ticks (1 ms
  at 120 bpm) off, as the first block of a bar begins inside it.
- While stopped the first 250 ms from cycle 0 are queued already, so that Play starts on time.
- Stop, a jump of more than a bar, or a first call in the middle of a song empties the queues. Nothing plays then until the
  main loop has run `update()`; what is more than 20 ms late by that time is left out.
- `NoteStart::e` has its block, offset and length in samples, and is only good during `start()`.

## Building and running the engine

- `TC_EVENT_SRC` is 0 on ARM by default (`engine/core/engine.h`). The firmware must set it to 1, or there are no lit steps. It
  makes every event in the arena 8 bytes larger.
- What happens in `tick()`, which is the audio interrupt, is only noted there. Events are delivered from `update()`, on the
  main loop, and never from the interrupt. The hooks that keep the interrupt out are never nested. Whether this holds on ARM,
  with a real interrupt, has not been tried.
- Every started note ends with exactly one `stop` or one `finished`. The firmware must call `Runtime::finished` for a sample
  that has played out by itself. Otherwise the engine stops it later, with an id the host has finished already.
- A host must not call `Runtime::loadDone` from inside `startLoad`.
- When the editor's port is closed, the firmware calls `Server::hangup()`: the session's patterns stop, as Tidal's do when
  its process ends. `connected()`, an accepted `hello` and `liveChanged(false)` stop them too.
- `engine/live/mysettings.h` includes `my-settings.h`, so the engine's build needs the repo's top folder on its include path.
  The voice pool is sized from it: as many synth slots as `MY_SYNTH_n` lines (counted as `core/mods/mySynthsCount.h`
  counts `MT_SYNTH_PARTS`, at most 99), and `MY_VOICES_PER_SYNTH` voices each, a place for each: 8 sample tracks + slots ×
  voices places, the tag of a note as many bits of them as it takes. `LiveHost::synthSlots()` and `voicesPerSynth()` should give the
  same numbers.

## Samples and synths

- **Sample tracks.** Tracks 1 to 8 play samples, as in CE, one at a time each.
- **At most 4 samples start in one audio block,** as upstream, to protect its time. 8 hits at once are spread over 2 blocks,
  about 6 ms. A sample that is more than about 7 blocks (20 ms) late is dropped.
- Synth notes can start late behind samples that wait, but are never dropped for that reason. A synth note that is shorter than
  this delay ends one block late.
- `list synths` reads a synth's state while a patch may be loading into it, when it can be anything. The contract between
  `LiveHost` and the server has to say what it is then.
- Steps of a synth that is loading still light up, although it is silent.

## Things to improve when the engine is changed

- Whether a refusal says `syntax` or `check` depends on the text of the parser's message.
- One pass of the main loop queues at most `Runtime::kWarnings` different warnings (six kinds for each slot and one for
  each synth's voices); further ones in that pass are not sent.
- `engine/live/runtime.cpp` has 600 lines. The loading of synths and the warnings could be files of their own.
- Tests are missing for: a pending evaluation that is replaced, with its version; a pattern that fails in the middle of a cycle
  without another one to go back to; and a stall just before the version to go back to is queued.

## The editor, with real loads

- `src/tracker_live/session.py` follows the loading of patches with eight pieces of state. On a real device loads will be slower and
  fail in new ways. Give this a class of its own before adding to it, and keep the tests.
- A load that was started on the device itself is unknown to the editor until its event comes, or until the device
  says `busy`.
