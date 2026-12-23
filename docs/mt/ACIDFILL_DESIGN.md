# Acid Fill: design

A Pattern screen mod that writes a 303-style acid line into a track: a port of Skinnerbox's
**TimeSting** Max for Live device (from the Time & Timbre pack), adapted to the Tracker. Written
2026-12-20.

## Why

The user wanted a TB-303 sound, and agreed that the 303's character comes from its sequencer
(slides, accents, octave jumps, rests) as much as from its circuit. TimeSting is the generator they
know and chose (over the older STING!64, which shares its core). On the Tracker it should write
ordinary steps that they can edit, save and copy, then play on any synth (ACD, a future 303 engine,
or a MIDI 303 clone).

## Goals

- The same algorithm as TimeSting, not a look-alike: same lanes, same odds, same controls.
- Generate a new acid line in one press, and get the device's variations of the same line by
  changing Density, Type, Note Variations, Length, Pitch or Shift and filling again.
- Use the project's own scale and root (Project Settings). With Chromatic, the result is
  TimeSting's.
- Slides, accents, gate lengths and octave jumps come out as Tracker steps that the existing
  firmware plays correctly.
- Open it, preview by playing, Cancel or keep: the same way Arp Fill works.

## Non-goals

- No live, knob-while-playing control. The user called that "silly and nobody does that". Preview
  while the screen is open (as Arp Fill does) is fine.
- No swing. The Tracker's own swing (CE's and the Global Swing mod) does that.
- No pattern library, and none of TimeSting's editing helpers (lane editor, Scale Up/Down, step
  mute, Init Sequence): the Tracker's own pattern editing does that. No Beat Division: one row is
  one step. No MIDI Thru or MIDI Transposition.
- No changes to any synth engine.

## Anti-goals

- It must not clash with MT+ or CE updates more than it has to. Keep it in its own mod files, with
  the usual small `// MT:` hooks.
- It must not change how Arp Fill or the other mods behave.
- Nothing in the audio interrupt: generating and writing steps happens in the main loop only, when
  the user presses a button.

## Approaches considered

1. **Its own mod and button (chosen).** Separate from Arp Fill, working the same way (region
   selection, writing steps, undo, preview, Cancel) with its own code: neither mod uses the other's, and
   either builds and runs without the other. MT+ merges stay clean.
2. An Acid mode inside Arp Fill. Rejected: Arp Fill's chord/order controls don't fit, and it changes
   MT+'s own mod, so every MT+ update risks clashing.
3. A computer-side tool that writes patterns to the card. Rejected: it means leaving the Tracker.

## Where the button goes (user's choice: a fourth page)

Page 3 of the Pattern screen's bottom bar has five mod slots (buttons 2 to 6), and five mods already
use them (Humanize, Copy to, Trk Len, Visual, Arp Fill). The user chose a **fourth page**.

Proposal (builder may refine): page 4 holds the mod buttons that don't fit on page 3, in list order,
in buttons 0 to 6, with More (button 7) going back to page 1. Page 4 only exists when there is at
least one overflow button, so with fewer mods on, the Pattern screen behaves as CE's. The page dots
under More show four pages when it exists. Acid Fill goes in `modPatternButtons` after Arp Fill.
Hooks: `cPatternEditor::actionButtonsPagesCount` (now a `const uint8_t = 3`),
`refreshActualActionButtonPage`, `functNextActionButtonPage`, the label/dots drawing in
gPatternEdit.cpp, and `mods::nthPatternButton`.

## How TimeSting works (what we port)

Read from the device's own patch: `Skinnerbox TimeSting.amxd` in the user's Ableton Factory Packs
(Time and Timbre by Skinnerbox / Max MIDI Effects). The generator is the `p STING CORE` subpatcher of
the main patcher; the output is `p MIDIOUT`. A scratch dump of the wiring was made with a short Python
script (parse the JSON patchers in the .amxd, list each patch line); the builder should redo that and
check every number below against it. Credit Skinnerbox in the code and keep anything taken from the
device in a file of its own. The user decided porting it is fine.

