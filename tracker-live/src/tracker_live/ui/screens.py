# SPDX-License-Identifier: GPL-3.0-or-later
"""Questions and prompts on one line at the bottom, over the message line, and the help over everything."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.geometry import Region
from textual.screen import ModalScreen
from textual.widgets import Input, Static
from textual.widgets.input import Selection

from tracker_live.faults import Guarded
from tracker_live.ui.bindings import hand_on, run_bindings
from tracker_live.ui.cells import cut
from tracker_live.ui.slot_line import SIGNS_EXPLAINED

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

KEY_STYLE = Style(bold=True, underline=True)

HELP = [
    ("^E", "Evaluate the block under the cursor"),
    ("^A", "Evaluate all: the tempo, the synths, then the last block of each dN"),
    ("^T", "Mute / unmute the slot under the cursor"),
    ("^K", "Hush: stop everything now, no confirmation"),
    ("Tab", "Accept a completion, otherwise indent to the next tab stop"),
    ("^P", "Browse instruments and patches; Enter inserts the name"),
    ("^F", "Find; Enter goes to the next match"),
    ("^Z ^Y", "Undo / redo"),
    ("^C ^V ^U", "Copy / paste / cut (the line if nothing is selected)"),
    ("^O ^R", "Save / open"),
    ("^G", "Help"),
    ("^X", "Exit (^Q does the same)"),
    ("Slots", SIGNS_EXPLAINED),
]


class Over(Guarded, ModalScreen[str | None]):
    """Over the editor. Closes on Escape and ^C, and on ^X and ^Q, which the app hands on."""

    app: TrackerLiveApp

    BINDINGS = [Binding("escape,ctrl+c", "cancel", show=False, priority=True)]

    def __init__(self) -> None:
        super().__init__()
        self.answer: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()

    def action_cancel(self) -> None:
        """In the turn of what has the focus: after the keys before this one."""
        (self.focused or self).call_later(self.cancel)

    def cancel(self) -> None:
        self.close(None)

    def entered(self, text: str) -> None:
        """Enter in its line of text."""

    def close(self, answer: str | None) -> None:
        if self.app.screen is self:  # not twice
            self.answer.set_result(answer)
            self.dismiss()


class Bottom(Over):
    """One line, where the messages are."""

    DEFAULT_CSS = """
    Bottom { background: transparent; }
    Bottom > .line { dock: bottom; height: 1; margin-bottom: 1; padding: 0 1; background: $background; }
    Bottom Static { width: auto; height: 1; text-wrap: nowrap; }
    Bottom Input, Bottom Input:focus {
        width: 1fr; height: 1; border: none; padding: 0; background: $background; background-tint: transparent;
    }
    """


class PromptLine(Guarded, Input):
    """Pastes the first line of the system's clipboard. Every key has its effect before the next one."""

    DEFAULT_CSS = """
    PromptLine:ansi > .input--cursor { background: ansi_default; color: ansi_default; text-style: reverse; }
    PromptLine:ansi.-selecting > .input--cursor { text-style: not reverse bold underline; }
    PromptLine > .input--selection { background: ansi_default; color: ansi_default; text-style: reverse; }
    """

    def watch_selection(self, selection: Selection) -> None:
        self.set_class(not selection.is_empty, "-selecting")

    def on_resize(self) -> None:
        self._show_cursor()

    def _show_cursor(self) -> None:
        """It is at the end at first. Textual shows it only when it moves, and not for the first text there is."""
        self.scroll_to_region(Region(self._cursor_offset, 0, 1, 1), force=True, animate=False)

    async def _on_key(self, event: events.Key) -> None:
        if not hand_on(self, event) and await run_bindings(self, event):
            event.prevent_default()

    async def action_submit(self) -> None:
        """Enter: the screen is told within the key, so that a key after it goes where the answer leads."""
        self.screen.entered(self.value)

    def _on_paste(self, event: events.Paste) -> None:
        event.stop()
        event.prevent_default()
        self.paste(event.text)

    def action_paste(self) -> None:
        """The system's clipboard: the line goes where the cursor is when it comes."""
        self.app.paste_from_clipboard(self.paste)

    def paste(self, text: str) -> None:
        """Put the first line in place of the selection."""
        if line := _first_line(text):
            self.replace(line, *sorted(self.selection))
            self._show_cursor()


