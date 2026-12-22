# Upstream

The files under `engine/` come from Tracker Cycles (`tidal/`).

- Commit: 95f6ba071f540d14299ebb8e7f0c740bdf3afb57
- License: GPL-3.0-or-later, with an additional permission for Polyend Tracker CE
  (`engine/LICENSE`, `engine/COPYING`). Copyright notices in the files are unchanged.

## What was copied

- `core/`: `tidal/core` without `bench.*` and `edit_bench.*`
- `golden/`: the `.txt` test data of `tidal/golden` (not the capture and compare scripts)
- `tests/`: `golden.h`, `test_core.cpp`, `test_scheduler.cpp`, `test_mapping.cpp`

`make test-engine` ends with `11419 passed, 0 failed` at the vendoring commit (11430 after the
block-splitting change below, which adds eleven checks in `test_core.cpp`; the rest are in `test_live.cpp`).

## Changes

The files named in this list were modified for tracker-live on 2026-12-18 and 2026-12-19. They are not the original
ones, although their headers are unchanged. Every change to a vendored file is listed here.

- `tests/test_core.cpp`: removed `testEditorModel` and `testWavParse` (declarations and calls);
  their test files are not vendored.
- `core/parse.h`, `core/parse.cpp`: added `BlockSpan` and `splitBlocks`. The line loop of `parseFile`
  moved into a static scanner `nextBlock`; `splitBlocks` and `parseFile` both use it, so there is one
  implementation. `parseFile` still parses each statement as soon as it is found (same errors in the
  same order, same "too many blocks" check, which counts only dN blocks) and keeps no block list.
- `tests/test_core.cpp`: added `testSplitBlocks`.
- `core/tree.h`, `core/tree.cpp`: source ranges. Added `SrcRange`, `Program::setRanges`, `range` and
  `setRange`. `alloc` resets a node's range, `copyTree` copies ranges, and `rollback` makes the ranges
  of the nodes it restores from the journal unknown, all only when a table is set.
- `core/parse.cpp`: both parsers set the range of every node they make (`mark`). `modifiers` takes the
  start of its step, `ExprParser::next` keeps the end of the last token. Trees and errors are unchanged.
  `core/parse.h`: the comment on `base` mentions ranges.
- `core/parse.cpp`: the number of `dN` no longer overflows (`d4294967297` was `d1`). `tests/test_core.cpp`: checks
  for it in `testFiles`.
- `core/parse.cpp`: sample numbers (`bd:3`) above 2147483647 are refused, and replicate counts (`bd!3`) no longer
  overflow (`bd:4294967297` was `bd:1`, `bd!4294967297` was `bd!1`). Both use the new `digits`.
  `tests/test_core.cpp`: checks for them in `testParseErrors`.
- `core/scheduler.h`, `core/scheduler.cpp`: four lit steps per entry (`kLitSrc` was 2). `LitRecord`,
  still 16 bytes, has the duration in blocks, slot and step count in one byte, a `version`, and no
  `offset`. `evaluate` takes an optional `version`, kept per slot for the playing and the pending
  pattern and put in `Entry::pad[0]` when the entry is queued. `Entry::whole`, in the two bytes the
  entry had spare, keeps the event's whole: a note that plays out is lit for it, as Tidal's `delta`.
- The pools are the host's: `core/tree.h`, `core/tree.cpp`: a `Program`'s nodes are caller storage (`setNodes`,
  `nodeCapacity`; `kMaxNodes` is 65535, the most 16-bit ids give; upstream had a pool of 4096 in the object), and
  `operator=` copies into the program's own pool. `core/check.h`, `core/check.cpp`: the checker (its state is
  `CheckerState`, sized by `kCheckerBytes`) and its table of terms are caller storage (`checkUseMemory`); a program with
  more nodes fails the check. `core/engine.h`, `core/engine.cpp`: the
  arena, the control pool and the parameter stack are only those of `engineUseMemory` (upstream: built-in ones of 1024,
  8192 and 256, `TC_ENGINE_ARENA`, `TC_ENGINE_CTL_POOL`, `engineUseArena`); `Ev` and `ParamVal` moved into the header,
  and `engineMemoryBytes` is `constexpr`; added `engineEventCapacity` and `engineCtlCapacity`. `live/pools.h` sizes them
  from the memory given, in upstream's proportions. The tests' programs are `fake::Prog` (`tests/fakes.h`).
