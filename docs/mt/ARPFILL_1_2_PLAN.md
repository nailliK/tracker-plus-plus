# Arp Fill 1.2: voicing, more orders, Repeat and a seed for Random

Status (2026-12-19): built, tested in the emulator (section 7.1) and passed on the unit (section 7.2); merged as `arpfill-1.2`. The user approved the draft mockups with one
change: Edit Chord's Inversion column is titled **Voicing**, since Near root and Smooth aren't inversions (D7). They are now the user page's (`docs/mods/img/arpfill-*.svg`, drawn by `tools/docs/mockups_arpfill.py`). The main plan is [ARPFILL_PLAN.md](ARPFILL_PLAN.md),
1.1's is [ARPFILL_STEPFX_PLAN.md](ARPFILL_STEPFX_PLAN.md), and where the ideas came from is
[ARPFILL_CAKEARP_COMPARISON.md](ARPFILL_CAKEARP_COMPARISON.md).

Asked for on 2026-12-18, items 1 to 4 of the comparison's shortlist:

1. **Voicing** (voice leading): chords that follow each other without jumping. The user's case: in 1-5-6-7 they
   set the 5, 6 and 7 chords' notes an octave lower by hand, so the arp builds back up to the root.
2. **More orders**: Up-Dn-Up, Dn-Up-Dn, Skip, and pedal orders.
3. **Repeat**: each note of the order plays more than once before the next.
4. **Seed** for Random, lowest priority. It changes only the Random order (the generator in `fill()` is used
   by nothing else), so it's built last and can be dropped without touching the rest.

Not in this version, by the user's call: Note Offset and chords across tracks (comparison 5.6 and 5.7). A
harmony line is another Arp Fill on the next track; the Midicake ARP's gain there is changing both lines at once
while it plays, which a fill doesn't need.

## 1. Voicing

A chord's voicing is which of its notes is at the bottom and which octave it sits in. Inversion already picks
the first, by hand. Two new choices in the same list (Edit Chord), whose column is now titled **Voicing**, also
pick the octave, and do it for you:

| Voicing | What the chord does |
|---|---|
| **Root**, **1st**, **2nd**, **3rd** | As 1.1: built up from Root (Key & Timing), with that note at the bottom |
| **Near root** | Root position, moved up or down by whole octaves so its lowest note is as close as it can be to Root. Exactly 6 semitones either way goes down |
| **Smooth** | The inversion and octave whose notes move least from the chord before; its lowest note stays within an octave of Root, so the progression doesn't drift. On the first chord, which has none before it, Smooth acts as Near root |

The user's progression, 1-5-6-7 in A minor with Root A3, Triads, every chord set the same way:

| Every chord on | i (Am) | v (Em) | VI (F) | VII (G) | The lowest notes |
|---|---|---|---|---|---|
| Root (as 1.1) | A3 C4 E4 | E4 G4 B4 | F4 A4 C5 | G4 B4 D5 | A E F G, climbing away |
| Near root | A3 C4 E4 | E3 G3 B3 | F3 A3 C4 | G3 B3 D4 | A, then E F G back up to A: what the user did by hand |
| Smooth | A3 C4 E4 | G3 B3 E4 | A3 C4 F4 | G3 B3 D4 | A G A G: each note moves at most 2 semitones |

(Worked out by hand from `chordTones()` and the rules below; the host tests and the device run gave the same notes.) The choices mix: the
first chord on Root and the rest on Smooth, or one chord on 2nd among Smooth ones, which the next chord then
leads from.

### 1.1 All the chords at once

Setting each chord one by one is slow, and picking a ready-made progression puts every chord back on Root
(`loadProgression()`). So Edit Chord's **Chord** column gets **All** at the top, as Note Order's has:

- With Chord on **All**, the page shows only Chord and Voicing. Choosing a Voicing there sets **every**
  chord to it.
