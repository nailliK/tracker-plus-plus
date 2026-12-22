# tracker-live protocol, version 3

This document is normative. The editor (Python) and the device (the simulator
`tracker-sim`, and Live mode in the Tracker+ firmware) are written from it
separately. Where this text and either implementation disagree, this text wins.

The words MUST, SHOULD and MAY are used in their usual sense.

The device is a Tracker+ that plays its own project: its tracks, synths, tempo
and transport are the project's.

## 1. Transport

- USB CDC serial, 8 bits, no framing beyond the lines below. The baud rate is
  irrelevant for USB and is not specified.
- The Tracker+ has the USB ID `16D0:1119`.
- It has its serial port only while a file `/.develop` is on its card.
  Its developer console shares the port: it answers lines that don't start with
  a digit, with lines that start with `@` but don't follow section 4.
- The host sends requests; the device sends replies and events. Everything is
  UTF-8 text lines ending in LF (byte 0x0A).
- Request bodies are the one exception: they are raw bytes, exactly as many as
  the request announced (section 3).
- Every line the device sends for the host starts with `@`. Any other line
  (boot messages, log output) is log output: the host ignores it. A line that
  starts with `@` but does not follow section 4 is also ignored. The host never
  fails because of a line it cannot parse.
- Limits: a line (including its LF) is at most **1024 bytes**. A body is at most
  **65535 bytes** (the device's source ranges have 16 bits); `hello` reports the device's actual body limit, which the host
  uses afterwards. The device MUST shorten `msg` text so replies fit in a line.

## 2. Values and escapes

A line is a series of tokens separated by single spaces (SP, 0x20).

```
field  = key "=" value
key    = 1*( ALPHA / DIGIT / "_" )
value  = token / quoted
token  = 1*(any byte except SP, LF, CR, '"')      ; senders use it for numbers, hashes, keywords
quoted = '"' *(char / escape) '"'
escape = "\"" / "\\" / "\n" / "\x" 2HEXDIG
```

- Free text (names, messages, signatures) is always sent quoted. An empty value
  is sent as `""`.
- Senders escape `"` as `\"`, backslash as `\\`, LF as `\n`, and every other
  byte below 0x20 and byte 0x7F as `\xNN` (lower-case hex). Bytes 0x80 and above
  are sent as they are (raw UTF-8).
- Readers accept both raw UTF-8 and `\xNN` for any byte in quotes. To read a
  quoted value: replace the escapes by their bytes, then decode the whole value
  as UTF-8, replacing invalid sequences with U+FFFD. So `\xc3\xa9` is one
  character, `é`.
- The host MUST NOT hand control characters from a value on to a terminal. The
  editor replaces every character that can't be drawn when it reads the line: a
  tab or a line break by a space, others by `?`, `·` or U+FFFD, so that the length
  in bytes stays the same. Names by section 8 contain none, so they never change.
- A quoted value that is not closed, an unknown escape (`\q`), a `\x` without
  two hex digits, or text directly after the closing quote makes the whole line
  unparseable.
- A key appears once per line.
- A number that is missing where it is needed, or isn't one, makes the host leave
  out that `item` and use the rest of the list, ignore that event (in `lit`: that
  step), or go on as if the field weren't there (`cps`, `pos`).
- Names and text are UTF-8. **Positions and lengths are in bytes**, never
  characters.
- Numbers are decimal ASCII, without sign or leading `+`, unless said to be hex.
  Hashes are exactly 8 lower-case hex digits.

## 3. Requests

```
request = id SP command *(SP arg) LF [body]
id      = 1..2147483647 (decimal)
```

- The host picks the `id`. It SHOULD NOT reuse an id while an earlier request
  with that id is unanswered. The device echoes it in every reply to the request.
- Arguments contain no spaces and are not quoted. Only `eval` and `synth` have
  a body. For them the **last argument is the body length in bytes** (0 to the
  body limit), and exactly that many raw bytes follow the LF. The body is a
  Tidal statement, or for `synth` a patch name; it is UTF-8 and may contain LF.
  The body is not escaped. No LF follows the body, the next request starts at
  the next byte.
- The device handles requests one at a time, in order, and replies to each. It
  MUST reply to every request that has a valid id.

### Commands

| Request | Reply |
|---|---|
| `hello 3` | `ok` with limits (4.1) |
| `list instruments` / `synths` / `patches` / `functions` | `item` lines, then `ok` |
| `eval LEN` + body | `ok slot=N hash=H` (a pattern) or `ok cps=C` (`setcps`) |
| `silence N` | `ok` |
| `mute N on`, `mute N off`, `unmute` | `ok` |
| `hush` | `ok` |
| `synth N VOICES LEN` + body | `ok`, then later a `synth` event |
| `status` | `item` per non-empty slot, then `ok cps=.. now=.. play=..` |
| `lit on`, `lit off` | `ok` |

`N` for patterns is a pattern slot, 1 to `patterns` (`d1` is slot 1). For
`synth` it is a synth slot, 1 to `synths`. `silence` and `mute` take pattern
slots.

## 4. Replies

```
reply = "@" id SP ("ok" / "item" / "err") *(SP field) LF
```

- Every request gets exactly one final reply: `ok` or `err`. `item` lines come
  before the `ok` and belong to the same request (lists, `status`). A request
  that fails after sending items ends with `err` instead of `ok`.
- Replies are never dropped. If the device is busy it delays events, not replies.
- If the device has not replied within 2 seconds, the host reports the request as
  failed and does not retry it. (`synth` replies at once; its load result is an
  event, so the 2 s limit does not cover loading.)
- The exceptions are `status` and `list`, which change nothing. The host asks for
  `status` and each list once: when it syncs, at a `library` or `tracks` event and
  at a reconnect, and it asks `status` once more after a request timed out. It
  waits for their replies with no time limit.

### 4.1 hello

Request: `hello VERSION`, VERSION being the host's protocol version (this
document: 3).

