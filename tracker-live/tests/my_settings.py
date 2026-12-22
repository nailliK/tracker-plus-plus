# SPDX-License-Identifier: GPL-3.0-or-later
"""The synths and voices of ../my-settings.h, which the firmware and the simulator are built with."""

import re
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "my-settings.h"


@dataclass(frozen=True)
class Settings:
    synths: list[tuple[str, int]]  # (engine, voices), in MY_SYNTH_n order
    total_voices: int  # MY_TOTAL_VOICES
    voices_per_synth: int  # MY_VOICES_PER_SYNTH


def _read(text: str) -> Settings:
    lines = {
        int(n): (engine, int(voices))
        for n, engine, voices in re.findall(r'^#define MY_SYNTH_(\d+)\s+"(\w+)",\s*(\d+)', text, re.M)
    }

    def number(name: str) -> int:
        found = re.search(rf"^#define {name}\s+(\d+)", text, re.M)
        assert found, f"{name} is not in {FILE}"
        return int(found[1])

    assert sorted(lines) == list(range(1, len(lines) + 1)), f"MY_SYNTH_n lines of {FILE} leave a number out"
    return Settings([lines[n] for n in sorted(lines)], number("MY_TOTAL_VOICES"), number("MY_VOICES_PER_SYNTH"))


SETTINGS = _read(FILE.read_text())
