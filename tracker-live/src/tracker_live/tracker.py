# SPDX-License-Identifier: GPL-3.0-or-later
"""What a Tracker says of itself and of its own project: Live mode, the transport, the tracks. No I/O."""

from __future__ import annotations

from dataclasses import dataclass

from tracker_live.protocol import LIMITS, Message, cycles, whole_number

_YES_NO = {"1": True, "0": False}


@dataclass
class Tracker:
    """As it is now, while `limits` in the session stay those of `hello`. None: not known."""

    live_on: bool = True  # False: it refuses everything but `hello`
    playing: bool | None = None  # its transport; without one it is always True
    cycle: float | None = None  # when `playing` was told
    tracks: int | None = None
    voice_total: int = 0  # over all synths; 0: there is no fixed total

    def connected(self, hello: dict[str, str]) -> None:
        self.disconnected()
        self.live_on = hello.get("live") != "off"
        self.tracks = whole_number(hello.get("tracks"), *LIMITS["tracks"])
        self.voice_total = whole_number(hello.get("voicetotal"), *LIMITS["voicetotal"]) or 0

    def disconnected(self) -> None:
        self.live_on, self.playing, self.cycle, self.tracks, self.voice_total = True, None, None, None, 0

    def transport(self, fields: dict[str, str]) -> bool:
        """The fields of the reply to `status` or of a `transport` event. False if they can't be used."""
        if (playing := _YES_NO.get(fields.get("play", ""))) is None:
            return False
        self.playing = playing
        if (cycle := cycles(fields.get("cycle"))) is not None:
            self.cycle = cycle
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
            tracks = whole_number(m.fields.get("tracks"), *LIMITS["tracks"])
            voice_total = whole_number(m.fields.get("voicetotal"), *LIMITS["voicetotal"])
            if tracks is None or voice_total is None:
                return False
            self.tracks, self.voice_total = tracks, voice_total
            return True
        return False

    def has_track(self, slot: int) -> bool:
        """Whether a pattern slot can play. Only where `dN` plays on track N, which is where the synths of a
        project share their voices; elsewhere the patterns share the tracks.
        """
        return not self.voice_total or self.tracks is None or slot <= self.tracks