Reply fields:

| Field | Meaning |
|---|---|
| `proto` | The device's protocol version |
| `device` | Quoted. Product name |
| `patterns` | Number of pattern slots (`d1` to `dN`) |
| `tracks` | The project's track count (4, 8, 12 or 16), see section 8.1 |
| `synths` | Number of synth slots: on the Tracker+, as `my-settings.h` sets them |
| `voices` | Most voices any one synth slot can have (`MY_VOICES_PER_SYNTH`) |
| `body` | Largest body in bytes this device accepts |
| `voicetotal` | Most synth voices that sound at once over all synths (`MY_TOTAL_VOICES`) |
| `live` | `on`, or `off` while Live mode is switched off on the device: see `off` in section 4.7 |

If the device does not speak the host's version it replies
`err code=version proto=N msg="..."`; the host then does not send anything but
`hello`.
Nothing in the host or device may assume a count: use these fields.

An accepted `hello` starts a new session: the device turns `lit` off, drops
the events it has not sent yet (a line it has begun is finished) and stops every
pattern, as `hush` does. A session's patterns are its host's: they stop when the
session ends, as Tidal's do when its process ends. A session ends at the next
accepted `hello`, when the device notices that the port was closed or another
program opened it, and when Live mode is switched off on the device. Mutes and
synths stay as they are. The host therefore sends `hello` first, and fetches the
lists and `status` after it. A device that notices by itself that another
program has opened the port also forgets unanswered requests, replies not sent
yet and half a request from before.

S, V and T stand for the numbers of `synths`, `voices` and `voicetotal`.

```
> 1 hello 3
< @1 ok proto=3 device="Polyend Tracker+" patterns=16 tracks=16 synths=S voices=V body=65535 voicetotal=T live=on
> 2 hello 2
< @2 err code=version proto=3 msg="protocol 3 only"
```

### 4.2 list

All four reply with one `item` per entry, then `ok`. The order is the device's
order. An empty list is just `ok`.

`list instruments`: samples and instruments in the project.

| Field | Meaning |
|---|---|
| `name` | Quoted. The `s` name used in patterns |

`list synths`: synth slots with a patch loaded (empty slots are not listed).

| Field | Meaning |
|---|---|
| `slot` | Synth slot, from 1 |
| `engine` | Quoted. Engine name |
| `patch` | Quoted. Patch's own name |
| `name` | Quoted. The `s` name used in patterns |
| `voices` | Voices the slot has now |

