# SPDX-License-Identifier: GPL-3.0-or-later
"""The seven points of "Done means" in the design, in its order. `pytest -s` shows the times that were measured.

What can be seen from outside runs in the real program, in a pseudo-terminal.
"""

import asyncio
import os
import re
import signal
import subprocess
import time
from contextlib import asynccontextmanager
from statistics import median

import pytest
from desk import Desk, header, loaded, until
from test_cli import terminal  # noqa: F401

from tracker_live.ui.app import TrackerLiveApp

# `tracker-live`, whose simulator also writes the note log
WITH_NOTES = """
import os, sys
from tracker_live import cli, simproc
start = simproc.SimProcess.__init__
simproc.SimProcess.__init__ = lambda self, *args: start(self, *args, "--notes", os.environ["HOME"] + "/notes")
sys.exit(cli.main(sys.argv[1:]))
"""

NOTE = re.compile(r"(\d+) d(\d+) (?:sample \d+|synth \d+ track=\d+) (\S+) note=(-?\d+) ")


def logged(file, slot):
    """(device time, name, pitch) of every note of a slot."""
    text = file.read_text() if file.exists() else ""
    found = (NOTE.match(line) for line in text[: text.rfind("\n") + 1].splitlines())
    return [(int(m[1]), m[3], int(m[4])) for m in found if m and int(m[2]) == slot]


def gaps(notes):
    """The times between notes, in ms."""
    return [b[0] - a[0] for a, b in zip(notes, notes[1:])]


def most_of(times):
    """What 90 % of them don't exceed."""
    return sorted(times)[int(len(times) * 0.9)]


# 1. `tracker-live --sim` opens, and a block typed and evaluated with `^E` shows as playing and appears in the
#    note log.
def test_1_a_typed_block_plays(built, terminal, tmp_path):  # noqa: F811
    built("tracker-sim")
    t = terminal("--sim", code=WITH_NOTES)
    t.wait_for("● tracker-sim")
    for key in b'd1 $ s "bd_01*4"\x05':
        t.type(bytes([key]))
    t.wait_for("d1 ok")
    t.wait_for("▶ playing")
    end = time.monotonic() + 15
    while len(notes := logged(tmp_path / "notes", 1)) < 8:
        assert time.monotonic() < end
        t.read()
    assert {name for _, name, _ in notes} == {"bd_01"}
    t.type(b"\x18")
    t.wait_for("Save changes?")
    t.type(b"n")
    assert t.ended() == 0 and t.is_clean()


# 2. A mistake puts the cursor on the error while the previous version plays on.
async def test_2_a_mistake_puts_the_cursor_on_it(desk, tmp_path):
    good = 'setcps 1\n\nd1 $ s "bd_01*8"\n  # gain 1'
    async with desk(text=good) as d:
        await d.press("ctrl+a")
        await d.goes_on(1)
        await d.press("enter", *"  # spede 2", "enter", *"  # room 0.2", "ctrl+e")
        await until(lambda: d.marker(2) == "error")
        assert "spede" in d.message and d.area.cursor_location == (4, 4)
        await d.goes_on(1, 12)
        assert d.app.session.slots[1].state == "playing" and set(gaps(logged(tmp_path / "notes", 1))) <= {124, 125, 126}


# 3. `d1 $ n "c'mni7" # s "syn1"` never silences what `d1` was playing. At once, or when it is that note's turn.
async def test_3_a_mistyped_chord_never_silences(desk, tmp_path):
    async with desk(text='setcps 2\n\nd1 $ n "0*8" # s "syn1"') as d:
        await d.press("ctrl+a")
        await d.goes_on(1)
        d.write('d1 $ n "c\'mni7" # s "syn1"')
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "error")
        assert "mni7" in d.message
        await d.goes_on(1, 16)
        later = "0*8 " * 12 + "c'mni7"
        d.write(f'd1 $ n "<{later}>" # s "syn1"')
        await d.press("ctrl+e")
        await d.says("d1 ok")
        await d.says("d1: no chord is named 'mni7'")
        await until(lambda: " 1! 2·" in d.screen()[-3])
        await d.goes_on(1, 32)
        notes = logged(tmp_path / "notes", 1)
        assert len(notes) > 100 and set(gaps(notes)) <= {62, 63}


# 4. Instruments and patches complete by name, and `synth 2 "..."` works.
async def test_4_names_complete_and_a_synth_loads(desk):
    async with desk(text="") as d:
        await d.press(*'synth 2 "warm', "tab", *'"', "ctrl+e")
        await d.says(loaded(2, "warm_strings"))
        await d.press("enter", "enter", *'d1 $ s "cl', "tab", *'"', "ctrl+e")
        await d.goes_on(1)
        await d.press("enter", "enter", *'d2 $ n "0*4" # s "warm', "tab", *'"', "ctrl+e")
        await d.goes_on(2)
        await d.press("enter", "enter", *'d3 $ n "0*4" # s "syn2"', "ctrl+e")
        await d.goes_on(3)
        assert d.area.text.split("\n\n") == [
            'synth 2 "warm_strings"', 'd1 $ s "clap"', 'd2 $ n "0*4" # s "warm_strings"', 'd3 $ n "0*4" # s "syn2"',
        ]
        log = d._notes_file.read_text()
        assert " sample " in log and len(re.findall(r" d[23] synth 2 track=[23] warm_strings ", log)) >= 6


