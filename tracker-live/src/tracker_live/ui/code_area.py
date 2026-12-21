# SPDX-License-Identifier: GPL-3.0-or-later
"""Text editing widget with per-word highlighting and right-aligned row markers."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from itertools import accumulate
from weakref import WeakSet

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.actions import SkipAction
from textual.app import App
from textual.binding import Binding
from textual.document._document import Document, EditResult, Location
from textual.document._edit import Edit
from textual.document._document_navigator import DocumentNavigator
from textual.document._wrapped_document import WrappedDocument
from textual.geometry import Size
from textual.message import Message
from textual.strip import Strip
from textual.theme import Theme
from textual.timer import Timer
from textual.widgets import TextArea
from textual.widgets.text_area import Selection, TextAreaTheme

from tracker_live.faults import guarded
from tracker_live.ui.bindings import run_bindings

# Only the terminal's own colours: the default ones and the 16 with names. Nobody here knows what they look like,
# so coloured blocks are in reverse video: their text is the background's colour, and as readable on the block as
# the block's colour is on the background. The shapes differ too, for NO_COLOR and for similar colours.
# `on default` is needed: without it, a style would keep the colour of the one it is put over.
LIT_STYLE = Style.parse("magenta on default reverse underline")
ERROR_STYLE = Style.parse("red bold underline")
FLASH_OK_STYLE = Style.parse("green on default reverse")
FLASH_ERROR_STYLE = Style.parse("red on default reverse bold")
SELECTION_STYLE = Style.parse("default on default reverse")
CURSOR_STYLE = SELECTION_STYLE
SELECTING_CURSOR_STYLE = Style.parse("default on default not reverse bold underline")
# Without colours, the cursor must differ from the cells next to it by its shape. The first of these that does:
CURSOR_STYLES = [
    CURSOR_STYLE,
    SELECTING_CURSOR_STYLE,
    Style.parse("default on default not reverse not bold not underline"),
]
BRACKET_STYLE = Style.parse("underline")
FLASH_SECONDS = 0.2

# TextArea's own limit, 50, is used up by 50 new lines.
UNDO_STEPS = 10_000

# Gap kept between the code and a row marker.
MARKER_GAP = 2


# Control characters are drawn as a sign: they would move the terminal's cursor, or worse.
_SIGNS = {c: 0x2400 + c for c in range(0x20) if c != ord("\t")}
_SIGNS |= {c: "·" for c in (*range(0x80, 0xA0), 0x2028, 0x2029)} | {0x7F: 0x2421}


@dataclass(eq=False)
class Place:
    """What was selected at some moment, wherever later edits have moved it."""

    start: Location
    end: Location
    selection: Selection
    untouched: bool = True  # nothing was edited since

    def follow(self, start: Location, end: Location, new_end: Location) -> None:
        """The text from `start` to `end` was replaced by one that ends at `new_end`."""
        self.untouched = False
        if start >= self.end:
            return  # behind it. What is typed at the end of it too.
        if end <= self.start:
            self.start, self.end = (_moved(place, end, new_end) for place in (self.start, self.end))
        else:  # in it or over it: nothing of what is there now was selected
            self.start = self.end = min(start, self.start)


def _moved(place: Location, old: Location, new: Location) -> Location:
    """Where a place is after the text that ended at `old`, at or before it, ends at `new`."""
    (row, column), (old_row, old_column), (new_row, new_column) = place, old, new
    return row + new_row - old_row, column + new_column - old_column if row == old_row else column


class LineDocument(Document):
    """Only \\n ends a line, as for the engine. Textual's own turns form feeds, U+2028 and others into line ends."""

    def __init__(self, text: str) -> None:
        super().__init__("")
        self.places: WeakSet[Place] = WeakSet()  # they follow the edits
        self._lines = text.split("\n")

    def get_size(self, tab_width: int) -> Size:
        """As the lines are drawn, with signs."""
        widths = (
            cell_len(line if line.isprintable() else line.translate(_SIGNS).expandtabs(tab_width))
            for line in self._lines
        )
        return Size(max(widths, default=0), len(self._lines))

    def replace_range(self, start: Location, end: Location, text: str) -> EditResult:
        (top_row, top_column), (bottom_row, bottom_column) = sorted((start, end))
        replaced = self.get_text_range(start, end)
        lines = self._lines
        before = lines[top_row][:top_column] if top_row < len(lines) else ""
        after = lines[bottom_row][bottom_column:] if bottom_row < len(lines) else ""
        new = text.split("\n")
        new[0] = before + new[0]
        end_column = len(new[-1])
        new[-1] += after
        lines[top_row : bottom_row + 1] = new
        new_end = top_row + len(new) - 1, end_column
        for place in self.places:
            place.follow((top_row, top_column), (bottom_row, bottom_column), new_end)
        return EditResult(new_end, replaced)


