# SPDX-License-Identifier: GPL-3.0-or-later
"""The queue of evaluations, and finding blocks again after the text changed."""

import asyncio

import pytest

from tracker_live.document import last_patterns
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
        self.answered: list[tuple[str, int | None, Outcome]] = []  # of `submit_all`
        self.on_way: list[list[str]] = []
        self.all: list[list[tuple[str, Outcome]]] = []
        self.e = Evaluations(
            self.evaluate,
            lambda ev, outcome: self.finished.append((ev.block.body, ev.index, outcome)),
            lambda coroutine: self.tasks.append(asyncio.create_task(coroutine)),
            evaluate_all=self.evaluate_all,
            answered=lambda ev, outcome: self.answered.append((ev.block.body, ev.index, outcome)),
            progress=lambda blocks: self.on_way.append([b.body for b in blocks]),
            all_finished=lambda results: self.all.append([(ev.block.body, o) for ev, o in results]),
        )
        self.write(*blocks)

    def write(self, *blocks):
        self.e.set_text("\n\n".join(blocks))

    async def evaluate(self, block):
        self.sent.append(block.body)
        future = self.pending[block.body] = asyncio.get_running_loop().create_future()
        return await future

    async def evaluate_all(self, blocks, may_send, report):
        """As `Session.eval_all`: synths, all at once, then patterns. The last block of a slot counts."""

        async def send(b):
            if may_send(b):
                report(b, await self.evaluate(b))

        await asyncio.gather(*(send(b) for b in blocks if b.kind == "synth"))
        for b in last_patterns(blocks):
            await send(b)

    async def press_all(self):
        assert self.e.submit_all()
        await self.turn()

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
    blocks = ["d4 $ 1", "jumpMod 4 2 $ 2", 'synth 4 "a"', "  synth 4 oops", 'synth 5 "a"', "setcps 1", "hush", "what"]
    b = Bench(*blocks)
    for i in range(len(blocks)):
        await b.submit(i)
    assert b.sent == ["d4 $ 1", 'synth 4 "a"', 'synth 5 "a"', "setcps 1", "hush", "what"]


async def test_hush_drops_patterns_that_wait_and_nothing_else():
    b = Bench(A, 'synth 1 "a"')
    for i in (0, 0, 1, 1):
        await b.submit(i)
    b.e.drop_for_hush()
    await b.answer(A)
    await b.answer('synth 1 "a"')
    assert b.sent == [A, 'synth 1 "a"', 'synth 1 "a"']
    assert b.finished[0][0] == A  # it is the last one of its slot after all


async def test_a_hush_block_is_sent_at_once_and_waits_for_no_other():
    b = Bench(A, "hush")
    await b.submit(0)
    await b.answer(A)
    for _ in range(2):  # the second one while the first is on its way
        b.e.submit(0)  # only the first one is sent at once, and before the hush
        b.e.drop_for_hush()
        b.e.submit(1)
        b.e.submit(0)
    assert b.sent == [A, A, "hush", "hush"]
    await b.answer(A)  # its task takes over the one that waits
    assert b.sent == [A, A, "hush", "hush", A]
    await b.answer("hush", BAD)
    assert b.finished[-1] == ("hush", 1, BAD) and b.e.rejected == {1: (0, 2)}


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


@pytest.mark.faults("RuntimeError: bug")
async def test_after_an_exception_the_slot_goes_on_with_what_waits(caplog):
    b = Bench(A)
    await b.submit(0)
    b.write(A + "2")
    await b.submit(0)
    b.pending.pop(A).set_exception(RuntimeError("bug"))
    await b.turn()
    assert b.sent == [A, A + "2"] and "RuntimeError: bug" in caplog.text
    await b.answer(A + "2")
    await b.submit(0)
    assert b.sent == [A, A + "2", A + "2"]


# ---- all of it ---------------------------------------------------------------------------------

