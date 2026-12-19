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


async def test_typing_goes_on_while_pbpaste_is_slow(tmp_path, clipboard, monkeypatch):
    (tmp_path / "bin").mkdir()
    slow = tmp_path / "bin" / "pbpaste"
    slow.write_text(f"#!/bin/sh\nwhile [ ! -e {tmp_path}/go ]; do sleep 0.01; done\nprintf pasted\n")
    slow.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    async with alone(tmp_path, text="one two") as d:
        await d.press("left", "left", "left", "ctrl+v", "x", "y")
        await shows(d, "one xytwo")  # they wait for the paste, but not for long
        (tmp_path / "go").touch()
        await shows(d, "one pastedxytwo")  # where the cursor was at the key
        await d.press("z")
        assert d.area.text == "one pastedxyztwo"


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


async def press_behind(d, *keys):
    """Keys behind ^V that don't wait for it any more: it takes too long."""
    await d.press("ctrl+v")
    await until(lambda: not d.app.keys.holding)
    await d.press(*keys)


async def test_a_slow_paste_does_not_land_in_another_document(tmp_path, slow):
    for name in "ab":
        (tmp_path / f"{name}.tidal").write_text(f"text {name}")
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        await d.press("ctrl+v", "ctrl+r")
        await d.asked("Open:")
        await d.press(*"b.tidal", "enter")
        await shows(d, "text b")
        slow()
        await d.says("Not pasted: the clipboard came too late")
        assert d.area.text == "text b"


@pytest.mark.parametrize("key", ["ctrl+o", "ctrl+f", "ctrl+g", "ctrl+x"])
@pytest.mark.parametrize("is_open", [True, False])
async def test_a_slow_paste_after_a_question(tmp_path, slow, key, is_open):
    async with alone(tmp_path, text="one") as d:
        await d.press("ctrl+v", key)
        await until(lambda: len(d.app.screen_stack) > 1)
        if not is_open:
            await d.press("escape")
            await until(lambda: len(d.app.screen_stack) == 1)
        slow()
        await d.says("Not pasted: the clipboard came too late")
        assert d.area.text == "one"


@pytest.mark.parametrize(
    "keys, text, then",
    [
        (["home"], "one PASTEDtwo\nthree", "xone PASTEDtwo\nthree"),
        (["down"], "one PASTEDtwo\nthree", "one PASTEDtwo\nthreex"),
        (["down", "y"], "one PASTEDtwo\nthreye", "one PASTEDtwo\nthreyex"),
        (["home", "enter"], "\none PASTEDtwo\nthree", "\nxone PASTEDtwo\nthree"),
        (["backspace"], "onePASTEDtwo\nthree", "onePASTEDxtwo\nthree"),
        (["home", "y"], "yone PASTEDtwo\nthree", "yxone PASTEDtwo\nthree"),
    ],
)
async def test_a_slow_paste_goes_where_the_cursor_was(tmp_path, slow, keys, text, then):
    async with alone(tmp_path, text="one two\nthree") as d:
        d.area.move_cursor((0, 4))
        await press_behind(d, *keys)
        slow()
        await shows(d, text)
        if keys[0] == "down":
            await d.press("end")
        await d.press("x")
        assert d.area.text == then


async def test_a_slow_paste_replaces_what_was_selected(tmp_path, slow):
    async with alone(tmp_path, text="one two") as d:
        await d.press("shift+left", "shift+left", "shift+left")
        await press_behind(d, "home")
        slow()
        await shows(d, "one PASTED")
        assert d.area.cursor_location == (0, 0)