Controls and ranges: **Generate!**, **Generation Type** 0-15 (labels RANDOM, xANDOM, RxNDOM, RAxDOM,
RANxOM, RANDxM, RANDOx, AANDxO, ACNxOM, ACxEOM, AxEEOM, xACEOM, AxCEEM, AAxIEM, AACxxx, xACIDx),
**Density** 1-16, **Note Variations** 0-16, **Length** 2-16 (here 1-128, see below), **Pitch** -24 to +24, **Shift Left /
Right** (rotate). Fixed: 16 steps.

On **Generate**, it builds four tables of 16 rows (one per Density value, rows 1-16) x 16 steps.
Max facts used below: `random N` gives 0..N-1; `uzi` counts from 1 and sends its index (right
outlet) before its bang; `scale a b c d` with int arguments is `int(c + (x-a)*(d-c)/(b-a))`, with an
exponent e it is `c + (d-c)*((x-a)/(b-a))**e` as a float, truncated by the `< 50` inlet it feeds; a
test `random 100 < t` is true with odds t/100; a `zl group N` collects values and outputs every N,
keeping the rest for later.

- **Notes:** Generate puts 16 values `random 13` (0-12) into a `zl group 16`, which outputs them as
  the line. It then draws one home note `N = random 13`, and `Type` times (Generation Type 0-15; 0
  means none) puts the pair `(random 16 + 1, N)` into the **same** group. Every 16 values the group
  outputs and that becomes the line; what's left stays for the next Generate. So the line is the
  last full 16 values out of the group, and from Type 8 up it alternates a step number (1-16, used as
  a note value) and N. This was confirmed against the user's 16 clips (see Open questions). The
  leftover values (0-15) are state that persists between Generates.
- **Note Variations** (`p variations`): every row starts as a copy of that line; each row then gets
  Note-Variations-many substitutions of step `random 16 + 1` with note `random 13`.
- **Velocity:** row r (1-16): thresholds `t1 = scale(r, 1,16 -> 5,90)` and `t2 = scale(r, 1,16 ->
  10,80)`; per step two tests, their sum 0/1/2 gives 0 (rest) / 80 / 110 (accent). Then step 1: rows
  1-15 get a rest when `random 10 > 7` (20%), else 80 or 110 (`random 2`); row 16's step 1 is always
  80 or 110.
- **Gate:** one first-step gate, 100 or 70 (`random 2`), for the whole Generate. Then rows 1-16 in
  turn, per row thresholds `ga = scale(r, 0,15 -> 5,50)` and `gb = scale(r, 0,15 -> 10,40, exp
  1.2)`, 16 values per row from two tests summed (0/1/2 -> 30/70/127) go into a `zl group 15`; each
  time it outputs 15 values, the row being built at that moment is stored as [first-step gate, those
  15]. So 16 values a row feed a 15-value group: leftovers move into the next row (the `zl group`
  carry again), and one may be left after row 16.
- **Octave:** row r: `t = scale(r, 0,15 -> 10,30)`; per step `(random 3 - 1) x (two tests each
  random 100 < t)`, so -2 to +2 octaves.

The device's trigger and fan-out order sometimes combines a test with the previous step's test (a
one-step lag) or applies a row's variations to the row before. These don't change any step's odds;
the port ignores them (a port decision).

Output per step (MIDIOUT): pitch = note + 36 + 12 x octave + Pitch, clipped to 0-127; velocity from
the table (0 = no note); length = (gate + 5) / 127 x 2 x the `gate_time` value, which defaults to
62.5 ms = half a 16th at 120 BPM. So gate 30 is about 28% of a step, 70 about 59%, 100 about 83%, and
127 about 104%: only 127 overlaps the next step, which is what makes a slide on a mono legato synth.
(Confirm that `gate_time` is half a step at other tempos.) Length loops the first N steps; Shift
rotates.

