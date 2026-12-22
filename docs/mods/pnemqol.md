# PNEM QoL

Small workflow features for the Global Mixer and the Pattern screen. Designed and written by
[P-N-E-M](https://github.com/P-N-E-M) for their CE fork,
[PNEM CE](https://github.com/P-N-E-M/tracker-ce), and ported here as one mod. See [Credits](#credits).

| Item | What it does | Starts |
|---|---|---|
| **Synth Mute** | The button under a synth on the Global Mixer's pages 3 and 4 mutes that synth; Shift + the button solos it. | On |
| **Align mute keys** | Shift + a button under the screen mutes the tracks you can see, not always tracks 1–8. | Off |
| **Track wrap** | Left on the first track goes to the last one; Right on the last track goes to the first. | Off |
| **Navigate within track** | Left and Right go through a track's columns before moving on to the next track. | Off |
| **8 track view** | The Pattern screen opens with 8 tracks, and a tap on Pattern switches between 8 and 4. | Off |
| **Delete note: full row** | Delete on the Note column clears the whole step on synth and MIDI tracks too. | Off |
| **Transpose** | With In scale, the jog moves notes along the project's scale. One setting per project. | Chromatic |

- PNEM QoL is one switch for the whole unit, in **Config → Mods → PNEM QoL**, with a switch per
  item under it. It starts Off. With PNEM QoL Off, every item works as in CE.
- Transpose is saved with each project, in **Project Settings → PNEM QoL**. It works only while
  PNEM QoL is On.

The pictures are drawn from the firmware's code, at the screen's 800 × 480. The dashed blue outline
marks what the mod adds or changes. The font is close to the unit's, not the same.

## Turn it on

1. Press **Config**, pick **Mods**, then **PNEM QoL**.
2. Set the first line, **PNEM QoL**, to **On**.
3. Set each item below it to **On** or **Off**. The right-hand column says what the selected line
   does.

![Config, Mods, PNEM QoL: the PNEM QoL switch and the six items, all On, the switch selected with its description](img/pnemqol-config.svg)

*The PNEM QoL group, every line On. Marked: the group's lines, which the mod adds.*

These switches belong to the unit, not to a project: they stay as you set them in every project.

## Synth Mute

On the **Global Mixer**'s third page (**Global Mixer 3/3**), Synths 1 to 3 are in columns 5–7:

1. Press and release the button under a synth to mute it. Its label says **Unmute**, and its level,
   fader and meter turn gray. Press it again to unmute.
2. Hold **Shift**: the labels say **Solo**. Shift + a synth's button solos it: the other synths are
   muted. Shift + the same button again (now **Unsolo**) unmutes them all.
3. Turning the encoder while you hold a synth's button changes its gain as in CE, and doesn't mute it
   when you let go.

![The Global Mixer's third page: the synths' headers PERC, ACD and FAT, ACD muted (Unmute, its level, fader and meter gray), Mute under the other two](img/pnemqol-mixer.svg)

*Synth 2 muted. Marked: the synths' headers, their Mute and Unmute labels, and the muted synth's
grayed column.*

![The Global Mixer's third page with Shift held: PERC soloed (Unsolo), ACD and FAT muted by the solo (Solo, gray)](img/pnemqol-mixer-solo.svg)

*Shift held, Synth 1 soloed. Marked: the same.*

With more synths in `my-settings.h`, the Global Mixer has a page more for each eight of them after the
third (**Synth Mixer 4/4** with six synths). The same works there, a synth under each button; a button
with no synth above it does nothing.

![The Synth Mixer's fourth page with six synths: Synths 4 to 6 with their headers OXIDE, PERC 2 and ACD 2, PERC 2 muted (Unmute, its level, fader and meter gray); the other five columns covered](img/pnemqol-mixer4.svg)

*Six synths, Synth 5 muted. Marked: the synths' headers, their Mute and Unmute labels, and the muted
synth's grayed column.*

- The headers show each synth's model instead of Synth 1, Synth 2 and so on. Two synths with the same model get
  their number after it (**ACD 2**, **ACD 3**). A synth with no model says **Off** and is gray.
- A muted synth keeps playing silently, so it comes back at once, in time, when you unmute it. Its
  delay and reverb sends and its Synth FX are muted with it. The sound fades out and back in over
  about 3 ms, so there's no click.
- Mutes aren't saved. Every synth plays again when you open a project, or when you turn Synth Mute or
  PNEM QoL Off.
- Delay, Reverb, Dry Mix and Line In mute and solo as in CE.

## Align mute keys

In CE, Shift + a button under the screen mutes tracks 1–8, or 9–16 when the cursor is on a MIDI
track, whatever is on screen. With Align mute keys, the eight buttons are the eight tracks that end
with the last track on screen:

1. On the Pattern screen, hold **Shift**. Each label shows its track's name, over **Mute** or
   **Unmute**.
2. Press a button to mute or unmute the track named on it.
3. With **Rec** held too, the same buttons arm the same tracks for Live REC.
4. Shift + Left or Right selects tracks as in CE. When that scrolls the screen, the labels follow.

![The Pattern screen in the 4-track view on Track 7 to Midi 10, Shift held: the buttons mute Track 3 to Midi 10, the last button the last track on screen; Midi 10 muted](img/pnemqol-pattern4.svg)

*The 4-track view on Track 7 to Midi 10: the buttons are Track 3 to Midi 10, so the last four are
the four tracks on screen. Midi 10 is muted. Marked: the buttons' labels.*

![The Pattern screen in the 8-track view on Track 5 to Midi 12, Shift held: each button mutes the track above it; Midi 10 muted](img/pnemqol-pattern8.svg)

*The 8-track view on Track 5 to Midi 12: each button is the track above it. Midi 10 is muted.
Marked: the buttons' labels.*

With fewer tracks than the screen holds (a project with **Max tracks** at 4, say), the buttons start
at Track 1, and a button past the last track has no label and does nothing.

## Track wrap

On the Pattern screen, **Left** on the first track goes to the last track, and **Right** on the last
track goes to Track 1. With Shift held (selecting tracks), the arrows stop at the ends as in CE.

## Navigate within track

On the Pattern screen, **Left** and **Right** move the cursor through the track's columns: Note,
Instr, FX1, FX2, in the 4-track view. Past FX2 the cursor goes to the next track's Note column;
past Note, to the previous track's FX2. In the 8-track view it goes through the columns on screen.
With Shift held the arrows select tracks as in CE. With Track wrap On too, the cursor goes from the
last track's last column to Track 1's first.

## 8 track view

- After the Tracker starts, the Pattern screen opens in the 8-track view: Note and Instr for each
  of 8 tracks (the second picture under Align mute keys).
- A tap on **Pattern** (press and release, nothing else) in the 4-track view switches to the
  8-track view. A tap in any 8-track view goes back to 4 tracks, as in CE.
- Pattern held with Note, Instr, FX1 or FX2 picks the columns as in CE. Shift + Pattern stays
  Shift + Pattern (Visualizer's switch, for one).

## Delete note: full row

In CE, **Delete** on the Note column clears the whole step on a sample track, but only the note on
a synth or MIDI track, leaving its instrument and FX. With this item On, it clears the whole step on
every track. On the other columns Delete works as in CE.

## Transpose in scale

1. In **Config → Project Settings**, set **Notes scale** and **Root note** (CE's settings for the
   pads).
2. In **Config → Project Settings → PNEM QoL**, set **Transpose** to **In scale**.

![Config, Project Settings, PNEM QoL: Transpose on In scale, with its description](img/pnemqol-transpose.svg)

*Project Settings' PNEM QoL group. Marked: the Transpose line, which the mod adds.*

3. On the Pattern screen, turning the jog on the Note column moves a note to the next note of the
   scale, up or down. A note outside the scale goes to the nearest one in the scale that way.
4. With several notes selected, each one moves one step of the scale, so a chord becomes the next
   chord of the scale.
5. Octave moves (Shift + jog) still move by 12 semitones.

With **Chromatic**, or a **Notes scale** of **Chromatic**, the jog moves by semitones as in CE.
Transpose is saved with the project. CE opens a project saved with it and ignores the setting.

## Credits

Every item here is P-N-E-M's design and code, from [PNEM CE](https://github.com/P-N-E-M/tracker-ce)
(PNEMv2), P-N-E-M's firmware for the Tracker+ built on Polyend's Tracker CE. Modular-Trackular Plus
ports them as one mod, with a switch for each item in Config > Mods. P-N-E-M's code is under CE's
license, as is this port; see [NOTICE.md](../../NOTICE.md), section 10. PNEM CE has more features
than these; get it from [its releases](https://github.com/P-N-E-M/tracker-ce/releases/latest).
