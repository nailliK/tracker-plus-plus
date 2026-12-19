# Arp Fill

**Arp Fill** writes an arpeggio into a track's steps: the notes of a chord, or of a chord
progression, one after another, in a key and scale, with the timing, rhythm, gate and velocity you
set. It sits next to CE's **Fill** and works like it: open it, set its columns with the buttons
under the screen and the jog wheel, then press **Fill**. **Undo** takes the whole fill back.

While Arp Fill is open, the track already holds the arp, so press **Play** and change the settings
as you listen. **Cancel** puts the steps back as they were.

- Turn it on in **Project Settings → Mods → Arp Fill** (for new projects: **Config → Mods**).
- Off: the button isn't there. Notes that Arp Fill wrote stay; they are ordinary notes.

The pictures are drawn at the screen's 800 × 480 from the firmware's layout. The dashed blue outline
marks what the mod adds. The font is close to the unit's, not the same.

## Open Arp Fill

1. Turn edit mode on with **Rec**. Arp Fill only works in edit mode, as Fill does.
2. Put the cursor on the track. To fill only some steps, or several tracks, select them: hold
   **Shift** and move the cursor. With no selection, Arp Fill takes the cursor's whole track.
3. Press **More** until the third page of buttons shows. The dots under More show the page.
4. Press **Arp Fill**.

It doesn't open while the title says **Pattern PERF**. That shows after you leave Performance mode with
the pattern playing, until the pattern ends.

![The Pattern screen with page 3 of the bottom bar: Pattern Name, Track Name, Humanize, Copy to New, Trk Len, Visual and Arp Fill, with Arp Fill marked](img/arpfill-button.svg)

*Page 3 of the bottom bar. Marked: the Arp Fill button. Its place depends on which mods are on: here
Humanize, Copy to New, Track Length and Visualizer are on too, and Arp Fill takes the last free
button.*

Arp Fill opens on the page you used last. It has seven pages: Key & Timing, Chords, Edit Chord, Note
Order, Rhythm, Library and Pattern. **More** goes to the next one. On every page:

- **More** goes to the next page; hold **Shift** and press **More** to go back a page. Both go
  round: More on Pattern goes to Key & Timing, and Shift + More on Key & Timing goes to Pattern.
- Press the button under a column to select it (the red frame), then turn the jog wheel to change
  it. Pressing the same button again also goes one step on, and from the last choice back to the
  first, as in Fill. Left and Right move between columns.
- The **pads** change the selected column too: the first pad is the top of its list, the next pad the
  row below, and so on. There are 48 pads, so use the jog wheel for the rows past the 48th. On **Root** a pad is the note it plays. On Gate and Velocity the first pad is
  the lowest value and the last pad the highest.
- **Add Chord**, **Delete Chord**, **Load**, **Save** and **Delete** are buttons: they act when you
  press them, and the red frame stays on the column you were on.
- A name too long for its column is cut off under it. In the lists, a long name scrolls while it's
  selected.
- **Cancel** closes Arp Fill and puts the steps back as they were.
- **Fill** closes Arp Fill and keeps the arp.
- **Play** starts and stops the pattern as usual. **Note** and **Rec** do nothing while Arp Fill is
  open, and **Instrument**, **FX1** and **FX2** work only on the [Rhythm](#rhythm-your-own-rhythm) page.
  **Pattern** does nothing either, unless PNEM QoL's 8-track view is on: then it switches that view on
  and off, as it does in the pattern.
- The buttons for CE's other screens (**Instrument Parameters**, **Sample Loader**, **Song** and so
  on) work: they close Arp Fill as Cancel does, then open their screen.

