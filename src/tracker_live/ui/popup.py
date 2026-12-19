# SPDX-License-Identifier: GPL-3.0-or-later
"""The names of the library in a popup, while one is typed.

The popup has no focus and gets no keys. `CompletingArea`, the editor, has both, and does all that the popup
needs at once, within the key press: the next key, such as Tab, can already be waiting.

The library can change at any time. Then the new names are shown, and the choice stays on its name. If that has
gone, the next Tab only says that this was seen: it may have been pressed for the old name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from rich.cells import cell_len, set_cell_size
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import RenderResult
from textual.document._document import EditResult, Location
from textual.document._edit import Edit
from textual.geometry import Offset, Region
from textual.widget import Widget
from textual.widgets.text_area import Selection

from tracker_live.complete import Candidate, Context, candidates, context_at, name_end
from tracker_live.faults import guarded
from tracker_live.session import Library
from tracker_live.ui.code_area import CodeArea

POPUP_ROWS = 8
POPUP_WIDTH = 60


def _plain(text: str) -> str:
    """As it can be drawn. It comes from the Tracker, and could have anything in it."""
    return text if text.isprintable() else "".join(c if c.isprintable() else "·" for c in text)


def _cell(text: str, width: int) -> str:
    """Exactly this wide."""
    text = _plain(text)
    return set_cell_size(text, width) if cell_len(text) <= width else set_cell_size(text, width - 1) + "…"


class Names(Widget, can_focus=False):
    """Names with their details, one of them chosen. Scrolls so that this one is seen."""

    ALLOW_SELECT = False
    ROW_STYLE = Style()
    CHOSEN_STYLE = Style(bold=True, reverse=True)
    EDGE_STYLE = CHOSEN_STYLE  # of the blank at both ends of the chosen row

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Candidate] = []
        self.lost = False  # the chosen name went away, and nobody has shown yet to have seen that
        self._chosen = 0
        self._top = 0
        self._name_width = 0

    @property
    def chosen(self) -> Candidate | None:
        return self.rows[self._chosen] if self.rows else None

    def fill(self, rows: list[Candidate]) -> None:
        """Show what was asked for, with the first one chosen."""
        self.lost = False
        self._set(rows, 0)

    def update_rows(self, rows: list[Candidate]) -> None:
        """Show what the library has now, with the same name chosen."""
        before = self.chosen
        place = rows.index(before) if before in rows else None
        if place is None and before:  # its detail can be another one
            place = next((i for i, row in enumerate(rows) if row.text == before.text), None)
        if place is None:
            self.lost = True
        self._set(rows, place or 0)

    def take(self) -> Candidate | None:
        """The chosen one, to be inserted. None if it is `lost`, but only once."""
        if self.lost:
            self.lost = False
            return None
        return self.chosen

    def _set(self, rows: list[Candidate], chosen: int) -> None:
        self.rows, self._chosen = rows, chosen
        self._name_width = max((cell_len(_plain(row.text)) for row in rows), default=0)
        self.refresh()

    def move(self, by: int, around: bool = True) -> None:
        if self.rows:
            to, last = self._chosen + by, len(self.rows) - 1
            self._chosen = to % (last + 1) if around else max(0, min(to, last))
            self.refresh()

    def render(self) -> RenderResult:
        with guarded():
            return self._lines()
        return ""

    def _lines(self) -> Text:
        width, height = self.size
        if width < 3:
            return Text()
        self._top = max(self._chosen - height + 1, min(self._top, self._chosen, max(0, len(self.rows) - height)))
        name_width = min(self._name_width, width - 2)
        detail_width = width - name_width - 4
        lines = Text(no_wrap=True, end="")
        for i, row in enumerate(self.rows[self._top : self._top + height], self._top):
            line = Text(f" {_cell(row.text, name_width)}")
            if detail_width > 0:
                line.append(f"  {_cell(row.detail, detail_width)}")
            line.append(" " * (width - line.cell_len))
            if i == self._chosen:
                line.stylize(self.EDGE_STYLE, 0, 1)
                line.stylize(self.CHOSEN_STYLE, 1, len(line) - 1)
                line.stylize(self.EDGE_STYLE, len(line) - 1)
            else:
                line.stylize(self.ROW_STYLE)
            lines.append_text(line).append("\n" if i + 1 < self._top + height else "")
        return lines


class CompletionPopup(Names):
    """In reverse video, as the code behind it has the same background. The chosen row is not, but for its ends."""

    ROW_STYLE = Style(reverse=True)
    CHOSEN_STYLE = Style(bold=True)
    EDGE_STYLE = Style(bold=True, reverse=True)
    DEFAULT_CSS = """
    CompletionPopup { layer: popup; display: none; background: $background; color: $foreground; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._above: bool | None = None  # the cursor; it stays on one side as long as it is open

    def put(self, view: Region, cursor: Offset, word: int) -> bool:
        """Show it next to the cursor, inside `view`, with the names below the column `word`. False: no room."""
        rooms = {True: cursor.y - view.y, False: view.bottom - cursor.y - 1}
        wanted = min(len(self.rows), POPUP_ROWS)
        if self._above is None or not rooms[self._above]:
            self._above = rooms[False] < wanted and rooms[True] > rooms[False]
        height = min(wanted, rooms[self._above])
        if height <= 0 or view.width < 3:
            return False
        natural = self._name_width + 4 + max(cell_len(_plain(row.detail)) for row in self.rows)
        width = min(natural, POPUP_WIDTH, view.width)
        x = max(view.x, min(word - 1, view.right - width))
        self.styles.offset = x, cursor.y - height if self._above else cursor.y + 1
        self.styles.width, self.styles.height = width, height
        self.display = True
        return True

    def hide(self) -> None:
        self.display = False
        self._above = None


class CompletingArea(CodeArea):
    """A CodeArea that offers the names that begin, or go on, like the one that is being typed.

    Only typing opens the popup. It closes when the cursor leaves the word, and whenever the text changes in
    another way than by typing and Backspace. The owner must compose `popup`, on a layer of that name.
    """

    def __init__(self, text: str, library: Callable[[], Library]) -> None:
        self.popup = CompletionPopup()
        self._library = library
        self._known: Lists = ()  # what the popup's names are from
        self._word: Context | None = None  # the popup is open for this one
        self._start: Location = (0, 0)  # where it begins
        self._escaped: Location | None = None  # where the word begins for which it was closed with Escape
        self._editing = False
        super().__init__(text)

    # ---- what opens, changes and closes it -----------------------------------------------------

    async def _on_key(self, event: events.Key) -> None:
        # Textual calls TextArea's afterwards, which types the character.
        with guarded(asked=True):
            if self._takes(event.key):
                event.stop()
                event.prevent_default()

    def _takes(self, key: str) -> bool:
        if self._word:
            match key:
                case "up" | "down":
                    self.popup.move(-1 if key == "up" else 1)
                    return True
                case "tab":
                    self._accept()
                    return True
                case "escape":
                    self._escaped = self._start
                    self.close_popup()
                    return True
        elif key == "tab" and self.popup.lost:  # with the last of the names
            self.popup.lost = False
            return True
        elif key == "tab":
            self._replace_via_keyboard("  ", *self.selection)
            return True
        return False

    def _replace_via_keyboard(self, insert: str, start: Location, end: Location) -> EditResult | None:
        with self._edited(opens=True):
            return super()._replace_via_keyboard(insert, start, end)

    def action_delete_left(self) -> None:
        with self._edited(opens=False):
            super().action_delete_left()

    @contextmanager
    def _edited(self, opens: bool) -> Iterator[None]:
        """Around an edit that the popup follows."""
        self._editing = True
        try:
            yield
        finally:
            self._editing = False
        self._follow(opens)

    def edit(self, edit: Edit) -> EditResult:
        with self._closed_if_not_followed():
            return super().edit(edit)

    def undo(self) -> None:
        with self._closed_if_not_followed():
            super().undo()

    def redo(self) -> None:
        with self._closed_if_not_followed():
            super().redo()

    @contextmanager
    def _closed_if_not_followed(self) -> Iterator[None]:
        if self._editing:
            yield
            return
        self.close_popup()
        self._editing = True  # the cursor moves before the edit is complete
        try:
            yield
        finally:
            self._editing = False
        self._cursor_moved()

    def _set_document(self, text: str, language: str | None) -> None:
        self.close_popup()
        self._escaped = None
        super()._set_document(text, language)

    def watch_selection(self) -> None:
        if not self._editing:
            self._cursor_moved()

    def _cursor_moved(self) -> None:
        if self._word or self._escaped is not None or self.popup.lost:
            self._follow(opens=False)

    def on_blur(self) -> None:
        self.close_popup()

    def action_command(self, name: str) -> None:
        super().action_command(name)
        self.close_popup()

    def close_popup(self) -> None:
        self.popup.lost = False
        if self._word:
            self._word = None
            with guarded():
                self.popup.hide()

    # ---- the word ------------------------------------------------------------------------------

    def _follow(self, opens: bool) -> None:
        """The text or the cursor is another one. `opens`: something was typed."""
        done = False
        with guarded():
            word = self._word_at_cursor()
            row, column = self.cursor_location
            start = row, column - len(word.prefix) if word else column
            if word is None or start != self._escaped:
                self._escaped = None
            goes_on = self._word is not None and start == self._start
            if word and self._escaped is None and (opens or goes_on):
                if not goes_on:
                    self.close_popup()
                self._start = start
                self._offer(word)
                done = True
        if not done:
            self.close_popup()

    def _word_at_cursor(self) -> Context | None:
        if not self.selection.is_empty:
            return None
        # Only what `context_at` reads, the lines from the last blank one on: the whole text can be long.
        row, column = self.cursor_location
        lines = [self.document.get_line(row)[:column]]
        while row > 0 and (line := self.document.get_line(row - 1)).strip(" \t\v\f\r"):
            lines.append(line)
            row -= 1
        before = "\n".join(reversed(lines))
        word = context_at(before, len(before))
        return word if word and word.prefix else None

    def _offer(self, word: Context) -> None:
        names = self._names_for(word)
        if not names:
            self.close_popup()
            return
        self._word = word
        self.popup.fill(names)
        self._put_popup()

    def _names_for(self, word: Context) -> list[Candidate]:
        """None of them if the word is complete, and no other one begins or goes on like it."""
        library = self._library()
        self._known = lists_of(library)
        names = candidates(word, library)
        return [] if [name.text for name in names] == [word.prefix] else names

    def _accept(self) -> None:
        """Put the chosen name in place of the word, as one step for undo."""
        self.library_changed()
        word, name = self._word, self.popup.take()
        if not word or not name:
            return
        self.close_popup()
        row, column = self.cursor_location
        self._paste_over(name.text, self._start, (row, name_end(self.document.get_line(row), column, word.kind)))

    def library_changed(self) -> None:
        """To be called when it may have changed."""
        if not self._word or same_lists(self._known, lists_of(self._library())):
            return
        names = self._names_for(self._word)
        if names:
            self.popup.update_rows(names)
            self._put_popup()
        else:
            self.close_popup()
            self.popup.lost = True

    def insert_name(self, name: str, selection: Selection) -> None:
        """In place of what was selected, as one step for undo."""
        self._paste_over(name, *selection)

    # ---- where the popup is --------------------------------------------------------------------

    def _put_popup(self) -> None:
        assert self._word
        cursor = self.cursor_screen_offset
        if not self.popup.put(self.content_region, cursor, cursor.x - cell_len(self._word.prefix)):
            self.close_popup()

    @guarded()
    def _view_moved(self) -> None:
        if not self._word:
            return
        view = self.content_region
        if view.y <= self.cursor_screen_offset.y < view.bottom:
            self._put_popup()
        else:
            self.close_popup()

    def watch_scroll_x(self, old: float, new: float) -> None:
        super().watch_scroll_x(old, new)
        self._view_moved()

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        self._view_moved()

    def on_resize(self) -> None:
        self.call_after_refresh(self._view_moved)


type Lists = tuple[list[dict], ...]


def lists_of(library: Library) -> Lists:
    """The session never changes a list, but puts a new one in its place."""
    return library.instruments, library.synths, library.patches, library.functions


def same_lists(some: Lists, others: Lists) -> bool:
    return len(some) == len(others) and all(a is b for a, b in zip(some, others))