`list patches`: every patch on the card.

| Field | Meaning |
|---|---|
| `engine`, `patch`, `name` | As above |
| `voices` | Most voices this engine allows for the patch |

`list functions`: Tidal functions and controls the device understands. Those
that `eval` would refuse are not listed.

| Field | Meaning |
|---|---|
| `name` | Quoted. Name as written in code |
| `kind` | `fn` (function), `ctl` (control, such as `gain`) or `op` (operator, name without parentheses) |
| `sig` | Quoted. Haskell-style type signature |

```
> 4 list instruments
< @4 item name="bd_01"
< @4 item name="amen"
< @4 ok
> 5 list synths
< @5 item slot=1 engine="FAT" patch="Glass Pad" name="glass_pad" voices=4
< @5 ok
> 6 list patches
< @6 item engine="FAT" patch="Glass Pad" name="glass_pad" voices=8
< @6 ok
> 7 list functions
< @7 item name="fast" kind=fn sig="Pat Time -> Pat a -> Pat a"
< @7 item name="gain" kind=ctl sig="Pat Double -> ControlPattern"
< @7 item name="#" kind=op sig="ControlPattern -> ControlPattern -> ControlPattern"
< @7 ok
```

Names for `s` follow the shortening rules in section 8.

### 4.3 eval

`eval LEN`, body = one statement: a pattern (`dN $ ...`, `jumpMod N k $ ...` or
`jumpIn N k $ ...`) or `setcps`. Anything else is `err code=syntax`.

- A pattern accepted: `ok slot=N hash=H`. `dN`, `jumpMod` and `jumpIn` all
  install a pattern in slot N and differ only in when it starts:
  - `dN $ ...`: at the next cycle;
  - `jumpMod N k $ ...`: at the next cycle that is a multiple of k;
  - `jumpIn N k $ ...`: k cycles after the next cycle boundary.

  H is the FNV-1a 32-bit hash (offset 2166136261, prime 16777619) over the whole
  body bytes as given, including the `jumpMod N k $` part, written as 8 hex
  digits. Until the start, the old version keeps playing and the slot reports
  `next=H`: it becomes `queued` if it was stopped, or stays `playing`.
- `setcps` accepted: `ok cps=C` with the tempo now in force, in cycles per second.
  It sets the project's tempo, which is 40 to 800 BPM with 4 beats a cycle: so
  `setcps` takes 0.1667 to 3.3333, and anything else is `err code=check`. `C` is
  the tempo the project took, which can differ a little from the one asked for.
  While the Tracker follows an external clock it is `err code=unsupported`.
- `dN` plays on track N (section 8.1): a pattern for a track the project doesn't
  have is `err code=range`.
- Rejected: `err` with `pos=A:B` when the place is known. The device keeps
  what was playing. A pattern that is accepted but later fails to sound is
  covered in section 5 (`slot` event).

```
> 17 eval 10
> d1 $ s "a"
< @17 ok slot=1 hash=58ea5612
> 18 eval 9
> d1 $ fats
< @18 err code=check pos=5:9 msg="unknown function 'fats'"
> 19 eval 11
> setcps 0.55
< @19 ok cps=0.55
> 25 eval 22
> jumpMod 1 4 $ s "bd*4"
< @25 ok slot=1 hash=176949a3
```

### 4.4 silence, mute, unmute, hush, lit

- `silence N`: stop pattern slot N from the next cycle on, like `dN silence`.
  Until then it plays on and stays `playing`; then it becomes `stopped`, hash
  `00000000`. A version that only waits to start is dropped at once.
- `mute N on` / `mute N off`: silence or restore slot N's sound while it keeps
  its place in time. `unmute` clears mute on all slots.
- `hush`: stop every slot immediately, without waiting for the cycle. Mute flags
  are kept.
- `lit on` / `lit off`: turn `lit` events on or off. Default after connecting
  is off.

All reply `ok`. Muting an empty slot is allowed and is remembered. Which of
these send `slot` events is set by the one rule in section 5. In short: each
slot whose reported fields changed gets one event, so `hush` sends one for every
slot that was queued or playing, `unmute` one for every slot that was muted, and
`mute` or `silence` sends none if nothing changed. `jumpMod` and `jumpIn` are
patterns like `dN` and send events the same way.

