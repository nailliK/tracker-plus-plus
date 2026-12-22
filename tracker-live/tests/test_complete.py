# SPDX-License-Identifier: GPL-3.0-or-later
import time

import pytest

from tracker_live.complete import CHORDS, Candidate, Context, candidates, context_at, name_end, on_synth_line
from tracker_live.session import Library


def at_cursor(marked: str):
    offset = marked.index("|")
    return marked.replace("|", ""), offset


@pytest.mark.parametrize(
    "text,kind,prefix",
    [
        ('d1 $ s "ki|"', "sound", "ki"),
        ('d1 $ sound "<kick gl|', "sound", "gl"),
        ('d1 $ s "kick*4 [~ sn|]"', "sound", "sn"),
        ('synth 4 "gla|"', "patch", "gla"),
        ('synth 4 "fat/gl|"', "patch", "fat/gl"),
        ("d1 $ fa|", "function", "fa"),
        ('d1 $ s "a" # ga|', "function", "ga"),
        ('d1 $ s "é kick|"', "sound", "kick"),
        ('d1 $ s "a . ki|"', "sound", "ki"),
        ("  # ga|", "function", "ga"),
        ('d1 $ s\n  "ki|"', "sound", "ki"),
        ('d1 $ s "808|"', "sound", "808"),
        ('d1 $ s "kick*<2 ba|"', "sound", "ba"),
        ('d1 $ s "kick*<2> 90|"', "sound", "90"),
        ('d1 $ s (slow 2 "ki|', "sound", "ki"),
        ('d1 $ s $ "ki|', "sound", "ki"),
        ('d1 $ s "a" # n (slow 2 "0") # s "ki|"', "sound", "ki"),
        ("d1 $ (rev.fa|", "function", "fa"),
        ('d1 $ s "a\\b ki|"', "sound", "ki"),
        ('d1 $ arp "pin|" $ n "0"', "arp", "pin"),
        ('d1 $ n (arp "<up down&|', "arp", "down&"),
        ('d1 $ arp (slow 2 "|', "arp", ""),
        ("d1 $ n \"c'mi|", "chord", "mi"),
        ("d1 $ note \"0 <e4'7s|>\"", "chord", "7s"),
        ("d1 $ up \"c'|\"", "chord", ""),
        ("d1 $ arp \"up\" $ n (slow 2 \"c'maj*2 cs5'm|", "chord", "m"),
        ("d1 $ n \"<c e>'ma|\"", "chord", "ma"),
        ("d1 $ n \"'ma|\"", "chord", "ma"),
        ("d1 $ n \"c'<maj mi|>\"", "chord", "mi"),
        ("d1 $ n \"c'<maj mi|>'4\"", "chord", "mi"),
    ],
)
def test_context(text, kind, prefix):
    text, offset = at_cursor(text)
    ctx = context_at(text, offset)
    assert ctx == Context(kind, prefix, offset - len(prefix))
    assert text[ctx.start : offset] == prefix


@pytest.mark.parametrize(
    "text",
    [
        'd1 $ n "0 c|"',
        "-- fa|",
        'd1 $ s "kick*|"',
        'd1 $ s "kick*4|"',
        'd1 $ s "kick(3,8|"',
        "d|",
        "d1 $ fast 2|",
        "d1 $ fast 0.5|",
        'd1 $ s "a" -- fa|',
        "d1 $ gain-- fo|",
        "d1 $ gain-- foo|",
        'd1 $ s "kick*<2 |"',
        'd1 $ s "kick*{2 3|"',
        'd1 $ s "kick*<2 2.5|"',
        "d1 $ |",
        'd1 $ s "kick*<2 3|"',
        'd1 $ s "kick*[2 3|"',
        'd1 $ n (slow 2 "0 c|"',
        'd1 $ s "kick"\n  # n "c|"',
        'd1 $ s\n\n"ki|"',
        "d1 $ n \"c'maj'i|\"",
        "d1 $ n \"c'maj'<4 i|>\"",
        "d1 $ n \"c'<maj min>'i|\"",
        "d1 $ n \"c'maj*2|\"",
        "d1 $ n \"c'maj . e|\"",
        "d1 $ n \"<c'maj e|>\"",
        "d1 $ gain \"c'ma|\"",
        "d1 $ n \"c'maj'<4 5>'i|\"",
        "d1 $ n \"<c e>'<maj min>'i|\"",
        "d1 $ n \"c*2'ma|\"",
    ],
)
def test_no_completion_here(text):
    text, offset = at_cursor(text)
    assert context_at(text, offset) is None


@pytest.mark.parametrize(
    "text,rest",
    [
        ('d1 $ s "bd|"', '"'),
        ('d1 $ s "b|d_01*4"', "*4\""),
        ('d1 $ s "b|d-0.1 sn"', ' sn"'),
        ('d1 $ s "b|d', ""),
        ("d1 $ fa|stGap' 2 $ x", " 2 $ x"),
        ("d1 $ fa|\nst", "\nst"),
        ('synth 4 "fa|t/glass pad" 3', '" 3'),
        ('synth 4 "fa|t/glass 3', " 3"),
        ('synth 4 "gl| 3 -- my "best" pad', ' 3 -- my "best" pad'),
        ('synth 4 "gl|ass pad" 3 -- my "best" pad', '" 3 -- my "best" pad'),
        ('synth 4 "gl|a--b" 3', '" 3'),
    ],
)
def test_the_name_goes_on_behind_the_cursor(text, rest):
    text, offset = at_cursor(text)
    assert text[name_end(text, offset, context_at(text, offset).kind) :] == rest


