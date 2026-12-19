# SPDX-License-Identifier: GPL-3.0-or-later
"""The app with Textual's pilot, the real link and the real simulator with its note log."""

import asyncio
import os
import signal
import time
from contextlib import asynccontextmanager

import pytest
from textual import events

from tracker_live.document import fnv1a, split_blocks
from tracker_live.link import RequestTimeout
from tracker_live.protocol import Message
from tracker_live.session import Slot
from tracker_live.simproc import SimProcess
from tracker_live.ui.app import TrackerLiveApp, _visible
from tracker_live.ui.code_area import ERROR_STYLE, FLASH_OK_STYLE, CodeArea

LIMIT = 15.0  # seconds; generous, as no test is about speed
KEYS = " ^E Eval  ^A All  ^T Mute  ^K Hush  ^O Save  ^X Exit  ^G Help"
GOOD = 'd1 $ s "bd_01*4"'
BAD = 'd1 $ s "bd_01*4" # fats 3'


async def until(check, seconds=LIMIT):
    """The first true value of check(), which is tried until then."""
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)
    return value


class Desk:
    """The running app, with what a person would see and do."""

    def __init__(self, app, pilot, sim=None, notes_file=None):
        self.app, self.pilot, self.sim, self._notes_file = app, pilot, sim, notes_file
        self.area = app.query_one(CodeArea)
        self.press = pilot.press

    def write(self, text, cursor=None):
        """Replace the text, as a paste would; the cursor goes to the end or to `cursor`."""
        self.area.replace(text, (0, 0), self.area.document.end)
        self.area.move_cursor(self.area.document.end if cursor is None else cursor)

    def row(self, y):
        return "".join(s.text for s in self.area.render_line(y)).rstrip()

    def marker(self, y):
        """The marker at the right edge of a row, as drawn. Needs text without wide gaps."""
        _, gap, marker = self.row(y).strip().rpartition("   ")
        return marker.strip() if gap else ""

    def styled(self, style, y):
        """The text of a row drawn in this style."""
        return "".join(
            s.text for s in self.area.render_line(y) if s.style and s.style.bgcolor == style.bgcolor
        )

    def errors(self, y):
        return self.styled(ERROR_STYLE, y)

    def notes(self, slot):
        """The sounds that slot has played, in order."""
        lines = self._notes_file.read_text().splitlines()
        return [int(line.split()[0]) for line in lines if line.split()[1:2] == [f"d{slot}"]]

    async def says(self, text):
        await until(lambda: self.app.status_text == text)

    async def goes_on(self, slot, more=3):
        """The slot plays more notes from now on."""
        count = len(self.notes(slot))
        await until(lambda: len(self.notes(slot)) >= count + more)

    def hold_replies(self):
        """From now on replies to `eval` wait until the returned event is set."""
        gate, request = asyncio.Event(), self.app.session._request

        async def held(command, *args, **kw):
            try:
                return await request(command, *args, **kw)
            finally:
                if command == "eval":
                    await gate.wait()

        self.app.session._request = held
        return gate

    def hushed_at(self):
        """A list that gets the device's time at each hush: of a `status` sent right behind it."""
        times, request = [], self.app.session._request

        async def followed(command, *args, **kw):
            if command != "hush":
                return await request(command, *args, **kw)
            reply, status = await asyncio.gather(request("hush"), request("status"))
            times.append(int(status.fields["now"]))
            return reply

        self.app.session._request = followed
        return times

    def count_requests(self):
        sent, request = [], self.app.session._request

        async def counted(command, *args, **kw):
            sent.append((command, *args))
            return await request(command, *args, **kw)

        self.app.session._request = counted
        return sent


@pytest.fixture
def desk(built, tmp_path):
    built("tracker-sim")

    @asynccontextmanager
    async def start(*args, path=None, text=None, cursor=None, size=(80, 24), connected=True):
        notes = tmp_path / "notes"
        async with SimProcess("--notes", str(notes), *args) as sim:
            app = TrackerLiveApp(path, lambda: sim.port, tmp_path / "state")
            async with app.run_test(size=size) as pilot:
                d = Desk(app, pilot, sim, notes)
                if connected:
                    await until(lambda: "● tracker-sim" in app.header_text and app.session.library.functions)
                if text is not None:
                    d.write(text, cursor)
                yield d

    return start


