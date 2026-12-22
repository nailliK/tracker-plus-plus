# SPDX-License-Identifier: GPL-3.0-or-later
"""Uses the editor and the simulator at random for a long time, and checks all the while that they are right.

    uv run python tests/soak.py [--minutes 10] [--seed N]

Not a part of the normal tests. It ends with 0 if all was well, and with 1 at the first thing that wasn't.
A seed gives the same actions, but not the same timing.

What is checked against what:

- the document against a copy that is edited here, the saved files and the recovery file against that copy;
- what each slot plays, from the Tracker's `status`, against the requests and replies on the wire (`Ledger`);
- the line of slots and the markers against the `status` and the text, by the rules of the design (`state_of`);
- what is heard, from the note log: a slot that plays must sound, or have a reason that the Tracker told or
  that is known here (muted, its synth is loading), and one that doesn't play must not;
- the memory of both programs, at a point where both are idle and the text is always the same.
"""

import argparse
import asyncio
import gc
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter, deque
from pathlib import Path
from random import Random
from statistics import median

import conftest  # first: from here on the home folder and the clipboard are not the user's
from desk import Desk, as_in_the_program, header, message, until
from my_settings import SETTINGS
from textual import events

from tracker_live import link
from tracker_live.document import fnv1a, split_blocks
from tracker_live.simproc import SimProcess
from tracker_live.ui.app import TrackerLiveApp

SIGNS = {"playing": "▶", "queued": "…", "edited": "●", "muted": "■", "error": "!", None: "·"}
MARKERS = {"playing": "▶ playing", "queued": "… queued", "edited": "● edited", "muted": "muted", "error": "error"}
KEY_NAMES = {" ": "space", "\n": "enter"}
PATIENCE = 45.0  # seconds until editor and Tracker must agree: lists and `status` are asked for in pauses
FIRST = 'setcps 1\n\nsynth 2 "acid"\n\nd1 $ s "bd_01*4"\n\nd2 $ n "0 3" # s "syn2"\n'

# What is played, and how many cycles there are at most from one note to the next.
GOOD = [
    ('s "bd_01*4"', 1),
    ('s "bd_01 [sn_01 hh_closed]*2"', 1),
    ('s "<bd_01 sn_01 clap>(3,8)" # gain 0.9', 1),
    ('sound "hh_closed*8" # pan sine # room 0.2', 1),
    ('s "amen_break:3 ~ amen_break:5" # speed 2', 1),
    ('every 3 (fast 2) $ s "rim*2 clap"', 1),
    ('s "<bd_01 ~ ~ sn_01>"', 4),
    ('n "0 .. 3" # s "vox_chops"', 1),
    ('n "0 3 7 10" # s "syn1"', 1),
    ('n "0*2 <3 7>" # s "syn{m}" # legato 2', 1),
    ('n "0 [3 7]" # s "acid"', 1),
    ('n "0 [3 7]" # s "glass_pad" # macro1 (range 0.2 0.8 sine)', 1),
    ("n \"<c'maj e'min>\" # s \"syn{m}\"", 1),
    ("n \"c'maj'4 e'min'i\" # s \"syn1\"", 1),
    ("n \"<c'min9'8 e'7sus4'o>\" # s \"syn{m}\" # sustain 0.5", 1),
    ("n \"c'<maj min>'<4 5>'d1\" # s \"syn3\"", 1),
    ("arp \"up\" $ n \"c'maj'4 e'min\" # s \"syn{m}\" # sustain 0.5", 1),
    ("arp \"<pinkyup down thumbup up>\" $ n \"c'maj e'min\" # s \"syn1\"", 1),
    ("arp \"<converge disconverge up&down>\" $ n \"a'm9'8\" # s \"syn3\"", 1),
    ('s "bd_01*2" # crush 4 -- é, 音 and 🎛\n  # room 0.1', 1),
]
BAD = [
    "n \"c'maj'x\" # s \"syn1\"",
    'arp "upp" $ n "c\'maj" # s "syn1"',
    's "bd_01*4" # fats 3',
    's "bd_01 [sn_01"',
    's "bd_01" # ccn 1',
    "",
]
# Accepted, and fails when it plays: at once or after some cycles. The one before plays on, as in Tidal.
FAILS = "n \"c'mni7\" # s \"syn1\""
LATE = "n \"<{zeros} c'mni7>\" # s \"syn1\""
PATCHES = ["acid", "fat/glass_pad", "vap/glass_pad", "warm_strings", "rubber_bass", "deep_tom", "neon_keys"]
NO_PATCH = "nosuch"


