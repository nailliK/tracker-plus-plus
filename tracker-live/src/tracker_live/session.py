# SPDX-License-Identifier: GPL-3.0-or-later
"""What the Tracker is doing, as far as the editor knows, and the commands that change it.

No I/O of its own: requests go through `request` (the link's), events come in through `on_event`.
All of it runs on the event loop. Positions on the wire are UTF-8 bytes; the ones here are characters.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from tracker_live.background import at_once
from tracker_live.document import Block, byte_to_char, fnv1a, parse_synth
from tracker_live.link import LinkDown, LiveOff, Reply, RequestTimeout, RequestTooLong
from tracker_live.protocol import MAX_CLOCK, MAX_ID, Message, hello_numbers, number, tempo
from tracker_live.tracker import Tracker

Marker = Literal["playing", "queued", "edited", "muted", "error"]
SlotState = Marker | Literal["unavailable"] | None  # of a pattern slot. None: there is nothing in it
_MOST_URGENT: list[Marker] = ["error", "muted", "queued", "playing", "edited"]  # if a slot has several

NOT_CONNECTED = "Not connected to a Tracker"
NO_ANSWER = "The Tracker did not answer"
LIVE_OFF = "Live mode is off on the Tracker"
PROJECT_SYNTHS = "Live mode plays the project's synths; set them up on the Tracker."
LISTS = ("synths", "instruments", "patches", "functions")

_log = logging.getLogger(__name__)
_HASH = re.compile(r"[0-9a-fA-F]{1,8}")


@dataclass(eq=False)
class _Load:
    """A `synth` request of ours, from before it is sent until its event came or nobody waits any more."""

    future: asyncio.Future[Message]
    name: str  # as the line gave it: `name` or `engine/name`
    voices: int | None  # as the line gave it
    armed: bool = False  # set when the reply says ok: an event before that is an older load's


@dataclass
class Slot:
    state: str  # stopped, queued or playing
    hash: int
    next: int
    muted: bool
    error: str
    error_hash: int = 0  # the version that failed; not always the one playing
    error_pos: tuple[int, int] | None = None  # bytes in the body of `error_hash`


@dataclass(frozen=True)
class Outcome:
    ok: bool
    message: str
    span: tuple[int, int] | None = None  # chars within block.body
    # Not ok because there was no answer, which says nothing about the block. (Not part of `==`.)
    unanswered: bool = field(default=False, compare=False)


@dataclass
class Library:
    instruments: list[dict] = field(default_factory=list)
    synths: list[dict] = field(default_factory=list)
    patches: list[dict] = field(default_factory=list)
    functions: list[dict] = field(default_factory=list)


def patch_token(name: str) -> str:
    """The device's name for a patch or engine, as `patchToken` makes it (engine/core/mapping.cpp).

    It works on UTF-8 bytes: a `.patch` ending (any case, unless that is the whole name) is dropped, ASCII
    letters are lowered, every byte that is not a letter, digit, `-`, `_` or `.` becomes `_`, and only the
    first 15 bytes are kept. Like C, it stops at a NUL.
    """
    raw = name.encode().split(b"\0")[0]
    if len(raw) > 6 and raw[-6:].lower() == b".patch":
        raw = raw[:-6]
    return bytes(c if c in b"abcdefghijklmnopqrstuvwxyz0123456789-_." else 95 for c in raw.lower()[:15]).decode()


def _same_patch(name: str, entry: dict[str, str]) -> bool:
    """Whether a synth line's `name` or `engine/name` is the patch of this list entry or event."""
    # As the device does (engine/live/runtime.cpp): split at the first `/`, then shorten both.
    engine, slash, patch = name.partition("/") if "/" in name else ("", "", name)
    if entry.get("name") != patch_token(patch):
        return False
    return not slash or patch_token(entry.get("engine", "")) == patch_token(engine)


def _answers(load: _Load, event: dict[str, str]) -> bool:
    """Whether a success event is for this load: the patch it asked for, and its voice count if it gave one."""
    return _same_patch(load.name, event) and (load.voices is None or event.get("voices") == str(load.voices))