@asynccontextmanager
async def alone(tmp_path, path=None, text=None, size=(80, 24)):
    """The app with no Tracker to be found."""
    app = TrackerLiveApp(path, lambda: None, tmp_path / "state")
    async with app.run_test(size=size) as pilot:
        d = Desk(app, pilot)
        if text is not None:
            d.write(text)
        yield d


# ---- evaluating --------------------------------------------------------------------------------


async def test_type_a_block_and_evaluate_it(desk):
    block = 'jumpIn 1 2 $ s "bd_01*4"'  # queued for two cycles at least, whenever the key is pressed
    async with desk() as d:
        await d.press(*block, "ctrl+e")
        assert d.area.text == block
        await d.says("d1 ok")
        await until(lambda: d.marker(0) == "… queued")
        await until(lambda: d.marker(0) == "▶ playing")
        await until(lambda: len(d.notes(1)) >= 4)
        assert "0.5" in d.app.header_text and "cps" in d.app.header_text


async def test_a_mistake_is_shown_and_the_old_version_plays_on(desk):
    async with desk(text=GOOD) as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        await d.press(*" # fats 3")
        await until(lambda: d.marker(0) == "● edited")
        await d.press("ctrl+e")
        await until(lambda: "fats" in d.app.status_text)
        assert d.area.cursor_location == (0, BAD.index("fats"))
        assert d.marker(0) == "error"
        await until(lambda: d.errors(0) == "ats")  # the cursor is on the f; the whole block flashes first
        await d.goes_on(1)
        d.area.replace("gain", (0, BAD.index("fats")), (0, BAD.index("fats") + 4))
        await until(lambda: d.marker(0) == "● edited")
        assert d.errors(0) == ""
        await d.press("ctrl+e")
        await d.says("d1 ok")
        await until(lambda: d.marker(0) == "▶ playing")
        assert d.errors(0) == ""


async def test_an_accepted_block_flashes_and_the_flash_moves_with_it(desk):
    async with desk(text=GOOD) as d:
        area, flashes = d.area, []
        original = area.flash
        area.flash = lambda *args: (flashes.append(args), original(*args), area._flash_timer.pause())
        await d.press("ctrl+e")
        await d.says("d1 ok")
        assert flashes == [(0, len(GOOD), True)] and d.styled(FLASH_OK_STYLE, 0) == GOOD
        area.insert("\n", (0, 0))
        await until(lambda: d.styled(FLASH_OK_STYLE, 1) == GOOD)


async def test_text_changed_in_flight_above_the_block(desk):
    text = 'd2 $ s "sn_01"\n\n' + BAD
    async with desk("--reply-delay", "300", text=text) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e")
        d.area.insert("-- one\n-- two\n", (0, 0))
        d.area.move_cursor((2, 3))
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        assert d.marker(4) == "error"
        await until(lambda: d.errors(4) == "fats")  # once the flash is over
        assert d.area.cursor_location == (2, 3)


@pytest.mark.parametrize("column", [0, len(BAD)])
async def test_the_cursor_goes_to_the_error_if_it_is_still_in_the_block(desk, column):
    async with desk(text="\n" + BAD) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e")
        d.area.insert("\n\n", (0, 0))
        d.area.move_cursor((3, column))
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        assert d.area.cursor_location == (3, BAD.index("fats"))


async def test_the_cursor_stays_when_writing_goes_on_below_the_block(desk):
    async with desk(text=BAD) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e", "enter", "enter")
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        assert d.area.cursor_location == (2, 0)
        await until(lambda: d.errors(0) == "fats")


@pytest.mark.parametrize("typed", ["d2 $ y", "-- note", "  "])
async def test_the_cursor_stays_where_something_was_written_on_the_blank_line(desk, typed):
    async with desk(text=BAD + "\n\n", cursor=(2, 0)) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e", *typed)
        d.area.move_cursor((2, 0))
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        assert d.marker(0) == "error" and d.area.cursor_location == (2, 0)