**Any length (the user's requirement, beyond TimeSting).** The tables are as long as Length, from 1
to the Tracker's maximum pattern length (128); Length starts at the selected region's length.
Lines up to 16 steps are TimeSting's: generate 16 and use the first Length. Longer lines: L =
Length; the note group and the random notes are L long, Type adds round(Type x L / 16) pairs, the
gate group is L - 1 long, Note Variations makes round(Variations x L / 16) substitutions at
`random L + 1`; every step uses the same per-row odds; step 1's rules stay on step 1. The step
numbers in the Type pairs stay `random 16 + 1` whatever L is, so they stay in TimeSting's pitch
range.

## How it becomes Tracker steps

One Tracker row = one step. The row rate is whatever the pattern uses.

| TimeSting | Tracker step |
|---|---|
| Velocity 0 | Empty; an **OFF** on the first rest after a note; after a gate-127 note the first rest holds (as on a 303) and the second consecutive rest gets the OFF; the line wraps for OFFs, so a note still sounding at the line's end is ended by a rest at the start |
| Note | Note = scale note + octave + Pitch, on the instrument in use (`lastUsedInstrument`) |
| Velocity 80 / 110 | **Volume** FX (`FX_TYPE_VOLUME`), keeping the 80 : 110 ratio |
| Gate 30 / 70 / 100 | **Gate** FX (`FX_TYPE_GATE_LENGTH`) with the matching length |
| Gate 127 into a note | **Glide** FX on the *next* note; the Legato mod plays it legato. Into the same pitch: a tie (the next step left empty), as a 303 does |

A step has two FX slots. When a note needs all three (Volume, Gate, Glide), drop Gate: a slid-into
note then lasts its whole step. (Builder may find a better rule; it must be deterministic.) Slides
play only on synth or MIDI instruments with Polyphony 1 and a legato Glide Mode (the Legato mod's
rules); on samples, G is CE's own glide.

**Scale:** TimeSting's 13 note values (0-12, an octave including its top) map to the scale's notes
from the root up to the root an octave higher; the step-number values 13-16 continue up the scale
(in Chromatic, semitones 13-16 above the root). With Chromatic, that is TimeSting exactly. **Pitch**
moves in scale steps when the scale isn't Chromatic, so the line stays in key, and in semitones
when it is. Register: note value 0 = the root in octave 2 (TimeSting's +36 is C2).

## Open questions (to settle before or while building)

1. **Generation Type's exact effect: settled 2026-12-20 from 16 clips the user exported from
   TimeSting, one per Type (`~/Projects/tracker/sting-clips`, 0017 = RANDOM ... 0032 = xACIDx).** The
   `zl group 16` reading is right. Generate first fills the group with 16 random notes, which come out
   as the line. Then Type-many pairs (random step number 1-16, home note N) go into the same group;
   every 16 values it outputs them as a note list, and what's left stays in the group for the next
   Generate. So from Type 8 up, the line alternates step-numbers-as-notes with N on every odd step
   (Type 8 gave N on 8 of 8 odd steps; Types 0-5 gave at most 3), and below Type 8 the pairs sit in
   the group and come out at the front of a later Generate's line. The port keeps that buffer (up to
   15 values) as state, saved in the record, so the same seed, settings and buffer always give the
   same line. The clips also confirm velocities 80/110 and the gate lengths (about 25-29%, 58-62%,
   79% on step 1 and 100-104%).
2. **ACD and legato: settled 2026-12-20.** The user checked on the Tracker: with Polyphony 1, ACD's
   Glide Mode offers Legato, Legato O., Always and Overlap, so slides written as G play on ACD with
   Legato or Legato O.

## Using it

- In edit mode, select a region (or put the cursor on a track for the whole track), then press Acid
  Fill on page 4.
- One page of columns: **Generate**, **Type**, **Density**, **Variations**, **Length**,
  **Pitch/Shift** (one button; pressing it again switches), then Cancel and Fill, using Arp Fill's controls (button selects column, jog wheel changes it, pads set it).
- While open, the region already holds the line, so Play previews it; any change rewrites it.
  **Cancel** restores the steps; **Fill** keeps them. **Undo** takes back a kept fill in one go.
- A region longer than Length repeats the line. Several selected tracks get the same line.
- The seed and the settings are saved with the project (a mods.bin record), so a project reopens
  with the same line and settings.
- On/off in Project Settings → Mods and Config → Mods, like the other mods.

## Left to the builder

- Exact screen layout of the page and the page-4 dots, following Arp Fill's look.
- The exact random-number generator (deterministic from the seed; the same seed and settings must
  always write the same steps).
- Volume and Gate FX value mapping.
- Tests: host tests of the generator in the style of Arp Fill's, plus an emulator test that fills a
  region and checks the steps.
- A user page in docs/mods/, like arpfill.md.
