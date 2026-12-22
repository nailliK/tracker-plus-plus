# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluations on their way, and finding blocks again after the text changed."""

import asyncio
import logging

import pytest

from tracker_live.evaluations import Evaluations
from tracker_live.session import Outcome

A, B, C = 'd1 $ s "a"', 'd2 $ s "b"', 'd3 $ s "c"'
BAD = Outcome(False, "no", (0, 2))
OK = Outcome(True, "ok")
SYNTH = 'synth 1 "a"'


class Bench:
    """Evaluations whose outcomes the test decides: `answer(body, outcome)`, in any order."""

    def __init__(self, *blocks):
        self.sent: list[str] = []
        self.finished: list[tuple[str, int | None, Outcome]] = []
        self.pending: dict[str, list[asyncio.Future]] = {}
        self.answered: list[tuple[str, int | None, Outcome]] = []  # of `submit_all`
        self.on_way: list[list[str]] = []
        self.all: list[list[tuple[str, Outcome]]] = []
        self.e = Evaluations(
            self.evaluate,
            lambda ev, outcome: self.finished.append((ev.block.body, ev.index, outcome)),
            self.spawn,
            evaluate_of_all=self.evaluate,
            answered=lambda ev, outcome: self.answered.append((ev.block.body, ev.index, outcome)),
            progress=lambda blocks: self.on_way.append([b.body for b in blocks]),
            all_finished=lambda results: self.all.append([(ev.block.body, o) for ev, o in results]),
        )
        self.write(*blocks)

    def spawn(self, coroutine):
        """As the program does: an exception is logged by the guard at the top of every task."""

        async def guarded():
            try:
                await coroutine
            except Exception:
                logging.getLogger("tracker_live").exception("unexpected")

        asyncio.create_task(guarded())

    def write(self, *blocks):
        self.e.set_text("\n\n".join(blocks))

    async def evaluate(self, block):
        self.sent.append(block.body)
        future = asyncio.get_running_loop().create_future()
        self.pending.setdefault(block.body, []).append(future)
        return await future

    async def press_all(self):
        assert self.e.submit_all()
        await self.turn()

    async def submit(self, index):
        self.e.submit(index)
        await self.turn()

    async def answer(self, body, outcome=OK):
        self.pending[body].pop(0).set_result(outcome)
        await self.turn()

    async def turn(self):
        for _ in range(10):
            await asyncio.sleep(0)


async def test_every_press_is_sent_at_once_in_order():
    blocks = [A, "d1 $ 2", SYNTH, SYNTH, "setcps 1", "hush", "what"]
    b = Bench(*blocks)
    for i in range(len(blocks)):
        b.e.submit(i)
    b.e.submit(0)
    assert b.sent == [*blocks, A]
    await b.turn()
    for body in reversed(blocks):
        await b.answer(body, BAD if body == SYNTH else OK)
    await b.answer(A)
    assert [body for body, _, _ in b.finished] == [*reversed(blocks), A]
    assert b.e.rejected == {2: (0, 2), 3: (0, 2)}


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


async def test_an_equal_block_elsewhere_does_not_get_the_mark_of_a_deleted_one():
    b = Bench(A, B, A)
    await b.submit(0)
    await b.answer(A, BAD)
    b.write(B, A)
    assert b.e.rejected == {}


async def test_a_block_edited_in_flight_is_lost():
    b = Bench(A, B)
    await b.submit(0)
    b.write(A + "x", B)
    await b.answer(A, BAD)
    assert b.finished == [(A, None, BAD)] and b.e.rejected == {}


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


@pytest.mark.faults("RuntimeError: bug")
async def test_after_an_exception_the_next_press_goes_on(caplog):
    b = Bench(A)
    await b.submit(0)
    b.pending[A].pop(0).set_exception(RuntimeError("bug"))
    await b.turn()
    assert "RuntimeError: bug" in caplog.text
    await b.submit(0)
    await b.answer(A)
    assert b.sent == [A, A] and b.finished == [(A, 0, OK)]


# ---- all of it ---------------------------------------------------------------------------------


async def test_all_sends_every_block_at_once_in_order():
    blocks = [A, SYNTH, "hush", A, "what"]
    b = Bench(*blocks)
    await b.submit(0)
    await b.press_all()
    await b.submit(1)
    assert b.sent == [A, *blocks, SYNTH]


async def test_all_tells_each_outcome_and_then_all_of_them_in_the_order_of_the_text():
    b = Bench(SYNTH, A, B)
    await b.press_all()
    assert b.on_way == [[SYNTH, A, B]]
    await b.answer(B, BAD)
    assert b.on_way[-1] == [SYNTH, A] and b.answered == [(B, 2, BAD)]
    await b.answer(A)
    await b.answer(SYNTH)
    assert b.all == [[(SYNTH, OK), (A, OK), (B, BAD)]] and b.e.rejected == {2: (0, 2)}
    assert len(b.on_way) == 3


async def test_the_marks_of_all_follow_the_text():
    b = Bench(A, B)
    await b.press_all()
    b.write(C, A, B)
    await b.answer(A, BAD)
    b.write(C, A, B + "x")
    await b.answer(B, BAD)
    assert b.answered == [(A, 1, BAD), (B, None, BAD)] and b.e.rejected == {1: (0, 2)}


async def test_there_must_be_something_to_evaluate():
    assert not Bench().e.submit_all()
    assert Bench("hush").e.submit_all()


def test_set_text_says_where_the_blocks_went():
    b = Bench(A, B, C)
    assert b.e.set_text("\n\n".join([C, A + "x", B, C])) == {1: 2, 2: 3}