async def test_a_block_edited_in_flight_gets_the_message_only(desk):
    async with desk(text=BAD) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e", "0")
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        assert d.errors(0) == "" and d.marker(0) == ""
        assert d.area.cursor_location == (0, len(BAD) + 1)


async def test_what_was_there_at_the_key_is_evaluated(desk):
    """Keys that arrive together, as over a slow terminal connection."""
    async with desk(text=GOOD[:-1]) as d:
        for key, character in (('"', '"'), ("ctrl+e", None), ("x", "x")):
            d.app.post_message(events.Key(key, character))
        await until(lambda: d.area.text == GOOD + "x")
        await d.says("d1 ok")


@pytest.mark.parametrize("delay", ["0", "300"])
async def test_mashing_ends_with_the_last_text(desk, delay):
    async with desk("--reply-delay", delay, text='setcps 2\n\nd1 $ s "hh_closed*1"') as d:
        for n in range(1, 11):
            d.area.replace(str(n), (2, 18), (2, len(d.area.document.get_line(2)) - 1))
            await d.press("ctrl+e")
        body = split_blocks(d.area.text)[1].body
        assert body == 'd1 $ s "hh_closed*10"'
        await until(lambda: d.marker(2) == "▶ playing" and d.app.status_text == "d1 ok")
        slot = d.app.session.slots[1]
        assert (slot.hash, slot.next) == (fnv1a(body), 0)
        await d.goes_on(1, 12)
        assert d.marker(2) == "▶ playing"


async def test_on_a_blank_line_the_block_above_counts(desk):
    async with desk(text=GOOD + "\n\n\n", cursor=(2, 0)) as d:
        await d.press("ctrl+e")
        await d.says("d1 ok")


async def test_on_a_blank_line_the_cursor_still_goes_to_the_error(desk):
    async with desk(text=BAD + "\n\n\n", cursor=(2, 0)) as d:
        await d.press("ctrl+e")
        await until(lambda: "fats" in d.app.status_text)
        assert d.area.cursor_location == (0, BAD.index("fats"))


async def test_nothing_to_evaluate(desk):
    async with desk() as d:
        await d.press("ctrl+e")
        assert d.app.status_text == "Nothing to evaluate here"
        await d.press("ctrl+t")
        assert d.app.status_text == "Nothing to mute here"


async def test_errors_of_several_blocks_stay_until_each_is_dealt_with(desk):
    text = BAD + "\n\nd2 $ nope\n\nsynth 4 oops"
    async with desk(text=text) as d:
        for row in (0, 2, 4):
            d.app._show("")
            d.area.move_cursor((row, 0))
            await d.press("ctrl+e")
            await until(lambda: d.app.status_text)
        assert [d.marker(y) for y in (0, 2, 4)] == ["error"] * 3
        await until(lambda: d.errors(0) == "fats" and d.errors(2) == "nope")
        d.area.insert("x", (4, 12))
        await until(lambda: d.marker(4) == "")
        assert d.marker(0) == d.marker(2) == "error"


def test_an_empty_place_is_shown_as_the_character_next_to_it():
    (block,) = split_blocks("\nd1 $ x")
    assert [_visible(block, span) for span in ((5, 6), (3, 3), (6, 6), (2, 2))] == [(6, 7), (4, 5), (6, 7), (2, 3)]


async def test_an_error_while_playing_is_marked_and_the_cursor_stays(desk):
    late = 'd1 $ n "<' + "0 " * 18 + "c'mni7>\" # s \"syn1\""
    async with desk(text="setcps 8") as d:
        await d.press("ctrl+e")
        await d.says("8 cps")
        d.write(late + "\n\n-- here", (2, 3))
        d.area.move_cursor((0, 0))
        await d.press("ctrl+e")
        d.area.move_cursor((2, 3))
        await until(lambda: d.app.status_text.startswith("d1: chord name"))
        await until(lambda: d.marker(0) == "error")
        await until(lambda: d.errors(0) == "c'mni7")
        assert d.area.cursor_location == (2, 3)
        d.area.insert("-- above\n\n", (0, 0))
        await until(lambda: d.errors(2) == "c'mni7")
        d.area.insert(" ", (2, 4))
        await until(lambda: d.errors(2) == "")