class Fault(Exception):
    """Something is not as it must be."""


def need(condition, *what):
    if not condition:
        raise Fault(" ".join(str(w) for w in what))


class Ledger:
    """What the Tracker must be playing, from what was sent to it and what it replied, in that order."""

    def __init__(self):
        self.wanted: dict[int, int] = {}  # by slot: the hash of the newest version
        self.muted: set[int] = set()
        self.bodies: dict[int, str] = {}
        self.unsure = False  # a connection was lost with requests that had no reply
        self.warned: dict[int, deque] = {}  # by slot: (when, code) of the warnings that explain silence
        self.loading: deque = deque(maxlen=200)  # when a load began or ended
        self.refused: set[str] = set()  # bodies
        self.slowest = 0.0
        self.counts: Counter = Counter()
        self._sent: dict[int, tuple] = {}

    def sent(self, data):
        line, _, body = data.partition(b"\n")
        id, command, *args = line.decode().split()
        self._sent[int(id)] = command, args, body.decode(), time.monotonic()
        self.counts[command] += 1
        if command == "synth":
            self.loading.append(time.monotonic())

    def lost(self):
        self.unsure = self.unsure or any(c in ("eval", "hush", "mute") for c, *_ in self._sent.values())
        self._sent = {}

    def restarted(self):
        self.wanted, self.muted = {}, set()

    def came(self, message):
        if message.kind == "event":
            self._event(message)
        elif message.kind != "item" and (request := self._sent.pop(message.id, None)):
            self._reply(message, *request)

    def _reply(self, message, command, args, body, since):
        if command == "eval":
            self.slowest = max(self.slowest, time.monotonic() - since)
            (self.refused.discard if message.kind == "ok" else self.refused.add)(body)
        if message.kind != "ok":
            return
        if command == "eval" and "slot" in message.fields:
            h = int(message.fields["hash"], 16)
            need(h == fnv1a(body), "the hash of", body)
            self.wanted[int(message.fields["slot"])] = h
            self.bodies[h] = body
        elif command == "hush":
            self.wanted = {}
        elif command == "mute":
            (self.muted.add if args[1] == "on" else self.muted.discard)(int(args[0]))

    def _event(self, message):
        f, now = message.fields, time.monotonic()
        if message.name == "slot" and f.get("err") and int(f["errhash"], 16) == self.wanted.get(int(f["slot"])):
            self.counts["failed while playing"] += 1
            if f["state"] == "stopped":
                del self.wanted[int(f["slot"])]
            else:
                self.wanted[int(f["slot"])] = int(f["hash"], 16)
        elif message.name == "synth":
            self.loading.append(now)
        elif message.name == "warn":
            self.counts[f"warning: {f['code']}"] += 1
            silences = f["code"] in ("name", "nopatch") or "can't play samples" in f.get("msg", "")  # on tracks 9-16
            if silences and "slot" in f:
                self.warned.setdefault(int(f["slot"]), deque(maxlen=20)).append((now, f["code"]))


def listen(ledger):
    """Every byte to and from the Tracker passes here."""
    write, dispatch, lose = link._Port.write, link._Connection._dispatch, link._Connection.lose

    def noted_write(port, data):
        ledger.sent(data)
        write(port, data)

    def noted_dispatch(connection, message):
        ledger.came(message)
        dispatch(connection, message)

    def noted_lose(connection, reason):
        if not connection.lost.is_set():
            ledger.lost()
        lose(connection, reason)

    link._Port.write, link._Connection._dispatch, link._Connection.lose = noted_write, noted_dispatch, noted_lose


