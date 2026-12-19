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
from tracker_live.session import Marker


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
MORE = "…"
LAST_TO_GO: list[Marker | None] = ["error", "playing", "edited", "queued", "muted", None]  # if there is little room

LEAST_HEIGHT = 8  # of the window; in a lower one the text needs the line


def slot_line(states: Mapping[int, Marker | None], width: int) -> Text:
    """`states`: of the slots that are known, in order. None: there is nothing in it.

    If they don't fit, those with nothing in them go. If that isn't enough, the line ends with `MORE`.
    """
    if not states:
        return Text(set_cell_size(UNKNOWN, min(width, len(UNKNOWN))))
    busy = [number for number, state in states.items() if state]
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


def _line_of(states: Mapping[int, Marker | None], numbers: Iterable[int]) -> Text:
    """Every character of it is one cell wide."""
    looks = ((number, STATES[state] if (state := states[number]) else NOTHING) for number in numbers)
    return Text(" ", no_wrap=True).join(Text(f"{number}{look.sign}", look.colour) for number, look in looks)


class SlotLine(Widget, can_focus=False):
    """Is drawn again only if a state has changed."""

    ALLOW_SELECT = False
    DEFAULT_CSS = "SlotLine { height: 1; padding: 0 1; }"

    def __init__(self) -> None:
        super().__init__()
        self._states: dict[int, Marker | None] = {}

    def show(self, states: dict[int, Marker | None]) -> None:
        if states != self._states:
            self._states = states
            self.refresh()

    def render(self) -> RenderResult:
        with guarded():
            return slot_line(self._states, self.size.width)
        return ""
