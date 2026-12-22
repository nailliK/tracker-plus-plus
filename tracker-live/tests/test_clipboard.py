# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy, cut and paste, with fake `pbcopy` and `pbpaste` (see conftest.py)."""

import pytest
from desk import alone, until
from textual import events


async def shows(d, text):
    await until(lambda: d.area.text == text)


async def test_copy_then_paste(tmp_path, clipboard):
    text = 'd1 $ s "é😀"'
    async with alone(tmp_path, text=text) as d:
        await d.press("shift+home", "ctrl+c", "end", "ctrl+v")
        await shows(d, text * 2)
        assert clipboard.read_text() == text
        await d.press("x", "ctrl+z")
        assert d.area.text == text * 2
        await d.press("ctrl+z")  # one step
        assert d.area.text == text
        assert d.area.cursor_location == (0, len(text))


async def test_cut_takes_the_line_if_nothing_is_selected(tmp_path, clipboard):
    async with alone(tmp_path, text="one\ntwo\nthree") as d:
        await d.press("up", "ctrl+u")
        await shows(d, "one\nthree")
        await until(lambda: clipboard.exists() and clipboard.read_text() == "two\n")
        d.area.move_cursor((0, 0))
        await d.press("ctrl+v")
        await shows(d, "two\none\nthree")


async def test_copying_nothing_leaves_the_clipboard_alone(tmp_path, clipboard):
    clipboard.write_text("before")
    async with alone(tmp_path) as d:
        await d.press("ctrl+c", "ctrl+u", "ctrl+v")
        await shows(d, "before")


async def test_a_paste_replaces_the_selection_in_one_step(tmp_path, clipboard):
    clipboard.write_text("a\r\nb\rc")
    async with alone(tmp_path, text="one two") as d:
        await d.press("shift+left", "shift+left", "shift+left", "ctrl+v")
        await shows(d, "one a\nb\nc")
        await d.press("ctrl+z")
        assert d.area.text == "one two"


async def test_one_pasted_character_is_a_step_of_its_own(tmp_path, clipboard):
    clipboard.write_text("b")
    async with alone(tmp_path) as d:
        await d.press("a", "ctrl+v")
        await shows(d, "ab")
        await d.press("c", "ctrl+z")
        assert d.area.text == "ab"
        await d.press("ctrl+z")
        assert d.area.text == "a"


async def test_a_paste_from_the_terminal(tmp_path):
    async with alone(tmp_path, text="x") as d:
        d.app.post_message(events.Paste("one\rtwo\x0c\r\nthree"))
        await shows(d, "xone\ntwo\x0c\nthree")
        await d.press("ctrl+z")
        assert d.area.text == "x"


@pytest.fixture
def slow(tmp_path, monkeypatch):
    """`pbpaste` waits until this is called."""
    (tmp_path / "bin").mkdir()
    program = tmp_path / "bin" / "pbpaste"
    program.write_text(f"#!/bin/sh\nwhile [ ! -e {tmp_path}/go ]; do sleep 0.01; done\nprintf PASTED\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    yield (tmp_path / "go").touch
    (tmp_path / "go").touch()


async def test_typing_goes_on_while_pbpaste_is_slow(tmp_path, slow):
    async with alone(tmp_path, text="one two") as d:
        await d.press("left", "left", "left", "ctrl+v", "x", "y")
        await shows(d, "one xytwo")
        slow()
        await shows(d, "one xyPASTEDtwo")  # where the cursor is when it comes


async def test_a_slow_paste_in_a_prompt(tmp_path, slow):
    async with alone(tmp_path) as d:
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press("ctrl+v", "a", "b", "left")
        await until(lambda: d.app.focused.value == "ab")
        slow()
        await until(lambda: d.app.focused.value == "aPASTEDb")


@pytest.mark.parametrize("how", ["missing", "failing"])
async def test_without_pbcopy_the_editor_has_a_clipboard_of_its_own(tmp_path, monkeypatch, how):
    (tmp_path / "bin").mkdir()
    if how == "failing":
        for name in ("pbcopy", "pbpaste"):
            (tmp_path / "bin" / name).write_text("#!/bin/sh\nexit 1\n")
            (tmp_path / "bin" / name).chmod(0o755)
        monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    else:
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    async with alone(tmp_path, text="abc") as d:
        await d.press("shift+home", "ctrl+c", "end", "ctrl+v")
        await shows(d, "abcabc")


async def test_in_a_prompt(tmp_path, clipboard):
    clipboard.write_text("name.tidal\nmore")
    async with alone(tmp_path, text="abc") as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        await d.press("a", "ctrl+v")
        await until(lambda: d.bottom == "Save as: aname.tidal")
        d.app.post_message(events.Paste("x\ny"))
        await until(lambda: d.bottom == "Save as: aname.tidalx")
        assert d.area.text == "abc"
