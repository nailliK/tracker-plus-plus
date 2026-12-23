#!/usr/bin/env python3
# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""Live mode's test projects for the device ladder (docs/mt/LIVE_PLAN.md, DEVICE_TEST_LADDER.md "The Live mode set").

    python tools/emu/make_live_test_projects.py "<project>" "<out folder>"

From a project (read only), writes into "<out folder>" (each project's patterns are the source's; samples are copies of the
source's with a name that a pattern can give, the shortest first; the synths past 3 get the patch and engine of synth
1, 2 or 3 in turn, in mods.bin's record and as Workspace patch files). The synths and the voice total are my-settings.h's
(my_settings.py):

- "LV1 one pattern": 16 tracks; 4 samples: 1 a one-shot, 2 a sliced one, 3 a loop, 4 a one-shot; the voice total
  shared by synths 1 to 3 (CE's), 4 and up at 0.
- "LV2 sixteen patterns": 16 tracks; 8 samples (LV1's four, then the next shortest); synths as LV1.
- "LV3 synth chords at the total": 16 tracks; LV1's samples; every synth on, sharing the voice total (what `hello`
  reports as voicetotal).
- "LV4 8 tracks": LV1 with the project's track mode at 8 tracks.
- "LV5 song and Live": LV1 with a song of its own beside Live: on track 1 at step 3 the loop (instrument 3), and on
  track 10 synth 1's C5 from step 1, with a Panning effect to the right, and its D5 at step 13.

and "<out folder>/patterns/LV1.tidal" to "LV5.tidal": what the person evaluates in the editor at each rung, with the
names of that project's samples, and what to listen for in comments.
"""
from __future__ import annotations

import shutil
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_masterfx_test_project as mfx  # noqa: E402
import my_settings  # noqa: E402
from make_masterfx_test_project import ce  # noqa: E402

SYNTHS = my_settings.SYNTHS                     # MT_SYNTH_PARTS
TOTAL_VOICES = my_settings.TOTAL_VOICES         # hello's voicetotal
MORESYNTHS_RECORD, MORESYNTHS_VERSION = 239, 2  # core/mods/moresynths.h: the synths past 3, 64 B each
MAX_TRACKS_MODE = 0x80D                         # strMtValues::maxTracksMode: (mode + 1) * 4 tracks
TRACKS_16, TRACKS_8 = 3, 1
TRACKS_VERSION = 18                             # PROJECT_FILE_VERSION since maxTracksMode (recoveryProjectVersion17)
PLAY_MODE = ce.INSTRUMENT + 60                  # strInstrument::playMode
WORD = 15                                       # the mini-notation's longest word: what a pattern can name
ONE_SHOT, LOOPS, SLICES = 0, (1, 2, 3), (4, 5)  # single shot; loops; slice and beat slice

LV1 = "LV1 one pattern"
LV2 = "LV2 sixteen patterns"
LV3 = "LV3 synth chords at the total"
LV4 = "LV4 8 tracks"
LV5 = "LV5 song and Live"
SYNTH1 = 64                                     # SYNTH_INSTRUMENTS_START_IDX: synth 1 in a step
FX_PANNING, RIGHT = 31, 90                      # Sequencer FX_TYPE_PANNING, and a value to the right


def shared(synths: int) -> tuple[int, ...]:
    """The voice total shared by the first `synths`, the first ones taking one more where it doesn't divide; the rest 0."""
    each, more = divmod(TOTAL_VOICES, synths)
    return tuple(min(my_settings.VOICES_PER_SYNTH, each + (i < more)) if i < synths else 0 for i in range(SYNTHS))


PROJECTS = {  # name: (each synth's voices, track mode, samples)
    LV1: (shared(3), TRACKS_16, 4),
    LV2: (shared(3), TRACKS_16, 8),
    LV3: (shared(SYNTHS), TRACKS_16, 4),
    LV4: (shared(3), TRACKS_8, 4),
    LV5: (shared(3), TRACKS_16, 4),
}
CHORDS = {1: "c", 2: "c'five", 3: "c'maj", 4: "c'maj7"}  # LV3's chord for a synth's voices


def mods_file(records) -> bytes:
    payload = b"".join(struct.pack("<BBH", i, v, len(d)) + d for i, v, d in records)
    return mfx.MODS_MAGIC + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


def word(name: str) -> str:
    """A sample's name as a pattern gives it (tracker-live protocol.md section 8)."""
    if "." in name[1:]:
        name = name[:name.rindex(".")]
    out = "".join(c.lower() if c.isascii() and c.isalpha() else c if c.isascii() and (c.isdigit() or c in "-_.") else "_"
                  for c in name.encode("utf-8").decode("latin-1"))
    return out[:WORD]


def samples(folder: Path, count: int = 4) -> list[Path]:
    """The instruments a project keeps, in their order there: a one-shot, a sliced one, a loop, a one-shot, then the
    next shortest."""
    files = sorted((f for f in folder.glob("*.pti") if len(f.stem.split(" ", 1)[1].encode()) <= WORD),
                   key=lambda p: (p.stat().st_size, p.name))
    mode = {f: f.read_bytes()[PLAY_MODE] for f in files}
    shots = [f for f in files if mode[f] == ONE_SHOT]
    sliced = [f for f in files if mode[f] in SLICES]
    loops = [f for f in files if mode[f] in LOOPS]
    if len(shots) < 2 or not sliced or not loops:
        raise ce.Refused(f"{folder}: I need two one-shots, a sliced sample and a loop.")
    kept = [shots[0], sliced[0], loops[0], shots[1]]
    names = {word(f.stem.split(" ", 1)[1]) for f in kept}
    for f in files:
        if len(kept) == count:
            break
        if f not in kept and word(f.stem.split(" ", 1)[1]) not in names:
            kept.append(f)
            names.add(word(f.stem.split(" ", 1)[1]))
    if len(kept) < count:
        raise ce.Refused(f"{folder}: I need {count} samples with names of at most {WORD} characters.")
    return kept


def make(source: Path, parent: Path, name: str) -> Path:
    voices, mode, count = PROJECTS[name]
    out = parent / name
    if out.exists():
        raise ce.Refused(f"{out} already exists, and I won't write over it.")
    project = bytearray(mfx.project_file((source / "project.mt").read_bytes(), name, voices[:3]))
    project[MAX_TRACKS_MODE] = mode
    project[ce.HEADER_VERSION] = TRACKS_VERSION  # a 17 would have its track mode set to 16 at the open
    kept = samples(source / "instruments", count)
    parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, out)
    (out / "project.mt").write_bytes(project)
    for f in (out / "instruments").glob("*.pti"):
        f.unlink()
    for i, f in enumerate(kept, 1):
        shutil.copyfile(f, out / "instruments" / f"{i} {f.stem.split(' ', 1)[1]}.pti")
    parts = b""
    for slot in range(3, SYNTHS):
        like = slot % 3                         # synth 4 is synth 1's sound, 5 is 2's, ...
        part = bytearray(project[ce.SLOT_RECORDS + like * ce.SLOT_RECORD_SIZE:][:ce.SLOT_RECORD_SIZE])
        struct.pack_into("<i", part, mfx.SLOT_VOICES, voices[slot])
        parts += bytes(part)
        if voices[slot] and (source / f"{like}.patch").exists():
            shutil.copyfile(source / f"{like}.patch", out / f"{slot}.patch")
    old = out / "mods.bin"
    records = [r for r in mfx.store_records(old.read_bytes() if old.exists() else b"") if r[0] != MORESYNTHS_RECORD]
    old.write_bytes(mods_file(records + [(MORESYNTHS_RECORD, MORESYNTHS_VERSION, parts)]))
    return out


def song_and_live_pattern() -> bytes:
    """LV5's pattern: the loop on track 1 at step 3; synth 1's C5 on track 10 at step 1, panned right, D5 at step 13."""
    data = bytearray(mfx.pattern((0, 0, 0)))

    def put(track: int, step: int, note: int, instrument: int, fx=(0, 0)) -> None:
        at = ce.PATTERN_HEADER + track * (1 + ce.STEPS * ce.STEP_V6) + 1 + step * ce.STEP_V6
        data[at:at + 4] = bytes((note, instrument, *fx))
    put(0, 2, 48, 2)
    put(9, 0, 60, SYNTH1, (FX_PANNING, RIGHT))
    put(9, 12, 62, SYNTH1)
    return bytes(data)


def make_lv1(source: Path, parent: Path) -> Path:
    return make(Path(source), Path(parent), LV1)


def sample_words(project: Path) -> list[str]:
    """The written project's samples, as patterns name them, by instrument number."""
    files = sorted((project / "instruments").glob("*.pti"), key=lambda f: int(f.stem.split(" ", 1)[0]))
    return [word(f.stem.split(" ", 1)[1]) for f in files]


def tidal(name: str, s: list[str]) -> str:
    """The code for a rung, on the written project's sample names s (s[0] is instrument 1)."""
    if name == LV1:
        return f"""-- LV1 one pattern: one pattern on track 1. Press Play on the Tracker, then evaluate (Ctrl+E).
-- Listen for: {s[0]} and {s[3]} in turn, four notes a bar, in time with the Tracker's own tempo,
-- from the next bar line on, with the song playing on. Ctrl+K stops it; the song plays on.

d1 $ s "{s[0]} {s[3]} {s[0]} {s[3]}"

-- Synth 1's own controls from a pattern: Ctrl+E here. Listen for: its notes from the left, then the right,
-- one bar each, the second bar with reverb. Ctrl+K: synth 1 is back where its Panning and Reverb Send are.

d9 $ n "0 7 12 7" # s "syn1" # pan "<0 1>" # room "<0 0.6>"
"""
    if name == LV2:
        lines = ["-- LV2 sixteen patterns: every track plays. Press Play, then Ctrl+A (evaluate all).",
                 "-- Listen for: samples on tracks 1 to 8, synths 1 to 4 on tracks 9 to 16. Most start a note together",
                 "-- on every bar line (the heaviest moment for Live mode): no dropout, no missing beat there.",
                 "-- The Live screen's Load and the Profiler's audio CPU are read here.", ""]
        beats = ("{0}*4", "{0}*8", "~ {0}", "{0}*16", "{0} ~ {0} {0}", "{0}*8", "[~ {0}]*2", "{0}*2")
        for i in range(8):
            lines.append(f'd{i + 1} $ s "{beats[i].format(s[i])}"')
            lines.append("")
        chords = ('"c\'maj e\'min"', '"0 7 12 7"', '"c\'min"', '"0 3 5 7 10 12 10 7"')  # each synth's notes within its 4 voices
        for i in range(8):
            synth = i % 4 + 1
            n = chords[i % 4] if i < 4 else '"<0 5>*4"'
            lines.append(f'd{i + 9} $ n {n} # s "syn{synth}"')
            lines.append("")
        return "\n".join(lines)
    if name == LV3:
        voices = PROJECTS[LV3][0]
        lines = [f"-- LV3 synth chords at the total: {SYNTHS} synths hold chords that use all {sum(voices)} voices at once.",
                 "-- Press Play, then Ctrl+A. Listen for: one long chord a bar from every synth, none cut short,",
                 "-- no dropout when they all change on the bar line. The Profiler's audio CPU is read here,",
                 f"-- with all {sum(voices)} voices sounding.", ""]
        for slot in range(SYNTHS):
            if voices[slot] not in CHORDS:
                raise ce.Refused(f"LV3: Synth {slot + 1} has {voices[slot]} voices; its chords have 1 to {len(CHORDS)} notes.")
            chord = CHORDS[voices[slot]]
            lines.append(f'd{slot + 1} $ n "{chord}" # s "syn{slot + 1}"')   # tracks 1 to 8 take synths too
            lines.append("")
        return "\n".join(lines)
    if name == LV4:
        return f"""-- LV4 8 tracks: the project has 8 tracks, so d1 to d8 play and d9 is refused.
-- Press Play, then evaluate each block (Ctrl+E). Listen for: the four samples and synth 1 on tracks 1 to 5.
-- The d9 block must be refused with "the project has 8 tracks: d9 can't play".

d1 $ s "{s[0]}*4"

d2 $ s "~ {s[3]}"

d3 $ s "{s[1]}*8"

d4 $ s "{s[2]}"

d5 $ n "0 3 7 10" # s "syn1"

d9 $ s "syn1*4"
"""
    if name == LV5:
        return f"""-- LV5 song and Live: the song plays {s[2]} on track 1 at step 3, and synth 1 on track 10 from the right.
-- Press Play, then evaluate each block (Ctrl+E).
-- d1: Live's {s[2]} on track 1, with pan and a filter. Listen for: the song's {s[2]} at step 3 takes the track and
-- plays on with its own pan and filter after Live's note ends; Ctrl+K and Live Off leave it playing.

d1 $ s "{s[2]} ~ ~ ~" # pan 0.1 # lpf 800

-- d9: Live's C5 on synth 1 from the left, at steps 5 to 8. Listen for: the song's C5 from the right again once
-- Live's ends, and it sounds on until its own end at step 13; the song's D5 from the right too.

d9 $ n "~ 0 ~ ~" # s "syn1" # pan 0
"""
    raise KeyError(name)


def make_all(source: Path, parent: Path) -> dict[str, Path]:
    source, parent = Path(source), Path(parent)
    out = {name: make(source, parent, name) for name in PROJECTS}
    for f in (out[LV5] / "patterns").glob("pattern_*.mtp"):
        f.write_bytes(song_and_live_pattern())
    (parent / "patterns").mkdir(exist_ok=True)
    for name, folder in out.items():
        (parent / "patterns" / f"{name.split()[0]}.tidal").write_text(tidal(name, sample_words(folder)))
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    try:
        for name, folder in make_all(Path(sys.argv[1]), Path(sys.argv[2])).items():
            print(f"{name}: {folder}")
    except ce.Refused as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