@dataclass(eq=False)
class _Flash:
    start: int
    end: int
    style: Style
    owner: object


class Replacement(Edit):
    """Knows whether it stands, or was undone."""

    stands = False

    def do(self, text_area: TextArea, record_selection: bool = True) -> EditResult:
        result = super().do(text_area, record_selection)
        self.stands = True  # only now: after a fault it may not be in the text
        return result

    def undo(self, text_area: TextArea) -> EditResult:
        self.stands = False
        return super().undo(text_area)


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
        Binding("ctrl+u", "cut", "Cut"),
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
        self.register_theme(
            TextAreaTheme("terminal", selection_style=SELECTION_STYLE, bracket_matching_style=BRACKET_STYLE)
        )
        self.theme = "terminal"
        self._lit: dict[int, list[tuple[int, int]]] = {}  # columns, by row
        self._errors: list[tuple[int, int]] = []
        self._flashes: list[_Flash] = []
        self._flash_timer: Timer | None = None  # the newest one's
        self._markers: dict[int, tuple[str, str]] = {}

    # -- keys -------------------------------------------------------------

    async def _on_key(self, event: events.Key) -> None:
        await run_bindings(self, event)  # then Textual calls TextArea's, which types characters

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
        self._go_through_history(super().undo)

    def redo(self) -> None:
        self._go_through_history(super().redo)

    def _go_through_history(self, step: Callable[[], None]) -> None:
        whole = False
        with guarded(asked=True):
            step()
            whole = True
            self._rebuild_rows()
        if not whole:
            self._mend(None)

    def _rebuild_rows(self) -> None:
        self.wrapped_document.wrap(self.wrap_width, self.indent_width)
        self.scroll_cursor_visible()
        self.refresh()

    # -- after a fault ----------------------------------------------------

    def edit(self, edit: Edit) -> EditResult:
        """Every edit but undo and redo goes through here. Never raises: what was cut must reach the clipboard,
        for example. After a fault the result says what was done of the edit.
        """
        with guarded(asked=True):
            return super().edit(edit)
        self._mend(edit._updated_selection)
        return edit._edit_result or EditResult(self.cursor_location, "")

    def _mend(self, selection: Selection | None) -> None:
        """An edit ended in the middle. The text is the only thing to go by: all the rest must follow it.

        The history goes: its steps may not fit the text. `selection`: where it was to be, if known.
        """
        with guarded():
            self.history.clear()
        with guarded():
            self._build_highlight_map()
        with guarded():  # drawing would raise if there were more or fewer rows than lines
            self.wrapped_document.wrap(self.wrap_width, self.indent_width)
            self._line_cache.clear()
        with guarded():
            self.selection = selection or self.selection  # this puts it into the text
        with guarded():
            self._refresh_size()
            self.scroll_cursor_visible()
            self.refresh()
        with guarded():  # for the recovery file, the blocks and the header
            self.post_message(self.Changed(self))

    # -- the document -----------------------------------------------------

    def _set_document(self, text: str, language: str | None) -> None:
        # TextArea's, but with a LineDocument and without languages
        self._highlight_query = None
        self.document = LineDocument(text)
        self.wrapped_document = WrappedDocument(self.document, tab_width=self.indent_width)
        self.navigator = DocumentNavigator(self.wrapped_document)
        self._build_highlight_map()
        self.move_cursor((0, 0))
        self._rewrap_and_refresh_virtual_size()

    def replace_all(self, text: str) -> Replacement:
        """Put another text in place of the whole one, as one step for undo."""
        edit = Replacement(text, (0, 0), self.document.end, False)
        self.history.checkpoint()
        self.edit(edit)
        self.history.checkpoint()
        self.move_cursor((0, 0))
        return edit

    # -- copy and paste ---------------------------------------------------

    def action_copy(self) -> None:
        """Ends here in any case. Textual would hand ^C on if nothing is selected, and come back to this later:
        then it would copy what the keys behind it have selected.
        """
        if self.selected_text:
            super().action_copy()
            return
        with suppress(SkipAction):  # there is nothing
            self.screen.action_copy_text()  # what the mouse has selected elsewhere

    def _on_paste(self, event: events.Paste) -> None:
        event.stop()
        event.prevent_default()  # TextArea has a handler too
        with guarded(asked=True):
            self.paste(event.text)

    def action_paste(self) -> None:
        with guarded(asked=True):
            self.paste(self.app.clipboard)

    def paste(self, text: str) -> None:
        """Put the text in place of the selection, as one step for undo."""
        self._paste_over(text, *self.selection)

    def _paste_over(self, text: str, start: Location, end: Location) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")  # terminals send \r
        if text:
            self.history.checkpoint()
            result = self.replace(text, start, end, maintain_selection_offset=False)
            self.history.checkpoint()
            self.move_cursor(result.end_location)

    def selected_place(self) -> Place:
        """For `paste_at`, until another document is loaded."""
        place = Place(*sorted(self.selection), self.selection)
        self.document.places.add(place)
        return place

    def paste_at(self, text: str, place: Place) -> None:
        """`paste` as it would have been at the moment of `place`. What was typed since is never replaced."""
        if place.untouched and self.selection == place.selection:
            self.paste(text)
            return
        cursor = self.location_to_offset(self.cursor_location)
        end, length = self.location_to_offset(place.end), len(self.text)
        self._paste_over(text, place.start, place.end)
        if cursor >= end:
            cursor += len(self.text) - length
        self.move_cursor(self.offset_to_location(min(cursor, len(self.text))))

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
        line = Text(self.document.get_line(line_index).translate(_SIGNS), end="", no_wrap=True)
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
        with guarded():
            self._choose_cursor_style(y)
        strip = super().render_line(y)
        with guarded():
            return self._with_marker(strip, y)
        return strip

    def _choose_cursor_style(self, y: int) -> None:
        # At the edge of a selection, only another look shows where the cursor is.
        styles = CURSOR_STYLES if self.selection.is_empty else CURSOR_STYLES[1:]
        style = styles[0]
        # `cursor_location` is slow in a long text, and this runs for every row that is drawn.
        if self.app.no_color and self.scroll_offset.y + y == self.selection.end[0]:
            row, column = self.cursor_location
            line, console = self.get_line(row), self.app.console
            start, end = sorted(self.selection)
            brackets = {(row, column), self.matching_bracket_location} if self._shows_brackets() else set()

            def shape(at: int, cursor: Style = Style()) -> tuple[bool, ...]:
                look = line.get_style_at_offset(console, at) if 0 <= at < len(line) else Style()
                if start <= (row, at) < end:
                    look += SELECTION_STYLE
                if (row, at) in brackets:
                    look += BRACKET_STYLE
                look += cursor
                return bool(look.reverse), bool(look.bold), bool(look.underline)

            around = {shape(column - 1), shape(column + 1)}
            style = next((s for s in styles if shape(column, s) not in around), style)
        self._theme.cursor_style = style

    def _shows_brackets(self) -> bool:
        """Whether TextArea marks the bracket at the cursor and its partner."""
        return self.match_cursor_bracket and self.matching_bracket_location is not None and self.selection.is_empty

    def _with_marker(self, strip: Strip, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        row = scroll_y + y
        marker = self._markers.get(row)
        if marker is None or scroll_x or row >= self.document.line_count:
            return strip
        text, colour = marker
        width = self.scrollable_content_region.width  # `size` counts the cells under the scrollbar too
        code_width = cell_len(self.document.get_line(row).expandtabs(self.indent_width))
        marker_width = cell_len(text)
        if code_width + MARKER_GAP + marker_width > width:
            return strip
        left = strip.crop(0, width - marker_width)
        return Strip([*left, Segment(text, Style(color=colour, bgcolor="default"))], width)


TERMINAL_THEME = Theme(
    "terminal",
    ansi=True,
    primary="ansi_default",
    error="ansi_red",
    foreground="ansi_default",
    background="ansi_default",
    variables={
        "ansi-background": "ansi_default",
        "ansi-foreground": "ansi_default",
        "scrollbar": "ansi_default",
        "scrollbar-hover": "ansi_cyan",
        "scrollbar-active": "ansi_cyan",
        "scrollbar-background": "ansi_default",
        "scrollbar-background-hover": "ansi_default",
        "scrollbar-background-active": "ansi_default",
        "input-cursor-text-style": "reverse",
    },
)


class CodeAreaApp(App):
    """Base App for hosting a CodeArea, in the terminal's own colours.

    An App's priority bindings are checked before any widget's, so Textual's
    ctrl+q (quit) and ctrl+p (command palette) would never reach CodeArea.
    This hands both keys to the focused CodeArea instead.
    """

    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("ctrl+q", "code_area_command('exit')", show=False, priority=True)]
    # Textual would dim the screen behind a question, and draw text selected with the mouse as black on cyan.
    DEFAULT_CSS = """
    Screen:ansi.-screen-suspended { text-style: none; }
    Screen > .screen--selection { background: ansi_default; color: ansi_default; text-style: reverse; }
    """

    def __init__(self) -> None:
        super().__init__(ansi_color=True)  # already here, as NO_COLOR is set up by it
        self.register_theme(TERMINAL_THEME)
        self.theme = TERMINAL_THEME.name

    @guarded(asked=True)
    def action_code_area_command(self, name: str) -> None:
        focused = self.focused
        if isinstance(focused, CodeArea):
            focused.action_command(name)
