# SPDX-License-Identifier: GPL-3.0-or-later
"""How long a fault's message stays, and what may take its place. Time is the test's."""

import pytest

from tracker_live.message_line import Line, MessageLine

FAULT = "Something went wrong"


class Bench:
    def __init__(self):
        self.drawn, self.timers, self.time, self.asking, self.read = [], [], 0.0, False, 0
        self.line = MessageLine(
            lambda line: self.drawn.append(line.text),
            lambda seconds, callback: self.timers.append((self.time + seconds, callback)),
            lambda: self.asking,
            self.was_read,
        )

    def was_read(self):
        self.read += 1

    def wait(self, seconds):
        end = self.time + seconds
        while due := [t for t in self.timers if t[0] <= end]:
            first = min(due, key=lambda t: t[0])
            self.timers.remove(first)
            self.time = first[0]
            first[1]()
        self.time = end


def test_successes_wait_until_a_fault_was_read_and_the_newest_is_shown():
    b = Bench()
    b.line.fault(FAULT)
    b.line.show(Line("Evaluating all…"))
    b.line.show(Line("All: 2 patterns"))
    b.wait(1.9)
    assert b.drawn == [FAULT] and b.line.reading
    b.wait(0.2)
    assert b.drawn == [FAULT, "All: 2 patterns"] and not b.line.reading and b.read == 1
    b.wait(10)
    assert len(b.drawn) == 2


def test_a_fault_stays_after_it_was_read_if_nothing_else_comes():
    b = Bench()
    b.line.show(Line("d1 ok"))
    b.line.fault(FAULT)
    b.wait(10)
    assert b.drawn == ["d1 ok", FAULT]
    b.line.show(Line("d2 ok"))
    assert b.drawn[-1] == "d2 ok"


@pytest.mark.parametrize("error", [True, False])
def test_a_fault_that_was_replaced_too_soon_comes_back_and_then_what_replaced_it(error):
    b = Bench()
    b.line.fault(FAULT)
    b.wait(1)
    b.line.show(Line("d1 is wrong", error=error), answer=not error)
    assert b.drawn == [FAULT, "d1 is wrong"]
    b.wait(1.9)
    assert len(b.drawn) == 2
    b.wait(0.2)
    assert b.drawn[2:] == [FAULT]
    b.wait(2)
    assert b.drawn[3:] == ["d1 is wrong"]
    b.wait(10)
    assert len(b.drawn) == 4


def test_the_same_fault_again_does_not_start_anew_until_it_was_read():
    b = Bench()
    b.line.fault(FAULT)
    b.wait(1.5)
    b.line.fault(FAULT)
    b.line.show(Line("d1 ok"))
    b.wait(0.6)
    assert b.drawn == [FAULT, "d1 ok"]
    b.line.fault(FAULT)
    assert b.drawn[2:] == [FAULT]


def test_a_question_is_not_covered():
    b = Bench()
    b.asking = True
    b.line.fault(FAULT)
    b.wait(5)
    assert b.drawn == []
    b.asking = False
    b.wait(2)
    assert b.drawn == [FAULT]


def test_a_line_that_cannot_be_drawn_does_not_hold_others_back_for_ever():
    b = Bench()
    draw, b.line._draw = b.line._draw, lambda line: 1 / 0
    with pytest.raises(ZeroDivisionError):
        b.line.fault(FAULT)
    b.line._draw = draw
    b.wait(3)
    b.line.show(Line("d1 ok"))
    assert b.drawn == ["d1 ok"]


def test_an_error_that_a_fault_replaced_comes_back():
    b = Bench()
    b.line.show(Line("d1 is wrong", error=True))
    b.line.fault(FAULT)
    b.wait(1.9)
    assert b.drawn == ["d1 is wrong", FAULT]
    b.wait(10)
    assert b.drawn == ["d1 is wrong", FAULT, "d1 is wrong"]


def test_a_second_fault_does_not_lose_the_error_nor_bring_back_the_first():
    b = Bench()
    b.line.show(Line("d1 is wrong", error=True))
    b.line.fault(FAULT)
    b.line.fault("Another")
    b.wait(10)
    assert b.drawn == ["d1 is wrong", FAULT, "Another", "d1 is wrong"]
    b.line.fault(FAULT)
    b.wait(10)
    b.line.show(Line(""))
    b.line.fault(FAULT)
    b.wait(10)  # it was read, and stays
    b.line.fault("Another")
    b.wait(10)
    assert b.drawn[-2:] == [FAULT, "Another"]


def test_what_is_no_longer_true_is_taken_back():
    b = Bench()
    b.line.show(Line("Live is off"))
    b.line.take_back("something else")
    assert b.drawn == ["Live is off"]
    b.line.take_back("Live is off")
    assert b.drawn == ["Live is off", ""]
    b.line.fault(FAULT)
    b.line.show(Line("Live is off"))  # waits until the fault was read
    b.line.take_back("Live is off")
    b.wait(10)
    assert b.drawn == ["Live is off", "", FAULT]
