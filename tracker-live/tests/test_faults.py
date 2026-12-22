# SPDX-License-Identifier: GPL-3.0-or-later
"""Exceptions nobody expected: the editor goes on, says so and keeps the traceback."""

import asyncio
import logging
from pathlib import Path

import pytest
from desk import alone, until

from tracker_live.faults import LOGGER, FaultLog, fault

pytestmark = pytest.mark.faults("injected")

TWO = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01*8"'


def boom(*args, **kw):
    raise RuntimeError("injected")


async def boom_later(*args, **kw):
    await asyncio.sleep(0)
    raise RuntimeError("injected")


def injected():
    try:
        boom()
    except RuntimeError as error:
        return error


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
    await until(lambda: d.message == f"Something went wrong; details are in {path}")
    assert "RuntimeError: injected" in path.read_text() and "boom" in path.read_text()


async def still_works(d):
    """The keys, the lights and the events."""
    assert d.app.is_running
    d.write('d3 $ s "rim*8"')
    await d.press("ctrl+e")
    await d.says("d3 ok")
    await until(lambda: d.lit(0) == "rim")


async def test_in_a_key_and_its_worker(desk):
    async with desk(text=TWO, quick=True) as d:
        toggle, d.app.session.toggle_mute = d.app.session.toggle_mute, boom
        await d.press("ctrl+t")
        await is_told(d)
        d.app.show("")
        await d.press("ctrl+t")
        await is_told(d)  # whoever asks again is told again
        d.app.session.toggle_mute = boom_later
        await d.press("ctrl+t")
        await until(lambda: "boom_later" in (d.app.state_dir / "errors.log").read_text())
        d.app.session.toggle_mute = toggle
        await still_works(d)


async def test_in_a_widget_s_handler(tmp_path):
    async with alone(tmp_path, text="ab") as d:
        d.app.text_changed = boom  # the editor calls it for each edit
        await d.press("x")
        await is_told(d)
        await d.press("y")
        assert d.area.text == "abxy"


async def test_in_a_timer_it_is_written_once(desk):
    async with desk(text=TWO) as d:
        draw, d.app._draw_lit = d.app._draw_lit, boom
        await d.press("ctrl+e")
        await is_told(d)
        await d.goes_on(2, 8)  # dozens of pictures later
        assert (d.app.state_dir / "errors.log").read_text().count("in _next_picture") == 1
        d.app._draw_lit = draw
        await still_works(d)


async def test_in_an_event_of_the_tracker(desk):
    async with desk(text=TWO, quick=True) as d:
        on_event, d.app.session.on_event = d.app.session.on_event, boom
        await d.press("ctrl+e")
        await until(lambda: "injected" in (d.app.state_dir / "errors.log").read_text())
        d.app.session.on_event = on_event
        await still_works(d)


async def test_hush_and_exit_work_whatever_else_fails(desk, monkeypatch):
    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
        await d.press("ctrl+e")
        await d.goes_on(1)
        monkeypatch.setattr(d.app, "text_changed", boom)
        monkeypatch.setattr(d.app._evaluations, "drop_for_hush", boom)
        sent = d.count_requests()
        await d.press("x", "ctrl+k")
        await until(lambda: ("hush",) in sent)
        await until(lambda: d.app.session.slots[1].state == "stopped")
        await d.press("ctrl+x")
        await d.asked("Save changes?")
        await d.press("n")
        await until(lambda: not d.app.is_running)


@pytest.mark.faults("not a colour")
async def test_while_drawing(tmp_path):
    async with alone(tmp_path, text="abc\n\ndef") as d:
        await d.pilot.pause()
        d.area.set_markers({0: ("one", "not a colour"), 2: ("two", "green")})
        path = d.app.state_dir / "errors.log"
        await until(lambda: path.exists())
        d.area.set_markers({})
        await d.press("x")
        assert d.app.is_running and d.area.text == "abc\n\ndefx"


@pytest.mark.faults("can't restart", "later")
async def test_other_errors_of_ours_are_in_the_file_too(tmp_path):
    async with alone(tmp_path) as d:
        logging.getLogger("tracker_live.simproc").error("can't restart")
        logging.getLogger("tracker_live.simproc").error("can't restart")
        assert (d.app.state_dir / "errors.log").read_text().count("can't restart") == 1
        await d.pilot.pause()
        assert d.message == ""
    logging.getLogger("tracker_live.simproc").error("later")  # this app is gone
    assert "later" not in (d.app.state_dir / "errors.log").read_text()


def test_an_error_that_cannot_even_be_formatted(faults, monkeypatch):
    monkeypatch.setattr("tracker_live.faults.traceback.extract_tb", boom)
    fault(injected())
    assert len(faults[1]) == 1 and faults[1][0].startswith("Something went wrong")


def test_a_file_that_cannot_be_written(faults, tmp_path):
    (tmp_path / "new").write_text("not a folder")
    fault(injected())
    assert faults[1] == ["Something went wrong; RuntimeError: injected"]


def test_the_home_folder_is_shortened(monkeypatch, faults, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    fault(injected())
    assert faults[1] == ["Something went wrong; details are in ~/new/errors.log"]


def test_the_same_fault_is_told_again_only_if_asked(faults):
    error = injected()
    for asked in (False, False, True):
        fault(error, asked)
    assert len(faults[1]) == 2