async def test_a_warning_shows_until_the_next_outcome(desk):
    async with desk(text='d1 $ s "nosuch"') as d:
        await d.press("ctrl+e")
        await d.says("no instrument or synth named 'nosuch'")
        d.write(GOOD)
        await d.press("ctrl+e")
        await d.says("d1 ok")


async def test_repeating_warnings_leave_an_error_alone(desk):
    """Two patterns with an unknown name each, on the simulator, which repeats both warnings."""
    one, two = (f"no instrument or synth named '{name}'" for name in ("nope", "zilch"))
    text = 'setcps 2\n\nd1 $ s "nope*2"\n\nd2 $ s "zilch*2"\n\n' + BAD.replace("d1", "d3")
    async with desk(text=text, cursor=(0, 0)) as d:
        heard, said = [], []
        on_event, show = d.app.session.on_event, d.app._notices._show

        def listen(message):
            if message.name == "warn":
                heard.append(message.fields["msg"])
            on_event(message)

        def note(message):
            show(message)
            said.append(d.app.status_text)

        async def repeated():
            """Both warnings come four times more: three seconds at least, as each comes once a second at most."""
            heard.clear()
            await until(lambda: heard.count(one) >= 4 and heard.count(two) >= 4)
            await d.pilot.pause()

        d.app.session.on_event, d.app._notices._show = listen, note
        await d.press("ctrl+e")
        for row in (2, 4):
            d.area.move_cursor((row, 0))
            await d.press("ctrl+e")
        await until(lambda: one in d.app.status_text and two in d.app.status_text)
        together = d.app.status_text
        assert together in (f"{one} · {two}", f"{two} · {one}")
        await repeated()
        assert d.app.status_text == together and len(said) <= 2
        said.clear()

        d.area.move_cursor((6, 0))
        await d.press("ctrl+e")
        await until(lambda: "fats" in d.app.status_text)
        error = d.app.status_text
        await repeated()
        assert d.app.status_text == error and d.marker(6) == "error"

        d.area.move_cursor((2, 0))
        await d.press("ctrl+e")  # the same text again
        await d.says(one)
        await repeated()
        assert d.app.status_text == one and said == [one]


async def test_a_warning_held_back_by_an_error_comes_when_it_is_edited_away(desk):
    async with desk(text=BAD + '\n\nd2 $ s "nope"', cursor=(2, 0)) as d:
        warning = "no instrument or synth named 'nope'"
        heard, on_event = [], d.app.session.on_event
        d.app.session.on_event = lambda m: (heard.append(m.fields.get("msg")), on_event(m))
        gate = d.hold_replies()  # so that the error is there before the warning
        await d.press("ctrl+e")
        d.app._notices.on_event, pass_on = (lambda m: None), d.app._notices.on_event
        d.area.move_cursor((0, 0))
        await d.press("ctrl+e")
        gate.set()
        await until(lambda: d.marker(0) == "error" and "fats" in d.app.status_text)
        d.app._notices.on_event = pass_on
        heard.clear()
        await until(lambda: warning in heard)
        await d.pilot.pause()
        assert "fats" in d.app.status_text
        d.area.insert("0", (0, len(BAD)))
        await d.says(warning)


async def test_an_error_while_playing_holds_warnings_back_too(desk):
    late = 'd1 $ n "<' + "0 " * 18 + "c'mni7>\" # s \"syn1\""
    async with desk(text="setcps 8\n\n" + late, cursor=(0, 0)) as d:
        await d.press("ctrl+e")
        d.area.move_cursor((2, 0))
        await d.press("ctrl+e")
        await until(lambda: d.marker(2) == "error")
        warn = Message("event", None, "warn", {"code": "load", "msg": "too much at once"})
        d.app._on_event(warn)
        await d.pilot.pause()
        assert d.app.status_text.startswith("d1: chord name")
        await d.press("ctrl+k")  # clears the error
        await d.says("hush ok")
        await until(lambda: d.marker(2) == "")
        assert d.app.status_text == "hush ok"  # newer than the warning
        d.app._on_event(warn)
        await d.says("too much at once")


def warning(slot, text):
    return Message("event", None, "warn", {"code": "name", "slot": str(slot), "msg": text})


