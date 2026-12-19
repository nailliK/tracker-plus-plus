# SPDX-License-Identifier: GPL-3.0-or-later
"""Questions and prompts on one line at the bottom, over the message line. The code stays in sight."""

from __future__ import annotations

from rich.cells import cell_len, set_cell_size
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from tracker_live.faults import guarded

KEY_STYLE = Style(bold=True, underline=True)


class Bottom(ModalScreen[str | None]):
    """Closes with None on Escape and ^C, and on ^X, which the app hands on."""

    DEFAULT_CSS = """
    Bottom { background: transparent; }
    Bottom > .line { dock: bottom; height: 1; margin-bottom: 1; padding: 0 1; background: $background; }
    Bottom Static { width: auto; height: 1; text-wrap: nowrap; }
    Bottom Input, Bottom Input:focus {
        width: 1fr; height: 1; border: none; padding: 0; background: $background; background-tint: transparent;
    }
    """
    BINDINGS = [Binding("escape,ctrl+c", "cancel", show=False, priority=True)]

    def action_cancel(self) -> None:
        with guarded():
            self.close(None)

    def close(self, answer: str | None) -> None:
        if self.app.screen is self:  # not twice
            self.dismiss(answer)


class _Line(Input):
    """Pastes the first line of the system's clipboard."""

    def _on_paste(self, event: events.Paste) -> None:
        event.stop()
        event.prevent_default()
        with guarded(asked=True):
            self.paste(event.text)

    def action_paste(self) -> None:
        with guarded(asked=True):
            self.app.paste_from_clipboard(self.paste)

    def paste(self, text: str) -> None:
        line = text.lstrip("\r\n").splitlines()
        if line and self.is_attached:
            self.replace(line[0], *sorted(self.selection))


class PromptScreen(Bottom):
    """Asks for a line of text."""

    def __init__(self, label: str, initial: str = "") -> None:
        super().__init__()
        self._label = label
        self._initial = initial

    def compose(self) -> ComposeResult:
        with Horizontal(classes="line"):
            yield Static(f"{self._label} ", markup=False)
            yield _Line(self._initial, select_on_focus=False, compact=True)

    @guarded()
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.close(event.value)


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
