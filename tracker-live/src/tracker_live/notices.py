# SPDX-License-Identifier: GPL-3.0-or-later
"""Which of the device's warnings get onto the message line, and when."""

from __future__ import annotations

import time
from collections.abc import Callable

from rich.cells import cell_len, set_cell_size

from tracker_live.protocol import Message

READING_TIME = 2.0  # seconds on the line until a warning counts as seen
SEPARATOR = " · "

type _Place = tuple[str, str | None]  # ("pattern" or "synth", slot), or ("", None) without a slot
type _Warning = tuple[str, _Place, str, str | None]  # code, place, message, the synth that has no patch

_ANYWHERE: _Place = ("", None)


class Notices:
    """The device repeats a warning as long as its cause goes on. Each is shown until it was seen once.

    One about a synth without a patch goes when the patch is loaded, as the notes start then.

    It can be shown again when what its slot was last given plays or is loaded (any slot's, if it names
    none), and after `clear`. Warnings that come together, or soon after each other, share the line. One
    that had no room, or was replaced before it could be read, comes back when the device repeats it.

    None replaces an error that `error_stands`: they are held back until `check` finds the error gone, or
    dropped if something else is shown first. `superseded` must be called for everything on the line.
    """

    def __init__(
        self,
        show: Callable[[str], None],
        error_stands: Callable[[], bool],
        width: Callable[[], int],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._show = show
        self._error_stands = error_stands
        self._width = width  # of the line, in cells
        self._clock = clock
        self._on_line: dict[_Warning, float] = {}  # with room, and since when
        self._shown: dict[_Warning, bool] = {}  # was on the line before; whether long enough to be seen
        self._held: list[_Warning] = []
        self._starting: set[_Place] = set()  # an older version still plays there, and may still warn

    def on_event(self, m: Message) -> None:
        """Every event of the device, in order."""
        f = m.fields
        if m.name == "warn" and f.get("msg"):
            self._warn(f)
        elif m.name == "slot":
            place = ("pattern", f.get("slot"))
            waits = f.get("next", "").strip("0") != ""
            if waits and f.get("state") == "playing":
                self._starting.add(place)
            elif waits or place in self._starting:
                self._starting.discard(place)
                self._evaluated(place)
        elif m.name == "synth" and f.get("ok") == "1":
            self._evaluated(("synth", f.get("slot")))
            self._has_a_patch(f.get("slot"))

    def check(self) -> None:
        """To be called when an error's mark may have gone."""
        if self._held and not self._error_stands():
            self._present(self._held)

    def superseded(self) -> None:
        """The message line gets something else now."""
        now = self._clock()
        for warning, since in self._on_line.items():
            self._shown[warning] = now - since >= READING_TIME
        self._on_line = {}
        self._held = []

    def clear(self) -> None:
        """The connection was lost."""
        self._on_line = {}
        self._shown = {}
        self._held = []
        self._starting = set()

    def _warn(self, f: dict[str, str]) -> None:
        code, slot = f.get("code", ""), f.get("slot")
        kind = "synth" if code == "voices" else "pattern"
        place = _ANYWHERE if slot is None else (kind, slot)
        warning = (code, place, " ".join(f["msg"].split()), f.get("synth"))
        if warning in self._on_line or warning in self._held:
            return
        if warning in self._shown and (self._shown[warning] or place in self._starting):
            return
        if self._error_stands():
            self._held.append(warning)
            return
        now = self._clock()
        self._present([*(w for w, since in self._on_line.items() if now - since < READING_TIME), warning])

    def _present(self, warnings: list[_Warning]) -> None:
        now, before = self._clock(), self._on_line
        messages = list(dict.fromkeys(message for _, _, message, _ in warnings))  # two patterns can have the same
        text, room_for = _fit(messages, self._width())
        self._show(text)  # calls `superseded`
        self._on_line = {w: before.get(w, now) for w in warnings if w[2] in messages[:room_for]}

    def _has_a_patch(self, synth: str | None) -> None:
        def stays(warning: _Warning) -> bool:
            return synth is None or warning[3] != synth

        self._held = [w for w in self._held if stays(w)]
        rest = [w for w in self._on_line if stays(w)]
        if rest and len(rest) < len(self._on_line):
            self._present(rest)
        elif len(rest) < len(self._on_line):
            self._show("")
        self._shown = {w: seen for w, seen in self._shown.items() if stays(w)}

    def _evaluated(self, place: _Place) -> None:
        self._shown = {w: seen for w, seen in self._shown.items() if w[1] not in (place, _ANYWHERE)}


def _fit(messages: list[str], width: int) -> tuple[str, int]:
    """One line of at most `width` cells, and how many messages have room. The first counts even if cut."""
    text = SEPARATOR.join(messages)
    if not width or cell_len(text) <= width:  # 0: there is no screen yet
        return text, len(messages)
    count = 1
    while cell_len(SEPARATOR.join(messages[: count + 1])) < width:
        count += 1
    return set_cell_size(text, width - 1).rstrip() + "…", count
