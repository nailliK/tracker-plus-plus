# Arp Fill: plan

Status (2026-12-19): Arp Fill 1.0 released 2026-12-16 (`arpfill-1.0`); 1.1, an FX for each rhythm step, passed on the unit
2026-12-17 and is released as `arpfill-1.1` ([ARPFILL_STEPFX_PLAN.md](ARPFILL_STEPFX_PLAN.md)); 1.2, Voicing, five more orders, Repeat
and Seed, passed on the unit 2026-12-19 and is released as `arpfill-1.2`
([ARPFILL_1_2_PLAN.md](ARPFILL_1_2_PLAN.md)). This plan describes 1.0: where 1.2's plan differs, as in Edit Chord's
Inversion, now Voicing, that one holds. The user page is
[docs/mods/arpfill.md](../mods/arpfill.md); its pictures come from `tools/docs/mockups_arpfill.py`, which
draws what `tools/docs/arpfill_model.py` (the rules of section 6, in Python) writes.

## 1. What is asked

A mod that fills a track's steps with an arpeggio. It should feel like CE's Fill but be its own
feature with its own screens. The user must be able to set:

- the key and scale: root, scale and chord;
- octaves;
- gate length and velocity;
- timing: note divisions such as 1/16, 1/8 and 3/8, and a notes-per-bar division;
- a chord progression: common progressions to pick from, the user's own chord by chord, and
  inversions per chord;
- a rhythm pattern editor.

Section 15 lists what this plan adds beyond that list; all of it is optional.

## 2. What exists already

### 2.1 CE's Fill (`fPatternEdit.cpp`, `gPatternEdit.cpp`, `mtSequencer_patternEdit.cpp`)

- **Reached** from page 1 of the Pattern screen's bottom bar, button 3 (`setActionButtonPage1Funct`),
  only in edit mode.
- **Screen**: `showFillPopup` hides the pattern and draws a popup: the title label at y 28
  (" Fill Notes", " Fill Instruments", " Fill Fx 1"...), a black background, and 8 columns. Each
  column is a `cList` or `cBar` at y 58, h 364 (`initDisplayControls`: `param1/2/3PopupListControl`,
  `intstrumentsFrom/ToPopupListControl`, `val1/2/3PopupBar`), with the bottom labels under them.
  Buttons 0-5 pick a column (`setFillPlace`; a second press steps its value), the jog changes it,
  Left/Right move between columns, and pads set a note, instrument or value
  (`changneFillDataByPad`). Button 6 is **Cancel**, button 7 **Fill**. The red frame is
  `framesPopupPlaces` around the column.
- **What it fills** depends on the cursor's column (`editParam`): notes (with a Scale filter, from CE's
  scale list), instruments, an FX column, or Micro-move/Volume in that view. Its columns are Where?
  (Note, No Note, Fx, No Fx, Random, Each, Euclidean), Density, Fill Type (constant, from-to, random),
  From, To and the Scale or FX type.
- **Instruments**: an empty step that gets a note gets `lastUsedInstrument`, or for tracks 9-16
  (`!isSampleTrack`) the first MIDI or synth instrument (`changeInstrumentInSpecificOrder`).
- **Selection**: `sendSelection` gives the selected steps and tracks, a whole column for a column
  selection, or the cursor's one step with no selection.
- **Undo**: `functFillApply` calls `newFileManager.storePatternUndoRevision()` first, which copies the
  whole pattern (`undoPatternBuffer`), so one Undo takes the whole fill back.
- Its settings (`fillData[6]`) stay in RAM for the session and aren't saved.

Arp Fill copies all of this: the popup, the column model, Cancel and Fill on buttons 6 and 7, the
pads, edit mode only, one Undo revision. Where it differs: it always writes whole steps, it takes the
whole track when nothing is selected (as Humanize does), it has pages, and its settings are saved.

### 2.2 Scale and key

- `core/source/scales.h`: 39 scales, `scaleDef` (a 12-bit mask a scale, bit n = n semitones above the
  root), `scaleNames`, `isInScale`. Arp Fill uses these; it adds no scale table.
- The project's key is `mtProject.values.padBoardRootNote` and `padBoardScale` (Project Settings and
  the pads). PNEM QoL's Transpose in scale reads the same two. Arp Fill's Root and Scale start from
  them (decision 7).

### 2.3 Chords and CE's Arp FX

- The 1.2.0 Chords mod is retired: CE has its inversions as the **MIDI Chord** FX (`0`,
  `mtChordDefs.h`: `chordDef[68]`, semitone masks above the step's note, values 30-67 the inversions;
  `chordDefName` the digit names). It plays on MIDI and synth instruments only. The custom-chords
  work (2026-10-30, Modular-Trackular) became these inversions; there is no other chord table.
- CE's **Arp** FX (`A`) arpeggiates a MIDI Chord in the other FX column: 11 periods and Up, Down,
  Random (`enArpConsts`), live in the interrupt.
- Arp Fill writes single notes, so it plays on every instrument type, and the user can still edit
  each note. It reuses `chordDef` for its fixed-shape chord types (section 5.3) and follows CE's
  inversion convention (an inversion ends on the chord's root, as docs/mods/chords.md shows). It
  builds scale chords from `scaleDef`.

### 2.4 Timing in a step

- A step is 48 microsteps (`mtSequencer.cpp`, comment at line 218; `uStep` 1-48).
- The `m` column (Micro-move) delays the whole step by `map(m + 1, 0, 100, 1, 48)` microsteps
  (`mtSequencer.cpp` ~line 558); `m` empty (-1) is no delay. The delay arms `stepToSend`, the whole
  step, so it also delays an OFF note. A MIDI instrument's MIDI offset adds to it.
- The **Gate Length** FX (`q`) ends a note `mapClamped(v, 0, 100, 0, 47)` microsteps after it starts
  (`gateLength` → `noteLength`). It can't reach a whole step.
- With no `q`, a note sounds until the track's next note or an OFF/CUT/FADE step. One note a step.
- The `V` column is velocity on MIDI and synth instruments (0-100 → 0-127) and volume on samples.

### 2.5 Other mods that touch the same things

| Mod | What Arp Fill must respect |
|---|---|
| Variable Track Length (`tracklen.h`) | A track's own length: fill only steps 0..`ownLength`-1 |
| Humanize | Writes `m` and `V` too; it's a separate button, so the user can run it after Arp Fill |
| Legato | `G` on a note; Arp Fill doesn't write `G` and keeps a `G` the user put there |
| Conditional trigs | On CE they are the Chance FX's conditions (`CHANCE_*`); the MT+ mod id 6 was never ported. Arp Fill keeps Chance FX |
| Interpolate (`mod/interpolate`, not merged) | Ramps CC FX `a`-`f` between steps on a track; Arp Fill keeps every CC FX, so ramps stay |
| Copy to New, Templates | Carry `mods.bin`, so Arp Fill's record goes with them unchanged |
| Color Song | A block's colour stays put after an edit (as with Humanize) |
| Visualizer, Humanize, Copy to New, Trk Len | Share page 3's five free buttons (section 4.1) |
| PNEM QoL | Transpose in scale and Arp Fill both read the project's scale; the 8 track view works on the Pattern page |

Section 11 goes through every mod.

### 2.6 How other mods add screens

No mod creates display controls: Synth FX, Master FX, Song Loop and the rest reuse the controls of
the CE screen they change. Arp Fill does the same for its Key & Timing page (Fill's popup
controls). The chord pages and Rhythm need one control of its own (section 9.2). A mod's Pattern
button is a `mods::PatternButton` entry, placed at run time (`modsPatternButtons.h`).

## 3. User flow

1. **Open.** Rec (edit mode), cursor on the track or a selection, More to page 3, **Arp Fill**. Arp
   Fill keeps a copy of the pattern (section 8.1), works out the region of each track (section 6.1),
   writes the arp into it with the current settings, and opens on the page used last.
2. **Set.** Seven pages, More for the next: Key & Timing, Chords, Edit Chord, Note Order, Rhythm,
   Library, Pattern. **Shift + More** goes back a page. A button selects a column, the jog or a pad
   changes it, Left/Right move along.
3. **Preview.** Every change rewrites the region at once, from the copy, so the pattern always holds
   the arp for the current settings (decision 2). Press Play to hear it; the Pattern page shows it.
4. **Fill.** The pattern goes back to the copy, Arp Fill stores one Undo revision
   (`storePatternUndoRevision`), writes the arp again and closes. The project is marked changed.
5. **Cancel.** The pattern goes back to the copy, Arp Fill closes. No Undo revision.
6. **Undo** after Fill brings back the pattern as it was when Arp Fill opened; Redo the arp.

Arp Fill closes as Cancel if the pattern it opened on stops being the workspace pattern (section 8.2).

## 4. Screens

All mockups: `docs/mods/img/arpfill-*.svg`, from `tools/docs/mockups_arpfill.py`.

### 4.1 The button: `arpfill-button.svg`

An entry in `modPatternButtons` (`fPatternEdit.cpp`), text **Arp Fill**, press function, works in edit
mode, greyed otherwise. It takes the next of page 3's five free buttons (2-6). With Humanize, Copy to
New, Trk Len and Visual on, it's button 6 and page 3 is full: a sixth mod button would have no room
(decision 1).

### 4.2 The pages

Every page is Fill's popup with the title " Arp Fill: <page>", columns 0-4 for settings, **More** on
button 5 (seven dots, one a page), **Cancel** on 6 and **Fill** on 7. The red frame marks the selected
column. More goes to the next page and wraps from Pattern to Key & Timing; Shift + More goes to the previous
one and wraps the other way. CE's own More (the Pattern screen's pages) has no way back; this one is
Arp Fill's handler, so CE's is unchanged, and no mod uses Shift + More.