- **All remembers its choice**: a ready-made progression picked afterward, or one loaded from the Library
  without voicing of its own (no chord in the file on Near root or Smooth, as with any saved by 1.1), starts its
  chords on Root on it; Custom chords stay as they are. So with All on Smooth, every progression
  you try is smoothed.
- A chord changed afterward keeps its own choice. All still shows what it was last set to; the chord boxes show
  what each chord really plays.
- Add Chord copies the picked chord, voicing included, as it copies everything else now.
- Setting All doesn't make the progression Custom: like Root or Scale, it changes how the chords sound, not
  which chords they are. Setting one chord's Voicing does, as its Inversion did in 1.1.

### 1.2 Rules

- **"Moves least"**: for each note of the new chord, the distance to the nearest note of the chord before,
  added up. This works when the two chords have different numbers of notes. A tie goes to the one whose lowest
  note is nearest Root, then to the lower one. In the table, G after F is such a tie (G3 B3 D4 and B3 D4 G4 both
  move 5): G3 is as near A3 as B3, so the lower wins.
- **Smooth tries every inversion** of the chord, up to its 6 notes, in each octave that keeps its lowest note
  within an octave of Root: at most 18 candidates, in the main loop.
- **The first chord** stays the first chord: the jump from the last chord back to the first, when the
  progression repeats, isn't smoothed.
- **A chord of your own notes (Custom) is never moved** (D3, answered yes). It plays exactly what you set, its
  Voicing list offers only Root to 3rd, as the Inversion list does now, and a Smooth chord after it leads from it. Projects where the user lowered
  chords by hand keep sounding the same.
- **Octaves** still climbs from the chord as voiced.
- **What the pages show**: the chord boxes (Chords, Edit Chord, Note Order) and the Notes column show the notes
  as voiced. Smooth's notes depend on the chord before, so the boxes work through the chords in order
  (`voicedTones()`, section 5.2) instead of one at a time.
- **Pads on Notes**: the first pad press on a chord makes it Custom from the notes it shows, voiced, so it stays
  where you heard it. `setType()` to Custom does the same. Both use `chordTones()` today.
- **The Library**: each chord's voicing is its Inversion, so it is saved with the progression, as the inversion
  is now (D4, section 9). The file's format doesn't change.

## 2. More orders

Over the order's notes `n0` (lowest) to `n(N-1)`, after Octaves. The examples are C E G in one octave, and
C E G C' E' G' in two. D6, answered: as written.

| Order | The loop | C E G | Two octaves |
|---|---|---|---|
| **Up-Dn-Up** | Up-Down started on the middle note: up to the top, down to the bottom, up to the middle | E G E C | C' E' G' E' C' G E C E G |
| **Dn-Up-Dn** | Down-Up started on the middle note: down to the bottom, up to the top, down to the middle | E C E G | C' G E C E G C' E' G' E' |
| **Skip** | Every other note going up, then the ones skipped | C G E | C G E' E C' G' |
| **Lo pedal** | The lowest note between each of the others, going up | C E C G | C E C G C C' C E' C G' |
| **Hi pedal** | The top note between each of the others, going up | C G E G | C G' E G' G G' C' G' E' G' |

- The names are short because a list column fits about 9 characters, as 1.1's longest names (Ukrainian,
  Enigmatic) show: the mockups cut "Down-Up-Down" off, and "Up-Down-Up" and "High pedal" are on the edge.
- Up-Dn-Up and Dn-Up-Dn are the Midicake ARP's Up-Down-Up and Down-Up-Down. They're Up-Down and Down-Up with another first
  note: a chord's own Start can already do that, but the Order on All has no Start, so they're still worth
  having. The user page will say so.
- The longest loop is still 46 notes (6 notes in 4 octaves: 24, Up-Down or a pedal), so `kMaxCycle` stays.
- The Order list, on All and per chord (after Same), and the Pattern page's Order, in this order: Up, Down,
  Up-Down, Down-Up, Up-Dn-Up, Dn-Up-Dn, Converge, Diverge, Skip, Lo pedal, Hi pedal, Random.
