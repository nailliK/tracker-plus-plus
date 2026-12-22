# SPDX-License-Identifier: GPL-3.0-or-later
"""Which of the device's warnings get onto the message line. No screen."""

from __future__ import annotations

from collections.abc import Callable

from tracker_live.protocol import Message


class Notices:
    """Each warning is shown as it comes: the device repeats one, at most once a second, while its cause goes on.

    One about a synth without a patch is taken back when that synth is loaded. `show` puts a warning on the
    line, and says False if it can't: then it comes when the device repeats it.
    """

    def __init__(self, show: Callable[[str], bool], take_back: Callable[[str], None]) -> None:
        self._show = show
        self._take_back = take_back
        self._without_patch: dict[str, str] = {}  # what was shown of a synth without a patch, and its slot

    def on_event(self, m: Message) -> None:
        """Every event of the device, in order."""
        f = m.fields
        if m.name == "warn" and f.get("msg"):
            message = " ".join(f["msg"].split())
            if self._show(message) and f.get("code") == "nopatch" and (synth := f.get("synth")):
                self._without_patch[message] = synth
        elif m.name == "synth" and f.get("ok") == "1":
            for message, its_synth in list(self._without_patch.items()):
                if its_synth == f.get("slot"):
                    del self._without_patch[message]
                    self._take_back(message)

    def clear(self) -> None:
        """The connection was lost."""
        self._without_patch = {}
