# tracker-live: editor, protocol and simulated Tracker

Status: approved 2026-12-18. Updated while planning: a failing pattern now falls
back without a gap, and long sessions are covered (both under Engine changes).
Updated 2026-12-19 to match what was built: colours, completion, recovery, requests
without a reply, chords and `arp`.

Items marked **[decided]** were chosen by Killian. Items marked **[call]** were
filled in by Claude and are open to correction.

## Intent

Write TidalCycles patterns in a nano-style terminal editor on a Mac, press a
key, and have that block start playing on a Polyend Tracker+ over USB. The
sound comes from the Tracker: its `.pti` instruments, its synth engines
(Polyend's and custom ones) and its effects. The Mac is the writing surface.

It is for **improvising**: building up and changing patterns live, with the
player's own instruments and synths close at hand. That favours speed, never
interrupting the sound, and autocomplete for the library.

## Scope

The whole idea is two projects joined by one protocol:

1. **This document:** the editor, the USB protocol, and a simulated Tracker
   that the editor is developed against.
2. **Later, its own design:** the Tracker+ firmware, a port of
   [Tracker Cycles](https://github.com/CyopStudio/tracker-cycles) that speaks
   the same protocol.

This project is done when the editor is fully usable against the simulator.
Nothing here needs a Tracker+ or flashes anything.

### Goals

- Evaluate the block under the cursor with one key.
- Show errors at the exact place in the text. A rejected block never disturbs
  what is already playing.
- Autocomplete instruments, synth patches and Tidal functions, using what the
  connected Tracker reports.
- Load synth patches from code.
- Show which slots are playing, and light up steps as they sound.
- Survive unplugging: no lost text, and reconnect without a restart.

### Non-goals

- Firmware changes, flashing, or sound from the simulator.
- Arranging or exporting finished songs.
- Checking code as you type. Errors appear on evaluation.
- MIDI output to external gear **[decided]**. The engine's MIDI controls
  (`ccn`, `midichan` and so on) are rejected with a clear error.
- Editing on the Tracker's own screen, or USB keyboards plugged into it.
- Windows. Linux will probably work but isn't tested.
- Transferring samples or `.pti` files.

### Anti-goals

These would make it a failure even if everything else worked:

- A mistake in the code, the editor or the cable stops the music.
- A fixed limit of three synths in the editor or protocol **[decided]**.
- Evaluating feels laggy.

## Approaches considered

| Approach | Trade-off |
|---|---|
| **1. Custom Python app with Textual [decided]** | Full control of the screen, quick to change. Needs Python; step highlighting needs custom drawing. |
| 2. Plugin for the micro editor | Mature editing for free, but limited display and a second program to run. |
| 3. Native C++ app | Single fast binary, but most text editing would be written by hand. |

Option 1 was picked because live feedback is the point, and a custom app does
that best. A save-triggered file watcher was also rejected **[decided]**.

## Architecture

```
┌────────────────────────┐   serial protocol    ┌──────────────────────────┐
│ tracker-live (Python)  │◄────────────────────►│ tracker-sim (C++)        │
│  UI · document · link  │  virtual serial port │  protocol · Cycles engine│
└────────────────────────┘                      └──────────────────────────┘
            ▲                                     replaced later, with no
            └── USB serial ──► Tracker+ firmware  editor changes
```

```
tracker-live/
  pyproject.toml
  docs/protocol.md          the protocol, normative for editor and firmware
  src/tracker_live/
    document.py             text -> blocks (no UI, no I/O)
    protocol.py             encode / decode messages (no I/O)
    link.py                 port discovery, requests, reconnecting
    session.py              slot state, library, what was evaluated
    complete.py             autocomplete candidates
    ui/                     Textual app and widgets
  engine/                   Cycles' tidal/core, vendored, plus our changes and the
                            portable parts the firmware will share
  sim/                      tracker-sim
  tests/
```

`document`, `protocol`, `session` and `complete` must be testable without a
terminal or a port.

**Tools [call]:** Python managed by `uv`, pinned to a version Textual supports
(the Mac's default is 3.15, which may be too new); Textual; pyserial; pytest.
The simulator builds with `make` and the installed Apple clang, as C++17 like
the engine.

**Licence [call]:** the engine is GPL-3.0-or-later, so the whole repository is
too. Vendored files keep their headers. `engine/UPSTREAM.md` records commit
`95f6ba071f540d14299ebb8e7f0c740bdf3afb57` and lists every local change.

## The document

Files are ordinary `.tidal` text. Splitting into blocks must match the engine's
`parseFile`:

- A blank line ends a block.
- A line starting in column 0 with `d<digit>`, `setcps`, `hush`, `jumpMod` or
  `jumpIn` starts a new block even without a blank line.
- `--` lines directly above a block belong to it, if a blank line separates them
  from the block before. Otherwise they belong to that earlier block.
- If several blocks use the same `dN`, each can be evaluated on its own, and
  the latest evaluated one plays.

We add one statement, handled by the editor and never sent to the engine:

```haskell
synth 4 "glasspad"
```

It also starts a block in column 0. Synth slots are numbered from 1. An optional
number sets how many voices the synth gets: `synth 4 "glasspad" 3`.
In a file, Cycles' own firmware wouldn't understand this line **[call]**.

## The editor

```
 tracker-live  set1.tidal *                  ● Tracker+  0.55 cps
──────────────────────────────────────────────────────────────────
 setcps 0.55

 synth 4 "glasspad"

 d1 $ s "kick*4"                                       ▶ playing
 d4 $ n "<0 3 7 10>" # s "glasspad"                    ● edited
──────────────────────────────────────────────────────────────────
 1▶ 2· 3· 4● 5· 6· 7· 8· 9· 10· 11· 12· 13· 14· 15· 16·
 d4 ok
 ^E Eval  ^A All  ^T Mute  ^K Hush  ^O Save  ^X Exit  ^G Help
```

### Keys

| Key | Action |
|---|---|
| `^E` | Evaluate the block under the cursor |
| `^A` | Evaluate all (see below) |
| `^T` | Mute / unmute the slot under the cursor |
| `^K` | Hush: stop everything now, no confirmation |
| `Tab` | Accept a completion, otherwise insert two spaces |
| `^P` | Browse instruments and patches; Enter inserts the name |
| `^F` | Find |
| `^Z` / `^Y` | Undo / redo |
| `^C` / `^V` / `^U` | Copy / paste / cut (the line if nothing is selected) |
| `^O` / `^R` | Save / open |
| `^G` | Help |
| `^X` | Exit (`^Q` does the same) |

The main keys were shown to Killian in mockups; the rest are **[call]**. `^A`,
`^E` and `^K` differ from nano's meanings on purpose.

### Behaviour

- **Evaluate** flashes the block: green if accepted, red if rejected. On an
  error the cursor moves to the reported position and the message shows in the
  status line. If the cursor has moved to another block since, the error is
  marked but the cursor stays put **[call]**.
- **Evaluate all** sends the tempo, then the synth loads, waits for them to
  finish, then sends the last block for each `dN`. Synths that already have the
  right patch and voice count are skipped, so it doesn't cut them mid-set. `^E`
  on a `synth` line always reloads. If a load fails, the rest still goes ahead
  and the failure is shown **[call]**.
- **Colours** are only the terminal's own: its default ones and its named ones, so
  they follow its theme. With `NO_COLOR` the shapes (reverse, bold, underline) tell
  things apart.
- **Between blocks**, `^E` uses the block directly above the cursor **[call]**.
- **Slot markers** at the right edge of a block's first line:
  `▶ playing`, `… queued` (accepted, starts at the next cycle), `● edited`
  (playing an older version of this text), `muted`, `error`. They are hidden before they would cover code.
- **The line of slots**, between the text and the message line, shows every slot
  that `hello` reports, also if its block is out of sight or was deleted
  **[decided]**: `▶` playing, `…` queued, `●` edited, `■` muted, `!` error,
  `·` nothing. It takes its states from the markers; a slot with several shows
  the first of error, muted, queued, playing, edited. In a narrow window the
  slots with nothing in them go first; if that isn't enough, it ends with `…`
  and keeps errors and what plays the longest. Without a Tracker it says that
  the slots are unknown. A window of less than 8 lines has no room for it.
- **New versions start at the next cycle**, as in Tidal, or when `jumpMod` /
  `jumpIn` says. The old version plays, and stays lit, until then **[call]**.
- **Lit steps:** the parts of a pattern that are sounding are highlighted, up to
  four per note. Lagging the sound by up to 100 ms is fine **[call]**. This
  stops for a block once it is edited, until it is evaluated again.
- **Autocomplete** opens while typing:
  - inside `s "..."` / `sound "..."`: instruments and patches in synth slots;
  - inside `synth N "..."`: every patch on the card;
  - behind a chord's quote (`c'`): chord names, with their notes;
  - inside `arp "..."`: the modes;
  - elsewhere: Tidal functions and controls.

  Only typing opens it. Up and Down choose, Tab inserts, Escape closes. It never
  blocks typing, and Enter always inserts a new line **[call]**.
- **Saving** writes to a temporary file and renames it. Unsaved text is also
  kept in a recovery file. If the editor ended without saving, the next one that
  opens the same document asks whether to recover the text. Yes puts it in the
  editor, where `^Z` brings the file's text back. No deletes it. Escape keeps it
  for the next time.
- **Exit** asks about unsaved changes. If something is playing it asks whether
  to stop the music or leave it playing **[call]**.

### Starting it

```
tracker-live [file]              find a Tracker and open the file
tracker-live --port PATH [file]  use this port
tracker-live --sim [file]        start the simulator and connect to it
```

With no Tracker the editor still opens and keeps looking for one.

## The protocol

`docs/protocol.md` holds the full definition. This section fixes its shape.

It extends the line-based console in Polyend's Tracker CE firmware: USB CDC
serial, and every device line meant for the host starts with `@`. Any other
line is log output and is ignored.

**Requests** carry a host-chosen number. A request with a body gives its length
in bytes, followed by exactly that many bytes:

```
> 17 eval 34\n
> d4 $ n "<0 3 7 10>" # s "glasspad"
< @17 ok slot=4 hash=9c1f02aa
< @18 err code=check pos=5:9 msg="unknown function 'fats'"
```

**Events** are sent without being asked, as `@! <type> ...`.

| Request | Purpose |
|---|---|
| `hello <protocol version>` | Device, firmware, protocol version, limits (patterns, sample tracks, synth slots, most voices per synth, largest body) |
| `list instruments` | Index, kind, slice count, `s` name |
| `list synths` | Each synth slot: engine, patch, `s` name, voices |
| `list patches` | Every patch on the card, with engine |
| `list functions` | Tidal functions and controls, with type signatures |
| `eval <len>` | One block (a `dN`, `jumpMod`, `jumpIn` or `setcps` statement) |
| `silence <slot>` | Stop one slot |
| `mute <slot> on\|off`, `unmute` | Mute one, unmute all |
| `hush` | Stop everything now |
| `synth <slot> <voices> <len>` | Load a patch by name; 0 voices keeps the slot's current count |
| `status` | Tempo, load, and each pattern's state, with separate hashes for the playing and queued versions |
| `lit on\|off` | Turn step events on or off |

| Event | Meaning |
|---|---|
| `lit` | Steps that sounded: slot, hash, text ranges, start and length on the device clock |
| `slot` | A slot changed state, including errors while playing |
| `synth` | A patch load finished or failed |
| `library` | Instruments or synths changed: fetch the lists again |
| `warn` | For example, an unknown sound name or dropped synth notes |

Rules:

- **No fixed synth count.** The editor uses whatever `hello` reports.
- **Lists** send one line per item and end with a final `ok`.
- **Names** are quoted, with escapes for quotes, backslashes and control
  characters. Text is UTF-8; positions and lengths are in bytes, and the editor
  converts them to characters.
- **Hashes** are 32-bit FNV-1a of the exact body sent. They let the editor match
  a playing slot with its text after reconnecting.
- **Bad input** gets an `err` and never stops playback. A bad length or a
  timeout mid-body discards input until the line has been quiet for 200 ms.
- **Priority:** replies come first. `lit` events may be dropped under load,
  replies may not.
- **`lit` is batched**, at most 20 messages a second. Each carries the device
  time it was sent, so the editor can time how long steps stay lit.
- **Different protocol versions:** the editor says so and doesn't evaluate.

### Samples and synths in patterns

Any of `d1` to `d16` can play samples, synths or a mix **[decided]**.

```haskell
d4 $ n "<c'min7 f'min7>" # s "syn1"       -- by slot
d12 $ n "0 3 7" # s "glasspad"            -- by the patch loaded in a slot
d5 $ n "0*8" # s "syn2" # macro1 (range 0.2 0.8 sine)
```

**Names**
- Names follow Cycles' `sampleToken`: lower case, at most 15 characters, letters,
  digits, `-`, `_` and `.` kept, anything else becomes `_`.
- If a name matches both an instrument and a patch, the instrument wins and the
  editor shows a warning. `synN` always works **[call]**. Without a patch loaded
  there it is silent, and the editor says to evaluate its `synth` line.
- `synth N "name"` uses the same shortened name. If two engines have a patch
  with that name, `"engine/name"` picks one **[call]**.
- A patch name is tied to its synth slot when the block is evaluated. If another
  patch is later loaded there, the pattern carries on with the new one
  **[call]**. The old name is unknown the next time the block is evaluated.

**Controls on synths**
- `gain`, `pan`, `room`, `delay` and `macro1` to `macro6` work. Macros take 0 to
  1, matching the six Tracker CE defines per synth.
- They affect the whole synth, not single notes, so two patterns on one synth
  share them and the latest value wins.
- Other sound controls (`cutoff`, `crush` and so on) on a synth, or macros on a
  sample, are ignored with a `warn`. The note still plays **[call]**.

**Synth voices**
- There is no fixed total across synths **[decided]**. Tracker CE's total of 8 is
  a software setting; the real limit is processor time.
- Each synth slot has its own maximum, so a chord on one synth doesn't use up
  another's voices. Today's engine format allows at most 8 per synth. Without a
  number, a new slot gets 4, or the engine's maximum if that is lower **[call]**.
- A slot that reaches its maximum drops its own oldest note and sends a `warn`.
- When the device runs short of processor time, it drops the oldest note of
  whichever synth has the most sounding, and sends a `warn`. A one-note bass is
  therefore the last to go **[call]**.
- Loading a patch silences only that synth slot. Patterns keep running and are
  heard again when the load finishes.

**Sample tracks**
- The Tracker+ firmware has 8 sample tracks today, but 16 patterns may all want
  samples. A pattern keeps using the same track where it can, borrows a free one
  otherwise, and takes the one with the oldest note as a last resort, with a
  `warn` **[call]**. Evaluation is never refused for lack of tracks.
- Whether the firmware can go past 8 is a question for its own design. The
  editor only uses the number `hello` reports.

## The simulated Tracker

`tracker-sim` runs the real Cycles parser, checker and scheduler, so code it
rejects should also be rejected by the hardware. It opens a virtual serial port
and prints its path. It makes no sound.

- **Project:** reads a text file listing instruments, patches, and the numbers
  of sample tracks and synth slots. The default has 8 of each, to keep the
  editor honest about not assuming three. It can't measure the Tracker's
  processor, so a setting says how many synth notes it can sound at once before
  it drops some (default 24, a placeholder and not a prediction).
- **Note log:** `--notes` prints each note as it would play: time, slot, sound,
  pitch and settings. This is how pattern behaviour is checked without sound.
- **Trouble on demand:** options for slow replies, dropped connections, slow or
  failing patch loads, log noise between messages, and an older protocol.

### Engine changes

Small additions to the vendored engine, written so the firmware can reuse them:

1. **Source ranges.** The engine doesn't record where things are in the text.
   Type errors only name a tree node, and so do sounding steps. The parser must
   record a range for every node that either can refer to. Kept outside `Node`,
   which must stay 16 bytes. The steps kept per note go from two to four.
2. **Bad patterns never silence a slot.** Some mistakes, such as the mistyped
   chord `c'mni7`, pass the checks and only fail when played; today that stops
   the pattern. Two safeguards **[call]**:
   - before replying `ok`, query a short stretch of the new pattern and reject
     it if that fails, at a position if one is known;
   - keep the last version that played successfully. If the new one fails later,
     carry on with the old one from that point, without a gap, and send a `slot`
     event with the error. Notes are prepared about 250 ms ahead, which leaves
     time to switch.
3. **Samples or synths in every pattern.** Remove the split where `d1`-`d8` are
   samples and `d9`-`d16` are MIDI, add a synth instrument kind, and assign
   sample tracks as described above.
4. **Macro controls.** `macro1` to `macro6`.
5. **Synth polyphony.** Synth notes follow the slot's voice count, not the limit
   of three voices per sample track.
6. **Long sessions.** The engine keeps every distinct name and chord it has seen,
   up to 256, and then refuses new ones. It must reuse the space of names no
   longer playing.
7. **Chords and `arp` as in Tidal.** All its chord names, the modifiers
   (`c'maj'4`, `'i`, `'o`, `'d1`, also patterned: `c'<maj min>'<4 5>`) and all
   `arp` modes. Cycles has 21 names, no modifiers, and the modes `up` and `down`.
   Worked out from Tidal's documentation and source.
8. **No endless work.** A query that takes too many steps ends with an error.

Cycles' existing tests for the parts we vendor must keep passing, except those
that test the MIDI split, which are changed to match and listed in
`UPSTREAM.md`.

## When things go wrong

| Situation | What happens |
|---|---|
| Code rejected | Error at its position. The old pattern keeps playing. |
| Pattern fails while playing | It returns to the last working version and shows the error. |
| Cable unplugged | Status shows disconnected. Editing continues. The editor retries every second. |
| Reconnected | Runs `hello`, the lists and `status`, then matches slots by hash. Nothing is re-evaluated automatically. |
| Tracker restarted | Slots show as stopped. `^A` brings the set back. |
| No reply within 2 s | The request is reported as failed, not retried. `status` is fetched to find out what happened. Only `status` and the lists, which change nothing, are asked for again: one at a time, with pauses. Until the `status` is known, the line of slots says that they are unknown. |
| Patch load fails | The slot keeps its previous patch if possible. The error is shown. |
| Editor crashes | Text is in the recovery file. The Tracker keeps playing. |

Patch loads reply at once and finish with a `synth` event, so the 2 s limit
doesn't apply to them.

## Testing

- **Unit tests** for block splitting, the protocol, positions with non-ASCII
  text, completion and slot state.
- **Agreement test:** the editor's block splitting and the engine's give the
  same blocks for a shared set of files.
- **Protocol tests** against the real simulator, including malformed and
  truncated input.
- **Screen tests** with Textual's test driver for each key and each row of the
  table above.
- **Engine tests:** Cycles' own, plus new ones for the changes above.
- **End to end:** a test for each point below, one for every example in the README,
  and a soak test (`tests/soak.py`) that does everything at random and checks the
  text, the slots, the notes and the memory.

### Done means

1. `tracker-live --sim` opens, and a block typed and evaluated with `^E` shows
   as playing and appears in the note log.
2. A mistake puts the cursor on the error while the previous version plays on.
3. `d1 $ n "c'mni7" # s "syn1"` never silences what `d1` was playing.
4. Instruments and patches complete by name, and `synth 4 "..."` works.
5. Steps light up within 100 ms of the note log.
6. Killing and restarting the simulator loses no text and reconnects.
7. On the simulator, the time from `^E` to the reply is under 50 ms.

## Known risks

- **Highlighting inside Textual's editor component** may need to go below its
  public API. Try this early. If it fights back, the fallback is highlighting
  whole blocks.
- **`^` keys and terminals:** some terminals intercept certain keys. Check
  Terminal.app, iTerm2 and Ghostty early.
- **Keeping the last working version** uses engine memory. Cycles' program holds
  4096 nodes for everything; it may need to grow.
- **How many synth notes the Tracker+ can really play is unknown** and depends on
  the engines. For the firmware design: CE gives all synths about 2.1 ms of each
  2.9 ms audio block, and silences every synth for about 93 ms when they exceed
  it. That breaks our anti-goal, so the firmware must drop notes before reaching
  that point. Older custom engines may use processor time even when silent.
- **The real firmware may not keep up** with everything here, especially `lit`.
  That's why it can be turned off and dropped.

## Left to the builder

Module internals, exact field spelling in `docs/protocol.md`, colours, the
project file format for the simulator, and the order of work, except that the
highlighting risk should be tried early.
