# Modular-Trackular mods. SPDX-License-Identifier: MIT
"""The Pattern screen's fourth page of buttons (Acid Fill's design, "Page 4"): the mods' buttons take page 3's
five free buttons in list order, and a sixth goes to page 4. Live's button is on page 4 too, always left of More,
while its Config -> Mods switch is on. The page exists only for one of these.

1. Humanize, Copy to, Trk Len, Visual, Arp Fill and Acid Fill on: More goes 1, 2, 3, 4, 1. Page 4 has
   Acid Fill under button 0, and the dots under More show four pages.
2. Visual off: five buttons, so three pages, three dots, and Acid Fill is on page 3 (the last of the five).
3. Only Arp Fill on: CE's three pages, three dots.
4. Live's switch on: four pages, with Live under button 6 of the fourth, whatever other mods are on, in edit mode and
   out of it; it opens the Live screen (tools/emu/test_live.py's screen section has the screen itself), and Back
   leaves it. The project's own switch for Live counts for nothing.

    python tools/emu/test_patternpage4.py <axf> <source project> [mods|live]     1 to 3, or 4; else all
"""
from __future__ import annotations

import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_arpfill_test_projects as projects  # noqa: E402
import test_arpfill_screen as t  # noqa: E402

failures = 0
HUMANIZE, VISUALIZER, COPYPATTERN, TRACKLEN, ARPFILL, ACIDFILL, LIVE = 1, 5, 9, 12, 18, 20, 21
MOD_COUNT = 22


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


def mods_cfg(*mods: int) -> bytes:
    """Mods/mods.cfg, the unit's own switches"""
    payload = struct.pack("<BBH", 0, 1, MOD_COUNT) + switches(*mods)
    return b"MTC1" + struct.pack("<HHI", 1, len(payload), zlib.crc32(payload)) + payload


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


def pages(source: Path, mods: tuple[int, ...], name: str, live: bool = False, edit: bool = True, then=None):
    """The Pattern screen's pages as More goes through them: [(labels, dots, frame)], 6 presses long. live: the unit's
    switch. then: called with the Ui after that."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = projects.make(source, Path(tmp), name, 0x40, [(0, 1, switches(*mods))])
        u = t.Ui(Path(sys.argv[1]), folder)
        u.r.sd.dirs.add("Mods")
        u.r.sd.files["Mods/mods.cfg"] = mods_cfg(*((LIVE,) if live else ()))
        check(u.start(name), f"{name}: the project opens on the Pattern screen")
    u.press(t.SONG)
    u.press(t.PATTERN)
    if edit:
        u.press(t.REC)
    out = []
    for _ in range(6):
        f = u.r.shoot()
        out.append((t.labels(f), dots(f), f))
        u.press(t.BUTTON[7])
    if then:
        then(u)
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    source, part = Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else ""
    if part != "live":
        the_mods(source)
    if part != "mods":
        lives(source)
    print(f"{failures} failures")
    return 1 if failures else 0


def the_mods(source: Path) -> None:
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


def lives(source: Path) -> None:
    p = pages(source, (HUMANIZE, COPYPATTERN, TRACKLEN, VISUALIZER, ARPFILL, ACIDFILL), "P4 six Live", live=True)
    check(at(p[3][2], "Acid Fill") == [0] and at(p[3][2], "Live") == [6], "six buttons and Live: Acid Fill under 0, Live under 6",
          str(p[3][0]))
    check(p[4][0] == p[0][0] and [x[1] for x in p] == [4] * 6, "six buttons and Live: four pages", str([x[1] for x in p]))
    check(not any(at(x[2], "Live") for x in p[:3]), "Live is on no other page")

    for edit in (True, False):
        what = f"Live alone, edit mode {'on' if edit else 'off'}"

        def through(u):
            u.press(t.BUTTON[7])                    # from page 3, where six presses end, to page 4
            f = u.r.shoot()
            check(at(f, "Live") == [6], f"{what}: page 4 again", str(t.labels(f)))
            grey = {c for _, y, _, s, c in f.texts if s == "Live" and y >= t.LABELS[1]}
            check(grey == {0x777777}, f"{what}: not greyed out", str(grey))
            u.press(t.BUTTON[6])
            f = u.r.shoot()
            check("Live mode" in f.strings(), f"{what}: the button opens the Live screen", str(f.strings()[:4]))
            u.press(t.BUTTON[7])
            f = u.r.shoot()
            check("Live mode" not in f.strings() and "More" in f.strings(), f"{what}: Back leaves it", str(f.strings()[:4]))

        p = pages(source, (), "P4 Live", live=True, edit=edit, then=through)
        check(at(p[3][2], "Live") == [6] and [x[1] for x in p[:4]] == [4] * 4, f"{what}: on page 4", str(p[3][0]))
        check(p[4][0] == p[0][0], f"{what}: More goes 1, 2, 3, 4, 1")

    p = pages(source, (LIVE,), "P4 no Live")
    check(p[3][0] == p[0][0] and [x[1] for x in p[:4]] == [3] * 4, "Live's switch off: three pages, whatever the project says")


if __name__ == "__main__":
    sys.exit(main())
