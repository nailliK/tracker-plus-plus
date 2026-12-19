# SPDX-License-Identifier: GPL-3.0-or-later
"""Questions and prompts on one line at the bottom, over the message line, and the help over everything."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from itertools import takewhile
from typing import TYPE_CHECKING, ClassVar
from weakref import WeakSet

from rich.cells import cell_len, set_cell_size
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

from tracker_live.faults import guarded
from tracker_live.ui.bindings import run_bindings
from tracker_live.ui.code_area import Place
from tracker_live.ui.slot_line import SIGNS_EXPLAINED

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

PATIENCE = 0.5  # seconds that closing waits for the keys before it

CANCELS = ("escape", "ctrl+c", "ctrl+x", "ctrl+q")  # close whatever is over the editor

PASTE_TOO_LATE = "Not pasted: the clipboard came too late"

KEY_STYLE = Style(bold=True, underline=True)

HELP = [
    ("^E", "Evaluate the block under the cursor"),
    ("^A", "Evaluate all: the tempo, the synths, then the last block of each dN"),
    ("^T", "Mute / unmute the slot under the cursor"),
    ("^K", "Hush: stop everything now, no confirmation"),
    ("Tab", "Accept a completion, otherwise insert two spaces"),
    ("^P", "Browse instruments and patches; Enter inserts the name"),
    ("^F", "Find; Enter goes to the next match"),
    ("^Z ^Y", "Undo / redo"),
    ("^C ^V ^U", "Copy / paste / cut (the line if nothing is selected)"),
    ("^O ^R", "Save / open"),
    ("^G", "Help"),
    ("^X", "Exit (^Q does the same)"),
    ("Slots", SIGNS_EXPLAINED),
]


class Over(ModalScreen[str | None]):
    """Over the editor. Closes on Escape and ^C, and on ^X and ^Q, which the app hands on."""

    CLOSES_ON: ClassVar[tuple[str, ...]] = ("enter",)  # besides `CANCELS`
    app: TrackerLiveApp

    BINDINGS = [Binding("escape,ctrl+c", "cancel", show=False, priority=True)]

    def can_close_on(self, key: str) -> bool:
        """Whether the keys behind this one may be for something else."""
        return key in CANCELS or key in self.CLOSES_ON

    def on_screen_resume(self) -> None:
        self.call_later(guarded()(self.app.keys.ready), self)  # when it has the focus

    async def action_cancel(self) -> None:
        with guarded():
            await self.keys_done()
        with guarded():
            self.cancel()

    async def keys_done(self) -> None:
        """Returns when the keys before this one have had their effect."""
        line = self.focused
        # What a key causes goes from the widget up to the screen, as messages.
        way = [line, *takewhile(lambda n: n is not self, line.ancestors_with_self)] if line else []
        with suppress(TimeoutError):
            async with asyncio.timeout(PATIENCE):
                for widget in [*way, self]:
                    done = asyncio.Event()
                    if widget.call_later(done.set):
                        await done.wait()

    def cancel(self) -> None:
        self.close(None)

    def close(self, answer: str | None) -> None:
        if self.app.screen is self:  # not twice
            self.dismiss(answer)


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


class PromptLine(Input):
    """Pastes the first line of the system's clipboard. Every key has its effect before the next one."""

    DEFAULT_CSS = """
    PromptLine:ansi > .input--cursor { background: ansi_default; color: ansi_default; text-style: reverse; }
    PromptLine:ansi.-selecting > .input--cursor { text-style: not reverse bold underline; }
    PromptLine > .input--selection { background: ansi_default; color: ansi_default; text-style: reverse; }
    """

    def __init__(self, value: str = "", **kwargs) -> None:
        self._places: WeakSet[Place] = WeakSet()  # they follow the edits
        self._value_followed = value  # after the last edit that they know of
        super().__init__(value, **kwargs)

    @guarded()
    def watch_selection(self, selection: Selection) -> None:
        self.set_class(not selection.is_empty, "-selecting")

    @guarded()
    def on_resize(self) -> None:
        self._show_cursor()

    def _show_cursor(self) -> None:
        """It is at the end at first. Textual shows it only when it moves, and not for the first text there is."""
        self.scroll_to_region(Region(self._cursor_offset, 0, 1, 1), force=True, animate=False)

    async def _on_key(self, event: events.Key) -> None:
        if await run_bindings(self, event):
            event.prevent_default()

    def _on_paste(self, event: events.Paste) -> None:
        event.stop()
        event.prevent_default()
        with guarded(asked=True):
            self.paste(event.text)

    def action_paste(self) -> None:
        with guarded(asked=True):
            start, end = sorted(self.selection)
            place = Place((0, start), (0, end), self.selection)
            self._forget_places_if_lost()
            self._places.add(place)
            self.app.paste_from_clipboard(partial(self._paste_at, place))

    def paste(self, text: str) -> None:
        """Put the first line in place of the selection."""
        if line := _first_line(text):
            self.replace(line, *sorted(self.selection))
            self._show_cursor()

    # As `CodeArea.paste_at`, but what can't be followed is refused.

    def _forget_places_if_lost(self) -> None:
        """Every edit of Input's goes through `replace`. If one didn't, nobody knows where the places are."""
        if self.value != self._value_followed:
            self._places = WeakSet()
            self._value_followed = self.value

    def replace(self, text: str, start: int, end: int) -> None:
        self._forget_places_if_lost()
        start, end = sorted((max(0, start), min(len(self.value), end)))
        super().replace(text, start, end)
        self._value_followed = self.value
        for place in self._places:
            place.follow((0, start), (0, end), (0, start + len(text)))

    def _paste_at(self, place: Place, text: str) -> None:
        """`paste` as it would have been at the moment of `place`. Nothing typed or selected since is replaced."""
        self._forget_places_if_lost()
        (_, start), (_, end) = place.start, place.end
        first, last = sorted(self.selection)
        same = place.untouched and self.selection == place.selection
        selected_since = not same and max(first, start) < min(last, end)
        if not self.is_attached or place not in self._places or selected_since:
            self.app.show(PASTE_TOO_LATE, error=True)
        elif same:
            self.paste(text)
        elif line := _first_line(text):
            by = len(line) - (end - start)
            empty = self.selection.is_empty

            def moved(at: int) -> int:
                """Behind the text if it was right at the place, unless it is the end of a selection."""
                return at + by if at >= end and (empty or at > start or at == first) else min(at, start)

            selection = Selection(*map(moved, self.selection))
            self.replace(line, start, end)
            self.selection = selection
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

    @guarded()
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.entered(event.value)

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

    @guarded()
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
        with guarded():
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
    CLOSES_ON = ("ctrl+g",)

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

    def can_close_on(self, key: str) -> bool:
        return True

    def on_mount(self) -> None:
        self.call_after_refresh(self._is_seen)

    def _is_seen(self) -> None:
        self._seen = True

    def _text(self, width: int) -> Text:
        choices = Text(" / ").join(self._choice(key, label) for key, label in self._choices)
        question, room = self._question, width - choices.cell_len - 1
        if cell_len(question) > room > 0:  # the choices must be seen
            question = set_cell_size(question, room - 1) + "…"
        return Text(question + " ").append_text(choices)

    @staticmethod
    def _choice(key: str, label: str) -> Text:
        text, place = Text(label), label.lower().find(key)
        text.stylize(KEY_STYLE, place, place + 1)
        return text

    @guarded()
    def on_key(self, event: events.Key) -> None:
        event.stop()
        key = (event.character or "").lower()
        # What was typed before the question could be read isn't an answer.
        if self._seen and key in [k for k, _ in self._choices]:
            self.close(key)
