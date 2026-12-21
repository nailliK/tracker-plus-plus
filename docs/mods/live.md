# Live mode

Play the Tracker from a computer, with patterns you type. You write a line in
[TidalCycles](https://tidalcycles.org)' language in the editor
[tracker-live](../../tracker-live/README.md), press a key, and the Tracker plays it with your
project's samples and synths. Change the line, press the key again, and the new version takes over
at the next bar.

- Turn it on in **Config → Mods → Live mode**. It's one switch for the whole unit.
- Off: there is no Live button, and nothing changes.

The pictures are drawn from the firmware's code, at the screen's 800 × 480. The dashed blue outline
marks what the mod adds. The font is close to the unit's, not the same.

![Config, Mods, with the Live mode line marked](img/live-config.svg)

*Config → Mods. Marked: the Live mode line.*

## Set up once

1. Put an empty file called `.develop` on the card, in its main folder. It turns on the USB
   connection that the editor needs. Switch the Tracker off and on.
2. Set **Config → Mods → Live mode** to On.
3. Connect the Tracker to the computer over USB and start the editor.
   [Its README](../../tracker-live/README.md) says how, and what you can type.

## Start playing

1. Open the project whose sounds you want to play.
2. On the Pattern screen, press **More** until **Live** shows, just left of it. It's always in that
   place, in edit mode or not.

![Page 4 of the Pattern screen's buttons, with Live marked](img/live-button.svg)

*Page 4 of the buttons. Marked: Live, left of More.*

3. Press **Live**. The Live screen opens. Live itself is still Off, and your song still plays.

![The Live screen with Live Off](img/live-off.svg)

*The Live screen, Off. All of it is the mod's.*

4. Press the button under **Live**. It says On, and your song goes silent.
5. Press **Play**. Patterns wait until the Tracker plays.
6. In the editor, type `d1 $ sound "kick*4"`, with the name of one of your samples, and press `^E`.

![The Live screen with Live On and patterns playing](img/live-on.svg)

*The Live screen, On, with an editor connected and the Tracker playing.*

Press the button under **Live** again to turn it Off. Every Live pattern stops and is gone from the
Tracker, and your song is heard again. The text stays in the editor. Live is also Off after every
power-on, and when you open or start a project.

You can leave the screen with **Back** or any other screen button. Live plays on.

## The screen

There are 16 rows, `d1` to `d16`, one for each pattern. `d1` plays on track 1, `d2` on track 2, and
so on.

| Row says | Meaning |
|---|---|
| `playing` | You hear this pattern. |
| `waiting` | It starts at the next bar, or when you press Play. |
| `muted` | It runs on silently. You muted it in the editor, or its track is muted on the Tracker. |
| `failed` | Something went wrong while it played. The editor says what. An older version may play on. |
| `empty` | There is no pattern. |
| `no track` | The project has fewer tracks than this, so the row can't play. |

Under that is the instrument or synth the pattern played last. Long names are cut.

On the right:

- **Editor connected** or **No editor**.
- **Tempo**, and a triangle while the Tracker plays or a square while it's stopped.
- **Memory** and **Load**: how full Live mode's working memory gets, and how much of the Tracker's
  time its turns take. Load counts the song's sound work during those turns too, so a busy song
  makes it read higher. They show `--` while Live is Off. If Load stays high, use fewer or simpler patterns.

If Live can't be turned on, a message says so:

- **Can't turn Live on now**: a project is being opened or an export is running. Try again after it.
- **Live mode has stopped: switch the Tracker off and on**: a pattern was too much for Live mode. Your
  song plays as usual, but Live needs a restart.

## What it plays

- **Samples** play on tracks 1 to 8, one sound at a time on each track, as in a pattern. In the
  editor a sample's name is its file name without the extension, in small letters, cut to 15
  characters, with `_` for spaces and signs. The editor lists them all.
- **Synths** play as `syn1`, `syn2` and so on, or by their patch's name, written the same way as a sample's. Pick their patches and voices on the Tracker, as
  usual: the editor can't change them. A synth without voices is silent.
- **Chords** need the MIDI tracks, 9 to 16, so a project of 12 or 16 tracks, and a synth with enough
  voices.
- Pan, room, delay and macros do nothing on synths. The editor tells you when a pattern uses one.

## Good to know

- **Play in Pattern mode**, which loops. In Song mode the Tracker stops at the song's end, and Live
  mode with it.
- **Your song runs on silently** while Live is On. Its Break, Tempo and Swing steps don't act, and
  you can't hear Fill previews. So the song can be at another place when it comes back.
- **Exports play the song, never Live.**
- **Nothing is saved but the tempo.** `setcps` in the editor changes the project's tempo, as if you
  had turned it on the Tracker. Your patterns are only in the editor: save them there.
- When the Tracker changes its USB mode, for example to use the card on the computer, the editor lets
  go and connects again by itself afterwards.
- **With an external MIDI clock** (Config → MIDI → Clock in), the tempo is the clock's: `setcps` is refused with
  "the tempo comes from an external clock", and the project's tempo stays as it was.

## If the Tracker freezes at start

With Live mode switched on, the Tracker checks Live mode once in its first moments after it starts. If it ever
freezes there, switch it off, take the card out and put it in a computer. Delete the file `mods.cfg` in the card's
`Mods` folder. Put the card back and switch the Tracker on: every mod starts Off. Turn the mods you use back on in
**Config → Mods**, all but Live mode, and tell us what happened.
