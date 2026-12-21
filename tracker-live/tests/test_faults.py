# SPDX-License-Identifier: GPL-3.0-or-later
"""Exceptions nobody expected: the editor goes on, says so and keeps the traceback."""

import asyncio
import json
import logging
from pathlib import Path

import pytest
from desk import alone, at_the_simulator, until
from textual.document._edit import Edit
from textual.document._wrapped_document import WrappedDocument
from textual.widgets import TextArea

from tracker_live import recovery
from tracker_live.faults import LOGGER, FaultLog, guarded
from tracker_live.session import Session
from tracker_live.ui.app import TrackerLiveApp
from tracker_live.ui.code_area import LineDocument

pytestmark = pytest.mark.faults("injected")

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
    async with desk(text=TWO, quick=True) as d:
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
    async with desk(text=TWO, quick=True) as d:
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
    async with desk(text=TWO, quick=True) as d:
        on_event, d.app.session.on_event = d.app.session.on_event, boom
        await d.press("ctrl+e")
        await is_told(d)
        d.app.session.on_event = on_event
        await still_works(d)


async def test_in_the_link_state_callback(desk):
    async with desk(text=TWO, connected=False, quick=True) as d:
        sync, d.app.session.sync = d.app.session.sync, boom
        d.app._on_link_state("connected", {})
        await is_told(d)
        d.app.session.sync = sync
        await until(lambda: "● tracker-sim" in d.app.header_text)
        await still_works(d)


TEXT_FAULTS = ["split_blocks", "_show", "superseded", "check", "Evaluations", "MessageLine", "text_changed"]


@pytest.mark.parametrize("what", TEXT_FAULTS)
async def test_hush_and_exit_work_whatever_else_fails(desk, monkeypatch, what):
    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
        await d.press("ctrl+e")
        await d.goes_on(1)
        if what == "split_blocks":
            monkeypatch.setattr("tracker_live.evaluations.split_blocks", boom)
        elif what in ("superseded", "check"):
            monkeypatch.setattr(d.app._notices, what, boom)
        elif what == "Evaluations":
            for name in ("set_text", "submit", "submit_all", "drop_for_hush"):
                monkeypatch.setattr(d.app._evaluations, name, boom)
        elif what == "MessageLine":
            monkeypatch.setattr(d.app._line, "show", boom)
            monkeypatch.setattr(d.app._line, "fault", boom)
        else:
            monkeypatch.setattr(d.app, what, boom)
        sent = d.count_requests()
        await d.press("x", "ctrl+k")
        await until(lambda: ("hush",) in sent)
        await until(lambda: d.app.session.slots[1].state == "stopped")
        await d.press("ctrl+x")
        await d.asked("Save changes?")
        await d.press("n")
        await until(lambda: not d.app.is_running)
        assert (d.app.state_dir / "errors.log").exists()


async def test_nothing_is_evaluated_if_the_text_could_not_be_taken_in(desk, monkeypatch):
    """It would be an older text, or another block."""
    async with desk(text=TWO) as d:
        await d.pilot.pause()
        monkeypatch.setattr("tracker_live.evaluations.split_blocks", boom)
        sent = d.count_requests()
        await d.press("x", "ctrl+e", "ctrl+a", "ctrl+t")
        await is_told(d)
        assert sent == []


