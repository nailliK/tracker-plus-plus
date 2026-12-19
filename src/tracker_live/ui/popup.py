# SPDX-License-Identifier: GPL-3.0-or-later
"""The names of the library: in a popup while one is typed, and all of them in the browser.

The popup has no focus and gets no keys. `CompletingArea`, the editor, has both, and does all that the popup
needs at once, within the key press: the next key, such as Tab, can already be waiting.

The library can change at any time. Both show the new one then, and insert only a name that was on the screen.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

from rich.cells import cell_len, set_cell_size
from rich.text import Text
from textual import events
from textual.app import ComposeResult, RenderResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.document._document import EditResult, Location
from textual.document._edit import Edit
from textual.geometry import Offset, Region
from textual.widget import Widget
from textual.widgets import Input, Static
from textual.widgets.text_area import Selection

from tracker_live.complete import Candidate, Context, candidates, context_at, name_end, on_synth_line
from tracker_live.faults import guarded
from tracker_live.session import Library
from tracker_live.ui.code_area import CodeArea
from tracker_live.ui.screens import Over, PromptLine

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

POPUP_ROWS = 8
POPUP_WIDTH = 60


def _plain(text: str) -> str:
    """As it can be drawn. It comes from the Tracker, and could have anything in it."""
    return text if text.isprintable() else "".join(c if c.isprintable() else "·" for c in text)


def _cell(text: str, width: int) -> str:
    """Exactly this wide."""
    text = _plain(text)
    return set_cell_size(text, width) if cell_len(text) <= width else set_cell_size(text, width - 1) + "…"


class _Names(Widget, can_focus=False):
    """Names with their details, one of them chosen. Scrolls so that this one is seen."""

    ALLOW_SELECT = False
    COMPONENT_CLASSES = {"names--chosen", "names--detail"}
    DEFAULT_CSS = """
    _Names > .names--chosen { background: $primary; color: $text; text-style: bold; }
    _Names > .names--detail { color: $text-muted; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Candidate] = []
        self._chosen = 0
        self._top = 0
        self._name_width = 0

    @property
    def chosen(self) -> Candidate | None:
        return self.rows[self._chosen] if self.rows else None

    def fill(self, rows: list[Candidate], chosen: Candidate | None = None) -> None:
        """Show these, with `chosen` chosen if it is still there, else the first."""
        self.rows = rows
        self._chosen = rows.index(chosen) if chosen in rows else 0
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
        detail_style = self.get_component_rich_style("names--detail", partial=True)
        lines = Text(no_wrap=True, end="")
        for i, row in enumerate(self.rows[self._top : self._top + height], self._top):
            line = Text(f" {_cell(row.text, name_width)}")
            if detail_width > 0:
                line.append(f"  {_cell(row.detail, detail_width)}", detail_style)
            line.append(" " * (width - line.cell_len))
            if i == self._chosen:
                line.stylize(self.get_component_rich_style("names--chosen"))
            lines.append_text(line).append("\n" if i + 1 < self._top + height else "")
        return lines


class CompletionPopup(_Names):
    DEFAULT_CSS = """
    CompletionPopup { layer: popup; display: none; background: $panel; color: $foreground; }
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
        self._known: _Lists = ()  # what the popup's names are from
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

    def _set_document(self, text: str, language: str | None) -> None:
        self.close_popup()
        self._escaped = None
        super()._set_document(text, language)

    def watch_selection(self) -> None:
        if not self._editing and (self._word or self._escaped is not None):
            self._follow(opens=False)

    def on_blur(self) -> None:
        self.close_popup()

    def action_command(self, name: str) -> None:
        super().action_command(name)
        self.close_popup()

    def close_popup(self) -> None:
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

    def _offer(self, word: Context, chosen: Candidate | None = None) -> None:
        library = self._library()
        names = candidates(word, library)
        if not names or [name.text for name in names] == [word.prefix]:
            self.close_popup()
            return
        self._word, self._known = word, _lists(library)
        self.popup.fill(names, chosen)
        self._put_popup()

    def _accept(self) -> None:
        """Put the chosen name in place of the word, as one step for undo."""
        seen = self.popup.chosen
        self.library_changed()
        word = self._word
        if not word or not seen or self.popup.chosen != seen:
            return
        self.close_popup()
        row, column = self.cursor_location
        self._paste_over(seen.text, self._start, (row, name_end(self.document.get_line(row), column, word.kind)))

    def library_changed(self) -> None:
        """To be called when it may have changed."""
        if self._word and not _same(self._known, _lists(self._library())):
            self._offer(self._word, self.popup.chosen)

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


type _Lists = tuple[list[dict], ...]


def _lists(library: Library) -> _Lists:
    """The session never changes a list, but puts a new one in its place."""
    return library.instruments, library.synths, library.patches, library.functions


def _same(some: _Lists, others: _Lists) -> bool:
    return len(some) == len(others) and all(a is b for a, b in zip(some, others))


# ---- the browser -------------------------------------------------------------------------------


class _Filter(PromptLine):
    """Hands on the keys for the list, and those of the editor's commands."""

    BINDINGS = [
        Binding("up", "screen.move(-1)"),
        Binding("down", "screen.move(1)"),
        Binding("pageup", "screen.page(-1)"),
        Binding("pagedown", "screen.page(1)"),
        Binding("ctrl+e", "screen.command('eval')"),
        Binding("ctrl+a", "screen.command('eval_all')"),
        Binding("ctrl+t", "screen.command('mute')"),
        Binding("ctrl+f", "screen.leave_for('find')"),
        Binding("ctrl+o", "screen.leave_for('save')"),
        Binding("ctrl+r", "screen.leave_for('open')"),
        Binding("ctrl+g", "screen.leave_for('help')"),
    ]


