# SPDX-License-Identifier: GPL-3.0-or-later
"""The synths and voices of ../my-settings.h, which the firmware and the simulator are built with."""

import re
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "my-settings.h"
_PROJECT = Path(__file__).resolve().parents[1] / "sim" / "default.project"

# The simulator's Model list: the engines of its project's patches, sorted as CE sorts the Tracker's
# (sim/project.cpp's synthModels).
MODELS = sorted(dict.fromkeys(re.findall(r"^patch\s+(\S+)", _PROJECT.read_text(), re.M)), key=str.lower)


@dataclass(frozen=True)
class Settings:
    synths: list[tuple[str, int]]  # (engine, voices), in MY_SYNTH_n order; by place: the simulator's
    total_voices: int  # MY_TOTAL_VOICES
    voices_per_synth: int  # MY_VOICES_PER_SYNTH


def _read(text: str) -> Settings:
    def engine(name: str, place: str) -> str:  # a place past the list is the first, as on the Tracker
        return name or (MODELS[int(place) - 1] if 1 <= int(place) <= len(MODELS) else MODELS[0])

    lines = {
        int(n): (engine(name, place), int(voices))
        for n, name, place, voices in re.findall(
            r'^#define MY_SYNTH_(\d+)\s+(?:"(\w+)"|(\d+)),\s*(\d+)', text, re.M
        )
    }

    def number(name: str) -> int:
        found = re.search(rf"^#define {name}\s+(\d+)", text, re.M)
        assert found, f"{name} is not in {FILE}"
        return int(found[1])

    assert sorted(lines) == list(range(1, len(lines) + 1)), f"MY_SYNTH_n lines of {FILE} leave a number out"
    return Settings([lines[n] for n in sorted(lines)], number("MY_TOTAL_VOICES"), number("MY_VOICES_PER_SYNTH"))


SETTINGS = _read(FILE.read_text())
