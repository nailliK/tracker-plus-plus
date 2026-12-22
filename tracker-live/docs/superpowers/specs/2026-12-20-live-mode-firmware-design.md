# Live mode in the Tracker+ firmware: design

Date: 2026-12-20. Status: draft for the user's approval.

## Intent

The tracker-live editor on the Mac already plays Tidal patterns on a simulated Tracker. This design puts the
real thing on the user's Tracker+: the pattern engine runs inside their own firmware, **mtplus** (Polyend's
Tracker CE plus mods, 12 synth slots, a 32-voice synth total), as one more mod, called **Live mode**.

The user live codes on the Mac and listens to the Tracker. Their hands stay on the Tracker's normal sample,
instrument, synth and mixer screens, tweaking sounds while the patterns play. The Tracker is the sound box
and the clock; the Mac is the keyboard and the screen.

**Success:** the editor connects to the Tracker+ over USB as it does to the simulator; patterns play the
project's samples and synths in time with the Tracker's tempo and transport; the Tracker never hangs,
crackles or loses the project because of Live mode; and the user can tweak any instrument while it plays.

## Goals

1. Live mode is a mod in mtplus, built in like the others, and switched on and off on its own screen.
2. While it is on, the Tracker's song is silent but unchanged; `d1` to `d16` play on tracks 1 to 16, with
   the project's samples and its 12 synths.
3. Patterns follow the Tracker: the project's tempo (one cycle is one bar of 4 beats), Play and Stop, and bar
   lines.
4. The editor talks to it with the existing protocol (docs/protocol.md) over the USB serial port, with
   only the changes listed under "Protocol changes".
5. Its screen on the Tracker shows state only: on or off, connection, tempo, and each pattern's state.

## Non-goals

- **No loading of synths or patches from code.** Live mode plays what the project has; the user sets synths
  up on the Tracker. (Claude's call; recorded as the user's without their words. Open: 2026-12-22.)
- No external MIDI clock, no MIDI notes in or out. The user said "It's not likely that I'll be using MIDI at all" (2026-12-19); external clock was built anyway (Task 17).
- No more than one sound at a time per sample track, and no samples on MIDI tracks (the Tracker can't).
- No editing on the Tracker, and no controls on its pads or buttons for Live mode beyond the on/off switch.
- Not the "render N cycles to a Tracker project" feature. That is a later design.
- No change to how the firmware behaves while Live mode is off.

## Anti-goals: a failure even if it works

- The Tracker hangs, reboots or corrupts the card or project.
- Audio crackles or synths cut out because Live mode took processor time.
- Saving the project writes anything Live mode did that the user didn't do by hand.
- Live mode makes the firmware worse for other mods or for normal use while it is off.

## Decided during the design

The user's own words for these weren't recorded, so they are Claude's reading of the design talk, not quotes.

- Built into mtplus, not a separate firmware; the engine runs on the Tracker. (Mac-computed notes was the
  alternative; see Approaches.)
- Either/or: while live coding, the song's tracks are never used.
- Tempo and play/stop come from the Tracker.
- Hands on the normal screens; nothing to play on the Tracker itself.
- The project's synths and instruments are used as they are; changes by hand are the project's, as always.
- `dN` plays on track N. Sample tracks play one sound at a time; synths have the voices the project gives them.
- The serial port is included in release builds and is turned on by the `/.develop` file, as today's
  developer console.
- Up to 2 MB is taken from sample memory (`SAMPLE_MEMORY_SIZE`), as much as the engine measures on ARM.
  mtplus's CLAUDE.md asks for the user's OK for that; it was given on 2026-12-20.
- Synth voices are the user's to manage: Live mode adds no limits on them. (From the user's "on tracker+ you can still play synths on midi tracks, and play more than 8 notes simultaneously", 2026-12-19.)
- Licence: the user grants the same additional permission for their tracker-live code that Tracker Cycles
  grants for its engine, so it can be linked with Polyend's CE code (see Licence).

## Approaches considered

1. **The engine runs on the Tracker (chosen).** The editor sends code; the Tracker parses, schedules and
   plays it. The editor, protocol and tests carry over; the music doesn't depend on USB timing. Costs: about
   1 MB of memory, its own stack, and the firmware's strict rules on timing and memory.
