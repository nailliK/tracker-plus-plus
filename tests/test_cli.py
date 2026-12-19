# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line. What needs a terminal runs in a pseudo-terminal."""

import asyncio
import fcntl
import json
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest

from tracker_live import cli, simproc

LIMIT = 30.0
ESCAPE_DELAY = 500  # ms
MAIN = "import sys; from tracker_live import cli; sys.exit(cli.main(sys.argv[1:]))"


class Terminal:
    """A program in a terminal of its own, of 80x24."""

    def __init__(self, home, *args, code=MAIN, controlling=False):
        self.master, self.slave = pty.openpty()
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        self.before = termios.tcgetattr(self.slave)
        env = {**os.environ, "TERM": "xterm-256color", "HOME": str(home), "TMPDIR": str(home)}
        # On a busy computer a key's bytes may come apart. After 100 ms Textual takes an arrow for Escape and text.
        env["ESCDELAY"] = str(ESCAPE_DELAY)
        self.process = subprocess.Popen(
            [sys.executable, "-c", code, *args],
            stdin=self.slave, stdout=self.slave, stderr=self.slave, env=env, start_new_session=True,
            # so that ^C typed in it gives SIGINT
            preexec_fn=(lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)) if controlling else None,
        )
        self.home, self.output = home, b""
        self.escaped = 0.0  # when Escape was typed last, and nothing since

    def read(self, quiet=0.02):
        """Until nothing has come for so many seconds."""
        while select.select([self.master], [], [], quiet)[0]:
            data = os.read(self.master, 65536)
            if not data:  # the session the terminal controlled has ended
                return
            self.output += data

    def wait_for(self, text, since=0, quiet=0.02):
        end = time.monotonic() + LIMIT
        while text.encode() not in self.output[since:]:
            assert time.monotonic() < end, f"no {text!r} in {self.output[-2000:]!r}"
            self.read(quiet)

    def type(self, data):
        if self.escaped and not data.startswith(b"\x1b"):  # too early, it would be a part of the same key
            time.sleep(max(0, self.escaped + ESCAPE_DELAY / 1000 + 0.3 - time.monotonic()))
        os.write(self.master, data)
        self.escaped = time.monotonic() if data.endswith(b"\x1b") else 0.0

    def ended(self):
        end = time.monotonic() + LIMIT
        while self.process.poll() is None:
            assert time.monotonic() < end, "it didn't end"
            self.read()
        self.read()
        return self.process.returncode

    def is_clean(self):
        """The terminal is as it was: its mode, the normal screen, a visible cursor, no leftover simulator."""
        out = self.output
        return (
            termios.tcgetattr(self.slave) == self.before
            and out.rfind(b"\x1b[?1049l") > out.rfind(b"\x1b[?1049h") >= 0
            and out.rfind(b"\x1b[?25h") > out.rfind(b"\x1b[?25l")
            and out.rfind(b"\x1b[?1000l") > out.rfind(b"\x1b[?1000h")
            and not list(self.home.glob("tracker-live-*"))
        )

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        for fd in {self.master, self.slave}:
            os.close(fd)


@pytest.fixture
def terminal(tmp_path):
    started = []

    def start(*args, **kw):
        started.append(Terminal(tmp_path, *args, **kw))
        return started[-1]

    yield start
    for t in started:
        t.close()


def one_line(capsys):
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("tracker-live: ") and err.count("\n") == 1 and err.endswith("\n")
    return err


@pytest.mark.parametrize(
    "args, words",
    [
        (["--nope"], "--nope"),
        (["a.tidal", "b.tidal"], "b.tidal"),
        (["--port"], "--port"),
        (["--port", "/dev/null", "--sim"], "not allowed with"),
        (["--port", "/dev/there-is-no-such-port"], "/dev/there-is-no-such-port"),
        (["--port", __file__], "port"),
    ],
)
def test_one_clear_line_for_a_mistake(capsys, args, words):
    assert cli.main(args) != 0
    assert words in one_line(capsys)


def test_help(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "--sim" in out and "--port PATH" in out


def test_a_simulator_that_cannot_be_built(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "tracker-sim")
    monkeypatch.setattr(simproc, "ROOT", tmp_path)  # no Makefile
    assert cli.main(["--sim"]) == 1
    out, err = capsys.readouterr()
    last = err.splitlines()[-1]
    assert last.startswith("tracker-live: ") and "make sim" in last and str(tmp_path) in last


def test_a_missing_simulator_is_built(capfd, monkeypatch, tmp_path):
    (tmp_path / "Makefile").write_text("sim:\n\techo noise; echo built >> tracker-sim\n")
    monkeypatch.setattr(simproc, "ROOT", tmp_path)
    monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "tracker-sim")
    asyncio.run(cli.build_simulator())
    asyncio.run(cli.build_simulator())  # it is there now
    assert (tmp_path / "tracker-sim").read_text() == "built\n"
    assert "noise" not in "".join(capfd.readouterr())


