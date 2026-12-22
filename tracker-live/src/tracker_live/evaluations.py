# SPDX-License-Identifier: GPL-3.0-or-later
"""Which evaluations are on their way, which blocks were rejected, and where those blocks are now.

The text goes on changing while the Tracker answers, so blocks are found again after every change.
No I/O and no screen; runs on the event loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from difflib import SequenceMatcher
from weakref import WeakSet

from tracker_live.background import at_once
from tracker_live.document import Block, split_blocks
from tracker_live.session import Outcome


@dataclass(eq=False)
class Evaluation:
    block: Block  # as it was when evaluated
    index: int | None  # where it is in `Evaluations.blocks` now; None once it was edited or removed
    cursor: object  # where the cursor was then, in the caller's terms


def _follow(old: list[Block], new: list[Block]) -> dict[int, int]:
    """Where the unchanged blocks of `old` are in `new`, by index: the runs of equal blocks that difflib matches."""
    matcher = SequenceMatcher(None, [b.body for b in old], [b.body for b in new], autojunk=False)
    return {a + k: b + k for a, b, size in matcher.get_matching_blocks() for k in range(size)}


class Evaluations:
    """As in TidalCycles, every evaluation is sent at once, in the order of the presses; none waits for another.

    `evaluate` does one, and `finished` is told its outcome. `submit_all` evaluates every block of the text as it
    is, in order, with `evaluate_of_all`: `progress` is told which blocks are on their way whenever that changes,
    `answered` each outcome, and `all_finished` all of them, in the order of the text. `spawn` runs a coroutine
    as a task.

    An evaluation is in the link's queue as soon as it starts, so the order on the wire is the order in which
    they start.
    """

    def __init__(
        self,
        evaluate: Callable[[Block], Coroutine[None, None, Outcome]],
        finished: Callable[[Evaluation, Outcome], None],
        spawn: Callable[[Coroutine[None, None, None]], object],
        *,
        evaluate_of_all: Callable[[Block], Coroutine[None, None, Outcome]],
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
        self._evaluate_of_all = evaluate_of_all
        self._answered = answered
        self._progress = progress
        self._all_finished = all_finished
        self._followed: WeakSet[Evaluation] = WeakSet()  # as long as somebody has them
        self.all_under_way = 0  # presses of "evaluate all" whose outcomes have not all come

    def set_text(self, text: str) -> dict[int, int]:
        """Find the blocks again after a change. An edited block loses its mark.

        Returns where the unchanged blocks are now, by index.
        """
        if text == self.text:
            return {i: i for i in range(len(self.blocks))}
        blocks = split_blocks(text)
        moved = _follow(self.blocks, blocks)
        self.text, self.blocks = text, blocks
        self.rejected = {moved[i]: span for i, span in self.rejected.items() if i in moved}
        for evaluation in self._followed:
            if evaluation.index is not None:
                evaluation.index = moved.get(evaluation.index)
        return moved

    def submit(self, index: int, cursor: object = None) -> None:
        """Evaluate a block now."""
        evaluation = Evaluation(self.blocks[index], index, cursor)
        self._followed.add(evaluation)
        self._spawn(self._finish(evaluation, at_once(self._evaluate(evaluation.block))))

    def submit_all(self) -> bool:
        """Evaluate every block of the text as it is now. False if there is none."""
        evaluations = [Evaluation(b, i, None) for i, b in enumerate(self.blocks)]
        if not evaluations:
            return False
        self._followed.update(evaluations)
        answers = {at_once(self._evaluate_of_all(e.block)): e for e in evaluations}
        self.all_under_way += 1
        self._spawn(self._finish_all(answers))
        return True

    async def _finish(self, evaluation: Evaluation, answer: asyncio.Task[Outcome]) -> None:
        outcome = await answer
        self._mark(evaluation, outcome)
        self._finished(evaluation, outcome)

    async def _finish_all(self, answers: dict[asyncio.Task[Outcome], Evaluation]) -> None:
        try:
            on_their_way = dict(answers)
            results: list[tuple[Evaluation, Outcome]] = []
            while on_their_way:
                self._progress([e.block for answer, e in on_their_way.items() if not answer.done()])
                done, _ = await asyncio.wait(on_their_way, return_when=asyncio.FIRST_COMPLETED)
                for answer in [a for a in answers if a in done]:
                    evaluation = on_their_way.pop(answer)
                    outcome = answer.result()
                    self._mark(evaluation, outcome)
                    results.append((evaluation, outcome))
                    self._answered(evaluation, outcome)
            order = list(answers.values())
            self._all_finished(sorted(results, key=lambda result: order.index(result[0])))
        finally:
            self.all_under_way -= 1

    def _mark(self, evaluation: Evaluation, outcome: Outcome) -> None:
        """Mark the block as rejected or not. A missing answer says nothing about it."""
        if evaluation.index is None:
            return
        if outcome.ok:
            self.rejected.pop(evaluation.index, None)
        elif not outcome.unanswered:
            self.rejected[evaluation.index] = outcome.span
