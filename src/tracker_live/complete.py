# SPDX-License-Identifier: GPL-3.0-or-later
"""What to suggest at the cursor. Looks at the cursor's line only, so it is fast in a long file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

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


def _open_string(line: str) -> int | None:
    """Index in `line` of the quote of a string that is still open at its end, if any.

    None also when a comment begins outside a string: then there is nothing to complete.
    """
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote is None:
            if c == '"':
                quote = i
            elif line.startswith("--", i):
                return -1
        elif c == "\\":
            i += 1
        elif c == '"':
            quote = None
        i += 1
    return quote


def _word_before(line: str, quote: int) -> str:
    return _NAME.search(line[:quote].rstrip()).group()  # type: ignore[union-attr]


def context_at(text: str, offset: int) -> Context | None:
    offset = max(0, min(offset, len(text)))
    begin = text.rfind("\n", 0, offset) + 1
    line = text[begin:offset]
    quote = _open_string(line)
    if quote == -1:
        return None
    if quote is not None:
        inside = line[quote + 1 :]
        if line.startswith("synth"):
            return Context("patch", inside, begin + quote + 1)
        if _word_before(line, quote) not in ("s", "sound"):
            return None
        return _sound(inside, offset)
    if line.startswith(("synth", "-")) or line.lstrip().startswith("--"):
        return None
    prefix = _NAME.search(line).group()  # type: ignore[union-attr]
    if not prefix or prefix[0].isdigit() or len(prefix) == len(line):
        return None  # nothing typed, a number, or a statement's first word
    before = line[: len(line) - len(prefix)]
    if before.endswith("."):
        return None  # part of a number
    return Context("function", prefix, offset - len(prefix))


def _sound(inside: str, offset: int) -> Context | None:
    if inside.count("(") > inside.count(")"):
        return None  # a Euclidean rhythm: numbers
    i = len(inside)
    while i > 0 and inside[i - 1] not in _SEPARATORS and not _lone_dot(inside, i - 1):
        i -= 1
    if i > 0 and (inside[i - 1] in _NUMBER_AFTER or _lone_dot(inside, i - 1)):
        return None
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