async def test_warnings_that_come_together_share_the_line(tmp_path):
    async with alone(tmp_path) as d:
        d.app._on_event(warning(1, "no nope"))
        d.app._on_event(warning(2, "no zilch"))
        await d.pilot.pause()
        assert d.app.status_text == "no nope · no zilch"
        d.app._on_event(warning(3, "x" * 100))
        await d.pilot.pause()
        assert d.app.status_text == "no nope · no zilch · " + "x" * 56 + "…"  # 78 columns
        line = "".join(s.text for s in d.app.screen._compositor.render_strips(d.app.size)[22])
        assert line.strip() == d.app.status_text


async def test_the_work_per_key_grows_no_faster_than_the_text(tmp_path):
    async with alone(tmp_path) as d:

        def fastest(count):
            """Seconds to take in one change, with 8 slots playing."""
            bodies = [f'd{i % 8 + 1} $ s "bd*{i}"' for i in range(count)]
            d.write("\n\n".join(bodies))
            for n in range(1, 9):
                d.app.session.slots[n] = Slot("playing", fnv1a(bodies[n - 1]), 0, False, "")
            times = []
            for _ in range(15):
                d.area.insert("x", (count, 0))
                start = time.perf_counter()
                d.app.text_changed()
                times.append(time.perf_counter() - start)
            assert len(d.area._markers) == 8
            return min(times)

        few, many = fastest(250), fastest(2000)
        assert many < 24 * few  # 8 times the text; it was 64 times the work


async def test_undoing_past_the_height_of_the_window(tmp_path):
    async with alone(tmp_path) as d:
        await d.press(*"d1 $ x", *["enter"] * 24, *["ctrl+z"] * 30)
        assert d.area.text == "" and d.app.is_running


async def test_a_frozen_device_is_reported_although_newer_text_waits(desk):
    async with desk(text=GOOD) as d:
        request = d.app.session._request
        newest = asyncio.Event()

        async def frozen(command, *args, body=None, **kw):
            if command == "eval" and body == GOOD.encode():
                raise RequestTimeout("no reply")
            if command == "eval":
                await newest.wait()
            return await request(command, *args, body=body, **kw)

        d.app.session._request = frozen
        gate = d.hold_replies()
        await d.press("ctrl+e", "space", "x", "ctrl+e")
        gate.set()
        await until(lambda: "did not answer" in d.app.status_text)
        assert d.marker(0) == ""


# ---- mute and hush -----------------------------------------------------------------------------


async def test_mute_and_unmute(desk):
    async with desk(text=GOOD) as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        await d.press("ctrl+t")
        await until(lambda: d.marker(0) == "muted")
        assert d.app.status_text == "d1 muted"
        await d.press("ctrl+t")
        await until(lambda: d.marker(0) == "▶ playing")
        assert d.app.status_text == "d1 unmuted"
        await d.press("ctrl+t", "ctrl+t", "ctrl+t")
        await until(lambda: d.marker(0) == "muted" and d.app.status_text == "d1 muted")