- `core/tree.h`, `core/tree.cpp`: added `Program::reclaimStrings`
  (and the private `markStrings`); `intern` reuses the ids it blanked, except under an open checkpoint.
  `copyTree` from another program drops a note's spelling (it copied the other program's string id).
- `core/scheduler.h`, `core/scheduler.cpp`: a slot keeps the pattern that played before (`fallback`) and
  goes back to it when the current one fails. `fail` takes the whole `Error`, with its node, and `update`
  goes on with the slot in the same call, as Tidal's stream goes back to the pattern before (`Stream.hs`,
  `setPreviousPatternOrSilence`). Added `versions` (`SlotVersions`), `usesVersion` and `errorVersion`.
  `evaluate` reclaims strings and retries when the live program is full. The switch moved from `update` into
  `startNext`; the query, the halving rule and the window's error moved out of `queryWindow` into helpers
  (`query`, `halveWindow`, `windowError`).
- `core/scheduler.h`: a `static_assert` that `kLitSrc` equals `kMaxSrc`. Comments: string ids in `Mapper`, the size
  of the `Scheduler` object, what a full live program does to a slot.
- `core/scheduler.cpp`, `core/scheduler.h`: `hush` empties the rings. It used to leave entries that were already due,
  waiting for the start cap, and those started after it.
- `core/mapping.h`, `core/mapping.cpp`: `synthNumber` is public, for the runtime's bindings.
- `core/tree.h`: comments only, on `copyTree`, `setRanges` (a copied Program shares the table), `stringCount` and the
  size of the node pool.
- `tests/test_scheduler.cpp`: `testLit` reads the new `LitRecord` (no check of `offset`, which is gone).
- Samples and synths in every slot (upstream: d1 to d8 play samples, d9 to d16 MIDI):
  - `core/tree.h`: no `kSampleSlots` (was 8).
  - `core/mapping.h`, `core/mapping.cpp`: the MIDI branch of `map` became the synth branch (same pitch, velocity and
    length). Added `TrackerHost::synthSlots` and `synthName`, `SoundBindings`, `setBindings`, `begin`, `patchToken`,
    and `ignored` in `MapWarnings`. An instrument comes before a loaded patch of the same name, as in SuperDirt. The MIDI controls and `TMod` entries stay; `map` sets none of them,
    and the checker refuses them as controls the Tracker doesn't map. `fallbackInstrument` is asked after the synths, by `map`
    (`findInstrument` no longer asks it), and no longer cached. The name cache replaces the entry unused for longest
    among 8 places; it used to stop taking names when full. `trackerLibIssue` lost its `slot` argument, and the
    texts about MIDI slots went. `sampleToken` shares its rule with `patchToken`.
  - `core/scheduler.h`, `core/scheduler.cpp`: `EntryKind::Synth` in place of `Control`; `Mapper::begin` gets the version;
    `kMaxPendingOffs` is 16 (was 8) and for synth notes; samples have `kMaxSampleOffs` places of their own, and when
    those are full the one started first is released. Synth notes held back by the start cap are played late instead
    of dropped (`capTail_`). `tick` goes by the entry's kind where it went by the slot: the start cap,
    `setSlotPlayers` and the cut of pending noteOffs are about samples only. The round robin covers all slots.
  - `tests/test_mapping.cpp`: `testMidi` replaced by `testSynth`; the MIDI half of `testThroughScheduler` uses two
    synths instead of two channels; `testTrackerCheck` has no slot kinds, and its MIDI cases check that both kinds
    of control pass in d9 and that `midichan` is refused everywhere. `FakeHost` has synths.
  - `tests/test_scheduler.cpp`: the test mapper makes `s "synth"` a synth note. `testPlayback`, `testIdleUpdates`,
    `testNoteStartCap`, `testMono` and `testHushAndErrors` use it in d9 to d12, where those slots were MIDI.
