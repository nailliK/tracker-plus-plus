# SPDX-License-Identifier: GPL-3.0-or-later
"""Which places in the document are lit, and until when. No screen and no clock of its own."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from tracker_live.document import Block

LEAST_MS = 80  # a shorter step could pass between two pictures

type _Place = tuple[int, int, int]  # index of the block, start and end within it


@dataclass
class _Light:
    until: float
    shown: bool = False  # at least once


class Lighting:
    """Places belong to a block, so they move with it. Times are seconds of any steady clock."""

    def __init__(self) -> None:
        self._lights: dict[_Place, _Light] = {}

    def __bool__(self) -> bool:
        return bool(self._lights)

    def add(self, spans: list[tuple[int, int, int]], blocks: list[Block], now: float) -> None:
        """Light (start, end, ms) in the document: what `Session.lit_spans` gives, and when it came."""
        for start, end, ms in spans:
            index = bisect_right(blocks, start, key=lambda b: b.start) - 1
            offset = blocks[index].start
            place = (index, start - offset, end - offset)
            until = now + ms / 1000
            if before := self._lights.get(place):
                until = max(until, before.until)
            self._lights[place] = _Light(until)

    def follow(self, moved: dict[int, int]) -> None:
        """After a change of the text: where each unchanged block is now. The others go dark."""
        self._lights = {(moved[i], a, z): light for (i, a, z), light in self._lights.items() if i in moved}

    def keep(self, sounds: Callable[[int], bool]) -> None:
        """Turn off the blocks, given by index, that don't sound any more."""
        self._lights = {place: light for place, light in self._lights.items() if sounds(place[0])}

    def spans(self, blocks: list[Block], now: float) -> list[tuple[int, int]]:
        """What to draw now. Each place is drawn for `LEAST_MS` from when it was first asked for here."""
        for light in self._lights.values():
            if not light.shown:
                light.shown = True
                light.until = max(light.until, now + LEAST_MS / 1000)
        self._lights = {place: light for place, light in self._lights.items() if light.until > now}
        return [(blocks[i].start + a, blocks[i].start + z) for i, a, z in self._lights]
