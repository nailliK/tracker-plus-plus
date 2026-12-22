# SPDX-License-Identifier: GPL-3.0-or-later
"""What the editor computes must agree with the engine: block splitting (engine/core/parse.cpp) and
patch names (patchToken, engine/core/mapping.cpp), and chords (kChords, engine/core/engine.cpp)."""

import random
import re
import subprocess
from pathlib import Path

import pytest
from desk import at_the_simulator

from tracker_live.complete import CHORDS
from tracker_live.document import SynthLine, parse_synth, split_blocks, synth_slot
from tracker_live.session import patch_token

BLOCKS = Path(__file__).parent / "blocks"


@pytest.mark.parametrize("path", sorted(BLOCKS.glob("*.tidal")), ids=lambda p: p.stem)
def test_same_blocks_as_engine(path, built):
    text = path.read_bytes().decode()  # not text mode: that would hide CRLF
    ours = [(len(text[: b.start].encode()), len(text[: b.end].encode())) for b in split_blocks(text)]
    out = subprocess.run([built("blocks"), path], capture_output=True, text=True, check=True).stdout
    assert ours == [tuple(map(int, line.split())) for line in out.splitlines()]


DIGITS = ["1", "16", "17", "0", "0001", "01", "00012", "00016", "0" * 40 + "7", "0" * 5000, "99999", "1" * 5000]
# They are slots again if a number is cut to 32 or 64 bits.
DIGITS += [str(2**bits + slot) for bits in (32, 64) for slot in (1, 16)]


async def test_same_slots_as_engine(built, tmp_path):
    """Whatever number is written, we and the device take the statement for the same slot, or for none."""
    built("tracker-sim")
    device = []

    async with at_the_simulator(tmp_path) as d:
        for digits in DIGITS:
            for start in (f"d{digits}", f"jumpMod {digits} 1", f"jumpIn {digits} 1"):
                body = f'{start} $ s "bd"'
                if len(body) > d.app.session.limits["body"]:
                    body = body.replace(digits, digits[:4000])
                reply = await d.app.link.request("eval", body=body.encode())
                slot = split_blocks(body)[0].slot
                ours = slot if slot is not None and 1 <= slot <= d.app.session.tracker.tracks else None
                device.append((start[:20], ours, int(reply.fields["slot"]) if reply.ok else None))
    assert [d for d in device if d[1] != d[2]] == []
    assert len({theirs for _, _, theirs in device}) > 4


def test_the_slot_of_a_synth_line():
    for digits, slot in (("4", 4), ("0004", 4), ("0" * 5000 + "4", 4), ("99999", 99999), ("1" * 5000, None)):
        assert synth_slot(f'synth {digits} "a"') == slot
        if slot:
            assert parse_synth(f'synth {digits} "a" {digits}') == SynthLine(slot, "a", slot)
        else:
            with pytest.raises(ValueError, match="expected: synth"):
                parse_synth(f'synth {digits} "a"')
    with pytest.raises(ValueError, match="expected: synth"):
        parse_synth(f'synth 4 "a" {"1" * 5000}')


def test_same_chords_as_engine():
    code = (Path(__file__).parent.parent / "engine/core/engine.cpp").read_text()
    table = code.partition("kChords[] = {")[2].partition("};\n")[0]
    rows = re.findall(r'{"([^"]+)", (\d), {([\d, ]+)}}', table)
    theirs = {name: notes.replace(",", "") for names, _, notes in rows for name in names.split()}
    assert len(theirs) == 134 and theirs == CHORDS
    assert all(int(count) == len(notes.split(",")) for _, count, notes in rows)


NAMES = [
    "", ".patch", ".PATCH", "x.patch", "X.Patch", "Warm.patch", "Neon Keys.patch", "a.patch.patch", "a.patch ",
    "Glass Pad", "Café Pad", "Ünïcode Löng Pätch", "ÀÉÎÕÜ ÇŞ", "a/b", "fat/a/b", "Very Long Patch Name Here",
    "exactly15bytes_", "exactly16bytes__", "0123456789abcde", "0123456789abcdé", "0123456789abcd😀",
    "0123456789abc😀x", "0123456789ab😀😀", "caf\u00e9.patch", "日本語パッチ", "tab\tname", "a-b_c.d", "ÄÖÜäöü",
]


def random_names(count=300, seed=20261218):
    rng = random.Random(seed)
    alphabet = list("abcXYZ019 -_./\\\"'$%é😀ÜßŞ日") + [".patch", ".PATCH", ".Patch"]
    return ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 24))) for _ in range(count)]


def test_same_patch_tokens_as_engine(built, tmp_path):
    names = NAMES + random_names()
    assert len(names) >= 200 + len(NAMES)
    path = tmp_path / "names.txt"
    path.write_bytes("".join(n + "\n" for n in names).encode())
    out = subprocess.run([built("token"), path], capture_output=True, check=True).stdout.decode().split("\n")
    assert out[:-1] == [patch_token(n) for n in names]


def test_patch_token_rules():
    assert patch_token("Café Pad") == "caf___pad"
    assert patch_token("Warm.PATCH") == "warm" and patch_token(".patch") == ".patch" and patch_token("") == ""
    assert patch_token("0123456789abcdé") == "0123456789abcd_"  # the cut is at 15 bytes
    assert patch_token("Ü") == "__"  # only ASCII letters are lowered