- **Stored values** stay as they are (0-6) and the new ones follow (7-11), so the list's order and the stored
  value differ: an `orderAt(row)` and `orderRow(order)` pair, as `typeAt()` and `typeRow()` do for Type. 1.0's
  second image showed this list one off (PAST_FAILURES); the screen test checks every row's name against what
  it stores, in both lists.
- On 1.1, a project using a new order plays Up on All, and Same on a chord (`clamp()`).

## 3. Repeat

Each note of the order plays 1 to 8 times before the next. Default 1, as 1.1.

- **Rule** (D5, answered): the note is the order's note number (count / Repeat), where the count is the one
  `fill()` keeps now. So rests and ties follow **Rests and ties** with no new rule: with Mute note a rest uses up
  one of the repeats, with Move note it doesn't. Each chord starts its count again, as now.
- With **Start**, the chord starts on its Start note and repeats it.
- With **Random**, a new note is picked every Repeat notes, and the ones between repeat it.
- **On the Order on All** (Note Order with Chord on All), as Octaves is. Per chord is possible (section 3.1) and
  left for later.

### 3.1 Repeat per chord, if wanted later

There's room on the screen: Note Order on one chord shows Chord, Order, Start and two empty columns, so a
**Repeat** column there could start with **Same** (follow All), as the chord's Order list does. The cost is in
the files: one byte per chord, so 8 more bytes in the project record and a new version of the Library's
progression file (written in today's version while every chord is on Same, as 1.1 did for its rhythm file). It
isn't hard, but it's the only part of 1.2 that would change a Library file, so it waits until it's missed.

## 4. Seed

A number, 1 to 999, that picks which random run Random plays. The same seed always gives the same notes.
Default 1.

- **Seed 1 plays exactly what 1.1 plays**, so a project's Random doesn't change on opening. Other seeds are
  mixed before use (a multiply-and-shift step): the generator is xorshift, and small seeds used raw start with
  long runs of the same pick. Picking from two notes, seeds 1 to 4 each pick the same one 5 times in a row
  (checked in Python on the same xorshift32). Seed 1 keeps that, to stay 1.1's.
- `Settings::seed` is already in every record since 1.0 (2 bytes), so no record change.
- Shown only while the Order on All, or any chord's own Order, is Random. Otherwise its column is empty, as
  Start's is on All today.

## 5. Where it goes

### 5.1 The screen

No new page, no column taken from another job, nothing in Config:

| Page | Columns |
|---|---|
| Edit Chord, one chord | Chord, Degree, Type, **Voicing** (the Inversion column renamed, with Near root and Smooth added), Notes |
| Edit Chord, Chord on **All** (new) | Chord, -, -, **Voicing**, - |
| Note Order, Chord on All | Chord, Order, **Seed** (only while Random is used), Octaves, **Repeat** |
| Note Order, one chord | as now: Chord, Order, Start |
| Chords, Key & Timing, Rhythm, Library, Pattern | as now |

This replaces the first plan's layouts A and B. A put one Voicing switch for the whole progression on the Chords
page, in place of the Delete Chord button; B put it on Note Order and moved Seed into Project Settings. The user
pointed out that choosing an inversion already is choosing a voicing, and Edit Chord is where that's done.
Putting it there makes it per chord, saves it with Library progressions for free, and keeps the Chords page and
its Delete Chord button. All on Edit Chord, which remembers its choice, gives back what the single switch had:
one change for every chord, kept when another progression is picked.

All drawn with the lists, labels and bars the pages already use; no new `controlStyle` bits. Edit Chord on All
shows two columns instead of five, so it draws less than the page does now.

### 5.2 Code

| Part | Change |
|---|---|
| `arpfill.h` | two Inversion values, Near root and Smooth (6 and 7, past what 1.1 keeps); `Settings::inversionAll` (what All was last set to) and `Settings::repeat` (1-8), at the end; five new `Order` values; `kRecordSizeV5` (305, 1.1's with step FX) and `kRecordSize` (307); `voiceAll()`, `voicedTones()` |
| `arpfill.cpp` | `cycle()`: the new orders. `fill()`: Repeat, the voiced chords, the mixed seed. `voicedTones(s, i, out)`: chord i's notes as voiced (the chords before it, in order, for Smooth). `loadProgression()` and loading a 1.1 progression: each chord takes `inversionAll`. `toggleNote()` and `setType()` start from the voiced notes. `clamp()`, `encode()`, `decode()`. The order and inversion names, `orderAt()`/`orderRow()` |
| `arpfillCe.cpp` | Edit Chord's All (its own flag, as Note Order's `orderAll`), the Inversion column titled Voicing, with the longer list, Seed and Repeat on Note Order, the boxes and Notes from `voicedTones()`, the Order lists through `orderAt()` |
| `tools/docs/arpfill_model.py` | the same rules in Python; `arpfill_vectors.py` and `core/mods/tests/arpfill_vectors.inc` regenerated |
| `core/mods/tests/test_arpfill.cpp` | section 7 |
| `tools/docs/mockups_arpfill.py`, `docs/mods/arpfill.md`, README's Arp Fill row | section 8 |

## 6. Saved settings and costs

- **`mods.bin`**: 2 bytes more, All's Inversion and Repeat, after the FX: `kRecordSize` = 307. Written only
  when All isn't on Root or Repeat isn't 1; otherwise the record is exactly 1.1's (241 bytes, or 305 with step
  FX), so 1.0 and 1.1 still read it. A 307-byte record on 1.1 gives that project Arp Fill's defaults; the
  pattern's notes are never affected. `storeIfEdited` already compares lengths (1.1). All mods' largest records
  together: 10,077 of the 10,496-byte buffer.
