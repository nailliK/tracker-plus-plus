# SPDX-License-Identifier: GPL-3.0-or-later
"""When a warning from the device gets onto the message line."""

import pytest

from tracker_live.notices import AGAIN, Notices
from tracker_live.protocol import Message


class Line:
    """The message line, and whether an error on it keeps warnings off."""

    def __init__(self):
        self.text = ""
        self.error = False
        self.shown = []
        self.now = 1000.0
        self.notices = Notices(self.show, self.take_back, lambda: self.now)

    def show(self, text):
        if self.error:
            return False
        self.text = text
        self.shown.append(text)
        return True

    def take_back(self, text):
        if self.text == text:
            self.text = ""

    def event(self, name, **fields):
        self.notices.on_event(Message("event", None, name, {k: str(v) for k, v in fields.items()}))

    def warn(self, msg, slot=1, code="name", **fields):
        self.event("warn", code=code, msg=msg, **({} if slot is None else {"slot": slot}), **fields)

    def plays(self, hash, slot=1, next="00000000"):
        self.event("slot", slot=slot, state="playing", hash=hash, next=next, muted=0)


@pytest.fixture
def line():
    return Line()


def test_a_repeat_is_shown_again_after_a_while(line):
    for _ in range(3):
        line.warn("a")
        line.warn("b", slot=2)
        line.now += AGAIN / 2
    assert line.shown == ["a", "b", "a", "b"]


def test_code_slot_and_message_tell_warnings_apart(line):
    line.warn("a")
    line.warn("a", code="other")
    line.warn("a", slot=2)
    line.warn("a  ", slot=2)  # the same once its spaces are tidied
    line.warn("b")
    assert line.shown == ["a"] * 3 + ["b"]


def test_shown_again_when_another_version_plays_in_its_slot(line):
    line.plays("00000001")
    line.warn("a")
    line.warn("b", slot=2)
    line.plays("00000001")  # a mute, or the same version again
    line.warn("a")
    line.plays("00000002")
    line.warn("a")
    line.warn("b", slot=2)
    assert line.shown == ["a", "b", "a"]


def test_shown_again_when_its_slot_gets_a_pattern(line):
    line.plays("00000001")
    line.warn("a")
    line.plays("00000001", next="00000001")  # the same text again, which waits for its moment
    line.warn("a")
    assert line.shown == ["a", "a"]


def test_the_slot_of_a_voices_warning_is_a_synth(line):
    line.warn("too many voices", code="voices")
    line.plays("00000002")
    line.warn("too many voices", code="voices")
    line.event("synth", slot=1, ok=1)
    line.warn("too many voices", code="voices")
    assert line.shown == ["too many voices"] * 2


def test_without_a_slot_any_evaluation_counts(line):
    line.plays("00000001", slot=3)
    line.warn("a", slot=None)
    line.warn("a", slot=None)
    line.plays("00000002", slot=3)
    line.warn("a", slot=None)
    line.event("synth", slot=2, ok=1)
    line.warn("a", slot=None)
    assert line.shown == ["a"] * 3


def test_shown_again_after_a_reconnect(line):
    line.warn("a")
    line.notices.clear()
    line.warn("a")
    assert line.shown == ["a", "a"]


def test_none_replaces_an_error_and_it_comes_when_the_device_repeats_it(line):
    line.text, line.error = "a mistake", True
    line.warn("a")
    assert line.text == "a mistake"
    line.error = False
    line.warn("a")
    line.warn("a")
    assert line.shown == ["a"]


def test_a_missing_patch_is_taken_back_when_it_is_loaded(line):
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    line.event("synth", slot=3, ok=1)
    assert line.text == "synth 2 has no patch"
    line.event("synth", slot=2, ok=0)
    assert line.text == "synth 2 has no patch"
    line.event("synth", slot=2, ok=1)
    assert line.text == ""
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    assert line.text == "synth 2 has no patch"


def test_loading_a_patch_takes_back_nothing_else(line):
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    line.warn("b", slot=2)
    line.event("synth", slot=2, ok=1)
    assert line.text == "b"