async def test_hush_stops_every_note_and_clears_the_markers(desk):
    text = 'setcps 2\n\nd1 $ s "bd_01*16"\n\nd2 $ s "sn_01*16"'
    async with desk(text=text) as d:
        await d.press("up", "up", "up", "up", "ctrl+e")
        await d.says("2 cps")
        device_now = d.hushed_at()
        delays = []
        for _ in range(5):
            for row in (2, 4):
                d.area.move_cursor((row, 0))
                await d.press("ctrl+e")
            await until(lambda: d.marker(2) == d.marker(4) == "▶ playing")
            await d.goes_on(1)
            pressed = int((await d.app.link.request("status")).fields["now"])
            await d.press("ctrl+k")
            await d.says("hush ok")
            await until(lambda: d.marker(2) == d.marker(4) == "")
            count = len(d.notes(1)) + len(d.notes(2))
            before = int((await d.app.link.request("status")).fields["now"])
            # more than a cycle of the device's clock
            while int((await d.app.link.request("status")).fields["now"]) < before + 700:
                await asyncio.sleep(0.05)
            assert len(d.notes(1)) + len(d.notes(2)) == count
            last = max(d.notes(1)[-1], d.notes(2)[-1])
            assert last <= device_now[-1]  # every time: nothing after the device had the hush
            delays.append(last - pressed)
        # From the key on, with the time the test itself takes. One may be slow on a busy computer.
        assert sorted(delays)[len(delays) // 2] < 100, delays


async def test_hush_and_mute_do_not_wait_and_hush_drops_what_waits(desk):
    async with desk(text=GOOD) as d:
        gate, sent = d.hold_replies(), d.count_requests()
        await d.press("ctrl+e")
        d.area.insert(" ")
        await d.press("ctrl+e", "ctrl+t")
        await d.says("d1 muted")
        await d.press("ctrl+k")
        await d.says("hush ok")
        gate.set()
        await d.press("ctrl+t")
        await d.says("d1 unmuted")
        assert [s[0] for s in sent] == ["eval", "mute", "hush", "mute"]
        assert d.app.session.slots[1].state == "stopped"


async def test_a_hush_block_drops_what_waits_too(desk):
    async with desk(text=GOOD + "\n\nhush", cursor=(0, 0)) as d:
        gate, sent = d.hold_replies(), d.count_requests()
        await d.press("ctrl+e", "ctrl+e", "down", "down", "ctrl+e")
        await d.says("hush ok")
        gate.set()
        await d.press("ctrl+t")
        assert [s[0] for s in sent] == ["eval", "hush"]


# ---- the connection ----------------------------------------------------------------------------


async def test_without_a_tracker(tmp_path):
    async with alone(tmp_path) as d:
        assert "○ Looking for a Tracker…" in d.app.header_text
        await d.press(*GOOD)
        assert d.area.text == GOOD
        for key in ("ctrl+e", "ctrl+t", "ctrl+k"):
            d.app._show("")
            await d.press(key)
            await d.says("Not connected to a Tracker")
        assert d.marker(0) == "" and d.errors(0) == ""


async def test_another_protocol_version(desk):
    async with desk("--proto", "2", text=GOOD, connected=False) as d:
        await until(lambda: "○ Tracker speaks protocol 2, this editor speaks 1" in d.app.header_text)
        await d.press("ctrl+e")
        await d.says("Not connected to a Tracker")


async def test_losing_the_tracker_and_getting_it_back(desk):
    async with desk(text=GOOD) as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        sent = d.count_requests()
        os.kill(d.sim._process.pid, signal.SIGKILL)
        await until(lambda: "○ Looking for a Tracker…" in d.app.header_text)
        await until(lambda: d.marker(0) == "")
        assert "cps" not in d.app.header_text
        await d.press("space")
        await until(lambda: "● tracker-sim" in d.app.header_text and "cps" in d.app.header_text)
        assert d.area.text == GOOD + " "
        assert d.marker(0) == "" and "eval" not in [s[0] for s in sent]


async def test_the_tracker_plays_on_after_exit(built, tmp_path):
    built("tracker-sim")
    notes = tmp_path / "notes"
    async with SimProcess("--notes", str(notes)) as sim:
        app = TrackerLiveApp(None, lambda: sim.port, tmp_path)
        async with app.run_test() as pilot:
            d = Desk(app, pilot, sim, notes)
            await until(lambda: "●" in app.header_text)
            d.write(GOOD)
            await d.press("ctrl+e")
            await until(lambda: d.notes(1))
            await d.press("ctrl+x", "ctrl+x")
            await until(lambda: not app.is_running)
        await d.goes_on(1)


# ---- the screen, files and keys ----------------------------------------------------------------


@pytest.mark.parametrize("size", [(120, 40), (80, 24), (40, 10)])
async def test_layout(tmp_path, size):
    name = "a-rather-long-name-for-a-set-of-patterns.tidal"
    async with alone(tmp_path, tmp_path / name, size=size) as d:
        await d.pilot.pause()
        lines = [
            "".join(s.text for s in strip) for strip in d.app.screen._compositor.render_strips(d.app.size)
        ]
        assert len(lines) == size[1]
        assert lines[0].startswith(" tracker-live  a-rather" if size[0] == 120 else " a-r") and " * " in lines[0]
        assert lines[0].rstrip().endswith("○ Looking for a Tracker…")
        assert set(lines[1]) == set(lines[-3]) == {"─"}
        assert lines[-1].rstrip() == KEYS[: size[0]].rstrip()


async def test_a_file_is_opened_and_the_star_says_unsaved(tmp_path):
    path = tmp_path / "set1.tidal"
    path.write_bytes(b'd1 $ s "a"\r\n\r\nd2 $ s "\xc3\xa9"\r\n')
    async with alone(tmp_path, path) as d:
        assert d.area.text == 'd1 $ s "a"\n\nd2 $ s "é"\n'
        assert "set1.tidal" in d.app.header_text and "*" not in d.app.header_text
        await d.press("x")
        assert "set1.tidal *" in d.app.header_text
        await d.press("backspace")
        assert "*" not in d.app.header_text


async def test_a_new_file_is_empty_and_unsaved(tmp_path):
    async with alone(tmp_path, tmp_path / "new.tidal") as d:
        assert d.area.text == "" and "new.tidal *" in d.app.header_text
        assert d.app.path == tmp_path / "new.tidal"
        assert not (tmp_path / "new.tidal").exists()
    async with alone(tmp_path) as d:
        assert "untitled.tidal *" in d.app.header_text


async def test_a_file_that_cannot_be_read_is_not_opened(tmp_path):
    (tmp_path / "latin.tidal").write_bytes(b'd1 $ s "\xe9"')
    (tmp_path / "folder").mkdir()
    for name, reason in (("latin.tidal", "UTF-8"), ("folder", "directory")):
        async with alone(tmp_path, tmp_path / name) as d:
            assert name in d.app.status_text and reason in d.app.status_text
            assert d.area.text == "" and d.app.path is None  # so that saving can't overwrite it
            assert "untitled.tidal" in d.app.header_text
    assert (tmp_path / "latin.tidal").read_bytes() == b'd1 $ s "\xe9"'


async def test_keys_that_come_later_say_so(tmp_path):
    async with alone(tmp_path, text="abc") as d:
        for letter in "aorfgp":
            d.app._show("")
            await d.press(f"ctrl+{letter}")
            assert f"^{letter.upper()}" in d.app.status_text and "yet" in d.app.status_text
        assert d.area.text == "abc"


@pytest.mark.parametrize("key", ["ctrl+x", "ctrl+q"])
async def test_exit_at_once_with_nothing_unsaved(tmp_path, key):
    async with alone(tmp_path) as d:
        await d.press(key)
        await until(lambda: not d.app.is_running)
        assert d.app.return_code == 0


async def test_exit_with_unsaved_text_takes_two_presses(tmp_path):
    warning = "Unsaved text: press ^X again to leave without saving"
    async with alone(tmp_path, text="abc\n") as d:
        for other in ("ctrl+u", "left", "ctrl+t", "escape", "x"):
            await d.press("ctrl+x")
            assert d.app.status_text == warning
            await d.press(other)
            assert d.app.is_running and d.app.status_text != warning
        await d.press("ctrl+x", "ctrl+x")
        await until(lambda: not d.app.is_running)


async def test_a_message_in_place_of_the_prompt_cancels_the_exit(desk):
    async with desk(text=BAD) as d:
        gate = d.hold_replies()
        await d.press("ctrl+e", "ctrl+x")
        assert d.app.status_text.startswith("Unsaved text")
        gate.set()
        await until(lambda: "fats" in d.app.status_text)
        await d.press("left")
        assert "fats" in d.app.status_text
        await d.press("ctrl+x")
        assert d.app.is_running and d.app.status_text.startswith("Unsaved text")
        await d.press("ctrl+x")
        await until(lambda: not d.app.is_running)


async def test_emptying_a_saved_file_counts_as_unsaved_text(tmp_path):
    (tmp_path / "a.tidal").write_text("abc")
    async with alone(tmp_path, tmp_path / "a.tidal", text="") as d:
        await d.press("ctrl+x")
        assert d.app.status_text.startswith("Unsaved text")


async def test_the_keyboard_stays_with_the_text(tmp_path):
    async with alone(tmp_path) as d:
        await d.pilot.click(offset=(3, 0))
        await d.press("a", "tab", "escape", "ctrl+c", "b")
        assert d.area.text.replace(" ", "") == "ab"
        assert not d.app._notifications
