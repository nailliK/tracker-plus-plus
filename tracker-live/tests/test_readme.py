# SPDX-License-Identifier: GPL-3.0-or-later
"""The README against the program: every example, and what it says of keys, signs and names."""

import asyncio
import re

import pytest
from conftest import ROOT
from desk import until

from tracker_live import cli
from tracker_live.complete import ARP_MODES
from tracker_live.document import last_patterns, split_blocks
from tracker_live.session import LIVE_OFF, PROJECT_SYNTHS
from tracker_live.ui.screens import HELP
from tracker_live.ui.slot_line import NOTHING, STATES, UNAVAILABLE, UNKNOWN

README = (ROOT / "README.md").read_text()
FENCED = re.findall(r"^```(\w*)\n(.*?)^```$", README, re.M | re.S)
FIRST_E = "ran out of voices (1)"  # the message for ^E on the pattern, before its synth is loaded
# Each with the message that the README shows behind it, if any.
EXAMPLES = [
    (text, after[1].strip() if after[0] == "text" else "")
    for (kind, text), after in zip(FENCED, [*FENCED[1:], ("", "")])
    if kind == "haskell"
]


def rows(heading):
    """The cells of the first table behind a heading."""
    table = re.search(r"^\|.*?(?=^[^|])", README[README.index(f"\n## {heading}\n") :], re.M | re.S)[0]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in table.splitlines()[2:]]


def names_in(start, end):
    """What stands in backticks between two pieces of the text."""
    return re.findall("`([^`]+)`", README[README.index(start) : README.index(end)])


def listen(d):
    """A list that gets the text of every warning of the Tracker."""
    warnings, on_event = [], d.app.link._on_event

    def noted(message):
        if message.name == "warn":
            warnings.append(message.fields["msg"])
        on_event(message)

    d.app.link._on_event = noted
    return warnings


def test_there_are_examples():
    assert len(EXAMPLES) >= 6 and sum(bool(message) for _, message in EXAMPLES) == 2
    assert {kind for kind, _ in FENCED} <= {"sh", "haskell", "text", ""}


@pytest.mark.parametrize("text, message", EXAMPLES, ids=range(len(EXAMPLES)))
async def test_an_example_plays(desk, text, message):
    async with desk(text=text, cursor=(0, 0)) as d:
        warnings = listen(d)
        first_e = FIRST_E in message and text.startswith("synth")
        if first_e:
            d.area.move_cursor((2, 0))
            await d.press("ctrl+e")
            await d.says(message)
        await d.press("ctrl+a")
        await until(lambda: d.app._evaluations._all is None)
        assert not d.app._evaluations.rejected
        warnings.clear()
        for block in last_patterns(split_blocks(text)):
            await d.goes_on(block.slot, 8)
        if message and not first_e:
            await d.says(message)
        else:
            assert not [w for w in warnings if FIRST_E not in w]  # one can still be under way


