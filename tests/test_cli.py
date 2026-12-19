# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line. What needs a terminal runs in a pseudo-terminal."""

import fcntl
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
MAIN = "import sys; from tracker_live import cli; sys.exit(cli.main(sys.argv[1:]))"


class Terminal:
    """A program in a terminal of its own, of 80x24."""

    def __init__(self, home, *args, code=MAIN):
        self.master, self.slave = pty.openpty()
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        self.before = termios.tcgetattr(self.slave)
        env = {**os.environ, "TERM": "xterm-256color", "HOME": str(home), "TMPDIR": str(home)}
        self.process = subprocess.Popen(
            [sys.executable, "-c", code, *args],
            stdin=self.slave, stdout=self.slave, stderr=self.slave, env=env, start_new_session=True,
        )
        self.home, self.output = home, b""

    def read(self):
        while select.select([self.master], [], [], 0.02)[0]:
            self.output += os.read(self.master, 65536)

    def wait_for(self, text, since=0):
        end = time.monotonic() + LIMIT
        while text.encode() not in self.output[since:]:
            assert time.monotonic() < end, f"no {text!r} in {self.output[-2000:]!r}"
            self.read()

    def type(self, data):
        os.write(self.master, data)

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


def test_a_missing_simulator_is_built(built, monkeypatch, tmp_path):
    built("tracker-sim")
    calls = []

    def run(command, **kw):
        calls.append((command, kw["cwd"]))
        (tmp_path / "tracker-sim").write_text("")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "tracker-sim")
    monkeypatch.setattr(cli.subprocess, "run", run)
    cli.build_simulator()
    cli.build_simulator()  # it is there now
    assert calls == [(["make", "sim"], simproc.ROOT)]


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
    t.wait_for("Unsaved text")
    t.type(b"\x18")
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


def test_an_exception_leaves_the_terminal_clean(built, terminal):
    built("tracker-sim")
    bug = "from tracker_live.ui.app import TrackerLiveApp as A\ndef bug(*a): raise RuntimeError('a bug')\n"
    t = terminal("--sim", code=bug + "A.command_help = bug\n" + MAIN)
    t.wait_for("tracker-sim")
    t.type(b"\x07")
    assert t.ended() == 1 and t.is_clean()
    assert b"a bug" in t.output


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