2. **The Mac runs the engine and streams timed notes.** A small firmware mod plays notes sent about 250 ms
   ahead and reports the bar position. No memory or stack risk, but USB hiccups are heard, and the editor
   and protocol need rebuilding. Rejected: the user prefers the engine on the Tracker if it fits.
3. **Merge Tracker Cycles' firmware.** Rejected: it was built for the original Tracker (no synths, three
   synth slots in CE then), and its base is too far from mtplus.

## Facts found in mtplus (read-only, 2026-12-20)

File and line references are to mtplus at `341eb96` (branch `modular`) unless they name tracker-live (L)
or Tracker Cycles (TC). They will drift: the implementer re-reads them.

- **Audio interrupt:** `TrackerImpl::updateAudioBuffers` runs `midiUpdate()`, `sequencer.tick()`,
  `engine.update()`, `engine.updateAudioBuffers` (`core/source/Tracker.cpp:212-246`). The Tracker+ runs at
  44,100 Hz (`:229-232`). The engine assumes the original Tracker's 750000/17 Hz (L `runtime.cpp:17`,
  `engine/core/scheduler.cpp:99`).
- **Sequencer clock:** 1 step = 576 ticks, 16 steps a bar of 4 beats = 9,216 ticks (`mtSequencer.h:958-964`).
  `timerTicks` counts from `play()` (`mtSequencer.cpp:1515`, `:280`); `isPlay()` (`:2754`);
  `getCurrentTempo()` (`:2658-2679`). Play, Stop and Continue can happen inside the interrupt (MIDI Start/Stop).
- **Song notes start** in `play_microStep` after `if (isTrackEngineMuted(row)) return;`
  (`mtSequencer.cpp:474-477`); the clock and pattern preload run before it.
- **Notes:** samples through `instrumentPlayer[track].noteOn(...)` with per-note `mod*` calls
  (`mtAudioEngine.h:277-318`), one sound per track; synths through `sendMidiNoteOn(note, velo, part + 1,
  true)` (`mtMidi.cpp:709-720`). The synth voice total and per-synth limit are `kSynthMaxVoices` and
  `kSynthMaxPartVoices` (`config.h:32-33`, set in `my-settings.h`). Over its time budget, `PolySynth::update`
  silences all synths for 32 blocks.
- **Serial:** the CDC port exists (`platforms/imx/usb/virtual_com.c`), but only builds with
  `ENABLE_DEV_CONSOLE`, which no release build has. The console owns its input (commands `ping`, `storage`,
  `flash`, `reboot`, `help`, replies starting with `@`) and log output (`DevConsole.cpp`). Input arrives in
  512-byte packets, read once per main-loop pass; the next packet is accepted only after the last was taken,
  so nothing is lost. While the host holds the port open, the device postpones USB re-enumeration (storage
  mode, USB audio mode changes).
- **Memory now:** SDRAM 352,176 B free, 96 KB above its floor; DTCM 880 B above its floor; ITCM 31.5 KB free;
  one 20,480 B stack for the main loop and all interrupts, of which the main loop uses about 7 to 8 KB; the
  rigs fail a build above 12,288 B. No heap for mods.
- **Engine needs** (L `docs/firmware-notes.md`): `Runtime` about 1 MB (measured on 64-bit; smaller on ARM);
  12 KB touched in every audio block; 64 KB of source ranges; deepest stack seen 21 KB; `snprintf("%g")` may
  allocate; queries have no time limit in `update()`.
- **Screens:** `Interface::modules[14]` has no free slot (`interface.cpp:60-76`); mods add pages to CE
  screens or a mode of their own (Visualizer: Shift+Pattern). Display limits in mtplus's CLAUDE.md.
- **Tests:** the emulator rigs (`tools/emu`, `tools/run_tests.py`) start the firmware as the unit does and
  can test hooks, memory placement, stack depth and screens; none models USB serial.

## Design

### Parts

