# SPDX-License-Identifier: GPL-3.0-or-later
"""When a warning from the device gets onto the message line."""

import pytest

from tracker_live.notices import READING_TIME, Notices
from tracker_live.protocol import Message


class Line:
    """The message line, whether the error on it still has its mark, and a clock."""

    def __init__(self):
        self.text = ""
        self.error = False
        self.width = 80
        self.now = 1000.0
        self.notices = Notices(self.show, lambda: self.error, lambda: self.width, lambda: self.now)

    def show(self, text):
        self.notices.superseded()  # as the app does for every message
        self.text = text

    def event(self, name, **fields):
        self.notices.on_event(Message("event", None, name, {k: str(v) for k, v in fields.items()}))

    def warn(self, msg, slot=1, code="name"):
        self.event("warn", code=code, msg=msg, **({} if slot is None else {"slot": slot}))

    def slot(self, state, next=0, slot=1):
        self.event("slot", slot=slot, state=state, hash="00000001", next=f"{next:08x}", muted=0)

    def other(self, text="other", error=False):
        self.show(text)
        self.error = error

    def read(self):
        """Time passes: what is on the line has been seen."""
        self.now += READING_TIME


@pytest.fixture
def line():
    return Line()


def seen(line, *args, **kw):
    """Show a warning long enough, then something else."""
    line.warn(*args, **kw)
    line.read()
    line.other()


def test_warnings_that_arrive_together_are_shown_together(line):
    for _ in range(3):
        line.warn("a", slot=1)
        line.warn("b", slot=2)
        assert line.text == "a · b" or (_ == 0 and line.text == "a")
    line.read()
    line.other()
    line.warn("a", slot=1)
    line.warn("b", slot=2)
    assert line.text == "other"  # both were seen


def test_one_that_comes_soon_after_is_added_and_a_later_one_replaces(line):
    line.warn("a")
    line.now += READING_TIME / 2
    line.warn("b")
    assert line.text == "a · b"
    line.now += READING_TIME * 0.75  # enough for a, not for b
    line.warn("c")
    assert line.text == "b · c"
    line.read()
    line.warn("d")
    assert line.text == "d"
    line.other()
    for w in "abc":
        line.warn(w)
    assert line.text == "other"


def test_the_same_text_of_several_patterns_is_there_once(line):
    """As of two patterns that use one synth without a patch."""
    no_patch = {"code": "nopatch", "synth": 4, "msg": "empty"}
    line.event("warn", slot=1, **no_patch)
    line.warn("a", slot=1)
    line.event("warn", slot=2, **no_patch)
    assert line.text == "empty · a"
    line.read()
    line.other()
    for slot in (1, 2):
        line.event("warn", slot=slot, **no_patch)
    assert line.text == "other"  # seen for both
    line.slot("stopped", slot=2)
    line.slot("playing", slot=2, next=1)
    line.slot("playing", slot=2)
    line.event("warn", slot=1, **no_patch)
    assert line.text == "other"
    line.event("warn", slot=2, **no_patch)
    assert line.text == "empty"
    line.event("synth", slot=4, ok=1)
    assert line.text == ""


def test_the_same_text_takes_the_room_of_one(line):
    line.width = 12
    line.error = True
    for slot, w in ((1, "aaaa"), (2, "aaaa"), (1, "bbbb"), (1, "cccc")):
        line.warn(w, slot=slot)
    line.error = False
    line.notices.check()
    assert line.text == "aaaa · bbbb…"
    line.read()
    line.other()
    for slot, w in ((1, "aaaa"), (2, "aaaa"), (1, "bbbb"), (1, "cccc")):
        line.warn(w, slot=slot)
    assert line.text == "cccc"


def test_code_slot_and_message_tell_warnings_apart(line):
    seen(line, "a", slot=1)
    line.warn("a", slot=2)
    assert line.text == "a"
    line.read()
    line.other()
    line.warn("a", slot=1, code="ignored")
    assert line.text == "a"


def test_one_that_was_replaced_at_once_has_not_been_seen(line):
    line.warn("a")
    line.other()
    line.warn("a")
    assert line.text == "a"
    line.read()
    line.other()
    line.warn("a")
    assert line.text == "other"


def test_too_many_are_cut_and_those_without_room_come_later(line):
    line.width = 12
    line.error = True
    for w in ("aaaa", "bbbb", "cccc"):
        line.warn(w)
    line.error = False
    line.notices.check()
    assert line.text == "aaaa · bbbb…"
    line.warn("cccc")  # no room yet
    assert line.text == "aaaa · bbbb…"
    line.read()
    line.warn("aaaa")
    line.warn("cccc")
    assert line.text == "cccc"


def test_one_that_is_too_long_is_cut_and_counts(line):
    line.width = 10
    line.warn("a long warning")
    assert line.text == "a long wa…"
    line.read()
    line.other()
    line.warn("a long warning")
    assert line.text == "other"