class NoteLog:
    """The last note of each slot, as the device's time, from a file that grows and begins anew with a simulator."""

    LINE = re.compile(r"(\d+) d(\d+) ")

    def __init__(self, path):
        self._path, self._at, self._rest = path, 0, ""
        self.count: Counter = Counter()

    def read(self):
        with self._path.open() as file:
            if os.fstat(file.fileno()).st_size < self._at:
                self._at, self._rest = 0, ""
            file.seek(self._at)
            *lines, self._rest = (self._rest + file.read()).split("\n")
            self._at = file.tell()
        for line in lines:
            if m := self.LINE.match(line):  # not if the file began anew in the middle
                self.count[int(m[2])] += 1
        return self.count.copy()


def state_of(item, blocks, rejected):
    """What the line must show for a slot: its `status` (or None), its blocks, and whether one was rejected."""
    texts = {fnv1a(b.body) for b in blocks}
    now, waits = (int(item["hash"], 16), int(item["next"], 16)) if item else (0, 0)
    failed = item and item.get("err")
    if rejected or (failed and int(item["errhash"], 16) in texts):
        return "error"
    if item and item["muted"] == "1":
        return "muted"
    if not item or item["state"] == "stopped":
        return "error" if failed and not blocks else None
    if waits and waits != now and (waits in texts or not blocks):
        return "queued"
    return "playing" if now in texts or not blocks else "edited"


