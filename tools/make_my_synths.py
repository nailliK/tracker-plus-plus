# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Writes core/mods/mySynthsCount.h and core/mods/mySynthsList.inc: a block for each MY_SYNTH_n line that
my-settings.h can have. The count stops at 99: CE's pattern editor shows a step's instrument in three
characters (trackerControl.h's instr[4]), so the synths are S1 to S99."""
from pathlib import Path

MOST = 99
CORE = Path(__file__).parents[1] / "core" / "mods"
HEAD = "// Modular-Trackular mods. SPDX-License-Identifier: MIT\n// Written by tools/make_my_synths.py.\n"

count = [HEAD, "// MT_SYNTH_PARTS: how many MY_SYNTH_n lines my-settings.h has (modsBuild.h).\n",
         f"#if defined(MY_SYNTH_{MOST + 1})\n",
         f'#error "my-settings.h: at most {MOST} synths: the pattern editor shows S1 to S99"\n']
for n in range(MOST, 2, -1):
    count += [f"#elif defined(MY_SYNTH_{n})\n#define MT_SYNTH_PARTS {n}\n"]
count += ["#else\n", '#error "my-settings.h: at least 3 synths (MY_SYNTH_1 to MY_SYNTH_3): a project file holds three"\n',
          "#endif\n"]
for n in range(1, MOST):
    count += [f"#if MT_SYNTH_PARTS > {n} && !defined(MY_SYNTH_{n})\n",
              f'#error "my-settings.h: MY_SYNTH_{n} is missing: the synths are numbered from 1 with none left out"\n',
              "#endif\n"]
(CORE / "mySynthsCount.h").write_text("".join(count))

listed = [HEAD, "// my-settings.h's MY_SYNTH_n lines in order, for moresynths.h's kStart.\n"]
for n in range(1, MOST + 1):
    listed += [f"#ifdef MY_SYNTH_{n}\n{{ MY_SYNTH_{n} }},\n#endif\n"]
(CORE / "mySynthsList.inc").write_text("".join(listed))