OK = Outcome(True, "ok")
SYNTH = 'synth 1 "a"'


async def test_all_waits_for_what_is_on_its_way_and_replaces_what_waits():
    b = Bench(A, B)
    await b.submit(0)
    b.write(A + "2", B)
    await b.submit(0)
    b.write(A + "3", B)
    await b.press_all()
    b.write("typed since")
    assert b.sent == [A]
    await b.answer(A, BAD)
    assert b.sent == [A, A + "3"] and b.finished == []  # the older one is not worth a word any more
    await b.answer(A + "3")
    await b.answer(B)
    assert b.sent == [A, A + "3", B]
    assert b.all == [[(A + "3", OK), (B, OK)]] and b.e._all is None


async def test_all_leaves_a_waiting_block_alone_that_it_does_not_replace():
    b = Bench(C, A)
    await b.submit(0)
    await b.submit(0)
    b.write(A)  # the text has no d3 any more
    await b.press_all()
    await b.answer(C)
    assert b.sent == [C, C]
    await b.answer(C)
    assert b.sent == [C, C, A] and [body for body, _, _ in b.finished] == [C]


async def test_a_newer_block_wins_if_all_has_not_sent_its_slot_yet():
    b = Bench(SYNTH, A, B)
    await b.press_all()
    b.write(SYNTH, A + "2", B)
    await b.submit(1)
    assert b.sent == [SYNTH, A + "2"]  # at once
    await b.answer(A + "2", BAD)
    await b.answer(SYNTH)
    assert b.sent == [SYNTH, A + "2", B]
    await b.answer(B)
    assert b.all == [[(SYNTH, OK), (B, OK)]] and b.e.rejected == {1: (0, 2)}


async def test_a_newer_block_wins_if_all_has_sent_its_slot_already():
    b = Bench(A, B)
    await b.press_all()
    b.write(A + "2", B)
    await b.submit(0)
    assert b.sent == [A]
    await b.answer(A, BAD)
    assert b.sent == [A, A + "2", B] or b.sent == [A, B, A + "2"]
    await b.answer(A + "2")
    await b.answer(B)
    assert b.finished == [(A + "2", 0, OK)] and b.all == [[(B, OK)]] and b.e.rejected == {}


async def test_pressed_again_only_the_newest_text_waits():
    b = Bench(A, B)
    await b.press_all()
    for n in "234":
        b.write(A + n, B)
        await b.press_all()
    assert b.sent == [A]
    await b.answer(A, BAD)
    await b.answer(B)
    assert b.sent == [A, B, A + "4"] and b.all == [] and b.answered == []  # the second one tells it all
    await b.answer(A + "4")
    await b.answer(B)
    assert b.sent == [A, B, A + "4", B] and b.all == [[(A + "4", OK), (B, OK)]]


async def test_a_block_evaluated_after_the_second_press_wins_over_both():
    b = Bench(SYNTH, A)
    await b.press_all()
    await b.press_all()
    b.write(SYNTH, A + "2")
    await b.submit(1)
    await b.answer(A + "2")
    await b.answer(SYNTH)
    await b.answer(SYNTH)
    assert b.sent == [SYNTH, A + "2", SYNTH] and b.e._all is None


async def test_hush_cancels_all_that_is_not_sent():
    b = Bench(SYNTH, A)
    await b.press_all()
    await b.press_all()
    b.e.drop_for_hush()
    await b.answer(SYNTH)
    assert b.sent == [SYNTH] and b.all == [] and b.e._all is None
    assert b.on_way == [[], [SYNTH], [SYNTH]]  # for each press; and nothing is shown over the hush's own message
    await b.submit(1)
    assert b.sent == [SYNTH, A]
    b.e.drop_for_hush()
    await b.press_all()  # waits for that one
    b.e.drop_for_hush()
    await b.answer(A)
    assert b.sent == [SYNTH, A] and b.all == [] and b.e._all is None