- Chord modifiers (`c'maj'4`, `'i`, `'o`, `'d1`), chords with a patterned part or root (`c'<maj min>'<4 5>`), with a
  number as the root (`0'maj`) and without one (`'maj`). Upstream refused them when the pattern was queried. Worked out
  from Tidal's documentation and source (tidal-core 1.10.1, `Chords.hs` and `ParseBP.hs`, and its tests).
  - `core/tree.h`, `core/tree.cpp`: node kind `MVoiced` with the parts as children, flag `kNoRoot`, limits
    `kMaxChordNotes` and `kMaxChordMods`. `MChord` stays for plain `root'name`. `core/scheduler.h`: a `static_assert`
    on the first limit.
  - `core/parse.cpp`: `chord`, called at a quote after a step or at the start of one. `word` ends at the first quote
    of a chord that has more to it than `root'name`, and a number before a quote is a chord's root. `modifiers`
    takes a flag for the parts of a chord. A word in a sound pattern can no longer have two quotes.
  - `core/render.cpp`: writes them.
  - `core/check.h`, `core/check.cpp`: `ChordMod`, `parseChordMod`; modifiers are checked when evaluating. A chord in a
    range (`c'maj .. e`) is refused; it was read as 0.
  - `core/engine.cpp`: `qChord`, `qChordPart`, `revoice`, `findChord`. `atomOrder` counts such a chord as one step.