def test_make_is_not_signalled_once_it_has_ended(monkeypatch, tmp_path):
    (tmp_path / "Makefile").write_text("sim:\n\ttrue\n")
    monkeypatch.setattr(simproc, "ROOT", tmp_path)
    monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "tracker-sim")
    signalled = []
    monkeypatch.setattr(os, "killpg", lambda *args: signalled.append(args))
    asyncio.run(cli.build_simulator())
    (tmp_path / "Makefile").write_text("sim:\n\tfalse\n")
    assert cli.main(["--sim"]) == 1
    assert signalled == []


def test_a_child_of_make_that_ignores_the_signal_is_killed(terminal, tmp_path):
    pid = tmp_path / "pid"
    (tmp_path / "Makefile").write_text(
        f"sim:\n\ttrap '' TERM; echo $$$$ > {pid}.new; mv {pid}.new {pid}; while true; do sleep 1; done\n"
    )
    t = terminal("--sim", code=REPLACED + MAIN)
    wait_until(pid.exists)
    t.process.send_signal(signal.SIGTERM)
    assert t.ended() == 128 + signal.SIGTERM
    wait_until(lambda: gone(int(pid.read_text())))


def test_a_simulator_that_does_not_start(capsys, monkeypatch, tmp_path):
    program = tmp_path / "tracker-sim"
    program.write_text("#!/bin/sh\necho 'it is broken' >&2\nexit 1\n")
    program.chmod(0o755)
    monkeypatch.setattr(simproc, "PROGRAM", program)
    assert cli.main(["--sim"]) == 1
    assert "it is broken" in one_line(capsys)


def test_with_the_simulator(built, terminal, tmp_path):
    built("tracker-sim")
    t = terminal("--sim")
    t.wait_for("untitled.tidal")
    t.wait_for("tracker-sim")
    t.type(b'd1 $ s "bd_01"\x05')
    t.wait_for("d1 ok")
    t.type(b"\x18")
    t.wait_for("Save changes?")
    t.type(b"n")
    t.wait_for("Stop the music?")
    t.type(b"y")
    assert t.ended() == 0 and t.is_clean()


