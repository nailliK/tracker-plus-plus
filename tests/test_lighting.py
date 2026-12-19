# SPDX-License-Identifier: GPL-3.0-or-later
"""What is lit until when, with times the test makes up."""

from tracker_live.document import split_blocks
from tracker_live.lighting import Lighting

ONE, TWO = 'd1 $ s "bd sn"', 'd2 $ s "hh"'
BLOCKS = split_blocks(f"{ONE}\n\n{TWO}")
BD, SN = (8, 10), (11, 13)
HH = (BLOCKS[1].start + 8, BLOCKS[1].start + 10)


def lit(*spans):
    lighting = Lighting()
    lighting.add(list(spans), BLOCKS, 10.0)
    return lighting


def test_a_step_stays_lit_for_its_duration():
    lighting = lit((*BD, 125), (*HH, 300))
    assert lighting.spans(BLOCKS, 10.0) == [BD, HH]
    assert lighting.spans(BLOCKS, 10.12) == [BD, HH]
    assert lighting.spans(BLOCKS, 10.13) == [HH]
    assert lighting
    assert lighting.spans(BLOCKS, 10.31) == []
    assert not lighting


def test_a_short_step_is_seen_for_80_ms_whenever_it_is_first_drawn():
    lighting = lit((*BD, 0))
    assert lighting.spans(BLOCKS, 10.03) == [BD]
    assert lighting.spans(BLOCKS, 10.10) == [BD]
    assert lighting.spans(BLOCKS, 10.12) == []


def test_a_step_that_sounds_again_stays_lit():
    lighting = lit((*BD, 500))
    lighting.spans(BLOCKS, 10.0)
    lighting.add([(*BD, 10)], BLOCKS, 10.1)
    assert lighting.spans(BLOCKS, 10.45) == [BD]  # the longer one counts
    lighting.add([(*BD, 10)], BLOCKS, 10.49)
    assert lighting.spans(BLOCKS, 10.5) == lighting.spans(BLOCKS, 10.57) == [BD]
    assert lighting.spans(BLOCKS, 10.6) == []


def test_a_moved_block_takes_its_lights_along_and_an_edited_one_loses_them():
    lighting = lit((*SN, 500), (*HH, 500))
    now = split_blocks(f"-- above\n\nsetcps 1\n\n{TWO}\n\n{ONE}x")
    lighting.follow({1: 1})
    assert lighting.spans(now, 10.1) == [(now[1].start + 8, now[1].start + 10)]


def test_blocks_that_stopped_go_dark():
    lighting = lit((*BD, 500), (*HH, 500))
    lighting.keep(lambda i: BLOCKS[i].slot == 2)
    assert lighting.spans(BLOCKS, 10.1) == [HH]
