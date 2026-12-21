# SPDX-License-Identifier: GPL-3.0-or-later
import random

import pytest

from tracker_live.protocol import (
    PROTOCOL_VERSION, LitStep, Message, cycles, encode_request, parse_line, read_limits, tempo, whole_number,
)
from tracker_live.session import patch_token


def test_version():
    assert PROTOCOL_VERSION == 2


def test_encode():
    assert encode_request(17, "eval", body=b"d1 $ s \"a\"") == b'17 eval 10\nd1 $ s "a"'
    assert encode_request(2, "mute", 4, "on") == b"2 mute 4 on\n"
    assert encode_request(3, "synth", 4, 0, body=b"pad") == b"3 synth 4 0 3\npad"


def test_encode_body_length_is_in_bytes():
    assert encode_request(1, "eval", body="é".encode()) == b"1 eval 2\n\xc3\xa9"


def test_encode_empty_body_still_sends_length():
    assert encode_request(1, "eval", body=b"") == b"1 eval 0\n"


@pytest.mark.parametrize("bad", ["", "a b", "a\nb", "a\r", "a\tb", "\x00", "a\x7f", "a\u00a0b", "a\u2028b"])
def test_encode_rejects_injection(bad):
    with pytest.raises(ValueError):
        encode_request(1, "mute", bad)


def test_encode_rejects_bad_command_and_id():
    for call in [(1, "x\ny"), (1, ""), (0, "hush"), (2**31, "hush")]:
        with pytest.raises(ValueError):
            encode_request(*call)
    assert encode_request(2**31 - 1, "hush") == b"2147483647 hush\n"


def test_parse_simple_replies():
    m = parse_line(b"@17 ok slot=4 hash=9c1f02aa\r\n")
    assert m == Message("ok", 17, "", {"slot": "4", "hash": "9c1f02aa"})
    assert parse_line(b"@3 ok").fields == {}
    assert parse_line(b"@3 item i=0 kind=oneshot name=\"bd_01\"\n").kind == "item"


def test_parse_quoted_fields():
    m = parse_line(rb'@18 err code=check pos=12:16 msg="say \"hi\" \\ \xc3\xa9"')
    assert (m.kind, m.id, m.fields["pos"], m.fields["msg"]) == ("err", 18, "12:16", 'say "hi" \\ é')


def test_parse_quoted_raw_utf8_and_newline_escape():
    m = parse_line('@1 ok name="é ü" msg="a\\nb" e=""'.encode())
    assert m.fields == {"name": "é ü", "msg": "a b", "e": ""}


ODD = ["\x1b]0;T\x07", "\x9b2J", "a\rb\tc\nd", "\x7f", "\u202ex\u2028", "\U000e0001", "é 鼓 ▶", "no\x85"]


@pytest.mark.parametrize("raw", [True, False])
@pytest.mark.parametrize("text", ODD)
def test_every_value_can_be_drawn_and_keeps_its_length(text, raw):
    """The length in bytes, as the Tracker's names are made byte by byte."""
    data = text.encode()
    if not raw or b"\n" in data:
        data = b"".join(b"\\x%02x" % c for c in data)
    for line in (b'@1 item engine="%s"', b'@! slot err="%s"', b'@1 err msg="%s"'):
        (value,) = parse_line(line % data).fields.values()
        assert value.isprintable() and len(value.encode()) == len(text.encode())
        assert patch_token(value) == patch_token(text)
        if text.isprintable():
            assert value == text


def test_a_value_without_quotes_can_be_drawn_too():
    assert parse_line(b"@1 ok device=a\x1b[2Jb").fields == {"device": "a?[2Jb"}


def test_parse_invalid_utf8_is_replaced():
    m = parse_line(rb'@1 ok a="\xff" b="x' + b"\xfe" + b'"')
    assert m.fields["a"] == "\ufffd" and m.fields["b"] == "x\ufffd"


def test_parse_event():
    m = parse_line(b'@! slot slot=4 state=playing hash=9c1f02aa err="boom"')
    assert (m.kind, m.id, m.name) == ("event", None, "slot")
    assert m.fields["err"] == "boom"
    assert parse_line(b"@! library") == Message("event", None, "library", {})


def test_parse_lit():
    m = parse_line(b"@! lit now=1000 steps=4:9c1f02aa:10-12:990:125,1:00000001:0-3:995:60")
    assert m.lit[0] == LitStep(4, 0x9C1F02AA, 10, 12, 990, 125) and len(m.lit) == 2
    assert m.lit[1] == LitStep(1, 1, 0, 3, 995, 60)
    assert m.fields["now"] == "1000"
    assert parse_line(b"@! lit now=1 steps=").lit == ()


@pytest.mark.parametrize("junk", [b"", b"boot ok", b"@", b"@x ok", b"@5", b'@5 ok a="unterminated',
                                  b"@! lit now=1 steps=broken", b"\xff\xfe@5 ok", b"@ok storage on"])
def test_junk_is_ignored(junk): assert parse_line(junk) is None


