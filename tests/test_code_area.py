# SPDX-License-Identifier: GPL-3.0-or-later
import time

import pytest
from textual.app import ComposeResult

from tracker_live.ui.code_area import CodeArea, CodeAreaApp

TEXT = 'd1 $ s "kick*4"\nabc'


class Host(CodeAreaApp):
    def __init__(self, text: str = TEXT) -> None:
        super().__init__()
        self.text = text
        self.received: list[str] = []

    def compose(self) -> ComposeResult:
        yield CodeArea(self.text)

    def on_code_area_command(self, message: CodeArea.Command) -> None:
        self.received.append(message.name)


def cells(area: CodeArea, row: int):
    """(char, background colour) for every cell of a rendered row."""
    out = []
    for segment in area.render_line(row):
        for char in segment.text:
            out.append((char, segment.style.bgcolor if segment.style else None))
    return out


def text_of(area: CodeArea, row: int) -> str:
    return "".join(s.text for s in area.render_line(row))


async def test_lit_range_changes_background_and_clears():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        before = cells(area, 0)
        area.set_lit([(8, 12)])  # the word kick
        await pilot.pause()
        lit = cells(area, 0)
        assert [i for i, (a, b) in enumerate(zip(before, lit)) if a != b] == [8, 9, 10, 11]
        area.set_lit([])
        await pilot.pause()
        assert cells(area, 0) == before


async def test_lit_range_spanning_lines_lights_both_rows():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        before = cells(area, 1)
        area.set_lit([(14, 18)])  # last char of row 0, newline, "ab"
        await pilot.pause()
        lit = cells(area, 1)
        assert [i for i, (a, b) in enumerate(zip(before, lit)) if a != b] == [0, 1]


async def test_error_and_flash_style_then_flash_expires():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        before = cells(area, 0)
        area.set_errors([(0, 2)])
        await pilot.pause()
        assert cells(area, 0) != before
        area.set_errors([])
        area.flash(0, 2, True)
        await pilot.pause()
        assert cells(area, 0) != before
        await pilot.pause(0.4)
        assert cells(area, 0) == before


async def test_marker_is_right_aligned_and_hidden_when_it_would_cover_code():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.set_markers({0: ("▶ playing", "green")})
        await pilot.pause()
        assert text_of(area, 0).rstrip().endswith("▶ playing")
        assert area.text == TEXT
        area.text = "d1 $ " + "x" * 50
        await pilot.pause()
        assert "playing" not in text_of(area, 0)


async def test_offsets_round_trip_across_lines_and_emoji():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.text = "a🎹b\ncd"
        assert area.offset_to_location(4) == (1, 0)
        assert all(area.location_to_offset(area.offset_to_location(i)) == i for i in range(7))


async def test_offsets_follow_every_kind_of_change():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)

        def right():
            lines = area.text.split("\n")
            starts = [sum(len(x) + 1 for x in lines[:i]) for i in range(len(lines))]
            return [area.location_to_offset((i, 0)) for i in range(len(lines))] == starts

        assert right()
        area.insert("one\ntwo", (0, 3))
        assert right()
        area.undo()
        assert right() and area.text == TEXT
        area.redo()
        assert right() and area.text != TEXT
        area.delete((0, 1), (1, 2))
        assert right()
        area.text = "a\nbb\nccc"
        assert right()
        area.focus()
        await pilot.press("x", "enter", "ctrl+u")
        assert right()


async def test_drawing_a_line_takes_no_longer_in_a_long_text():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)

        def fastest(lines):
            area.text = "x\n" * lines
            times = []
            for _ in range(20):
                start = time.perf_counter()
                for row in range(30):
                    area.get_line(row)
                times.append(time.perf_counter() - start)
            return min(times)

        # 100 times the lines: without remembering the line starts, about as much slower
        assert fastest(20_000) < 10 * fastest(200)


@pytest.mark.parametrize(
    "key,name",
    [
        ("ctrl+e", "eval"),
        ("ctrl+a", "eval_all"),
        ("ctrl+t", "mute"),
        ("ctrl+k", "hush"),
        ("ctrl+p", "browse"),
        ("ctrl+f", "find"),
        ("ctrl+o", "save"),
        ("ctrl+r", "open"),
        ("ctrl+g", "help"),
        ("ctrl+x", "exit"),
        ("ctrl+q", "exit"),
    ],
)
async def test_keys_send_commands_and_leave_text_alone(key, name):
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        await pilot.press(key)
        await pilot.pause()
        assert app.received == [name]
        assert area.text == TEXT


async def test_cut_takes_selection_or_whole_line():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        area.selection = ((1, 0), (1, 3))
        await pilot.press("ctrl+u")
        assert area.text == 'd1 $ s "kick*4"\n'
        assert app.clipboard == "abc"
        area.move_cursor((0, 0))
        await pilot.press("ctrl+u")
        assert area.text == ""
        assert app.received == []


async def test_marker_keeps_the_row_background_and_uses_its_colour():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.set_markers({1: ("▶ playing", "green")})
        await pilot.pause()
        row = cells(area, 1)
        marker_start = len(row) - len("▶ playing")
        blank_bg = row[marker_start - 1][1]
        assert blank_bg is not None
        assert {bg for _, bg in row[marker_start:]} == {blank_bg}
        marker_segment = list(area.render_line(1))[-1]
        assert marker_segment.text == "▶ playing"
        assert marker_segment.style.color.name == "green"
