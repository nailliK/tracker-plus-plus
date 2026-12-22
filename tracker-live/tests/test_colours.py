# SPDX-License-Identifier: GPL-3.0-or-later
"""The colours are the terminal's own: its default ones and its 16 named ones, whatever they look like."""

import re
import time
from itertools import combinations

import pytest
from desk import alone, at_the_simulator, until
from rich.style import Style
from test_cli import LIMIT, terminal  # noqa: F401
from test_popup import give, library, region
from textual.widgets import Input
from textual.widgets.text_area import Selection

SGR = re.compile(rb"\x1b\[([\d;:]*)m")
QUERY = re.compile(rb"\x1b\](?:4|5|1\d|104|11\d);|\x1b\[\?996n")  # asks for colours, or changes them

ATTRIBUTES = "bold dim italic underline blink reverse strike".split()


def styles(output):
    """Every set of SGR parameters that was sent."""
    return {frozenset(re.split(rb"[;:]", found)) for found in SGR.findall(output)}


def look(segment):
    """What one sees of a style, and all that NO_COLOR leaves of it."""
    style = segment.style or Style()
    shape = tuple(a for a in ATTRIBUTES if getattr(style, a))
    colours = tuple(c.number if c and not c.is_default else "default" for c in (style.color, style.bgcolor))
    return shape, colours


def cell(d, x, y):
    strips = d.app.screen._compositor.render_strips(d.app.size)
    return look(next(iter(strips[y].crop(x, x + 1))))


LONG = "\n".join(f"-- a comment {i}, " + "wide " * 25 for i in range(40))


@pytest.mark.parametrize("no_color", [False, True])
def test_only_the_terminals_own_colours_are_sent(terminal, tmp_path, monkeypatch, built, no_color):  # noqa: F811
    built("tracker-sim")
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("NO_COLOR", "1") if no_color else monkeypatch.delenv("NO_COLOR", raising=False)
    file = tmp_path / "set.tidal"
    file.write_text('d1 $ s "bd_01*8"\n\n(what) is this\n\nand this\n\n' + LONG)
    t = terminal("--sim", str(file))

    def sent(*parameters, since):
        """Wait for a style with all of these."""
        wanted, end = {str(p).encode() for p in parameters}, time.monotonic() + LIMIT
        while not any(wanted <= style for style in styles(t.output[since:])):
            assert time.monotonic() < end, (parameters, styles(t.output[since:]))
            t.read()

    def do(keys, text=None, *parameters):
        t.read()
        since = len(t.output)
        t.type(keys)
        if text:
            t.wait_for(text, since)
        if parameters:
            sent(*parameters, since=since)

    colour = (lambda *codes: ()) if no_color else (lambda *codes: codes)
    t.wait_for("● tracker-sim")
    sent(7, since=0)  # cursor and scrollbars
    do(b"\x05", "▶ play", 7, *colour(32))  # the flash
    sent(4, 7, *colour(35), since=0)  # lit
    do(b"\x1b[B\x1b[B\x05", None, 1, 7, *colour(31))
    sent(1, 4, *colour(31), since=0)  # the mark
    do(b"\x01", "unsupported statement")
    do(b"\x1b[1;2B\x1b[1;2C", None, 1, 4)  # selection, with the cursor at its end
    do(b"\x1b[A\x1b[H", None, 4)  # a bracket and its partner
    do(b"\x1b[A\x1b[A\x14", "muted")  # the marker
    do(b'\x1b[F # s "b', "instrument", 1)  # the popup
    do(b"\x1b[B\x1b")
    do(b"\x1b[<35;79;5M")  # the mouse over a scrollbar, then dragging it
    do(b"\x1b[<0;79;3M\x1b[<32;79;9M\x1b[<0;79;9m")
    do(b"\x10", "Insert:", 1, 7)
    do(b"\x1b[B\x1b[B\x1b", "^E Eval")
    do(b"\x07", "Evaluate the block")
    do(b"\x1b", "^E Eval")
    do(b"\x06", "Find:")
    do(b"wide\r\x1b", "^E Eval")
    do(b"\x06", "Find:", 7)  # the last one is selected
    do(b"\x1b", "^E Eval")
    do(b"\x18", "Save", 1, 4)  # a question, with its keys
    do(b"n")
    assert t.ended() == 0

    for parameters in styles(t.output):
        assert not parameters & {b"38", b"48", b"58", b"2"}, parameters
        if no_color:
            assert not [p for p in parameters if p and int(p) >= 30 and p not in (b"39", b"49")], parameters
    assert not QUERY.search(t.output)


