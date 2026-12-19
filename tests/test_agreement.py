# SPDX-License-Identifier: GPL-3.0-or-later
"""The editor's block splitting must agree with the engine's (engine/core/parse.cpp)."""

import subprocess
from pathlib import Path

import pytest

from tracker_live.document import split_blocks

BLOCKS = Path(__file__).parent / "blocks"


@pytest.mark.parametrize("path", sorted(BLOCKS.glob("*.tidal")), ids=lambda p: p.stem)
def test_same_blocks_as_engine(path, built):
    text = path.read_bytes().decode()  # not text mode: that would hide CRLF
    ours = [(len(text[: b.start].encode()), len(text[: b.end].encode())) for b in split_blocks(text)]
    out = subprocess.run([built("blocks"), path], capture_output=True, text=True, check=True).stdout
    assert ours == [tuple(map(int, line.split())) for line in out.splitlines()]