# 5. Steps light up within 100 ms of the note log. From the line in the log to the bytes for the terminal.
LIT_STEP = re.compile(rb"\x1b\[([\d;]*)m|(bd_01|sn_01)")
LIT = {4, 7, 35}  # underlined, reversed, magenta: a lit step


class LitSteps:
    """The steps of `d1 $ s "bd_01 sn_01"` in the order they light up, from the bytes for the terminal.

    The editor repaints the whole line, and a step it doesn't light has no codes of its own, so this follows the
    terminal's attributes. A step lights up when it is shown lit and wasn't the last time it was shown: one still lit
    in the frame where the next one lights (DUR is rounded up to whole blocks) doesn't count again.
    """

    def __init__(self):
        self.seen = 0
        self.attrs = set()
        self.lit = {"bd_01": False, "sn_01": False}

    def sgr(self, params):
        codes = [int(c) if c else 0 for c in params.split(b";")]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                self.attrs.clear()
            elif c in (38, 48):  # 256 colours or RGB: their numbers aren't codes
                i += 2 if i + 1 < len(codes) and codes[i + 1] == 5 else 4
            elif 30 <= c <= 39 or 90 <= c <= 97:  # one foreground colour
                self.attrs -= set(range(30, 40)) | set(range(90, 98))
                self.attrs.add(c)
            elif c in (22, 23, 24, 25, 27, 28, 29):  # each turns its attribute off
                self.attrs.discard(c - 20)
            elif not 40 <= c <= 49 and not 100 <= c <= 107:
                self.attrs.add(c)
            i += 1

    def feed(self, output):
        """The steps that lit up in what came since the last call."""
        new, found = [], None
        for found in LIT_STEP.finditer(output[self.seen :]):
            if found[1] is not None:
                self.sgr(found[1])
                continue
            name, now = found[2].decode(), LIT <= self.attrs
            if now and not self.lit[name]:
                new.append(name)
            self.lit[name] = now
        if found:
            self.seen += found.end()
        return new


def frame(lit):
    """The code line as the editor repaints it, with the steps in `lit` lit."""
    step = {name: (b"\x1b[0m\x1b[4;7;35;49m" + name.encode() + b"\x1b[0m\x1b[39;49m" if name in lit else name.encode())
            for name in ("bd_01", "sn_01")}
    return b'\x1b[3;1H\x1b[49m \x1b[0m\x1b[39;49md1 $ s "' + step["bd_01"] + b" " + step["sn_01"] + b'"\x1b[0m'


def test_lit_steps_are_counted_once_when_two_are_lit_in_one_frame():
    steps, output = LitSteps(), b""
    order = []
    # DUR is rounded up to whole blocks, so the next step can light while the last one still is
    for lit in ({"bd_01"}, {"bd_01"}, {"bd_01", "sn_01"}, {"sn_01"}, {"sn_01", "bd_01"}, {"bd_01"}, set(), {"sn_01"}):
        output += frame(lit)
        order += steps.feed(output)
    assert order == ["bd_01", "sn_01", "bd_01", "sn_01"]


def test_lit_steps_show_a_wrong_order_and_a_missing_step():
    wrong_order = ([{"sn_01"}, {"bd_01"}], ["sn_01", "bd_01"])
    missing_step = ([{"bd_01"}, set(), {"bd_01"}], ["bd_01", "bd_01"])  # sn_01 never lit between them
    for frames, want in (wrong_order, missing_step):
        steps, output, order = LitSteps(), b"", []
        for lit in frames:
            output += frame(lit)
            order += steps.feed(output)
        assert order == want

@pytest.mark.xdist_group("time")
def test_5_steps_light_up_in_time(built, terminal, tmp_path):  # noqa: F811
    built("tracker-sim")
    file = tmp_path / "set.tidal"
    file.write_text('d1 $ s "bd_01 sn_01"\n')
    t = terminal("--sim", str(file), code=WITH_NOTES)
    t.wait_for("● tracker-sim")
    t.wait_for("16·")  # the slots' status is in: the sync is done
    t.read()
    t.type(b"\x05")
    sounded, lit, steps = [], [], LitSteps()
    steps.seen = len(t.output)
    end = time.monotonic() + 40
    while len(lit) < 24:
        assert time.monotonic() < end, (len(sounded), len(lit), t.output[-1500:])
        t.read(0.001)
        now = time.monotonic()
        for at, name, _ in logged(tmp_path / "notes", 1)[len(sounded):]:
            sounded.append((now, name))
        lit += [(now, name) for name in steps.feed(t.output)]
    assert [name for _, name in lit] == [name for _, name in sounded[: len(lit)]]
    late = [(a - b) * 1000 for (a, _), (b, _) in zip(lit, sounded)]
    print(f"\nnote log to lit: median {median(late):.0f} ms, most {max(late):.0f} ms, of {len(late)}")
    assert median(late) < 100 and most_of(late) < 100, late