Example, with slot 4 playing hash `9c1f02aa` and slot 1 playing hash `f5841df5`:

```
> 20 mute 4 on
< @20 ok
< @! slot slot=4 state=playing hash=9c1f02aa next=00000000 muted=1
> 21 silence 4
< @21 ok
                                  (at the next cycle)
< @! slot slot=4 state=stopped hash=00000000 next=00000000 muted=1
> 22 silence 4
< @22 ok
> 23 hush
< @23 ok
< @! slot slot=1 state=stopped hash=00000000 next=00000000 muted=0
> 24 lit on
< @24 ok
```

The second `silence 4` changes nothing, so it sends no event.

### 4.5 synth

`synth N VOICES LEN`, body = a patch name (shortened name, or `engine/name`,
section 8). `VOICES` 1 to `voices`, or 0.

Loading is a thing a device can do or not. One that can't reads the body and
answers every `synth` with `err code=unsupported`: its synths are those of its
project. The Tracker+ firmware can't yet; the simulator can.

- 0 keeps the slot's current voice count, or the engine's maximum if lower. A
  slot without voices refuses it with `range`.
- Any other number is loaded exactly or refused with `range`, also if it is only
  above the engine's maximum for the patch. The `synth` event reports that number.
- The device replies `ok` at once if the request is valid and the load is
  started, then sends a `synth` event when the load finishes or fails.
- While loading, only that slot is silent. Patterns keep running.
- Errors at once: `range` (bad slot or voices), `check` (unknown patch, or a
  name that two engines share without `engine/`), `busy` (this slot is already
  loading). The slot keeps its previous patch whenever possible.
- They are checked in this order: the slot and `VOICES` against `synths` and
  `voices` (`range`), then `busy`, then the patch (`check`), then `VOICES` against
  the engine's maximum and 0 against a slot without voices (`range`). So `check`
  also says that the slot isn't loading.

```
> 30 synth 4 4 9
> glass_pad
< @30 ok
< @! synth slot=4 ok=1 engine="FAT" patch="Glass Pad" name="glass_pad" voices=4
```

### 4.6 status

One `item` for every pattern slot that is not empty, then `ok`. A slot is empty
when it is `stopped` with both hashes `00000000`, `muted=0` and no `err`. A muted
slot, or one whose pattern failed with nothing to go back to, is therefore
listed even with nothing in it, so that a host that reconnects learns of the
mute or the error. After a device restart every slot is empty and unmuted, and
`status` lists none.

| Field | Meaning |
|---|---|
| `slot` | Pattern slot |
| `state` | `stopped`, `queued` or `playing` |
| `hash` | Hash of the version playing now, `00000000` for none |
| `next` | Hash of the version waiting to start, `00000000` for none |
| `muted` | `0` or `1` |
| `err` | Optional, quoted. Last error while playing; cleared by the next accepted `eval`, `silence` or `hush` of the slot |
| `errhash` | Optional, with `err`. Hash of the version that failed, which is usually not the one playing now |
| `pos` | Optional, with `err`. `A:B`, a byte range in the body identified by `errhash` |

