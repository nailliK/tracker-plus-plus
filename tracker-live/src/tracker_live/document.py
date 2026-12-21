# SPDX-License-Identifier: GPL-3.0-or-later
"""Split a document into the blocks the player evaluates.

Mirrors the engine's parseFile (tidal/core/parse.cpp), plus `synth` as a statement.
Offsets are character offsets; the wire format uses UTF-8 bytes.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

# C isspace() in the "C" locale.
_SPACE = " \t\n\v\f\r"
_WORD = re.compile(r"[A-Za-z0-9_]+")
# The engine reads 1 to 4 ASCII digits, then whitespace, `$` or the end of the statement.
_SLOT = re.compile(r"\s*([0-9]{1,4})(?=[\s$]|\Z)", re.ASCII)


@dataclass(frozen=True)
class Block:
    kind: Literal["pattern", "setcps", "hush", "synth", "other"]
    slot: int | None  # 1-based dN for patterns (also jumpMod / jumpIn)
    comment_start: int  # == start when there is no comment above
    start: int  # first char of the statement's first line
    end: int  # end of its last line, newline excluded
    body: str  # text[start:end]


@dataclass(frozen=True)
class SynthLine:
    slot: int
    name: str
    voices: int | None


def _blank(line: str) -> bool:
    return line.strip(_SPACE) == ""


def _is_comment(line: str) -> bool:
    return line.lstrip(_SPACE).startswith("--")


def starts_statement(line: str) -> bool:
    if not line or line[0] in _SPACE:
        return False
    if line[0] == "d" and line[1:2].isascii() and line[1:2].isdigit():
        return True
    return line.startswith(("jumpMod", "jumpIn", "setcps", "hush", "synth"))


def _number(digits: str) -> int | None:
    """None if it is too large for the engine's `int`, and so for a slot. Any number of leading zeros is fine."""
    digits = digits.lstrip("0") or "0"
    return int(digits) if len(digits) <= 9 else None


def _classify(body: str) -> tuple[str, int | None]:
    # After a key press all blocks but one are the same. Every version of a long one would fill the memory.
    return _classify_short(body) if len(body) <= 200 else _classify_any(body)


def _classify_any(body: str) -> tuple[str, int | None]:
    m = _WORD.match(body.lstrip(_SPACE))
    word = m.group() if m else ""
    rest = body.lstrip(_SPACE)[len(word):]
    if word == "hush":
        return "hush", None
    if word == "setcps":
        return "setcps", None
    if word == "synth":
        return "synth", None
    if word in ("jumpMod", "jumpIn"):
        s = _SLOT.match(rest)
        return "pattern", _number(s.group(1)) if s else None
    if re.fullmatch(r"d[0-9]+", word):
        return "pattern", _number(word[1:])
    return "other", None


_classify_short = lru_cache(maxsize=4096)(_classify_any)


def split_blocks(text: str) -> list[Block]:
    blocks: list[Block] = []
    stmt_a = stmt_b = com_a = -1

    def flush() -> None:
        nonlocal stmt_a, stmt_b, com_a
        if stmt_a >= 0:
            body = text[stmt_a:stmt_b]
            kind, slot = _classify(body)
            blocks.append(Block(kind, slot, stmt_a if com_a < 0 else com_a, stmt_a, stmt_b, body))
        stmt_a = stmt_b = com_a = -1

    i = 0
    while i < len(text):
        a = i
        b = text.find("\n", i)
        if b < 0:
            b = len(text)
        i = b + 1
        line = text[a:b]
        if _blank(line):
            flush()
        elif _is_comment(line) and stmt_a < 0:
            if com_a < 0:
                com_a = a
        else:
            if starts_statement(line) and stmt_a >= 0:
                flush()
            if stmt_a < 0:
                stmt_a = a
            stmt_b = b
    flush()
    return blocks


def block_at(blocks: list[Block], offset: int) -> Block | None:
    """The last block that begins (comment included) at or before offset."""
    found = None
    for b in blocks:
        if b.comment_start <= offset:
            found = b
        else:
            break
    return found


def last_patterns(blocks: list[Block]) -> list[Block]:
    """The last pattern block per dN slot, in document order."""
    last = {b.slot: b for b in blocks if b.kind == "pattern" and b.slot is not None}
    keep = {id(b) for b in last.values()}
    return [b for b in blocks if id(b) in keep]


_SYNTH_SLOT = r"\s*synth\s+([0-9]+)"
_SYNTH = re.compile(_SYNTH_SLOT + r'\s+"([^"\r\n]+)"(?:\s+([0-9]+))?\s*', re.ASCII)


def synth_slot(body: str) -> int | None:
    """The slot that a synth line is about, also if there is a mistake further on."""
    m = re.match(_SYNTH_SLOT, body, re.ASCII)
    return _number(m[1]) if m else None


def parse_synth(body: str) -> SynthLine:
    m = _SYNTH.fullmatch(body)
    if m:
        slot, voices = _number(m[1]), _number(m[3]) if m[3] else None
        if slot and (voices or not m[3]):
            return SynthLine(slot, m[2], voices)
    raise ValueError('expected: synth 4 "name" or synth 4 "name" 3 (slot, quoted name, optional voices)')


def fnv1a(body: str) -> int:
    h = 0x811C9DC5
    for byte in body.encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return h


def byte_to_char(body: str, byte: int) -> int:
    """Char index of the character containing UTF-8 byte offset `byte`."""
    pos = 0
    for i, ch in enumerate(body):
        pos += len(ch.encode("utf-8"))
        if byte < pos:
            return i
    return len(body)