- All 134 chord names of Tidal 1.10 (upstream: 21). The names are from Tidal's documentation
  (https://tidalcycles.org/docs/reference/harmony_melody). It gives the notes of only a few chords, so
  Tidal's table was consulted for the others, and for `M7`, `M9`, `M11`, `M13` and the three names of the minor
  major seventh, which the documentation leaves out (tidal-core 1.10.0, `Sound/Tidal/Chords.hs`). Only the names and
  notes were taken; the table here has its own form.
  - `core/engine.cpp`: `kChords` has one row per chord with all its names; `findChord` looks in them. A name that
    doesn't exist gets an error that says it (`noSuchChord`).
  - `core/tree.h`: `kMaxStringLen` is 17 (was 15), for the longest name. Other words keep their limit, `kMaxWordLen`.
  - `core/parse.cpp`: `root'name` of more than 15 characters becomes an `MVoiced`. A word that ends with a quote is an
    error.
- All of Tidal's arp modes (upstream: `up` and `down`). The documentation names them, and their notes
  were worked out from Tidal's source (tidal-core 1.10.1, `UI.hs`).
  - `core/engine.cpp`: `ArpMode`, `kArpModes`, `arpLength`, `arpNote`; `qArp` gets the mode's node, for errors (`noSuchMode`).
  - `core/parse.cpp`: `&` between two letters is part of a word (`up&down`).
  - `core/tree.h`: `kMaxMsg`, the size of an error's text (96 as before).
- A query has an end: `core/engine.h` has `setQueryDeadline`, and `core/engine.cpp` looks at the host's clock (`step`) in
  what `query`, `forCycles` and `qPly` do. `"[~ ~]*1000000000"` or a chord with many patterned modifiers and no notes
  never ended, as no events filled the arena. `core/scheduler.h`: `SchedulerHooks::clockUs`; a query of the scheduler
  has until its notes are due, the lookahead (`kLookaheadUs`).
- `core/check.cpp`: a range between anything but two numbers or notes is refused (`0 .. ~`, `0 .. <3 5>`: the engine
  divided by zero). An octave too large for an int is no longer read as another one (`c4294967301` was `c5`).
- `tests/test_core.cpp`: calls `testLive`, `testVoices`, `testRuntime` and `testServer`.
- Added, not upstream: `tests/fakes.h` (the test host, recorder and voice of the tests below and of `test_scheduler.cpp` and
  `test_mapping.cpp`), `tests/test_live.cpp`, `tests/test_voices.cpp`, `tests/test_runtime.cpp`, `tests/test_server.cpp`,
  `tests/blocks_main.cpp` (the `blocks` tool), `Makefile` at the repo root.
- `core/numfmt.h`, `core/numfmt.cpp`: new, ours. `tc::formatG` is `snprintf("%.*g")` for floats with integer
  arithmetic only (newlib's may call `malloc`). `core/engine.cpp`: `formatVal` and `formatCtl` use `formatG(.., 9)`
  instead of `snprintf("%.9g")`. `tests/test_core.cpp`: calls `testNumfmt` (`tests/test_numfmt.cpp`).
- No `long long` in printf, for newlib-nano (its `%lld` prints `ld`): `core/render.cpp` `Renderer::putRational` writes its
  digits with `Renderer::putDigits` (`core/render.h`), no snprintf. `tests/test_numfmt.cpp`: `scanBadFormat` scans
  `core` and `live` for formats newlib-nano can't do (`ll`, `z`, `j`, `t`, `L`, `%f %e %g %a`) and checks rendered
  numbers beyond 32 bits and negatives.
- `core/engine.cpp` `fnInfo()`: the 256-entry table is caller storage (`kFnInfoBytes`), which `engineUseMemory` fills;
  `FnInfo` moved into `core/engine.h`. Upstream has `static FnInfo table[256]`.
- The Tracker+'s rules: `core/mapping.h`, `core/mapping.cpp`: `trackerCheck` refuses `size`, `delaytime` and `delayfeedback`
  (`isGlobalFx`), and `voices`; a synth note has no controls but its velocity. `core/scheduler.h`, `core/scheduler.cpp`:
  `stop(slot)` ends one slot now (`clearSlot`, shared with `hush`), and `Mapper::commit` returns how many entries it kept,
  so that a mapper can take notes out.
- Follow mode: `core/scheduler.h`, `core/scheduler.cpp`: `Transport`, `setFollow`, `tickFollow`; times on the main loop are ticks
  of the host's sequencer, `play` (was the body of `tick`) turns them into samples, and `restart` begins again after Stop or a
  jump: any step back of the host's position, which steps back at a Play only, and a step of more than a cycle ahead.
  `kTicksPerCycle` is CE's `kTicksInStep` × `kStepsPerBeat` (mtSequencer.h) × Tidal's four beats a cycle. Ticks are 64 bits
  (`Transport::ticks`, the interrupt's position); queued entries keep their low 32 bits, read against the position.
  `core/mapping.h`: `setRate`. `Mapper::restarted`. `tests/test_core.cpp`: calls `testFollow` (`tests/test_follow.cpp`).
- An external clock: `core/scheduler.h`, `core/scheduler.cpp`: `Transport::pulse`; `tickFollow` goes by every pulse and waits for the
  next one (`Now::span`, the ticks a block plays), and keeps the last tempo while the host has none.
- `core/mapping.cpp`: a synth note's velocity is SuperDirt's for a MIDI note, `asInteger((amp * 127).clip(0, 127))` with amp
  × min(gain, 2)^4 (`DirtEventTypes.sc`, SuperCollider's `Event.sc`), times `velocity`: 50 without them. Upstream's MIDI
  notes have 127.
- Shared with `live`: `core/mapping.h`, `core/mapping.cpp`: `fnv1a` and `nameIs` are public, and so is
  `TrackerMapper::kVersions`. `core/tree.h`: `Error::unknownName`, which `core/parse.cpp` sets for an unknown function or
  operator. `core/scheduler.h`: the lookahead and the late limit are named once (`kLookaheadS`, `kLateS`), with upstream's values.
- `tests/test_core.cpp`: `testNodeSize` is `testNodePool`, without the size check that `core/tree.h` asserts.
  `tests/test_scheduler.cpp`, `tests/test_mapping.cpp`: the voice recorder is `fake::RecVoice` (`tests/fakes.h`).
  `testTrackerCheck` checks that the MIDI controls are refused as unmapped, and `voices` and `size` with their reasons.
