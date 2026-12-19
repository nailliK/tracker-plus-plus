# SPDX-License-Identifier: GPL-3.0-or-later
"""The queue of evaluations, and finding blocks again after the text changed."""

import asyncio

import pytest

from tracker_live.evaluations import Evaluations
from tracker_live.session import Outcome

A, B, C = 'd1 $ s "a"', 'd2 $ s "b"', 'd3 $ s "c"'
BAD = Outcome(False, "no", (0, 2))


class Bench:
    """Evaluations whose outcomes the test decides: `answer(body, outcome)`, in any order."""

    def __init__(self, *blocks):
        self.sent: list[str] = []
        self.finished: list[tuple[str, int | None, Outcome]] = []
        self.pending: dict[str, asyncio.Future] = {}
        self.tasks: list[asyncio.Task] = []
        self.e = Evaluations(
            self.evaluate,
            lambda ev, outcome: self.finished.append((ev.block.body, ev.index, outcome)),
            lambda coroutine: self.tasks.append(asyncio.create_task(coroutine)),
        )
        self.write(*blocks)

    def write(self, *blocks):
        self.e.set_text("\n\n".join(blocks))

    async def evaluate(self, block):
        self.sent.append(block.body)
        future = self.pending[block.body] = asyncio.get_running_loop().create_future()
        return await future

    async def submit(self, index):
        self.e.submit(index)
        await self.turn()

    async def answer(self, body, outcome=Outcome(True, "ok")):
        self.pending.pop(body).set_result(outcome)
        await self.turn()

    async def turn(self):
        for _ in range(10):
            await asyncio.sleep(0)


async def test_one_at_a_time_per_slot_and_only_the_newest_waits():
    b = Bench("d1 $ 1")
    for n in range(1, 6):
        b.write(f"d1 $ {n}")
        await b.submit(0)
    assert b.sent == ["d1 $ 1"]
    await b.answer("d1 $ 1", BAD)
    assert b.sent == ["d1 $ 1", "d1 $ 5"]
    assert b.finished == [] and b.e.rejected == {}  # nothing is said of the one that was replaced
    await b.answer("d1 $ 5")
    assert [body for body, _, _ in b.finished] == ["d1 $ 5"]
    await b.submit(0)  # the slot is free again
    assert b.sent[-1] == "d1 $ 5" and len(b.sent) == 3


async def test_what_counts_as_a_slot():
    blocks = ["d4 $ 1", "jumpMod 4 2 $ 2", 'synth 4 "a"', "synth 4 oops", 'synth 5 "a"', "setcps 1", "hush", "what"]
    b = Bench(*blocks)
    for i in range(len(blocks)):
        await b.submit(i)
    assert b.sent == ["d4 $ 1", 'synth 4 "a"', 'synth 5 "a"', "setcps 1", "hush", "what"]


async def test_hush_drops_patterns_that_wait_and_nothing_else():
    b = Bench(A, 'synth 1 "a"')
    for i in (0, 0, 1, 1):
        await b.submit(i)
    b.e.drop_waiting_patterns()
    await b.answer(A)
    await b.answer('synth 1 "a"')
    assert b.sent == [A, 'synth 1 "a"', 'synth 1 "a"']
    assert b.finished[0][0] == A  # it is the last one of its slot after all


async def test_marks_move_with_their_block_and_go_when_it_is_edited():
    b = Bench(A, B)
    await b.submit(0)
    await b.answer(A, BAD)
    await b.submit(1)
    await b.answer(B, BAD)
    assert b.e.rejected == {0: (0, 2), 1: (0, 2)}
    b.write(C, "-- why", A, B)
    assert b.e.rejected == {1: (0, 2), 2: (0, 2)}
    b.write(C, A + "x", B)
    assert b.e.rejected == {2: (0, 2)}
    await b.submit(2)
    await b.answer(B)
    assert b.e.rejected == {}


async def test_of_two_equal_blocks_the_evaluated_one_is_followed():
    b = Bench(A, A)
    await b.submit(0)
    await b.answer(A, BAD)
    b.write(C, A, A)
    assert b.e.rejected == {1: (0, 2)}
    b.write(C, A + "x", A)
    assert b.e.rejected == {}


@pytest.mark.parametrize("marked", [0, 1])
async def test_of_two_equal_blocks_the_one_that_is_left_has_the_mark(marked):
    """The text doesn't tell which of them was deleted."""
    b = Bench(C, A, A, B)
    await b.submit(1 + marked)
    await b.answer(A, BAD)
    b.write(C, A, B)
    assert b.e.rejected == {1: (0, 2)}
    b.write(C, B)
    assert b.e.rejected == {}


async def test_equal_groups_of_blocks():
    b = Bench(A, B, A, B)
    await b.submit(3)
    await b.answer(B, BAD)
    b.write(A, B)
    assert b.e.rejected == {1: (0, 2)}


async def test_an_equal_block_elsewhere_does_not_get_the_mark_of_a_deleted_one():
    b = Bench(A, B, A)
    await b.submit(0)
    await b.answer(A, BAD)
    b.write(B, A)
    assert b.e.rejected == {}


async def test_a_block_edited_in_flight_is_lost_and_one_that_moved_is_found():
    b = Bench(A, B)
    await b.submit(0)
    b.write(A + "x", B)
    await b.answer(A, BAD)
    assert b.finished.pop() == (A, None, BAD) and b.e.rejected == {}

    b.write(A, B, C)
    await b.submit(0)
    b.write(B, C)  # cut
    b.write(B, C, A)  # pasted
    await b.answer(A, BAD)
    assert b.finished.pop() == (A, 2, BAD) and b.e.rejected == {2: (0, 2)}


async def test_an_equal_block_does_not_stand_in_for_an_edited_one():
    b = Bench(A, A)
    await b.submit(0)
    b.write(A + "x", A)
    await b.answer(A, BAD)
    assert b.finished == [(A, None, BAD)] and b.e.rejected == {}


async def test_no_answer_is_reported_even_if_a_newer_text_waits():
    b = Bench(A)
    await b.submit(0)
    b.write("d1 $ new")
    await b.submit(0)
    gone = Outcome(False, "gone", unanswered=True)
    await b.answer(A, gone)
    assert b.finished == [(A, None, gone)] and b.e.rejected == {}
    assert b.sent == [A, "d1 $ new"]


async def test_no_answer_says_nothing_about_the_block():
    b = Bench(A)
    await b.submit(0)
    await b.answer(A, Outcome(False, "gone", unanswered=True))
    assert b.e.rejected == {}
    await b.submit(0)
    await b.answer(A, BAD)
    await b.submit(0)
    await b.answer(A, Outcome(False, "gone", unanswered=True))
    assert b.e.rejected == {0: (0, 2)}  # still the last thing known of it


async def test_a_slot_is_free_again_after_an_exception():
    b = Bench(A)
    await b.submit(0)
    b.pending.pop(A).set_exception(RuntimeError("bug"))
    await b.turn()
    with pytest.raises(RuntimeError):
        await b.tasks[0]
    await b.submit(0)
    assert b.sent == [A, A]