| Part | Where | What |
|---|---|---|
| Engine | `core/mods/live/engine/` | tracker-live's `engine/core` and `engine/live`, copied in with their licence files, changed as below |
| Host | `core/mods/live/host*` | the engine's `LiveHost`: starts and stops notes, reports finished samples, reads the clock |
| Port | `core/mods/live/port*` and DevConsole | shares the serial port between the live protocol and the console |
| Screen | `core/mods/live/screen*` | Live mode's screen |
| Mod | `modsRegistry`, `modsBuild.h` (`MT_HAS_LIVE`), `mods.h` | registration, switch, `update()` |
| Editor | tracker-live | the protocol changes below, and what it shows for them |

The engine is copied, not shared by a git submodule: mtplus builds and merges on its own, and its scripts
know nothing of tracker-live. The copy names its tracker-live commit in a `SOURCE` file, and a script in
tracker-live refreshes it.

### Switching on and off

- Live mode is a device-wide mod (like Templates), switched in Config → Mods; when it is not switched on,
  nothing of it runs and its memory is unused.
- Its screen is reached with a button of its own on the Pattern screen, on one of the later pages of the bottom bar
  (**More**), not with a button combo. (User, 2026-12-21; replaces "Shift + a button".) It is shown only while the mod is
  switched on. The user approves its place with the screen mockups.
- On its screen, one control turns **Live** on and off. Turning it on stops the song's notes that are sounding
  (`stopAllOpenNotes()` from the main loop), silences the song (a flag read beside `mtSequencer.cpp:476`), and
  starts the engine. Turning it off stops every live note, hushes the engine and lets the song play again.
  The Tracker's transport is not touched either way.
- Live is off after every power-on and after opening a project. It is never saved.
- The serial port works whenever `/.develop` exists. With Live off, the device answers `hello` and refuses
  everything else with a new `err code=off` (see Protocol changes), so the editor can say "Live mode is off on
  the Tracker".

### Clock and transport

The engine gains a **follow mode**: instead of its own free-running clock, the host gives it the sequencer's
position every audio block.

- **Position:** in the interrupt, right after `sequencer.tick()`, the host reads `timerTicks` and `isPlay()`
  and passes the cycle position `(timerTicks - t0) / 9216` to the engine. `t0` is the tick of the first bar
  line at or after Play: from Play at the start, that is the start; from a song position or a selection, it is
  the next multiple of 16 steps from the pattern's start. Patterns come in at that bar.
- **Tempo:** cps = project tempo in BPM / 240, read with `getCurrentTempo()`. A change takes effect within the
  engine's lookahead, not instantly; the engine's scheduler is changed so that it plans in cycles and maps them
  to time with the current position, so that a tempo change never makes notes late or doubled.
- **`setcps` from the editor** sets the project's tempo (as turning the tempo knob would, so it is the user's
  edit and is saved like one) and answers with the cps in force.
- **Stop:** every live note stops, synths get note-offs, and the engine forgets what it had queued. Patterns
  stay loaded and start again at the next Play. **Play:** they start at `t0`.
