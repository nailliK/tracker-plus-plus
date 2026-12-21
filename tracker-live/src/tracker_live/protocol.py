# SPDX-License-Identifier: GPL-3.0-or-later
"""Encode requests and parse device lines, as defined in docs/protocol.md.

No I/O here. Positions and lengths on the wire are UTF-8 bytes.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

PROTOCOL_VERSION = 2

MAX_ID = 2147483647

# What the numbers in the reply to `hello` can be. Far more than any Tracker has: a number out of these bounds is
# a mistake in its firmware, and using it could take all of the computer's memory.
MOST = 256  # slots and voices
MOST_BYTES = 65536
LIMITS = {
    "patterns": (1, MOST), "tracks": (0, MOST), "synths": (0, MOST), "voices": (0, MOST), "body": (64, MOST_BYTES),
    "voicetotal": (0, MOST),
}  # fmt: skip
MOST_CPS = 1000
MOST_CYCLES = 999999
MAX_CLOCK = 2**32 - 1  # ms

_KEY = re.compile(rb"[A-Za-z0-9_]+\Z")
_EVENT_TYPE = re.compile(rb"[a-z][a-z0-9_]*\Z")
_NUMBER = re.compile(r"[0-9]{1,20}")
_DECIMAL = re.compile(r"[0-9]{1,20}(?:\.[0-9]{1,20})?")
_STEP = re.compile(r"([0-9]+):([0-9a-fA-F]{8}):([0-9]+)-([0-9]+):([0-9]+):([0-9]+)\Z")
_HEX = b"0123456789abcdefABCDEF"
_SIMPLE_ESCAPES = {ord('"'): b'"', ord("\\"): b"\\", ord("n"): b"\n"}


@dataclass(frozen=True)
class LitStep:
    """One sounding step: a byte range of the body, and when it sounds (ms)."""

    slot: int
    hash: int
    start: int
    end: int
    at: int
    dur: int


@dataclass(frozen=True)
class Message:
    kind: Literal["ok", "item", "err", "event"]
    id: int | None  # None for events
    name: str  # event type, else ""
    fields: dict[str, str]  # the values can be drawn as they are: see `_printable`
    lit: tuple[LitStep, ...] = ()


def whole_number(text: str | None, least: int, most: int) -> int | None:
    """A whole number from the device. None if it isn't one, or out of these bounds. Every one is read with this."""
    if text is None or not _NUMBER.fullmatch(text):
        return None
    return value if least <= (value := int(text)) <= most else None


def tempo(text: str | None) -> float | None:
    """Cycles per second. None if it can't be one."""
    return _decimal(text, MOST_CPS)


def cycles(text: str | None) -> float | None:
    """The Tracker's place in the music, in cycles since Play. None if it can't be one."""
    return _decimal(text, MOST_CYCLES)


def _decimal(text: str | None, most: int) -> float | None:
    if text is None or not _DECIMAL.fullmatch(text):
        return None
    return value if (value := float(text)) <= most else None


def read_limits(hello: dict[str, str]) -> tuple[dict[str, int], str]:
    """The limits in the reply to `hello`, and the first field that is missing or impossible, or "".

    `live` is no limit, but as needed: without it nobody knows whether the device takes requests.
    """
    limits, problem = {}, ""
    for name, bounds in LIMITS.items():
        value = whole_number(hello.get(name), *bounds)
        if value is not None:
            limits[name] = value
        elif not problem:
            problem = _what_is_there(hello, name)
    if not problem and hello.get("live") not in ("on", "off"):
        problem = _what_is_there(hello, "live")
    return limits, problem


def _what_is_there(hello: dict[str, str], name: str) -> str:
    text = hello.get(name, "")
    return f"{name}={text if len(text) <= 12 else text[:11] + '…'}" if name in hello else f"no {name}"


def _printable(text: str) -> str:
    """The text without anything that a terminal could take for a command, or that can't be drawn.

    Every value that the device sends goes through here, and nowhere else. What replaces a character has as many
    bytes in UTF-8, so that the names made from it byte by byte (`patch_token`) are still those of the device.
    """
    return text if text.isprintable() else "".join(c if c.isprintable() else _stand_in(c) for c in text)


def _stand_in(c: str) -> str:
    if c in "\t\n\v\f\r":
        return " "
    return ("?", "·", "\N{REPLACEMENT CHARACTER}", "··")[len(c.encode()) - 1]


def _check_word(text: str, what: str) -> str:
    bad = not text or any(c.isspace() or unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text)
    if bad:
        raise ValueError(f"{what} must be non-empty text without spaces or control characters: {text!r}")
    return text


