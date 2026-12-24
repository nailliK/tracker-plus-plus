# SPDX-License-Identifier: GPL-3.0-or-later
"""Which of the device's warnings get onto the message line. No screen."""

from __future__ import annotations

from collections.abc import Callable

from tracker_live.protocol import Message


class Notices:
    """Each warning is shown as it comes: the device repeats one, at most once a second, while its cause goes on.

    One about a synth without a patch, or with too few voices, is taken back when that synth is loaded. Too few
    voices also when the project's synths change, as when Polyphony is turned on the Tracker: if they are still
    too few, the device repeats it. `show` puts a warning on the line, and says False if it can't: then it comes
    when the device repeats it.
    """

    def __init__(self, show: Callable[[str], bool], take_back: Callable[[str], None]) -> None:
        self._show = show
        self._take_back = take_back
        self._without_patch: dict[str, str] = {}  # what was shown of a synth without a patch, and its slot
        self._few_voices: dict[str, str] = {}  # the same of one that ran out of voices

    def on_event(self, m: Message) -> None:
        """Every event of the device, in order."""
        f = m.fields
        if m.name == "warn" and f.get("msg"):
            message = " ".join(f["msg"].split())
            if not self._show(message):
                return
            if f.get("code") == "nopatch" and (synth := f.get("synth")):
                self._without_patch[message] = synth
            elif f.get("code") == "voices" and (synth := f.get("slot")):
                self._few_voices[message] = synth
        elif m.name == "synth" and f.get("ok") == "1":
            for shown in (self._without_patch, self._few_voices):
                for message, its_synth in list(shown.items()):
                    if its_synth == f.get("slot"):
                        del shown[message]
                        self._take_back(message)
        elif m.name == "tracks":  # also sent when a synth has other voices
            shown, self._few_voices = self._few_voices, {}
            for message in shown:
                self._take_back(message)

    def clear(self) -> None:
        """The connection was lost."""
        self._without_patch = {}
        self._few_voices = {}