class BrowserScreen(Over):
    """Every instrument and patch, or only the patches. Closes with the chosen name.

    It lies over the text only: the Tracker's state and the messages stay in sight.
    """

    app: TrackerLiveApp

    DEFAULT_CSS = """
    BrowserScreen { background: transparent; }
    BrowserScreen Vertical {
        margin: 1 0 2 0; background: $background;
        border-top: solid $foreground 40%; border-bottom: solid $foreground 40%;
        border-subtitle-color: $text-muted;
    }
    BrowserScreen Horizontal { height: 1; padding: 0 1; }
    BrowserScreen Static { width: auto; height: 1; }
    BrowserScreen Input, BrowserScreen Input:focus {
        width: 1fr; height: 1; border: none; padding: 0; background: $background; background-tint: transparent;
    }
    BrowserScreen _Names { height: 1fr; }
    """
    BINDINGS = [Binding("ctrl+p", "cancel", show=False, priority=True)]

    def __init__(self, library: Library, only_patches: bool = False) -> None:
        super().__init__()
        self._library = library
        self._known: _Lists = ()
        self._only_patches = only_patches
        self._typed = ""
        self._line = _Filter(compact=True)
        self._note = Static("", markup=False)
        self._names = _Names()

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_subtitle = "Enter Insert  ↑↓ Choose  Esc Close"
            with Horizontal():
                yield Static("Insert: ", markup=False)
                yield self._line
                yield self._note
            yield self._names

    def on_mount(self) -> None:
        with guarded():
            self._fill()

    def _fill(self, chosen: Candidate | None = None) -> None:
        self._known = _lists(self._library)
        names = self._matching()
        self._names.fill(names, chosen)
        self._note.update("" if names else " No match")

    def _matching(self) -> list[Candidate]:
        typed = "_".join(self._typed.lower().split())  # as the Tracker makes names
        if self._only_patches:
            return candidates(Context("patch", typed, 0), self._library, sys.maxsize)
        only_instruments = Library(instruments=self._library.instruments)
        instruments = candidates(Context("sound", typed, 0), only_instruments, sys.maxsize)
        # `engine/name` is for synth lines. In a pattern, a patch has its name only.
        patches = [
            replace(patch, text=patch.text.rpartition("/")[2])
            for patch in candidates(Context("patch", "", 0), self._library, sys.maxsize)
        ]
        found = [patch for patch in patches if typed in patch.text.lower()]
        return instruments + sorted(found, key=lambda patch: not patch.text.lower().startswith(typed))

    def library_changed(self) -> None:
        """To be called when it may have changed."""
        if not _same(self._known, _lists(self._library)):
            self._fill(self._names.chosen)

    @guarded()
    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._look(self._line.value)

    def _look(self, typed: str) -> None:
        if typed != self._typed:
            self._typed = typed
            self._fill()

    @guarded()
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._look(event.value)
        seen = self._names.chosen
        self.library_changed()
        if seen and self._names.chosen == seen:
            self.close(seen.text)

    def action_move(self, by: int) -> None:
        self._look(self._line.value)  # the last key may not have been seen yet
        self._names.move(by)

    def action_page(self, by: int) -> None:
        self._look(self._line.value)
        self._names.move(by * max(1, self._names.size.height - 1), around=False)

    def action_command(self, name: str) -> None:
        """Runs in the text below."""
        self.app.run_command(name)

    def action_leave_for(self, name: str) -> None:
        """Asks something itself, so this must be closed."""
        self.close(None)
        self.app.run_command(name)


class Browsing:
    def __init__(self, app: TrackerLiveApp, area: CompletingArea) -> None:
        self._app = app
        self._area = area
        self._screen: BrowserScreen | None = None

    async def ask(self) -> None:
        area, library, document = self._area, self._app.session.library, self._app.filing.doc
        text, selection = area.text, area.selection
        only_patches = on_synth_line(text, area.location_to_offset(area.cursor_location))
        if not library.patches and (only_patches or not library.instruments):
            what = "patches" if only_patches else "instruments or patches"
            self._app.show(f"No {what} are known: the Tracker lists them")
            return
        self._screen = BrowserScreen(library, only_patches)
        try:
            name = await self._app.filing.ask(self._screen)
        finally:
            self._screen = None
        if name is None:
            return
        if self._app.filing.doc is not document or area.text != text:
            self._app.show(f"{name} was not inserted: the text has changed meanwhile", error=True)
            return
        area.insert_name(name, selection)

    def library_changed(self) -> None:
        if self._screen and self._screen.is_mounted:
            self._screen.library_changed()