class Soak:
    def __init__(self, d, sim, cable, notes, folder, ledger, random, seconds):
        self.d, self.sim, self.cable, self.notes, self.ledger = d, sim, cable, notes, ledger
        self.random, self.seconds = random, seconds
        self.app, self.area = d.app, d.area
        self.folder = folder
        self.text = FIRST
        self.files = {"a.tidal": FIRST}
        self.name = "a.tidal"
        self.trouble = ""  # what is wrong with the Tracker at the moment
        self.done: Counter = Counter()
        self.last: deque = deque(maxlen=25)
        self.memory = []  # (minute, editor's MB, its Python blocks, simulator's MB, simulator's process)
        self.begun = time.monotonic()

    @property
    def elapsed(self):
        return time.monotonic() - self.begun

    # ---- the keyboard ------------------------------------------------------------------------

    async def keys(self, *keys):
        """Sent at once, as a fast typist or a paste would; returns when all have had their effect."""
        for key in keys:
            name = KEY_NAMES.get(key, key)
            self.app.post_message(events.Key(name, {"enter": "\r", "tab": "\t"}.get(name, key if len(key) == 1 else None)))
        await self.calm()

    async def calm(self):
        await self.d.pilot.pause()
        await self.d.pilot.pause()

    def cursor_to(self, offset):
        self.area.move_cursor(self.area.offset_to_location(offset))

    @property
    def cursor(self):
        return self.area.location_to_offset(self.area.cursor_location)

    async def type(self, text):
        at = self.cursor
        self.text = self.text[:at] + text + self.text[at:]
        await self.keys(*text)

    def is_kept(self):
        need(self.area.text == self.text, "text lost or changed:", repr(self.area.text), "instead of", repr(self.text))

    # ---- what is written ---------------------------------------------------------------------

    def statement(self):
        r = self.random
        n, kind = r.randint(1, 16), r.random()
        if kind < 0.10:
            return f"setcps {r.choice([0.5, 0.8, 1, 1.5, 2])}"
        if kind < 0.22:
            voices = r.choice(["", " 1", " 4"])
            return f'synth {r.randint(1, len(SETTINGS.synths) + 1)} "{r.choice([*PATCHES, NO_PATCH])}"{voices}'
        start = r.choice([f"d{n} $ "] * 6 + [f"jumpIn {n} 2 $ ", f"jumpMod {n} 4 $ "])
        if kind < 0.34:
            return start + r.choice(BAD)
        if kind < 0.40:
            return start + r.choice([FAILS, LATE.format(zeros=" ".join("0" * r.randint(4, 12)))])
        return start + r.choice(GOOD)[0].format(m=r.randint(1, len(SETTINGS.synths)))

    async def do_new_block(self):
        self.cursor_to(len(self.text))
        await self.type(f"\n{self.statement()}\n")

    async def do_change_block(self):
        """Select it and type another one over it."""
        block = self.some_block()
        if block is None:
            return
        start, end = (self.area.offset_to_location(at) for at in (block.start, block.end))
        self.area.move_cursor(end)
        self.area.move_cursor(start, select=True)
        new = self.statement()
        self.text = self.text[: block.start] + new + self.text[block.end :]
        await self.keys(*new)

    async def do_small_edit(self):
        """In the middle of a block, which then is another version, or wrong, or two blocks."""
        block = self.some_block()
        if block is None:
            return
        self.cursor_to(self.random.randint(block.start, block.end))
        if self.random.random() < 0.5 and (at := self.cursor) > 0:
            self.text = self.text[: at - 1] + self.text[at:]
            await self.keys("backspace")
        else:
            await self.type(self.random.choice([" ", "0", "~", "é", "\n", '"', "'", "]"]))

    async def do_delete_block(self):
        """Cut its lines, one after the other, and sometimes paste the last one at the end."""
        block = self.some_block()
        if block is None:
            return
        self.cursor_to(block.start)
        line = ""
        for _ in range(block.body.count("\n") + 1):
            end = self.text.find("\n", block.start) + 1 or len(self.text)
            line = self.text[block.start : end]
            self.text = self.text[: block.start] + self.text[end:]
            await self.keys("ctrl+u")
        if line and self.random.random() < 0.4:
            self.cursor_to(len(self.text))
            await until(lambda: _clipboard() == line)
            await self.keys("ctrl+v")
            await until(lambda: self.area.text != self.text)
            self.text += line

    async def do_complete(self):
        """Types the beginning of a name and presses Tab."""
        if not self.app.session.library.patches or not self.app.session.library.instruments:
            return
        self.cursor_to(len(self.text))
        typed, whole = self.random.choice([("cla", "clap"), ("vin", "vinyl_loop"), ("rub", None)])
        if whole:
            await self.type(f'\nd{self.random.randint(1, 16)} $ s "{typed}')
        else:
            whole = "rubber_bass"
            await self.type(f'\nsynth {self.random.randint(1, 8)} "{typed}')
        await self.keys("tab")
        self.text = self.text.removesuffix(typed) + whole
        self.is_kept()
        await self.type('"\n')

    async def do_undo(self):
        """Back, and forth again: the text must be the same."""
        times = self.random.randint(1, 6)
        seen = [self.area.text]
        for _ in range(times):
            await self.keys("ctrl+z")
            seen.append(self.area.text)
        for before in reversed(seen[:-1]):
            if self.area.text != before:  # else there was nothing left to undo
                await self.keys("ctrl+y")
            need(self.area.text == before, "redo gave another text")

    async def do_move_around(self):
        """Keys that change nothing, prompts, and other window sizes."""
        keys = ["up", "down", "left", "right", "home", "end", "pageup", "pagedown", "shift+down", "shift+left"]
        await self.keys(*self.random.choices(keys, k=8))
        await self.keys(*self.random.choice([
            ["ctrl+f", "b", "d", "enter", "escape"], ["ctrl+g", "down", "escape"], ["ctrl+p", "a", "down", "escape"],
            ["ctrl+o", "x", "escape"] if self.app.filing.path is None else ["ctrl+c"], ["ctrl+r", "escape", "escape"],
        ]))  # fmt: skip
        while len(self.app.screen_stack) > 1:
            await self.keys("escape")
        if self.random.random() < 0.3:
            for size in [*self.random.choices([(40, 10), (60, 16), (100, 30), (30, 7)], k=2), (80, 24)]:
                await self.d.pilot.resize_terminal(*size)
                await self.d.pilot.pause()

    # ---- what is evaluated -------------------------------------------------------------------

    def some_block(self):
        blocks = split_blocks(self.text)
        return self.random.choice(blocks) if blocks else None

    async def settled(self):
        """Every evaluation and request has its outcome."""
        end = time.monotonic() + PATIENCE
        while time.monotonic() < end:
            mine, connection = self.app._evaluations, self.app.link._connection
            if not (mine.all_under_way or (connection and connection._requests)):
                await self.d.pilot.pause()
                return
            await asyncio.sleep(0.01)
        raise Fault("evaluations that never end")

    def is_bad(self, block):
        return block.body.split("$ ", 1)[-1] in BAD

    async def do_eval(self):
        block = self.some_block()
        if block is None:
            return
        self.cursor_to(self.random.randint(block.start, block.end))
        await self.keys(*["ctrl+e"] * self.random.choice([1, 1, 1, 2, 3]))
        if self.trouble:
            return
        await self.settled()
        if block.kind != "pattern" or block.slot not in range(1, 17):
            return
        h, kept = fnv1a(block.body), self.ledger.wanted.get(block.slot)
        if block.body in self.ledger.refused:
            need(kept != h, "refused, and yet it plays:", block.body)
            places = [i for i, b in enumerate(split_blocks(self.text)) if b.body == block.body]
            need(any(i in self.app._evaluations.rejected for i in places), "no mark on", block.body)
            self.done["blocks refused"] += 1
        else:
            need(not self.is_bad(block), "accepted:", block.body)
            # It may have failed already, if it is one of those that do.
            need(kept == h or "c'mni7" in block.body, "evaluated, and not playing:", block.body)
            self.done["blocks accepted"] += 1

    async def do_eval_all(self):
        await self.keys("ctrl+a")
        if self.trouble:
            return
        await self.settled()
        last = {b.slot: b for b in split_blocks(self.text) if b.kind == "pattern" and b.slot is not None}
        for block in last.values():
            if block.slot in range(1, 17) and block.body not in self.ledger.refused and "c'mni7" not in block.body:
                need(self.ledger.wanted.get(block.slot) == fnv1a(block.body), "^A left out", block.body)

    async def do_mute(self):
        if block := self.some_block():
            self.cursor_to(block.start)
            await self.keys(*["ctrl+t"] * self.random.choice([1, 2, 2, 3]))

    async def do_hush(self):
        await self.keys("ctrl+k")
        if not self.trouble:
            await self.settled()
            need(not self.ledger.wanted, "playing after a hush")

    async def do_hush_between(self):
        block = self.some_block()
        if block:
            self.cursor_to(block.start)
            await self.keys("ctrl+e", "ctrl+k", "ctrl+e")

    # ---- files -------------------------------------------------------------------------------

    def in_file(self):
        return self.text + ("" if not self.text or self.text.endswith("\n") else "\n")

    async def do_save(self):
        await self.keys("ctrl+o")
        await until(lambda: not self.app.filing.unsaved)
        self.files[self.name] = self.in_file()
        for name, text in self.files.items():
            need((self.folder / name).read_text() == text, "another text in", name)

    async def do_open_another(self):
        await self.do_save()
        self.name = self.random.choice(["a.tidal", "b.tidal", "c.tidal"])
        await self.keys("ctrl+r")
        await self.d.asked("Open:")
        await self.keys(*self.name, "enter")
        self.text = self.files.get(self.name, "")
        await until(lambda: self.app.path.name == self.name and self.area.text == self.text)
        await self.calm()

    async def do_wait_for_the_copy(self):
        """The recovery file has the text a moment after the last key, or is gone if nothing is unsaved."""

        def is_there():
            texts = [json.loads(f.read_text())["text"] for f in self.d.recovery_files()]
            return texts == ([self.text] if self.app.filing.unsaved else [])

        try:
            await until(is_there, 8)
        except AssertionError:
            raise Fault("the recovery file has another text") from None

    # ---- trouble -----------------------------------------------------------------------------

    async def do_pull_the_cable(self):
        self.trouble = "pulled"
        self.cable.unlink()
        await self.some_actions()
        await asyncio.sleep(self.random.uniform(0, 2))
        os.symlink(self.sim._port, self.cable)

    async def do_freeze(self):
        self.trouble = "frozen"
        pid = self.sim._process.pid
        os.kill(pid, signal.SIGSTOP)
        try:
            await self.some_actions()
            await asyncio.sleep(self.random.uniform(0, 4))
        finally:
            os.kill(pid, signal.SIGCONT)

    async def do_kill(self):
        self.trouble = "killed"
        old = self.sim._process
        os.kill(old.pid, signal.SIGKILL)
        await old.wait()
        await until(lambda: self.app.link._connection is None)
        self.ledger.restarted()
        await self.some_actions()
        await self.sim._start()  # plugged in again

    async def some_actions(self):
        """With a Tracker that is in trouble. Nothing may be lost, and nothing may get stuck."""
        actions = [self.do_new_block, self.do_change_block, self.do_eval, self.do_eval_all, self.do_mute, self.do_hush,
                   self.do_save, self.do_undo, self.do_move_around, self.do_small_edit]  # fmt: skip
        for action in self.random.choices(actions, k=self.random.randint(1, 5)):
            self.last.append(f"{self.trouble}: {action.__name__[3:]}")
            await action()
            self.is_kept()

    # ---- what is checked ---------------------------------------------------------------------

    async def status(self):
        """The Tracker's own words, if it can be asked."""
        try:
            reply = await self.app.link.request("status", timeout=10)
        except (link.LinkDown, link.RequestTimeout):
            return None
        return {int(item["slot"]): item for item in reply.items}

    def as_wanted(self, status):
        """None if every slot is what the ledger says, else what isn't."""
        for n in range(1, 17):
            item, wanted = status.get(n), self.ledger.wanted.get(n)
            newest = (int(item["next"], 16) or int(item["hash"], 16)) if item and item["state"] != "stopped" else None
            if newest != wanted:
                return f"d{n} should play {self.ledger.bodies.get(wanted)!r}, and its status is {item}"
            if bool(item and item["muted"] == "1") != (n in self.ledger.muted):
                return f"d{n} is muted or not, unlike what was asked: {item}"
        return None

    def as_shown(self, status):
        """None if the line of slots and the markers fit the status, else what doesn't."""
        blocks, rejected = split_blocks(self.text), self.app._evaluations.rejected
        wanted = {}
        for n in range(1, 17):
            mine = [b for b in blocks if b.slot == n]
            wanted[n] = state_of(status.get(n), mine, any(blocks[i].slot == n for i in rejected))
        line = self.d.screen()[-3]
        expected = " " + " ".join(f"{n}{SIGNS[state]}" for n, state in wanted.items())
        if line.rstrip() != expected:
            return f"the line of slots is {line.rstrip()!r} instead of {expected!r}"
        markers = {}
        for row, (marker, _) in self.area._markers.items():
            at = self.area.location_to_offset((row, 0))
            block = next(b for b in blocks if b.start <= at <= b.end)
            if block.slot in wanted:
                markers.setdefault(block.slot, []).append(marker)
        for n, state in wanted.items():
            has_blocks = any(b.slot == n for b in blocks)
            if (MARKERS.get(state) in markers.get(n, [])) != bool(state and has_blocks):
                return f"the markers of d{n} are {markers.get(n)}, and the line says {state}"
        return None

    async def agrees(self):
        """The Tracker, the wire and the screen say the same, at the latest after a while."""
        self.is_kept()
        need(len(self.app.screen_stack) == 1, "a question is open")
        end, why = time.monotonic() + PATIENCE, "not connected"
        while time.monotonic() < end:
            if self.app.link._connection and self.app.session._status_known:
                await self.settled()
                if (status := await self.status()) is not None:
                    if self.ledger.unsure:  # nobody can know: only what comes later counts
                        self.ledger.wanted = {
                            n: int(i["next"], 16) or int(i["hash"], 16) for n, i in status.items() if i["state"] != "stopped"
                        }
                        self.ledger.muted = {n for n, i in status.items() if i["muted"] == "1"}
                        self.ledger.unsure = False
                        self.done["unknown after a lost connection"] += 1
                    await self.d.pilot.pause()
                    why = self.as_wanted(status) or self.as_shown(status) or await self.names_differ()
                    if why is None:
                        self.done["checks of all slots"] += 1
                        return
            await asyncio.sleep(0.1)
        raise Fault(f"after {PATIENCE:g} s: {why}")

    async def names_differ(self):
        """None if the editor knows the synths that the Tracker has."""
        try:
            reply = await self.app.link.request("list", "synths")
        except (link.LinkDown, link.RequestTimeout):
            return "no answer to list synths"
        library = self.app.session.library
        if not (library.functions and library.instruments and library.patches):
            return "a list is missing"
        return None if reply.items == library.synths else f"the synths are {reply.items}, not {library.synths}"

    async def is_heard(self):
        """Every slot that plays sounds. Every other one doesn't."""
        status = await self.status()
        if status is None:
            raise Fault("no status in quiet times")
        periods = {}
        for n in self.ledger.wanted:
            item = status[n]
            bodies = [self.ledger.bodies.get(int(item[key], 16), "") for key in ("hash", "next")]
            periods[n] = max(self.period(body) for body in bodies) if item["state"] == "playing" else 0
        since, before, versions = time.monotonic(), self.notes.read(), self.ledger.wanted.copy()
        cycle = 1 / self.app.session.cps
        # Without what was edited at random, as nobody knows here how that sounds.
        silent = {n for n, period in periods.items() if period and n not in self.ledger.muted}
        audible = len(silent)
        # One cycle more, and a moment for what is under way.
        while silent and time.monotonic() < since + max(periods[n] for n in silent) * cycle + cycle + 1:
            await asyncio.sleep(0.05)
            count = self.notes.read()
            silent -= {n for n in silent if count[n] > before[n]}
        if any(self.ledger.wanted.get(n) != versions[n] for n in silent):
            self.done["slots that failed while listening"] += 1
            await self.is_heard()  # some fell back to an older version, or had none
            return
        for n in sorted(silent):
            codes = {code for at, code in self.ledger.warned.get(n, ()) if at > since - 1}
            loads = any(at > since - 2 for at in self.ledger.loading)
            need(codes or loads, f"d{n} is silent without a reason:", self.ledger.bodies.get(self.ledger.wanted.get(n)))
            for code in codes:
                self.done[f"silent slots with a reason: {code}"] += 1
        self.done["slots heard"] += audible - len(silent)
        quiet = [n for n in range(1, 17) if n in self.ledger.muted or n not in periods]
        before = self.notes.read()
        await asyncio.sleep(0.3)
        count = self.notes.read()
        for n in quiet:
            need(count[n] == before[n], f"d{n} sounds, and must not")

    @staticmethod
    def period(body):
        """In cycles. A text that was edited at random can be silent for good: 0."""
        pattern = re.sub(r"^\s*(d\d+|jump\w+ \d+ \d+) \$ ", "", body)
        for template, period in GOOD:
            if re.fullmatch(re.escape(template).replace(r"\{m\}", r"\d"), pattern):
                return period
        return 1 if re.fullmatch(r"n \"<(0 )+c'mni7>\" # s \"syn1\"", pattern) else 0

    def no_errors(self):
        need(self.app.is_running, "the editor has ended")
        log = self.app.state_dir / "errors.log"
        need(not log.exists(), "errors.log:", log.read_text() if log.exists() else "")

    # ---- memory ------------------------------------------------------------------------------

    async def measure(self):
        """With the same text, nothing playing and everything answered."""
        await self.do_save()
        self.name = "quiet.tidal"
        self.files[self.name] = FIRST
        (self.folder / self.name).write_text(FIRST)
        await self.keys("ctrl+r")
        await self.d.asked("Open:")
        await self.keys(*self.name, "enter")
        self.text = FIRST
        await until(lambda: self.app.path.name == self.name and self.area.text == FIRST)
        await self.calm()
        await self.do_hush()
        await self.agrees()
        gc.collect()
        pid = self.sim._process.pid
        self.memory.append((self.elapsed / 60, _megabytes(os.getpid()), sys.getallocatedblocks(), _megabytes(pid), pid))
        row = "{:5.1f} min  editor {:6.1f} MB, {:8d} blocks   simulator {:5.1f} MB (process {})".format(*self.memory[-1])
        print(row, file=sys.__stdout__, flush=True)  # Textual keeps what is printed while it runs

    # ---- all of it ---------------------------------------------------------------------------

    ACTIONS = {
        "new_block": 10, "change_block": 10, "small_edit": 6, "delete_block": 5, "complete": 3, "undo": 3, "move_around": 4,
        "eval": 24, "eval_all": 6, "mute": 5, "hush": 2, "hush_between": 3,
        "save": 2, "open_another": 1, "wait_for_the_copy": 1,
        "pull_the_cable": 1.5, "freeze": 1.5, "kill": 0.8,
    }  # fmt: skip

    async def run(self):
        next_measure = 0.0
        while self.elapsed < self.seconds:
            if self.elapsed >= next_measure:
                await self.measure()
                next_measure = self.elapsed + min(60, self.seconds / 6)
            # One simulator lives for more than half of the time, so that its memory says something.
            may_kill = not 0.25 < self.elapsed / self.seconds < 0.85
            names = [a for a in self.ACTIONS if a != "kill" or may_kill]
            if len(self.text) > 3000:
                names = ["delete_block"]
            [name] = self.random.choices(names, [self.ACTIONS[a] for a in names])
            self.last.append(name)
            await getattr(self, f"do_{name}")()
            self.done[name] += 1
            self.is_kept()
            self.no_errors()
            if self.trouble or self.random.random() < 0.2:
                self.trouble = ""
                await self.agrees()
                if self.random.random() < 0.5:
                    await self.is_heard()
        await self.measure()