The final `ok` carries: `cps` (tempo), `now` (device clock, ms, see section 7)
and `play` (`1` while the Tracker's transport runs, else `0`). While `play=0`,
patterns wait: they are `queued`, or stay `playing` if they played before.

```
> 40 status
< @40 item slot=4 state=playing hash=9c1f02aa next=00000000 muted=0
< @40 ok cps=0.55 now=1042 play=1
```

### 4.7 Errors

```
@id err code=CODE [pos=A:B] msg="text"
```

`msg` is for people. `pos=A:B` is a byte range in the request body, half-open:
A is the first byte, B is one past the last (so `A <= B <= length`).

| Code | Meaning |
|---|---|
| `syntax` | The body could not be parsed |
| `check` | Parsed, but rejected: unknown name, wrong type, a control the device doesn't map |
| `play` | `setcps`: parsed and checked, but its value failed to come out |
| `range` | A number is out of range or is not a number: slot, voices |
| `busy` | The device cannot take it now |
| `version` | Protocol version not supported (the reply carries `proto`) |
| `timeout` | A request body did not arrive in time |
| `toolong` | A line or body is over its limit, or a body length isn't a number |
| `off` | Live mode is switched off on the device. Every request but `hello` gets it while `live=off`. `hello` itself gets it where Live mode is off in the device's settings; the host then asks again from time to time |
| `unsupported` | This device can't do it: `synth` on one that loads no patches, `setcps` with an external clock |
| `unknown` | Unknown command or list name, unknown keyword, or the wrong number of arguments |

An error never stops what is playing.

For `eval` and `synth` the length is checked first. If it is good, the device
reads the body before it reports anything else, such as `range` for a synth slot
that does not exist, so the next request is read from the right place. This also
goes for `off`.

```
> 41 status
< @41 err code=off msg="Live mode is off on the Tracker"
> 42 synth 1 4 9
> glass_pad
< @42 err code=unsupported msg="this Tracker loads no patches: set its synths in the project"
```

## 5. Events

```
event = "@!" SP type *(SP field) LF
```

Events carry no id and can come at any time, including between `item` lines of
a reply (the host handles both). A reader skips events with an unknown type.
After a request that changes slot state, the reply comes first, then its
events.

**One rule for `slot` events.** The device sends exactly one `slot` event for
each pattern slot whose reported status fields (`state`, `hash`, `next`,
`muted`, `err`, `errhash`, `pos`) changed, and none for a slot where nothing changed. This holds
whatever the cause: `eval`, `silence`, `mute`, `unmute`, `hush`, a version
starting at its cycle, or a failure while playing. Muting an empty slot changes
its `muted` field, so it sends an event. `jumpMod` and `jumpIn` install
patterns like `dN`, so they send events the same way (`next` set now, `hash`
changing when the version starts).

| Type | Fields | When |
|---|---|---|
| `slot` | `slot`, `state`, `hash`, `next`, `muted`, optional `err`, `errhash`, `pos` | Any change of a pattern slot's reported fields (rule above) |
| `synth` | `slot`, `ok`, then `engine`, `patch`, `name`, `voices` if `ok=1`; `err` if `ok=0` | A patch load ended |
| `library` | none | Instruments or synths changed: fetch the lists again |
| `warn` | `code`, optional `slot`, optional `synth`, `msg` | Something was dropped or ignored |
| `lit` | `now`, `steps` | Steps sounded (section 7) |
| `tracks` | `tracks`, `voicetotal` | The project changed, such as its track count or a synth's voices: fetch `list synths` again. A `library` event comes with it |
| `transport` | `play` (`0` or `1`), `cps` | Each Play and Stop on the device, and whenever the tempo the device reports changes as `cps` shows it (6 digits); the fields are as in `status` |
| `live` | `on` (`0` or `1`) | Live mode was switched on or off on the device. Off stops every pattern, as `hush` does |
| `bye` | none | The device changes its USB mode next, and the port goes away. The host closes the port at once and searches again, as for any port that is lost |

- `slot`: `slot` is the pattern slot; the other fields are as in `status`. When a
  pattern fails while playing, the device goes back to the last version that
  played well (without a gap) and sends this event with `err` and `errhash`, the
  hash of the version that failed. `pos`, if known, is a range in that version's
  body. `hash` is, as always, the version playing now: the one it went back to.
- `warn` codes: `name` (unknown sound name), `nopatch` (`synN` is a
  synth slot without a patch, so the note was skipped; `synth` is its number),
  `ignored` (a control or note ignored), `voices` (a synth dropped a note),
  `overload` (the device silenced its synths for a moment, as they took too long). `slot`, if present, is the pattern slot (or the synth slot for
  `voices`). A `warn` comes as the notes it is about are queued, as SuperDirt says it for each
  event: the same code, slot and message once for each pass of the device's main loop that has it.
  A name of both an instrument and a loaded patch plays the instrument, without a `warn`, as
  SuperDirt plays a sample bank before a synth of that name. `nopatch` is not sent any more once a patch is loaded or loading
  there, so the host can take it off the screen at the `synth` event with `ok=1`.
- `synth` failure example: `@! synth slot=4 ok=0 err="no patch 'x'"`.

```
@! slot slot=4 state=playing hash=9c1f02aa next=00000000 muted=0
@! slot slot=4 state=playing hash=9c1f02aa next=00000000 muted=0 err="chord not found" errhash=58ea5612 pos=3:9
@! library
@! warn code=voices slot=4 msg="synth 4 ran out of voices (6), so older notes were cut off"
@! warn code=nopatch slot=1 synth=4 msg="synth 4 has no patch loaded: evaluate synth 4 \"…\""
@! warn code=overload msg="the Tracker silenced its synths for a moment: they took too long"
@! tracks tracks=8 voicetotal=T
@! transport play=1 cps=0.5
@! live on=0
@! bye
```

## 6. Priority and loss

Replies come first and are never dropped. `lit` events MAY be dropped under
load. A `lit` event goes out in each pass of the device's main loop that has
steps, as room allows; a step that is over (`AT` + `DUR` before `now`) is not
sent. `slot`, `synth`,
`library` and `warn` events SHOULD be delivered.

Nothing a host fails to read may hold up the music. When the device has no room
left for another reply, it stops reading requests until there is (so a host that
only writes will find its writes blocked). When it has no room for an event:

- `slot`: once there is room it sends one event with the slot's state at that
  time, in place of all those it could not send. The last event of a slot is
  always right.
- `synth` and `library`: sent later in the same way; `err` may then be a general
  text.
- `warn`: may be lost.
- `tracks`, `transport` and `live`: one event with how things are at that time.
- `bye` always has room. It goes before everything that waits, replies too, but
  after the rest of a line that has begun.

## 7. Lit steps and the clock

```
@! lit now=MS steps=SLOT:HASH:START-END:AT:DUR[,...]
```

- `now`: device time (ms) when the event was sent.
- Each step: `SLOT` pattern slot (decimal); `HASH` the version of the body that
  produced the step (8 hex digits); `START-END` its byte range in that body
  (half-open); `AT` when it starts and `DUR` how long it sounds, both in ms.
- A step with the same `AT` as `now` is sounding now; the host times it from
  `AT - now`, not from when the line arrived.
- A note that plays to its end (a sample without `legato` or `sustain`) has the
  `DUR` of its event, as Tidal sends it as `delta`: `bd*4` at 0.5 cps, 500 ms. All
  `DUR`s are whole audio blocks, rounded up.
- Several steps per note are allowed (up to four ranges per note), separated by
  commas, with no spaces. The line must fit the line limit.
- The device clock is in milliseconds and **wraps at 2^32**. Subtract with
  wrap-around: `(AT - now) mod 2^32`, read as signed. Its zero is arbitrary and
  is not related to the host's clock.
- `status` reports the same clock in `now`.

```
@! lit now=1000 steps=4:9c1f02aa:10-12:990:125,1:00000001:0-3:995:60
```

## 8. Names in patterns

The sound names the editor shows and completes (`name` in the lists) are
already shortened by the device. The rule works on UTF-8 bytes, not characters:

- A patch name loses a `.patch` ending, in any case, unless the name is only
  `.patch`. (A sample name loses its extension, the last `.` and what follows,
  unless that is the whole name: `.wav` keeps its text. The reference is
  `sampleToken` in engine/core/mapping.cpp.)
- Only ASCII letters are lowered. Letters, digits, `-`, `_` and `.` are kept;
  every other byte becomes `_`, so `é` (two bytes) becomes two underscores:
  `Café Pad` is `caf___pad`.
- At most 15 bytes are kept, counted after the ending was dropped, so a
  multi-byte character can be cut in the middle (each byte is one `_`).

`synth` bodies use the same shortening for the patch and the engine. Two
engines may have a patch with the same short name; `engine/name` picks one. It
splits at the first `/`, so `fat/a/b` is engine `fat`, patch `a/b` (shortened
`a_b`). A pattern can also address a synth slot as `synN`, which always works.
(The reference is `patchToken` in engine/core/mapping.cpp; tests/test_agreement.py
checks the editor's copy against it.)

### 8.1 Sounds and controls

How the device plays what `eval` accepts.

**Names**
- Any of `d1` to `dN` can play synths; `d1` to `d8` samples too (see the tracks below).
- If a name matches both an instrument and a patch, the instrument wins and the
  device sends `warn code=name`. `synN` always selects the synth slot.
- A patch name is tied to its synth slot when the block is evaluated. If another
  patch is later loaded into that slot, the pattern keeps playing, now with the
  new patch. The old name is unknown the next time the block is evaluated.

**Controls**
- On a synth, `gain`, `pan`, `room`, `delay` and `macro1` to `macro6` work, through
  the synth's own part controls: `pan`, `room` and `delay` as on a sample, the macros
  from 0 to 1. The other sound controls (`cutoff`, `crush` and so on) are ignored
  with `warn code=ignored`, and the note still plays: they would change the synth's
  own settings in the project. On a sample, the macros are ignored the same way.
  A synth note's velocity is SuperDirt's for a MIDI note: 127 × `amp` ×
  min(`gain`, 2)⁴ × `velocity`, whole, so 50 without them (`amp` 0.4).
- `size`, `delaytime` and `delayfeedback` are refused with `err code=check`: they would
  change the project's one reverb and delay. So are `voices` (a track plays one
  sample at a time) and the controls the device doesn't map, such as `ccn` and
  `midichan`.

**Synth voices**
- `voicetotal` is what the project's synths have together. Each synth slot has its
  own maximum (its voice count), so a chord on one synth does not use up another's
  voices. The most any slot can have is `voices` from `hello`.
- A slot that reaches its maximum drops its own oldest note and sends
  `warn code=voices`.
- Loading a patch silences only that synth slot. Patterns keep running and are
  heard again when the load finishes. If a load fails, the slot keeps its
  previous patch if possible.

**Tracks**
- `dN` plays on track N of the project and no other. Tracks 1 to 8 play samples
  and synths, those above only synths: a sample there is left out, with
  `warn code=ignored`.
- A track plays one sample at a time. Of a chord of samples the first note plays, with
  `warn code=ignored`. Synths play chords on any track.
- When the project gets fewer tracks, the slots above stop at once, with an `err` in
  their status.

**Restart**
- After the device restarts, every slot is stopped and unmuted, the synths are
  the project's, and Live mode is off. Nothing is re-evaluated by the device.

## 9. Recovery from bad input

- Input is read in order. A body or line over its limit, or a body length that
  isn't a number, gets `err code=toolong`; a body that stops for 1 s before all
  its bytes arrive gets `err code=timeout`. After either of these the device
  **discards all input until the line has been quiet for 200 ms**, then reads
  requests again. The host MUST wait for at least 250 ms of silence after such a
  reply before it sends the next request. The 50 ms between the two are a margin:
  neither side's clock or main loop is exact, and a request that came a moment
  too early would be discarded.
- A line whose id is missing or invalid cannot be answered: the device ignores
  it (discarding to the next LF) and the host will time out. This also goes for a
  line over the limit: without a valid id it is skipped to its LF, and there is
  no `toolong` and no wait for quiet.
- The 1 s counts from the last byte that arrived, so a slow body is no error as
  long as it keeps coming.
- A line that is valid but for an unknown command gets `err code=unknown`. The
  device cannot know whether a body follows or how long it is, so it reads only
  that line. Anything after the LF is read as new request lines (and, if it was
  a body, will most likely draw further errors or be ignored). Nothing is
  discarded.
- The first byte of the device's output may be preceded by log lines; the host
  ignores them.

## 10. Example session

```
> 1 hello 3
< @1 ok proto=3 device="tracker-sim" patterns=16 tracks=16 synths=S voices=V body=65535 voicetotal=T live=on
> 2 lit on
< @2 ok
> 3 eval 13
> d1 $ s "bd*4"
< @3 ok slot=1 hash=f5841df5
< @! slot slot=1 state=queued hash=00000000 next=f5841df5 muted=0
< @! slot slot=1 state=playing hash=f5841df5 next=00000000 muted=0
< @! lit now=2000 steps=1:f5841df5:8-12:2010:501
> 4 hush
< @4 ok
< @! slot slot=1 state=stopped hash=00000000 next=00000000 muted=0
```