def encode_request(id: int, command: str, *args: object, body: bytes | None = None) -> bytes:
    """Build one request. With a body, its byte length is appended as the last argument.

    The caller enforces the line and body limits (from `hello`) and passes a body
    only for `eval` and `synth`.
    """
    if isinstance(id, bool) or not isinstance(id, int) or not 1 <= id <= MAX_ID:
        raise ValueError(f"id must be 1..{MAX_ID}: {id!r}")
    words = [str(id), _check_word(command, "command")]
    words += [_check_word(str(arg), "argument") for arg in args]
    if body is not None:
        words.append(str(len(body)))
    return " ".join(words).encode("utf-8") + b"\n" + (body or b"")


def _unquote(data: bytes, i: int) -> tuple[str, int] | None:
    """Read a quoted value whose opening quote is at data[i]. Returns (text, index after it)."""
    out = bytearray()
    i += 1
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x22:  # closing quote
            return _printable(out.decode("utf-8", errors="replace")), i + 1
        if c != 0x5C:  # backslash
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            return None
        e = data[i + 1]
        if e in _SIMPLE_ESCAPES:
            out += _SIMPLE_ESCAPES[e]
            i += 2
        elif e == 0x78 and i + 3 < n and data[i + 2] in _HEX and data[i + 3] in _HEX:  # \xNN
            out.append(int(data[i + 2 : i + 4], 16))
            i += 4
        else:
            return None
    return None  # unterminated


def _parse_fields(data: bytes, i: int) -> dict[str, str] | None:
    """Parse ` key=value` pairs from data[i:], which starts at the space before each pair."""
    fields: dict[str, str] = {}
    n = len(data)
    while i < n:
        if data[i] != 0x20:
            return None
        while i < n and data[i] == 0x20:
            i += 1
        if i == n:
            break
        eq = data.find(b"=", i)
        if eq < 0 or not _KEY.match(data[i:eq]):
            return None
        key = data[i:eq].decode("ascii")
        i = eq + 1
        if i < n and data[i] == 0x22:
            parsed = _unquote(data, i)
            if parsed is None:
                return None
            fields[key], i = parsed
        else:
            end = data.find(b" ", i)
            end = n if end < 0 else end
            raw = data[i:end]
            if b'"' in raw:
                return None
            fields[key] = _printable(raw.decode("utf-8", errors="replace"))
            i = end
    return fields


def _parse_steps(text: str) -> tuple[LitStep, ...] | None:
    """None if they can't be read. A step with an impossible number is left out."""
    steps = []
    for part in text.split(",") if text else []:
        m = _STEP.match(part)
        if not m:
            return None
        slot, start, end = whole_number(m[1], 1, MOST), whole_number(m[3], 0, MOST_BYTES), whole_number(m[4], 0, MOST_BYTES)
        at, dur = whole_number(m[5], 0, MAX_CLOCK), whole_number(m[6], 0, MAX_CLOCK)
        if slot is None or start is None or end is None or at is None or dur is None:
            continue
        steps.append(LitStep(slot, int(m[2], 16), start, end, at, dur))
    return tuple(steps)


def parse_line(line: bytes) -> Message | None:
    """Parse one device line, with or without its line ending. None for anything else."""
    try:
        return _parse(bytes(line))
    except Exception:  # defensive: a stray line must never take the link down
        return None


def _parse(line: bytes) -> Message | None:
    if line.endswith(b"\n"):
        line = line[:-1]
    if line.endswith(b"\r"):
        line = line[:-1]
    if not line.startswith(b"@"):
        return None
    head_end = line.find(b" ")
    head_end = len(line) if head_end < 0 else head_end
    head = line[1:head_end]
    if head == b"!":
        rest = line[head_end:]
        while rest.startswith(b" "):
            rest = rest[1:]
        type_end = rest.find(b" ")
        type_end = len(rest) if type_end < 0 else type_end
        etype = rest[:type_end]
        if not _EVENT_TYPE.match(etype):
            return None
        fields = _parse_fields(rest, type_end)
        if fields is None:
            return None
        name = etype.decode("ascii")
        lit: tuple[LitStep, ...] = ()
        if name == "lit":
            if "steps" not in fields or "now" not in fields:
                return None
            parsed = _parse_steps(fields["steps"])
            if parsed is None:
                return None
            lit = parsed
        return Message("event", None, name, fields, lit)
    id = whole_number(head.decode("ascii", errors="replace"), 1, MAX_ID)
    if id is None:
        return None
    rest = line[head_end:]
    stripped = rest.lstrip(b" ")
    kind_end = stripped.find(b" ")
    kind_end = len(stripped) if kind_end < 0 else kind_end
    kind = stripped[:kind_end]
    if kind not in (b"ok", b"item", b"err"):
        return None
    fields = _parse_fields(stripped, kind_end)
    if fields is None:
        return None
    return Message(kind.decode("ascii"), id, "", fields)  # type: ignore[arg-type]
