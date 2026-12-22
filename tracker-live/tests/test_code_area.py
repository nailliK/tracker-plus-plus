# SPDX-License-Identifier: GPL-3.0-or-later
import time
from random import Random

import pytest
from textual import events
from textual.app import App, ComposeResult
from textual.widgets.text_area import Selection

from tracker_live.ui.app import TERMINAL_THEME
from tracker_live.ui.code_area import (
    ERROR_STYLE,
    FLASH_ERROR_STYLE,
    FLASH_OK_STYLE,
    LIT_STYLE,
    SELECTION_STYLE,
    CodeArea,
)

TEXT = 'd1 $ s "kick*4"\nabc'


class Host(App):
    """In the terminal's own colours, as the editor."""

    ENABLE_COMMAND_PALETTE = False

    def __init__(self, text: str = TEXT) -> None:
        super().__init__(ansi_color=True)
        self.register_theme(TERMINAL_THEME)
        self.theme = TERMINAL_THEME.name
        self.text = text
        self.received: list[str] = []

    def compose(self) -> ComposeResult:
        yield CodeArea(self.text)

    def action_command(self, name: str) -> None:
        self.received.append(name)


def cells(area: CodeArea, row: int):
    """(char, what its style looks like) for every cell of a rendered row."""
    out = []
    for segment in area.render_line(row):
        for char in segment.text:
            out.append((char, segment.style))
    return out


def has(style, part):
    """Whether `part` can be seen in the style."""
    return style + part == style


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


async def test_a_lit_word_is_under_an_error_and_the_selection():
    app = Host()
    async with app.run_test(size=(60, 10)):
        area = app.query_one(CodeArea)
        area.move_cursor((1, 0))
        plain = cells(area, 0)[10][1]
        area.set_lit([(8, 12)])
        area.set_errors([(9, 10)])
        area.selection = Selection((0, 11), (0, 13))
        looks = [style for _, style in cells(area, 0)[8:13]]
        assert [has(style, LIT_STYLE) for style in looks] == [True, False, True, False, False]
        assert [has(style, ERROR_STYLE) for style in looks] == [False, True, False, False, False]
        assert has(looks[3], SELECTION_STYLE) and has(looks[4], SELECTION_STYLE) and looks[4] != plain


async def test_lighting_draws_only_the_lines_that_changed():
    app = Host("\n".join(f"line {i}" for i in range(40)))
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.cursor_blink = False
        area.scroll_to(y=20, animate=False)
        await pilot.pause()
        drawn, render_line = [], area.render_line
        area.render_line = lambda y: (drawn.append(y), render_line(y))[1]

        async def light(*rows):
            drawn.clear()
            area.set_lit([(area.location_to_offset((r, 0)), area.location_to_offset((r, 4))) for r in rows])
            await pilot.pause()
            return sorted(set(drawn))

        def on_screen():
            strips = app.screen._compositor.render_strips(app.size)
            return [y for y, strip in enumerate(strips) if any(s.style and has(s.style, LIT_STYLE) for s in strip)]

        top = area.content_region.y
        assert await light(22, 25) == [2, 5] and on_screen() == [top + 2, top + 5]
        assert await light(22, 25) == []
        assert await light(22, 26) == [5, 6] and on_screen() == [top + 2, top + 6]
        assert await light(3, 22) == [6] and on_screen() == [top + 2]  # row 3 is out of sight
        assert await light() == [2] and on_screen() == []