Pressing the button of the column that has the frame goes one value on, and from the last to the
first, as CE's Fill (`changeFillDataByActionButton`). Add, Delete, Load and Save act on the press and never
take the frame, and an empty column's button does nothing: on a page where the picked column is one of
these, the frame is on the setting to its left (and back on the picked column on the next page), and
Left and Right pass them. The Delete key presses the page's Delete (Chords, Library), takes out the note
the list is on with Edit Chord's Notes picked, and does nothing on the other pages.

The pages were laid out again on 2026-12-16, after the user's unit run of diag14 ("streamline the UI and
pages"): each page does one thing, Chords' Add and Delete are beside the chord they act on, and a saved
name has one place to be loaded, saved and deleted. The page count stays seven.

| Page | Mockup | Columns 0-4 | Controls |
|---|---|---|---|
| Key & Timing | `arpfill-key.svg`, `arpfill-perbar.svg`, `arpfill-tnames.svg` | Root, Scale, Time, Gate, Velocity | Fill's bars and lists |
| Chords | `arpfill-chords.svg` | Progression, Chord, Steps, Add Chord, Delete Chord | The mod's chord row (up to 8 boxes) at y 58-194; Fill's lists, shortened, under it; two buttons |
| Edit Chord | `arpfill-editchord.svg`, `arpfill-editnotes.svg` | Chord, Degree, Type, Inversion, Notes | The same; with Notes picked, two lines of hint text at the right |
| Note Order | `arpfill-order.svg`, `arpfill-orderchord.svg` | Chord (All, 1-8), Order, Start (one chord), Octaves (All), none | The same; no box outlined on All |
| Rhythm | `arpfill-rhythm.svg`, `arpfill-instruments.svg` | Rhythm, Length, Step, Level, Instrument | The mod's step row: 16 cells a row, 2 rows for 32; a step with its own instrument shows its number under the cell. Rhythm and Instrument have a list while held |
| Library | `arpfill-library.svg` | Show (Chords, Rhythms), Name, Load, Save, Delete | Two of Fill's lists, the names four columns wide (section 8.4); three buttons |
| Pattern | `arpfill-pattern.svg` | Root, Progression, Time, Gate, Order | CE's pattern view with the region; values on the labels' second line |

**Pads** (`changeByPad`). A pad picks the row in its place in the list, 0-47. Root takes the pad's note
(`mtPadBoard.getNoteFromPad`). Gate and Velocity spread their range over the 48 pads. On Edit Chord's
Notes a pad adds its note or takes it out (`toggleNote`), and the back light shows the chord's notes.

**Held lists** (Rhythm page only). Its two long lists have no room beside the steps. Holding the column's
button for `cPatternEditor::kStepPopupShowDelay` (180 ms), or the Instrument key for Instrument, opens
CE's step popup (`InterfacePopups::showHeldList`) with the list; the jog, Up, Down and the pads pick;
letting go closes it. A press shorter than that is a tap, and goes one value on if the column had the
frame. While it's open it covers Cancel and Fill, so no button does anything. CE does the same when
Note, Instrument or an FX key is held in the pattern. Everything that closes or redraws Arp Fill drops it
(`dropHeld`), and the late release then does nothing.

`arpfill-after.svg` shows the result after Fill, in CE's Micro-move/Volume view. Two Config pages:
`arpfill-bar.svg` (Project Settings → Arp Fill → Bar length) and `arpfill-names.svg` (Config → Mods →
Arp Fill → Time names).

A chord box shows the chord's number, its Steps, its Roman numeral and notes, and, when its Order or
Start differs from the default, the order and the note it starts on ("Down G4").

`arpfill-bar.svg` has Project Settings' three lines. Save on the Library page opens CE's name keyboard (as Pattern Name does), starting with the selected
name; Delete asks in CE's confirm popup. Neither is drawn: both are CE's screens with Arp Fill's title.

New strings (labels, list rows) are listed in section 13; until they exist in the source,
`check_mockups.py` reports them as not found.

## 5. Settings

Saved per project (section 8). "Inst" etc. are the screen's words.

### 5.1 Key & Timing page

| Setting | Range | Default | Notes |
|---|---|---|---|
| Root | note 0-127 (C0-G10) | the project's root note in octave 4 | Key = Root mod 12; the arp starts at Root's octave |
| Scale | CE's 39 scales | the project's scale | Chromatic builds scale chords as Major does |
| Time | 1/16, 1/12, 3/32, 1/8, 1/6, 3/16, 1/4, 5/16, 1/3, 3/8, 1/2, 3/4, 1/1, then 1/bar ... 16/bar | 1/16 | Section 6.2. A whole note is 16 steps. With Time names set to Triplet, dotted (5.7) the same list reads 1/16, 1/8T, 1/16D, 1/8, 1/4T, 1/8D, 1/4, 5/16, 1/2T, 1/4D, 1/2, 1/2D, 1/1 |
| Gate | 5%-100% in 5s, Hold | 50% | Of the time to the next note |
| Velocity | Inst, 1-100 | Inst | Written in `V` |

### 5.2 Chords page

| Setting | Range | Default | Notes |
|---|---|---|---|
| Progression | Custom, 24 ready-made, then the saved ones on the card | 1 | Sections 5.5, 8.4. Picking one copies it into the project's progression; the label shows its name until it's edited, then Custom |
| Chord | 1 to the number of chords | 1 | The same chord as on the next two pages; its box is outlined |
| Steps | 1-128 | one bar (5.7) | |
| Add Chord | button | | A copy of the picked chord goes in after it and is picked. Greyed at 8 chords |
| Delete Chord | button | | The picked chord goes; the one after it is picked. Greyed at 1 chord |

The progression's length is the sum of its chords' Steps. A region longer than that repeats the
progression; a shorter one stops where the region ends. So chords of 16, 8, 8 and 32 steps fill 64
steps exactly (`arpfill-chords.svg`).