- **A chord's Near root or Smooth** is in its Inversion byte, which exists in every record and Library file.
  1.1 reads 6 and 7 as Root (`clamp()` turns anything over 5 into Root), so such a project or progression plays
  as on Root there.
- **Library files**: unchanged format.
- **Seed** and the new orders: no size change (sections 2 and 4 say what 1.1 does with them).
- **Display**: to be measured by `test_arpfill_screen.py` at each page's fullest. Estimate from the pages
  measured for 1.1: Note Order with two more columns about 7,600 of the frame's 8,172 bytes (6,388 now; Edit
  Chord, with the same boxes and five columns, is 7,580). Edit Chord keeps its five columns; its Inversion list
  gets two more rows, which may add a little where the list shows its rows. If a page goes over, the notes line in the boxes goes
  first, as 1.0's plan said.
- **Memory**, estimated: flash +3 to 6 KB (1.1 added 2.5 KB); SDRAM about +8 KB, nearly all Seed's list: 999
  rows of text (4 bytes each) and their pointers, built once by `buildTextRows()` as the other long lists are;
  DTCM +2 B of settings in `.bss`, from 5,264 B free (floor 4,096). `tools/mem_budget.py` gives the real figures.
  **Measured** (`tools/mem_budget.py`, 1.2's image against 1.1's, a9db0fd, built the same way): flash +3,048 B,
  SDRAM +8,064 B (570,868 B free, floor 262,144), DTCM and ITCM unchanged (5,264 B and 31,968 B free: the two new
  bytes fit in padding).
- **Display, measured** (`test_arpfill_screen.py`, each page at its fullest): Edit Chord 7,572 B with Notes
  picked, Edit Chord on All 5,624 B, Note Order on All with Random, Seed 999 and Repeat 8 7,200 B, of 8,172.
- **CPU**: nothing new in the audio interrupt. `fill()` runs in the main loop, as now, on every change while Arp
  Fill is open; Smooth adds at most 18 candidates of 6 notes for each of 8 chords. Playing the result costs what
  the same notes typed in cost.
- **Card**: nothing new is written to the card.

## 7. Tests

