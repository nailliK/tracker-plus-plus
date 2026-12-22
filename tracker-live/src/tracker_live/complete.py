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
# As in the engine (kArpModes).
ARP_MODES = (
    "up", "down", "updown", "downup", "up&down", "down&up", "converge", "diverge", "disconverge",
    "pinkyup", "pinkyupdown", "thumbup", "thumbupdown",
)  # fmt: skip
# The notes behind each name. Those with the same notes are aliases. As in the engine (kChords).
CHORDS = {name: notes for names, notes in (
    ("major maj M", "0 4 7"),
    ("aug plus sharp5", "0 4 8"),
    ("six 6", "0 4 7 9"),
    ("sixNine six9 sixby9 6by9", "0 4 7 9 14"),
    ("major7 maj7 M7", "0 4 7 11"),
    ("major9 maj9 M9", "0 4 7 11 14"),
    ("major11 maj11 M11", "0 4 7 11 14 17"),
    ("major13 maj13 M13", "0 4 7 11 14 21"),
    ("add9", "0 4 7 14"),
    ("add11", "0 4 7 17"),
    ("add13", "0 4 7 21"),
    ("dom7", "0 4 7 10"),
    ("dom9", "0 4 7 14"),
    ("dom11", "0 4 7 17"),
    ("dom13", "0 4 7 21"),
    ("nine", "0 4 7 10 14"),
    ("eleven 11", "0 4 7 10 14 17"),
    ("thirteen 13", "0 4 7 10 14 17 21"),
    ("sevenFlat5 7f5", "0 4 6 10"),
    ("sevenSharp5 7s5", "0 4 8 10"),
    ("sevenFlat9 7f9", "0 4 7 10 13"),
    ("sevenFlat10 7f10", "0 4 7 10 15"),
    ("sevenSharp5flat9 7s5f9", "0 4 8 10 13"),
    ("elevenSharp 11s", "0 4 7 10 14 18"),
    ("minor min m", "0 3 7"),
    ("minorSharp5 msharp5 mS5", "0 3 8"),
    ("minor6 min6 m6", "0 3 7 9"),
    ("minorSixNine minor69 min69 minSixNine m69 mSixNine m6by9", "0 3 9 7 14"),
    ("minor7 min7 m7", "0 3 7 10"),
    ("minor9 min9 m9", "0 3 7 10 14"),
    ("minor11 min11 m11", "0 3 7 10 14 17"),
    ("minor13 min13 m13", "0 3 7 10 14 17 21"),
    ("minorMajor7 minMaj7 mmaj7", "0 3 7 11"),
    ("minor7flat5 minor7f5 min7flat5 min7f5 m7flat5 m7f5", "0 3 6 10"),
    ("minor7sharp5 minor7s5 min7sharp5 min7s5 m7sharp5 m7s5", "0 3 8 10"),
    ("minor7flat9 minor7f9 min7flat9 min7f9 m7flat9 m7f9", "0 3 7 10 13"),
    ("minor7sharp9 minor7s9 min7sharp9 min7s9 m7sharp9 m7s9", "0 3 7 10 15"),
    ("minor7sharp5flat9 m7sharp5flat9", "0 3 8 10 13"),
    ("minor11sharp m11sharp m11s", "0 3 7 10 14 18"),
    ("diminished dim", "0 3 6"),
    ("diminished7 dim7", "0 3 6 9"),
    ("one 1", "0"),
    ("five 5", "0 7"),
    ("sus2", "0 2 7"),
    ("sus4", "0 5 7"),
    ("sevenSus2 7sus2", "0 2 7 10"),
    ("sevenSus4 7sus4", "0 5 7 10"),
    ("nineSus4 ninesus4 9sus4", "0 5 7 10 14"),
    ("nineSharp5 9sharp5 9s5", "0 1 13"),
    ("minor9sharp5 minor9s5 min9sharp5 min9s5 m9sharp5 m9s5", "0 1 14"),
) for name in names.split()}  # fmt: skip
_NAME_REST = re.compile(r"[A-Za-z0-9_']*")


@dataclass(frozen=True)
class Context:
    kind: Literal["sound", "arp", "chord", "patch", "function"]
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
        if _is_string_of(("arp",), code):
            return _word("arp", inside, offset)
        return _chord(inside, offset) if "'" in inside and _is_string_of(("n", "note", "up"), code) else None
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
    ends = {"patch": set(' \t"'), "chord": _SEPARATORS | set("\"'")}.get(kind, _SEPARATORS | {'"'})
    return offset + next((i for i, c in enumerate(rest) if c in ends), len(rest))


def on_synth_line(text: str, offset: int) -> bool:
    """Whether the cursor is on a line, not a blank one, of a `synth` statement."""
    begin = text.rfind("\n", 0, offset) + 1
    line = text[begin:].partition("\n")[0]
    return line.strip() != "" and text.startswith("synth", _block_start(text, begin))


def _word(kind: Literal["sound", "arp", "chord"], inside: str, offset: int) -> Context | None:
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


def _chord(inside: str, offset: int) -> Context | None:
    """The chord's name behind the first quote of a step, as in `c'min`, `<c e>'min` and `c'<maj min`."""
    word = _word("chord", inside, offset)
    if word is None:
        return None
    _, quoted, name = word.prefix.partition("'")
    if not quoted:  # in a group of names?
        name = word.prefix
    before = inside[: len(inside) - len(name)] if quoted else inside[: (_open_groups(inside) or [0])[-1]]
    if "'" in name or not before.endswith("'"):
        return None
    root = before[:-1]
    if root.endswith((">", "]", "}")):
        group = _open_groups(root[:-1])
        if group and root[: group[-1]].endswith("'"):
            return None  # that group was the name, so this is a modifier
    elif (step := _word("chord", root, offset)) is None or "'" in step.prefix:
        return None
    return Context("chord", name, offset - len(name))


def _open_groups(inside: str) -> list[int]:
    """Where the groups begin that are not closed."""
    openers: list[int] = []
    for i, c in enumerate(inside):
        if c in "<[{":
            openers.append(i)
        elif c in ">]}" and openers:
            openers.pop()
    return openers


def _numbers_group(inside: str) -> bool:
    """Whether the cursor is in a group that follows a number operator, as in `kick*<2 3`."""
    return any(i > 0 and inside[i - 1] in _NUMBER_AFTER for i in _open_groups(inside))


def _lone_dot(s: str, i: int) -> bool:
    return s[i] == "." and (i == 0 or s[i - 1] in " \t")


def candidates(ctx: Context, lib: Library, limit: int | None = 50) -> list[Candidate]:
    """What fits the prefix: first those that begin with it. At most `limit`; None: all."""
    if ctx.kind == "sound":
        found = [(i["name"], "instrument") for i in lib.instruments if "name" in i]
        synths = [s for s in lib.synths if "name" in s]
        found += [(s["name"], _synth_detail(s)) for s in synths]
        found += [(f"syn{s['slot']}", _synth_detail(s)) for s in synths if "slot" in s]
    elif ctx.kind == "arp":
        found = [(mode, "arp") for mode in ARP_MODES]
    elif ctx.kind == "chord":
        found = sorted(CHORDS.items(), key=lambda chord: chord[0] != ctx.prefix)  # first what is there already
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