@pytest.mark.parametrize("what", ["_refresh_header", "_ask_for_lit", "sync"])
async def test_a_fault_at_the_start_does_not_keep_the_tracker_away(built, tmp_path, monkeypatch, what):
    built("tracker-sim")
    holder = Session if what == "sync" else TrackerLiveApp
    right, calls = getattr(holder, what), []

    def once(self, *args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("injected")
        return right(self, *args)

    monkeypatch.setattr(holder, what, once)
    async with at_the_simulator(tmp_path, connected=False, quick=True) as d:
        await until(lambda: "● tracker-sim" in d.app.header_text)
        d.write('d1 $ s "bd_01*8"')
        await d.press("ctrl+e")
        await until(lambda: d.notes(1))
        if what != "_ask_for_lit":
            await until(lambda: d.lit(0) == "bd_01")
        if what != "sync":
            await until(lambda: d.app.session.library.functions)


async def test_the_message_is_there_to_be_read(desk):
    async with desk(text=TWO) as d:
        d.area.flash = boom
        drawn, draw = [], d.app._draw_line
        d.app._line._draw = lambda line: (drawn.append(line.text), draw(line))
        waits, later = [], d.app._line._later
        d.app._line._later = lambda seconds, callback: (waits.append(drawn[-1:]), later(seconds, callback))
        await d.press("ctrl+a")
        await is_told(d)
        fault = d.app.status_text
        await d.says("All: 2 patterns")
        # the success came while the fault was there, and is shown only behind it, when the time to read it is up
        assert drawn[drawn.index(fault) :] == [fault, "All: 2 patterns"] and len(waits) == 1


async def test_undo_and_redo(desk):
    async with desk(text=TWO) as d:
        right, d.area._rebuild_rows = d.area._rebuild_rows, boom
        await d.press("x", "ctrl+z", "ctrl+y")
        await is_told(d)
        d.area._rebuild_rows = right
        assert d.area.text == TWO + "x"


def test_an_error_that_cannot_even_be_formatted(faults, monkeypatch):
    monkeypatch.setattr("tracker_live.faults.traceback.extract_tb", boom)
    with guarded():
        boom()
    assert len(faults[1]) == 1 and faults[1][0].startswith("Something went wrong")


@pytest.mark.faults("not a colour")
async def test_while_drawing(tmp_path):
    async with alone(tmp_path, text="abc\n\ndef") as d:
        await d.pilot.pause()
        d.area.set_markers({0: ("one", "not a colour"), 2: ("two", "green")})
        path = d.app.state_dir / "errors.log"
        await until(lambda: path.exists())
        assert d.row(0).strip() == "abc" and d.row(2).strip().endswith("two")
        await d.press("x")
        assert d.app.is_running


@pytest.mark.faults("can't restart", "later")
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


async def test_a_hush_block_is_sent_even_if_what_waits_cannot_be_dropped(desk, monkeypatch):
    async with desk(text="hush") as d:
        monkeypatch.setattr(d.app._evaluations, "drop_for_hush", boom)
        sent = d.count_requests()
        await d.press("ctrl+e")
        await until(lambda: ("hush",) in sent)


# ---- in Textual's editing ----------------------------------------------------------------------


@pytest.fixture
def broken(monkeypatch):
    """`broken(owner, name)`: the next call of this fails, before it has done anything."""

    def breaks(owner, name):
        def fail_once(*args, **kw):
            monkeypatch.setattr(owner, name, right)
            boom()

        right = getattr(owner, name)
        monkeypatch.setattr(owner, name, fail_once)

    return breaks


LINES = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01"\nlast one'


@pytest.mark.parametrize("where", [(WrappedDocument, "wrap_range"), (TextArea, "_build_highlight_map"), (Edit, "after")])
@pytest.mark.parametrize(
    "keys, text, then",
    [
        (["backspace"], "last on", "last onx"),
        (["left", "left", "backspace"], "last ne", "last xne"),
        (["home", "backspace"], 'd2 $ s "sn_01"last one', 'd2 $ s "sn_01"xlast one'),
        (["shift+up", "shift+up", "delete"], "", "x"),
        (["ctrl+w"], "last ", "last x"),
        (["ctrl+u"], "", "x"),
        (["home", "enter"], "\nlast one", "\nxlast one"),
        (["home", "y"], "ylast one", "yxlast one"),
        (["tab"], "last one  ", "last one  x"),
        (["home", "ctrl+v"], "CL\nIPlast one", "CL\nIPxlast one"),
    ],
)
async def test_in_an_edit(tmp_path, broken, clipboard, monkeypatch, where, keys, text, then):
    """The text, the rows, the cursor and the recovery file go together, whatever was done of the edit."""
    clipboard.write_text("CL\nIP")
    monkeypatch.setattr(recovery, "DELAY", 0.01)
    monkeypatch.setattr(recovery, "INTERVAL", 0.02)

    def kept():
        return [json.loads(f.read_text())["text"] for f in d.recovery_files()]

    async with alone(tmp_path, text=LINES) as d:
        await d.press("z", "backspace", *keys[:-1])
        cut = "last one" if keys == ["ctrl+u"] else None
        # A write that is still to come would have the new text too: only a message about the edit may cause one.
        await until(lambda: kept() == [LINES] and d.app.filing.doc.keeper._task.done())
        broken(*where)
        await d.press(keys[-1])
        await until(lambda: d.area.text.endswith(text) and "Something went wrong" in d.app.status_text)
        whole = d.area.text
        if cut:
            await until(lambda: clipboard.read_text() == cut)
        await drawn(d)
        await d.press("ctrl+z")
        assert d.area.text == whole
        await until(lambda: kept() == [whole])
        await d.press("x")
        assert d.area.text == whole.removesuffix(text) + then
        await drawn(d)
        await d.press("ctrl+z")
        assert d.area.text == whole
        await drawn(d)
        assert "○" in d.app.header_text and " *" in d.app.header_text


async def drawn(d):
    """Every row is on the screen as it is in the text."""
    await d.pilot.pause()
    assert d.app.is_running
    for y, line in enumerate(d.area.text.split("\n")):
        assert d.row(y).strip() == line.strip()
    assert d.area.wrapped_document.height == d.area.document.line_count
    row, column = d.area.cursor_location
    assert column <= len(d.area.document.get_line(row))


@pytest.mark.parametrize("keys", [["ctrl+z"], ["ctrl+z", "ctrl+z"], ["ctrl+z", "ctrl+z", "ctrl+y"]])
async def test_in_undo_and_redo(desk, broken, keys):
    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
        await d.press("enter", *'d2 $ s "x"', "enter", "enter", "up", "y")
        await d.press(*keys[:-1])
        sent = d.count_requests()
        broken(WrappedDocument, "wrap_range")
        await d.press(keys[-1], "ctrl+k")
        await until(lambda: ("hush",) in sent)
        await drawn(d)
        whole = d.area.text
        await d.press("ctrl+z", "ctrl+y")
        assert d.area.text == whole
        await still_works(d)


async def test_in_a_redo_of_recovered_text(tmp_path, broken):
    """A recovered text that did not come back must not count as if it stood: saving would delete it."""
    async with alone(tmp_path, text="one") as d:
        edit = d.area.replace_all("recovered")
        assert edit.stands
        await d.press("ctrl+z")
        assert not edit.stands
        broken(LineDocument, "replace_range")
        await d.press("ctrl+y")
        assert d.area.text == "one" and not edit.stands
        await drawn(d)
