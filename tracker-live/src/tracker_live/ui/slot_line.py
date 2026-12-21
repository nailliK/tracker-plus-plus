# SPDX-License-Identifier: GPL-3.0-or-later
"""One line with the state of every pattern slot, for what is out of sight in the text."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple

from rich.cells import set_cell_size
from rich.text import Text
from textual.app import RenderResult
from textual.widget import Widget

from tracker_live.faults import guarded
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
UNAVAILABLE = Look("×", "", "default")  # the Tracker's project has no such track
SIGNS_EXPLAINED = "  ".join([*(f"{look.sign} {name}" for name, look in STATES.items()), f"{NOTHING.sign} nothing"])

UNKNOWN = "Slots: unknown"
MORE = "…"
# If there is little room.
LAST_TO_GO: list[SlotState] = ["error", "playing", "edited", "queued", "muted", None, "unavailable"]

LEAST_HEIGHT = 8  # of the window; in a lower one the text needs the line


def slot_line(states: Mapping[int, SlotState], width: int) -> Text:
    """`states`: of the slots that are known, in order.

    If they don't fit, those with nothing in them go. If that isn't enough, the line ends with `MORE`.
    """
    if not states:
        return Text(set_cell_size(UNKNOWN, min(width, len(UNKNOWN))))
    busy = [number for number, state in states.items() if state in STATES]
    for numbers in (states, busy):
        if numbers and len(line := _line_of(states, numbers)) <= width:
            return line
    kept = sorted(busy or states, key=lambda number: LAST_TO_GO.index(states[number]))
    while kept:
        line = _line_of(states, sorted(kept)).append(f" {MORE}")
        if len(line) <= width:
            return line
        kept.pop()
    return Text(MORE if width > 0 else "")


def _look(state: SlotState) -> Look:
    if state == "unavailable":
        return UNAVAILABLE
    return STATES[state] if state else NOTHING


def _line_of(states: Mapping[int, SlotState], numbers: Iterable[int]) -> Text:
    """Every character of it is one cell wide."""
    looks = ((number, _look(states[number])) for number in numbers)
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
        with guarded():
            return slot_line(self._states, self.size.width)
        return ""