def _first_line(text: str) -> str:
    return next(iter(text.lstrip("\r\n").splitlines()), "")


class PromptScreen(Bottom):
    """Asks for a line of text."""

    def __init__(self, label: str, initial: str = "") -> None:
        super().__init__()
        self._label = label
        self._initial = initial

    def compose(self) -> ComposeResult:
        with Horizontal(classes="line"):
            yield Static(f"{self._label} ", markup=False)
            yield PromptLine(self._initial, select_on_focus=False, compact=True)

    def entered(self, text: str) -> None:
        self.close(text)


class FindScreen(PromptScreen):
    """Calls `search(text, again)` as the text changes, and with `again` on Enter. It returns a short note.

    Closes with the text, however it is closed. `last` is offered: typing replaces it.
    """

    def __init__(self, last: str, search: Callable[[str, bool], str]) -> None:
        super().__init__("Find:", last)
        self._search = search
        self._searched = last
        self._line = PromptLine(last, select_on_focus=True, compact=True)
        self._note = Static("", markup=False)

    def compose(self) -> ComposeResult:
        with Horizontal(classes="line"):
            yield Static(f"{self._label} ", markup=False)
            yield self._line
            yield self._note

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._look(event.value)  # each in turn: more may have been typed since

    def _look(self, text: str) -> None:
        if text != self._searched:
            self._searched = text
            self._find(False)

    def entered(self, text: str) -> None:
        self._searched = text
        self._find(True)

    def _find(self, again: bool) -> None:
        note = self._search(self._searched, again)
        self._note.update(f" {note}" if note else "")

    def cancel(self) -> None:
        self._look(self._line.value)  # the last key may not have been searched for yet
        self.close(self._line.value)


class HelpScreen(Over):
    """Every key, and the signs of the line of slots."""

    DEFAULT_CSS = """
    HelpScreen { background: $background; }
    HelpScreen Static { height: auto; padding: 0 1; }
    HelpScreen VerticalScroll {
        height: 1fr; border-top: solid $foreground; border-bottom: solid $foreground;
    }
    """
    BINDINGS = [Binding("ctrl+g", "cancel", show=False, priority=True)]

    def compose(self) -> ComposeResult:
        yield Static("Keys (^E is Ctrl and E)", markup=False)
        with VerticalScroll():
            yield Static("\n".join(f"{keys:<10}{action}" for keys, action in HELP), markup=False)
        yield Static("↑ ↓ Scroll   Esc, ^G or ^X Close   ^K Hush", markup=False)


class ChoiceScreen(Bottom):
    """Asks a question that one key answers: the first such letter in each choice's label."""

    def __init__(self, question: str, choices: list[tuple[str, str]]) -> None:
        super().__init__()
        self._question = question
        self._choices = choices
        self._seen = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="line"):
            yield Static(self._text(self.app.size.width - 2))

    def on_mount(self) -> None:
        self.call_after_refresh(self._is_seen)

    def _is_seen(self) -> None:
        self._seen = True

    def _text(self, width: int) -> Text:
        choices = Text(" / ").join(self._choice(key, label) for key, label in self._choices)
        room = width - choices.cell_len - 1
        question = cut(self._question, room) if room > 0 else self._question  # the choices must be seen
        return Text(question + " ").append_text(choices)

    @staticmethod
    def _choice(key: str, label: str) -> Text:
        text, place = Text(label), label.lower().find(key)
        text.stylize(KEY_STYLE, place, place + 1)
        return text

    def on_key(self, event: events.Key) -> None:
        event.stop()
        key = (event.character or "").lower()
        # What was typed before the question could be read isn't an answer.
        if self._seen and key in [k for k, _ in self._choices]:
            self.close(key)