async def test_after_a_hush_a_load_that_fails_is_still_told():
    b = Bench(SYNTH, A)
    await b.press_all()
    b.e.drop_for_hush()
    await b.answer(SYNTH, BAD)
    assert b.all == [[(SYNTH, BAD)]] and b.e.rejected == {0: (0, 2)}


async def test_the_marks_of_all_follow_the_text():
    b = Bench(A, B)
    await b.press_all()
    b.write(C, A, B)
    await b.answer(A, BAD)
    b.write(C, A, B + "x")
    await b.answer(B, BAD)
    assert b.answered == [(A, 1, BAD), (B, None, BAD)] and b.e.rejected == {1: (0, 2)}


async def test_a_synth_that_is_right_already_loses_its_mark():
    b = Bench(SYNTH)
    await b.submit(0)
    await b.answer(SYNTH, BAD)

    async def nothing_to_do(blocks, may_send, report):
        report(blocks[0], Outcome(True, "ok", unchanged=True))

    b.e._evaluate_all = nothing_to_do
    await b.press_all()
    assert b.e.rejected == {} and b.sent == [SYNTH]


async def test_what_all_shows_while_it_goes_on():
    two = 'synth 2 "b"'
    b = Bench(SYNTH, two, A)
    await b.press_all()
    assert b.on_way == [[], [SYNTH], [SYNTH, two]]
    await b.answer(SYNTH)
    assert b.on_way[-1] == [two]
    await b.answer(two)
    assert b.on_way[-1] == [A]


async def test_there_must_be_something_to_play():
    assert not Bench().e.submit_all()
    assert not Bench("-- note", "hush").e.submit_all()


@pytest.mark.faults("RuntimeError: bug")
async def test_after_all_of_it_fails_the_next_one_and_single_blocks_go_on(caplog):
    two = 'synth 2 "b"'
    b = Bench(SYNTH, two, A)
    await b.press_all()
    await b.submit(1)  # waits
    await b.press_all()  # replaces it, and waits itself
    b.pending.pop(SYNTH).set_exception(RuntimeError("bug"))
    b.sent.clear()
    await b.turn()
    assert "RuntimeError: bug" in caplog.text and b.sent == [SYNTH, two]
    for body in (SYNTH, two, A):
        await b.answer(body)
    assert b.e._all is None and b.e._running == {}
    assert len(b.all) == 1


@pytest.mark.faults("RuntimeError: bug")
async def test_a_fault_in_what_shows_an_outcome_does_not_stop_the_rest(caplog):
    def boom(*args):
        raise RuntimeError("bug")

    b = Bench(SYNTH, A)
    b.e._answered = b.e._progress = b.e._all_finished = b.e._finished = boom
    await b.press_all()
    await b.answer(SYNTH)
    await b.answer(A)
    assert b.sent == [SYNTH, A] and b.e._all is None and b.e._running == {}
    await b.submit(1)
    await b.answer(A)
    assert b.e._running == {} and "RuntimeError: bug" in caplog.text


async def test_all_shows_at_once_that_it_waits_for_a_cancelled_one():
    b = Bench(SYNTH, A)
    await b.press_all()
    b.e.drop_for_hush()
    b.on_way.clear()
    await b.press_all()
    assert b.on_way == [[]] and b.sent == [SYNTH]


def test_set_text_says_where_the_blocks_went():
    b = Bench(A, B, C)
    assert b.e.set_text("\n\n".join([C, A + "x", B, C])) == {1: 2, 2: 3}


@pytest.mark.faults("ZeroDivisionError")
def test_marks_are_lost_but_not_the_text_if_blocks_cannot_be_followed(monkeypatch):
    b = Bench(A)
    monkeypatch.setattr("tracker_live.evaluations._follow", lambda *a: 1 / 0)
    assert b.e.set_text(B) == {} and [x.body for x in b.e.blocks] == [B]
