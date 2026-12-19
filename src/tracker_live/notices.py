# SPDX-License-Identifier: GPL-3.0-or-later
"""Which of the device's warnings get onto the message line, and when."""

from __future__ import annotations

from collections.abc import Callable

from tracker_live.protocol import Message

type _Place = tuple[str, str | None]  # ("pattern" or "synth", slot), or ("", None) without a slot
type _Warning = tuple[str, _Place, str]  # code, place, message

_ANYWHERE: _Place = ("", None)


class Notices:
    """The device repeats a warning as long as its cause goes on. Each is shown once.

    It can be shown again when what its slot was last given plays or is loaded (any slot's, if it names
    none), and after `clear`. It never replaces an error that `error_stands`: it is held back until `check`
    finds the error gone, or dropped, still unseen, if something else is shown first (`superseded`).
    """

    def __init__(self, show: Callable[[str], None], error_stands: Callable[[], bool]) -> None:
        self._show = show
        self._error_stands = error_stands
        self._seen: set[_Warning] = set()
        self._held: _Warning | None = None  # the newest one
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

    def check(self) -> None:
        """To be called when an error's mark may have gone."""
        if self._held and not self._error_stands():
            self._present(self._held)

    def superseded(self) -> None:
        """Something else is on the message line now."""
        self._held = None

    def clear(self) -> None:
        """The connection was lost."""
        self._seen.clear()
        self._starting.clear()
        self._held = None

    def _warn(self, f: dict[str, str]) -> None:
        code, slot = f.get("code", ""), f.get("slot")
        kind = "synth" if code == "voices" else "pattern"
        warning = (code, _ANYWHERE if slot is None else (kind, slot), f["msg"])
        if warning in self._seen:
            return
        if self._error_stands():
            self._held = warning
        else:
            self._present(warning)

    def _present(self, warning: _Warning) -> None:
        self._held = None
        self._seen.add(warning)
        self._show(warning[2])

    def _evaluated(self, place: _Place) -> None:
        self._seen = {w for w in self._seen if w[1] not in (place, _ANYWHERE)}