async def test_what_must_be_told_apart_looks_different(tmp_path):
    """`lit` and so on are each on some columns of one row."""
    async with alone(tmp_path, text="plain lit error okflash badflash chosen") as d:
        area, text = d.area, d.area.text
        area.cursor_blink = False
        await d.pilot.pause()  # the app has seen the text, and won't put its own marks any more

        def span(word):
            return text.index(word), text.index(word) + len(word)

        area.set_lit([span("lit")])
        area.set_errors([span("error")])
        area.flash(*span("okflash"), True)
        area._flash_timer.pause()
        area.flash(*span("badflash"), False)
        area._flash_timer.pause()
        start, end = span("chosen")
        area.selection = Selection((0, end), (0, start))  # the cursor is on its first character
        await d.pilot.pause()
        x, y = area.content_region.offset
        looks = {word: cell(d, x + span(word)[0] + 1, y) for word in text.split()}
        looks["cursor in a selection"] = cell(d, x + start, y)
        assert looks["plain"] == ((), ("default", "default"))
        for (one, a), (other, b) in combinations(looks.items(), 2):
            assert a != b, (one, other)
        # Also by their shape, for NO_COLOR and for palettes with similar colours. A flash is also told by
        # the message line.
        shapes = {word: shape for word, (shape, _) in looks.items() if word != "okflash"}
        assert len({shapes[w] for w in ("plain", "lit", "error", "badflash", "chosen")}) == 5
        assert shapes["cursor in a selection"] not in (shapes["chosen"], shapes["plain"])


@pytest.mark.parametrize("no_color", [False, True])
@pytest.mark.parametrize("selected", [False, True])
async def test_the_cursor_is_seen_on_everything(tmp_path, monkeypatch, selected, no_color):
    if no_color:
        monkeypatch.setenv("NO_COLOR", "1")
    async with alone(tmp_path, text="some words") as d:
        area = d.area
        area.cursor_blink = False
        await d.pilot.pause()
        for mark in (
            lambda: None,
            lambda: area.set_lit([(0, 10)]),
            lambda: area.set_errors([(0, 10)]),
            lambda: area.flash(0, 10, True),
            lambda: area.flash(0, 10, False),
        ):
            area.set_lit([])
            area.set_errors([])
            area._flashes.clear()
            mark()
            if area._flashes:
                area._flash_timer.pause()
            for at in (0, 2, 9, 10):  # 10: behind the mark
                area.selection = Selection((0, 6), (0, at)) if selected else Selection.cursor((0, at))
                await d.pilot.pause()
                x, y = area.content_region.offset
                looks = [cell(d, x + at + i, y) for i in (0, 1, -1)[: 3 if at else 2]]
                if no_color:
                    looks = [shape for shape, _ in looks]
                assert looks[0] not in looks[1:], (at, looks)


@pytest.mark.parametrize("text, at", [("(ab)", 0), ("(ab)", 3), ("()ab", 0), ("ab()", 3), ("ab(x)", 2), ("(x)ab", 2)])
@pytest.mark.parametrize("mark", [None, "lit", "error", "ok", "bad"])
@pytest.mark.parametrize("marked", [(0, 1), (1, 2), (2, 3), (3, 4), (0, 2), (1, 3), (2, 4), (0, 5)])
async def test_the_cursor_on_a_bracket_without_colours(tmp_path, monkeypatch, text, at, mark, marked):
    monkeypatch.setenv("NO_COLOR", "1")
    async with alone(tmp_path, text=text) as d:
        area = d.area
        area.cursor_blink = False
        area.move_cursor((0, at))
        await d.pilot.pause()
        if mark == "lit":
            area.set_lit([marked])
        elif mark == "error":
            area.set_errors([marked])
        elif mark:
            area.flash(*marked, mark == "ok")
            area._flash_timer.pause()
        await d.pilot.pause()
        x, y = area.content_region.offset
        looks = [cell(d, x + at + i, y)[0] for i in (0, 1, -1)[: 3 if at else 2]]
        assert looks[0] not in looks[1:], looks