### 5.3 Edit Chord and Note Order pages

| Page | Setting | Range | Default |
|---|---|---|---|
| Edit Chord | Degree | 1-7 (1-n for a scale of n notes, up to 12) | 1 |
| Edit Chord | Type | Custom, Triad, 7th, 9th, 6th, Power, then CE's 29 root-position MIDI Chord shapes by chord name | Triad |
| Edit Chord | Inversion | Root, 1st, 2nd, 3rd (up to the chord's notes - 1) | Root |
| Edit Chord | Notes | the chord's notes as it plays them, 1 to 6 | the Type's |
| Note Order, All | Order | Up, Down, Up-Down, Down-Up, Converge, Diverge, Random | Up |
| Note Order, All | Octaves | 1-4 | 1 |
| Note Order, one chord | Order | Same, then the seven | Same: the order on All |
| Note Order, one chord | Start | 1 to the length of the chord's cycle, shown as the note (1 B4, 2 G4, 3 D4) | 1 |

**The Type names** are the user's request (2026-12-16): they were CE's FX values (` 47`). The scale's
own Sus2 and Sus4 are gone, since CE's shapes of the same names play the same in most scales and the
list had each twice. A project or file that has them reads as CE's Sus2 and Sus4.

**Custom chords** (`Chord::own`, the user's request, 2026-12-16). 1 to 6 notes, kept as semitones from
the degree's note, low to high, none twice, so Degree and Root move them. Toggling a note on any Type
first takes the notes as the chord plays them now, in Root inversion. Picking Custom in the Type list
does the same unless the chord already has notes of its own, which then come back. So the Type list
turned past Triad onto Custom puts Inversion back on Root.

Start picks where in the chord's cycle the arp begins: with Order Down on G B D the cycle is D G B
from the top down (B4 G4 D4), and Start 2 plays G4 D4 B4 G4 ... (`arpfill-orderchord.svg`). Changing
Order puts Start back to 1. With Random the first note of the chord is the Start note and the rest
are random.

### 5.4 Rhythm page

| Setting | Range | Default |
|---|---|---|
| Rhythm | Custom, 12 ready-made, then the saved ones on the card (5.6, 8.4) | Straight |
| Length | 1-32 | 1 (Custom starts as Straight) |
| Step | 1-Length | 1 |
| Level | Rest, 10%-100% in 10s, Tie | 100% |
| Instrument | Default, then CE's Instrument popup's list in its order: synths, samples, MIDI (`listInstruments`) | Default |

Instrument is the step's instrument (the user's request, 2026-12-10). Default is the fill's instrument
(6.6). It belongs to the rhythm step, so it repeats with the rhythm, and it is saved with a rhythm in
the library. Rests and ties have no note, so their Instrument does nothing. What's saved is CE's
instrument number + 1, not the list's row.

A change that can't go further (a list at its end) leaves the progression's or rhythm's name; it used to
turn into Custom.

### 5.5 The ready-made progressions

Scale degrees; Triad and one bar (5.7) each unless shown; picked, each chord's Steps is its bars ×
the bar, Order Same, Start 1. Names are flash literals.

13 to 2026-12-16, written from general knowledge, without a source. The user asked where they came from, and
for common minor ones and ones from electronic music, under 30 in all. Now 24, checked against the pages below
on 2026-12-16. Where a page gives no length, the last chord is held to make 4 bars (our choice). A progression that is only another one
started elsewhere in its loop was left out, as was any that no page gives for a genre: no page read had one
for jungle, drum and bass or UK garage.

| Name | Chords | From |
|---|---|---|
| 1 | 1 | one chord: LANDR and eMastered both give it first for house and techno |
| 1-5-6-4 | 1 5 6 4 | Hooktheory's most used, LANDR, eMastered, Unison, Native Instruments |
| 1-6-4-5 | 1 6 4 5 | Unison (trance); in minor, Hooktheory |
| 6-4-1-5 | 6 4 1 5 | Unison (trance) |
| 1-4-5-4 | 1 4 5 4 | no page read; kept from the first list |
| 1-4-6-5 | 1 4 6 5 | Unison (trance) |
| 1-4-5-1 | 1 4 5 1 | Unison (trance) |
| 1-6-2-5 | 1 6 2 5 | Unison's vi-ii-V-I, started on 1 |
| 2-5-1 | 2 (7th), 5 (7th), 1 (7th, 2 bars) | eMastered (house), Unison (trance) |
| Canon | 1 5 6 3 4 1 4 5, half a bar each | Pachelbel's Canon; no page read |
| Blues 12 | 1 (4 bars), 4 (2), 1 (2), 5, 4, 1, 5, all CE's Dom7 | the 12-bar blues; no page read. To 2026-12-16 it used the scale's 7ths, so in Major its 1 and 4 were major 7ths, which a blues doesn't have |
| 1-6-3-7 | 1 6 3 7 | LANDR (minor) |
| 1-7-6-7 | 1 7 6 7 | Puget Sound's music theory text |
| 1-7-6-5 | 1 7 6 5 (Maj) | the Andalusian cadence: LANDR (minor), Puget Sound |
| 1-5-6-7 | 1 5 6 7 | the user's |
| 1-5-4-7 | 1 5 4 7 | Hooktheory (No Doubt, "Don't Speak") |
| 1-3-7-6 | 1 3 7 6 | Native Instruments (Avicii, "Levels") |
| 6-7-1 | 6 7 1 (2 bars) | Puget Sound ("All I Do Is Win"); Hooktheory |
| 1-6-4 | 1 6 4 (2 bars) | Native Instruments (Calvin Harris, "How Deep Is Your Love") |
| 6-1-7-5 | 6 1 (7th) 7 5 | LANDR (Porter Robinson, "Language") |
| 1-3-5-4 | 1 (7th) 3 5 (7th) 4 (Maj) | LANDR (Daft Punk, "Get Lucky") |
| 1-5-4 | 1 5 4 (2 bars), all 7th | Attack (deep house) |
| 4-6-1 | 4 6 1 (2 bars), all 7th | Attack (Masters At Work, "To Be In Love"); the key is our reading |
| 6-5 | 6 5, 2 bars each, all 7th | Attack (deep house); the key is our reading |

Maj is CE's shape, so the 5 of 1-7-6-5 and the 4 of 1-3-5-4 are major in the Minor scale too, as on those pages.
CE's Harm Min scale wouldn't do for 1-7-6-5: its 7th degree's chord is diminished.

Pages: [LANDR, EDM](https://blog.landr.com/edm-chord-progression/),
[LANDR, minor](https://blog.landr.com/great-minor-chord-progressions/),
[Hooktheory, minor](https://www.hooktheory.com/blog/minor-chord-progressions/),
[Hooktheory, 1,300 songs](https://www.hooktheory.com/blog/i-analyzed-the-chords-of-1300-popular-songs-for-patterns-this-is-what-i-found/)
(its search summary only),
[Native Instruments, EDM](https://www.native-instruments.com/blogs/blog/edm-chord-progressions),
[eMastered, house](https://emastered.com/blog/house-chord-progressions),
[Unison, trance](https://unison.audio/trance-chord-progressions/),
[Attack, deep house](https://www.attackmagazine.com/technique/passing-notes/passing-notes-deep-house-chords/),
[Puget Sound](https://musictheory.pugetsound.edu/mt21c/i-VII-VI-VII.html).

Names are degree numbers, not Roman numerals: a column fits about 9 characters, and the chord's
quality depends on the scale, or on CE's shape if it has a third, so the Chords page shows the Roman numeral with its case computed
(decision 11).

### 5.6 The ready-made rhythms

Straight (x), Accent 4 (100 60 60 60), Offbeat (- x), Gallop (x x - x), Skip (x - x x), Dotted
(x _ x), Tresillo (x--x--x-), Clave 3-2 and 2-3 (16 steps), Pulse 3 (x - -), Euclid 5 (5 in 8),
Euclid 7 (7 in 16). The user page lists each in full. x = 100%, - = Rest, _ = Tie.

### 5.7 Config settings

| Where | Setting | Range | Default | Saved |
|---|---|---|---|---|
| Project Settings → Arp Fill | Bar length | Metronome, 1-64 steps | Metronome | per project, in Arp Fill's record (8.3) |
| Project Settings → Arp Fill | Rests and ties | Mute note, Move note | Mute note | the same |
| Project Settings → Arp Fill | Note placement | Exact, Snap | Exact | the same. Was Place on the Timing page to 2026-12-16 |
| Config → Mods → Arp Fill | Arp Fill | Off, On | Off | for new projects, as every mod's switch |
| Config → Mods → Arp Fill | Time names | Fractions, Triplet, dotted | Fractions | for the unit, in `Mods/mods.cfg` as PNEM QoL's items are |

Bar length is the bar for N/bar and for a chord's default Steps. Metronome is CE's metronome bar
(6.2). Time names changes only how the Time list reads; what's saved and written is the same. 5/16
has no note name and reads 5/16 either way. Note: 3/8 is a dotted quarter (6 steps), 1/4D; the dotted
eighth is 3/16 (3 steps), 1/8D.

## 6. How the settings become steps

`tools/docs/arpfill_model.py` is this section in Python; the firmware's host tests compare against
vectors it generates (section 12.1).

### 6.1 The region

- Per track. With no selection: the cursor's track, steps 0 to its own length - 1 (Variable Track
  Length's `ownLength` with the mod on, else the pattern length). With a selection (or a column
  selection: whole tracks): each selected track, its selected steps, cut at its own length. A track
  whose region is empty is left alone.
- Time 0 is the region's first step. Chords, rhythm and the notes-per-bar grid all count from there
  (decision 6 covers the alternative, counting from the pattern's step 0).
- Each track of a multi-track selection gets the same arp.

### 6.2 Slots: when notes can start

- Interval I, in steps, as an exact fraction: a division a/b is 16a/b steps (1/16 = 1, 1/12 = 4/3,
  3/8 = 6, 1/1 = 16); N/bar is B/N with B the bar in steps.
- B is the Bar length (5.7): with Metronome, CE's metronome bar,
  `getMetronomeNumerator() * getMetronomeDenominator()` steps (16 at the default 4/4), read when the
  arp is written; otherwise the steps set.
- Slot k starts at t_k = k·I, for every k with t_k < the region's length.
- I is at least 1 step: nothing faster than 1/16 is listed, and N/bar stops at N = min(B, 32). So each
  slot gets its own step, and no step holds two notes.
- **Exact**: the slot's step is floor(t_k); its fraction f = t_k - floor(t_k) becomes `m`: none for
  f = 0, else the smallest m with 1 + (m+1)·47/100 (integer division) ≥ round(48·f), up to 47
  microsteps. So 5/bar on 16 steps puts notes on steps 0, 3, 6, 9, 12 with m -, 19, 38, 59, 78
  (`arpfill-after.svg`). Error: under 1 microstep (1/48 step), plus CE's rounding.
- **Snap**: the slot's step is round(t_k) (halves up), no `m`.

### 6.3 Which note a slot gets

1. The chord: the progression's chords in order, each lasting its Steps; the progression repeats. A
   slot takes the chord playing at t_k.
2. The chord's notes:
   - Scale types stack scale degrees on the chord's degree d (1-based), as offsets in the scale:
     Triad 0 2 4, 7th 0 2 4 6, 9th 0 2 4 6 8, 6th 0 2 4 5, Power 0 4.
     Degree j's note is Root + scale[j mod n] + 12·(j div n).
   - A fixed shape: the chord root Root + scale[d-1], plus `chordDef[v]`'s semitones.
   - Custom: the same chord root, plus each of the chord's own notes' semitones (which can be below 0).
   - Inversion i (capped at notes - 1): the lowest note goes up an octave, i times; then, if i > 0, the
     whole chord goes down an octave, so it ends on the chord's root as CE's inversions do.
3. Octaves O: the chord's notes, plus each + 12, ... + 12·(O-1), sorted.
4. Order (the chord's own, or with Same the one on All) makes the cycle the slots step through:
   - Up: low to high. Down: high to low.
   - Up-Down: up, then down without repeating the top or bottom (C E G E). Down-Up the reverse.
   - Converge: lowest, highest, 2nd lowest, 2nd highest... Diverge: Converge reversed.
   - Random: a random note of the chord each slot, never the same as the last played note when the
     chord has another. Seeded from a number saved in the settings, so a preview doesn't change while
     you edit something else; picking Random again draws a new seed. The generator is xorshift32
     (x ^= x << 13; x ^= x >> 17; x ^= x << 5), the same in the model and the firmware.
5. The slot's place in the cycle counts from the chord's start: each chord change starts the order
   again, from the chord's Start note (decision 6). Slot j of a chord plays cycle note
   (Start - 1 + j) mod the cycle's length.
6. Every slot uses up its note, whatever the rhythm says (decision 5), unless Project Settings'
   Rests and ties is Move note: then only a slot that plays moves the order on (decision 7).
7. A note outside 0-127 moves by octaves into range.

### 6.4 The rhythm

Slot k reads the rhythm's step k mod Length:

- **Rest**: no note. The note before ends by its gate as usual.
- **Tie**: no note; the note before lasts one more interval, so its gate is worked out on the longer
  time. A tie with no note before it (the region's first slot) is a rest.
- **Level** L%: a note, with V = (Velocity × L + 50) div 100 (halves round up). With Velocity Inst,
  L = 100% leaves `V` empty; under 100% `V` is L itself (L% of full velocity or volume). Changed from
  the first plan (L% of the instrument's own velocity): an instrument has no one velocity to read on
  every type, and the written value then doesn't change if the instrument is edited later.
- **Instr**: the note's instrument, or the fill's with Default (6.6).

### 6.5 Where a note ends

For a note at t with T ties after it: the end e = t + Gate × I × (1 + T). The next note is the next
slot that plays (not a rest or tie).

1. Gate Hold, or e at or after the next note: nothing. The next note ends it (CE's one note a
   track). After the last note of the region, it sounds until whatever comes after the region.
2. e - t under 1 step: a Gate Length FX `q` with the smallest v where v·47/100 ≥ round(48·(e - t)).
   It goes in FX 1 (decision 9). Gate 50% at 1/16 is `q 52`.
3. Otherwise: an OFF on the step where e falls, with `m` for its fraction (Exact) or on round(e)
   (Snap). Not written if that step is past the region, already holds the next note, or is the next
   note's step.

Rule 3 relies on `m` delaying an OFF step. The code says it does (the whole `stepToSend` is armed);
test 12.2 (d) checks it in the rig before anything else is built on it.

### 6.6 What else is written, and what is cleared

- Every step of the region first loses its note, instrument, `m` and `V`, and its Gate Length,
  Micro-move and Volume FX (`q`, `m`, `V` in an FX column), which would override what Arp Fill writes
  (decision 8). All other FX stay: Chance, CC `a`-`f`, Glide, Slice, etc.
- A note's instrument: the instrument of the first note in the track's region before the fill; else
  of the first note anywhere on the track; else CE's Fill rule (`lastUsedInstrument`, or for tracks
  9-16 `changeInstrumentInSpecificOrder(..., true)`).
- A rhythm step with its own Instr (5.4) gives its note that instrument instead. On tracks 9-16 a
  sample instrument can't play (CE's rule, 6.7), so there the note gets the fill's instrument.
- OFF steps get no instrument (as CE shows OFF: `--`).

### 6.7 Track types

| Track / instrument | Notes |
|---|---|
| Sample (tracks 1-8, instruments 1-48) | `V` is volume. Gate via `q`/OFF ends the note into the instrument's release. On a Beat Slice instrument the note picks the slice, so an arp walks slices; on a Slice one it's the pitch of the selected slice |
| Synth (S1-S3) | `V` is velocity. A part is polyphonic, but a track plays one note at a time, so the arp is one voice a track. Several tracks on one part make a polyphonic arp |
| MIDI (M01-M16) | `V` is velocity. Note-off as CE sends it. No MIDI Chord FX written (section 15) |
| Tracks 9-16 | Take only MIDI and synth instruments (CE's rule, kept) |

## 7. Threads and timing

- Everything Arp Fill does runs in the main loop: the Pattern screen's button, jog and pad callbacks,
  and `mods::update`. Nothing runs in the audio interrupt; no hook goes into `Sequencer::tick`,
  `play_microStep` or `engine.update`.
- Writing the region while the pattern plays is what CE's own editing does: the interrupt may read a
  step half-written once (for example a new note with the old instrument). CE's Fill and every
  keypress have the same window. Each rewrite writes a step's fields in the order instrument, `m`,
  `V`, FX, note, so a half-written step plays as the old note or not at all, never a new note on an
  old instrument. That ordering is the only mitigation; it's checked under `--preempt` (12.2 g).
- A rewrite is at most 16 tracks × 128 steps; the jog sends an event per detent, and a rewrite is
  done once per main-loop pass however many events came in.
- No `double`, no heap. SD access only for the library (8.4): its folder read when Arp Fill opens, one
  small file read when a saved item is picked, and Save and Delete, all in the main loop through
  `mods::FileIo` and the card guard. `memcpy` of the copy is a real call (`-fno-builtin`), fine in the
  main loop.

## 8. What is kept, and where

### 8.1 RAM

| What | Where | Size |
|---|---|---|
| The pattern copy taken at open (`strPattern`) | SDRAM, `__NOINIT(EXTERNAL_RAM)`, written whole at open | `k16TracksPatternSize` (about 16.4 KB) |
| Settings, the project's progression and rhythm | SDRAM, zeroed/defaulted by `load()` | 244 B |
| The library's names (up to 64 progressions, 64 rhythms, 32 characters each) | SDRAM, filled when Arp Fill opens | about 4.6 KB |
| Open state (page, column, region per track, pattern number) | DTCM | about 48 B |
| Ready-made tables, strings | flash | about 2 KB |
| Menu items (Project Settings → Mods, Config → Mods) | DTCM, as every mod's | about 56 B |

No ITCM, no OCRAM, no heap.

### 8.2 The copy and pattern switches

The copy is of the pattern Arp Fill opened on. If the workspace pattern changes while Arp Fill is
open (song mode moving on, a MIDI Program Change, a queued pattern), the preview must not reach that
pattern's file. Arp Fill hooks the main-loop start of a pattern load (`cFileManager` →
`startRequestedPatternLoad`, which saves the workspace pattern first) and, before that save, puts the
copy back and closes as Cancel. CE's MIDI Start in song mode starts the song in the interrupt
(`handleMidiInStart`), but the load and its save still start in the main loop since CE's 15c3d23, so
the hook is on the main-loop side.

That hook alone missed two cases, found in the audit after the diag13 device run (2026-12-16):

- A Program Change while stopped goes through `cPatternEditor::setActualPattern`, which saves the
  pattern before any load starts. It and `changeActualPattern` now call `beforePatternLoad()` first.
- When the next pattern is already loaded as Arp Fill opens, no load is left to catch: the audio
  interrupt swaps the two RAM patterns (`switchRamPatternsNow`). So Arp Fill keeps the pattern it
  opened on (`openedOn`, `openedNumber`), writes and restores only there, and `update()` closes it as
  Cancel once the unit is on another one.

**What a save writes while Arp Fill is open:** the copy, not the preview (`patternToSave()`, at CE's
autosave, `saveWorkspacePatternNow` and the song's pattern bitmask). A power cut during the preview
leaves the pattern as it was.

### 8.2.1 CE's `fillState`

Arp Fill is `fillState` 2; CE's Fill is 1, and CE's guards for it test `== 1`. Every CE path that does
something inside Fill's screen needs its own test for 2, and **`opened` must always agree with
`fillState == 2`**:

- Note does nothing in Arp Fill, and Instrument, FX1 and FX2 only what Rhythm gives them
  (`arpfillTakesStepKey`; the FX keys since 1.1, [ARPFILL_STEPFX_PLAN.md](ARPFILL_STEPFX_PLAN.md)), and no step popup shows
  over it. A held one used to end in `cancelPopups()`, which opens CE's Fill for any nonzero
  `fillState` (the diag13 fault, `PAST_FAILURES.md`).
- Rec does nothing, as in CE's Fill. Play and Stop leave the red frame and the pads alone
  (`focusOnPattern`, `lightUpPadBoard`).
- A MIDI note in edit mode sounds and isn't written (`Sequencer::handleNoteOn`).
- With performance tracks loaded (the title says "Pattern PERF": performance mode left while it plays,
  until the pattern ends) it doesn't open. A fill would mark the mix as changed, and CE would save it.
- `cPatternEditor::start()` and `stop()` both close Arp Fill, whatever `fillState` says, and `update()`
  closes it if the two ever differ, so it can't stay open behind another screen.

A CE merge that adds a `fillState == 1` test, or code that runs on a nonzero `fillState`, has to be
checked against this list. `test_arpfill_keys.py` presses every button on every page.

### 8.3 `mods.bin`

`Mod::arpfill = 18` (the next free id), record id 19, version 1, per project like every mod's
settings. Layout, little-endian, 305 bytes (`kRecordSize`), or 241 (`kRecordSizeV4`, 1.0's) while no rhythm step has an
FX, so 1.0 reads it. The older sizes are still read, told apart by their length: 193
(`kRecordSizeV3`, chords of 6 bytes without notes of their own, to arpfill-diag14), 161
(`kRecordSizeV2`, names of 16 characters, to arpfill-diag12) and 160 (`kRecordSizeV1`, also without Rests and ties):

| Bytes | What |
|---|---|
| 1 | Root (0-127) |
| 1 | Scale (0-38) |
| 1 | Progression (0 Custom, 1-24 ready-made, 255 saved, so the list can grow at its end; in the older sizes 1-13 and 14, the first list's order, put in their new places by `oldProgression`) |
| 1 | Octaves - 1 |
| 1 | Order |
| 1 | Time (list index) |
| 1 | Gate (1-20 = 5%-100%, 21 Hold) |
| 1 | Velocity (0 Inst, 1-100) |
| 1 | Rhythm (0 Custom, 1-12 ready-made, 13 saved) |
| 1 | Place |
| 1 | Last page |
| 2 | Random seed |
| 1 | Bar length (0 Metronome, 1-64 steps) |
| 1 | Number of chords (1-8) |
| 8 × 6 | Chords: degree, type, inversion, steps (1-128), order (0 Same, 1-7), start - 1. Type: 0 Triad, 1 7th, 2 9th, 3 6th, 6 Power, 7-35 CE's shapes 1-29, 36 Custom; 4 and 5, the old Sus2 and Sus4, read as 7 and 13 |
| 1 | Custom rhythm length |
| 32 | Custom rhythm levels (0 Rest, 1-10 = 10%-100%, 11 Tie) |
| 32 | Custom rhythm instruments (0 Default, else CE's instrument + 1) |
| 32 | The saved progression's name, when Progression is 255 (shown until it's edited) |
| 32 | The saved rhythm's name, when Rhythm is 13 |
| 1 | Rests and ties (0 Mute note, 1 Move note), from 2026-12-12; a 160-byte record reads as Mute note |
| 8 × 6 | Each chord's own notes, semitones from the degree's note, signed, -128 for none; from 2026-12-16 |
| 32 × 2 | Custom rhythm FX: CE's FX number (0 None) and value, from 1.1; only when a step has one |

A missing or damaged record gives the defaults (section 5), with Root and Scale from the project.
Unknown values clamp. The project keeps its own copy of the progression and rhythm, so a project
doesn't need the card's library file it was loaded from. Templates and Copy to New carry the record as they carry the
whole `mods.bin`; no 1.2.0 side file to import (1.2.0 had no Arp Fill). The project buffer is 10,496
bytes; Track Length can use 4,335 of it, so there is room, to be checked against the largest record
set at build.

Every mod's largest record at once fits the project buffer (worked out from the sources, 2026-12-17):
Color Song 5,124, Track Length 4,335, Arp Fill 305, Master FX 208, the switches 19, Slice Loop 16,
Humanize 5, imports 4, Global Swing, Resample and PNEM QoL 1 each, with 4 bytes a record and the file's 12: 10,075 of 10,496.

### 8.4 The library on the card

Saved progressions and rhythms are shared by every project on the card:

- `Mods/Arp Fill/Chords/<name>.afc` and `Mods/Arp Fill/Rhythms/<name>.afr`, one file each. A file is a
  small binary record: magic `AFC1`/`AFR1`, version, a spare byte, then the progression (count, 8 × 6
  bytes) or the rhythm (length, 32 levels, 32 instruments), the same layout as in `mods.bin` (8.3).
  A progression file is version 2, with the chords' own notes (8 × 6 bytes) after them, 103 bytes;
  version 1, 55 bytes, still reads. A rhythm file with an FX on a step is version 2, 135 bytes: the 32 FX
  and values after the instruments. With none it stays version 1, 71 bytes, which 1.0 reads.
- Names: what CE's name keyboard types (letters, digits, space, `- + @ .`), and `_`, up to 32
  characters, as CE's project names (16 to arpfill-diag12; the user asked for longer ones, cut where
  they're shown). The Chords and Rhythm pages' lists show what fits a column (about 9 characters), and
  CE's list scrolls the selected one; the Library's list, four columns wide, shows every name whole; the Delete question shows all of it. A column's value under
  its title is cut to the column (`fitValue`): CE's label limits its first line only, and a long name
  ran over the columns beside it on the unit (diag11).
- Up to 64 of each are listed, sorted by name. More files are ignored (the user page says so).
- **Save** writes `<name>.tmp` whole, then renames it to `<name>.afc`. CE's rename won't replace a
  file, so a file already there is first renamed `<name>.bak` and removed last. A power cut leaves
  the old file or the new one, never half of one: when the library is next read, a `.bak` with no
  file of its name is renamed back, a `.bak` beside its file is removed, and so is any `.tmp`.
  Saving over a name asks first, with CE's question ("This name already exists." / "Do you want to
  overwrite it?", No and Yes); No goes back to the name. The keyboard's Save only sets a flag; `update()`
  looks for the name on the card once the card is free (`checkName`), and Cancel before that drops it. The
  card is asked, not the list: FatFs ignores capitals, so "verse" is "Verse", and the list stops at 64.
- **Load** reads the selected file in the main loop, as picking it in the Progression or Rhythm list does,
  and says "Loaded" or "Couldn't load".
- **Delete** asks first, with CE's "Do you want to delete file:" and the name, then removes the file.
  Load, Save and Delete act on the list Show is on.
- Insert and Delete work on the keyboard as on CE's (Insert enters the key, Delete is backspace).
- Reads and writes go through `mods::FileIo` in the main loop, and start only when the card guard
  (`modsCardGuard.h`, `loadRequestNear`) says no pattern load is near. Otherwise they wait for the
  next pass; Save shows nothing until done.
- No access while the card is in USB storage mode: the Library page's buttons are greyed, and the
  lists show what was read before.
- A file with a name CE's keyboard can't make is left out of the list. A damaged file is listed;
  picking it changes nothing (it is read only when picked, so opening Arp Fill reads no files but the
  folder listing). Nothing is written to it.
- `Mods/` is the mods' own folder (`modsConfig.h`), already created by Config.

## 9. Display and memory budget

### 9.1 Key & Timing, Library and Pattern pages

They reuse Fill's popup controls (5 lists, 5 bars, 8 labels, the title and background) and the
pattern control, so they add nothing to the 56 KB arena. The Library page widens a list with
`display.setControlSize` and puts it back when it closes. A page shows at most the same controls as
CE's Fill popup, so its frame stays within what Fill already draws. The Pattern page is the Pattern
screen with its own labels' texts.

### 9.2 The mod's control: the chord pages and Rhythm

One control class of the mod's (`cArpFillRow`, a `cDisplayControl`), created once with the Pattern
screen's controls, drawing either the chord row or the step row. Upper bounds, to be counted by the
rig's per-call counts at build:

| Page | What it draws | Bound |
|---|---|---|
| Rhythm | 32 cells: background, bar or dot or tie bar, number | about 3 KB |
| Chords, Edit Chord, Note Order | 8 boxes: background, number, steps, numeral, the notes as one text, the order line | about 2.8 KB |

With the labels (about 1.2 KB) and, on the Chords page, three shortened lists, a frame must stay
under `kFrameControlBytes` (8,172 B). The Chords page is the tight one; if it doesn't fit, the notes
line goes first. All drawing is plain display-list words, text and number (with MCU expansion); no
other coprocessor commands. No `controlStyle` bits needed.

### 9.3 Totals

Planned: flash 16-20 KB, SDRAM 18.8 KB, DTCM 110 B. With 1.1 (2026-12-17, against the same base as 1.0):
flash +37,392 B, SDRAM +26,560 B, DTCM gap -624 B, 5,264 B left; the rest as 1.0. The settings (308 B) start as
zeros in `.bss` and `init()` gives them their defaults; as initialized data they pushed `.data` past a 2 KB boundary
and cost 2 KB of DTCM (`CE_FIRMWARE_MAP.md`, DTCM layout).

1.0, measured 2026-12-16 with `tools/mem_budget.py`
against the same tree built with `MT_HAS_ARPFILL=0`: flash +34,844 B, SDRAM +26,272 B of the mods' 1 MiB (the
pattern copy, the steps worked out, the library's names and the lists' rows, the UI's state), DTCM gap -304 B
(5,584 B left, above the 4,096 B floor; the settings, 244 B, and the Config menu items), ITCM 0, OCRAM 0,
heap 0. Card: 103 bytes a saved progression, 71 a rhythm.

Display, measured by `test_arpfill_screen.py` on the display lists CE's code really makes (2026-12-16),
each page at its fullest (8 chords of 6 notes, each with an order and start; 32 steps, each with an
instrument): Edit Chord 7,580 bytes of the frame's 8,172, Chords 6,440, Note Order 6,388, Rhythm
with a list held 5,828 (1.1, with an FX on each step too: 6,748), the Pattern page 5,708, Key & Timing 4,188, Library 1,972. Nothing is left out of any frame
(`displayList::overflows` doesn't move).

## 10. Off = CE

- Off: no Arp Fill button; nothing else runs. The record stays in `mods.bin`, the library on the card.
- `MT_HAS_ARPFILL` 0 (and `MT_NO_MODS`): none of it is built; the image is unchanged from today's.
- Notes it wrote are ordinary steps; the project opens on CE as any MT+ project does.

## 11. Conflicts, mod by mod

| Mod | Interaction | Handling |
|---|---|---|
| Humanize | Both write `m`/`V` | Separate buttons; run Humanize after Arp Fill to loosen it. No shared state |
| Global Swing | Swing delays odd steps on top of `m` | Wanted: the arp swings with the project. Not added to Arp Fill |
| Master FX, Synth FX, Synths | Sound only | None |
| Color Song | Pattern content changes; card reads | Colors stay put, as after Humanize. Both use the card guard, and only one mod's access runs at a time (main loop) |
| Variable Track Length | Region per track | Fills to the track's own length (6.1); reads `tracklen::stored` in the main loop |
| Copy to New | Copies the pattern and `mods.bin` | None; copying during Arp Fill can't happen (popup has the buttons) |
| Song Loop | Song mode | The pattern-switch guard (8.2) covers a loop moving on |
| Resample | Sample Recorder screen | None |
| Slice Loop | Slice and Beat Slice instruments | On Beat Slice, notes pick slices (6.7) |
| Legato | `G` FX | Kept; Arp Fill writes a `G` only where a rhythm step's FX is Glide (1.1) |
| Project Templates | Carries `mods.bin` | None; the library is on the card, not in the project |
| Visualizer | Page 3 button; pads | Visualizer gives the pads back in edit mode, which Arp Fill needs. Page 3 is full with all five mods on (decision 1) |
| PNEM QoL | Scale, 8 track view, Delete note full row, Track wrap | Same scale table; the Pattern page draws whichever view is set. Left/Right in Arp Fill move columns, as in Fill, not tracks |
| Interpolate (unmerged) | CC FX ramps | CC FX kept, so ramps are unchanged |
| CE's Chance conditions | Chance FX | Kept |
| CE's MIDI Chord / Arp FX | FX columns | Kept on steps that have them; such a step plays its chord on Arp Fill's note. Not removed (decision 8) |

## 12. Tests

Read before planning: `PAST_FAILURES.md` (editing paths aren't driven by the rig yet; a crash under
heavy editing was never reproduced, so `--preempt` on main-loop editing is the test for it).
All tests under 75 % CPU (`cpu_limit.py`).

### 12.1 Host tests (`core/mods/tests/test_arpfill.cpp`)

The rules in `core/mods/arpfill.h` are plain numbers (no CE types), as `tracklen.h` and
`humanize.h` are. Checked against vectors written by `arpfill_model.py`:

- chord tones for every scale × degree × type × inversion; Chromatic; notes out of range;
- every Time value: slot steps and `m` for Exact and Snap, at B = 16, 12 and 24; no two slots on one
  step;
- `m` and `q` inverses: every target microstep maps to a value within 1 microstep of it, through
  CE's own integer formulas;
- every Order on 1-15 notes; Random's no-repeat; a fixed seed's sequence;
- rhythm: rests, ties, a leading tie, levels, Velocity Inst, each step's Instrument;
- custom chords: adding, taking out, the last note, a 7th note, a note below the degree, Degree and Root;
- gate: the three cases, both FX columns full, a gate past the region, OFF on the next note's step;
- progression timing: Steps per chord, 1 to 8 chords, repeat, a region shorter than the progression,
  chord restart; per-chord Order and Start, Same, Random's first note; Add and Delete at the ends;
- Bar length: Metronome at 4/4, 3/4 and 7/8, and set values; Time names (the list's texts only);
- library files: round trip, damaged, short, wrong magic, a name at the limit;
- the record: defaults, round trip, damaged and short records, clamping.

### 12.2 Emulator rigs (`tools/emu/test_arpfill.py`, on a full build with CE's `.psyn` engines)

Through the real Pattern screen code (button and jog events as the page rigs send them):

- (a) Open, Fill: the pattern equals the model's steps, for a matrix of settings on a sample, a
  synth and a MIDI track, one and several tracks, with and without a selection.
- (b) Cancel: the pattern byte-identical to before. Fill then Undo: identical; Redo: the arp.
- (c) Variable Track Length: a 6-step track in a 16-step pattern gets 6 steps; the rest untouched.
- (d) First, before the screens: play a pattern with a note on a step with `m` and an OFF with `m`,
  capture the MIDI note-on and note-off microsteps, and check that the OFF is delayed (6.5 rule 3).
  Then play Arp Fill's 5/bar and 1/12 results and check every note-on lands within 1 microstep of
  the model's time.
- (e) FX kept and removed (6.6); instruments chosen (6.6); OFF steps.
- (f) Live: Play, then turn the jog through Time and Root for some seconds; the pattern always equals
  the model for the current settings, and Cancel restores it.
- (g) `--preempt` during (f): the interrupt fired inside the rewrite; no fault, no step played with
  an instrument from before and a note from after.
- (h) Pattern switch while open: a MIDI Program Change, and song mode moving on: the old pattern's
  file holds the original, Arp Fill closed.
- (i) `mods.bin`: settings and Custom survive Save, re-open, Save As, Templates' Save as Template and
  Copy to New. Mod Off: no button, page 3 as before.
- (j) Display: `test_arpfill_screen.py` draws every page with CE's display code and counts the frame's
  bytes at its fullest, under 8,172 with nothing left out.
- (k) `MT_NO_MODS` image identical to modular's; the mods-on image with Arp Fill Off plays a project
  identically to modular's build (the release tier's checks).
- (l) USB storage mode with Arp Fill open: no card access by Arp Fill; the Library buttons greyed.
- (m) Library on the fake card: Save, picking it in another project, saving over a name, Delete; a
  `.tmp` left behind (power cut mid-save) is ignored and the old file read. Save while song mode plays:
  the save waits for the card guard and the next pattern loads in time.
- (n) Bar length and Time names: a 3/4 metronome gives 12-step bars; Time names changes the labels and
  nothing in the pattern.
- (o) More and Shift + More: every page forwards and backwards, both wraps; Shift + More doesn't
  change the bottom bar's page behind the popup.
- (p) The button of the framed column on every setting, the frame off the buttons, the Library's
  Delete on the framed list, and the Delete key; long names as drawn are in `test_arpfill_screen.py`.
- (q) Names: every character CE's keyboard types, 32 characters, a leading space or dot; an empty name
  or only spaces keeps the keyboard; a name that differs only in capitals, or isn't among the 64
  listed, asks before replacing; Save waits while the card is lent, and Cancel drops it. The rig's card
  tells capitals apart (`test_step0.card_path`), so this section puts one that doesn't in its place.
  A Save that waits for the card writes what was there when Save was pressed, even if another project's
  settings have come in since, and Save and Delete are off until it's done.
- (r) `tools/emu/test_arpfill_keys.py`: all 33 buttons and three pads on each page, on the Library's name
  keyboard and its Delete question, on Edit Chord with Notes picked and under a held list; tapped, held past CE's popup times with key repeats, and with Shift; with the
  pattern stopped and playing. After each: `opened` and `fillState` agree, the page is whole or Arp Fill
  is gone from the screen, the preview is there or the pattern is as it was, and Arp Fill opens again.
- (s) The same script's events: a Program Change, a queued pattern with its load before and after Arp
  Fill opens, MIDI notes in edit mode, a save, a file error, a step key held while Arp Fill opens, the
  card pulled, USB storage, the power button, performance tracks loaded, PNEM QoL's 8-track view, and
  `fillState` changed under it.
- (t) From the audit (2026-12-16): Scale turned through the 5- and 6-note scales and back leaves the
  progression as it was (a degree past the scale's notes plays from the next octave and is kept);
  Inversion and Start show what plays after another Type or Octaves; a saved file that can't be read
  doesn't hold the jog; the lists are read again after USB storage or another card.
- (u) `test_arpfill.py` (r): the pads on every setting, and Edit Chord's notes against the model.
- (v) `test_arpfill.py` (s): the held lists: tap, hold, the jog, Up, Down and pads in them, and each way they
  can end (release, a pattern load, the card, More).

Then `tools/run_tests.py --tier release`, and `check_mockups.py` with the firmware's strings (the
mockups regenerated from them).

### 12.3 What the emulator can't show

Sound and timing by ear (whether 5/bar sounds even), the real screen (drawing, the frame budget on
the unit), the jog's feel, button and pad hardware, SD timing on a pattern switch and on a library
save on a real card, interrupt races in real time.

### 12.4 Hardware checklist

The unit runs so far: diag11 to diag14 (Arp Fill 1.0's pages as they were to 2026-12-16), all steps passed
on diag14. The new pages: diag15 with the project "AF3 Chords" (`make_arpfill_test_projects.py`), one chord
progression, the pads, both held instrument lists, a library save and load while playing, Fill, Undo and Redo,
the Project Settings and a project save. The user reported these passed on 2026-12-16. After a
power-off the reopened project had its settings, and the Library its saved progression (the user's report; not in the log).

Its log: 16 plays, 225 s the longest, ACD on one voice. Average 12 to 13 %, slowest block 34 %, no block over
time, the synth never over its limit, pool peak 16 of 80, free heap 72,764 B, max stack 8,017 B. The longest
main-loop gap was 41 ms.

1.1's step FX: diag16 with the project "AF4 Step FX", 2026-12-17, all steps passed (the user's report), the
power-off included. Its log: 15 plays of AF4 Step FX, 68 s the longest, ACD on one voice, and the power-off's second start. Average 8 to
14 %, slowest block 25 %, no block over time, the synth never over its limit, pool peak 15 of 80, free heap at least
71,920 B, max stack 8,469 B. The longest main-loop gap was 21 ms.

The recorder's log gives each Play's CPU figures; no step needs the user to read numbers. Left out,
as always: Break FX, performance mode, Export, per-mod Saving.

## 13. Build order

1. Rules: `core/mods/arpfill.h/.cpp` (plain numbers), `test_arpfill.cpp`, the model's vectors. Rig
   check 12.2 (d) on CE's own code first: if an OFF isn't delayed by `m`, 6.5 rule 3 changes before
   anything else.
2. Registry: `Mod::arpfill = 18`, `MT_HAS_ARPFILL` in `modsBuild.h`, `modsRegistry.cpp` "Arp Fill",
   Project Settings → Mods and Config → Mods lines, the record (8.3).
3. The button and the pages on Fill's controls; open, Fill, Cancel, the copy, Undo.
4. Live preview and the Pattern page; the pattern-switch guard (8.2).
5. The mod's control; the chord pages and Rhythm; display counts.
6. The library (8.4) and the Library page; the Config settings (5.7).
7. Rigs 12.2, release tier, `mem_budget.py`, user page and mockups from the firmware's strings,
   README row, `CE_PORT_PLAN.md` entry, `CE_FIRMWARE_MAP.md` figures.
8. Device image after the user's OK (memory: settle open changes first; bring in `origin/modular`).

## 14. Decisions

Answered by the user on 2026-12-10:

1. **Button:** page 3, like the other mods' buttons.
2. **Preview:** live. The track holds the arp while Arp Fill is open; while the pattern plays, every
   change is heard at once.
3. **What a bar is:** the metronome's bar, with a Bar length setting of its own (5.7).
4. **Own progressions and rhythms:** a library on the card that every project can use (8.4).
5. **Rests and ties** use up their note of the order.

Added by the user on 2026-12-12:

7. **Rests and ties setting:** Project Settings → Arp Fill → Rests and ties. Mute note (the default,
   decision 5, as the MIDIcake ARP's Rhythm Pattern) or Move note (as Logic's Arpeggiator grid: the
   note moves to the next step that plays). One byte at the end of the project's record; a record
   without it reads as Mute note. The order still restarts at each chord (decision 6): the user
   chose not to make that a setting.
6. **Arp start:** the order restarts at each chord, counted from the first filled step. Each chord can
   also have its own Order and Start note; by default every chord uses the Order on All from
   its first note (5.3).
7. **Root and Scale:** Arp Fill's own, starting from the project's.
8. **FX on filled steps:** a step Arp Fill writes a note or an OFF on is replaced whole, both FX
   included (changed 2026-12-10, the user's call: a fill overwrites the note, instrument, V and m,
   so the FX too). A step it leaves empty keeps its FX but Gate Length, Micro-move and Volume.
9. **Gate Length column:** FX 1, and FX 2 is left empty (changed 2026-12-10, was FX 2 or FX 1 when
   FX 2 was taken), so a later per-step FX can take FX 2.
10. **Time names:** fractions, with a setting for note names (5.7).
11. **Progression names:** degree numbers in the list, Roman numerals in the chord boxes.
12. **Nothing faster than 1/16.**
13. **Name and id:** "Arp Fill", mod id 18.
14. **Steps per chord:** each chord has its own length in steps (5.3).
15. **Number of chords:** 1 to 8, with Add and Delete (5.3).

Choices made for these answers, which the user can change:

- The library gets its own page (Library) for Load, Save and Delete; a saved item is also in the same
  lists as the ready-made ones (Progression, Rhythm).
- Bar length is per project (Project Settings); Time names is for the unit (Config → Mods), since it
  only changes how the list reads.
- Saving over a name and Delete both ask first.

Asked for later (2026-12-10):

- **Instrument** per rhythm step, in place of Rotate (my addition, taken out): the Rhythm page's fifth
  column (5.4, 6.4, 6.6).
- **Per-step FX**: left for a later version, by the user's choice, and built as 1.1 (2026-12-17): one FX a
  step, in FX 2, on the Rhythm page ([ARPFILL_STEPFX_PLAN.md](ARPFILL_STEPFX_PLAN.md)).

Asked for on 2026-12-16, after the diag14 run:

- **Chord names** in the Type list, and **the user's own notes** in a chord, picked with the pads (5.3).
- **The instrument as a list**, as CE shows it when the Instrument button is held (4.2).
- **Pads** for picking in any list (4.2).
- **The pages laid out again** (4.2). The user approved mockups of every page before the build. Turned down on
  the way: an extra page for a chord's notes, lists always on the Rhythm page, and CE's held Note screen.
- **Minor and electronic-music progressions** in the ready-made list (5.5).
- **Note placement** in Project Settings, the user's name for what was Place on the Timing page (5.7).
- Local branch `arpfill-before-ui-review` is the code before this.

**Tracker Mini, for later.** The Mini has no pads, so it would need another way to pick a chord's notes. CE has
one: on the Mini, Shift + Note puts an 8-note keyboard on the eight screen buttons
(`toggleNoteKeyboardPopup`, `functNoteActionButton`), and it sends real pad presses (`processPadsInput`).
Arp Fill takes pads through the same handler, so a Mini version has to let that key combination through
instead of taking Note away, and the two sets of eight buttons have to take turns. Read in the code; not built
or run, and the Mini's manual (1.0.0 rev. 4) doesn't describe the keyboard. Needed only if Arp Fill is offered to CE.

## 15. Added beyond the request (all optional)

- **Order** (Up, Down, Up-Down, Down-Up, Converge, Diverge, Random). The request said "if you add
  it". CE's Arp FX has Up, Down and Random.
- **Note placement** (Exact / Snap).
- **Short messages** on the Library: "Loaded", "Couldn't load", "Couldn't save" (2026-12-16).
- **The Pattern page** (preview with five settings).
- **The Library page** (asked for: the library; added: a page of its own, Delete from the unit).
- **Ready-made rhythms** (12) and the rhythm Levels as accents.
- **Chord types** beyond triads: 7th, 9th, 6th, Power, and CE's MIDI Chord shapes.

Considered and left out: swing (Global Swing and CE's Swing FX already apply), writing whole chords
with the MIDI Chord FX on MIDI/synth tracks, ratchets/rolls, octave direction (down), random
modulation of settings, MIDI input to set the chord.

## 16. Not checked

- Save speed on a slow card against the card guard's 200 ms margin (8.4).
- How the pads and the held lists feel on the unit, and how the jog's acceleration feels on long lists
  (Time has 29 rows, Type 35, Instrument 68).
- Two buttons pressed together, other than Shift with another and a held list with another.