@pytest.mark.parametrize("junk", [
    b"@0 ok", b"@2147483648 ok", b"@-1 ok", b"@5 maybe", b"@5 ok novalue", b"@5 ok =x",
    b'@5 ok a="x"y', b'@5 ok a="\\q"', b'@5 ok a="\\x4"', b'@5 ok a="\\xzz"', b'@5 ok a="x\\',
    b"@! ", b"@! 9x", b"@! lit now=1", b"@! lit steps=1:2:3-4:5", b"@!lit", b"@5ok",
    b"@! lit steps=4:9c1f02aa:10-12:990:125,", b"@! lit steps=4:zz:10-12:990:125",
    b"@! lit steps=-4:9c1f02aa:10-12:990:125",
])
def test_more_junk(junk):
    assert parse_line(junk) is None


def test_parse_never_raises():
    rng = random.Random(1)
    alphabet = b'@! ="\\x0123456789abcdefokitemerrlitsteps:-,\r\n\xff\xc3'
    for _ in range(3000):
        line = bytes(rng.choice(alphabet) for _ in range(rng.randrange(0, 40)))
        result = parse_line(line)
        assert result is None or isinstance(result, Message)


# ---- numbers ---------------------------------------------------------------------------------------

NONSENSE = [None, "", "-1", "+1", " 1", "1 ", "1.0", "1e3", "0x1", "1_0", "²", "١", "zz", "9" * 5000]


@pytest.mark.parametrize("text", NONSENSE)
def test_what_is_no_number(text):
    assert whole_number(text, 0, 10**30) is None


def test_a_number_within_its_bounds():
    assert [whole_number(t, 1, 12) for t in ("0", "1", "012", "12", "13")] == [None, 1, 12, 12, None]


@pytest.mark.parametrize("text", [*NONSENSE[:5], "1e999", "inf", "nan", "1001", "١", "0x1", "1_0", "9" * 5000, "."])
def test_what_is_no_tempo(text):
    assert tempo(text) is None


def test_a_tempo():
    assert [tempo(t) for t in ("0", "0.575", "50", "1000")] == [0, 0.575, 50, 1000]


def test_cycles():
    assert [cycles(t) for t in ("0", "0.5731", "999999")] == [0, 0.5731, 999999]
    assert [cycles(t) for t in ("1000000", "-1", "1e3", "", None)] == [None] * 5


LIMITS = {"patterns": "16", "tracks": "8", "synths": "8", "voices": "8", "body": "4096", "voicetotal": "32"}
HELLO = {**LIMITS, "live": "on"}


@pytest.mark.parametrize("more", [
    {}, {"synths": "0", "voices": "0", "tracks": "0"}, {"synths": "12", "voices": "16"}, {"voicetotal": "0"}, {"voicetotal": "256"},
    {"patterns": "256", "synths": "256", "voices": "256", "tracks": "256", "body": "65536"}, {"body": "64"},
])  # fmt: skip
def test_limits_a_device_can_have(more):
    limits, problem = read_limits({"device": "x", **HELLO, **more})
    assert not problem and limits == {k: int(v) for k, v in (LIMITS | more).items()}


@pytest.mark.parametrize("name, value, problem", [
    ("patterns", "400000000", "patterns=400000000"), ("patterns", "0", "patterns=0"), ("patterns", "²", "patterns=²"),
    ("synths", "257", "synths=257"), ("voices", "", "voices="), ("tracks", "-1", "tracks=-1"),
    ("body", "63", "body=63"), ("voicetotal", "257", "voicetotal=257"), ("body", "9" * 5000, "body=99999999999…"),
])  # fmt: skip
def test_impossible_limits(name, value, problem):
    limits, what = read_limits({**HELLO, name: value})
    assert what == problem and name not in limits


def test_whether_live_is_on_must_be_said():
    assert read_limits(HELLO | {"live": "off"})[1] == ""
    assert read_limits(LIMITS)[1] == "no live"
    assert [read_limits(HELLO | {"live": text})[1] for text in ("1", "", "ON")] == ["live=1", "live=", "live=ON"]


@pytest.mark.parametrize("name", LIMITS)
def test_each_limit_must_be_there(name):
    assert read_limits({k: v for k, v in HELLO.items() if k != name})[1] == f"no {name}"


def test_missing_limits():
    assert read_limits({"patterns": "16"}) == ({"patterns": 16}, "no tracks")


def test_a_step_out_of_bounds_is_left_out():
    good = "4:9c1f02aa:10-12:990:125"
    bad = ["0:9c1f02aa:1-2:3:4", "257:9c1f02aa:1-2:3:4", "1:9c1f02aa:1-65537:3:4", f"1:9c1f02aa:1-2:{2**32}:4"]
    m = parse_line(f"@! lit now=1 steps={','.join([*bad, good, '1:9c1f02aa:1-2:3:' + '9' * 5000])}".encode())
    assert m.lit == (LitStep(4, 0x9C1F02AA, 10, 12, 990, 125),)
