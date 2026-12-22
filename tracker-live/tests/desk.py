# SPDX-License-Identifier: GPL-3.0-or-later
"""The running app as the tests use it, with the real simulator."""

import asyncio
import os
import signal
import time
from contextlib import asynccontextmanager

from my_settings import SETTINGS

from tracker_live.simproc import SimProcess
from tracker_live.ui.app import TrackerLiveApp
from tracker_live.ui.code_area import ERROR_STYLE, LIT_STYLE, CodeArea
from tracker_live.ui.screens import Bottom


def _text(strip):
    return "".join(s.text for s in strip)


LIMIT = 15.0  # seconds; generous, as no test is about speed


async def until(check, seconds=LIMIT):
    """The first true value of check(), which is tried until then."""
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)
    return value


def loaded(slot, patch):
    """What the message line says of a patch loaded without a count of voices: the synth keeps those it has."""
    voices = SETTINGS.synths[slot - 1][1]
    return f"synth {slot}: {patch}, {voices} voice{'' if voices == 1 else 's'}"


def header(app):
    """The header as it is drawn."""
    return _text(app.screen_stack[0]._compositor.render_strips(app.size)[0]).rstrip()


def message(app):
    """The whole text of the message line, which the screen may cut off."""
    return str(app.screen_stack[0].query_one("#message").content)


def as_in_the_program():
    """Tasks start at once, up to the first thing they wait for. Textual sets this in `run`, but not in `run_test`."""
    asyncio.get_running_loop().set_task_factory(asyncio.eager_task_factory)


class Desk:
    """The running app, with what a person would see and do."""

    def __init__(self, app, pilot, sim=None, notes_file=None):
        self.app, self.pilot, self.sim, self._notes_file = app, pilot, sim, notes_file
        self.area = app.screen_stack[0].query_one(CodeArea)  # a question can be over it
        self.press = pilot.press

    async def kill(self):
        """The simulator dies, as a Tracker that is unplugged; `start` brings another on the same port."""
        process = self.sim._process
        os.kill(process.pid, signal.SIGKILL)
        await process.wait()

    async def start(self):
        await self.sim._start()

    def write(self, text, cursor=None):
        """Replace the text, as a paste would; the cursor goes to the end or to `cursor`."""
        self.area.replace(text, (0, 0), self.area.document.end)
        self.area.move_cursor(self.area.document.end if cursor is None else cursor)

    def screen(self):
        """The lines of the whole screen, as drawn."""
        rows = self.app.screen._compositor.render_strips(self.app.size)
        if isinstance(self.app.screen, Bottom):
            return [self._under(y) if y != self.app.size.height - 2 else _text(r) for y, r in enumerate(rows)]
        return [_text(r) for r in rows]

    def _under(self, y):
        return _text(self.app.screen_stack[0]._compositor.render_strips(self.app.size)[y])

    @property
    def header(self):
        return header(self.app)

    @property
    def message(self):
        return message(self.app)

    @property
    def bottom(self):
        """The line above the keys: a message, a question or a prompt."""
        lines = self.screen()
        return lines[-2].strip() if len(lines) > 1 else ""  # none before a new screen was drawn

    async def asked(self, question):
        """Wait until a question or a prompt is there and takes keys."""
        await until(lambda: len(self.app.screen_stack) > 1 and question in self.bottom)
        await self.pilot.pause()

    def recovery_files(self):
        return list((self.app.state_dir / "recovery").glob("*.json"))

    def row(self, y):
        return "".join(s.text for s in self.area.render_line(y)).rstrip()

    def marker(self, y):
        """The marker at the right edge of a row, as drawn. Needs text without wide gaps."""
        _, gap, marker = self.row(y).strip().rpartition("   ")
        return marker.strip() if gap else ""

    def styled(self, style, y):
        """The text of a row drawn in this style."""
        return "".join(
            s.text for s in self.area.render_line(y) if s.style and s.style + style == s.style
        )

    def lit(self, y):
        return self.styled(LIT_STYLE, y)

    def errors(self, y):
        return self.styled(ERROR_STYLE, y)

    def notes(self, slot):
        """The sounds that slot has played, in order."""
        lines = self._notes_file.read_text().splitlines()
        return [int(line.split()[0]) for line in lines if line.split()[1:2] == [f"d{slot}"]]

    async def now(self):
        """The device's clock."""
        return int((await self.app.link.request("status")).fields["now"])

    def messages(self):
        """A list that gets everything the message line shows from now on."""
        said, show = [], self.app._show

        def note(*args, **kw):
            show(*args, **kw)
            said.append(self.message)

        self.app._show = note
        return said

    def control(self, line):
        """What the user does on the Tracker+."""
        self.sim._process.stdin.write(f"{line}\n".encode())

    async def says(self, text):
        await until(lambda: self.message == text)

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
        """A list that gets every request from now on, but for those for lists, which events cause."""
        sent, request = [], self.app.session._request

        async def counted(command, *args, **kw):
            if command != "list":
                sent.append((command, *args))
            return await request(command, *args, **kw)

        self.app.session._request = counted
        return sent

    def wire(self):
        """A list that gets the command and the body of every request as it is written, but not for lists."""
        written, port = [], self.app.link._connection._port
        write = port.write

        def noted(data):
            line, _, body = data.partition(b"\n")
            if (command := line.split()[1].decode()) != "list":
                written.append((command, body.decode()))
            return write(data)

        port.write = noted
        return written

    async def settled(self):
        """Wait until every evaluation and every request is answered."""
        mine, link = self.app._evaluations, self.app.link

        def busy():
            return mine.all_under_way or (link._connection and link._connection._requests)

        while busy():
            await until(lambda: not busy())
            await self.pilot.pause()


@asynccontextmanager
async def at_the_simulator(
    tmp_path, *args, path=None, text=None, cursor=None, size=(80, 24), connected=True, quick=False
):
    """`quick`: a cycle takes 0.3 s at first (800 bpm), not 2 s, for a test that only waits for the next one."""
    notes = tmp_path / "notes"
    async with SimProcess("--notes", str(notes), *args) as sim:
        if quick:
            sim._process.stdin.write(b"bpm 800\n")
        app = TrackerLiveApp(path, lambda: sim.port, tmp_path / "state")
        async with app.run_test(size=size) as pilot:
            d = Desk(app, pilot, sim, notes)
            if connected:
                await until(lambda: "● tracker-sim" in header(app) and app.session.library.functions)
            if text is not None:
                d.write(text, cursor)
            yield d


@asynccontextmanager
async def alone(tmp_path, path=None, text=None, size=(80, 24)):
    """The app with no Tracker to be found."""
    app = TrackerLiveApp(path, lambda: None, tmp_path / "state")
    async with app.run_test(size=size) as pilot:
        d = Desk(app, pilot)
        if text is not None:
            d.write(text)
        yield d