def test_with_a_port(built, terminal, tmp_path):
    process = subprocess.Popen(
        [built("tracker-sim"), "--exit-with-stdin", "--link", tmp_path / "port"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    try:
        process.stdout.readline()
        t = terminal("--port", str(tmp_path / "port"), str(tmp_path / "set.tidal"))
        t.wait_for("set.tidal")
        t.wait_for("tracker-sim")
        t.type(b"\x18")
        assert t.ended() == 0 and t.is_clean()
        assert process.poll() is None
    finally:
        process.kill()
        process.communicate()


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_leaves_the_terminal_clean(built, terminal, sig):
    built("tracker-sim")
    t = terminal("--sim")
    t.wait_for("tracker-sim")
    t.process.send_signal(sig)
    assert t.ended() == 128 + sig and t.is_clean()
    assert b"Traceback" not in t.output


SIGNALS = [signal.SIGINT, signal.SIGTERM, signal.SIGHUP]
REPLACED = """
import os, pathlib
from tracker_live import simproc
home = pathlib.Path(os.environ["HOME"])
simproc.ROOT, simproc.PROGRAM = home, home / "tracker-sim"
"""


def gone(pid):
    """Whether the process has ended, also if its parent hasn't collected it."""
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return not state or state.startswith("Z")


def wait_until(check):
    end = time.monotonic() + LIMIT
    while not check():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.01)


@pytest.mark.parametrize("how", [*SIGNALS, "ctrl+c"])
def test_a_signal_during_the_build_ends_make_and_its_children(terminal, tmp_path, how):
    pids = tmp_path / "pids"
    (tmp_path / "Makefile").write_text(f"sim:\n\t(echo $$$$; echo $$PPID) > {pids}.new; mv {pids}.new {pids}; sleep 100; true\n")
    t = terminal("--sim", code=REPLACED + MAIN, controlling=True)
    wait_until(pids.exists)
    shell, make = (int(pid) for pid in pids.read_text().split())
    if how == "ctrl+c":
        t.type(b"\x03")
    else:
        t.process.send_signal(how)
    assert t.ended() == 128 + (signal.SIGINT if how == "ctrl+c" else how)
    wait_until(lambda: gone(shell) and gone(make))
    assert b"Traceback" not in t.output


@pytest.mark.parametrize("sig", SIGNALS)
def test_a_signal_while_the_simulator_starts_leaves_nothing(terminal, tmp_path, sig):
    program = tmp_path / "tracker-sim"
    program.write_text(f"#!/bin/sh\necho $$ > {tmp_path}/pid\nread line\n")  # ends with its standard input
    program.chmod(0o755)
    t = terminal("--sim", code=REPLACED + MAIN)
    wait_until(lambda: (tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip())
    assert list(tmp_path.glob("tracker-live-*"))
    t.process.send_signal(sig)
    assert t.ended() == 128 + sig
    assert not list(tmp_path.glob("tracker-live-*"))
    assert gone(int((tmp_path / "pid").read_text()))
    assert b"Traceback" not in t.output


BUG = "def bug(*a): raise RuntimeError('a bug')\n"
F5 = b"\x1b[15~"  # bound to nothing, so that Textual hands it on up to the app


def test_an_exception_in_textual_leaves_the_terminal_clean(built, terminal):
    built("tracker-sim")
    t = terminal("--sim", code=BUG + "from textual.app import App\nApp._on_key = bug\n" + MAIN)
    t.wait_for("tracker-sim")
    t.type(F5)
    assert t.ended() == 1 and t.is_clean()
    assert b"a bug" in t.output


@pytest.mark.faults("a bug")
def test_an_exception_of_ours_does_not_end_the_editor(built, terminal, tmp_path):
    built("tracker-sim")
    t = terminal("--sim", code=BUG + "from tracker_live.ui.app import TrackerLiveApp as A\nA.command_help = bug\n" + MAIN)
    t.wait_for("tracker-sim")
    t.type(b"\x07")
    t.wait_for("Something went wrong; details are in ~/.local/state/tracker-live/errors.log")
    assert "RuntimeError: a bug" in (tmp_path / ".local/state/tracker-live/errors.log").read_text()
    t.type(b"\x18")
    assert t.ended() == 0 and t.is_clean()


def test_the_end_of_the_terminal_ends_everything(built, terminal, tmp_path):
    built("tracker-sim")
    t = terminal("--sim")
    t.wait_for("tracker-sim")
    os.close(t.slave)
    os.close(t.master)
    t.master = t.slave = os.open(os.devnull, os.O_RDWR)
    t.process.send_signal(signal.SIGHUP)
    t.process.wait(LIMIT)
    assert not list(tmp_path.glob("tracker-live-*"))  # the simulator's folder


def test_the_script_is_declared():
    import tomllib

    project = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())["project"]
    assert project["scripts"] == {"tracker-live": "tracker_live.cli:main"}


RECOVER = "Recover unsaved text of set1.tidal from "


def texts_kept(home):
    folder = home / ".local/state/tracker-live/recovery"
    return [json.loads(f.read_text())["text"] for f in folder.glob("*.json")]


def test_after_a_kill_the_text_is_offered(terminal, tmp_path):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    t = terminal("--port", "/dev/ptmx", str(path))
    t.wait_for("set1.tidal")
    t.type(b"new ")
    wait_until(lambda: texts_kept(tmp_path) == ["new old"])
    t.process.kill()
    t.process.wait()
    t = terminal("--port", "/dev/ptmx", str(path))
    t.wait_for(RECOVER)
    t.type(b"y")
    t.wait_for("new")
    wait_until(lambda: texts_kept(tmp_path) == ["new old"] * 2)  # the one that was offered stays until a save
    t.type(b"\x0f")  # ^O
    t.wait_for("Saved set1.tidal")
    assert path.read_text() == "new old\n"
    t.type(b"\x18")
    assert t.ended() == 0 and t.is_clean()
    assert texts_kept(tmp_path) == []


@pytest.mark.parametrize("sig", SIGNALS)
def test_a_signal_keeps_the_last_change(terminal, tmp_path, sig):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    t = terminal("--port", "/dev/ptmx", str(path))
    t.wait_for("set1.tidal")
    t.type(b"zyx")
    t.wait_for("set1.tidal *")
    t.process.send_signal(sig)
    assert t.ended() == 128 + sig and t.is_clean()
    assert texts_kept(tmp_path) == ["zyxold"] or texts_kept(tmp_path) in (["zold"], ["zyold"])  # as far as it came
    assert path.read_text() == "old"


def test_a_crash_of_textual_keeps_the_last_change(terminal, tmp_path):
    t = terminal("--port", "/dev/ptmx", code=BUG + "from textual.app import App\nApp._on_key = bug\n" + MAIN)
    t.wait_for("untitled.tidal")
    t.type(b"abc" + F5)
    assert t.ended() == 1 and t.is_clean()
    assert texts_kept(tmp_path) == ["abc"]


def test_a_crash_in_textuals_input_thread_is_no_success(terminal, tmp_path):
    code = BUG + "from textual._xterm_parser import XTermParser\nold = XTermParser.feed\n"
    code += "XTermParser.feed = lambda self, data: bug() if '#' in data else old(self, data)\n"
    t = terminal("--port", "/dev/ptmx", code=code + MAIN)
    t.wait_for("untitled.tidal")
    t.type(b"abc")
    wait_until(lambda: texts_kept(tmp_path) == ["abc"])
    t.type(b"#")
    assert t.ended() == 1
    assert texts_kept(tmp_path) == ["abc"]


def test_invalid_bytes_on_the_keyboard_do_no_harm(terminal, tmp_path):
    t = terminal("--port", "/dev/ptmx")
    t.wait_for("untitled.tidal")
    t.type(b"a\xe9b\xff\xfec")
    wait_until(lambda: any("c" in text for text in texts_kept(tmp_path)))
    (text,) = texts_kept(tmp_path)
    assert text.replace("\ufffd", "") == "abc"
    t.type(b"\x18")
    t.wait_for("Save changes?")
    t.type(b"n")
    assert t.ended() == 0 and t.is_clean()
    assert texts_kept(tmp_path) == []


SLOW = """
import os, threading, time
from tracker_live import files
write, seen = os.write, []
def slow(fd, data):
    if threading.current_thread().name == "save" and data[:8] != b'{"path":':
        write(fd, data[:1])
        time.sleep(60)
    return write(fd, data)
os.write = slow
"""


@pytest.mark.parametrize("sig", SIGNALS)
def test_a_signal_during_a_save_leaves_no_temporary_file(terminal, tmp_path, sig):
    folder = tmp_path / "sets"
    folder.mkdir()
    path = folder / "set1.tidal"
    path.write_text("old")
    t = terminal("--port", "/dev/ptmx", str(path), code=SLOW + MAIN)
    t.wait_for("set1.tidal")
    t.type(b"x\x0f")
    wait_until(lambda: len(list(folder.iterdir())) == 2)
    t.process.send_signal(sig)
    assert t.ended() == 128 + sig and t.is_clean()
    assert list(folder.iterdir()) == [path] and path.read_text() == "old"
    assert texts_kept(tmp_path) == ["xold"]


HANGS = """
import threading, time
from tracker_live import files
right = files.flush
files.flush = lambda fd: time.sleep(600) if threading.current_thread().name == "save" else right(fd)
"""


def test_leaving_with_no_while_the_disk_hangs_keeps_the_newest_text(terminal, tmp_path):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    t = terminal("--port", "/dev/ptmx", str(path), code=HANGS + MAIN)
    t.wait_for("set1.tidal")
    t.type(b"a\x0fbc\x18")
    t.wait_for("Save changes? (Still writing; No keeps a copy if it fails)")
    t.type(b"n")
    assert t.ended() == 0 and t.is_clean()
    assert path.read_text() == "old" and texts_kept(tmp_path) == ["abcold"]
    assert not list(tmp_path.glob(".tracker-live-*"))
    t = terminal("--port", "/dev/ptmx", str(path))
    t.wait_for(RECOVER)


def test_leaving_with_no_when_no_copy_can_be_kept(terminal, tmp_path):
    path, folder = tmp_path / "set1.tidal", tmp_path / ".local/state/tracker-live/recovery"
    path.write_text("old")
    folder.mkdir(parents=True)
    folder.chmod(0o555)
    t = terminal("--port", "/dev/ptmx", str(path), code=HANGS + MAIN)
    t.wait_for("set1.tidal")
    t.type(b"a\x0fbc\x18")
    t.wait_for("Save changes? (Still writing; no copy can be kept)")
    t.type(b"n")
    assert t.ended() == 0 and t.is_clean()
    assert path.read_text() == "old" and not list(folder.iterdir())


def test_a_signal_when_every_disk_hangs(terminal, tmp_path):
    (tmp_path / "set1.tidal").write_text("old")
    code = "import time\nfrom tracker_live import files\nfiles.flush = lambda fd: time.sleep(600)\n"
    t = terminal("--port", "/dev/ptmx", str(tmp_path / "set1.tidal"), code=code + MAIN)
    t.wait_for("set1.tidal")
    t.type(b"a\x0fb")
    t.wait_for("set1.tidal *")
    t.process.send_signal(signal.SIGTERM)
    assert t.ended() == 128 + signal.SIGTERM and t.is_clean()
