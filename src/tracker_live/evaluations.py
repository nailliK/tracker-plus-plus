# SPDX-License-Identifier: GPL-3.0-or-later
"""Which evaluations are on their way, which blocks were rejected, and where those blocks are now.

The text goes on changing while the Tracker answers, so blocks are found again after every change.
No I/O and no screen; runs on the event loop.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from weakref import WeakSet

from tracker_live.document import Block, split_blocks
from tracker_live.session import Outcome

_SYNTH_SLOT = re.compile(r"synth\s+([0-9]+)", re.ASCII)

type _Key = tuple[str, int | None]


@dataclass(eq=False)
class Evaluation:
    block: Block  # as it was when evaluated
    index: int | None  # where it is in `Evaluations.blocks` now; None once it was edited or removed
    cursor: object  # where the cursor was then, in the caller's terms


def _key(block: Block) -> _Key:
    """What can be evaluated once at a time: a pattern slot, a synth slot, or any other kind of block."""
    if block.kind == "synth":
        # Also from a line with a mistake: its error must not be overwritten by an earlier load.
        m = _SYNTH_SLOT.match(block.body)
        return "synth", int(m[1]) if m else None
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
    """

    def __init__(
        self,
        evaluate: Callable[[Block], Awaitable[Outcome]],
        finished: Callable[[Evaluation, Outcome], None],
        spawn: Callable[[Coroutine[None, None, None]], object],
    ) -> None:
        self.text = ""
        self.blocks: list[Block] = []
        # The blocks whose last evaluation failed, by index, with the place of the mistake in the body.
        self.rejected: dict[int, tuple[int, int] | None] = {}
        self._evaluate = evaluate
        self._finished = finished
        self._spawn = spawn
        self._running: set[_Key] = set()
        self._waiting: dict[_Key, Evaluation] = {}
        self._followed: WeakSet[Evaluation] = WeakSet()  # as long as somebody has them

    def set_text(self, text: str) -> None:
        """Find the blocks again after a change. An edited block loses its mark."""
        if text == self.text:
            return
        old, self.text, self.blocks = self.blocks, text, split_blocks(text)
        moved = _follow(old, self.blocks)
        self.rejected = {moved[i]: span for i, span in self.rejected.items() if i in moved}
        new = set(range(len(self.blocks))) - set(moved.values())
        for evaluation in self._followed:
            if evaluation.index is not None:
                evaluation.index = moved.get(evaluation.index)
            if evaluation.index is None:  # perhaps it was cut, and is now pasted; or the edit was undone
                body = evaluation.block.body
                evaluation.index = next((i for i in sorted(new) if self.blocks[i].body == body), None)

    def submit(self, index: int, cursor: object = None) -> None:
        """Evaluate a block now, or as soon as the one before it in the same slot is answered."""
        evaluation = Evaluation(self.blocks[index], index, cursor)
        self._followed.add(evaluation)
        key = _key(evaluation.block)
        self._waiting[key] = evaluation
        if key not in self._running:
            self._running.add(key)
            self._spawn(self._run(key))

    def drop_waiting_patterns(self) -> None:
        """For a hush: what was evaluated before it must not start to play after it."""
        self._waiting = {key: e for key, e in self._waiting.items() if key[0] != "pattern"}

    async def _run(self, key: _Key) -> None:
        try:
            while evaluation := self._waiting.pop(key, None):
                outcome = await self._evaluate(evaluation.block)
                if key in self._waiting and not outcome.unanswered:
                    continue
                if evaluation.index is not None:
                    if outcome.ok:
                        self.rejected.pop(evaluation.index, None)
                    elif not outcome.unanswered:
                        self.rejected[evaluation.index] = outcome.span
                self._finished(evaluation, outcome)
        finally:
            self._running.discard(key)