# 6. Killing and restarting the simulator loses no text and reconnects.
@asynccontextmanager
async def by_itself(program, link, notes):
    """A simulator that the editor did not start."""
    process = subprocess.Popen(
        [program, "--exit-with-stdin", "--link", link, "--notes", notes], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        await asyncio.to_thread(process.stdout.readline)
        yield process
    finally:
        process.kill()
        process.communicate()


async def test_6_killing_and_restarting_the_simulator(built, tmp_path):
    program, port, path = built("tracker-sim"), tmp_path / "port", tmp_path / "set.tidal"
    path.write_text('synth 2 "acid"\n\nd1 $ s "bd_01*4"\n\nd2 $ n "0*4" # s "syn2"\n')
    app = TrackerLiveApp(path, lambda: str(port) if port.exists() else None, tmp_path / "state")
    async with app.run_test() as pilot:
        async with by_itself(program, port, tmp_path / "before") as first:
            d = Desk(app, pilot, notes_file=tmp_path / "before")
            await until(lambda: "● tracker-sim" in header(app) and app.session.library.functions)
            await d.press("ctrl+a")
            await d.says("All: 2 patterns, 1 synth loaded")
            await d.goes_on(1)
            await d.goes_on(2)
            await d.press("x")
            os.kill(first.pid, signal.SIGKILL)
            killed = time.monotonic()
            await until(lambda: "○ Looking for a Tracker…" in header(app))
            gone = time.monotonic() - killed
        assert "Slots: unknown" in "\n".join(d.screen())
        await d.press("backspace")
        d.area.move_cursor(d.area.document.end)
        await d.press("enter", *'d3 $ s "sn_01*2"')
        text = path.read_text() + '\nd3 $ s "sn_01*2"'
        assert d.area.text == text
        sent = d.count_requests()
        async with by_itself(program, port, tmp_path / "after"):
            started = time.monotonic()
            d._notes_file = tmp_path / "after"
            await until(lambda: "● tracker-sim" in header(app) and " 16·" in d.screen()[-3])
            back = time.monotonic() - started
            assert " 1· 2· 3· 4·" in d.screen()[-3]
            await asyncio.sleep(1.5)  # nothing comes by itself
            assert not [command for command, *_ in sent if command in ("eval", "synth")]
            assert d.area.text == text and not logged(tmp_path / "after", 1)
            assert [d.marker(y) for y in (0, 2, 4, 6)] == [""] * 4
            await d.press("ctrl+a")
            await d.says("All: 3 patterns, 1 synth loaded")
            for slot in (1, 2, 3):
                await d.goes_on(slot)
            await until(lambda: " 1▶ 2▶ 3▶ 4·" in d.screen()[-3])
            await d.press("ctrl+o")
            await d.says("Saved set.tidal")
            assert path.read_text() == text + "\n"
    print(f"\nkilled to shown as gone: {gone * 1000:.0f} ms, started to shown as connected: {back * 1000:.0f} ms")


# 7. On the simulator, the time from `^E` to the reply is under 50 ms. Here even to the answer on the terminal,
#    with all 16 slots playing.
@pytest.mark.xdist_group("time")
def test_7_the_reply_comes_quickly(built, terminal, tmp_path):  # noqa: F811
    built("tracker-sim")
    file = tmp_path / "set.tidal"
    file.write_text("".join(f'd{n} $ n "0 3 [7 10]*2" # s "syn1"\n' for n in range(1, 17)))
    t = terminal("--sim", str(file))
    t.wait_for("● tracker-sim")
    t.type(b"\x01")
    t.wait_for("All: 16 patterns")
    took = []
    for n in [*range(1, 17)] * 4:
        t.type(f"\x1b[<0;60;{n + 2}M\x1b[<0;60;{n + 2}m".encode())  # a click on its line, behind the text
        pause = time.monotonic() + 0.1
        while time.monotonic() < pause:
            t.read(0.001)
        since, start = len(t.output), time.monotonic()
        t.type(b"\x05")
        # The green flash, as a warning that the voices ran out may take the place of the message at once.
        t.wait_for(f"\x1b[7;32;49md{n} $", since, quiet=0.0005)
        took.append((time.monotonic() - start) * 1000)
    print(f"\n^E to the answer on the screen: median {median(took):.0f} ms, most {max(took):.0f} ms, of {len(took)}")
    assert median(took) < 50 and most_of(took) < 50, took
