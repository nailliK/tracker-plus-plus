# SPDX-License-Identifier: GPL-3.0-or-later
"""What to suggest at the cursor. Looks at the cursor's line only, so it is fast in a long file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from tracker_live.document import _starts_statement
from tracker_live.session import Library, short_name

# In mini-notation these end a word; `.` does too, when it stands alone.
_SEPARATORS = set(" \t[]<>(){}*!~,|@?%/:")
# ... and these take a number, which is not a name.
_NUMBER_AFTER = set("*!@?%/:")
_NAME = re.compile(r"[A-Za-z0-9_']*\Z")


@dataclass(frozen=True)
class Context:
    kind: Literal["sound", "patch", "function"]
    prefix: str
    start: int  # offset where the prefix begins; accepting replaces text[start:offset]


@dataclass(frozen=True)
class Candidate:
    text: str
    detail: str


def _code(line: str) -> tuple[str, int | None]:
    """The line without comments and with its strings emptied (`""`), and where a string is left open.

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
                return "".join(out), i
            out.append('""')
            i = end + 1
        elif line.startswith("--", i):
            break
        else:
            out.append(line[i])
            i += 1
    return "".join(out), None


def _block_start(text: str, begin: int) -> int:
    """Where the block holding the line that begins at `begin` starts: only its own lines are read."""
    while begin > 0 and not _starts_statement(text[begin : begin + 8]):
        before = text.rfind("\n", 0, begin - 1) + 1
        if text[before : begin - 1].strip(" \t\v\f\r") == "":
            break
        begin = before
    return begin


def _is_sound_string(code: str) -> bool:
    """Whether a string that follows `code` holds sound names: it is the argument of `s` or `sound`."""
    names = ("s", "sound")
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
    code, quote = _code(line)
    start = _block_start(text, begin)
    if quote is not None:
        inside = line[quote + 1 :]
        if text.startswith("synth", start):
            return Context("patch", inside, begin + quote + 1)
        before = text[start:begin]
        earlier = " ".join(_code(l)[0] for l in before.split("\n"))
        if not _is_sound_string(earlier + " " + code):
            return None
        return _sound(inside, offset)
    if text.startswith("synth", start) or line.lstrip().startswith("--"):
        return None
    prefix = _NAME.search(code).group()  # type: ignore[union-attr]
    if not prefix or prefix[0].isdigit() or len(prefix) == len(line):
        return None  # nothing typed, a number, or a statement's first word
    before = code[: len(code) - len(prefix)]
    if before.endswith(".") and before[-2:-1].isdigit():
        return None  # the end of a number: 0.5
    return Context("function", prefix, offset - len(prefix))


def _sound(inside: str, offset: int) -> Context | None:
    if inside.count("(") > inside.count(")"):
        return None  # a Euclidean rhythm: numbers
    i = len(inside)
    while i > 0 and inside[i - 1] not in _SEPARATORS and not _lone_dot(inside, i - 1):
        i -= 1
    if i > 0 and (inside[i - 1] in _NUMBER_AFTER or _lone_dot(inside, i - 1)):
        return None
    if inside[i:].isdigit():
        return None  # a number
    return Context("sound", inside[i:], offset - (len(inside) - i))


def _lone_dot(s: str, i: int) -> bool:
    return s[i] == "." and (i == 0 or s[i - 1] in " \t")


def candidates(ctx: Context, lib: Library, limit: int = 50) -> list[Candidate]:
    if ctx.kind == "sound":
        found = [(i["name"], "instrument") for i in lib.instruments if "name" in i]
        synths = [s for s in lib.synths if "name" in s]
        found += [(s["name"], _synth_detail(s)) for s in synths]
        found += [(f"syn{s['slot']}", _synth_detail(s)) for s in synths if "slot" in s]
    elif ctx.kind == "patch":
        counts: dict[str, int] = {}
        for p in lib.patches:
            counts[p.get("name", "")] = counts.get(p.get("name", ""), 0) + 1
        found = []
        for p in lib.patches:
            name = p.get("name", "")
            if not name:
                continue
            text = f"{short_name(p.get('engine', ''))}/{name}" if counts[name] > 1 else name
            found.append((text, f"{p.get('engine', '')} · {p.get('patch', '')}"))
    else:
        found = [(f["name"], f.get("sig", "")) for f in lib.functions if f.get("kind") != "op" and "name" in f]
    needle = ctx.prefix.lower()
    seen: set[str] = set()
    front: list[Candidate] = []
    back: list[Candidate] = []
    for text, detail in found:
        if text in seen:
            continue
        seen.add(text)
        at = text.lower().find(needle)
        if at == 0:
            front.append(Candidate(text, detail))
        elif at > 0:
            back.append(Candidate(text, detail))
    return (front + back)[:limit]


def _synth_detail(s: dict) -> str:
    return f"synth {s.get('slot', '?')} · {s.get('engine', '')}"
