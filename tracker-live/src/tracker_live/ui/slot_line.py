# SPDX-License-Identifier: GPL-3.0-or-later
"""One line with the state of every pattern slot, for what is out of sight in the text."""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

from rich.text import Text
from textual.app import RenderResult
from textual.widget import Widget

from tracker_live.session import Marker, SlotState


class Look(NamedTuple):
    sign: str  # in the line
    marker: str  # beside the code
    colour: str  # of both


STATES: dict[Marker, Look] = {
    "playing": Look("▶", "▶ playing", "green"),
    "queued": Look("…", "… queued", "cyan"),
    "edited": Look("●", "● edited", "yellow"),
    "muted": Look("■", "muted", "default"),
    "error": Look("!", "error", "red"),
}
NOTHING = Look("·", "", "default")
SIGNS_EXPLAINED = "  ".join([*(f"{look.sign} {name}" for name, look in STATES.items()), f"{NOTHING.sign} nothing"])

UNKNOWN = "Slots: unknown"


def slot_line(states: Mapping[int, SlotState]) -> Text:
    """`states`: of the slots that are known, in order. Those that the project has no track for are left out."""
    looks = [(number, STATES.get(state, NOTHING)) for number, state in states.items() if state != "unavailable"]
    if not looks:
        return Text(UNKNOWN, no_wrap=True)
    return Text(" ", no_wrap=True).join(Text(f"{number}{look.sign}", look.colour) for number, look in looks)


class SlotLine(Widget, can_focus=False):
    """Is drawn again only if a state has changed."""

    ALLOW_SELECT = False
    DEFAULT_CSS = "SlotLine { height: 1; padding: 0 1; }"

    def __init__(self) -> None:
        super().__init__()
        self._states: dict[int, SlotState] = {}

    def show(self, states: dict[int, SlotState]) -> None:
        if states != self._states:
            self._states = states
            self.refresh()

    def render(self) -> RenderResult:
        return slot_line(self._states)