Read [PAST_FAILURES.md](PAST_FAILURES.md) for this plan; the rows that apply are named.

1. **Host tests and the model** (`test_arpfill.cpp`, `arpfill_model.py`):
   - every row of the tables in sections 1 and 2, as written there;
   - every chord on Root, Repeat 1, Seed 1 and the old orders write byte for byte what 1.1 writes, on the 600
     random settings 1.1 used;
   - Near root and Smooth on random progressions of every chord type and scale, mixed with Root to 3rd: each
     lowest note within its window, no candidate that moves less was missed (brute force in the model), Custom
     chords unchanged;
   - All: setting it sets every chord; a ready-made progression and a 1.1 Library progression take it; Add
     Chord copies the voicing;
   - Repeat 1 to 8 with both Rests and ties, Start, Random and every order;
   - seeds 1 to 48: seed 1 is 1.1's run; each pick spread over the choices; no two of seeds 2 to 48 give the same
     first 8 picks on a 4-note chord;
   - records of all six sizes, and the writer picking 1.1's size when the new settings are at their defaults; a
     Library progression with Near root and Smooth saved and loaded back, and read by 1.1's decoder as Root.
2. **`test_arpfill.py`** (emulator, on a full build with CE's `.psyn` engines): the steps in RAM for the
   section 1 table and each new order, then played; Cancel and an autosave with the page open keep the old steps,
   as 1.1's (r) and (s).
3. **`test_arpfill_screen.py`**: each changed page as CE's own display code draws it, after leaving the Pattern
   screen and coming back (PAST_FAILURES: 1.0's half-missing screen); every Order row's name against what it
   stores, on All and per chord (1.0's list one off); Edit Chord on All with only its two columns; the boxes
   showing voiced notes; each page at its fullest, with the boxes checked full before counting (the "fullest
   wasn't full" row); the new labels' widths with the firmware's font ("Near root", "Up-Dn-Up", "Dn-Up-Dn", "Lo pedal", "Hi pedal", "Voicing").
4. **`test_arpfill_keys.py`**: every button on every page again, tapped, held and with Shift, playing and
   stopped, with the new columns and Edit Chord on All (the pads and Delete must do nothing to a chord's notes
   there).
5. **Start-up**: `test_static_init.py` (the settings stay in the zeroed union; no default values in a
   global), `test_junk_diff.py` (the two new bytes are set by `init()` and `load()` before anything reads them).
6. **`tools/run_tests.py --tier release`** on the final images, and `mem_budget.py`. Each fix is looked for in
   the image before it's tested (PAST_FAILURES: the WSL build with stale objects).
7. **The unit**, after the release tier: the recorder build, one short run of a few minutes on a new project,
   **AF5 Voicing** (from `make_arpfill_test_projects.py`: a 0x40-step pattern, track 1 empty, Synth 1, as AF4).
   What it covers: 1-5-6-7 in A minor with All on Root, Near root and Smooth, heard while playing; one chord
   changed on its own; Lo pedal and Up-Dn-Up; Repeat 2 with a rest; Random with two seeds; Fill, Undo, Redo; a
   project save, a power-off, and the settings still there. The exact steps get written at device time, from the
   finished user page, as a numbered list, with the image's and project's full paths.

What the emulator can't show: whether the voicings sound right (the unit run, by ear), how the new columns feel,
and the real card's save speed (unchanged code).

### 7.1 What ran, 2026-12-18

On the images of 7e35734's firmware (mods, plain CE, recorder):

- Host tests: 157 checks, 900 vectors, 0 failed.
- `run_tests.py --tier release`: 85 jobs. 84 passed in the run. `synthfx plugins` failed on an out-of-date plugin pack
  copied into `build/`, and passed (92 checks) with the pack this firmware embeds. Arp Fill's button jobs: 749 and 856
  presses stopped, 540 playing, 0 failures.
- The device steps below, up to Fill, walked on the recorder image with AF5 Voicing: every box and label as written.

Left to the device run below: the sound, real timing and the power-off. A rest with
Repeat, and Dn-Up-Dn, Skip and Hi pedal: the user checked them on the unit on 2026-12-19, and they work. Not checked:
1.1's own image reading a project saved by 1.2 (the sizes are tested).

### 7.2 The device run

Image: `build/emu/TrackerPlus_af12_diag.ptf`. Project: `build/device/arpfill12/Projects/AF5 Voicing`. 1.2 changes nothing in the
card's System folder. It covers 1-5-6-7 in A minor on Root, Near root and Smooth while playing, one chord on 2nd, Lo
pedal, Up-Dn-Up, Repeat 2, Random with Seeds 1 and 2 (rows 0x06 and 0x07: E4 E4, then A3 A3), Fill, Undo, Redo, a save
and a power-off, then `/mfx_log.txt`.

Run by the user on 2026-12-19: every step passed. The log (firmware build 20261218) has 24 plays of AF5 Voicing over
two starts, the longest 238 s. No audio block over time in any of them, the synth never over its limit. Audio interrupt
average 2 to 17 %, slowest block 27 %. Pool peak 16 of 80, longest main loop gap 32 ms, lowest free heap 72,576 B, max
stack 7,121 B of 20,480. That's in line with 1.1's run. The one FIFO error per start is the recorder's own forced stall
test; the log holds its PASS for the second start.

## 8. Build order

1. **Mockups for approval**, before any code: Edit Chord on one chord with the Inversion list open (Near root and
   Smooth in it), Edit Chord on All, Note Order on All with Seed shown and hidden and Repeat, the Order list open
   with the new orders, and the pattern after Fill for the section 1 table's three rows and a Repeat example. From
   `mockups_arpfill.py`, with the model writing the notes.
2. The rules, the model and the host tests (sections 1 to 4, 6).
3. The screens.
4. The rigs, the release tier, `mem_budget.py`.
5. The user page, README row and mockups from the firmware's strings (`check_mockups.py`).
6. The device image, after bringing in `origin/modular`, and the unit run.
7. The merge checklist in `CLAUDE.md`, then the tag `arpfill-1.2`.

The seed is the last part of steps 2 and 3, so it can be left out without changing the rest.

## 9. Decisions

Answered by the user on 2026-12-18:

- **D2**: both Near root and Smooth.
- **D3**: Custom chords are never moved.
- **D5**: Repeat follows Rests and ties. Per chord is possible (3.1) and not a must, so 1.2 has it on All only.
- **D6**: the orders as written in section 2.

Changed by the user's question on 2026-12-18:

- **D1**: voicing goes in Edit Chord's Inversion list, per chord, with All added to Edit Chord's Chord column
  (section 5.1). Replaces layouts A and B. Approved with the mockups.
- **D7**: that column is titled **Voicing** (singular, as Type and Order are), not Inversion: Near root and
  Smooth aren't inversions. The user page says Root to 3rd are the inversions.
- **D4**: answered by D1. A progression file stores each chord's degree, type, inversion, steps, own order and
  start, and own notes, but not the project-wide settings (Root, Scale, the Order on All, Octaves, Time and the
  rest). The first plan made voicing one project-wide setting, so it wasn't saved; as a chord's Inversion it is,
  with no change to the file.

## 10. Other mods and sessions

- Arp Fill writes ordinary steps, as in 1.1, so no new contact with the other mods. The merge checklist ran before
  the merge and found none (the merge commit `b98f94f` has it mod by mod).
- **TR T0T** (another session, not built) plans its own copy of the Fill popup for now and a bigger `mods.bin`
  buffer. Neither changes this plan; whichever merges second checks the other.

## 11. Not checked

- 1.1's own image reading a project saved by 1.2 (section 7.1).
- The release's own image on a unit: the device run used the recorder build of the same code.
- Whether the unit's jog makes a 1-999 Seed easy to move through (the pads give 1 to 48 directly).
