# Arp Fill and the Midicake ARP: what's missing, and what belongs

Status (2026-12-19): the research behind Arp Fill 1.2, written 2026-12-18 against 1.1 and not changed since, so
"Arp Fill" below means 1.1. The user chose items 1 to 4 of section 8 and put 5 and 6 out of scope. Those four are
released as `arpfill-1.2`, and section 9's questions are answered in its plan,
[ARPFILL_1_2_PLAN.md](ARPFILL_1_2_PLAN.md). 1.2 works voicing out at fill time, so the chords' Inversion
doesn't need the positions below Root that 5.4 below assumed. Arp Fill is
compared as released in `arpfill-1.1` (the merge `a9db0fd` on `modular`).

## 1. What the "MIDI Cake Arp" is

It is the **Midicake ARP**, a hardware box made by Midicake Ltd (UK), not a Polyend product or a Tracker FX. It
makes no sound. It is a "4-track parametric arpeggiator and sequencer" that sends MIDI notes to synths, live, from
a chord or chord chain you pick on its buttons or play on a MIDI keyboard. The name isn't ambiguous: Midicake makes
one ARP, and its manual page covers both hardware versions (Mark 1 and 2) on firmware V9.

Sources, read in full on 2026-12-18 (the vendor's own pages):

- The manual, web version: <https://manuals.midicake.com/arp/> (all 36 chapters and appendices)
- The same manual as a PDF: <https://manuals.midicake.com/arp/ARP-User-Manual.pdf>
- The manuals index: <https://manuals.midicake.com/>

The web pages leave out the manual's pictures (rhythm and groove grids, binary pattern examples), so nothing below
depends on them.

What I read of Arp Fill: the user page `docs/mods/arpfill.md` and its 22 mockups' captions, the plans
`docs/mt/ARPFILL_PLAN.md` and `docs/mt/ARPFILL_STEPFX_PLAN.md`, and the code in `core/mods/arpfill.h`,
`arpfill.cpp` and `arpfillCe.cpp`. Where docs and code differ, section 7 says so. Arp Fill's plan already took one
thing from the Midicake ARP: Mute note, the default for Rests and ties, follows its Rhythm Pattern (plan section 14,
decision 7).

## 2. The difference that decides most of this

The Midicake ARP plays **live**. It works out each note at the moment it plays it, from settings you can turn while
it runs: four arp tracks at once, LFOs that move any setting over minutes, chord changes from a keyboard, macro
knobs, MIDI learn, banks of patches. Much of its manual is about performing.

Arp Fill **writes notes into a pattern** once. After Fill, the steps are ordinary steps: the Tracker plays them,
they can be edited by hand, and Undo takes the fill back. So:

- Anything about playing live (keyboard input, macros, MIDI clock, patch changes on the bar, follow and mute) has no
  place in Arp Fill. The Tracker's own sequencer, Performance mode and MIDI already do that job.
- Anything that changes over time (LFOs, pseudo-random FX) can only be written as fixed values. Some of that is
  better done after the fill with tools MT+ already has: CE's Fill with From and To on the Volume column for a
  ramp, and the Humanize mod for small random changes.
- Anything that decides **which notes are written, and when**, does belong, if it fits the limits below.

## 3. The limits every addition is measured against

- **Main loop only.** Arp Fill runs entirely in the main loop (`arpfill.h`), apart from `isOpen()`, which
  `Sequencer::handleNoteOn` reads in the audio interrupt. Every addition below is a rule in `fill()` or a setting,
  so none touches the interrupt.
- **The project record.** Arp Fill's record in `mods.bin` is 305 bytes. All mods' largest records together use
  10,075 of the 10,496-byte buffer: **421 bytes are free**. (The TR T0T plan, in another session, proposes growing
  the buffer to 16,384 bytes. It isn't built, so this report doesn't count on it.)
- **Saved formats.** `decode()` accepts only the five record sizes it knows. A bigger record makes Arp Fill 1.1
  show its defaults for that project (the pattern's notes are never affected). 1.1 solved this by writing 1.0's
  layout while no step has an FX, and any new byte should do the same: write the old layout while the new
  setting is at its default. A new value in a byte that exists (for example a new Order) needs no new size:
  1.1's `clamp()` turns an Order it doesn't know into Up on All, and into Same on a chord.
- **The screen.** Each page has at most 5 columns, as CE's Fill popup. Six of the seven pages are full. **Note
  Order has 2 free columns**: on All it shows Chord, Order, (empty), Octaves, (empty); on one chord, Chord,
  Order, Start, (empty), (empty) (`kItems` and `itemAt()` in `arpfillCe.cpp`). Measured frames at their fullest
  (plan 9.3): Edit Chord 7,580 bytes of 8,172, Chords 6,440, Note Order 6,388. Edit Chord's 5 columns cost
  about 1,200 bytes more than Note Order's 3 with the same boxes, so 2 more columns on Note Order should land
  near 7,600: it fits, but that's an estimate to be measured.
- **Project Settings → Arp Fill** (Config) has room for more rows, outside the page's frame budget.
- **SDRAM**: Arp Fill uses about 26.5 KB of the mods' 1 MiB, so table space isn't a limit here.
- **CLAUDE.md**: anything that changes a screen needs new mockups and user page text in the same merge, and every
  addition needs host tests against the Python model (`tools/docs/arpfill_model.py`), rig tests and a unit run.
  That's what "effort" below includes.

## 4. Feature by feature

**Has it:** yes, partly or no, with where. **Fit:** whether it belongs in Arp Fill. Costs are in section 5 for the
ones that fit.

### 4.1 Chords and key

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| Root note (12 buttons) and a global octave | Root, C0 to G10, one setting (Key & Timing) | yes | — |
| 8 chord buttons, each set to one of 105 chords and scales | Scale: CE's 39 scales. Type: 5 built from the scale, CE's 29 MIDI Chord shapes, Custom | yes | — |
| Custom chord of up to 12 notes | Custom chord of 1 to 6 notes on the pads (`kMaxNotes` 6) | partly | No. 12 notes would grow the record by 48 bytes and the Edit Chord frame is already at 7,580 of 8,172. Six notes in up to 4 octaves already give 24-note runs |
| Arpeggiating a whole scale (set a chord button to Major Scale) | No: a chord is at most 6 notes, so a 7-note scale can't be the note set | no | Maybe, as a Type "Scale" built from Scale. It needs the note buffers grown (6 to 12 tones, the 46-note cycle to about 48) and the chord boxes to show 7 or more notes. Not on the shortlist |
| Chord sets: 8 sets of 8 chords, 64 at hand | Progressions of up to 8 chords, 24 ready-made, 64 saved | — | No: a live-performance feature |
| Chord positions: up to 12 inversions either side of root position | Inversion: Root, 1st, 2nd, 3rd (`kInversionRows`), up only | partly | Yes, but only together with voice leading (5.4) |
| Chord change voice leading: picks the inversion closest to the last chord | no | no | **Yes** (5.4) |
| Note Lock and Scale Lock (an arp ignores chord changes) | Not needed: nothing changes the chord while a fill is written | — | No |

### 4.2 Progressions (Chord Chains)

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| Chains of up to 32 chords, each 1 tick to 256 bars | Up to 8 chords (`kMaxChords`), each 1 to 128 steps | partly | No. A pattern is at most 128 steps, so 8 chords already fill it at 16 steps each. 32 chords would add 288 record bytes and need the chord boxes to scroll |
| Each link: chord, note, position, length | Each chord: degree, type, inversion, steps, its own order and start note | yes | — |
| 12 saved chains, copy, quick load while playing | Library of 64 saved progressions on the card, for every project | yes | — |
| Changing chain while playing lands on the right link for the clock | Not needed: a fill is written once | — | No |

### 4.3 Which notes, in what order

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| Direction: Up, Down, UpDown, DownUp, UpDownUp, DownUpDown | Order: Up, Down, Up-Down, Down-Up, Converge, Diverge, Random | partly | **Yes**: add Up-Down-Up and Down-Up-Down (5.2) |
| Bounce: 9 ready-made and 20 custom movement patterns | no | no | Ready-made ones yes, as more Orders (5.2). A custom pattern editor: no, for now (5.8) |
| Jump: skip every 2nd, 3rd... note of the chord | no | no | Yes, as ready-made Orders (5.2) |
| Steps: the cycle is a set number of notes (1 to 16), climbing through the chord, whatever its size | The cycle is the chord's notes in Octaves 1 to 4, then the order (`cycle()`) | partly | Maybe (5.8) |
| Step Offset: start the cycle on another note | Start, per chord (Note Order, one chord) | partly | Yes, a small one: Start on All (5.8) |
| Note Offset: move the whole arp up by chord notes or semitones, for a harmony on another track | no | no | Yes, but later (5.6) |
| Pitch Filter: use only the first few notes of the chord | Do it with Custom notes, or a smaller chord type | partly | No |
| Note Limit: fold notes back inside a range | Octaves keeps the arp inside 1 to 4 octaves | partly | No |
| Repeat: each note plays 1 to 32 times before the next | no | no | **Yes** (5.3) |
| FX: a seeded "random" that repeats the same way each time | Random order uses a stored seed, but nothing on the screen changes it (section 7) | partly | **Yes**: a Seed setting (5.1) |

### 4.4 Timing

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| Time Division with Factor and Function: 1 note every 8 bars up to 32 a bar, any count over any bars | Time: 13 note lengths from 1/16 to 1/1, and 1/bar to 16/bar, placed exactly with Micro-move | partly | No. Faster than 1/16 was the user's call (plan decision 12), and a step's Roll FX covers it since 1.1. Slower than 1/1 is rarely wanted in a pattern of at most 128 steps |
| Gate: 1 tick to 256 bars | Gate: 5 % to 100 % of the time to the next note, or Hold | yes | — |
| Delay: push every note late by a share of a step | Micro-move FX on rhythm steps (1.1), or the Offbeat rhythm | partly | No |
| Groove: a 16-step timing pattern (swing to "drunk") | Micro-move FX on each rhythm step (1.1); Global Swing; CE's Swing FX | partly | No: the plan left swing out on purpose (section 15) |
| Chop: split a step into 2 to 4 notes | CE's Roll FX on a rhythm step (1.1) | partly | No |
| Ratchet: retrigger a note up to 8 times | CE's Roll FX on a rhythm step (1.1) | yes | — |

### 4.5 Rhythm, accents and variation

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| Rhythm Pattern: 16 steps of velocity, mute and tie, 16 ready-made | Rhythm: 1 to 32 steps of Rest, 10 % to 100 %, Tie; 12 ready-made; saved ones | yes | — |
| Rhythm length apart from the cycle, so they drift in and out of phase | Same: Length 1 to 32, separate from the cycle (user page example 3) | yes | — |
| Binary Patterns: switch Velocity, Delay, Chop or Ratchet on some steps | The rhythm's Levels, and an FX per rhythm step (1.1) | yes | — |
| Velocity 0 to 127 per arp | Velocity Inst or 1 to 100, written in `V` | yes | — |
| Mod A and B: LFO shapes moving any setting over time | no | no | No: a fill is fixed. For a ramp, use CE's Fill (From/To on the Volume column) after Arp Fill |
| FX: seeded random change of a setting on each step | no, apart from Random order | no | No; Humanize already does small random changes on the selection |

### 4.6 Voices and layers

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| 4 arps at once, each with its own settings, sharing the chord | One set of settings. Several selected tracks each get the same arp | partly | No: fill one track, then the next with changed settings; the settings stay as you left them |
| Mode CHORD (all notes at once), PAD (held until the chord changes), DRONE (shared notes held) | no. A track plays one note a step | no | Maybe, across several selected tracks (5.7). Question for the user |
| Note Layers and Octave Layers: extra notes above each arp note | no | no | Same as above: only by writing to other tracks (5.7) |
| MIDI Out channel per arp; Mono and Poly voice mode | The track's instrument; per rhythm step an instrument (1.0) | yes | — |
| CC output as an LFO | A CC or Macro FX on rhythm steps (1.1), fixed values | partly | No |

### 4.7 Saving

| Midicake ARP | Arp Fill 1.1 | Has it | Fit |
|---|---|---|---|
| 192 patches (16 banks of 12), each all 4 arps' settings | Settings saved with the project; Library saves progressions and rhythms, not the rest | partly | Maybe: Presets of all settings (5.8) |
| Undo all changes since load; load default; clear track | Cancel, and Undo and Redo after Fill | yes | — |
| Backup and sharing through the CONNECT web app | Library files in `Mods/Arp Fill` on the card | yes | — |

### 4.8 Live, MIDI and the hardware (none of it fits)

External note sync from a keyboard, Classic and One Finger input modes, keyboard split, Live Play, MIDI clock in
and out, MIDI Thru and daisy chaining, Program Change and Bank Change, MIDI CC learn, macro knobs, play/pause/stop
behavior and panic, patch change behavior (Non-stop or Retrigger), "deterministic" playback, Follow and Mute, the
BIOS menu, Disable Save, firmware updates. The plan already left "MIDI input to set the chord" out (section 15): the
pads set notes, and MIDI input would mean an interrupt-side handler for a main-loop tool.

## 5. The ones that fit: what each would cost

Effort is relative to Arp Fill 1.1 (one FX per rhythm step), which is "medium". Every item needs the Python model,
host tests, rigs, user page and mockups, and a unit check.

### 5.1 Seed for Random

Random order uses `Settings::seed` (2 bytes, already in every record since 1.0), but no page sets it, so Random
always gives the same notes for the same settings. A **Seed** column (1 to 999, say) would let you try another
random run and come back to one you liked, which is the Midicake ARP's own idea of "random".

- Screen: Note Order, on All, the empty third column, shown only while Order is Random. Per-chord Random would
  share it.
- Record: 0 bytes. Format: none; 1.0 and 1.1 already read and write it.
- Effort: small.

### 5.2 More orders (Direction, Jump and ready-made Bounces)

Add to the Order list: **Up-Down-Up** and **Down-Up-Down** (the Midicake ARP's), **Skip** (1 3 2 4..., its Jump),
and one or two **pedal** orders that go back to the lowest note between the others (low, 2nd, low, 3rd...), which
is what several of its ready-made Bounces do. Each is a few lines in `cycle()`, with the per-chord list growing with
it.

- Screen: no new column; the Order list gets longer (7 to about 11 rows).
- Record: 0 bytes; the Order byte holds them. Format: a project using one opens on 1.1 with All on Up and a chord
  with its own new order on Same (`clamp()`).
- `kMaxCycle` (46) is the longest cycle today (6 notes in 4 octaves, Up-Down). A pedal order over the same 24 notes
  is 23 pairs, 46 notes, so it fits; Up-Down-Up and Down-Up-Down must be checked against it too.
- Effort: small. The user picks the exact list.

### 5.3 Repeat

Each note of the order plays 1 to 8 times before the next (the Midicake ARP allows 32; 8 is plenty in 128 steps).
It makes bass lines and pulsing pads from an ordinary order.

- Screen: Note Order, on All, the empty fifth column. Per chord, later if wanted.
- Record: 1 byte, so a sixth record size (306 bytes), written in the old layout while Repeat is 1.
- Rule to decide: whether a rest uses up one repeat (Mute note) or waits (Move note). The simplest is to follow
  Rests and ties.
- Effort: small to medium.

### 5.4 Voice leading

With it on, each chord after the first takes the inversion, and octave, that keeps its notes closest to the chord
before, so the arp doesn't jump when the chord changes. Arp Fill builds progressions, so this matters more for it
than for the Midicake ARP.

- To work well it must also move a chord **down**, so a chord's Inversion needs positions below Root (the Midicake
  ARP's -12 to +12). Without that, voice leading can only climb.
- Screen: either Project Settings → Arp Fill (no frame cost) or Note Order on All (competes with Repeat for the
  free column). The chord boxes must show the notes after leading, so the boxes' code has to work through the chords
  in order instead of one at a time.
- Record: 1 byte for the setting. Positions below Root fit in the Inversion byte, but 1.1 clamps any Inversion over
  5 to Root, so a project using them sounds different on 1.1.
- Effort: medium (the rule, the boxes, and the library file, which stores Inversion too).

### 5.5 Start on All

Start exists per chord; on All its column is empty. Putting Start there too lets the whole progression start each
chord on its 2nd or 3rd note without setting each chord. Low value, as each chord can already do it. Shares the
third column with Seed (shown only for Random), so it needs a decision.

- Record: 1 byte. Effort: small.

### 5.6 Note Offset, for harmonies (later)

Shift the whole arp up or down by chord notes (or semitones). Fill track 1, then track 2 with Offset +1, and track 2
plays the same line a chord note higher, in parallel. Today you can't get that: Start rotates the order but wraps
back to the low note.

- Screen: no free column left once Seed and Repeat are in; Project Settings, or a page change.
- Record: 1 byte. Effort: small to medium. Not on the shortlist's top half because 5.7 might cover the same need.

### 5.7 Chord across tracks (the Midicake ARP's Chord, Pad and Layers modes)

A track plays one note a step, so the only way to write a chord is across tracks. With several tracks selected, a
mode could give the 1st track the chord's lowest note, the 2nd the next, and so on, on each note of the rhythm (Chord
mode) or held until the chord changes (Pad mode). The plan left out writing chords with CE's MIDI Chord FX; this is a
different way, using the progression Arp Fill already has.

- Screen: no column if it's a new Order value ("Stack"); it means nothing on one track, though.
- Record: 0 bytes as an Order value, or 1 as its own setting.
- Effort: medium. It changes what multi-track Fill means, so it's the user's call (question 3).

### 5.8 Not now, but possible

- **Steps** (a cycle of a set number of notes, whatever the chord's size): useful when chords of 3 and 4 notes mix,
  but Octaves and the orders already cover most of it. 1 byte, small.
- **Custom order** (the Midicake ARP's custom Bounce): a row of up to 16 chord-note numbers, edited like the
  rhythm. About 17 record bytes on All (136 per chord), a step editor on a page that has no room, and the library
  file grows. Large. The ready-made orders of 5.2 get most of the way.
- **Presets** (the Midicake ARP's patches): save every setting, not just the progression or the rhythm, in the
  Library as a third Show option. No record change; a file of about 310 bytes each; 2 KB more SDRAM for the names.
  Medium.
- **Scale as a chord type** (4.1). Medium, with a display risk on Edit Chord.

## 6. What Arp Fill has that the Midicake ARP doesn't

- It writes notes into the pattern: they can be edited by hand, they're saved with the project, and Undo, Redo and
  Cancel work. No extra box, cable or MIDI channel set-up.
- Chords built from the scale by degree (I to VII, with their names), so a progression follows the key; the
  Midicake ARP stores each link as a fixed chord on a fixed note.
- 24 ready-made progressions, named by their degrees, with major and minor sets; the Midicake ARP has none.
- Each chord can have its own order and start note.
- Converge and Diverge orders.
- An instrument per rhythm step (several sounds in one arp) and one of CE's 44 FX per rhythm step.
- Rhythms of up to 32 steps (16 on the Midicake ARP), with Move note as an option for rests and ties.
- A Library on the SD card that every project can use.
- The pattern plays the arp while Arp Fill is open, so every change is heard at once.
- Works on sample, synth and MIDI instruments, and on Beat Slice instruments (the notes pick slices).

## 7. Code and docs

- **Random's seed** is in the record (`Settings::seed`, 2 bytes, `encode()`/`decode()`) and used by `fill()`, but
  nothing in `arpfillCe.cpp` changes it, and neither the user page nor the plan's settings tables mention it. So
  Random is fixed per set of settings. Not a bug, but 5.1 would make it useful.
- **Inversion**: `clamp()` lets an Inversion go up to 5, while the page offers Root to 3rd (`kInversionRows`,
  `notes < 4 ? notes : 4`). The user page matches the page. Harmless today; it matters if 5.4 widens the range.
- The plan's section 15 lists "ratchets/rolls" as left out. Since 1.1, CE's Roll FX on a rhythm step does this. The
  plan's line could say so.

Nothing else I checked disagreed: the Time list (13 lengths, 16 per-bar), the 7 orders, Octaves 1 to 4, 8 chords of
1 to 128 steps, 6 notes a chord, 32 rhythm steps, 24 progressions and 12 rhythms, and the record sizes are as the
user page and plans say.

## 8. Recommended, in order

1. **Seed for Random** (5.1): no record or format change, one conditional column, small.
2. **More orders**: Up-Down-Up, Down-Up-Down, Skip and a pedal order (5.2): no record change, small.
3. **Repeat** (5.3): 1 byte, one column, small to medium. The biggest musical gain for the cost.
4. **Voice leading**, with positions below Root (5.4): 1 byte, medium. The one that suits a progression writer best.
5. **Chord across tracks** (5.7), if the user wants Arp Fill to write chords and pads too.
6. **Note Offset** (5.6), if 5.7 isn't taken.

Items 1 to 3 together: about 1 record byte (306 bytes; 420 of the buffer still free), the Note Order page's two
empty columns, no new page, and old firmware reads the projects (an unknown Order plays as Up, or Same on a chord, and the record
keeps 1.1's layout while Repeat is 1). They could ship as one version, "Arp Fill 1.2".

Not recommended: anything in 4.8, LFO modulation, the seeded FX on settings, 4 arps with their own settings, 32-chord
chains, 12-note chords, Time Factor/Function and faster than 1/16, Delay, Groove, Chop, Note Limit, Pitch Filter,
Note and Scale Lock.

## 9. Questions for the user

1. Which of the shortlist do you want, and should 1 to 3 go out together?
2. For more orders: which ones? Up-Down-Up, Down-Up-Down, Skip, a low-note pedal, a high-note pedal, others you use?
3. Should Arp Fill also write chords across several selected tracks (5.7), or stay one arp per track?
4. Repeat: should a rest use up a repeat, or follow Rests and ties?
5. Voice leading: on Note Order (next to the order) or in Project Settings (with Rests and ties)?

## 10. Not checked

- The frame bytes of Note Order with two more columns: estimated near 7,600 of 8,172 from the measured pages, not
  measured.
- The Midicake ARP itself: only its manual was read, not the device or its firmware.
- The manual's pictures (grids and examples), which the web pages don't include. The PDF has them; the text was
  enough for this comparison.
- Whether `kMaxCycle` holds Up-Down-Up and Down-Up-Down: worked out for the pedal order by reading `cycle()`, not run.