def _hex(fields: dict[str, str], key: str) -> int:
    text = fields.get(key, "")
    return int(text, 16) if _HASH.fullmatch(text) else 0


def _pos(fields: dict[str, str]) -> tuple[int, int] | None:
    """Bytes in the body. None if the place isn't known."""
    a, _, b = fields.get("pos", "").partition(":")
    start, end = number(a), number(b)
    return None if start is None or end is None else (start, end)


def _slot(fields: dict[str, str]) -> Slot:
    return Slot(
        fields.get("state", "stopped"),
        _hex(fields, "hash"),
        _hex(fields, "next"),
        fields.get("muted") == "1",
        fields.get("err", ""),
        _hex(fields, "errhash"),
        _pos(fields),
    )


def _versions(slot: Slot, stopped: bool) -> dict[int, Marker]:
    """The hashes of the version that plays and of the one that waits, unless it is the same.

    `stopped`: the Tracker's transport is. Then nothing plays, and the newest version waits for Play.
    """
    if stopped:
        return {h: "queued" for h in [slot.next or slot.hash] if h}
    versions: dict[int, Marker] = {}
    if slot.hash:
        versions[slot.hash] = "playing"
    if slot.next:
        versions.setdefault(slot.next, "queued")
    return versions


def _span(body: str, pos: tuple[int, int] | None) -> tuple[int, int] | None:
    if pos is None:
        return None
    a, b = byte_to_char(body, pos[0]), byte_to_char(body, pos[1])
    return (a, max(a, b))


def _failure(reply: Reply, body: str | None = None) -> Outcome:
    f = reply.fields
    if f.get("code") == "off":
        return Outcome(False, LIVE_OFF, unanswered=True)
    span = _span(body, _pos(f)) if body is not None else None
    return Outcome(False, f.get("msg") or f.get("code") or "The Tracker refused it", span)


def _loaded(slot: int, entry: dict[str, str]) -> str:
    voices = entry.get("voices", "")
    count = f", {voices} voice{'' if voices == '1' else 's'}" if voices else ""
    return f"synth {slot}: {entry.get('name', 'loaded')}{count}"


def _refused_load(slot: int, reply: Reply) -> Outcome:
    if reply.fields.get("code") == "unsupported":
        return Outcome(False, PROJECT_SYNTHS)
    outcome = _failure(reply)
    if outcome.unanswered:
        return outcome
    message = outcome.message
    return Outcome(False, message if message.startswith(f"synth {slot} ") else f"synth {slot}: {message}")