async def test_drawing_does_not_look_up_the_cursor_for_every_row(tmp_path, monkeypatch):
    async with alone(tmp_path, text="a\n" * 50) as d:
        area, read = d.area, []
        getter = type(area).cursor_location.fget
        for no_color in (False, True):
            monkeypatch.setattr(d.app, "no_color", no_color)
            with monkeypatch.context() as m:
                m.setattr(type(area), "cursor_location", property(lambda self: read.append(1) or getter(self)))
                read.clear()
                for y in range(19):
                    area._choose_cursor_style(y)
            assert len(read) <= 1


CHOSEN = ("bold", "underline", "reverse")


@pytest.mark.parametrize("size", [(80, 24), (40, 10)])
@pytest.mark.parametrize("typed, count", [("bd_01", 1), ("bd", 2), ("b", 8)])
async def test_the_popup_stands_out_and_its_chosen_row_too(tmp_path, size, typed, count):
    """By its shape alone: every row is in reverse video, and the chosen one has a sign, bold and underline."""
    names = ["bd_01x"] if count == 1 else [f"bd_{i:02}" for i in range(count)]
    async with alone(tmp_path, size=size) as d:
        give(d, library(*names))
        await d.press(*f'd1 $ s "{typed}', *["down"] * (count - 1))
        await d.pilot.pause()
        r = region(d)
        assert r.height >= min(count, 3) and r.right <= size[0]
        texts = [d.screen()[y][r.x : r.right] for y in range(r.y, r.bottom)]
        rows = [{cell(d, x, y) for x in range(r.x, r.right)} for y in range(r.y, r.bottom)]
        default = "default", "default"
        assert rows[:-1] == [{(("reverse",), default)}] * (len(rows) - 1) and rows[-1] == {(CHOSEN, default)}
        assert [text[0] for text in texts] == [" "] * (len(rows) - 1) + ["›"]
        assert all(text[1:4] == "bd_" for text in texts)  # in line


async def test_the_chosen_row_of_the_browser(tmp_path):
    async with alone(tmp_path) as d:
        give(d, library())
        await d.press("ctrl+p", "down")
        await d.pilot.pause()
        r = d.app.screen._names.region
        looks = [{cell(d, x, y) for x in range(r.x, r.right)} for y in range(r.y, r.y + 3)]
        default = "default", "default"
        assert looks == [{((), default)}, {(CHOSEN, default)}, {((), default)}]
        assert [d.screen()[y][r.x : r.x + 4] for y in range(r.y, r.y + 3)] == [" bd_", "›bd_", " sn_"]


async def test_the_cursor_of_a_prompt(tmp_path):
    async with alone(tmp_path) as d:
        await d.press("ctrl+f", *"word")
        line = d.app.screen.query_one(Input)
        line.cursor_blink = False
        default = "default", "default"

        def at(column):
            return cell(d, line.content_region.x + column, line.content_region.y)

        await until(lambda: at(4) == (("reverse",), default))
        assert at(3) == ((), default)
        await d.press("shift+left", "shift+left")
        await until(lambda: at(3) == (("reverse",), default))
        await until(lambda: at(2) == (("bold", "underline"), default))


async def test_what_is_behind_a_question_is_not_dimmed(tmp_path):
    async with alone(tmp_path, text="some words") as d:
        x, y = d.area.content_region.offset
        await d.press("ctrl+f")
        await d.pilot.pause()
        assert cell(d, x + 3, y) == ((), ("default", "default"))


async def test_an_error_message_and_the_markers(tmp_path):
    async with at_the_simulator(tmp_path, text="what is this") as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "error" and d.bottom)
        await d.pilot.pause()
        width, height = d.app.size
        assert cell(d, 2, height - 2) == (("bold",), (1, "default"))
        marker = [cell(d, x, d.area.content_region.y) for x in range(width)]
        assert ((), (1, "default")) in marker