def _clipboard():
    file = Path(os.environ["FAKE_CLIPBOARD"])
    return file.read_bytes().decode() if file.exists() else ""


def _megabytes(pid):
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout) / 1024


async def soak(minutes, seed, folder):
    as_in_the_program()
    (folder / "a.tidal").write_text(FIRST)
    cable, notes = folder / "cable", folder / "notes"
    ledger = Ledger()
    listen(ledger)
    async with SimProcess("--notes", str(notes), "--noise") as sim:
        os.symlink(sim._port, cable)

        def find_port():
            sim.port  # takes the link away if the simulator has ended
            return str(cable) if cable.exists() else None

        app = TrackerLiveApp(folder / "a.tidal", find_port, folder / "state")
        async with app.run_test(size=(80, 24)) as pilot:
            d = Desk(app, pilot, sim, notes)
            await until(lambda: "● tracker-sim" in header(app) and app.session.library.functions)
            this = Soak(d, sim, cable, NoteLog(notes), folder, ledger, Random(seed), minutes * 60)
            try:
                await this.run()
            except (Exception, asyncio.CancelledError):
                print(f"\nFAULT after {this.elapsed:.0f} s, seed {seed}\nlast actions: {', '.join(this.last)}")
                print(f"message line: {message(app)!r}\ntext:\n{this.text}\n")
                traceback.print_exc()
                return 1
            finally:
                print("\n" + "\n".join(f"{count:7d}  {name}" for name, count in sorted(this.done.items())))
                print("\non the wire:\n" + "\n".join(f"{count:7d}  {name}" for name, count in sorted(ledger.counts.items())))
                print(f"\nslowest reply to eval: {ledger.slowest * 1000:.0f} ms (a frozen Tracker included)")
    return judge(this.memory)