async def test_the_first_pattern_as_it_is_told(desk):
    async with desk() as d:
        await d.press(*EXAMPLES[0][0].strip(), "ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        await until(lambda: d.lit(0) == "bd_01")
        await d.press("left", "backspace", "8", "ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        assert d.area.text == 'd1 $ sound "bd_01*8"'
        await d.press("ctrl+k")
        await until(lambda: d.marker(0) == "")


@pytest.mark.parametrize("theirs, ours", [row[:2] for row in rows("Following the Tidal how-tos")])
async def test_what_differs_from_the_how_tos(desk, theirs, ours):
    theirs, ours = theirs.strip("`"), ours.strip("`")
    async with desk(text=theirs, quick=True) as d:
        warnings = listen(d)
        await d.press("ctrl+e")
        if "once" in theirs or ".." in theirs:
            await until(lambda: d.marker(0) == "error")
        else:
            name = re.search(r'sound "([a-z]+)', theirs)[1]
            await d.says(f"no instrument or synth named '{name}'")
        assert d.notes(1) == []
        d.write(ours)
        await d.press("ctrl+e")
        await d.goes_on(1, 8)
        warnings.clear()
        await d.goes_on(1, 8)
        assert not [w for w in warnings if "ran out of voices" not in w]  # a chord on a synth of one voice


async def test_arp_modes_that_are_silent(desk):
    modes = names_in("The modes", "play nothing\nfor")
    silent = re.search(r"so `(d1 [^`]*)` is silent", README)[1]
    assert len(modes) == 6 and '"pinkyup"' in silent
    async with desk(text="setcps 3") as d:
        await d.press("ctrl+e")
        await d.says("3 cps")
        for mode in ARP_MODES:
            d.write(silent.replace('"pinkyup"', f'"{mode}"'))
            await d.press("ctrl+e")
            await until(lambda: d.marker(0) == "▶ playing")
            before = len(d.notes(1))
            if mode in modes:
                await asyncio.sleep(0.6)
                assert len(d.notes(1)) == before, mode
            else:
                await d.goes_on(1)


# What stands in the list of what isn't supported, as one would write it.
REFUSED = {
    "let": "let x = 1", "do": "do", "once": 'once $ s "bd_01"', "solo": "solo 1", "xfade": 'xfade 1 $ s "bd_01"',
    "chop": 'd1 $ chop 4 $ s "bd_01"', "striate": 'd1 $ striate 4 $ s "bd_01"',
    "vowel": 'd1 $ s "bd_01" # vowel "a"', "squiz": 'd1 $ s "bd_01" # squiz 2', "orbit": 'd1 $ s "bd_01" # orbit 1',
    "ccn": 'd1 $ s "bd_01" # ccn 1', "midichan": 'd1 $ s "bd_01" # midichan 1',
}  # fmt: skip


async def test_what_is_not_supported_is_refused(desk):
    assert names_in("**Not supported**", "Effects for samples") == list(REFUSED)
    async with desk() as d:
        for code in REFUSED.values():
            d.write(code)
            d.app._show("")
            await d.press("ctrl+e")
            await until(lambda: d.marker(0) == "error" and d.app.status_text)


async def test_effects_on_a_synth(desk):
    effects = names_in("Effects for samples", "\n## On the Tracker+")
    assert effects == ["pan", "room", "cutoff", "crush", "gain"]
    async with desk(text="setcps 2") as d:
        warnings = listen(d)
        await d.press("ctrl+e")
        for effect in effects:
            d.write(f'd1 $ n "0*4" # s "syn1" # {effect} 0.5')
            await d.press("ctrl+e")
            await until(lambda: d.marker(0) == "▶ playing")
            if effect != "gain":
                await until(lambda: any(effect in w for w in warnings))
            else:
                await d.goes_on(1, 8)
                assert not any(effect in w for w in warnings), warnings


def test_the_keys_are_those_of_the_help():
    assert [(key.strip("`"), action) for key, action in rows("Keys")] == [h for h in HELP if h[0] != "Slots"]


def test_the_signs():
    table = {sign.strip("`"): (marker.strip("`"), colour) for sign, marker, colour, _ in rows("What the screen tells you")}
    looks = [*STATES.values(), NOTHING, UNAVAILABLE]
    assert table == {x.sign: (x.marker, "none" if x.colour == "default" else x.colour) for x in looks}
    assert f"`{UNKNOWN}`" in README


async def test_the_synths_that_are_there_at_first(desk):
    async with desk() as d:
        library = d.app.session.library
        assert [s["slot"] for s in library.synths] == ["1", "2", "3", "4", "5", "6"] and library.synths[0]["name"] == "perc"
        voices = {int(p["voices"]) for p in library.patches}
        assert max(voices) == d.app.session.limits["voices"] == 8 and min(voices) < 8
        assert d.app.session.limits["patterns"] == 16


def test_commands_and_files(capsys):
    cli.main(["--help"])
    options = capsys.readouterr().out
    used = set(re.findall(r"uv run tracker-live (--\w+)", README))
    assert used == {"--sim", "--port"} and all(option in options for option in used)
    makefile = (ROOT / "Makefile").read_text()
    targets = re.findall(r"^make (\S+)", README, re.M)
    assert targets and all(re.search(rf"^{target}\b.*:", makefile, re.M) for target in targets)
    for path in ["LICENSE", "engine/LICENSE", "engine/UPSTREAM.md", "docs/protocol.md", "docs/superpowers/specs", "tests/soak.py"]:
        assert path in README and (ROOT / path).exists()


def test_what_it_says_of_the_tracker_plus():
    section = README.split("\n## On the Tracker+\n")[1].split("\n## ")[0]
    assert "`/.develop`" in section and "Config → Mods" in section
    assert LIVE_OFF in section and PROJECT_SYNTHS in section
