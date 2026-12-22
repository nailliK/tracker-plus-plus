# SPDX-License-Identifier: GPL-3.0-or-later
"""Which of the device's warnings get onto the message line. No screen."""

from __future__ import annotations

import time
from collections.abc import Callable

from tracker_live.protocol import Message

AGAIN = 5.0  # seconds until a warning that the device repeats is shown again

type _Place = tuple[str, str | None]  # ("pattern" or "synth", slot), or ("", None) without a slot
type _Warning = tuple[str, _Place, str]  # code, place, message

_ANYWHERE: _Place = ("", None)


class Notices:
    """The device repeats a warning as long as its cause goes on, once a second: it is shown every `AGAIN` seconds.

    It is shown at once when its slot gets a pattern, or another version plays there, or a synth is loaded
    there (in any slot, if it names none), and after `clear`. One about a synth without a patch is taken back
    when that synth is loaded. `show` puts a warning on the line, and says False if it can't: then it comes
    when the device repeats it.
    """

    def __init__(
        self,
        show: Callable[[str], bool],
        take_back: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._show = show
        self._take_back = take_back
        self._clock = clock
        self._shown: dict[_Warning, float] = {}  # when
        self._slots: dict[str | None, tuple[str | None, str]] = {}  # what plays and waits in each
        self._without_patch: dict[str, str] = {}  # what was shown of a synth without a patch, and its slot

    def on_event(self, m: Message) -> None:
        """Every event of the device, in order."""
        f = m.fields
        if m.name == "warn" and f.get("msg"):
            code, slot = f.get("code", ""), f.get("slot")
            place = _ANYWHERE if slot is None else ("synth" if code == "voices" else "pattern", slot)
            warning = (code, place, " ".join(f["msg"].split()))
            now = self._clock()
            if now - self._shown.get(warning, -AGAIN) >= AGAIN and self._show(warning[2]):
                self._shown[warning] = now
                if code == "nopatch" and (synth := f.get("synth")):
                    self._without_patch[warning[2]] = synth
        elif m.name == "slot":
            slot, playing, waiting = f.get("slot"), f.get("hash"), f.get("next", "")
            waiting = waiting if waiting.strip("0") else ""
            played, waited = self._slots.get(slot, (playing, waiting))
            self._slots[slot] = playing, waiting
            # A version was evaluated into the slot, or one plays that was never seen waiting.
            if (waiting and waiting != waited) or (playing != played and playing != waited):
                self._forget(("pattern", slot))
        elif m.name == "synth" and f.get("ok") == "1":
            synth = f.get("slot")
            for message, its_synth in list(self._without_patch.items()):
                if its_synth == synth:
                    del self._without_patch[message]
                    self._shown = {w: t for w, t in self._shown.items() if w[2] != message}
                    self._take_back(message)
            self._forget(("synth", synth))

    def clear(self) -> None:
        """The connection was lost."""
        self._shown = {}
        self._slots = {}
        self._without_patch = {}

    def _forget(self, place: _Place) -> None:
        self._shown = {w: t for w, t in self._shown.items() if w[1] not in (place, _ANYWHERE)}
