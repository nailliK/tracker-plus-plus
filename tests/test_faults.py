# SPDX-License-Identifier: GPL-3.0-or-later
"""Exceptions nobody expected: the editor goes on, says so and keeps the traceback."""

import asyncio
import logging
from pathlib import Path

import pytest
from desk import alone, until

from tracker_live.faults import LOGGER, FaultLog, guarded

pytestmark = pytest.mark.faults

TWO = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01*8"'


def boom(*args, **kw):
    raise RuntimeError("injected")


async def boom_later(*args, **kw):
    await asyncio.sleep(0)
    raise RuntimeError("injected")


@pytest.fixture
def faults(tmp_path):
    """A log with the messages it shows."""
    said = []
    log = FaultLog(tmp_path / "new" / "errors.log", said.append)
    logger = logging.getLogger(LOGGER)
    logger.addHandler(log)
    yield log, said
    logger.removeHandler(log)


async def is_told(d):
    path = d.app.state_dir / "errors.log"
    await until(lambda: d.app.status_text == f"Something went wrong; details are in {path}")
    assert "RuntimeError: injected" in path.read_text() and "boom" in path.read_text()


async def still_works(d):
    """The keys, the queue, the lights and the events."""
    assert d.app.is_running
    d.write('d3 $ s "rim*8"')
    await d.press("ctrl+e")
    await d.says("d3 ok")
    await until(lambda: d.lit(0) == "rim")
    await d.press("ctrl+a")
    await d.says("All: 1 pattern")
    assert d.app._evaluations._running == {} and d.app._evaluations._all is None


async def test_in_a_command(desk):
    async with desk(text=TWO) as d:
        toggle, d.app.session.toggle_mute = d.app.session.toggle_mute, boom
        await d.press("ctrl+t")
        await is_told(d)
        d.app._show("")
        await d.press("ctrl+t")
        await is_told(d)  # whoever asks again is told again
        d.app.session.toggle_mute = boom_later  # in its worker
        await d.press("ctrl+t")
        await until(lambda: "boom_later" in (d.app.state_dir / "errors.log").read_text())
        d.app.session.toggle_mute = toggle
        await still_works(d)


@pytest.mark.parametrize("key", ["ctrl+e", "ctrl+a"])
@pytest.mark.parametrize("where", ["request", "session", "screen"])
async def test_in_an_evaluation(desk, key, where):
    async with desk(text=TWO) as d:
        holder, name = {
            "request": (d.app.session, "_request"),
            "session": (d.app.session, "_eval"),
            "screen": (d.area, "flash"),
        }[where]
        right = getattr(holder, name)
        setattr(holder, name, boom)
        await d.press(key)
        path = d.app.state_dir / "errors.log"
        await until(lambda: path.exists() and "injected" in path.read_text())
        await until(lambda: not d.app._evaluations._running and d.app._evaluations._all is None)
        setattr(holder, name, right)
        await still_works(d)


async def test_in_the_lighting_timer(desk):
    async with desk(text=TWO) as d:
        draw, d.app._draw_lit = d.app._draw_lit, boom
        await d.press("ctrl+e")
        await is_told(d)
        said = d.messages()
        await d.goes_on(2, 8)  # dozens of pictures later
        log = (d.app.state_dir / "errors.log").read_text()
        assert log.count("in _next_picture") == 1 and len(said) <= 1
        d.app._draw_lit = draw
        await still_works(d)


async def test_in_an_event_callback(desk):
    async with desk(text=TWO) as d:
        on_event, d.app.session.on_event = d.app.session.on_event, boom
        await d.press("ctrl+e")
        await is_told(d)
        d.app.session.on_event = on_event
        await still_works(d)


async def test_in_the_link_state_callback(desk):
    async with desk(text=TWO, connected=False) as d:
        sync, d.app.session.sync = d.app.session.sync, boom
        d.app._on_link_state("connected", {})
        await is_told(d)
        d.app.session.sync = sync
        await until(lambda: "● tracker-sim" in d.app.header_text)
        await still_works(d)


async def test_while_drawing(tmp_path):
    async with alone(tmp_path, text="abc\n\ndef") as d:
        await d.pilot.pause()
        d.area.set_markers({0: ("one", "not a colour"), 2: ("two", "green")})
        path = d.app.state_dir / "errors.log"
        await until(lambda: path.exists())
        assert d.row(0).strip() == "abc" and d.row(2).strip().endswith("two")
        await d.press("x")
        assert d.app.is_running


async def test_other_errors_of_ours_are_in_the_file_too(tmp_path):
    async with alone(tmp_path) as d:
        logging.getLogger("tracker_live.simproc").error("can't restart")
        logging.getLogger("tracker_live.simproc").error("can't restart")
        assert (d.app.state_dir / "errors.log").read_text().count("can't restart") == 1
        await d.pilot.pause()
        assert d.app.status_text == ""
    logging.getLogger("tracker_live.simproc").error("later")  # this app is gone
    assert "later" not in (d.app.state_dir / "errors.log").read_text()


def test_what_passes_through(faults):
    for error in (asyncio.CancelledError, KeyboardInterrupt, SystemExit):
        with pytest.raises(error), guarded():
            raise error
    assert faults[1] == []


def test_a_file_that_cannot_be_written(faults, tmp_path):
    (tmp_path / "new").write_text("not a folder")
    with guarded():
        boom()
    assert faults[1] == ["Something went wrong; RuntimeError: injected"]


def test_the_home_folder_is_shortened(monkeypatch, faults, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with guarded():
        boom()
    assert faults[1] == ["Something went wrong; details are in ~/new/errors.log"]
