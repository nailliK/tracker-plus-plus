# SPDX-License-Identifier: GPL-3.0-or-later
"""What the Tracker is doing, as far as the editor knows, and the commands that change it.

No I/O of its own: requests go through `request` (the link's), events come in through `on_event`.
All of it runs on the event loop. Positions on the wire are UTF-8 bytes; the ones here are characters.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from tracker_live.background import at_once
from tracker_live.document import Block, byte_to_char, fnv1a, last_patterns, parse_synth
from tracker_live.lighting import LEAST_MS
from tracker_live.link import REPLY_TIMEOUT, LinkDown, LiveOff, Reply, RequestTimeout
from tracker_live.protocol import MAX_CLOCK, MOST, MOST_BYTES, Message, read_limits, tempo, whole_number
from tracker_live.tracker import Tracker

Marker = Literal["playing", "queued", "edited", "muted", "error"]
SlotState = Marker | Literal["unavailable"] | None  # of a pattern slot. None: there is nothing in it
_MOST_URGENT: list[Marker] = ["error", "muted", "queued", "playing", "edited"]  # if a slot has several

NOT_CONNECTED = "Not connected to a Tracker"
NOT_SENT = "Not sent: the Tracker did not answer"
LIVE_OFF = "Live mode is off on the Tracker"
PROJECT_SYNTHS = "Live mode plays the project's synths; set them up on the Tracker."
SYNTH_TIMEOUT = 10.0  # seconds to wait for a patch to load
STATUS_PAUSE = 1.0  # seconds between an unanswered `status` after connecting and the next one
STATUS_PATIENCE = 8.0  # seconds that the later ones wait at most, for a device that is only slow
LISTS = ("synths", "instruments", "patches", "functions")
LIST_PAUSE = 1.0  # seconds before a list without an answer is asked for again; twice as long after each failure,
LIST_PAUSE_MOST = 60.0  # up to this: the device may be busy with the last request, and others wait behind it

_log = logging.getLogger(__name__)
_HASH = re.compile(r"[0-9a-fA-F]{1,8}")


@dataclass(eq=False)
class _Load:
    """A `synth` request of ours, from before it is sent until its event came or nobody waits any more."""

    future: asyncio.Future[Message]
    ended: asyncio.Future[None]  # done when this load is no longer in `_loads`, for whatever reason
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
    # A synth that was right already, so that nothing was sent. (Nor is this.)
    unchanged: bool = field(default=False, compare=False)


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


class _Hashes:
    """`fnv1a`, kept for the bodies that were used last.

    After a key press all blocks but one are the same, and working out a thousand long ones takes 10 ms and more.
    But every version of a long one would fill the memory. So what counts is the size of them all.
    """

    ROOM = 4_000_000  # characters
    ENTRY = 200  # what an entry takes besides its text, about

    def __init__(self) -> None:
        self._known: dict[str, int] = {}  # the one used last is at the end
        self._size = 0

    def __call__(self, body: str) -> int:
        h = self._known.pop(body, None)
        if h is None:
            h = fnv1a(body)
            self._size += len(body) + self.ENTRY
        self._known[body] = h
        while self._size > self.ROOM:
            oldest = next(iter(self._known))
            del self._known[oldest]
            self._size -= len(oldest) + self.ENTRY
        return h


_hash = _Hashes()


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
    start, end = whole_number(a, 0, MOST_BYTES), whole_number(b, 0, MOST_BYTES)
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
    if f.get("code") == "off":  # the Tracker's own reason only when it is more than the switch
        stopped = f.get("msg", "")
        return Outcome(False, stopped if "stopped" in stopped else LIVE_OFF, unanswered=True)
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


def _always(block: Block) -> bool:
    return True


def _nobody(block: Block, outcome: Outcome) -> None:
    pass


class Session:
    def __init__(
        self,
        request: Callable[..., Awaitable[Reply]],
        on_change: Callable[[], None],
        synth_timeout: float = SYNTH_TIMEOUT,
    ) -> None:
        self._request = request
        self._unanswered = 0  # requests that wait for their reply
        self._on_change = on_change
        self.synth_timeout = synth_timeout
        self.slots: dict[int, Slot] = {}
        self._status_known = False  # whether `slots` is all there is. An event can tell of one slot before that.
        self.library = Library()
        self.limits: dict[str, int] = {}
        self.tracker = Tracker()
        self.cps: float | None = None
        self._loads: dict[int, list[_Load]] = {}  # in order; one `synth` event ends the oldest armed one
        # Slots that may be loading although no load of ours waits for it: we gave up waiting, or the device said
        # `busy`. Until the next event. A load started on the device itself is unknown here until then, so a
        # slot can be skipped that is about to change; its event then corrects the library.
        self._maybe_loading: set[int] = set()
        self._observers: dict[int, list[asyncio.Future[Message]]] = {}  # wait for any `synth` event
        # Whether a slot's entry in `library.synths`, or that it has none, is right: what its last `synth`
        # event said of it (a failure leaves it unknown), or, if no event is newer than the last reply to
        # `list synths`, whether there was such a reply since connecting.
        self._synths_known = False
        self._synths_heard: dict[int, bool] = {}
        self._synth_watchers: list[set[int]] = []  # slots whose event came while `list synths` was asked
        self._status_watchers: list[set[int]] = []  # slots whose event came while `status` was asked
        self._fetching: asyncio.Task[None] | None = None
        self._to_fetch: set[str] = set()  # lists that `_fetching` still has to ask for
        self._missing: list[str] = []  # the lists that the device did not give when last asked
        self._list_requests: dict[str, int] = {}  # how often each list was asked for: the last one counts
        self._asking_again: asyncio.Task[None] | None = None
        self._asking: set[asyncio.Task[None]] = set()  # only to keep the tasks alive
        self._mute_locks: dict[int, asyncio.Lock] = {}
        self._looking: set[asyncio.Task[None]] = set()  # `_look`s that go on
        self._epoch = 0  # counts disconnections

    async def _ask(self, command: str, *args: object, **how: Any) -> Reply:
        """Every request goes through here."""
        self._unanswered += 1
        try:
            return await self._request(command, *args, **how)
        finally:
            self._unanswered -= 1

    # ---- what the device says ------------------------------------------------------------------

    def connected(self, hello: dict[str, str]) -> None:
        """`hello` was accepted: take in its reply, before any event."""
        self.limits, _ = read_limits(hello)
        self.tracker.connected(hello)

    async def sync(self, hello: dict[str, str] | None = None) -> None:
        """Learn everything, after connecting or when Live mode was switched on. Events that come meanwhile are
        not overwritten.

        Ends when the `status` is known, or the connection is gone, or if Live mode is off: nothing is answered then.
        """
        if hello is not None:
            self.connected(hello)
        if not self.tracker.live_on:
            return
        await asyncio.gather(self._sync_lists(), self._sync_status())

    async def _sync_lists(self) -> None:
        epoch = self._epoch
        await self._load_lists()
        if epoch == self._epoch:
            self._on_change()

    async def _sync_status(self) -> None:
        """Ask until there is an answer, one at a time: without it, nobody knows which slots play."""
        epoch, timeout = self._epoch, REPLY_TIMEOUT
        while True:
            try:
                await self._load_status(timeout)
            except LinkDown as e:
                _log.info("the status is unknown: %s", e)
                return
            except RequestTimeout as e:
                _log.info("the status is unknown: %s", e)
            except Exception:
                _log.exception("the status is unknown")
                return
            if not self._status_known and epoch == self._epoch:
                await asyncio.sleep(STATUS_PAUSE)
            # It may have been asked elsewhere meanwhile.
            if self._status_known or epoch != self._epoch or not self.tracker.live_on:
                return
            timeout = min(2 * timeout, STATUS_PATIENCE)

    def disconnected(self) -> None:
        self._epoch += 1
        self.tracker.disconnected()
        self._forget()  # the Tracker may have restarted
        waiting = [w.future for ws in self._loads.values() for w in ws]
        waiting += [f for fs in self._observers.values() for f in fs]
        for future in waiting:
            if not future.done():
                future.set_exception(LinkDown(NOT_CONNECTED))
        self._loads = {}
        self._maybe_loading = set()
        self._observers = {}
        if self._fetching:
            self._fetching.cancel()
            self._fetching = None  # it may take a moment to end: an event must not count on it
        self._to_fetch = set()
        self._missing = []
        self._asking_again = None
        for task in self._asking:
            task.cancel()
        self._on_change()

    def _forget(self) -> None:
        """What plays and what the synths hold is unknown."""
        self.slots = {}
        self._status_known = False
        self.cps = None
        self._synths_known = False
        self._synths_heard = {}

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
        return whole_number(fields.get("slot"), 1, self.limits.get(kind, MOST))

    def _is_usable(self, item: dict[str, str], is_synth: bool) -> bool:
        """Whether the numbers in this entry of a list, or in this event, can be right."""
        if "voices" in item and whole_number(item["voices"], 0, MOST) is None:
            return False
        return not is_synth or self._slot_number(item, "synths") is not None

    def _synth_event(self, m: Message) -> None:
        n = self._slot_number(m.fields, "synths")
        if n is None or not self._is_usable(m.fields, is_synth=True):
            return
        loaded = m.fields.get("ok") == "1"
        self._synths_heard[n] = loaded
        self._maybe_loading.discard(n)
        for watcher in self._synth_watchers:
            watcher.add(n)
        if loaded:
            entry = {k: v for k, v in m.fields.items() if k != "ok"}
            others = [s for s in self.library.synths if int(s["slot"]) != n]
            self.library.synths = sorted([*others, entry], key=lambda s: int(s["slot"]))
            self._on_change()
        else:
            # The slot has its previous patch "if possible", or none. No `library` event follows: ask.
            self._keep(asyncio.get_running_loop().create_task(self._learn_synths([n])))
        # The device replies to a load before it sends its event, but an event can wait in its queue while
        # later replies go first: a success must name what was asked, or it is an earlier load's. A failure
        # has no name, so a late one can't be told apart: it goes to the oldest load.
        waiting = self._loads.get(n, [])
        for i, load in enumerate(waiting):
            if load.armed and (not loaded or _answers(load, m.fields)):
                del waiting[i]
                if not load.future.done():
                    load.future.set_result(m)
                break
        for future in self._observers.pop(n, []):
            if not future.done():
                future.set_result(m)

    def _keep(self, task: asyncio.Task[None]) -> asyncio.Task[None]:
        """Until it is done, or the connection is gone."""
        self._asking.add(task)
        task.add_done_callback(self._asking.discard)
        return task

    def _fetch_soon(self, *names: str) -> None:
        if not self.tracker.live_on:
            return  # `sync` follows when it is on again
        self._to_fetch.update(names)
        if self._fetching is None or self._fetching.done():
            self._fetching = asyncio.get_running_loop().create_task(self._fetch_lists())

    async def _fetch_lists(self) -> None:
        # One fetch for a burst of events; one more if one comes while fetching, also if this one fails.
        while self._to_fetch:
            names = [n for n in LISTS if n in self._to_fetch]
            self._to_fetch = set()
            try:
                await self._load_lists(names)
                self._on_change()
            except Exception:
                _log.exception("the lists were not fetched")

    async def _load_lists(self, names: Iterable[str] = LISTS) -> None:
        """Ask for these lists. Each is used when its reply comes, whatever becomes of the others.

        Those that the device didn't give are asked for again later, without waiting for that.
        """
        epoch = self._epoch
        results = await asyncio.gather(*(self._load_list(n) for n in names), return_exceptions=True)
        for name, e in zip(names, results):
            if isinstance(e, (LinkDown, RequestTimeout)):
                _log.info("the list of %s was not fetched: %s", name, e)
            elif isinstance(e, Exception):
                _log.error("the list of %s was not fetched", name, exc_info=e)
        if self._missing and epoch == self._epoch and (self._asking_again is None or self._asking_again.done()):
            self._asking_again = self._keep(asyncio.get_running_loop().create_task(self._load_missing_lists()))

    async def _load_missing_lists(self) -> None:
        """Ask for the missing lists, one at a time, until all are there or the connection is gone.

        Nothing else waits for a reply then, not even for the end of a load: the device takes requests in their
        order, so whatever is pressed meanwhile would come after the list. Nobody knows which slots play without
        the `status`, so that comes first.
        """
        epoch, pause = self._epoch, LIST_PAUSE
        while self._missing:
            await asyncio.sleep(pause)
            if epoch != self._epoch:
                return
            if not self._missing or not self._status_known or self._unanswered or any(self._loads.values()):
                continue
            name = self._missing.pop(0)  # if it fails, it is the last one
            try:
                await self._load_list(name, STATUS_PATIENCE)
            except LinkDown:
                return
            except RequestTimeout as e:
                _log.info("the list of %s was not fetched: %s", name, e)
            except Exception:
                _log.exception("the list of %s was not fetched", name)
                return
            if epoch != self._epoch:
                return
            if name in self._missing:
                pause = min(2 * pause, LIST_PAUSE_MOST)
            else:
                pause = LIST_PAUSE
                self._on_change()

    async def _load_list(self, name: str, timeout: float = REPLY_TIMEOUT) -> None:
        """Only the newest request says whether the list is missing: an older answer can be out of date.

        It isn't used either. But `_load_synths` uses its own, as events tell it what has changed since.
        """
        epoch, loaded = self._epoch, False
        number = self._list_requests[name] = self._list_requests.get(name, 0) + 1

        def is_newest() -> bool:
            return epoch == self._epoch and number == self._list_requests[name]

        try:
            if name == "synths":
                loaded = await self._load_synths(timeout)
            else:
                reply = await self._ask("list", name, timeout=timeout)
                loaded = reply.ok
                if loaded and is_newest():
                    setattr(self.library, name, [i for i in reply.items if self._is_usable(i, is_synth=False)])
        finally:
            if is_newest():
                self._missing = [n for n in self._missing if n != name] + ([] if loaded else [name])

    async def _load_synths(self, timeout: float = REPLY_TIMEOUT) -> bool:
        """Ask for `list synths`. False if the Tracker refused.

        A slot whose event came meanwhile may have changed after the device wrote its item. After a success
        the event says what it holds. After a failure nothing does, until a list that was asked for later.
        """
        newer: set[int] = set()
        self._synth_watchers.append(newer)
        epoch = self._epoch
        try:
            reply = await self._ask("list", "synths", timeout=timeout)
        finally:
            # By identity: `remove` would take the first set that is equal, such as another empty one.
            self._synth_watchers = [w for w in self._synth_watchers if w is not newer]
        if epoch != self._epoch:
            return True  # about a connection that is gone: nothing is learned, but it can be asked again
        if not reply.ok:
            return False
        keep = {str(n) for n in newer if self._synths_heard.get(n, True)}
        synths = [s for s in self.library.synths if s.get("slot") in keep]
        synths += [s for s in reply.items if s.get("slot") not in keep and self._is_usable(s, is_synth=True)]
        self.library.synths = sorted(synths, key=lambda s: int(s["slot"]))
        self._synths_heard = {n: known for n, known in self._synths_heard.items() if n in newer}
        self._synths_known = True
        self._on_change()
        return True

    def _loading(self, slot: int) -> bool:
        """Whether a load of the slot is or may be under way. What the slot holds now then says little."""
        return bool(self._loads.get(slot)) or slot in self._maybe_loading

    def _knows_synth(self, slot: int) -> bool:
        return self._synths_heard.get(slot, self._synths_known)

    async def _learn_synths(self, slots: Iterable[int]) -> None:
        """Ask what these slots hold if that is unknown. If there is no answer, it stays unknown."""
        slots = list(slots)
        try:
            while not all(self._knows_synth(n) for n in slots):
                if not await self._load_synths():
                    return
        except (LinkDown, RequestTimeout) as e:
            _log.info("the synths are unknown: %s", e)
        except Exception:
            _log.exception("the synths are unknown")

    async def _load_status(self, timeout: float = REPLY_TIMEOUT) -> None:
        """Ask for `status`. A slot whose event came meanwhile is newer than the reply: it stays."""
        newer: set[int] = set()
        self._status_watchers.append(newer)
        epoch = self._epoch
        try:
            reply = await self._ask("status", timeout=timeout)
        finally:
            self._status_watchers = [w for w in self._status_watchers if w is not newer]  # not an equal one
        if not reply.ok or epoch != self._epoch:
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

    async def _attempt[T](self, action: Callable[[], Awaitable[T]]) -> tuple[T | Outcome, bool]:
        """The outcome of `action`, or why it failed, and whether the Tracker didn't answer in time."""
        try:
            return await action(), False
        except LiveOff:
            return Outcome(False, LIVE_OFF, unanswered=True), False
        except LinkDown:
            return Outcome(False, NOT_CONNECTED, unanswered=True), False
        except RequestTimeout:
            message = "The Tracker did not answer. Not repeated; check the markers"
            return Outcome(False, message, unanswered=True), True
        except ValueError as e:  # the request breaks a limit
            return Outcome(False, str(e)), False
        except Exception as e:
            _log.exception("a command failed")
            return Outcome(False, f"Unexpected error: {e}", unanswered=True), False

    def _look(self) -> None:
        """After a timeout the request may have gone through: ask for the `status`. Nobody waits for the answer, as
        a Tracker that hangs doesn't give that one either, and the timeout should be told first.
        """

        async def look() -> None:
            with suppress(Exception):
                await self._load_status()

        task = at_once(look())
        self._looking.add(task)
        task.add_done_callback(self._looking.discard)

    async def _guarded(self, action: Callable[[], Awaitable[Outcome]]) -> Outcome:
        """Never raises (but for being cancelled). A timeout is followed by one `status`, not by a repeat."""
        outcome, timed_out = await self._attempt(action)
        if timed_out:
            self._look()
        return outcome

    async def eval_block(self, b: Block) -> Outcome:
        if b.kind == "hush":
            return await self.hush()
        if b.kind == "synth":
            return await self._guarded(lambda: self._eval_synth(b))
        return await self._guarded(lambda: self._eval(b))

    async def _eval(self, b: Block) -> Outcome:
        # Also "other" blocks: the device says what is wrong with them.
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
        outcome = await self._load_synth(line.slot, line.name, line.voices)
        assert outcome is not None  # nothing keeps it from being sent
        return outcome

    async def _load_synth(
        self,
        slot: int,
        name: str,
        voices: int | None,
        patient: bool = False,
        may_send: Callable[[], bool] = lambda: True,
    ) -> Outcome | None:
        """Load a patch and wait for the event. `patient`: if another load of the slot is under way, wait for
        its end and load only if the slot then doesn't hold what is asked. All of it within `synth_timeout`.

        `may_send` is asked right before each request. If it says no, there is no outcome.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.synth_timeout
        epoch = self._epoch
        message = f"synth {slot}: no answer from the Tracker after {self.synth_timeout:g} s"
        too_late = Outcome(False, message, unanswered=True)
        waited = False  # for another load
        while True:
            while patient and (others := self._loads.get(slot)):
                waited = True
                _, pending = await asyncio.wait([x.ended for x in others], timeout=max(0.0, deadline - loop.time()))
                if pending:
                    return too_late
            if waited and slot not in self._maybe_loading:
                try:
                    await asyncio.wait_for(self._learn_synths([slot]), max(0.0, deadline - loop.time()))
                except TimeoutError:
                    return too_late
                if self._loading(slot):
                    continue  # one more load began meanwhile
                if epoch == self._epoch and self._has_synth(slot, name, voices):
                    return Outcome(True, _loaded(slot, self._synth(slot)))
            if epoch != self._epoch:
                raise LinkDown(NOT_CONNECTED)
            if not may_send():
                return None
            # Register before asking: the event may come at once.
            load = _Load(loop.create_future(), loop.create_future(), name, voices)
            self._loads.setdefault(slot, []).append(load)
            refused = False
            try:
                reply = await self._ask("synth", slot, voices or 0, body=name.encode())
                refused = not reply.ok
                if reply.ok:
                    load.armed = True
                    try:
                        event = await asyncio.wait_for(load.future, max(0.0, deadline - loop.time()))
                    except TimeoutError:
                        return too_late
                    break
            except (ValueError, LinkDown):  # not sent, or on a connection that is gone: nothing to wait for
                refused = True
                raise
            finally:
                if load in self._loads.get(slot, []):
                    self._loads[slot].remove(load)
                load.ended.set_result(None)
                if load.future.done() and not load.future.cancelled():
                    load.future.exception()  # seen, even if nobody waited for it
                elif not refused and epoch == self._epoch:
                    self._maybe_loading.add(slot)  # it can still go through
            if reply.fields.get("code") == "check" and epoch == self._epoch and slot in self._maybe_loading:
                # The device looks for the patch only if nothing loads there (not so for `range`, which can come
                # first). So that load has ended, but its event may still be on its way: what it left is unknown.
                self._maybe_loading.discard(slot)
                self._synths_heard[slot] = False
            if reply.fields.get("code") != "busy" or epoch != self._epoch:
                return _refused_load(slot, reply)
            self._maybe_loading.add(slot)
            if not patient:
                return _refused_load(slot, reply)
            # Only an event from now on can be the end of the load that made the slot busy.
            seen: asyncio.Future[Message] = loop.create_future()
            self._observers.setdefault(slot, []).append(seen)
            try:
                await asyncio.wait_for(seen, max(0.0, deadline - loop.time()))
            except TimeoutError:
                return too_late
            finally:
                if seen in self._observers.get(slot, []):
                    self._observers[slot].remove(seen)
            waited = True
        if event.fields.get("ok") == "1":
            return Outcome(True, _loaded(slot, event.fields))
        return Outcome(False, f"synth {slot}: {event.fields.get('err') or 'the load failed'}")

    async def eval_all(
        self,
        blocks: list[Block],
        may_send: Callable[[Block], bool] = _always,
        report: Callable[[Block, Outcome], None] = _nobody,
    ) -> list[tuple[Block, Outcome]]:
        """Tempo, then synth loads (waited for), then the last block of each dN.

        Stops when a reply doesn't come in time or the connection is lost. `may_send` is asked right before
        each request; a block that it refuses is left out. `report` gets each outcome as soon as it is known,
        and also those of the synths that were right already, which are not in the result.
        """
        results: dict[int, Outcome] = {}
        index = {id(b): i for i, b in enumerate(blocks)}
        timed_out = False
        stopped = ""  # why nothing more is sent

        def done(b: Block, outcome: Outcome) -> None:
            results[index[id(b)]] = outcome
            report(b, outcome)

        async def run(b: Block, action: Callable[[], Awaitable[Outcome | None]]) -> None:
            nonlocal timed_out, stopped
            outcome, late = await self._attempt(action)
            if outcome is None:
                return
            if outcome.message in (NOT_CONNECTED, LIVE_OFF):
                stopped = outcome.message
            elif late:
                timed_out, stopped = True, stopped or NOT_SENT
            done(b, outcome)

        for b in blocks:
            if b.kind == "other":
                done(b, Outcome(False, "Not a statement the Tracker understands"))
        loads: dict[int, tuple[Block, str, int | None]] = {}
        for b in blocks:
            if b.kind != "synth":
                continue
            try:
                line = parse_synth(b.body)
            except ValueError as e:
                done(b, Outcome(False, str(e)))
                continue
            loads[line.slot] = (b, line.name, line.voices)
        setcps = [b for b in blocks if b.kind == "setcps"][-1:]
        last = {id(b) for b in last_patterns(blocks)}
        # Also those without a slot number: the device says what is wrong with them.
        patterns = [b for b in blocks if b.kind == "pattern" and (b.slot is None or id(b) in last)]

        for b in setcps:
            if may_send(b):
                await run(b, lambda: self._eval(b))
        if not stopped:
            epoch = self._epoch
            await self._learn_synths(slot for slot in loads if not self._loading(slot))
            if epoch != self._epoch:
                stopped = NOT_CONNECTED
        # Compared only now, so that events that came meanwhile count.
        right = {
            slot
            for slot, (_, name, voices) in loads.items()
            if not self._loading(slot) and self._has_synth(slot, name, voices)
        }
        for slot in right:
            report(loads.pop(slot)[0], Outcome(True, _loaded(slot, self._synth(slot)), unchanged=True))
        planned = [*setcps, *(b for b, _, _ in loads.values()), *patterns]
        if not stopped:
            await asyncio.gather(
                *(
                    run(
                        b,
                        lambda b=b, s=slot, n=name, v=voices: self._load_synth(
                            s, n, v, patient=True, may_send=lambda: may_send(b)
                        ),
                    )
                    for slot, (b, name, voices) in loads.items()
                )
            )
        for b in patterns:
            if stopped:
                break
            if may_send(b):
                await run(b, lambda: self._eval(b))
        if timed_out:
            self._look()
        if stopped:
            for b in planned:
                if index[id(b)] not in results:
                    done(b, Outcome(False, stopped, unanswered=True))
        return [(blocks[i], results[i]) for i in sorted(results)]

    def _synth(self, slot: int) -> dict[str, str]:
        """What the library says the slot holds."""
        return next((s for s in self.library.synths if s.get("slot") == str(slot)), {})

    def _has_synth(self, slot: int, name: str, voices: int | None) -> bool:
        """Whether the slot is known to hold this now. False also if what it holds is unknown."""
        if not self._knows_synth(slot):
            return False
        for s in self.library.synths:
            if s.get("slot") != str(slot) or not _same_patch(name, s):
                continue
            if voices is None or s.get("voices") == str(voices):
                return True
        return False

    def hush(self) -> asyncio.Task[Outcome]:
        """Stop everything. The request is in the link's queue when this returns: whatever is sent later, by a
        task that was started before too, comes behind it.
        """

        async def action() -> Outcome:
            reply = await self._ask("hush")
            return Outcome(True, "hush ok") if reply.ok else _failure(reply)

        return at_once(self._guarded(action))

    async def toggle_mute(self, slot: int) -> Outcome:
        async def action() -> Outcome:
            epoch = self._epoch
            known = self.slots.get(slot) or Slot("stopped", 0, 0, False, "")
            muted = known.muted
            reply = await self._ask("mute", slot, "off" if muted else "on")
            if not reply.ok:
                return _failure(reply)
            if epoch == self._epoch:
                # The `slot` event comes after the reply, but the next toggle must not wait for it.
                self.slots[slot] = replace(self.slots.get(slot, known), muted=not muted)
                self._on_change()
            return Outcome(True, f"d{slot} {'unmuted' if muted else 'muted'}")

        # One after the other: each one depends on what the one before it did.
        async with self._mute_locks.setdefault(slot, asyncio.Lock()):
            if self._looking:  # an unanswered one may have gone through
                await asyncio.wait(self._looking)
            return await self._guarded(action)

    # ---- what the screen shows -----------------------------------------------------------------

    def marker(self, b: Block, blocks: list[Block]) -> Marker | None:
        """The marker of one of `blocks`. For all of them, `markers` is much faster."""
        return self.markers(blocks).get(next(i for i, x in enumerate(blocks) if x is b))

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
            last[_hash(x.body)] = x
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
        if slot is None or not slot.error or slot.error_hash != _hash(b.body):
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

        Steps that are over are left out, but not those that could be too short to be seen: they have 0 ms.
        """
        if (now := whole_number(m.fields.get("now"), 0, MAX_CLOCK)) is None:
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
            if left <= 0 and left + LEAST_MS - step.dur <= 0:
                continue
            version = (step.slot, step.hash)
            if version not in found:
                found[version] = self._block_of(step.slot, step.hash, mine[step.slot])
            if (b := found[version]) is None:
                continue
            a, z = byte_to_char(b.body, step.start), byte_to_char(b.body, step.end)
            if z > a:
                spans.append((b.start + a, b.start + z, max(left, 0)))
        return spans

    def _block_of(self, slot: int, h: int, mine: list[Block]) -> Block | None:
        """The block of a slot that has this hash. Of several, the one with the marker."""
        same = [x for x in mine if _hash(x.body) == h]
        if len(same) > 1:
            shown = self._shown(self.slots[slot], mine)
            same = [x for x in same if id(x) in shown] or same
        return same[-1] if same else None
