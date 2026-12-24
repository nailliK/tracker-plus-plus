# SPDX-License-Identifier: GPL-3.0-or-later
"""When a warning from the device gets onto the message line."""

import pytest

from tracker_live.notices import Notices
from tracker_live.protocol import Message


class Line:
    """The message line, and whether an error on it keeps warnings off."""

    def __init__(self):
        self.text = ""
        self.error = False
        self.shown = []
        self.notices = Notices(self.show, self.take_back)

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


@pytest.fixture
def line():
    return Line()


def test_each_warning_is_shown_as_it_comes(line):
    for _ in range(2):
        line.warn("a")
        line.warn("b  ", slot=2)  # with its spaces tidied
    assert line.shown == ["a", "b", "a", "b"]


def test_none_replaces_an_error_and_it_comes_when_the_device_repeats_it(line):
    line.text, line.error = "a mistake", True
    line.warn("a")
    assert line.text == "a mistake"
    line.error = False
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


def test_a_missing_patch_is_forgotten_after_a_reconnect(line):
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    line.notices.clear()
    line.text = "other"
    line.event("synth", slot=2, ok=1)
    assert line.text == "other"


def test_loading_a_patch_takes_back_nothing_else(line):
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    line.warn("b", slot=2)
    line.event("synth", slot=2, ok=1)
    assert line.text == "b"


FEW_VOICES = "synth 3 ran out of voices (3), so older notes were cut off"


def test_too_few_voices_is_taken_back_when_the_synths_change(line):
    line.warn(FEW_VOICES, slot=3, code="voices")
    line.event("transport", cps=0.5)
    assert line.text == FEW_VOICES
    line.event("tracks", n=8)  # sent when Polyphony is turned on the Tracker
    assert line.text == ""
    line.warn(FEW_VOICES, slot=3, code="voices")  # still too few: the device repeats it
    assert line.text == FEW_VOICES


def test_too_few_voices_is_taken_back_when_that_synth_is_loaded(line):
    line.warn(FEW_VOICES, slot=3, code="voices")
    line.event("synth", slot=2, ok=1)
    line.event("synth", slot=3, ok=0)
    assert line.text == FEW_VOICES
    line.event("synth", slot=3, ok=1)
    assert line.text == ""


def test_changed_synths_take_back_nothing_else(line):
    line.warn("synth 2 has no patch", code="nopatch", synth=2)
    line.event("tracks", n=8)
    assert line.text == "synth 2 has no patch"
    line.warn(FEW_VOICES, slot=3, code="voices")
    line.text = "other"
    line.event("tracks", n=8)
    assert line.text == "other"
