# SPDX-License-Identifier: GPL-3.0-or-later
"""Text editing widget with per-word highlighting and right-aligned row markers."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from itertools import accumulate

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.message import Message
from textual.strip import Strip
from textual.timer import Timer
from textual.widgets import TextArea

from tracker_live.faults import guarded

LIT_STYLE = Style.parse("black on #ff8700")
ERROR_STYLE = Style.parse("white on #d70000")
FLASH_OK_STYLE = Style.parse("white on #008700")
FLASH_ERROR_STYLE = Style.parse("white on #d70000")
FLASH_SECONDS = 0.2

# TextArea's own limit, 50, is used up by 50 new lines.
UNDO_STEPS = 10_000

# Gap kept between the code and a row marker.
MARKER_GAP = 2


@dataclass(eq=False)
class _Flash:
    start: int
    end: int
    style: Style
    owner: object


class CodeArea(TextArea):
    """A TextArea whose words can be lit up, flagged as errors or flashed."""

    BINDINGS = [
        Binding("ctrl+e", "command('eval')", "Eval", priority=True),
        Binding("ctrl+a", "command('eval_all')", "Eval all", priority=True),
        Binding("ctrl+t", "command('mute')", "Mute", priority=True),
        Binding("ctrl+k", "command('hush')", "Hush", priority=True),
        Binding("ctrl+p", "command('browse')", "Browse", priority=True),
        Binding("ctrl+f", "command('find')", "Find", priority=True),
        Binding("ctrl+o", "command('save')", "Save", priority=True),
        Binding("ctrl+r", "command('open')", "Open", priority=True),
        Binding("ctrl+g", "command('help')", "Help", priority=True),
        Binding("ctrl+x", "command('exit')", "Exit", priority=True),
        Binding("ctrl+q", "command('exit')", "Exit", priority=True),
        # Cut is TextArea's own: the selection, or the whole line.
        Binding("ctrl+u", "cut", "Cut", priority=True),
    ]

    class Command(Message):
        """A key command the owner of the editor should carry out."""

        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    def __init__(self, text: str = "", **kwargs) -> None:
        super().__init__(
            text,
            soft_wrap=False,
            show_line_numbers=False,
            max_checkpoints=UNDO_STEPS,
            **kwargs,
        )
        # The cursor-line style covers the whole row and is applied after
        # get_line, so it would paint over lit words on the cursor's row.
        self.highlight_cursor_line = False
        self._lit: dict[int, list[tuple[int, int]]] = {}  # columns, by row
        self._errors: list[tuple[int, int]] = []
        self._flashes: list[_Flash] = []
        self._flash_timer: Timer | None = None  # the newest one's
        self._markers: dict[int, tuple[str, str]] = {}

    # -- commands ---------------------------------------------------------

    @guarded(asked=True)
    def action_command(self, name: str) -> None:
        self.post_message(self.Command(name))

    # -- undo -------------------------------------------------------------
    # Textual (8.2.8) has two faults here, and either one ends the app:
    # - It looks up the cursor before moving it to where it was. The row may be gone by then, and if a
    #   scrollbar also disappears, the lookup raises.
    # - If one step undoes several edits, its list of screen rows can end up with more or fewer rows than
    #   the text, and drawing raises.

    @TextArea.cursor_location.getter
    def cursor_location(self) -> tuple[int, int]:
        """The cursor, which is always a place in the text and on a screen row."""
        row, column = self.selection.end
        # without soft wrap, every line is one row
        return self.clamp_visitable((min(row, self.wrapped_document.height - 1), column))

    def undo(self) -> None:
        super().undo()
        with guarded(asked=True):
            self._rebuild_rows()

    def redo(self) -> None:
        super().redo()
        with guarded(asked=True):
            self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        self.wrapped_document.wrap(self.wrap_width, self.indent_width)
        self.scroll_cursor_visible()
        self.refresh()

    # -- offsets ----------------------------------------------------------

    _starts: list[int] | None = None  # None: not known since the last change

    def _build_highlight_map(self) -> None:
        # TextArea calls this after every change of the text: edits, undo, redo and a new document.
        self._starts = None
        super()._build_highlight_map()

    def _line_starts(self) -> list[int]:
        """Character offset of the start of every line."""
        if self._starts is None:
            lengths = (len(line) + 1 for line in self.document.lines)
            self._starts = [0, *accumulate(lengths)][:-1]
        return self._starts

    def offset_to_location(self, offset: int) -> tuple[int, int]:
        """Convert a character offset in the text to (row, column)."""
        starts = self._line_starts()
        row = max(bisect_right(starts, offset) - 1, 0)
        return row, offset - starts[row]

    def location_to_offset(self, loc: tuple[int, int]) -> int:
        """Convert (row, column) to a character offset in the text."""
        row, column = loc
        return self._line_starts()[row] + column

    # -- highlighting -----------------------------------------------------

    def set_lit(self, ranges: list[tuple[int, int]]) -> None:
        """Light up the given (start, end) character ranges. Draws only the lines that change."""
        lit: dict[int, list[tuple[int, int]]] = {}
        for start, end in sorted(ranges):
            row, column = self.offset_to_location(start)
            while start < end and row < self.document.line_count:
                length = len(self.document.get_line(row))
                columns = column, min(column + end - start, length)
                if columns[0] < columns[1]:
                    lit.setdefault(row, []).append(columns)
                start += length + 1 - column
                row, column = row + 1, 0
        before, self._lit = self._lit, lit
        changed = [row for row in before.keys() | lit.keys() if before.get(row) != lit.get(row)]
        if changed:
            self._line_cache.clear()  # see _restyle
            for row in changed:
                self.refresh_line(row)

    def set_errors(self, ranges: list[tuple[int, int]]) -> None:
        """Mark the given (start, end) character ranges as errors."""
        self._errors = list(ranges)
        self._restyle()

    def flash(self, start: int, end: int, ok: bool, owner: object = None) -> None:
        """Briefly flash a range green (ok) or red. `owner` is for `move_flashes`."""
        flash = _Flash(start, end, FLASH_OK_STYLE if ok else FLASH_ERROR_STYLE, owner)
        self._flashes.append(flash)
        self._flash_timer = self.set_timer(FLASH_SECONDS, partial(self._end_flash, flash))
        self._restyle()

    def move_flashes(self, place: Callable[[object], tuple[int, int]]) -> None:
        """After an edit: `place(owner)` is where a flashing range is now."""
        for flash in self._flashes:
            flash.start, flash.end = place(flash.owner)
        if self._flashes:
            self._restyle()

    @guarded()
    def _end_flash(self, flash: _Flash) -> None:
        self._flashes.remove(flash)
        self._restyle()

    def set_markers(self, markers: dict[int, tuple[str, str]]) -> None:
        """Show (text, colour) at the right edge of the given rows."""
        self._markers = dict(markers)
        self._restyle()

    def _restyle(self) -> None:
        # render_line caches strips by state that does not include our
        # styling, so the cache has to be dropped by hand.
        self._line_cache.clear()
        self.refresh()

    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)
        with guarded():
            self._stylize(line, line_index)
        return line

    def _stylize(self, line: Text, line_index: int) -> None:
        start = self._line_starts()[line_index]
        end = start + len(line.plain)
        for columns in self._lit.get(line_index, []):
            line.stylize(LIT_STYLE, *columns)
        styled = [(r, ERROR_STYLE) for r in self._errors]
        styled += [((f.start, f.end), f.style) for f in self._flashes]
        for (r_start, r_end), style in styled:
            lo, hi = max(r_start, start), min(r_end, end)
            if lo < hi:
                line.stylize(style, lo - start, hi - start)

    # -- markers ----------------------------------------------------------

    def render_line(self, y: int) -> Strip:
        strip = super().render_line(y)
        with guarded():
            return self._with_marker(strip, y)
        return strip

    def _with_marker(self, strip: Strip, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        row = scroll_y + y
        marker = self._markers.get(row)
        if marker is None or scroll_x or row >= self.document.line_count:
            return strip
        text, colour = marker
        width = self.size.width
        code_width = cell_len(self.document.get_line(row).expandtabs(self.indent_width))
        marker_width = cell_len(text)
        if code_width + MARKER_GAP + marker_width > width:
            return strip
        left = strip.crop(0, width - marker_width)
        # Keep the row's own background (it depends on the theme): the blank
        # cell just before the marker has it.
        row_style = list(left)[-1].style
        background = row_style.bgcolor if row_style else None
        return Strip([*left, Segment(text, Style(color=colour, bgcolor=background))], width)


class CodeAreaApp(App):
    """Base App for hosting a CodeArea.

    An App's priority bindings are checked before any widget's, so Textual's
    ctrl+q (quit) and ctrl+p (command palette) would never reach CodeArea.
    This hands both keys to the focused CodeArea instead.
    """

    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("ctrl+q", "code_area_command('exit')", show=False, priority=True)]

    @guarded(asked=True)
    def action_code_area_command(self, name: str) -> None:
        focused = self.focused
        if isinstance(focused, CodeArea):
            focused.action_command(name)
