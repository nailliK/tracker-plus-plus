# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The Pattern screen's fourth page of buttons (Acid Fill's design, "Page 4"): the mods' buttons take page 3's
five free buttons in list order, and a sixth goes to page 4, which exists only then.

1. Humanize, Copy to, Trk Len, Visual, Arp Fill and Acid Fill on: More goes 1, 2, 3, 4, 1. Page 4 has
   Acid Fill under button 0, and the dots under More show four pages.
2. Visual off: five buttons, so three pages, three dots, and Acid Fill is on page 3 (the last of the five).
3. Only Arp Fill on: CE's three pages, three dots.

    python tools/emu/test_patternpage4.py <axf> <source project>
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_arpfill_test_projects as projects  # noqa: E402
import test_arpfill_screen as t  # noqa: E402

failures = 0
HUMANIZE, VISUALIZER, COPYPATTERN, TRACKLEN, ARPFILL, ACIDFILL = 1, 5, 9, 12, 18, 20
MOD_COUNT = 21


def check(cond: bool, name: str, detail: str = "") -> None:
    global failures
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures += 1


def switches(*mods: int) -> bytes:
    on = bytearray(MOD_COUNT)
    for mod in mods:
        on[mod] = 1
    return bytes(on)


def dots(frame) -> int:
    """The page dots CE draws under More: runs of pixels unlike the button's background along the dots' row"""
    y, back = 463, frame.pixel(702, 463)
    runs, inside = 0, False
    for x in range(702, 798):
        d = frame.pixel(x, y) != back
        runs += d and not inside
        inside = d
    return runs


def at(frame, text: str) -> list[int]:
    """The buttons (0-7) whose label's text is `text`"""
    return [x // 100 for x, y, _, s, _ in frame.texts if s == text and y >= t.LABELS[1]]


def pages(source: Path, mods: tuple[int, ...], name: str):
    """The Pattern screen's pages as More goes through them: [(labels, dots, frame)], 6 presses long"""
    with tempfile.TemporaryDirectory() as tmp:
        folder = projects.make(source, Path(tmp), name, 0x40, [(0, 1, switches(*mods))])
        u = t.Ui(Path(sys.argv[1]), folder)
        check(u.start(name), f"{name}: the project opens on the Pattern screen")
    u.press(t.SONG)
    u.press(t.PATTERN)
    u.press(t.REC)
    out = []
    for _ in range(6):
        f = u.r.shoot()
        out.append((t.labels(f), dots(f), f))
        u.press(t.BUTTON[7])
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    source = Path(sys.argv[2])

    p = pages(source, (HUMANIZE, COPYPATTERN, TRACKLEN, VISUALIZER, ARPFILL, ACIDFILL), "P4 six")
    check("Acid Fill" not in p[2][0] and "Arp Fill" in p[2][0], "six buttons: page 3 holds the first five", str(p[2][0]))
    check(at(p[3][2], "Acid Fill") == [0], "six buttons: page 4 has Acid Fill under button 0", str(p[3][0]))
    check(p[4][0] == p[0][0] and p[5][0] == p[1][0], "six buttons: More goes 1, 2, 3, 4, 1, 2",
          str([x[0] for x in p]))
    check(len({tuple(x[0]) for x in p[:4]}) == 4, "six buttons: the four pages differ")
    check([x[1] for x in p[:5]] == [4] * 5, "six buttons: the dots show four pages", str([x[1] for x in p]))

    p = pages(source, (HUMANIZE, COPYPATTERN, TRACKLEN, ARPFILL, ACIDFILL), "P4 five")
    check(at(p[2][2], "Acid Fill") == [6], "five buttons: Acid Fill is page 3's last", str(p[2][0]))
    check(p[3][0] == p[0][0], "five buttons: More goes 1, 2, 3, 1", str([x[0] for x in p]))
    check([x[1] for x in p[:4]] == [3] * 4, "five buttons: three dots, as CE", str([x[1] for x in p]))

    p = pages(source, (ARPFILL,), "P4 one")
    check(at(p[2][2], "Arp Fill") == [2] and p[3][0] == p[0][0], "one button: CE's three pages")
    check([x[1] for x in p[:4]] == [3] * 4, "one button: three dots", str([x[1] for x in p]))

    print(f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
