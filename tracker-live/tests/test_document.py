# SPDX-License-Identifier: GPL-3.0-or-later
import tracemalloc

import pytest

from tracker_live.document import (
    SynthLine,
    block_at,
    byte_to_char,
    fnv1a,
    last_patterns,
    parse_synth,
    split_blocks,
)


def bodies(t):
    return [(b.kind, b.slot, b.body) for b in split_blocks(t)]


def test_blank_line_and_column_zero_both_split():
    assert bodies('d1 $ s "a"\n  # gain 1\nd2 $ s "b"\n\nsetcps 0.5\nhush') == [
        ("pattern", 1, 'd1 $ s "a"\n  # gain 1'), ("pattern", 2, 'd2 $ s "b"'),
        ("setcps", None, "setcps 0.5"), ("hush", None, "hush")]


def test_comment_belongs_below_only_after_a_blank_line():
    a, b = split_blocks('d1 $ s "a"\n-- x\n\n-- y\nd2 $ s "b"')
    assert a.body == 'd1 $ s "a"\n-- x'
    assert b.comment_start < b.start and b.body == 'd2 $ s "b"'


def test_no_comment_means_comment_start_is_start():
    (b,) = split_blocks('\nd1 $ s "a"')
    assert b.comment_start == b.start == 1


def test_jump_statements_and_d12():
    assert [b.slot for b in split_blocks('jumpMod 3 4 $ s "a"\njumpIn 2 1 $ s "a"\nd12 $ s "a"')] == [3, 2, 12]


def test_out_of_range_slot_is_still_a_pattern():
    assert bodies('d99 $ s "a"') == [("pattern", 99, 'd99 $ s "a"')]


def test_prefix_match_starts_a_block_but_is_other():
    assert bodies('d1 $ s "a"\nhushed') == [("pattern", 1, 'd1 $ s "a"'), ("other", None, "hushed")]


def test_unknown_statement_is_other():
    assert bodies("foo bar") == [("other", None, "foo bar")]


def test_synth_starts_a_block():
    assert bodies('d1 $ s "a"\nsynth 4 "pad"')[1] == ("synth", None, 'synth 4 "pad"')


def test_whitespace_only_line_is_blank_and_tab_indent_continues():
    assert len(split_blocks('d1 $ s "a"\n \t \n# x')) == 2
    assert len(split_blocks('d1 $ s "a"\n\t# gain 1')) == 1


def test_crlf_keeps_carriage_return_in_body():
    a, b = split_blocks('d1 $ s "a"\r\nd2 $ s "b"\r\n')
    assert a.body == 'd1 $ s "a"\r' and b.body == 'd2 $ s "b"\r'


def test_block_at():
    t = 'd1 $ s "a"\n\n\nd2 $ s "b"'; bs = split_blocks(t)
    assert block_at(bs, 3).slot == 1 and block_at(bs, 11).slot == 1 and block_at(bs, 14).slot == 2
    assert block_at(split_blocks('\n\nd1 $ s "a"'), 0) is None


def test_last_patterns_keeps_last_per_slot_in_document_order():
    bs = split_blocks('d1 $ s "a"\n\nd2 $ s "b"\n\nd1 $ s "c"\n\nhush')
    assert [b.body for b in last_patterns(bs)] == ['d2 $ s "b"', 'd1 $ s "c"']


def test_fnv1a_vectors():
    assert (fnv1a(""), fnv1a("a"), fnv1a("foobar")) == (0x811C9DC5, 0xE40C292C, 0xBF9CF968)


def test_byte_to_char():
    assert [byte_to_char("a🎹b", i) for i in (0, 1, 3, 5, 6)] == [0, 1, 1, 2, 3]


def test_parse_synth():
    assert parse_synth('synth 4 "glasspad"') == SynthLine(4, "glasspad", None)
    assert parse_synth('synth 4 "fat/glasspad" 3') == SynthLine(4, "fat/glasspad", 3)
    for bad in ('synth "x"', 'synth 0 "x"', 'synth 4 x', 'synth 4 "x" 0', 'synth 4 "x" 2 2'):
        with pytest.raises(ValueError, match='synth 4 "name"'):
            parse_synth(bad)


def test_jump_slot_is_one_to_four_ascii_digits_then_space_dollar_or_end():
    for body, slot in (
        ("jumpMod 12 4 $ s \"a\"", 12),
        ("jumpIn 1234 4", 1234),
        ("jumpMod 3$ s \"a\"", 3),
        ("jumpMod 3", 3),
        ("jumpMod\t3\t4", 3),
    ):
        assert bodies(body) == [("pattern", slot, body)]
    for body in ("jumpMod 12345 4", "jumpMod 3x 4", "jumpMod 3\u0663 4", "jumpIn x", "jumpMod 3\u00a04"):
        assert bodies(body) == [("pattern", None, body)], body


def test_jump_without_slot_is_left_out_of_last_patterns():
    bs = split_blocks('d1 $ s "a"\n\njumpMod x 4 $ s "b"\n\njumpMod 12345 4')
    assert [b.body for b in last_patterns(bs)] == ['d1 $ s "a"']


def test_vertical_tab_and_form_feed_make_a_line_blank():
    assert len(split_blocks('d1 $ s "a"\n\v\nd1 $ s "b"')) == 2
    assert len(split_blocks('d1 $ s "a"\n\f\n# x')) == 2


def test_parse_synth_accepts_leading_whitespace_and_crlf():
    assert parse_synth('  synth 4 "x"') == SynthLine(4, "x", None)
    assert parse_synth('\tsynth 4 "x" 2\r') == SynthLine(4, "x", 2)
    kind = split_blocks('d1 $ s "a"\n\n  synth 4 "x"')[1]
    assert kind.kind == "synth" and parse_synth(kind.body) == SynthLine(4, "x", None)


def test_parse_synth_is_ascii_only_and_single_line():
    for bad in (
        'synth 4 "a\nb"',
        'synth 4 "a\r"',
        'synth\u00a04 "x"',
        'synth 4\u00a0"x"',
        'synth \u0664 "x"',
        'synth 4 "x" \u0663',
        'synth 4 "x"\n# gain 1',
    ):
        with pytest.raises(ValueError, match='synth 4 "name"'):
            parse_synth(bad)


def test_versions_of_a_long_block_take_no_memory():
    tracemalloc.start()
    try:
        for i in range(500):
            split_blocks('d1 $ s "' + "bd " * 7000 + f'{i}"')
        assert tracemalloc.get_traced_memory()[0] < 1_000_000
    finally:
        tracemalloc.stop()