async def test_several_flashes_move_and_end_by_themselves():
    app = Host()
    async with app.run_test(size=(60, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.move_cursor((0, 10))
        area.flash(0, 2, True, "one")
        area._flash_timer.pause()
        area.flash(15, 18, False, "two")
        assert has(cells(area, 0)[0][1], FLASH_OK_STYLE)
        assert has(cells(area, 1)[0][1], FLASH_ERROR_STYLE)
        area.move_flashes(lambda owner: {"one": (3, 4), "two": (15, 18)}[owner])
        assert [has(cells(area, 0)[i][1], FLASH_OK_STYLE) for i in (0, 3)] == [False, True]
        deadline = time.monotonic() + 10
        while has(cells(area, 1)[0][1], FLASH_ERROR_STYLE):
            assert time.monotonic() < deadline
            await pilot.pause(0.01)
        assert has(cells(area, 0)[3][1], FLASH_OK_STYLE)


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
    async with app.run_test(size=(60, 10)):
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


@pytest.mark.xdist_group("time")
async def test_drawing_a_line_takes_no_longer_in_a_long_text():
    app = Host()
    async with app.run_test(size=(60, 10)):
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
        ("ctrl+p", "browse"),
        ("ctrl+f", "find"),
        ("ctrl+o", "save"),
        ("ctrl+r", "open"),
        ("ctrl+g", "help"),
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
        blank_bg = row[marker_start - 1][1].bgcolor
        assert blank_bg is not None
        assert {style.bgcolor for _, style in row[marker_start:]} == {blank_bg}
        marker_segment = list(area.render_line(1))[-1]
        assert marker_segment.text == "▶ playing"
        assert marker_segment.style.color.name == "green"


# ---- undo, and the view in small windows (Textual looks up a cursor that is past the end) ------


async def settled(pilot):
    await pilot.pause()
    await pilot.pause()


async def test_undoing_many_lines_does_not_crash():
    app = Host("")
    async with app.run_test(size=(80, 22)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        await pilot.press(*"d1 $ x", *["enter"] * 24)
        for _ in range(30):
            await pilot.press("ctrl+z")
        assert area.text == ""
        for _ in range(30):
            await pilot.press("ctrl+y")
        assert area.text == "d1 $ x" + "\n" * 24
        assert area.cursor_location == (24, 0)


async def test_undoing_a_paste_does_not_crash():
    text = "\n".join(f"l{i}" for i in range(12))
    app = Host(text)
    async with app.run_test(size=(80, 22)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        area.move_cursor(area.document.end)
        app.post_message(events.Paste("\n".join(["d1 $ x"] * 12)))
        await settled(pilot)
        assert area.document.line_count == 23
        await pilot.press("ctrl+z")
        assert area.text == text and area.cursor_location == (11, 3)


async def test_undoing_a_new_line_and_a_letter_in_one_step():
    app = Host("one\ntwo\nthree")
    async with app.run_test(size=(40, 6)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        # After an undo, Textual adds the next letter to the step before it: the new line.
        await pilot.press("enter", "x", "ctrl+z", "y")
        assert area.text == "\nyone\ntwo\nthree"
        await pilot.press("ctrl+z")
        assert area.text == "one\ntwo\nthree"
        assert [text_of(area, y).strip() for y in range(4)] == ["one", "two", "three", ""]
        await pilot.press("ctrl+y")
        assert [text_of(area, y).strip() for y in range(5)] == ["", "yone", "two", "three", ""]


@pytest.mark.parametrize("cursor_first", [False, True])
@pytest.mark.parametrize("how", ["cut", "delete", "replace", "type", "api", "load", "redo"])
async def test_a_large_selection_goes_and_the_scrollbar_with_it(how, cursor_first):
    app = Host("\n".join(f"line {i}" for i in range(40)))
    async with app.run_test(size=(80, 10)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        ends = ((2, 1), (39, 4))
        area.selection = Selection(*(reversed(ends) if cursor_first else ends))
        await settled(pilot)
        if how in ("cut", "redo"):
            await pilot.press("ctrl+u")
        elif how == "delete":
            await pilot.press("delete")
        elif how == "type":
            await pilot.press("x")
        elif how == "replace":
            app.post_message(events.Paste("a\nb"))
        elif how == "api":
            area.delete((0, 0), (39, 7))
        else:
            area.load_text("one")
        await settled(pilot)
        if how == "redo":
            await pilot.press("ctrl+z", "ctrl+y")
            await settled(pilot)
        assert area.document.line_count <= 4
        for row, column in area.selection:
            assert row < area.document.line_count and column <= len(area.document.get_line(row))
        assert area.scroll_offset.y == 0


@pytest.mark.parametrize("seed", range(20))
async def test_a_random_mix_of_edits_undone_and_redone(seed):
    """Nothing raises, and redoing all that was undone at the end gives the text back."""
    random = Random(seed)
    first = "\n".join(f"d{i % 16 + 1} $ s \"x{i}\"" for i in range(random.choice([0, 3, 12])))
    app = Host(first)
    async with app.run_test(size=(40, random.randint(3, 8))) as pilot:
        area = app.query_one(CodeArea)
        area.focus()

        def place():
            row = random.randrange(area.document.line_count)
            return row, random.randint(0, len(area.document.get_line(row)))

        async def press(*keys):
            # Without Pilot's wait after each key: several come before the screen is drawn again.
            for key in keys:
                app.post_message(events.Key(key, key if len(key) == 1 else None))
            await pilot.pause(0.002)

        for _ in range(120):
            what = random.choice(
                "type enter enter paste cut delete undo undo redo select move page scroll resize api".split()
            )
            if what == "type":
                await press(*random.choices("abc$é", k=random.randint(1, 3)))
            elif what == "enter":
                await press(*["enter"] * random.randint(1, 8))
            elif what == "paste":
                app.post_message(events.Paste("\n".join(["pasted 😀"] * random.randint(1, 15))))
            elif what in ("cut", "delete", "undo", "redo"):
                key = {"cut": "ctrl+u", "delete": "backspace", "undo": "ctrl+z", "redo": "ctrl+y"}[what]
                await press(*[key] * random.randint(1, 6))
            elif what == "select":
                area.selection = Selection(place(), place())
            elif what == "move":
                area.move_cursor(place())
            elif what == "page":
                await press(random.choice(["pageup", "pagedown", "shift+pagedown", "shift+up", "ctrl+home"]))
            elif what == "scroll":
                area.scroll_to(y=random.randint(0, 40), animate=False)
            elif what == "resize":
                await pilot.resize_terminal(random.randint(10, 60), random.randint(2, 12))
            else:  # as a program may, with the selection left to follow
                area.replace("z\n" * random.randint(0, 3), *sorted((place(), place())))
            await pilot.pause(0.002)
            for row, column in area.selection:
                assert row < area.document.line_count and column <= len(area.document.get_line(row))
        await pilot.pause()
        last, undone = area.text, 0
        while area.history.undo_stack:
            area.undo()
            undone += 1
            await pilot.pause(0.002)
            for row, column in area.selection:
                assert row < area.document.line_count and column <= len(area.document.get_line(row))
        for _ in range(undone):  # what was undone before stays undone: it is further on the redo stack
            area.redo()
        assert area.text == last


# ---- markers and the scrollbar -----------------------------------------------------------------


@pytest.mark.parametrize("width", [40, 80])
async def test_markers_are_whole_with_and_without_a_scrollbar(width):
    """Also when it comes or goes, and after a resize."""
    texts = ["▶ playing", "error", "muted"]
    app = Host()

    async def seen(scrollbar):
        await pilot.pause()
        assert area.show_vertical_scrollbar == scrollbar
        strips = app.screen._compositor.render_strips(app.size)
        top, edge = area.content_region.y, area.scrollable_content_region.right
        shown = texts[: area.scrollable_content_region.height]
        rows = ["".join(s.text for s in strip)[:edge] for strip in strips[top : top + len(shown)]]
        assert len(shown) > 1 and all(row.endswith(text) for row, text in zip(rows, shown)), rows

    async with app.run_test(size=(width, 12)) as pilot:
        area = app.query_one(CodeArea)
        area.focus()
        few, many = "a\nb\nc", "a\nb\nc" + "\nd" * 40
        area.load_text(few)
        area.set_markers({i: (text, "green") for i, text in enumerate(texts)})
        await seen(False)
        area.replace("\nd" * 40, area.document.end, area.document.end)
        await seen(True)
        area.undo()
        await seen(False)
        await pilot.resize_terminal(width, 4)
        await seen(True)
        await pilot.resize_terminal(width + 7, 4)
        await seen(True)
        await pilot.resize_terminal(width, 20)
        await seen(False)
        area.load_text(many)
        await seen(True)
        fits = area.scrollable_content_region.width - len(texts[0])  # the code and its marker fill the row
        area.replace("x" * fits, (0, 0), (0, 1))
        await seen(True)
        area.replace("xx", (0, 0), (0, 1))  # no room: no marker, rather than a part of one
        await pilot.pause()
        assert "▶" not in text_of(area, 0) and "playi" not in text_of(area, 0)
