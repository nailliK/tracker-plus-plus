# Acid Fill

**Acid Fill** writes a random acid bassline into a track's steps: notes in your project's scale, with
accents, short notes, slides and rests. It sits next to CE's **Fill** and works like it: open it, set
its columns with the buttons under the screen and the jog wheel, then press **Fill**. **Undo** takes
the whole fill back.

While Acid Fill is open, the track already holds the line, so press **Play** and change the settings
as you listen. **Cancel** puts the steps back as they were.

- Turn it on in **Project Settings → Mods → Acid Fill** (for new projects: **Config → Mods → Acid Fill**).
- Off: the button isn't there. Notes that Acid Fill wrote stay; they are ordinary notes.

It is a port of the generator in Skinnerbox's **TimeSting** (from the Time & Timbre pack for Ableton
Live). Not affiliated with Skinnerbox or Ableton.

## Open Acid Fill

1. Turn edit mode on with **Rec**. Acid Fill only works in edit mode, as Fill does.
2. Put the cursor on the track. To fill only some steps, or several tracks, select them: hold
   **Shift** and move the cursor. With no selection, Acid Fill takes the cursor's whole track.
3. Press **More** until the page with **Acid Fill** shows: page 3, or page 4 when six mod buttons are
   on.
4. Press **Acid Fill**.

With several tracks selected, every track gets the same line. **Length** starts at the longest
selected region each time you open Acid Fill, and shorter tracks are cut to fit. A line shorter than
the region repeats until the region is full.

## The columns

Press the button under a column to select it (the red frame), then change it with the jog wheel or
**Up** and **Down**. Pressing the button of the selected column again goes one value on, and from the
last back to the first. The **pads** set the value too.

| Button | Column | What it does |
|---|---|---|
| 0 | **Generate** | Makes a new line and sets Pitch back to 0. |
| 1 | **Type** | The 16 TimeSting types: RANDOM, xANDOM, RxNDOM, RAxDOM, RANxOM, RANDxM, RANDOx, AANDxO, ACNxOM, ACxEOM, AxEEOM, xACEOM, AxCEEM, AAxIEM, AACxxx and xACIDx. They change how the line's notes are chosen, from plain random notes to the full acid pattern. |
| 2 | **Density** | More density means more notes and accents; less means more rests. |
| 3 | **Variations** | How many steps of the line are swapped for another random note. 0 leaves the line as it is. |
| 4 | **Length** | How many steps the line is before it repeats. |
| 5 | **Pitch** / **Shift** | **Pitch** moves the line up or down, in scale steps (in semitones on Chromatic). **Shift** rotates the line by that many steps. Press the button again to switch which of the two the knob and pads change; the label names the one that is active. The first press from another column only selects the column. |
| 6 | **Cancel** | Puts the steps back. Your settings are kept. |
| 7 | **Fill** | Keeps the line, as one **Undo** step. |

Left and Right move between columns. Leaving the screen, or switching pattern, while Acid Fill is
open counts as Cancel.

## What it writes

- **Notes** come from the project's scale and root note (**Project Settings → Notes scale** and
  root), on the instrument you used last.
- **Accents** are a **Volume** FX (`73` for a normal note, `100` for an accent; TimeSting's 80 and
  110).
- **Short notes** get a **Gate** FX. A note gets an OFF on the first rest after it (a gate-127 note holds through that rest and gets it on the second), also across the loop point.
- **Slides**: a note that follows a gate-127 note and has a different pitch gets a **Glide** FX. If
  the pitch is the same, it is a tie: an empty step, so the note holds.
- A step has two FX slots. A slide has no Gate, since its two slots hold Glide and Volume.

## Slides on a synth

Slides sound only when the instrument allows them. On a synth (ACD and the other synths), set:

- **Polyphony** to **1**.
- **Glide Mode** to **Legato** or **Legato O.**

The **Glide** FX is played legato by the [Legato](legato.md) mod, so turn that on too. Without it, or
with Polyphony above 1, the notes play, but they don't slide.

## Saved with the project

The settings and the seed are saved with the project, so Acid Fill opens with the same line you left.