@pytest.mark.parametrize(
    "keys, text",
    [
        (["enter"], "abPASTED\ncd"),  # the same as what was selected, and yet not that
        (["x"], "abPASTEDxcd"),
        (["backspace"], "abPASTEDcd"),
        (["backspace", "backspace"], "aPASTEDcd"),
        (["enter", "enter"], "abPASTED\n\ncd"),
        (["end", "x"], "abPASTEDcdx"),  # it is still selected, as far as the paste goes
        (["up", "home", "x"], "xabPASTEDcd"),
        (["x", "ctrl+z"], "abPASTED\ncd"),
    ],
)
async def test_a_slow_paste_never_replaces_what_was_typed_since(tmp_path, slow, keys, text):
    async with alone(tmp_path, text="ab\ncd") as d:
        d.area.move_cursor((0, 2))
        await d.press("shift+right")
        assert d.area.selected_text == "\n"
        await press_behind(d, *keys)
        slow()
        await shows(d, text)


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


PROMPTS = {"ctrl+f": "Find:", "ctrl+r": "Open:", "ctrl+o": "Save as:", "ctrl+p": "Insert:"}


async def prompt(d, key):
    """Opens it, and returns its input."""
    d.app.session.library.instruments = [{"name": "bd", "slot": "1"}]
    await d.press(key)
    await until(lambda: len(d.app.screen_stack) > 1 and any(PROMPTS[key] in line for line in d.screen()))
    await d.pilot.pause()
    return d.app.focused


@pytest.mark.parametrize("key", PROMPTS)
@pytest.mark.parametrize(
    "before, behind, text, selected",
    [
        ("", "t y p e d", "PASTEDtyped", ""),
        ("", "t y p e d shift+home", "PASTEDtyped", "typed"),
        ("a b left", "x home", "aPASTEDxb", ""),
        ("a b left", "home x", "xaPASTEDb", ""),
        ("a b left", "backspace y", "PASTEDyb", ""),
        ("a b c", "home shift+end", "abcPASTED", "abc"),
        ("a b c shift+left", "end", "abPASTED", ""),
        ("a b c shift+left", "x", "abPASTEDx", ""),
        ("a b c shift+left", "home", "abPASTED", ""),
        ("a b c", "ctrl+u", "PASTED", ""),
    ],
)
async def test_a_slow_paste_in_a_prompt(tmp_path, slow, key, before, behind, text, selected):
    """Where the cursor or the selection was at ^V, and never over anything that came since."""
    async with alone(tmp_path) as d:
        line = await prompt(d, key)
        await d.press(*before.split())
        await press_behind(d, *behind.split())
        slow()
        await until(lambda: "PASTED" in line.value)
        assert (line.value, line.selected_text) == (text, selected)
        if selected == "typed" or "end" in behind:
            return
        await d.press("z")  # the cursor is still behind the same letter
        at = {"x home": 0, "home x": 1, "home": 0}.get(behind)
        if at is not None:
            assert line.value == text[:at] + "z" + text[at:]


@pytest.mark.parametrize("behind", ["left shift+right", "home shift+end", "end shift+left"])
async def test_a_slow_paste_in_a_prompt_spares_what_was_selected_since(tmp_path, slow, behind):
    async with alone(tmp_path) as d:
        line = await prompt(d, "ctrl+f")
        await d.press("a", "b", "c", "shift+home")
        await press_behind(d, *behind.split())
        slow()
        await d.says("Not pasted: the clipboard came too late")
        assert line.value == "abc" and line.selected_text


async def test_a_slow_paste_whose_place_in_a_prompt_is_unknown(tmp_path, slow):
    async with alone(tmp_path) as d:
        line = await prompt(d, "ctrl+f")
        await press_behind(d, "a", "b")
        line.value = "other"  # not an edit that could be followed
        slow()
        await d.says("Not pasted: the clipboard came too late")
        assert line.value == "other"


async def test_a_slow_paste_for_a_prompt_that_is_closed(tmp_path, slow):
    async with alone(tmp_path) as d:
        await prompt(d, "ctrl+f")
        await press_behind(d, "escape")
        await until(lambda: len(d.app.screen_stack) == 1)
        slow()
        await d.says("Not pasted: the clipboard came too late")
        assert d.area.text == ""
