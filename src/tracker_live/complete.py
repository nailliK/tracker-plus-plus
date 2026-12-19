# SPDX-License-Identifier: GPL-3.0-or-later
"""What to suggest at the cursor. Reads the cursor's line and the block it is in, not the whole
document, so it is fast in a long file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from tracker_live.document import starts_statement
from tracker_live.session import Library, patch_token

# In mini-notation these end a word; `.` does too, when it stands alone.
_SEPARATORS = set(" \t[]<>(){}*!~,|@?%/:")
# ... and these take a number, which is not a name.
_NUMBER_AFTER = set("*!@?%/:")
_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?)?")  # also empty
_NAME = re.compile(r"[A-Za-z0-9_']*\Z")
# `arp "upp"` gets an error that names the same ones.
ARP_MODES = (
    "up", "down", "updown", "downup", "up&down", "down&up", "converge", "diverge", "disconverge",
    "pinkyup", "pinkyupdown", "thumbup", "thumbupdown",
)  # fmt: skip
_NAME_REST = re.compile(r"[A-Za-z0-9_']*")


@dataclass(frozen=True)
class Context:
    kind: Literal["sound", "arp", "patch", "function"]
    prefix: str
    start: int  # offset where the prefix begins; accepting replaces text[start:offset]


@dataclass(frozen=True)
class Candidate:
    text: str
    detail: str


def _code(line: str) -> tuple[str, int | None, bool]:
    """The line without comments and with its strings emptied (`""`), where a string is left open,
    and whether a comment began.

    A string doesn't go on over a line break, and a backslash in it is nothing special. The open
    string's quote is not in the code; its place in `line` is the second value. A comment inside it
    is not one.
    """
    out: list[str] = []
    i = 0
    while i < len(line):
        if line[i] == '"':
            end = line.find('"', i + 1)
            if end < 0:
                return "".join(out), i, False
            out.append('""')
            i = end + 1
        elif line.startswith("--", i):
            return "".join(out), None, True
        else:
            out.append(line[i])
            i += 1
    return "".join(out), None, False


def _block_start(text: str, begin: int) -> int:
    """Where the block holding the line that begins at `begin` starts: only its own lines are read."""
    while begin > 0 and not starts_statement(text[begin : begin + 8]):
        before = text.rfind("\n", 0, begin - 1) + 1
        if text[before : begin - 1].strip(" \t\v\f\r") == "":
            break
        begin = before
    return begin


def _is_string_of(names: tuple[str, ...], code: str) -> bool:
    """Whether a string that follows `code` is the first argument of one of these functions."""
    head = code.rstrip(" \t\n$")
    if _NAME.search(head).group() in names:  # type: ignore[union-attr]
        return True
    depth = 0
    for i in range(len(head) - 1, -1, -1):  # the innermost bracket still open, e.g. `s (slow 2 `
        if head[i] == ")":
            depth += 1
        elif head[i] == "(":
            if depth == 0:
                return _NAME.search(head[:i].rstrip(" \t\n$")).group() in names  # type: ignore[union-attr]
            depth -= 1
    return False


def context_at(text: str, offset: int) -> Context | None:
    offset = max(0, min(offset, len(text)))
    begin = text.rfind("\n", 0, offset) + 1
    line = text[begin:offset]
    code, quote, commented = _code(line)
    start = _block_start(text, begin)
    if quote is not None:
        inside = line[quote + 1 :]
        if text.startswith("synth", start):
            return Context("patch", inside, begin + quote + 1)
        before = text[start:begin]
        earlier = " ".join(_code(l)[0] for l in before.split("\n"))
        code = earlier + " " + code
        if _is_string_of(("s", "sound"), code):
            return _word("sound", inside, offset)
        return _word("arp", inside, offset) if _is_string_of(("arp",), code) else None
    if commented or text.startswith("synth", start):
        return None
    prefix = _NAME.search(code).group()  # type: ignore[union-attr]
    if not prefix or prefix[0].isdigit() or len(prefix) == len(line):
        return None  # nothing typed, a number, or a statement's first word
    before = code[: len(code) - len(prefix)]
    if before.endswith(".") and before[-2:-1].isdigit():
        return None  # the end of a number: 0.5
    return Context("function", prefix, offset - len(prefix))


def name_end(text: str, offset: int, kind: str) -> int:
    """Where the name at the cursor ends: behind the cursor if that is in the middle of it."""
    line_end = text.find("\n", offset)
    rest = text[offset:] if line_end < 0 else text[offset:line_end]
    if kind == "function":
        return offset + _NAME_REST.match(rest).end()  # type: ignore[union-attr]
    name, quote, _ = rest.partition('"')
    if kind == "patch" and quote and "--" not in name:  # else the quote is, or may be, in a comment
        return offset + len(name)
    ends = set(' \t"') if kind == "patch" else _SEPARATORS | {'"'}
    return offset + next((i for i, c in enumerate(rest) if c in ends), len(rest))


def on_synth_line(text: str, offset: int) -> bool:
    """Whether the cursor is on a line, not a blank one, of a `synth` statement."""
    begin = text.rfind("\n", 0, offset) + 1
    line = text[begin:].partition("\n")[0]
    return line.strip() != "" and text.startswith("synth", _block_start(text, begin))


def _word(kind: Literal["sound", "arp"], inside: str, offset: int) -> Context | None:
    if inside.count("(") > inside.count(")"):
        return None  # a Euclidean rhythm: numbers
    i = len(inside)
    while i > 0 and inside[i - 1] not in _SEPARATORS and not _lone_dot(inside, i - 1):
        i -= 1
    if i > 0 and (inside[i - 1] in _NUMBER_AFTER or _lone_dot(inside, i - 1)):
        return None
    if _NUMBER.fullmatch(inside[i:]) and _numbers_group(inside):
        return None  # inside kick*<2 3>: numbers, not names
    return Context(kind, inside[i:], offset - (len(inside) - i))


def _numbers_group(inside: str) -> bool:
    """Whether the cursor is in a group that follows a number operator, as in `kick*<2 3`."""
    openers: list[int] = []
    for i, c in enumerate(inside):
        if c in "<[{":
            openers.append(i)
        elif c in ">]}" and openers:
            openers.pop()
    return any(i > 0 and inside[i - 1] in _NUMBER_AFTER for i in openers)


def _lone_dot(s: str, i: int) -> bool:
    return s[i] == "." and (i == 0 or s[i - 1] in " \t")


def candidates(ctx: Context, lib: Library, limit: int = 50) -> list[Candidate]:
    if ctx.kind == "sound":
        found = [(i["name"], "instrument") for i in lib.instruments if "name" in i]
        synths = [s for s in lib.synths if "name" in s]
        found += [(s["name"], _synth_detail(s)) for s in synths]
        found += [(f"syn{s['slot']}", _synth_detail(s)) for s in synths if "slot" in s]
    elif ctx.kind == "arp":
        found = [(mode, "arp") for mode in ARP_MODES]
    elif ctx.kind == "patch":
        counts: dict[str, int] = {}
        for p in lib.patches:
            counts[p.get("name", "")] = counts.get(p.get("name", ""), 0) + 1
        found = []
        for p in lib.patches:
            name = p.get("name", "")
            if not name:
                continue
            text = f"{patch_token(p.get('engine', ''))}/{name}" if counts[name] > 1 else name
            found.append((text, f"{p.get('engine', '')} · {p.get('patch', '')}"))
    else:
        found = [(f["name"], f.get("sig", "")) for f in lib.functions if f.get("kind") != "op" and "name" in f]
    needle = ctx.prefix.lower()
    seen: set[str] = set()
    front: list[tuple[str, str]] = []
    back: list[tuple[str, str]] = []
    for text, detail in found:
        if text in seen:
            continue
        seen.add(text)
        at = text.lower().find(needle)
        if at == 0:
            front.append((text, detail))
        elif at > 0:
            back.append((text, detail))
    return [Candidate(*names) for names in (front + back)[:limit]]


def _synth_detail(s: dict) -> str:
    return f"synth {s.get('slot', '?')} · {s.get('engine', '')}"
