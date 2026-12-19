# SPDX-License-Identifier: GPL-3.0-or-later
"""What the editor computes must agree with the engine: block splitting (engine/core/parse.cpp) and
patch names (patchToken, engine/core/mapping.cpp)."""

import random
import subprocess
from pathlib import Path

import pytest

from tracker_live.document import split_blocks
from tracker_live.session import patch_token

BLOCKS = Path(__file__).parent / "blocks"


@pytest.mark.parametrize("path", sorted(BLOCKS.glob("*.tidal")), ids=lambda p: p.stem)
def test_same_blocks_as_engine(path, built):
    text = path.read_bytes().decode()  # not text mode: that would hide CRLF
    ours = [(len(text[: b.start].encode()), len(text[: b.end].encode())) for b in split_blocks(text)]
    out = subprocess.run([built("blocks"), path], capture_output=True, text=True, check=True).stdout
    assert ours == [tuple(map(int, line.split())) for line in out.splitlines()]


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
