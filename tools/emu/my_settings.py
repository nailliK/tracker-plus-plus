# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""my-settings.h's values, as the firmware builds with them: the voice total, the most for one synth, and a new
project's synths (MY_SYNTH_n: the engine's place in the Model list, from 1, or its name; then its voices), and the KiB of sample memory the mods and Live mode take. The firmware has as many synth parts as MY_SYNTH_ lines
(core/mods/mySynthsCount.h counts them). MT_MY_SETTINGS names another copy, for an image built with it."""
import os
import re
from pathlib import Path

_FILE = Path(os.environ.get("MT_MY_SETTINGS", Path(__file__).parents[2] / "my-settings.h"))
_TEXT = re.sub(r"//[^\n]*", "", _FILE.read_text())


def _number(name):
    return int(re.search(rf"#define\s+{name}\s+(\d+)", _TEXT)[1])


TOTAL_VOICES = _number("MY_TOTAL_VOICES")
VOICES_PER_SYNTH = _number("MY_VOICES_PER_SYNTH")
MODS_MEMORY_KIB = _number("MY_MODS_MEMORY_KIB")
LIVE_MEMORY_KIB = _number("MY_LIVE_MEMORY_KIB")
# (engine, voices): engine is a place in the Model list (int, 1 = the first) or a name (str)
START = tuple((name if quoted else int(place), int(voices)) for _, quoted, name, place, voices in
              sorted(re.findall(r'#define\s+MY_SYNTH_(\d+)\s+(?:(")([^"]*)"|(\d+))\s*,\s*(\d+)', _TEXT),
                     key=lambda m: int(m[0])))
SYNTHS = len(START)
# {"ACID_FILL": True, ...}: the MY_MOD_ lines, whether each mod is in the build
MODS = {name: value == "1" for name, value in re.findall(r"#define\s+MY_MOD_(\w+)\s+(\S+)", _TEXT)}

