# SPDX-License-Identifier: GPL-3.0-or-later
"""The real program in a terminal, with a Tracker that sends what none should."""

import re
import subprocess
import time

from test_cli import terminal  # noqa: F401
from test_link import HELLO, device  # noqa: F401

# Each would change the terminal's title or its colours, or be a command of which this text is a part.
ODD = [r"\x1b]0;PWNED\x07", "\x1b[31337m", r"\xc2\x9b31337m", "\x9b31337m", "\x1b]0;PWNED\x07"]
# Either introducer, with no more than parameters between it and the mark.
REACHED = re.compile(rb"(?:\x1b[\[\]]|\xc2\x9b|\x9b)[\d;]*(?:PWNED|31337)")
SILENT = "state=stopped hash=00000000 next=00000000 muted=0"


def test_text_from_the_tracker_is_never_a_command_for_the_terminal(terminal, device, tmp_path):  # noqa: F811
    odd = "".join(ODD)

    def answer(id, words, body):
        match words:
            case ["list", "patches"]:
                return [f'@{id} item engine="F{odd}" patch="{odd}" name="b{odd}" voices=4', f"@{id} ok"]
            case ["list", "instruments"]:
                return [f'@{id} item i=0 kind=oneshot slices=0 name="b{odd}"', f"@{id} ok"]
            case ["eval", _] if b"refused" in body:
                return [f'@{id} err code=check msg="refused {odd}"']
        return [f"@{id} ok"]

    d = device(answer, hello=HELLO.replace('"fake"', f'"fake{odd}"'))
    t = terminal("--port", d.path, str(tmp_path / "set.tidal"))
    t.wait_for("● fake")
    t.type(b"d1 $ refused\x05")
    t.wait_for("refused ")
    t.type(b"\x1b[A")
    d.send(f'@! warn code=name slot=2 msg="warned {odd}"')
    d.send(f'@! slot slot=1 {SILENT} err="failed {odd}" errhash=00000001')
    t.wait_for("failed ")
    t.type(b"\x10")  # ^P
    t.wait_for("Insert: ")
    t.wait_for("instrument")
    t.read(0.2)
    shown = re.sub(rb"\x1b\[[\d;]*m", b"", t.output)
    assert shown.count(b"PWNED") >= 4  # it is there, as text
    assert not REACHED.findall(t.output)


def test_impossible_limits_do_not_freeze_the_editor(terminal, device, tmp_path):  # noqa: F811
    d = device(hello=HELLO.replace("patterns=16", "patterns=400000000"))
    t = terminal("--port", d.path, str(tmp_path / "set.tidal"))
    t.wait_for("○ Can't use this Tracker: patterns=400000000")
    t.type(b"abc")
    t.wait_for("c")
    t.type(b"\x05")
    t.wait_for("Not connected to a Tracker")
    time.sleep(0.3)
    kilobytes = int(subprocess.run(["ps", "-o", "rss=", "-p", str(t.process.pid)], capture_output=True).stdout)
    assert kilobytes < 300_000 and d.commands() == ["hello"]
    t.type(b"\x0f")
    t.wait_for("Saved set.tidal")
    assert (tmp_path / "set.tidal").read_text() == "abc\n"
    t.type(b"\x18")
    assert t.ended() == 0 and t.is_clean()
