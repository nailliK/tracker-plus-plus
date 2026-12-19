# SPDX-License-Identifier: GPL-3.0-or-later
"""When a warning from the device gets onto the message line."""

import pytest

from tracker_live.notices import Notices
from tracker_live.protocol import Message


class Line:
    """The message line, and whether the error on it still has its mark."""

    def __init__(self):
        self.shown: list[str] = []
        self.error = False
        self.notices = Notices(self.shown.append, lambda: self.error)

    def event(self, name, **fields):
        self.notices.on_event(Message("event", None, name, {k: str(v) for k, v in fields.items()}))

    def warn(self, msg, slot=1, code="name"):
        self.event("warn", code=code, msg=msg, **({} if slot is None else {"slot": slot}))

    def slot(self, state, next=0, slot=1):
        self.event("slot", slot=slot, state=state, hash="00000001", next=f"{next:08x}", muted=0)

    def other_message(self, error):
        self.notices.superseded()
        self.error = error


@pytest.fixture
def line():
    return Line()


def test_warnings_that_repeat_are_shown_once_each(line):
    for _ in range(5):
        line.warn("a", slot=1)
        line.warn("b", slot=2)
    assert line.shown == ["a", "b"]
    line.warn("a", slot=2)
    line.warn("a", slot=1, code="ignored")
    assert line.shown == ["a", "b", "a", "a"]  # code and slot count too


def test_shown_again_once_the_newly_evaluated_version_plays(line):
    line.warn("a")
    line.warn("b", slot=2)
    line.slot("playing", next=2)
    line.warn("a")  # still from the old version, which may be the one with the mistake
    assert line.shown == ["a", "b"]
    line.slot("playing")
    line.warn("a")
    line.warn("a")
    line.warn("b", slot=2)
    assert line.shown == ["a", "b", "a"]


def test_shown_again_at_once_if_nothing_old_plays(line):
    line.warn("a")
    line.slot("stopped")
    line.warn("a")
    assert line.shown == ["a"]
    line.slot("queued", next=1)
    line.warn("a")
    assert line.shown == ["a", "a"]


def test_a_mute_does_not_bring_it_back(line):
    line.warn("a")
    line.slot("playing")
    line.warn("a")
    assert line.shown == ["a"]


def test_the_slot_of_a_voices_warning_is_a_synth(line):
    line.warn("dropped", slot=4, code="voices")
    line.slot("queued", next=1, slot=4)
    line.event("synth", slot=4, ok=0, err="no")
    line.warn("dropped", slot=4, code="voices")
    assert line.shown == ["dropped"]
    line.event("synth", slot=4, ok=1)
    line.warn("dropped", slot=4, code="voices")
    assert line.shown == ["dropped"] * 2


def test_without_a_slot_any_evaluation_counts(line):
    line.warn("slow", slot=None, code="load")
    line.warn("slow", slot=None, code="load")
    line.slot("queued", next=1, slot=7)
    line.warn("slow", slot=None, code="load")
    assert line.shown == ["slow"] * 2


def test_shown_again_after_a_reconnect(line):
    line.warn("a")
    line.notices.clear()
    line.warn("a")
    assert line.shown == ["a", "a"]


def test_held_back_while_an_error_stands(line):
    line.other_message(error=True)
    line.warn("a")
    line.notices.check()
    assert line.shown == []
    line.error = False
    line.notices.check()
    line.notices.check()
    line.warn("a")
    assert line.shown == ["a"]


def test_two_that_repeat_do_not_bury_an_error(line):
    line.warn("a", slot=1)
    for _ in range(3):
        line.warn("b", slot=2)
        line.warn("a", slot=1)
        line.other_message(error=True)
        line.warn("new", slot=3)
    assert line.shown == ["a", "b"]


def test_dropped_if_something_newer_was_shown_but_it_can_still_come(line):
    line.other_message(error=True)
    line.warn("a")
    line.other_message(error=False)
    line.notices.check()
    assert line.shown == []
    line.warn("a")  # nobody has seen it yet
    assert line.shown == ["a"]


def test_a_held_warning_does_not_outlive_the_connection(line):
    line.other_message(error=True)
    line.warn("a")
    line.notices.clear()
    line.error = False
    line.notices.check()
    assert line.shown == []
