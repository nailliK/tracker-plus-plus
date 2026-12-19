# SPDX-License-Identifier: GPL-3.0-or-later
import re
from pathlib import Path

import pytest
from desk import alone, until
from textual import events

from tracker_live.find import find

SPEC = Path(__file__).parent.parent / "docs/superpowers/specs/2026-12-18-tracker-live-editor-design.md"


def test_find():
    text = "Bass bass\nİ BASS"
    assert find(text, "bass", 0) == (0, 4, False)
    assert find(text, "BASS", 1) == (5, 9, False)
    assert find(text, "bass", 6) == (12, 16, False)
    assert find(text, "bass", 13) == (0, 4, True)
    assert find(text, "s.", 0) is None and find(text, "", 0) is None
    assert find("aXa", "a", 1) == (2, 3, False)


async def closed(d):
    await until(lambda: len(d.app.screen_stack) == 1)


async def test_searching_as_you_type(tmp_path):
    async with alone(tmp_path, text="bd sn\nBD hh\nbass bd") as d:
        d.area.move_cursor((0, 1))
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press("b")
        assert d.area.cursor_location == (1, 0) and d.area.selected_text == "B"
        await d.press("a")
        assert d.area.cursor_location == (2, 0) and d.area.selected_text == "ba"
        await d.press("backspace", "d")
        assert d.area.cursor_location == (1, 0)
        await d.press("enter")
        assert d.area.cursor_location == (2, 5)
        await d.press("enter")
        assert d.area.cursor_location == (0, 0)
        assert d.app.status_text == "Search wrapped" and "Search wrapped" in d.bottom
        await d.press("enter")
        assert "wrapped" not in d.bottom
        await d.press("escape")
        await closed(d)
        assert d.area.cursor_location == (1, 0) and d.area.selected_text == ""
        await d.press("x")
        assert d.area.document.get_line(1) == "xBD hh"


async def test_the_last_search_is_offered(tmp_path):
    async with alone(tmp_path, text="one two one") as d:
        d.area.move_cursor((0, 0))
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press(*"one", "ctrl+x")
        await closed(d)
        await d.press("ctrl+f")
        await d.asked("Find: one")
        assert d.area.cursor_location == (0, 0)
        await d.press("enter")
        assert d.area.cursor_location == (0, 8)
        await d.press("escape")
        await closed(d)
        await d.press("ctrl+f")
        await d.asked("Find: one")
        await d.press("t")  # in place of it
        assert d.bottom.split() == ["Find:", "t", "Search", "wrapped"] and d.area.selected_text == "t"


async def test_not_found(tmp_path):
    async with alone(tmp_path, text="one two") as d:
        d.area.move_cursor((0, 2))
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press(*"two", "x")
        assert d.app.status_text == "Not found: twox"
        assert d.bottom.startswith("Find: twox ") and d.bottom.endswith(" Not found")
        await d.press("enter", "escape")
        await closed(d)
        assert d.area.cursor_location == (0, 2) and d.app.status_text == "Not found: twox"


async def test_a_long_text_that_is_not_found_stays_in_sight(tmp_path):
    text = "abcdefghij" * 4
    async with alone(tmp_path, text="one two") as d:
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press(*text)
        assert d.bottom.split() == ["Find:", text, "Not", "found"]
        assert d.app.status_text == f"Not found: {text}"


def burst(d, *keys):
    """As a terminal sends them all at once."""
    for key in keys:
        d.app.post_message(events.Key(key, key if len(key) == 1 else None))


@pytest.mark.parametrize("key", ["ctrl+x", "escape", "ctrl+c"])
async def test_keys_that_come_at_once_stay_in_order(tmp_path, key):
    async with alone(tmp_path, text="one two") as d:
        d.area.move_cursor((0, 0))
        await d.press("ctrl+f")
        await d.asked("Find:")
        burst(d, *"two", key, "X")
        await until(lambda: d.area.text == "one Xtwo")
        await closed(d)


async def test_a_name_enter_and_exit_at_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text="one") as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        burst(d, *"a.tidal", "enter", "ctrl+x")
        await until((tmp_path / "a.tidal").exists)


@pytest.mark.parametrize("key", ["ctrl+g", "ctrl+f", "ctrl+o"])
async def test_exit_right_behind_a_key_that_opens_something_only_closes_that(tmp_path, monkeypatch, key):
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    async with alone(tmp_path) as d:
        burst(d, key, "ctrl+x")
        await until(lambda: d.app.filing._questions or not d.app.is_running)
        await until(lambda: not d.app.filing._turn.locked())
        await d.pilot.pause(0.5)
        assert d.app.is_running and len(d.app.screen_stack) == 1
        await d.press("ctrl+x")
        await until(lambda: not d.app.is_running)


async def test_a_match_out_of_sight_is_scrolled_to(tmp_path):
    async with alone(tmp_path, text="\n" * 100 + "needle") as d:
        d.area.move_cursor((0, 0))
        await d.press("ctrl+f")
        await d.asked("Find:")
        await d.press(*"needle")
        await until(lambda: any("needle" in line for line in d.screen()[2:-4]))


def keys_in_the_spec():
    table = SPEC.read_text().split("### Keys")[1].split("### Behaviour")[0]
    rows = [line.strip("| ").split(" | ") for line in table.splitlines() if line.startswith("| `")]
    return [(re.findall(r"`([^`]+)`", keys), action) for keys, action in rows]


@pytest.mark.parametrize("close", ["escape", "ctrl+g", "ctrl+x"])
async def test_help_shows_every_key(tmp_path, close):
    async with alone(tmp_path, text="abc") as d:
        await d.press("ctrl+g")
        await until(lambda: "^E" in "\n".join(d.screen()))
        seen = set()
        for _ in range(4):
            seen.update(d.screen())
            await d.press("pagedown")
            await d.pilot.pause(0.3)
        shown = "\n".join(seen)
        rows = keys_in_the_spec()
        assert len(rows) >= 12
        for keys, _ in rows:
            assert any(all(key in line for key in keys) for line in seen), keys
        assert "Hush" in shown and "Find" in shown
        await d.press("x", close)
        await closed(d)
        assert d.area.text == "abc" and d.app.is_running


async def test_help_scrolls_in_a_small_window(tmp_path):
    async with alone(tmp_path, size=(80, 10)) as d:
        await d.press("ctrl+g")
        await until(lambda: "^E" in "\n".join(d.screen()))
        assert "^X" not in "\n".join(d.screen()[:-1])
        await d.press("end")
        await until(lambda: "^X" in "\n".join(d.screen()[:-1]))
