# SPDX-License-Identifier: GPL-3.0-or-later
"""Which evaluations are on their way, which blocks were rejected, and where those blocks are now.

The text goes on changing while the Tracker answers, so blocks are found again after every change.
No I/O and no screen; runs on the event loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from functools import partial
from weakref import WeakSet

from tracker_live.background import at_once
from tracker_live.document import Block, split_blocks, synth_slot
from tracker_live.faults import guarded
from tracker_live.session import Outcome

type _Key = tuple[str, int | None]


@dataclass(eq=False)
class Evaluation:
    block: Block  # as it was when evaluated
    index: int | None  # where it is in `Evaluations.blocks` now; None once it was edited or removed
    cursor: object  # where the cursor was then, in the caller's terms


@dataclass(eq=False)
class _All:
    """One press of "evaluate all"."""

    evaluations: dict[int, Evaluation]  # of every block of the text as it was, by the block's id
    older: list[Evaluation]  # these go first
    # What may still be sent: a block that is evaluated later by itself takes its slot out, and a hush takes
    # out everything.
    left: set[_Key]
    sent: list[Evaluation] = field(default_factory=list)  # and not answered yet
    results: list[tuple[Evaluation, Outcome]] = field(default_factory=list)
    hushed: bool = False


def _key(block: Block) -> _Key:
    """What can be evaluated once at a time: a pattern slot, a synth slot, or any other kind of block."""
    if block.kind == "synth":
        # Also from a line with a mistake: its error must not be overwritten by an earlier load.
        return "synth", synth_slot(block.body)
    return block.kind, block.slot


def _follow(old: list[Block], new: list[Block]) -> dict[int, int]:
    """Where the unchanged blocks of `old` are in `new`, by index.

    Equal blocks are told apart by what is around them: those before and after the change are matched
    first, and only the rest by text alone, which finds a block that was moved. Where the text doesn't
    tell which of several equal blocks was deleted, the one that is left is the new place of all.
    """
    found: dict[int, int] = {}
    most = min(len(old), len(new))
    first = 0
    while first < most and old[first].body == new[first].body:
        found[first] = first
        first += 1
    last = 1
    while last <= most - first and old[-last].body == new[-last].body:
        found[len(old) - last] = len(new) - last
        last += 1
    free = list(range(first, len(new) - last + 1))
    for i in range(first, len(old) - last + 1):
        match = next((j for j in free if new[j].body == old[i].body), None)
        if match is not None:
            found[i] = match
            free.remove(match)
    end = len(old) - last + 1
    if len(old) - len(new) == end - first:  # only deleted: perhaps as well some blocks further up
        for shift in range(1, first + 1):
            if old[first - shift].body != old[end - shift].body:
                break
            found.setdefault(end - shift, found[first - shift])
    return found


class Evaluations:
    """One evaluation at a time per slot. While one is on its way only the newest text waits.

    `evaluate` does one. `finished` is told its outcome, unless a newer one of the same slot waits: then
    only a missing answer is reported. `spawn` runs a coroutine as a task.

    `submit_all` evaluates the whole text as it is, with `evaluate_all(blocks, may_send, report)`, which is
    `Session.eval_all`. What is newer always wins: it waits for what is on its way, replaces what waits, and
    leaves out the slots of blocks that are submitted after it. `progress` is told what is on its way whenever
    that changes and at each press, `answered` each outcome, and `all_finished` all of them, in the order of
    the text.

    The order on the wire decides what plays after a hush. The task of a slot can be older than the hush and
    take over what is evaluated after it, and the order of the tasks says nothing. So whoever hushes puts the
    request in the link's queue and calls `drop_for_hush` without waiting in between. A block that is a hush is
    sent within `submit`, and waits for nothing.

    An exception, also one of these functions, is logged, and the next evaluation goes on.
    """

    def __init__(
        self,
        evaluate: Callable[[Block], Coroutine[None, None, Outcome]],
        finished: Callable[[Evaluation, Outcome], None],
        spawn: Callable[[Coroutine[None, None, None]], object],
        *,
        evaluate_all: Callable[
            [list[Block], Callable[[Block], bool], Callable[[Block, Outcome], None]], Awaitable[object]
        ],
        answered: Callable[[Evaluation, Outcome], None],
        progress: Callable[[list[Block]], None],
        all_finished: Callable[[list[tuple[Evaluation, Outcome]]], None],
    ) -> None:
        self.text = ""
        self.blocks: list[Block] = []
        # The blocks whose last evaluation failed, by index, with the place of the mistake in the body.
        self.rejected: dict[int, tuple[int, int] | None] = {}
        self._evaluate = evaluate
        self._finished = finished
        self._spawn = spawn
        self._evaluate_all = evaluate_all
        self._answered = answered
        self._progress = progress
        self._all_finished = all_finished
        self._running: dict[_Key, Evaluation | None] = {}  # None: about to take the one that waits
        self._waiting: dict[_Key, Evaluation] = {}
        self._followed: WeakSet[Evaluation] = WeakSet()  # as long as somebody has them
        self._all: _All | None = None  # the one that runs, or waits for older evaluations
        self._next_all: _All | None = None
        self._moved_on = asyncio.Event()  # an evaluation was sent or answered

    def set_text(self, text: str) -> dict[int, int]:
        """Find the blocks again after a change. An edited block loses its mark.

        Returns where the unchanged blocks are now, by index.
        """
        if text == self.text:
            return {i: i for i in range(len(self.blocks))}
        blocks = split_blocks(text)
        moved: dict[int, int] = {}
        with guarded():  # without it the marks are lost, but what is evaluated is right
            moved = _follow(self.blocks, blocks)
        self.text, self.blocks = text, blocks
        self.rejected = {moved[i]: span for i, span in self.rejected.items() if i in moved}
        new = set(range(len(self.blocks))) - set(moved.values())
        for evaluation in self._followed:
            if evaluation.index is not None:
                evaluation.index = moved.get(evaluation.index)
            if evaluation.index is None:  # perhaps it was cut, and is now pasted; or the edit was undone
                body = evaluation.block.body
                evaluation.index = next((i for i in sorted(new) if self.blocks[i].body == body), None)
        return moved

    def submit(self, index: int, cursor: object = None) -> None:
        """Evaluate a block now, or as soon as the one before it in the same slot is answered."""
        evaluation = Evaluation(self.blocks[index], index, cursor)
        self._followed.add(evaluation)
        if evaluation.block.kind == "hush":
            self._spawn(self._finish_hush(evaluation, at_once(self._evaluate(evaluation.block))))
            return
        key = _key(evaluation.block)
        for earlier in (self._all, self._next_all):
            if earlier:
                earlier.left.discard(key)
        self._waiting[key] = evaluation
        self._start(key)

    def submit_all(self) -> bool:
        """Evaluate the text as it is now. False if there is nothing in it to evaluate."""
        evaluations = {id(b): Evaluation(b, i, None) for i, b in enumerate(self.blocks)}
        keys = {_key(b) for b in self.blocks if b.kind != "hush"}
        if not keys:
            return False
        self._followed.update(evaluations.values())
        self._waiting = {key: e for key, e in self._waiting.items() if key not in keys}
        older = [*(e for e in self._running.values() if e), *self._waiting.values()]
        this = _All(evaluations, older, keys)
        if self._all:
            self._next_all = this
            self._show_progress(self._all)
        else:
            self._all = this
            self._show_progress(this)  # first: the task can start at once, and end at once without a Tracker
            self._spawn(self._run_all())
        return True

    def drop_for_hush(self) -> None:
        """What was evaluated before a hush must not start to play after it.

        So patterns that wait are dropped, and whatever `submit_all` has not sent yet. A tempo or a synth that
        waits was asked for by itself and makes no sound: it is still sent.
        """
        self._waiting = {key: e for key, e in self._waiting.items() if key[0] != "pattern"}
        if self._all:
            self._all.left.clear()
            self._all.hushed = True
        self._next_all = None
        self._moved_on.set()

    # ---- one block -----------------------------------------------------------------------------

    def _start(self, key: _Key) -> None:
        if key in self._waiting and key not in self._running:
            self._running[key] = None
            self._spawn(self._run(key))

    async def _run(self, key: _Key) -> None:
        try:
            while evaluation := self._waiting.pop(key, None):
                self._running[key] = evaluation
                self._moved_on.set()
                with guarded(asked=True):
                    outcome = await self._evaluate(evaluation.block)
                    if self._take(evaluation, outcome, later=(self._all, self._next_all)):
                        self._finished(evaluation, outcome)
        finally:
            del self._running[key]
            self._moved_on.set()

    async def _finish_hush(self, evaluation: Evaluation, answer: Awaitable[Outcome]) -> None:
        with guarded(asked=True):
            outcome = await answer
            if self._take(evaluation, outcome, later=()):
                self._finished(evaluation, outcome)

    def _take(self, evaluation: Evaluation, outcome: Outcome, later: tuple[_All | None, ...]) -> bool:
        """Mark the block as rejected or not. False if the outcome doesn't matter: a newer one will come."""
        key = _key(evaluation.block)
        if not outcome.unanswered and (key in self._waiting or any(x and key in x.left for x in later)):
            return False
        if evaluation.index is not None:
            if outcome.ok:
                self.rejected.pop(evaluation.index, None)
            elif not outcome.unanswered:
                self.rejected[evaluation.index] = outcome.span
        return True

    # ---- the whole text ------------------------------------------------------------------------

    async def _run_all(self) -> None:
        try:
            while this := self._all:
                with guarded(asked=True):
                    await self._run_this(this)
                this.left.clear()  # if it failed, a part of it may still go on: it must not send anything
                while this.sent:
                    self._release(this.sent.pop())
                self._all, self._next_all = self._next_all, None
        except asyncio.CancelledError:  # the program ends: nothing more is to be started
            self._waiting.clear()
            raise

    async def _run_this(self, this: _All) -> None:
        while not this.hushed and self._must_wait(this):
            self._moved_on.clear()
            await self._moved_on.wait()
        if this.hushed:
            return
        blocks = [e.block for e in this.evaluations.values()]
        await self._evaluate_all(blocks, partial(self._may_send, this), partial(self._report, this))
        results = sorted(this.results, key=lambda result: result[0].block.start)
        # If the next one tells it all again, or the hush has had the last word: only what went wrong.
        if not (this.hushed or self._next_all) or any(not outcome.ok for _, outcome in results):
            self._all_finished(results)

    def _show_progress(self, this: _All) -> None:
        with guarded():
            self._progress([e.block for e in this.sent] if not this.hushed else [])

    def _must_wait(self, this: _All) -> bool:
        under_way = [*self._running.values(), *self._waiting.values()]
        return None in under_way or any(e in under_way for e in this.older)

    def _may_send(self, this: _All, block: Block) -> bool:
        evaluation = this.evaluations[id(block)]
        key = _key(block)
        if key not in this.left:
            if evaluation in this.sent:  # it was to be sent once more
                this.sent.remove(evaluation)
                self._release(evaluation)
            return False
        if evaluation not in this.sent:
            this.sent.append(evaluation)
            self._running[key] = evaluation
            self._show_progress(this)
        return True

    def _report(self, this: _All, block: Block, outcome: Outcome) -> None:
        evaluation = this.evaluations[id(block)]
        was_sent = evaluation in this.sent
        if not was_sent and _key(block) not in this.left:
            return  # it is no longer ours to tell
        if self._take(evaluation, outcome, later=(self._next_all,)):
            this.results.append((evaluation, outcome))
            with guarded():
                self._answered(evaluation, outcome)
        if was_sent:
            this.sent.remove(evaluation)
            self._release(evaluation)
            if this.sent and not this.hushed:
                self._show_progress(this)

    def _release(self, evaluation: Evaluation) -> None:
        """Its slot is free for the next one."""
        key = _key(evaluation.block)
        if self._running.get(key) is evaluation:
            del self._running[key]
            self._start(key)
