# tracker-live

A small text editor for the terminal, for playing [TidalCycles](https://tidalcycles.org) patterns live on a Polyend
Tracker+ over USB. You write a pattern, press a key, and it plays. Change it and press the key again: the new version
takes over at the next cycle. A mistake in the text never stops what is playing.

To hear it you need a Tracker+ with this repository's firmware: see [On the Tracker+](#on-the-tracker). Without one, the
editor plays a simulated Tracker, which follows your patterns, with lit steps and all, but makes no sound.

You don't need to install TidalCycles, Haskell or SuperCollider.

## Install and start

You need a Mac, [uv](https://docs.astral.sh/uv/) (it fetches the right Python) and Apple's command line tools
(`xcode-select --install`). Then, in this folder:

```sh
make
uv run tracker-live --sim
```

`make` builds the simulated Tracker and tests the pattern engine; it is needed once, and again after a change to them.
Type this:

```haskell
d1 $ sound "bd_01*4"
```

Press `^E`, which is Ctrl and E. At the next cycle `▶ playing` appears beside the line, and `bd_01` lights up whenever it
would sound. Now change the `4` to an `8` and press `^E` again. `^K` stops everything, and `^X` leaves: the music stops with it.

| Start with | |
|---|---|
| `uv run tracker-live --sim set1.tidal` | open a file, or begin a new one with that name |
| `uv run tracker-live set1.tidal` | play on a Tracker+ in Live mode, which it finds by itself |
| `uv run tracker-live --port PATH set1.tidal` | use this serial port |

A name without a full path counts from the folder you are in. If that leads to a folder that doesn't exist, the editor says so
and starts without a file.

To start it in the folder where your sets are, say where tracker-live is, with the path of this folder: the
`tracker-live` folder of the firmware's repository. If you cloned the repository into your home folder as `mtplus`:

```sh
uv run --project ~/mtplus/tracker-live tracker-live --sim set1.tidal
```

## Blocks

A block is one pattern, on one line or several. A blank line ends it, and so does a line that begins with `d1`, `d2` and
so on. There are 16 pattern slots, `d1` to `d16`. If several blocks use the same slot, the one you evaluated last plays.

```haskell
setcps 0.6

d1 $ sound "bd_01*4"

d2 $ sound "~ sn_01"
  # room 0.2

-- comments begin with two dashes
d3 $ every 4 (fast 2) $ sound "hh_closed*8"
  # gain "0.7 1"
```

`setcps` is the tempo in cycles per second. It is a block too, and does nothing until you evaluate it.

## Keys

| Key | What it does |
|---|---|
| `^E` | Evaluate the block under the cursor |
| `^A` | Evaluate all: the tempo, the synths, then the last block of each dN |
| `^T` | Mute / unmute the slot under the cursor |
| `^K` | Hush: stop everything now, no confirmation |
| `Tab` | Accept a completion, otherwise indent to the next tab stop |
| `^P` | Browse instruments and patches; Enter inserts the name |
| `^F` | Find; Enter goes to the next match |
| `^Z ^Y` | Undo / redo |
| `^C ^V ^U` | Copy / paste / cut (the line if nothing is selected) |
| `^O ^R` | Save / open |
| `^G` | Help |
| `^X` | Exit (^Q does the same) |

While you type a name, a list of matching sounds, patches, chords or functions opens. `Up` and `Down` choose, `Tab`
inserts, Escape closes it. Enter always begins a new line.

## What the screen tells you

**Beside the code** stands what became of a block. **The line above the messages** says the same for every slot, also if
its block is out of sight or deleted.

| Line | Beside the code | Colour | Meaning |
|---|---|---|---|
| `▶` | `▶ playing` | green | this version plays |
| `…` | `… queued` | cyan | it starts at the next cycle, or when `jumpIn` or `jumpMod` says |
| `●` | `● edited` | yellow | an older version of this text plays; press `^E` to play the new one |
| `■` | `muted` | none | it goes on silently; `^T` brings it back |
| `!` | `error` | red | it was refused, or failed; an older version may play on |
| `·` | | none | there is nothing in this slot |

Slots that the project on the Tracker+ has no track for are left out. In a narrow window, so are slots with nothing in
them, and `…` at the end of the line means that more didn't fit.
`Slots: unknown` means that no Tracker is connected, that it hasn't answered yet, or that Live mode is off on it. In a window of less than 8 lines the
line is hidden.

At the top, behind the tempo, `▶` means that the Tracker plays and `■` that it is stopped. The simulated Tracker plays
from the start.

When you evaluate, the block flashes green if it was accepted and red if not. Words light up in magenta as they sound.
After a mistake the cursor goes to it, and the message at the bottom says what is wrong.

All colours are your terminal's own, so they follow its theme. With `NO_COLOR` set there are none.

## Synths

The Tracker's synths need a patch before they can play. This line loads one. It is not Tidal, only tracker-live knows it:

```
synth N "engine/patch" VOICES
```

`N` is the synth slot, from 1. The engine can be left out if only one engine has a patch of that name. `VOICES` is how
many notes the synth can play at once, and can be left out too. A pattern plays the synth as `synN`:

```haskell
synth 3 "fat/glass_pad" 6

d1 $ n "<c'maj e'min>" # sound "syn3"
```

**Press `^A` here, not `^E`.** `^E` evaluates only the block under the cursor. On the pattern it plays synth 3 as it is,
with the patch and voices it has.

`^A` evaluates everything: it loads the synths first, then starts the patterns. Or press `^E` twice, once on each block.

The name of a loaded patch works as well: `sound "glass_pad"`. `^P` lists all names. The simulated Tracker begins with
the synths of a new project, as `MY_SYNTH_1` and the lines after it in `my-settings.h` set them, so `syn1` and on work at
once, and so do the names of their engines in small letters. A line that gives a place in the Tracker's Model list gets
the simulated Tracker's engine at that place: the engines of its patches, in alphabetical order.

## Following the Tidal how-tos

Most patterns work as they are written there. The sounds are different, as they come from the Tracker. A sound name that
doesn't exist is accepted, as in Tidal: the pattern "plays", but is silent, and the message line names what is missing.

| In the how-tos | Here | Why |
|---|---|---|
| `d1 $ sound "bd*4"` | `d1 $ sound "bd_01*4"` | sounds have the names of the Tracker's samples |
| `d1 $ n "c'maj e'min" # sound "superpiano"` | `d1 $ n "c'maj e'min" # sound "syn1"` | there are no SuperDirt synths |
| `d1 $ sound "drum:3"` | `d1 $ sound "amen_break:3"` | the number picks a slice of a sliced sample |
| `once $ sound "bd_01"` | `d1 $ sound "bd_01"` | there is no `once`: this one repeats until you press `^K`. Only `d1` to `d16`, `jumpIn`, `jumpMod`, `setcps`, `hush` and `synth` begin a block |
| `d1 $ n "0 .. <3 5>" # sound "syn1"` | `d1 $ n "<[0 .. 3] [0 .. 5]>" # sound "syn1"` | a range needs a plain number or note on each side |

**Chords** work with all of Tidal's names and modifiers, and `arp` with all its modes. A chord needs a synth with voices
enough:

```haskell
synth 1 "fat/glass_pad" 8

d1 $ n "<c'maj'4 e'min'i a'min7'o>" # sound "syn1"

d2 $ arp "<up down converge pinkyup>" $ n "c'maj e'min" # sound "syn1"
```

**`arp` can be silent.** The modes `updown`, `downup`, `pinkyup`, `pinkyupdown`, `thumbup` and `thumbupdown` play nothing
for a single note, so `d1 $ arp "pinkyup" $ n "c e" # sound "syn1"` is silent. Give them chords.

**Long notes use up voices.** A chord of three notes needs three. With `legato 2` every note is twice as long, so the next
chord begins while the last one still sounds, and that makes six:

```haskell
synth 1 "fat/glass_pad" 3

d1 $ n "c'maj e'min" # sound "syn1" # legato 2
```

```text
synth 1 ran out of voices (3), so older notes were cut off
```

Give the synth more voices, and press `^A`. `MY_VOICES_PER_SYNTH` in `my-settings.h` is the most, and some engines have
fewer:

```haskell
synth 1 "fat/glass_pad" 8

d1 $ n "c'maj e'min" # sound "syn1" # legato 2
```

**Not supported**, always with a message that says so:

- Haskell around the patterns, such as `let` and `do`, and also `once`, `solo` and `xfade`
- some functions and effects, such as `chop`, `striate`, `vowel`, `squiz` and `orbit`
- MIDI notes and controls, such as `ccn` and `midichan`, for now

On a synth, `gain`, `pan`, `room`, `delay` and `macro1` to `macro6` work, as in Tidal. Effects for samples, such as
`cutoff` and `crush`, do nothing on a synth, as they would change its settings in the project.

## On the Tracker+

Live mode is a mod of this repository's firmware. [Its page](../docs/mods/live.md) has pictures of every step.

1. Put an empty file `/.develop` on the card. It turns on the serial port over USB, which the editor needs. The editor
   finds the Tracker+ by itself, without `--port`.
2. Switch on Live mode in Config → Mods.
3. On the Pattern screen press More until Live shows, just left of it, and press it. On the screen that opens, press the
   button under Live. It says On.
4. Press Play on the Tracker.

While Live is off, the top line says `Live mode is off on the Tracker`, and the editor goes on by itself when it is
switched on.

The Tracker+ plays your patterns with its own project:

- **Play and Stop are on the Tracker.** While it is stopped you can evaluate as always: patterns wait for Play and are
  shown as `… queued`.
- **`d1` plays on track 1, `d2` on track 2** and so on. A slot without a track isn't on the line of slots.
- **The synths are the project's.** A `synth` line is refused with `Live mode plays the project's synths; set them up on the Tracker.`

When the Tracker changes its USB mode, the editor lets go of the port and connects again when it is back.

## Files and recovery

Your sets are ordinary text files. `^O` saves and `^R` opens. Saving writes the text to a new file and then gives it the
set's name, so the file always has the old text or the new one, never part of it. A file keeps its line endings; if it
has both kinds, it gets the more common one. Text that isn't saved yet is also kept in a recovery file, about once a
second. If the editor ends without saving, the text is offered the next time you open the same file. Text that never had
a file name is offered when you start without one; until then, every start with a file name says that it is there.

If the cable is pulled, you can write on. The editor connects again by itself and shows what still plays. It never evaluates
anything by itself. After a restart of the Tracker, press `^A` to bring your set back.

`○ The Tracker's port is in use` at the top means that another program has it, such as a second editor. Close that one, and
this one connects.

Recovery files and `errors.log` are in `~/.local/state/tracker-live`.

## Where it has been tested

Only on a Mac, in tmux and in the pseudo-terminals of the tests, at 80x24, 40x10 and a few other sizes. There are no test
results for Terminal.app, iTerm2 or Ghostty yet, nor for pasting with `⌘V` in them. Some terminals keep certain `^` keys for
themselves. Linux may work but is untested. Windows is not supported.

## Building and tests

```sh
make sim                        # the simulated Tracker; see build/tracker-sim --help
make test-engine                # tests of the pattern engine
make test                       # tests of everything else, about 2 minutes, one process per core
uv run pytest tests/test_app.py # one file of them
make test ARGS=--all-seeds      # with all the random walks, not only some: a minute more
uv run python tests/soak.py     # random use for 10 minutes, with checks
```

- `docs/protocol.md`: what editor and Tracker say to each other over USB
- `docs/superpowers/specs/`: the design
- `docs/firmware-notes.md`: what the design of the firmware must know
- `src/` is the editor, `sim/` the simulated Tracker, and `engine/` the pattern engine, which the firmware can use too.
  `engine/UPSTREAM.md` lists every change to it.

## Licence and credits

GPL-3.0-or-later, see `LICENSE`. The parts from Tracker Cycles have an additional permission, see `engine/LICENSE`.

tracker-live's own code has the same additional permission, granted by its author, Killian Grant: it may be linked with Polyend Tracker CE's code and the result conveyed. See `ADDITIONAL-PERMISSION`.

- The pattern engine is that of [Tracker Cycles](https://github.com/CyopStudio/tracker-cycles) by CyopStudio and
  contributors, which brings Tidal patterns to the Tracker. It is based on Polyend's Tracker Community Edition.
- The pattern language is that of [TidalCycles](https://tidalcycles.org). How chords, their modifiers and `arp` behave here
  was worked out from Tidal's documentation and source.
