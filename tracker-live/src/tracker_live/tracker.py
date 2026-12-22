# SPDX-License-Identifier: GPL-3.0-or-later
"""What a Tracker says of itself and of its own project: Live mode, the transport, the tracks. No I/O."""

from __future__ import annotations

from dataclasses import dataclass

from tracker_live.protocol import Message, number

_YES_NO = {"1": True, "0": False}


@dataclass
class Tracker:
    """As it is now. None: not known."""

    live_on: bool = True  # False: it refuses everything but `hello`
    playing: bool | None = None  # its transport
    tracks: int | None = None

    def connected(self, hello: dict[str, str]) -> None:
        self.disconnected()
        self.live_on = hello.get("live") != "off"
        self.tracks = number(hello.get("tracks"))

    def disconnected(self) -> None:
        self.live_on, self.playing, self.tracks = True, None, None

    def transport(self, fields: dict[str, str]) -> bool:
        """The fields of the reply to `status` or of a `transport` event. False if they can't be used."""
        if (playing := _YES_NO.get(fields.get("play", ""))) is None:
            return False
        self.playing = playing
        return True

    def on_event(self, m: Message) -> bool:
        """Take in a `live`, `transport` or `tracks` event. False if it is another one, or can't be used."""
        if m.name == "transport":
            return self.transport(m.fields)
        if m.name == "live":
            if (on := _YES_NO.get(m.fields.get("on", ""))) is None:
                return False
            self.live_on = on
            return True
        if m.name == "tracks":
            if (tracks := number(m.fields.get("tracks"))) is None:
                return False
            self.tracks = tracks
            return True
        return False

    def has_track(self, slot: int) -> bool:
        """Whether a pattern slot can play: `dN` plays on track N."""
        return self.tracks is None or slot <= self.tracks