Your settings stay as you left them, and are saved with the project. Progressions and rhythms you
save in the [Library](#library-save-for-every-project) can be used in every project.

## Key & Timing: the key, the speed and the length of each note

![Arp Fill's Key & Timing page: Root A3, Scale Minor, Time 1/16 selected, Gate 50%, Velocity 80](img/arpfill-key.svg)

*The Key & Timing page. Marked: the page. Time is selected, on 1/16. The examples on this page are
made up.*

- **Root**: the key's root note and the octave the arp starts in, such as **A3**. With Root selected,
  a pad sets it.
- **Scale**: the key's scale. It's CE's scale list, the same as **Notes scale** in Project Settings. On
  **Chromatic** the chords are built as in Major.
- **Time**: how often a note plays. The first part of the list is note lengths: **1/16** is every
  step, **1/8** every 2 steps, **3/16** every 3, **3/8** every 6, and so on up to **1/1**, every
  16. **1/12**, **1/6** and **1/3** are triplets; **3/32** is a dotted 1/16.
  The second part is notes per bar: **5/bar** plays 5 evenly spaced notes in each bar, from
  **1/bar** to **16/bar**. In a bar shorter than 16 steps the list stops at one note a step: 12/bar in
  a bar of 12.
- **Gate**: how long each note sounds, as a share of the time to the next note: **5%** to **100%**,
  or **Hold**, which keeps each note until the next one plays, through rests.
- **Velocity**: the notes' velocity (MIDI and synth instruments) or volume (sample instruments), 1
  to 100, written in the `V` column. **Inst** leaves `V` empty, so the instrument's own velocity or
  volume plays.

![Arp Fill's Key & Timing page with Time on 5/bar, from the list's notes-per-bar part](img/arpfill-perbar.svg)

*The Time list on 5/bar. A bar is the metronome's bar (16 steps at its 4/4), unless Bar length is
set (see [Config settings](#config-settings)).*

If you prefer note names for triplets and dotted notes, set **Time names** to **Triplet, dotted**
(see [Config settings](#config-settings)). The same list then reads **1/8T** for 1/12, **1/4T** for
1/6, **1/2T** for 1/3, and **1/16D**, **1/8D**, **1/4D** and **1/2D** for 3/32, 3/16, 3/8 and 3/4.
5/16 has no note name and stays 5/16.

![Arp Fill's Key & Timing page with Time names set to Triplet, dotted: Time 1/8D selected](img/arpfill-tnames.svg)

*The Time list with Time names set to Triplet, dotted. 1/8D (a dotted 1/8, every 3 steps) is
selected.*

## Chords: the progression

![Arp Fill's Chords page: Progression Verse selected; four chords of 16, 8, 8 and 32 steps; chord 2 picked, 8 steps](img/arpfill-chords.svg)

*The Chords page. Progression is selected, on **Verse**, a progression saved in the Library. Each box
at the top is one chord: its number (top left), how many steps it lasts (top right), its name in the
scale, and its notes. Chord 4's box also shows its own order and the note it starts on (see Note
Order). Chord 2 is picked, 8 steps long. Marked: the page.*

- **Progression**: the list starts with **Custom**, then 24 common progressions, then the ones you saved
  in the Library, by their names. The common ones are written as the scale degrees they use:
  **1-5-6-4** is the chords on the 1st, 5th, 6th and 4th notes of the scale. **1** is one chord, on the
  root. The chords are built from **Scale** (Key & Timing), so the same progression sounds major in
  Major and minor in Minor. The first part of the list is best known in major keys, and the part from
  **1-6-3-7** on in minor keys; that part has the ones from house, trance and other electronic music.
  [The whole list](#the-ready-made-progressions-and-rhythms) says which is which.
  Picking one copies it into the project, ready to change. Once you change it, Progression shows
  **Custom**. Picking one doesn't change Scale.
- **Chord**: which chord **Steps**, **Add Chord** and **Delete Chord** work on. Its box is outlined.
- **Steps**: how long the chord lasts, 1 to 128 steps. A ready-made progression's chords last one bar
  each, unless [its table](#the-ready-made-progressions-and-rhythms) says otherwise.
- **Add Chord**: puts a copy of the picked chord after it, as long as that chord, and picks the copy.
  Up to 8 chords.
- **Delete Chord**: removes the picked chord. A progression keeps at least 1 chord. The Tracker's
  **Delete** button does the same.

The chords play one after another. If they add up to fewer steps than you fill, the progression
starts again; if they add up to more, it stops where the fill ends. In the picture the chords last
16, 8, 8 and 32 steps, so they fill 64 steps exactly.

## Edit Chord: what each chord is

![Arp Fill's Edit Chord page: chord 2, degree VI, Type Triad selected, 1st inversion, notes A3 C4 F4](img/arpfill-editchord.svg)

*The Edit Chord page. Chord 2 is picked: degree 6 of A minor, VI, a Triad in its 1st inversion. Type
is selected. Marked: the page.*

- **Chord**: which chord to edit, the same one as on the Chords page. **All**, at the top, sets the
  voicing of every chord at once (see [Voicing](#voicing-keep-the-chords-close)).
- **Degree**: the scale note the chord is built on, shown with its name in the scale (**vi** is minor,
  **VI** major, **iio** diminished). Most scales have 7, some 5, 6 or 8. If you change to a scale with fewer notes, a chord on a
  higher degree keeps it and counts on from the next octave: the 6th of a 5-note scale is its root, an
  octave up.
- **Type**: **Triad**, **7th**, **9th**, **6th** and **Power** are built from the scale. The names
  after them are CE's MIDI Chord shapes, which keep their shape whatever the scale (see
  [the list](#the-chord-types)). **Custom** is your own notes.
- **Voicing**: which way up the chord plays and how high. **Root**, **1st**, **2nd** and **3rd** are
  inversions (a 3rd inversion needs 4 notes): an inversion puts a higher chord note at the bottom, as
  CE's MIDI Chord FX does, so A3 C4 E4 becomes C3 E3 A3 in the 1st and E3 A3 C4 in the 2nd. **Near
  root** and **Smooth** move the chord for you; see [Voicing](#voicing-keep-the-chords-close).
- **Notes**: the chord's notes as it plays them, low to high.

### Choose the chord's notes yourself

1. On Edit Chord, pick the chord with **Chord**.
2. Press the button under **Notes**. The pads of the chord's notes light up.
3. Press a pad that isn't lit to add its note, or a lit pad to take its note out. A chord can have 1
   to 6 notes.

To take out the note the list is on, you can also press the Tracker's **Delete** button.

![Arp Fill's Edit Chord page with Notes selected: chord 2 is Custom with the notes A3, C4, F4 and the added G4](img/arpfill-editnotes.svg)

*Notes selected, after pressing the pad for G4: the chord is now A3 C4 F4 G4. Its box and Type read
**Custom**. Marked: the page.*

- A pad adds exactly the note it plays, so a chord can have notes outside the scale or an octave away.
- **Degree** and **Root** move a Custom chord's notes up or down together.
- Choosing a name in the Type list builds the chord again from that name. Your own notes aren't lost:
  choose **Custom** to have them back. The first time you choose Custom for a chord, it takes the notes
  the chord has now, as a starting point.
- To use your chord in other projects, save its progression in the Library.
- A Custom chord plays exactly the notes you set: its Voicing list has only Root to 3rd.

### Voicing: keep the chords close

Built from the scale, each chord of a progression sits on its own degree, so in **1-5-6-7** each chord
starts higher than the one before, and the arp climbs until the progression starts again. Voicing moves
the chords so they stay close.

![Arp Fill's Edit Chord page with Chord on All and Voicing Near root: the boxes of 1-5-6-7 in A minor show A3 C4 E4, E3 G3 B3, F3 A3 C4 and G3 B3 D4](img/arpfill-editall.svg)

*Edit Chord with Chord on **All**, Voicing on **Near root**: 1-5-6-7 in A minor. Only Chord and Voicing
are shown. Chords 2 to 4 have moved down an octave, so they stay around A3. Marked: the page.*

- **Near root**: the chord as built, moved by whole octaves so its lowest note is as close to **Root**
  (Key & Timing) as it can be.
- **Smooth**: the inversion and octave of the chord whose notes are closest to the chord before. Its
  lowest note stays within an octave of Root. The first chord plays as Near root.

![Arp Fill's Edit Chord page with Chord on All and Voicing Smooth: the boxes of 1-5-6-7 in A minor show A3 C4 E4, G3 B3 E4, A3 C4 F4 and G3 B3 D4](img/arpfill-editall-smooth.svg)

*The same on **Smooth**: each chord is the inversion closest to the one before. Marked: the page.*

To set every chord:

1. On Edit Chord, press the button under **Chord** and turn the jog wheel to **All**, at the top.
2. Press the button under **Voicing** and choose one. Every chord takes it, and the boxes show the notes
   each chord now plays.

- All also sets the voicing of a ready-made progression you pick afterward, and of a progression from
  the Library that has no chord on Near root or Smooth. Changing All doesn't make the progression
  **Custom**.
- Custom chords are never moved.
- With one chord picked, its own Voicing changes only that chord, and the chords after it on Smooth
  follow it.

![Arp Fill's Edit Chord page on chord 4, Voicing 2nd selected, among chords on Smooth](img/arpfill-editmixed.svg)

*Chord 4 set to its **2nd** inversion by hand, the others on Smooth. Marked: the page.*

The same 1-5-6-7 after Fill, a chord every 4 steps, Order Up:

![After Fill with every chord on Root: A3 C4 E4, then E4 G4 B4, F4 A4 C5 and G4 B4 D5, each chord higher](img/arpfill-voicing-root.svg)

*Every chord on **Root**: each chord starts higher than the one before.*

![After Fill with All on Near root: A3 C4 E4, then E3 G3 B3, F3 A3 C4 and G3 B3 D4](img/arpfill-voicing-near.svg)

*All on **Near root**: chords 2 to 4 an octave down, close to A3.*

![After Fill with All on Smooth: A3 C4 E4, then G3 B3 E4, A3 C4 F4 and G3 B3 D4](img/arpfill-voicing-smooth.svg)

*All on **Smooth**: each chord moves as little as it can from the one before.*

## Note Order: the order the notes play in

![Arp Fill's Note Order page on All: Order Up-Down selected, Octaves 1, Repeat 1](img/arpfill-order.svg)

*The Note Order page with Chord on **All**: the order every chord plays in. Order is selected.
Marked: the page.*

- **Chord**: **All** sets the order for the whole progression. A number sets an order for that chord
  only.
- **Order**: in the order of the list:
  - **Up**, **Down**, **Up-Down** and **Down-Up**: the top and bottom notes play once at each turn.
  - **Up-Dn-Up**: Up-Down starting on the middle note. C E G plays E G E C.
  - **Dn-Up-Dn**: Down-Up starting on the middle note. C E G plays E C E G.
  - **Converge**: lowest, highest, then inward. **Diverge**: Converge played backward, from the middle
    outward.
  - **Skip**: every other note going up, then the ones skipped. C E G C' E' G' plays C G E' E C' G'.
  - **Lo pedal**: the lowest note between each of the others, going up. C E G plays C E C G.
  - **Hi pedal**: the top note between each of the others, going up. C E G plays C G E G.
  - **Random**.
- **Seed** (with Chord on All, shown while All or any chord is on **Random**): which random run
  Random plays, 1 to 999. The same Seed always plays the same notes; Seed 1 is what Arp Fill played
  before it had Seed.
- **Octaves** (with Chord on All): how many octaves the arp climbs, 1 to 4.
- **Repeat** (with Chord on All): how many times each note plays before the next, 1 to 8. A rest or a
  tie in the rhythm follows **Rests and ties** (see [below](#rests-and-ties-in-the-order)): with Mute
  note it uses up one of the repeats. With Random, a new note is picked every Repeat notes.

![Arp Fill's Note Order page on All with Order Random: Seed 7 selected, Octaves 1, Repeat 1](img/arpfill-seed.svg)

*Order on **Random**: the Seed column shows, here on 7. Marked: the page.*

![Arp Fill's Note Order page on chord 4: Order Down, Start G4 selected](img/arpfill-orderchord.svg)

*The same page with Chord on 4. Chord 4 is G B D, set to play **Down**, starting on its 2nd note,
**G4**. Its box shows "Down G4".*

With one chord picked:

- **Order** starts with **Same**, which follows the order set on All.
- **Start**: the note the chord starts on, from the chord's notes in its order. In the picture, Down
  plays B4, G4, D4; Start on **2 G4** plays G4, D4, B4, G4, ... With Random, the first note is the
  Start note and the rest are random. Changing Order puts Start back on the first note.

Each chord starts its order again when it begins, from its Start note. Up-Dn-Up and Dn-Up-Dn are the
same as Up-Down and Down-Up with Start on the middle note; on All, which has no Start, they're the way to
have that.

![After Fill with Repeat 2: A3 A3 C4 C4 E4 E4, again and again](img/arpfill-repeat.svg)

*A minor, one chord, Order Up with **Repeat 2**: each note twice.*

![After Fill with Order Lo pedal: A3 C4 A3 E4, again and again](img/arpfill-pedal.svg)

*The same with Order **Lo pedal** and Repeat 1: A3 between each of the others.*

## Rhythm: your own rhythm

![Arp Fill's Rhythm page: a 16-step Custom rhythm of hits, rests and ties; step 5 selected, Level 100%, Instrument MIDI 2, and four steps with an FX](img/arpfill-rhythm.svg)

*The Rhythm page. Each box is one note of the arp. A bar is a note that plays, as loud as its
height; a dot at the bottom is a rest; a gray bar at the bottom is a tie. Steps 5 and 9 play instrument M02 (MIDI 2), shown
under their numbers; the others use the fill's instrument. Steps 3, 6, 8 and 11 have an FX, shown on the
line below. Step 5 is picked, and Instrument is selected. Marked: the page.*

- **Rhythm**: which notes play, rest or hold on. **Straight** plays every note. **Custom** is your
  own; then come the ready-made rhythms, and the ones you saved in the Library. If you change a
  ready-made or saved rhythm, your change starts from it, and Rhythm then shows **Custom**.
- **Length**: how many notes the rhythm has before it repeats, 1 to 32. A step you add is a
  rest, or has the Level it had before: set it with **Level**.
- **Step**: which of them to edit.
- **Level**: **Rest** (no note), **10%** to **100%** of Velocity, or **Tie** (the note before holds on
  through this one).
- **Instrument**: the instrument of this step's note. **Default** uses the fill's instrument (see
  [What Fill writes](#what-fill-writes)); pick any instrument to change it for this step only. A step
  with its own instrument shows the instrument's number under it. On tracks 9 to 16, a sample
  instrument can't play, so those steps use the fill's instrument there.

Rhythm and Instrument have long lists. To see one, **hold** its button: the list opens on the right.
Turn the jog wheel, or press a pad, to pick, then let go. The Tracker's **Instrument** button does the
same as the button under Instrument.

![Arp Fill's Rhythm page with the button under Instrument held: the instrument list on the right, on MIDI Channel 2](img/arpfill-instruments.svg)

*The button under Instrument held: the project's instruments, in the same order as CE's own
Instrument list. While it's open, the list covers Cancel and Fill, and the other buttons do nothing.
Marked: the list and the bottom bar.*

### An FX on a step

Each step of the rhythm can have an FX, such as a Chance on every 4th note. The rhythm repeats, so its
FX repeat with it.

1. On Rhythm, pick the step with **Step**.
2. Press **FX1** or **FX2** (they do the same here). **Level** and **Instrument** change to **FX** and
   **Value**. Right from Instrument does this too.
3. With **FX** selected, turn the jog wheel or press a pad to pick the FX.
4. Select **Value** and set it.
5. Press **Instrument**, or Left from FX, to go back to Level and Instrument.

![Arp Fill's Rhythm page in its step FX view: step 3 has Chance at 50, and the columns are Rhythm, Length, Step, FX and Value](img/arpfill-stepfx.svg)

*The step FX view, on step 3: Chance at 50. Under the boxes are each step's number, its instrument if it
has its own, and its FX as the pattern shows it: `C 50`. The line at the top right says which key changes
the view. Marked: the page.*

To see the list of FX, **hold** FX1, FX2 or the button under FX. Pick with the jog wheel, Up and Down or a pad, then
let go. After FX1 or FX2, the red frame is on Value, ready to set.

![Arp Fill's Rhythm page with FX1 held: CE's Fx list on the right, on Chance](img/arpfill-fxlist.svg)

*FX1 held: CE's own FX list, with the same FX on the same pads as in the pattern. Marked: the list and the
bottom bar.*

- The FX and their values are CE's, 44 of them, with **None** at the top.
- A newly picked FX starts at CE's first value for it, which is 0 for most. **Chance** at 0 never plays the
  note, so turn its Value up.
- The Tracker's **Delete** button takes the step's FX out.
- Changing an FX makes Rhythm read **Custom**. Picking a ready-made rhythm clears the FX. A rhythm saved in
  the Library keeps them.

Some of them act on what Arp Fill writes:

- **Gate Length**, **Micro-move** and **Volume** replace Arp Fill's own gate, timing or velocity on that
  step.
- **Rnd FX value** changes the other FX on the step, which is Arp Fill's Gate Length.
- **Arp** does nothing here: CE's Arp needs a MIDI Chord FX beside it.
- On a synth, **Panning**, **Delay Send**, **Reverb Send** and the **MACRO** FX stay on for the notes after
  it, as they do when you enter them yourself. Put the FX with another value on a later step to change it
  back.
- On a rest or a tie, the FX is still written, at the start of that step. It goes to the step's
  Instrument.
- Where the note before ends with an OFF on a rest or a tie, only the FX that leave the OFF alone are
  written: Off, Panning, Micro-tune, Tempo, Swing, Delay Send, Reverb Send and the CC / MACRO ones.

### Rests and ties in the order

A rest or a tie still uses up its note of the arp: the order keeps its place, and the rhythm only
chooses which notes sound. To have every note of the order play instead, set **Rests and ties** to
**Move note** (see [Config settings](#config-settings)).

## Library: save for every project

![Arp Fill's Library page: Show Chords, the names Chorus A and Verse, Load, Save and Delete](img/arpfill-library.svg)

*The Library page, with two saved progressions. The names are made up. Marked: the page.*

The Library keeps progressions and rhythms on the SD card, so every project can use them. Saved
ones also appear at the end of the Progression list (Chords page) and the Rhythm list (Rhythm page).

- **Show**: **Chords** lists the saved progressions, **Rhythms** the saved rhythms. Load, Save and
  Delete work on the one that's shown.
- **Name**: the saved ones' names.
- **Load**: uses the selected one in this project. The steps change at once. A progression brings its
  chords with their Steps, types, inversions and notes, and each chord's own Order and Start. A rhythm
  brings its Length, Levels, instruments and FX. The rest of your settings stay as they are.
- **Save**: saves the project's progression or rhythm. Type a name with the keyboard, as for a
  pattern name. A name can have up to 32 characters, as a project's can. To replace a saved one,
  select it first and keep its name: Arp Fill asks before it replaces it. Capitals don't make a name
  different: **verse** replaces **Verse**, after asking.
- **Delete**: deletes the selected one from the card, after asking. The Tracker's **Delete** button
  does the same. Projects that used it keep their own copy.

Up to 64 of each are listed. They're kept in the card's `Mods/Arp Fill` folder. The Library can't be
used while the card is connected to a computer as USB storage.

## Pattern: see and hear it

![Arp Fill's Pattern page while the pattern plays: the arp in track 1, with Root, Progression, Time, Gate and Order on the bottom bar](img/arpfill-pattern.svg)

*The Pattern page, playing. The arp is in track 1: the Verse progression in A minor, 1/16, Up-Down,
Gate 50% written as Gate Length (`q 52`) in FX 1. Marked with dashes: the arp's steps, the bottom
bar and the title. The solid blue line round the page, under the title bar, is Arp Fill's own.*

The Pattern page shows the pattern with the arp in it, and five of the settings: **Root**,
**Progression**, **Time**, **Gate** and **Order** (the order set on All). Change them here while the
pattern plays. The blue line round the page and **Arp Fill** at the top right show that Arp Fill is
still open: **Fill** keeps the arp, **Cancel** puts the track back.

## What Fill writes

![After Fill with Time 5/bar, in the Micro-move view: notes on steps 1, 4, 7, 10 and 13 with m values, OFF steps between](img/arpfill-after.svg)

*After Fill, with Root C4, Major, Progression 1, Time 5/bar, Gate 50%, Velocity 80, in CE's Micro-move
and Volume view (press **Note** on the note column). Marked: the filled track. Five notes in 16
steps: each one sits on the step before its place, with an `m` that delays it, and an OFF, also
delayed, ends it at 50%.*

For each step it fills, Arp Fill writes:

| Column | What it writes |
|---|---|
| Note | the arp's note, or OFF where a note's gate ends on a later step |
| Instrument | the rhythm step's Instrument if it has one; else the instrument of the first note it replaces on that track; else that of the track's first note; on an empty track, the instrument you used last, as Fill does |
| `m` (Micro-move) | the delay of a note or OFF that falls between steps, with Note placement on Exact |
| `V` (Volume) | Velocity times the rhythm's Level; with Inst, empty at 100% and the Level itself below it |
| FX | both FX are replaced: a Gate Length FX (`q`) in FX 1 where a note ends before the next step, otherwise nothing; the rhythm step's [FX](#an-fx-on-a-step) in FX 2, otherwise nothing |

Steps it fills but has no note, OFF or FX for are left without a note. They keep their other FX, apart from
Gate Length, Micro-move and Volume FX, which it removes since they would change its notes. Where a synth
or MIDI note was, the step still shows its instrument, such as `S1`, as after CE's own Delete. It plays
no note.

- It fills each track only up to that track's own length, with
  [Variable Track Length](tracklength.md) on.
- With several tracks selected, each gets the same arp, on its own instrument.
- On a MIDI or synth instrument `V` is velocity; on a sample instrument it is volume. On a Beat
  Slice instrument the notes choose slices.

## Examples

Each one fills an empty track of a 64-step pattern. A new project's patterns have 32 steps: to change
that, use **Length** on the first page of buttons. An empty track plays the instrument you used last; in
the pictures that's Synth 1 (`S1`), with drums on the other tracks.

Arp Fill keeps the settings of the last fill, so each example sets everything it needs. It also opens on
the page you used last: if that isn't **Key & Timing**, press **More** until the title says so. To try
another example on the same track, press **Undo** first.

### 1. A simple arp in A minor

1. [Open Arp Fill](#open-arp-fill) on the empty track.
2. On **Key & Timing**, set **Root** to **A3**, **Scale** to **Minor**, **Time** to **1/16**, **Gate** to
   **50%** and **Velocity** to **Inst**.
3. Press **More**. On **Chords**, set **Progression** to **1**.
4. Press **More** twice. On **Note Order**, set **Chord** to **All**, **Order** to **Up-Down** and
   **Octaves** to **1**.
5. Press **More**. On **Rhythm**, set **Rhythm** to **Straight**.
6. Press **Play** to hear it, then **Fill** to keep it.

![Example 1 after Fill: track 1 has A3, C4, E4, C4 again and again, one note on every step, with q 52 in FX 1](img/arpfill-example1.svg)

*Steps 1 to 15 after Fill. A3 C4 E4 C4 repeats every 4 steps. `q 52` is the 50% Gate. Marked: the arp.*

### 2. Four chords, one with an added note

1. Open Arp Fill on the empty track. On **Key & Timing**, set **Root** to **A3**, **Scale** to
   **Minor**, **Time** to **1/8**, **Gate** to **100%** and **Velocity** to **Inst**.
2. Press **More**. On **Chords**, set **Progression** to **1-6-3-7**: Am, F, C and G, 16 steps each.
3. Press **More**. On **Edit Chord**, set **Chord** to **2/4**: F4 A4 C5.
4. Press the button under **Notes**. The pads of F4, A4 and C5 light up. Press the pad for **E5**: with
   CE's default pad layout, it's the 4th pad to the right of the C5 pad. Type now reads **Custom**.
5. Press **More**. On **Note Order**, set **Chord** to **All**, **Order** to **Up** and **Octaves** to
   **1**.
6. Press **More**. On **Rhythm**, set **Rhythm** to **Straight**.
7. Press **Fill**.

![Example 2 after Fill, steps 10 to 24: the first chord's E4, A3 and C4, then F4, A4, C5 and E5 from step 17, a note on every other step](img/arpfill-example2.svg)

*Steps 10 to 24 after Fill, where the second chord begins: F4 A4 C5 E5 from step 17. Marked: the arp.*

### 3. Two instruments in one arp

1. Open Arp Fill on the empty track. On **Key & Timing**, set **Root** to **A3**, **Scale** to
   **Minor**, **Time** to **1/16**, **Gate** to **50%** and **Velocity** to **Inst**.
2. Press **More**. On **Chords**, set **Progression** to **1**.
3. Press **More** twice. On **Note Order**, set **Chord** to **All**, **Order** to **Up** and **Octaves**
   to **1**.
4. Press **More**. On **Rhythm**, set **Rhythm** to **Accent 4**: a loud note, then three at 60%.
5. Set **Step** to **3**.
6. Hold the button under **Instrument**, turn the jog wheel to your second instrument (here Synth 2), and
   let go.
7. Press **Fill**.

![Example 3 after Fill, in the Volume view: A3, C4 and E4 in turn, steps 3, 7, 11 and 15 on S2, the rest on S1, V 60 on all but steps 1, 5, 9 and 13](img/arpfill-example3.svg)

*Steps 1 to 15 after Fill, with `V` showing (press **Note** on the note column). Steps 3, 7, 11 and 15
play Synth 2 (`S2`). The chord has 3 notes and the rhythm 4 steps, so Synth 2 gets a different note each
time: E4, A3, C4. Marked: the arp.*

### 4. An FX on some of the notes

1. Follow example 1 up to step 4.
2. Press **More**. On **Rhythm**, set **Rhythm** to **Accent 4**: a loud note, then three at 60%.
3. Set **Step** to **2**. Hold **FX1**, turn the jog wheel to **C - Chance**, and let go. Rhythm now reads
   **Custom**.
4. The red frame is on **Value**: set it to **50**.
5. Set **Step** to **4**. Hold **FX1**, turn the jog wheel to **R - Roll**, and let go. Set **Value** to
   **4**.
6. Press **Fill**.

![Example 4 after Fill: A3, C4, E4, C4 with q 52 in FX 1, C 50 in FX 2 on steps 2, 6, 10 and 14, and R 4 on steps 4, 8 and 12](img/arpfill-example4.svg)

*Steps 1 to 15 after Fill. The 2nd of every 4 notes plays about half the time (`C 50`), and the 4th repeats
(`R  4`). The FX are in FX 2, beside Arp Fill's `q 52`. Marked: the arp.*

## Config settings

![Config, Project Settings, Arp Fill: Bar length Metronome, Rests and ties Mute note, Note placement Exact](img/arpfill-bar.svg)

*Config → Project Settings → Arp Fill. Marked: the group and its settings.*

- **Bar length**: the bar that **N/bar** and the ready-made progressions' chords use. **Metronome** (the
  default) is the metronome's bar: 16 steps at 4/4, 12 at 3/4. Or set 1 to 64 steps, for this project
  only.
- **Rests and ties**: what a rest or a tie does to the order. **Mute note** (the default): it uses
  up its note, and the order goes on past it. **Move note**: the next note that plays takes it, so
  every note of the order plays. With C E G going up and the rhythm play, rest, play, play: Mute
  note plays C, G, C; Move note plays C, E, G. For this project only; it changes the next fill, not
  notes already written.
- **Note placement**: where a note that falls between two steps goes. **Exact** (the default) puts it
  on the step before and delays it with Micro-move (`m`), so 5/bar or 1/12 play evenly. **Snap** moves
  it to the nearest step and writes no `m`. For this project only.

![Config, Mods, Arp Fill: Arp Fill On, Time names Fractions](img/arpfill-names.svg)

*Config → Mods → Arp Fill. Marked: the group and its settings.*

- **Arp Fill**: On turns Arp Fill on for new projects.
- **Time names**: **Fractions** (1/12, 3/16) or **Triplet, dotted** (1/8T, 1/8D), for the whole
  unit. It changes only how the Time list reads.

## Settings

They're on Arp Fill's pages, or in Config where the table says so, and saved with the project, as are its
progression and rhythm. Time names is the unit's.

| Page | Setting | Range | Default |
|---|---|---|---|
| Key & Timing | Root | C0 to G10 | the project's root note, octave 4 |
| Key & Timing | Scale | CE's scales | the project's scale |
| Key & Timing | Time | 1/16 to 1/1, 1/bar to 16/bar (as many as the bar has steps) | 1/16 |
| Key & Timing | Gate | 5% to 100%, Hold | 50% |
| Key & Timing | Velocity | Inst, 1 to 100 | Inst |
| Chords | Progression | Custom, 24 ready-made, saved ones | 1 |
| Chords | 1 to 8 chords, each chord's Steps | 1 to 128 | one chord, one bar |
| Edit Chord | each chord's Degree, Type, Voicing | the scale's notes, up to 8; [the types](#the-chord-types); Root to 3rd, Near root, Smooth | 1, Triad, Root |
| Edit Chord | Voicing on All (what new progressions take) | Root to 3rd, Near root, Smooth | Root |
| Edit Chord | each chord's Notes | 1 to 6 notes | the Type's |
| Note Order | Order on All | Up, Down, Up-Down, Down-Up, Up-Dn-Up, Dn-Up-Dn, Converge, Diverge, Skip, Lo pedal, Hi pedal, Random | Up |
| Note Order | Seed | 1 to 999 | 1 |
| Note Order | Octaves | 1 to 4 | 1 |
| Note Order | Repeat | 1 to 8 | 1 |
| Note Order | each chord's Order, Start | Same and the twelve orders; its notes | Same, the first note |
| Rhythm | Rhythm | Custom, 12 ready-made, saved ones | Straight |
| Rhythm | Length, each step's Level and Instrument | 1 to 32; Rest, 10% to 100%, Tie; Default or any instrument | Straight |
| Rhythm | each step's FX and Value | None or CE's 44 FX; CE's values for each | None |
| Project Settings | Bar length | Metronome, 1 to 64 steps | Metronome |
| Project Settings | Rests and ties | Mute note, Move note | Mute note |
| Project Settings | Note placement | Exact, Snap | Exact |
| Config → Mods | Time names (whole unit) | Fractions, Triplet, dotted | Fractions |

## The chord types

**Triad**, **7th**, **9th**, **6th** and **Power** take their notes from the scale, counting from the
chord's degree: notes 1 3 5; 1 3 5 7; 1 3 5 7 9; 1 3 5 6; and 1 5. The others have the same shape on
every note. This is each one built on C:

| Type | Its notes on C |
|---|---|
| Sus2 | C D G |
| Sus2#5 | C D G# |
| Dim | C D# F# |
| Min | C D# G |
| Maj | C E G |
| Aug | C E G# |
| Sus4 | C F G |
| Stack 4 | C F A# |
| Open4 | C F C (high) |
| Sus#4 | C F# G |
| Open5 | C G C (high) |
| OpenSus2 | C G D (high) |
| 6sus2 | C D G A |
| Sus2b7 | C D G A# |
| Sus2maj7 | C D G B |
| Dim7 | C D# F# A |
| m7b5 | C D# F# A# |
| m(b6) | C D# G G# |
| Min6 | C D# G A |
| Min7 | C D# G A# |
| mMaj7 | C D# G B |
| Maj6 | C E G A |
| Dom7 | C E G A# |
| Maj7 | C E G B |
| Aug add6 | C E G# A |
| Aug7 | C E G# A# |
| AugMaj7 | C E G# B |
| 7sus4 | C F G A# |
| Sus4maj7 | C F G B |

## The ready-made progressions and rhythms

Progressions best known in major keys. Each chord is a Triad and lasts a bar, unless the table says
otherwise:

| Progression | Its chords, in scale degrees | In C Major |
|---|---|---|
| 1 | 1 | C |
| 1-5-6-4 | 1, 5, 6, 4 | C G Am F |
| 1-6-4-5 | 1, 6, 4, 5 | C Am F G |
| 6-4-1-5 | 6, 4, 1, 5 | Am F C G |
| 1-4-5-4 | 1, 4, 5, 4 | C F G F |
| 1-4-6-5 | 1, 4, 6, 5 | C F Am G |
| 1-4-5-1 | 1, 4, 5, 1 | C F G C |
| 1-6-2-5 | 1, 6, 2, 5 | C Am Dm G |
| 2-5-1 | 2, 5, 1 (2 bars), all 7th | Dm7 G7 Cmaj7 |
| Canon | 1, 5, 6, 3, 4, 1, 4, 5 (half a bar each) | C G Am Em F C F G |
| Blues 12 | 1 (4 bars), 4 (2), 1 (2), 5, 4, 1, 5, all Dom7 | C7 F7 C7 G7 F7 C7 G7 |

Progressions best known in minor keys. Set **Scale** to **Minor** for these:

| Progression | Its chords, in scale degrees | In A Minor | Where you may know it from |
|---|---|---|---|
| 1-6-3-7 | 1, 6, 3, 7 | Am F C G | pop and dance music |
| 1-7-6-7 | 1, 7, 6, 7 | Am G F G | Rolling in the Deep |
| 1-7-6-5 | 1, 7, 6, 5 (Maj) | Am G F E | flamenco; called the Andalusian cadence |
| 1-5-6-7 | 1, 5, 6, 7 | Am Em F G | |
| 1-5-4-7 | 1, 5, 4, 7 | Am Em Dm G | Don't Speak |
| 1-3-7-6 | 1, 3, 7, 6 | Am C G F | EDM: Levels |
| 6-7-1 | 6, 7, 1 (2 bars) | F G Am | hip-hop and EDM: All I Do Is Win |
| 1-6-4 | 1, 6, 4 (2 bars) | Am F Dm | house: How Deep Is Your Love (Calvin Harris) |
| 6-1-7-5 | 6, 1 (7th), 7, 5 | F Am7 G Em | EDM: Language |
| 1-3-5-4 | 1 (7th), 3, 5 (7th), 4 (Maj) | Am7 C Em7 D | disco and house: Get Lucky |
| 1-5-4 | 1, 5, 4 (2 bars), all 7th | Am7 Em7 Dm7 | deep house |
| 4-6-1 | 4, 6, 1 (2 bars), all 7th | Dm7 Fmaj7 Am7 | deep house: To Be in Love |
| 6-5 | 6, 5 (2 bars each), all 7th | Fmaj7 Em7 | deep house |

**1-7-6-5** and **1-3-5-4** have one chord with a note outside the Minor scale. That chord has the Type
**Maj**, so it's major in any scale. To keep it in the scale, set its Type to Triad on Edit Chord.

| Rhythm | Its notes (x plays, - rests, _ ties, a number is its Level) |
|---|---|
| Straight | x |
| Accent 4 | 100 60 60 60 |
| Offbeat | - x |
| Gallop | x x - x |
| Skip | x - x x |
| Dotted | x _ x |
| Tresillo | x - - x - - x - |
| Clave 3-2 | x - - x - - x - - - x - x - - - |
| Clave 2-3 | - - x - x - - - x - - x - - x - |
| Pulse 3 | x - - |
| Euclid 5 | x - x x - x x - |
| Euclid 7 | x - - x - x - x - - x - x - x - |