class Session:
    def __init__(
        self,
        request: Callable[..., Awaitable[Reply]],
        on_change: Callable[[], None],
    ) -> None:
        self._request = request
        self._on_change = on_change
        self.slots: dict[int, Slot] = {}
        self._status_known = False  # whether `slots` is all there is. An event can tell of one slot before that.
        self.library = Library()
        self.limits: dict[str, int] = {}
        self.tracker = Tracker()
        self.cps: float | None = None
        self._loads: dict[int, list[_Load]] = {}  # in order; one `synth` event ends the oldest armed one
        # The slots whose `synth` event came while `list synths` was asked, and whether the last one was a success.
        self._synth_watchers: list[dict[int, bool]] = []
        self._status_watchers: list[set[int]] = []  # slots whose event came while `status` was asked
        self._tasks: set[asyncio.Task[None]] = set()  # the work of this connection
        self._looking: asyncio.Task[None] | None = None  # the `status` asked for after a timeout
        self._mute_locks: dict[int, asyncio.Lock] = {}
        self._epoch = 0  # counts disconnections

    async def _ask(self, command: str, *args: object, **how: Any) -> Reply:
        """Every request goes through here. A reply that comes after `disconnected` is of a connection that is gone."""
        epoch = self._epoch
        reply = await self._request(command, *args, **how)
        if epoch != self._epoch:
            raise LinkDown(NOT_CONNECTED)
        return reply

    def _spawn(self, coroutine: Coroutine[None, None, None], now: bool = False) -> asyncio.Task[None]:
        """Run work of this connection as a task, which `disconnected` cancels. `now`: up to its first wait at once."""
        task = at_once(coroutine) if now else asyncio.get_running_loop().create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._ended)
        return task

    def _ended(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (e := task.exception()) and not isinstance(e, LinkDown):
            _log.error("the Tracker's state could not be learned", exc_info=e)

    # ---- what the device says ------------------------------------------------------------------

    def connected(self, hello: dict[str, str]) -> None:
        """`hello` was accepted: take in its reply, before any event."""
        self.limits = hello_numbers(hello)
        self.tracker.connected(hello)

    async def sync(self, hello: dict[str, str] | None = None) -> None:
        """Learn everything, after connecting or when Live mode was switched on. Events that come meanwhile are
        not overwritten.

        Ends when the `status` and the lists are answered, or the connection is gone, or if Live mode is off. These
        read-only requests wait for their replies however long they take: the device drops none.
        """
        if hello is not None:
            self.connected(hello)
        if not self.tracker.live_on:
            return
        loads = [self._load_status(), *(self._load_list(name) for name in LISTS)]
        await asyncio.wait([self._spawn(load) for load in loads])

    def disconnected(self) -> None:
        self._epoch += 1
        self.tracker.disconnected()
        self._forget()  # the Tracker may have restarted
        for task in list(self._tasks):
            task.cancel()
        for future in [w.future for ws in self._loads.values() for w in ws]:
            if not future.done():
                future.set_exception(LinkDown(NOT_CONNECTED))
        self._loads = {}
        self._on_change()

    def _forget(self) -> None:
        """What plays and what the synths hold is unknown."""
        self.slots = {}
        self._status_known = False
        self.cps = None

    def on_event(self, m: Message) -> None:
        if m.kind != "event":
            return
        try:
            self._event(m)
        except Exception:
            _log.exception("an event of the Tracker could not be used")

    def _event(self, m: Message) -> None:
        f = m.fields
        if m.name == "slot":
            if (n := self._slot_number(f, "patterns")) is None:
                return
            self.slots[n] = _slot(f)
            for watcher in self._status_watchers:
                watcher.add(n)
            self._on_change()
        elif m.name == "synth":
            self._synth_event(m)
        elif m.name == "library":
            self._fetch_soon(*LISTS)
        elif self.tracker.on_event(m):
            if m.name == "live" and not self.tracker.live_on:
                self._forget()
            if m.name == "transport" and (cps := tempo(f.get("cps"))) is not None:
                self.cps = cps
            self._on_change()
            if m.name == "tracks":  # also with the same numbers: then a synth has other voices
                self._fetch_soon("synths")

    def _slot_number(self, fields: dict[str, str], kind: Literal["patterns", "synths"]) -> int | None:
        """None if the device has no such slot."""
        return number(fields.get("slot"), 1, self.limits.get(kind, MAX_ID))

    def _is_usable(self, item: dict[str, str], is_synth: bool) -> bool:
        """Whether the numbers in this entry of a list, or in this event, can be right."""
        if "voices" in item and number(item["voices"]) is None:
            return False
        return not is_synth or self._slot_number(item, "synths") is not None

    def _synth_event(self, m: Message) -> None:
        n = self._slot_number(m.fields, "synths")
        if n is None or not self._is_usable(m.fields, is_synth=True):
            return
        loaded = m.fields.get("ok") == "1"
        for watcher in self._synth_watchers:
            watcher[n] = loaded
        if loaded:
            entry = {k: v for k, v in m.fields.items() if k != "ok"}
            others = [s for s in self.library.synths if int(s["slot"]) != n]
            self.library.synths = sorted([*others, entry], key=lambda s: int(s["slot"]))
            self._on_change()
        else:
            # The slot has its previous patch "if possible", or none. No `library` event follows: ask.
            self._spawn(self._load_synths())
        # A success must name what was asked, or it is an earlier load's: its event can come after later replies.
        # A failure names nothing, so it goes to the oldest load.
        waiting = self._loads.get(n, [])
        for i, load in enumerate(waiting):
            if load.armed and (not loaded or _answers(load, m.fields)):
                del waiting[i]
                if not load.future.done():
                    load.future.set_result(m)
                break

    def _fetch_soon(self, *names: str) -> None:
        if not self.tracker.live_on:
            return  # `sync` follows when it is on again
        for name in names:
            self._spawn(self._load_list(name))

    async def _load_list(self, name: str) -> None:
        """Ask for one list."""
        if name == "synths":
            return await self._load_synths()
        reply = await self._ask("list", name, timeout=None)
        if reply.ok:
            setattr(self.library, name, [i for i in reply.items if self._is_usable(i, is_synth=False)])
            self._on_change()

    async def _load_synths(self) -> None:
        """Ask for `list synths`.

        A slot whose event came meanwhile may have changed after the device wrote its item. After a success
        the event says what it holds. After a failure nothing does, so the item counts; the failure has asked
        for the list once more.
        """
        newer: dict[int, bool] = {}
        self._synth_watchers.append(newer)
        try:
            reply = await self._ask("list", "synths", timeout=None)
        finally:
            # By identity: `remove` would take the first one that is equal, such as another empty one.
            self._synth_watchers = [w for w in self._synth_watchers if w is not newer]
        if not reply.ok:
            return
        keep = {str(n) for n, loaded in newer.items() if loaded}
        synths = [s for s in self.library.synths if s.get("slot") in keep]
        synths += [s for s in reply.items if s.get("slot") not in keep and self._is_usable(s, is_synth=True)]
        self.library.synths = sorted(synths, key=lambda s: int(s["slot"]))
        self._on_change()

    async def _load_status(self) -> None:
        """Ask for `status`. A slot whose event came meanwhile is newer than the reply: it stays."""
        newer: set[int] = set()
        self._status_watchers.append(newer)
        try:
            reply = await self._ask("status", timeout=None)
        finally:
            self._status_watchers = [w for w in self._status_watchers if w is not newer]  # not an equal one
        if not reply.ok:
            return
        slots = {}
        for item in reply.items:
            if (n := self._slot_number(item, "patterns")) is not None:
                slots[n] = _slot(item)
        for n in newer:
            if n in self.slots:
                slots[n] = self.slots[n]
        self.slots = slots
        self._status_known = True
        if (cps := tempo(reply.fields.get("cps"))) is not None:
            self.cps = cps
        self.tracker.transport(reply.fields)
        self._on_change()

    # ---- what the editor asks for --------------------------------------------------------------

    async def _attempt[T](self, action: Callable[[], Awaitable[T]]) -> T | Outcome:
        """The outcome of `action`, or why there is none. A timeout is followed by one `status`, not by a repeat."""
        try:
            return await action()
        except LiveOff:
            return Outcome(False, LIVE_OFF, unanswered=True)
        except LinkDown:
            return Outcome(False, NOT_CONNECTED, unanswered=True)
        except RequestTimeout:
            self._look()
            return Outcome(False, NO_ANSWER, unanswered=True)
        except RequestTooLong as e:
            return Outcome(False, str(e))

    def _look(self) -> None:
        """After a timeout the request may have gone through: ask for the `status`. Nobody waits for the answer, as
        a Tracker that hangs doesn't give that one either, and the timeout should be told first.
        """
        self._looking = self._spawn(self._load_status(), now=True)

    async def eval_block(self, b: Block) -> Outcome:
        if b.kind == "hush":
            return await self.hush()
        if b.kind == "synth":
            return await self._attempt(lambda: self._eval_synth(b))
        return await self._attempt(lambda: self._eval(b))

    async def _eval(self, b: Block) -> Outcome:
        reply = await self._ask("eval", body=b.body.encode())
        if not reply.ok:
            return _failure(reply, b.body)
        f = reply.fields
        if "cps" in f:
            if (cps := tempo(f["cps"])) is None:
                return Outcome(True, "setcps ok")
            self.cps = cps
            self._on_change()
            return Outcome(True, f"{self.cps:g} cps")
        if (slot := self._slot_number(f, "patterns")) is not None:
            return Outcome(True, f"d{slot} ok")
        return Outcome(True, "ok")

    async def _eval_synth(self, b: Block) -> Outcome:
        try:
            line = parse_synth(b.body)
        except ValueError as e:
            return Outcome(False, str(e))
        return await self._load_synth(line.slot, line.name, line.voices)

    async def _load_synth(self, slot: int, name: str, voices: int | None) -> Outcome:
        """Load a patch and wait for its event."""
        loop = asyncio.get_running_loop()
        # Register before asking: the event may come at once.
        load = _Load(loop.create_future(), name, voices)
        self._loads.setdefault(slot, []).append(load)
        try:
            reply = await self._ask("synth", slot, voices or 0, body=name.encode())
            if not reply.ok:
                return _refused_load(slot, reply)
            load.armed = True
            event = await load.future
        finally:
            if load in self._loads.get(slot, []):
                self._loads[slot].remove(load)
        if event.fields.get("ok") == "1":
            return Outcome(True, _loaded(slot, event.fields))
        return Outcome(False, f"synth {slot}: {event.fields.get('err') or 'the load failed'}")

    def hush(self) -> asyncio.Task[Outcome]:
        """Stop everything. The request is in the link's queue when this returns: whatever is sent later, by a
        task that was started before too, comes behind it.
        """

        async def action() -> Outcome:
            reply = await self._ask("hush")
            return Outcome(True, "hush ok") if reply.ok else _failure(reply)

        return at_once(self._attempt(action))

    async def toggle_mute(self, slot: int) -> Outcome:
        async def action() -> Outcome:
            known = self.slots.get(slot) or Slot("stopped", 0, 0, False, "")
            muted = known.muted
            reply = await self._ask("mute", slot, "off" if muted else "on")
            if not reply.ok:
                return _failure(reply)
            # The `slot` event comes after the reply, but the next toggle must not wait for it.
            self.slots[slot] = replace(self.slots.get(slot, known), muted=not muted)
            self._on_change()
            return Outcome(True, f"d{slot} {'unmuted' if muted else 'muted'}")

        # One after the other: each one depends on what the one before it did.
        async with self._mute_locks.setdefault(slot, asyncio.Lock()):
            if self._looking:  # an unanswered one may have gone through
                await asyncio.wait([self._looking])
            return await self._attempt(action)

    # ---- what the screen shows -----------------------------------------------------------------

    def markers(self, blocks: list[Block]) -> dict[int, Marker]:
        """The markers of all blocks that have one, by index."""
        by_slot: dict[int, list[Block]] = {}
        index: dict[int, int] = {}
        for i, b in enumerate(blocks):
            if b.kind == "pattern" and b.slot in self.slots:
                by_slot.setdefault(b.slot, []).append(b)
                index[id(b)] = i
        shown: dict[int, Marker] = {}
        for number, mine in by_slot.items():
            shown |= {index[key]: marker for key, marker in self._shown(self.slots[number], mine).items()}
        return shown

    def slot_states(self, blocks: list[Block], shown: dict[int, Marker]) -> dict[int, SlotState]:
        """The state of every pattern slot, in order. Empty if not all are known.

        `shown`: the markers of `blocks`, by index, also those of rejected blocks. A slot has the most urgent one
        of its blocks. Without any, it has the one that its own block would have if it were in the text.
        """
        if not self._status_known:
            return {}
        of_blocks: dict[int, Marker] = {}
        for i, marker in shown.items():
            if (number := blocks[i].slot) is not None:  # only patterns have one
                of_blocks[number] = min(of_blocks.get(number, marker), marker, key=_MOST_URGENT.index)
        states: dict[int, SlotState] = {}
        for number in range(1, self.limits.get("patterns", 0) + 1):
            if not self.tracker.has_track(number):
                states[number] = "unavailable"
            elif number in of_blocks:
                states[number] = of_blocks[number]
            elif slot := self.slots.get(number):
                states[number] = self._without_marker(number, slot, blocks)
            else:
                states[number] = None
        return states

    def _without_marker(self, number: int, slot: Slot, blocks: list[Block]) -> Marker | None:
        if slot.muted:
            return "muted"
        if slot.state != "stopped":
            return next(reversed(_versions(slot, self._waits).values()), "queued" if self._waits else "playing")
        # It failed and there was no version to go back to. With a block, its text is another one by now.
        if slot.error and not any(b.slot == number for b in blocks):
            return "error"
        return None

    def _shown(self, slot: Slot, mine: list[Block]) -> dict[int, Marker]:
        """The marker of each block of one slot, by id. Of identical blocks, the last one has it."""
        last: dict[int, Block] = {}
        for x in mine:
            last[fnv1a(x.body)] = x
        shown: dict[int, Marker] = {}
        if slot.muted:
            # One block, also when nothing plays: whoever evaluates it later would hear nothing.
            if mine:
                shown[id(last.get(slot.hash) or last.get(slot.next) or mine[-1])] = "muted"
        elif slot.state != "stopped":
            for h, marker in _versions(slot, self._waits).items():
                if h in last:
                    shown[id(last[h])] = marker
            if not shown and mine:
                shown[id(mine[-1])] = "edited"
        if slot.error and slot.error_hash in last:
            shown[id(last[slot.error_hash])] = "error"
        return shown

    def error_span(self, b: Block) -> tuple[int, int] | None:
        """Chars within b.body of the slot's error, if it is this block's version that failed."""
        slot = self.slots.get(b.slot) if b.slot is not None else None
        if slot is None or not slot.error or slot.error_hash != fnv1a(b.body):
            return None
        return _span(b.body, slot.error_pos)

    @property
    def _waits(self) -> bool:
        """Whether every pattern waits for Play on the Tracker."""
        return self.tracker.playing is False

    def sounds(self, slot: int | None) -> bool:
        """Whether a pattern slot plays and isn't muted."""
        known = self.slots.get(slot) if slot is not None and not self._waits else None
        return known is not None and known.state == "playing" and not known.muted

    @property
    def status_known(self) -> bool:
        """Whether `slots` is all there is."""
        return self._status_known

    def plays(self) -> bool:
        """Whether there is music: a pattern that sounds, or that will at the next cycle or at Play."""
        return any(s.state in ("playing", "queued") and not s.muted for s in self.slots.values())

    def lit_spans(self, m: Message, blocks: list[Block]) -> list[tuple[int, int, int]]:
        """(start, end, ms to stay lit) in the document, for steps of slots that sound.

        Steps that are over are left out.
        """
        if (now := number(m.fields.get("now"), 0, MAX_CLOCK)) is None:
            return []
        mine: dict[int, list[Block]] = {step.slot: [] for step in m.lit if self.sounds(step.slot)}
        for b in blocks:
            if b.kind == "pattern" and b.slot in mine:
                mine[b.slot].append(b)
        found: dict[tuple[int, int], Block | None] = {}
        spans = []
        for step in m.lit:
            if step.slot not in mine:
                continue
            left = ((step.at + step.dur - now + 0x80000000) & 0xFFFFFFFF) - 0x80000000
            if left <= 0:
                continue
            version = (step.slot, step.hash)
            if version not in found:
                found[version] = self._block_of(step.slot, step.hash, mine[step.slot])
            if (b := found[version]) is None:
                continue
            a, z = byte_to_char(b.body, step.start), byte_to_char(b.body, step.end)
            if z > a:
                spans.append((b.start + a, b.start + z, left))
        return spans

    def _block_of(self, slot: int, h: int, mine: list[Block]) -> Block | None:
        """The block of a slot that has this hash. Of several, the one with the marker."""
        same = [x for x in mine if fnv1a(x.body) == h]
        if len(same) > 1:
            shown = self._shown(self.slots[slot], mine)
            same = [x for x in same if id(x) in shown] or same
        return same[-1] if same else None