def judge(memory):
    """After a warm-up of a third of the time nothing may grow much. 0 or 1, as the program's result."""
    late = memory[len(memory) // 3 :]
    half = len(late) // 2
    result = 0
    for name, column, spare in (("editor, MB", 1, 10), ("editor, blocks of Python", 2, 60_000), ("simulator, MB", 3, 2)):
        rows = late
        if column == 3:  # the one that lived longest
            longest = Counter(row[4] for row in memory).most_common(1)[0][0]
            rows = [row for row in memory if row[4] == longest]
            half = len(rows) // 2
        values = [row[column] for row in rows]
        if len(values) < 4:
            print(f"{name}: the run was too short to say anything")
            continue
        before, after = median(values[:half]), median(values[half:])
        grows = after > before + spare
        print(f"{name}: {before:.1f}, then {after:.1f}{'  GROWS' if grows else ''}")
        result = result or int(grows)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else int(time.time())
    subprocess.run(["make", "sim"], cwd=conftest.ROOT, check=True, stdout=subprocess.DEVNULL)
    print(f"seed {seed}, {args.minutes:g} minutes", flush=True)
    with tempfile.TemporaryDirectory(prefix="tracker-live-soak-") as folder:
        result = asyncio.run(soak(args.minutes, seed, Path(folder).resolve()))
    conftest.pytest_unconfigure()
    print("all was well" if result == 0 else "NOT WELL")
    return result


if __name__ == "__main__":
    sys.exit(main())