@pytest.mark.parametrize(
    "text,expected",
    [
        ("synth 4 |", True),
        ("|synth 4", True),
        ('synth 4\n  "|"', True),
        ("synth 4\n|", False),  # whatever comes there
        ("synth 4\n\n|x", False),
        ("synth 4\nd1 $ s |", False),
        ("-- synth|", False),
    ],
)
def test_on_a_synth_line(text, expected):
    assert on_synth_line(*at_cursor(text)) is expected


def test_only_the_cursors_line_counts():
    text = 'd1 $ s "kick\nd2 $ fa'
    assert context_at(text, len(text)) == Context("function", "fa", len(text) - 2)


@pytest.mark.xdist_group("time")
def test_fast_in_a_long_file():
    # the cost does not grow with the document: compare a short one with one of 2000 lines
    def time_it(text):
        begin = time.perf_counter()
        for _ in range(300):
            assert context_at(text, len(text)).prefix == "ki"
        return time.perf_counter() - begin

    short = 'd1 $ s "ki'
    long = "\n\n".join(f'd{i % 16 + 1} $ s "bd*{i}"' for i in range(1000)) + "\n\n" + short
    assert long.count("\n") >= 2000
    assert time_it(long) < time_it(short) * 5 + 0.05


LIB = Library(
    instruments=[{"name": "bd_01"}, {"name": "kick"}, {"name": "snare"}],
    synths=[
        {"slot": "4", "engine": "FAT", "patch": "Glass Pad", "name": "glass_pad", "voices": "4"},
        {"slot": "2", "engine": "VAP", "patch": "Kicker", "name": "kicker", "voices": "2"},
    ],
    patches=[],
    functions=[
        {"name": "fast", "kind": "fn", "sig": "Pat Time -> Pat a -> Pat a"},
        {"name": "fastGap", "kind": "fn", "sig": "..."},
        {"name": "gain", "kind": "ctl", "sig": "Pat Double -> ControlPattern"},
        {"name": "#", "kind": "op", "sig": "..."},
        {"name": "infast", "kind": "fn", "sig": "..."},
    ],
)


def test_sound_candidates():
    # prefix matches first (instruments, synths by name, syn slots), then matches elsewhere in the word
    got = candidates(Context("sound", "k", 0), LIB)
    assert got == [Candidate("kick", "instrument"), Candidate("kicker", "synth 2 · VAP")]
    everything = [c.text for c in candidates(Context("sound", "", 0), LIB)]
    assert everything == ["bd_01", "kick", "snare", "glass_pad", "kicker", "syn4", "syn2"]
    assert candidates(Context("sound", "glass", 0), LIB) == [Candidate("glass_pad", "synth 4 · FAT")]
    assert [c.text for c in candidates(Context("sound", "syn", 0), LIB)] == ["syn4", "syn2"]
    assert [c.text for c in candidates(Context("sound", "pad", 0), LIB)] == ["glass_pad"]


def test_matches_in_the_word_follow_prefix_matches():
    lib = Library(instruments=[{"name": "hat"}, {"name": "chat"}, {"name": "hammer"}])
    assert [c.text for c in candidates(Context("sound", "ha", 0), lib)] == ["hat", "hammer", "chat"]


def test_function_candidates():
    got = candidates(Context("function", "fast", 0), LIB)
    assert got == [
        Candidate("fast", "Pat Time -> Pat a -> Pat a"),
        Candidate("fastGap", "..."),
        Candidate("infast", "..."),
    ]
    assert candidates(Context("function", "#", 0), LIB) == []  # operators are not offered
    assert [c.text for c in candidates(Context("function", "g", 0), LIB)] == ["gain", "fastGap"]


def test_ambiguous_patch_is_offered_with_its_engine():
    lib = Library(
        patches=[
            {"engine": "FAT", "patch": "Glass Pad", "name": "glass_pad", "voices": "8"},
            {"engine": "VAP", "patch": "Glass Pad", "name": "glass_pad", "voices": "8"},
            {"engine": "FAT", "patch": "Bass", "name": "bass", "voices": "8"},
        ]
    )
    got = candidates(Context("patch", "", 0), lib)
    assert [c.text for c in got] == ["fat/glass_pad", "vap/glass_pad", "bass"]
    assert got[2].detail == "FAT · Bass"
    assert [c.text for c in candidates(Context("patch", "glass", 0), lib)] == ["fat/glass_pad", "vap/glass_pad"]


def test_arp_modes():
    got = candidates(Context("arp", "up", 0), Library(instruments=[{"name": "upright"}]))
    assert [c.text for c in got[:3]] == ["up", "updown", "up&down"]
    assert {c.text for c in got[3:]} == {"downup", "down&up", "pinkyup", "pinkyupdown", "thumbup", "thumbupdown"}
    text, offset = at_cursor('d1 $ arp "<u|p&down down>"')
    assert text[name_end(text, offset, "arp") :] == ' down>"'


def test_chords():
    def offered(prefix):
        return [c.text for c in candidates(Context("chord", prefix, 0), Library(instruments=[{"name": "min_bass"}]))]

    assert candidates(Context("chord", "7sus4", 0), LIB) == [Candidate("7sus4", "0 5 7 10")]
    assert offered("min9") == ["min9", "min9sharp5", "min9s5"]
    # what was typed comes first if it is a name: Enter must not make another chord of it
    assert all(offered(name)[0] == name for name in CHORDS)
    text, offset = at_cursor("d1 $ n \"c'm|in7'4 e\"")
    assert text[name_end(text, offset, "chord") :] == "'4 e\""


def test_limit():
    lib = Library(instruments=[{"name": f"s{i}"} for i in range(100)])
    assert len(candidates(Context("sound", "s", 0), lib)) == 50
    assert len(candidates(Context("sound", "s", 0), lib, limit=3)) == 3
    assert len(candidates(Context("sound", "s", 0), lib, limit=None)) == 100