- **End of the song:** in Song mode without loop the Tracker stops when the silent song ends, and Live mode
  stops with it. The user page says to live code in Pattern mode, which loops. *(Builder's call, recorded.)*
- **Swing** is ignored: live notes fall on straight time. **Tempo FX** on the song can't happen, as song steps
  don't run.
- **Sample rate:** the engine's rate becomes 44,100 Hz on the Tracker+.

The simulator gets the same follow mode with a fake transport (`--transport`), so the editor and its tests
see play and stop.

### Sounds: `dN` is track N

`d1` to `d16` play on the Tracker's tracks 1 to 16, always the same one. (User, 2026-12-20.) The track's
mixer settings, mute and solo therefore apply to its pattern, as they would to the song.

- **Tracks 1 to 8 are sample tracks.** Each plays one sound at a time: a new note cuts the last one, as in the
  Tracker's own patterns. They can also play a synth, through the same path the sequencer uses for a synth
  instrument on a sample track. A chord with samples plays only its first note, and the device sends a `warn`
  once ("a sample track plays one note at a time"). *(Builder's call, recorded.)*
- **Tracks 9 to 16 are MIDI tracks.** Their patterns play synths only, chords included. A sample there is
  refused with a `warn`, as the Tracker itself can't play it. They exist only when the project's track mode is
  12 or 16; in 8-track mode `d9` to `d16` are refused with `err code=range` and the reason, and in 12-track mode
  `d13` to `d16` are.
- **Synths:** notes go to the synth's slot with `sendMidiNoteOn`, as the sequencer sends them. Each synth has
  the voices the project gives it (its polyphony on the synth screen, from the shared total in
  `my-settings.h`), and when they are all in use it takes the oldest, as it does for the song. Several tracks
  playing one synth share its voices, its level and its pan. Live mode doesn't change voice counts; the user
  sets them on the Tracker. The engine's own synth budget is switched off on the device, since each synth
  already limits itself.
- **Mute and solo:** a live note is not started on a track that the Tracker shows as muted (the sample and the
  MIDI tracks have separate mute arrays). A synth note still sounding when its track is muted gets its
  note-off, as the sequencer does for the song.
- **Synth overload:** if the firmware silences its synths because they took too long, the device sends a
  `warn`, so the editor can say why they went quiet. Live mode sets no limits of its own on synth voices.
- **Effects:** pattern controls that change global reverb or delay (`TMod::RevSize`, `DelayTime`, `DelayFb`)
  are refused with a warning: they are project data. Other per-note controls are passed to CE's `mod*` calls
  where it has them (samples) and refused with a warning otherwise, as the engine does now.
- **Pads and MIDI-in notes** of the user still play while Live mode is on, on the track they pick; that is
  accepted.
- **Finished samples:** the host watches each sample track's playing state after `engine.update()` and reports
  `finished` from the main loop, as the engine requires.
- **Nothing is ever saved by Live mode.** It changes no project data, except the tempo through `setcps`.

The engine's mapper and voice pool become much simpler on the device: a pattern's track is its number, and
borrowing tracks is switched off. The simulator gets the same mode, so the editor's tests see it.

### Memory and stack

- The engine's memory (estimated at 1 to 1.25 MB, measured on ARM by the implementer, at most 2 MB) is taken from
  `SAMPLE_MEMORY_SIZE` and placed in SDRAM as raw bytes with placement `new` at start, never with static
  constructors (`MT_SDRAM`; PAST_FAILURES: Arp Fill 1.0).
- The 12 KB the interrupt touches stays in SDRAM unless measurement shows the cache misses cost too much;
  then the implementer proposes ITCM or a smaller structure.
- **Own stack:** every engine call from the main loop (receiving, parsing, `trial`, `update()` with its
  queries) runs on a separate 32 KB stack in SDRAM, switched with the process stack pointer (PSP); interrupts
  stay on the main stack. A guard (an MPU region, or a painted area checked after each call) turns an overflow
  into a stopped engine with an error, never a hang. **This is built and measured first, on the rig and on the
  device, before the rest.**
- **No heap:** the engine's `snprintf("%g")` and `%.9g` are replaced by integer formatting.
- **Time:** `update()` gets a time budget per main-loop pass (the scheduler already supports one); queries
  that don't fit continue in the next pass. The longest main-loop gap and the audio interrupt's load are
  measured with Live mode playing 16 patterns.

### Serial port

- `ENABLE_DEV_CONSOLE` becomes part of release builds, still turned on only by `/.develop`. Its 4 KB output
  ring moves from DTCM to SDRAM if DTCM has no room.
- **Sharing:** one reader takes all input. Lines that start with a digit (the protocol's request numbers)
  and their bodies go to the live server; all other lines go to the console as now. One writer sends output in
  whole lines only: live replies and events, console replies, and log text only up to a line break, so a line
  of one never cuts into the other.
- **Storage mode and USB mode changes:** before re-enumerating, the device sends a new event `bye` and the
  editor closes the port, so the change isn't postponed; the editor reconnects afterwards, as after a restart.
- The USB IDs in docs/protocol.md are checked against the Tracker+'s descriptor and corrected if needed.

### Screen

State only, in CE's look, within the display limits:

- Live: On or Off (the one control), connection (editor connected or not), tempo and play/stop.
- Sixteen pattern rows: `d1` to `d16`, each playing, waiting, muted, failed or empty, with the instrument or
  synth it plays last.
- Memory and processor load of the engine, small.

Mockups (SVG, 800 × 480) and a user page `docs/mods/live.md` as mtplus's CLAUDE.md requires.

### Protocol changes

The protocol version goes up by one; the editor and simulator change with it.

- `hello` reply: `tracks` becomes the project's track count (8, 12 or 16), with the new `voicetotal` (the
  synth voice total) and `live` (`on` or `off`). `list synths` gives each synth's voices as the project sets them.
- A new event `tracks` when the project's track mode or a synth's voices change.
- `status` reply and a new event `transport`: `play=0|1` and the cycle position.
- `synth N ...` is answered with `err code=unsupported` by the Tracker; the editor shows "Live mode plays the
  project's synths; set them up on the Tracker." The simulator keeps loading synths, behind an option, so the
  editor's tests of it stay.
- `err code=off` while Live is off; the event `live` when it is switched on or off on the Tracker.
- `bye` before the device re-enumerates.
- `setcps` changes the project's tempo; the reply carries the new cps.

### The editor

- Header: the Tracker's transport (`▶` or `■`) next to the tempo; "Live mode is off on the Tracker" while it is.
- While the Tracker is stopped, evaluating works: patterns wait for Play, shown as waiting.
- Recognises the Tracker+ by its USB IDs and connects without `--port`.
- Its README gains a section on the Tracker+: `/.develop`, Config → Mods, the Live screen.

### Licence

- tracker-live's own code gets the same additional permission as Tracker Cycles' engine (`engine/LICENSE`),
  extended to the whole repository, granted by the user as its author.
- In mtplus, `core/mods/live/` carries the GPL text and both permissions, and NOTICE.md names it. Polyend's
  licence stays as it is for the rest. (Not legal advice; the user accepted this on 2026-12-20.)

## Building it: order and checks

1. **Stack and memory first:** the engine linked into mtplus, its memory in SDRAM, its own stack with a guard,
   one hard-coded pattern parsed and queried at start. Measured on the rig and then on the device by the user
   (heap, stack, boot). Nothing else starts until this works on the device.
2. Clock follow mode in the engine and simulator, with tests against a fake sequencer.
3. Host: notes on sample tracks and synths, finished samples, silencing the song; tests on the rig.
4. Serial sharing, protocol changes, editor changes.
5. Screen and user page.
6. Device ladder, for the user: one pattern; 16 patterns; synth chords at the voice total; tempo changes;
   Play/Stop/Continue; tweaking an instrument while it plays; storage mode with the editor connected; a
   pulled cable; an hour of playing.

mtplus's own rules apply throughout: its CLAUDE.md (interrupt, memory, display, tests, merging into
`modular`, releases), and `tools/run_tests.py --tier release` before every device test. Another session works in
the firmware's own working tree. Live mode never shares it (user, 2026-12-20): the work happens in a git
worktree of its own, on a `live` branch from `modular`, outside that folder, with its own build output and test
runs. When Live mode is ready, it goes into `modular` by the merge steps in mtplus's CLAUDE.md, at a time
the user picks.

## Risks

1. **Stack:** 21 KB of recursion against a shared 20 KB stack. The separate stack is new to this firmware.
2. **Clock:** the engine has never followed an outside clock; the scheduler change is the largest engine change.
3. **Processor time** of queries and of the interrupt hook on the Tracker+ is unmeasured; synth overload
   silences every synth for 93 ms.
4. **Memory:** up to 2 MB taken from samples; SDRAM's cache is shared with audio.
5. **Serial:** the console's port has never carried a protocol; no rig models USB.
6. **Merging:** mtplus changes daily, and CE merges touch the sequencer and audio engine this hooks into.

## Open for the builder

- The exact button for the screen (with the user, at the mockups).
- Synth macros from patterns: whether `engine.seqSynthFx` or `refreshSynthInstrumentParams` is the right
  path, or leave them out.
- Where the 12 KB hot state lives, after measuring.
- Whether `TC_EVENT_SRC` costs too much memory on ARM (lit words need it).
- The line references above are from `341eb96`; `modular` has moved on (`658b786` on 2026-12-20).
- How the rigs run on this Mac: `tools/emu/cpu_limit.py` has no macOS branch.