def test_shown_again_once_the_newly_evaluated_version_plays(line):
    seen(line, "a")
    seen(line, "b", slot=2)
    line.slot("playing", next=2)
    line.warn("a")  # still from the old version, which may be the one with the mistake
    assert line.text == "other"
    line.slot("playing")
    line.warn("b", slot=2)
    line.warn("a")
    assert line.text == "a"


def test_the_old_version_does_not_repeat_a_warning_that_was_up_only_briefly(line):
    line.warn("a")
    line.other("d1 ok")
    line.slot("playing", next=2)
    line.warn("a")
    assert line.text == "d1 ok"
    line.warn("new")  # can only be from the new version
    assert line.text == "new"


def test_shown_again_at_once_if_nothing_old_plays(line):
    seen(line, "a")
    line.slot("stopped")
    line.warn("a")
    assert line.text == "other"
    line.slot("queued", next=1)
    line.warn("a")
    assert line.text == "a"


def test_a_mute_does_not_bring_it_back(line):
    seen(line, "a")
    line.slot("playing")
    line.warn("a")
    assert line.text == "other"


def test_the_slot_of_a_voices_warning_is_a_synth(line):
    seen(line, "dropped", slot=4, code="voices")
    line.slot("queued", next=1, slot=4)
    line.event("synth", slot=4, ok=0, err="no")
    line.warn("dropped", slot=4, code="voices")
    assert line.text == "other"
    line.event("synth", slot=4, ok=1)
    line.warn("dropped", slot=4, code="voices")
    assert line.text == "dropped"


def no_patch(line, slot=1, synth=4):
    line.event("warn", code="nopatch", msg=f"synth {synth} has no patch loaded", slot=slot, synth=synth)


def test_a_missing_patch_is_no_longer_missing_when_it_is_loaded(line):
    no_patch(line)
    line.event("synth", slot=4, ok=0, err="no")
    line.event("synth", slot=3, ok=1)
    assert line.text == "synth 4 has no patch loaded"
    line.event("synth", slot=4, ok=1)
    assert line.text == ""
    no_patch(line)  # gone again, and not seen since
    assert line.text == "synth 4 has no patch loaded"


def test_the_other_warnings_stay_when_a_patch_is_loaded(line):
    line.warn("a", slot=2)
    no_patch(line)
    no_patch(line, synth=5)
    line.event("synth", slot=4, ok=1)
    assert line.text == "a · synth 5 has no patch loaded"


def test_nothing_else_goes_when_a_patch_is_loaded(line):
    no_patch(line)
    line.other("d1 ok")
    line.event("synth", slot=4, ok=1)
    assert line.text == "d1 ok"
    line.other("bad", error=True)
    no_patch(line, synth=5)
    line.event("synth", slot=5, ok=1)
    line.error = False
    line.notices.check()
    assert line.text == "bad"


def test_a_missing_patch_is_shown_again_when_its_pattern_is_evaluated(line):
    no_patch(line)
    line.read()
    line.other()
    no_patch(line)
    assert line.text == "other"
    line.slot("queued", next=1)
    no_patch(line)
    assert line.text == "synth 4 has no patch loaded"


def test_without_a_slot_any_evaluation_counts(line):
    seen(line, "slow", slot=None, code="load")
    line.warn("slow", slot=None, code="load")
    assert line.text == "other"
    line.slot("queued", next=1, slot=7)
    line.warn("slow", slot=None, code="load")
    assert line.text == "slow"


def test_shown_again_after_a_reconnect(line):
    seen(line, "a")
    line.notices.clear()
    line.warn("a")
    assert line.text == "a"


def test_all_that_were_held_back_come_when_the_error_is_gone(line):
    line.other("bad", error=True)
    for _ in range(2):
        line.warn("a")
        line.warn("b", slot=2)
        line.notices.check()
    assert line.text == "bad"
    line.error = False
    line.notices.check()
    assert line.text == "a · b"


def test_two_that_repeat_do_not_bury_an_error(line):
    line.warn("a", slot=1)
    line.warn("b", slot=2)
    line.other("bad", error=True)
    for _ in range(3):
        line.warn("b", slot=2)
        line.warn("a", slot=1)
    assert line.text == "bad"


def test_dropped_if_something_newer_was_shown_but_they_can_still_come(line):
    line.other("bad", error=True)
    line.warn("a")
    line.other("good")
    line.notices.check()
    assert line.text == "good"
    line.warn("a")  # nobody has seen it yet
    assert line.text == "a"


def test_a_held_warning_does_not_outlive_the_connection(line):
    line.other("bad", error=True)
    line.warn("a")
    line.notices.clear()
    line.error = False
    line.notices.check()
    assert line.text == "bad"
