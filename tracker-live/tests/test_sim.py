# SPDX-License-Identifier: GPL-3.0-or-later
"""The simulated Tracker (build/tracker-sim), over its virtual serial port."""

import os
import re
import signal
import statistics
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import serial

from tracker_live.complete import ARP_MODES
from tracker_live.protocol import encode_request, parse_line

CYCLE_MS = 1000 / 0.575
# The simulator's own times are whole milliseconds, so a wait can end up to 1 ms early.


def fnv(text: str) -> str:
    h = 2166136261
    for b in text.encode():
        h = (h ^ b) * 16777619 % 2**32
    return f"{h:08x}"


def wait_for(check, seconds=5.0):
    """The first true value of check(), which is tried until then."""
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.005)
    return value


class Client:
    """A host without any cleverness: requests one at a time, and every line it got with its arrival time."""

    def __init__(self, port: str):
        self.serial = serial.Serial(port, timeout=0.02)
        self.lines: list[tuple[float, bytes]] = []
        self.rest = b""
        self.id = 0

    def close(self):
        self.serial.close()

    def read(self):
        data = self.serial.read(self.serial.in_waiting or 1)
        now = time.monotonic()
        *whole, self.rest = (self.rest + data).split(b"\n")
        self.lines += [(now, line) for line in whole]

    def messages(self):
        return [(at, m) for at, line in self.lines if (m := parse_line(line))]

    def events(self, name):
        return [m for _, m in self.messages() if m.kind == "event" and m.name == name]

    def send(self, command, *args, body=None):
        self.id += 1
        self.serial.write(encode_request(self.id, command, *args, body=body))
        return self.id

    def ask(self, command, *args, body=None, seconds=3.0):
        """Returns the final reply and its items."""
        start = len(self.lines)
        id = self.send(command, *args, body=body)
        end = time.monotonic() + seconds
        while True:
            mine = [m for _, line in self.lines[start:] if (m := parse_line(line)) and m.id == id]
            if mine and mine[-1].kind != "item":
                return mine[-1], mine[:-1]
            assert time.monotonic() < end, f"no reply to {command} {args}"
            self.read()

    def eval(self, text):
        reply, _ = self.ask("eval", body=text.encode())
        assert reply.kind == "ok", reply
        return reply

    def wait_event(self, name, seconds=5.0, **fields):
        """The first event with these fields, old ones included."""

        def found():
            self.read()
            return next((m for m in self.events(name) if fields.items() <= m.fields.items()), None)

        return wait_for(found, seconds)

    def read_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.read()


class Sim:
    def __init__(self, process, port, notes):
        self.process, self.port, self.notes_file = process, port, notes
        self.clients: list[Client] = []

    def connect(self, port=None) -> Client:
        self.clients.append(Client(port or self.port))
        return self.clients[-1]

    def control(self, line):
        """What the user does on a Tracker+ (--tracker-plus)."""
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def notes(self):
        """(ms, "d1", rest) of every whole line in the note log."""
        text = self.notes_file.read_text()
        out = []
        for line in text[: text.rfind("\n") + 1].splitlines():
            ms, slot, rest = line.split(" ", 2)
            out.append((int(ms), slot, rest))
        return out


@pytest.fixture
def sim(built, tmp_path):
    """sim(*args) starts a simulator. All of them are stopped at the end, or go away with this process."""
    binary = built("tracker-sim")
    started: list[Sim] = []

    def start(*args, stdin=subprocess.PIPE, exit_with_stdin=True) -> Sim:
        if exit_with_stdin:
            args = ("--exit-with-stdin", *args)
        notes = tmp_path / f"notes{len(started)}"
        process = subprocess.Popen(
            [binary, "--notes", notes, *map(str, args)], stdin=stdin, stdout=subprocess.PIPE, text=True
        )
        started.append(Sim(process, "", notes))
        line = process.stdout.readline()
        assert line.startswith("port /dev/"), line
        started[-1].port = line.removeprefix("port ").strip()
        return started[-1]

    yield start
    for s in started:
        for c in s.clients:
            c.close()
        if s.process.poll() is None:
            s.process.kill()
        s.process.wait()
        if s.process.stdin:
            s.process.stdin.close()
        s.process.stdout.close()


def refused(binary, *args) -> str:
    """The message with which it doesn't start."""
    r = subprocess.run([binary, *map(str, args)], stdin=subprocess.PIPE, capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and r.stdout == "" and r.stderr, r
    return r.stderr


# ---- patterns ---------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
def test_notes_in_time(sim):
    s = sim()
    c = s.connect()
    c.eval('d1 $ s "bd_01*4"')
    notes = wait_for(lambda: len(n := s.notes()) >= 9 and n, 10)
    for i, (ms, slot, rest) in enumerate(notes):
        assert slot == "d1" and re.fullmatch(r"sample [1-8] bd_01 note=\d+ vel=\d+ dur=0", rest)
        assert abs(ms - notes[0][0] - i * CYCLE_MS / 4) <= 10


@pytest.mark.xdist_group("time")
def test_lit_steps_in_time(sim):
    s = sim()
    c = s.connect()
    text = 'd1 $ s "bd_01*4"'
    c.eval(text)
    c.ask("lit", "on")
    reply, _ = c.ask("status")
    clock = time.monotonic() * 1000 - int(reply.fields["now"])  # the device's zero, at most a round trip late
    c.read_for(5)
    steps = [(at * 1000 - clock, step) for at, m in c.messages() if m.name == "lit" for step in m.lit]
    notes = [ms for ms, _, _ in s.notes()]
    assert len(steps) >= 6
    print(f"lit: {max(arrived - step.at for arrived, step in steps):.1f} ms after the note at most")
    for arrived, step in steps:
        assert (step.slot, f"{step.hash:08x}", text[step.start : step.end], step.dur) == (1, fnv(text), "bd_01", 125)
        nearest = min(notes, key=lambda ms: abs(ms - step.at))
        assert abs(nearest - step.at) <= 10 and abs(arrived - nearest) <= 100


@pytest.mark.xdist_group("time")
def test_round_trip(sim):
    c = sim().connect()
    c.eval('d2 $ s "sn_01*8"')
    times = []
    for i in range(50):
        before = time.monotonic()
        c.eval(f'd1 $ s "bd_01*{i % 7 + 1} sn_01" # gain 0.{i + 10}')
        times.append((time.monotonic() - before) * 1000)
    print(f"round trip: median {statistics.median(times):.2f} ms, worst {max(times):.2f} ms")
    assert statistics.median(times) < 20 and max(times) < 50


def test_reopening_the_port(sim):
    s = sim()
    c = s.connect()
    text = 'd1 $ s "bd_01*8"'
    c.eval(text)
    c.ask("lit", "on")
    c.wait_event("slot", state="playing")
    c.close()
    before = len(s.notes())
    time.sleep(1)
    assert len(s.notes()) - before >= 3  # it plays on with nobody there
    c = s.connect()
    reply, items = c.ask("status")
    assert reply.kind == "ok" and [i.fields["hash"] for i in items] == [fnv(text)]
    c.read_for(0.7)
    assert not c.events("lit") and not c.events("slot")  # nothing from before, and lit is off again


@pytest.mark.xdist_group("time")
def test_held_up(sim):
    """After the Mac has slept it goes on from where it was, instead of playing everything it missed."""
    s = sim()
    c = s.connect()
    c.eval('d1 $ s "bd_01*8"')
    c.wait_event("slot", state="playing")
    before = int(c.ask("status")[0].fields["now"])
    s.process.send_signal(signal.SIGSTOP)
    time.sleep(2)
    s.process.send_signal(signal.SIGCONT)
    assert int(c.ask("status")[0].fields["now"]) - before < 1900
    notes = len(s.notes())
    time.sleep(1)
    assert 3 <= len(s.notes()) - notes <= 10


# ---- the project --------------------------------------------------------------------------------


def test_default_project(sim):
    c = sim().connect()
    hello, _ = c.ask("hello", 2)
    assert hello.fields["device"] == "tracker-sim" and hello.fields["tracks"] == hello.fields["synths"] == "8"
    instruments = [i.fields for i in c.ask("list", "instruments")[1]]
    assert len(instruments) == 12
    assert {i["kind"] for i in instruments} == {"oneshot", "loop", "slice", "granular", "wavetable"}
    assert {"bd_01", "sn_01"} <= {i["name"] for i in instruments if i["kind"] == "oneshot"}
    assert all((i["slices"] != "0") == (i["kind"] == "slice") for i in instruments)
    patches = [(p.fields["engine"], p.fields["name"]) for p in c.ask("list", "patches")[1]]
    assert len(patches) == 10 and len({e for e, _ in patches}) == 4
    names = [name for _, name in patches]
    assert [n for n in names if names.count(n) > 1] == ["glass_pad"] * 2
    assert {("FAT", "glass_pad"), ("VAP", "glass_pad"), ("ACD", "acid")} <= set(patches)
    assert not {i["name"] for i in instruments} & set(names)
    assert [i.fields["slot"] for i in c.ask("list", "synths")[1]] == ["1", "2", "3"]


def test_start_tempo(sim):
    s = sim("--cps", 4)
    c = s.connect()
    assert c.ask("status")[0].fields["cps"] == "4"
    c.eval('d1 $ s "hh_closed"')
    wait_for(lambda: len(s.notes()) >= 5)
    at = [ms for ms, _, _ in s.notes()]
    assert {b - a for a, b in zip(at, at[1:])} <= {249, 250, 251}


def test_own_project(sim, tmp_path, built):
    project = tmp_path / "my.project"
    project.write_text(
        "# mine\ntracks 1\nsynthslots 2\nbudget 2\n\n"
        'instrument oneshot "Short.wav" 100  # plays 100 ms\ninstrument oneshot "Long.wav" 3000\n'
        'instrument slice 4 "say \\"é\\".wav"\npatch FAT 6 "Big One"\nload 2 "fat/big_one" 5\n'
    )
    c = sim("--project", project).connect()
    hello, _ = c.ask("hello", 2)
    assert (hello.fields["tracks"], hello.fields["synths"]) == ("1", "2")
    assert c.ask("list", "instruments")[1][2].fields["slices"] == "4"
    assert c.ask("list", "synths")[1][0].fields == {
        "slot": "2", "engine": "FAT", "patch": "Big One", "name": "big_one", "voices": "5"
    }  # fmt: skip
    c.eval("setcps 1")
    # one track for both: free again once the short sample has played out
    c.eval('d1 $ s "short ~"')
    c.eval('d2 $ s "~ short"')
    c.read_for(2.5)
    assert not c.events("warn")
    c.eval('d1 $ s "long ~"')
    c.wait_event("warn", code="tracks")
    c.eval('d3 $ n "[0,4,7]" # s "syn2"')
    c.wait_event("warn", code="load")

    # the order of the lines doesn't matter
    project.write_text('load 10 "a" 3\nload 2 "fat/a" 4\npatch FAT 8 "A"\nsynthslots 12\nbudget 0\ntracks 3\n')
    c = sim("--project", project).connect()
    assert [(i.fields["slot"], i.fields["voices"]) for i in c.ask("list", "synths")[1]] == [("2", "4"), ("10", "3")]
    for text, line in (
        ('patch FAT 8 "A"\nload 8 "a" 4\nsynthslots 1\n', 2),
        ('load 1 "a" 5\npatch FAT 4 "A"\n', 1),
        ('\nload 1 "a" 1\npatch FAT 4 "A"\npatch VAP 4 "A"\n', 2),
        ('load 0 "a" 1\npatch FAT 4 "A"\n', 1),
    ):
        project.write_text(text)
        assert f"{project}:{line}: " in refused(built("tracker-sim"), "--project", project)

    for bad in ("tracks many\n", "tracks 99\n", "instrument drum \"x.wav\"\n", "\nfrobnicate 1\n", 'load 1 "nothing" 4\n'):
        project.write_text(bad)
        assert f"{project}:{bad.count(chr(10))}: " in refused(built("tracker-sim"), "--project", project)
    assert "nowhere" in refused(built("tracker-sim"), "--project", tmp_path / "nowhere")


def test_synth_notes_in_the_log(sim):
    s = sim()
    c = s.connect()
    c.eval('d3 $ n "4" # s "syn1" # macro1 1 # legato 0.5')
    ms, slot, rest = wait_for(s.notes)[0]
    assert slot == "d3" and re.fullmatch(r"synth 1 glass_pad note=\d+ vel=\d+ dur=8[67]\d macro1=65535", rest), rest


def synth_notes(sim, pattern, cycles=2):
    """The notes of the first cycles of a pattern on synth 4, which has a patch: [(ms, note)]."""
    s = sim()
    c = s.connect()
    c.ask("synth", 4, 8, body=b"fat/glass_pad")
    c.wait_event("synth", slot="4", ok="1")
    c.eval("setcps 1")
    c.eval(pattern)
    start = wait_for(s.notes)[0][0]
    wait_for(lambda: s.notes()[-1][0] >= start + cycles * 1000)
    return [(ms - start, int(re.search(r"note=(\d+)", rest)[1])) for ms, _, rest in s.notes() if ms < start + cycles * 1000 - 20]


def test_chord_modifiers_as_in_the_how_to(sim):
    notes = synth_notes(sim, 'd1 $ arp "up" $ n "c\'maj\'4 e\'min"\n  # sound "syn4"\n  # sustain 0.5')
    assert [n for _, n in notes] == [60, 64, 67, 72, 64, 67, 71] * 2
    want = [0, 125, 250, 375, 500, 667, 833]
    assert all(abs(ms - at) < 20 for (ms, _), at in zip(notes, want)), notes[:7]


def test_a_chord_at_once_with_modifiers(sim):
    notes = synth_notes(sim, 'd1 $ n "c\'<maj min>\'<5 i>" # s "syn4"')
    cycles = [sorted(n for ms, n in notes if round(ms / 1000) == c) for c in (0, 1)]
    assert sorted(cycles) == [[60, 64, 67, 72, 76], [63, 67, 72]]  # it can begin in an odd cycle


def test_chords_as_in_the_how_to(sim):
    notes = synth_notes(sim, "d1 $ n \"<c'min9'8 e'7sus4'8>\" # s \"syn4\"")
    cycles = [sorted(n for ms, n in notes if round(ms / 1000) == c) for c in (0, 1)]
    assert sorted(cycles) == [[60, 63, 67, 70, 72, 74, 75, 79], [64, 69, 71, 74, 76, 81, 83, 86]]


def test_arp_modes_as_in_the_how_to(sim):
    """The four modes take turns, one cycle each, whichever of them is the first to be heard."""
    notes = synth_notes(sim, 'd1 $ arp "<pinkyup down thumbup up>" $ n "c\'maj e\'min" # s "syn4"', cycles=4)
    cycles = [[60, 67, 64, 67, 64, 71, 67, 71], [67, 64, 60, 71, 67, 64], [60, 64, 60, 67, 64, 67, 64, 71], [60, 64, 67, 64, 67, 71]]
    played = [n for _, n in notes]
    assert played in [sum(cycles[i:] + cycles[:i], []) for i in range(4)]


def test_the_editor_and_the_tracker_know_the_same_arp_modes(sim):
    c = sim().connect()
    for mode in ARP_MODES:
        c.eval(f'd1 $ arp "{mode}" $ n "c\'maj" # s "syn1"')
    reply, _ = c.ask("eval", body=b'd1 $ arp "upp" $ n "0" # s "syn1"')
    message, _, named = reply.fields["msg"].partition(": try ")
    assert message == "no arp mode 'upp'" and set(re.split(", | or ", named)) < set(ARP_MODES)
    assert reply.fields["pos"] == "10:13"  # only the word
    table = re.search(r"kArpModes\[\] = {([^}]+)}", (Path(__file__).parent.parent / "engine/core/engine.cpp").read_text())[1]
    assert tuple(re.findall(r'"([^"]+)"', table)) == ARP_MODES


# ---- loading ---------------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
def test_loading(sim):
    c = sim("--load-time", 200, "--fail-load", "acid").connect()
    before = time.monotonic()
    reply, _ = c.ask("synth", 4, 0, body=b"vap/glass_pad")
    assert reply.kind == "ok"
    assert c.ask("synth", 4, 0, body=b"acid")[0].fields["code"] == "busy"
    done = c.wait_event("synth", slot="4")
    assert time.monotonic() - before >= 0.198
    assert done.fields == {"slot": "4", "ok": "1", "engine": "VAP", "patch": "Glass Pad", "name": "glass_pad", "voices": "4"}
    c.wait_event("library")
    c.ask("synth", 4, 0, body=b"acid")
    failed = c.wait_event("synth", slot="4", ok="0")
    assert "acid" in failed.fields["err"]
    loaded = {i.fields["slot"]: i.fields["engine"] for i in c.ask("list", "synths")[1]}
    assert loaded["4"] == "VAP"


# ---- trouble on demand -------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
def test_reply_delay(sim):
    c = sim("--reply-delay", 1000).connect()
    before = time.monotonic()
    c.ask("hello", 2)
    assert time.monotonic() - before < 0.9  # a host can still connect
    before = time.monotonic()
    ids = [c.send("eval", body=b'd1 $ s "bd_01"'), c.send("unmute")]

    def replies():
        c.read()
        return [(at, m) for at, m in c.messages() if m.id in ids]

    both = wait_for(lambda: len(r := replies()) == 2 and r)
    assert [m.id for _, m in both] == ids
    took = [at - before for at, _ in both]
    assert 0.999 <= took[0] and took[1] - took[0] < 0.9, took

    # hello and more in one write: only hello is at once
    c.lines.clear()
    before = time.monotonic()
    c.serial.write(b"101 hello 2\n102 status\n103 unmute\n")
    ids = [101, 102, 103]
    three = wait_for(lambda: len(r := [x for x in replies() if x[1].kind != "item"]) == 3 and r)
    assert [m.id for _, m in three] == ids
    took = [at - before for at, _ in three]
    assert took[0] < 0.9 and 0.999 <= took[1], took


def test_noise(sim):
    c = sim("--noise").connect()
    for _ in range(20):
        reply, items = c.ask("list", "patches")
        assert reply.kind == "ok" and len(items) == 10
        time.sleep(0.01)
    assert sum(parse_line(line) is None for _, line in c.lines) >= 10


def test_other_protocol_version(sim):
    c = sim("--proto", 1).connect()
    reply, _ = c.ask("hello", 2)
    assert reply.kind == "err" and (reply.fields["code"], reply.fields["proto"]) == ("version", "1")


@pytest.mark.xdist_group("time")
def test_dropped_connection(sim, tmp_path):
    link = tmp_path / "tracker"
    s = sim("--drop-after", 1, "--link", link)
    c = s.connect(str(link))
    text = 'd1 $ s "bd_01*8"'
    c.eval(text)

    def gone():
        try:
            c.read()
        except (serial.SerialException, OSError):
            return True

    wait_for(gone)
    dropped = time.monotonic()
    assert not os.path.lexists(link)
    assert s.process.stdout.readline().startswith("port /dev/")
    assert 0.3 < time.monotonic() - dropped < 10
    c = s.connect(str(link))
    assert c.ask("status")[1][0].fields["hash"] == fnv(text)
    c.read_for(1.2)  # once only
    assert c.ask("status")[0].kind == "ok"


# ---- the link ------------------------------------------------------------------------------------------


def test_link(sim, tmp_path, built):
    link = tmp_path / "tracker"
    link.symlink_to("/dev/gone")
    first = sim("--link", link)
    assert os.readlink(link) == first.port
    first.process.kill()
    first.process.wait()
    assert os.path.lexists(link)  # stale now
    second = sim("--link", link)
    assert os.readlink(link) == second.port and second.connect(str(link)).ask("status")[0].kind == "ok"
    third = sim("--link", link)  # takes it over
    second.process.terminate()
    assert second.process.wait(5) == 0
    assert os.readlink(link) == third.port  # it wasn't the second's any more
    third.process.terminate()
    assert third.process.wait(5) == 0
    assert not os.path.lexists(link)

    file = tmp_path / "precious"
    file.write_text("text")
    folder = tmp_path / "folder"
    folder.mkdir()
    for path in (file, folder):
        assert str(path) in refused(built("tracker-sim"), "--link", path)
    assert file.read_text() == "text" and folder.is_dir() and not list(folder.iterdir())


@pytest.mark.parametrize("how", ["eof", signal.SIGINT, signal.SIGTERM])
def test_clean_end(sim, tmp_path, how):
    link = tmp_path / "tracker"
    s = sim("--link", link)
    s.connect().eval('d1 $ s "bd_01"')
    if how == "eof":
        s.process.stdin.close()
    else:
        s.process.send_signal(how)
    assert s.process.wait(10) == 0
    assert not os.path.lexists(link)


def test_stdin_is_ignored(sim):
    closed = sim(exit_with_stdin=False)
    nothing = sim(stdin=subprocess.DEVNULL, exit_with_stdin=False)
    closed.process.stdin.close()
    time.sleep(1)
    for s in (closed, nothing):
        assert s.process.poll() is None and s.connect().ask("status")[0].kind == "ok"
        s.process.terminate()
        assert s.process.wait(10) == 0


def test_wrong_options(built):
    binary = built("tracker-sim")
    assert "--load-time" in refused(binary, "--load-time", "soon")
    for cps in ("0", "51", "fast", "-1", "1 2", ""):
        assert "--cps" in refused(binary, f"--cps={cps}")
    refused(binary, "--frobnicate")


# ---- hosts that misbehave ----------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
def test_nobody_reads(sim):
    s = sim()
    c = s.connect()
    c.eval('d1 $ s "bd_01*8"')
    c.ask("lit", "on")
    c.wait_event("slot", state="playing")
    port = os.open(s.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)  # the same port, without reading
    request = b"".join(b"%d list functions\n" % i for i in range(1, 2000))
    sent = 0
    for _ in range(100):
        try:
            sent += os.write(port, request[sent:])
        except BlockingIOError:
            pass
        time.sleep(0.01)
    assert sent < len(request)
    before = len(s.notes())
    time.sleep(1)
    assert len(s.notes()) - before >= 3  # the music goes on
    os.close(port)
    c.close()

    time.sleep(0.05)
    port = os.open(s.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)  # the next one, with settings of its own
    try:
        time.sleep(0.5)
        with pytest.raises(BlockingIOError):
            os.read(port, 1000)  # no old output, whole or half
        os.write(port, b"1 unmute\r\n")
        time.sleep(0.1)
        assert os.read(port, 1000) == b"@1 ok\n"
    finally:
        os.close(port)


def test_write_and_leave(sim):
    s = sim()
    for text in ('d1 $ s "bd_01*8"', 'd2 $ s "sn_01*8"'):
        with serial.Serial(s.port) as port:
            port.write(encode_request(1, "eval", body=text.encode()))
            port.flush()
    with serial.Serial(s.port) as port:
        port.write(b"2 eval 500\nd1 $")  # and the rest never comes
        port.flush()
    time.sleep(0.05)
    assert len(s.connect().ask("status")[1]) == 2


def cpu_seconds(pid) -> float:
    minutes, seconds = subprocess.check_output(["ps", "-o", "cputime=", "-p", str(pid)], text=True).strip().rsplit(":", 1)
    return int(minutes.split(":")[-1]) * 60 + float(seconds)


def test_idle(sim):
    alone, connected = sim(), sim()
    connected.connect()
    before = [cpu_seconds(s.process.pid) for s in (alone, connected)]
    time.sleep(3)
    used = [(cpu_seconds(s.process.pid) - b) / 3 * 100 for s, b in zip((alone, connected), before)]
    print(f"idle: {used[0]:.1f} % alone, {used[1]:.1f} % with a host")
    assert max(used) < 10


# ---- a Tracker+ ------------------------------------------------------------------------------------------


def plus(sim, *args):
    """A simulated Tracker+ and a host that has said hello."""
    s = sim("--tracker-plus", *args)
    c = s.connect()
    reply, _ = c.ask("hello", 2)
    assert reply.kind == "ok", reply
    return s, c, reply.fields


def test_plus_hello(sim):
    _, c, fields = plus(sim)
    assert (fields["proto"], fields["tracks"], fields["voicetotal"], fields["live"]) == ("2", "8", "16", "on")


def test_plus_has_the_tracker_plus_six_synths(sim):
    _, c, fields = plus(sim)
    assert fields["synths"] == "6"
    c.eval('d1 $ n "0" # s "syn7"')
    assert c.wait_event("warn", code="name")
    end, _ = c.ask("status")
    assert (end.fields["cps"], end.fields["play"], end.fields["cycle"]) == ("0.5", "0", "0")


@pytest.mark.xdist_group("time")
def test_plus_waits_for_play_and_keeps_time(sim):
    s, c, _ = plus(sim)
    c.eval('d2 $ s "bd_01*4"')
    time.sleep(0.5)
    assert s.notes() == [] and c.ask("status")[1][0].fields["state"] == "queued"
    s.control("play")
    notes = wait_for(lambda: len(n := s.notes()) >= 8 and n)  # 120 bpm: a beat is 500 ms
    assert all(slot == "d2" and rest.startswith("sample 2 bd_01 ") for _, slot, rest in notes)
    assert all(abs(ms - notes[0][0] - i * 500) <= 3 for i, (ms, _, _) in enumerate(notes))


def test_plus_transport(sim):
    s, c, _ = plus(sim)
    c.eval('d1 $ s "bd_01*16"')
    s.control("play")
    c.wait_event("transport", play="1")
    wait_for(s.notes)
    s.control("stop")
    c.wait_event("transport", play="0")
    count = len(s.notes())
    c.read_for(0.5)
    assert len(s.notes()) == count
    assert [m.fields["play"] for m in c.events("transport")] == ["1", "0"]


@pytest.mark.xdist_group("time")
def test_plus_play_from_a_step(sim):
    s, c, _ = plus(sim)
    c.eval('d1 $ s "bd_01"')
    s.control("play 4")  # 12 steps to the bar line: 1.5 s
    c.wait_event("transport", play="1")
    started = int(c.ask("status")[0].fields["now"])
    ms = wait_for(s.notes)[0][0]
    assert 1400 <= ms - started <= 1510


def test_plus_tempo(sim):
    s, c, _ = plus(sim)
    assert c.ask("eval", body=b"setcps 0.75")[0].fields["cps"] == "0.75"
    assert c.ask("eval", body=b"setcps 10")[0].fields["cps"] == "3.33333"  # 800 bpm is the most
    s.control("bpm 60")
    c.wait_event("transport", play="0", cps="0.25")
    assert c.ask("status")[0].fields["cps"] == "0.25"
    s2, c2, _ = plus(sim, "--cps", "1")
    wait_for(lambda: c2.ask("status")[0].fields["cps"] == "1")  # from the first audio block on


def test_plus_synths_are_the_projects(sim):
    s, c, _ = plus(sim)
    assert c.ask("synth", 1, 4, body=b"fat/glass_pad")[0].fields["code"] == "unsupported"
    s.control("voices 1 6")
    assert c.wait_event("tracks").fields == {"tracks": "8", "voicetotal": "16"}
    assert c.ask("list", "synths")[1][0].fields["voices"] == "6"
    c.eval('d5 $ n "c\'maj" # s "syn1"')
    s.control("play")
    notes = wait_for(lambda: len(n := s.notes()) >= 3 and n)
    assert all(slot == "d5" and rest.startswith("synth 1 track=5 glass_pad ") for _, slot, rest in notes)
    s.control("voices 1 0")  # off
    wait_for(lambda: all(i.fields["slot"] != "1" for i in c.ask("list", "synths")[1]))


def test_plus_track_count(sim):
    s, c, _ = plus(sim)
    assert c.ask("eval", body=b'd9 $ s "syn1"')[0].fields["code"] == "range"
    s.control("tracks 16")
    c.wait_event("tracks", tracks="16")
    c.eval('d9 $ s "syn1"')
    s.control("play")
    c.wait_event("slot", slot="9", state="playing")
    s.control("tracks 8")
    c.wait_event("tracks", tracks="8")
    assert "8 tracks" in c.wait_event("slot", slot="9", state="stopped").fields["err"]


def test_plus_live_off(sim):
    s, c, _ = plus(sim)
    c.eval('d1 $ s "bd_01*8"')
    s.control("play")
    wait_for(s.notes)
    s.control("live off")
    c.wait_event("live", on="0")
    assert c.ask("status")[0].fields["code"] == "off"
    assert c.ask("eval", body=b'd1 $ s "bd_01"')[0].fields["code"] == "off"
    count = len(s.notes())
    time.sleep(0.5)
    assert len(s.notes()) == count
    assert c.ask("hello", 2)[0].fields["live"] == "off"
    s.control("live on")
    c.wait_event("live", on="1")
    assert c.ask("status")[1] == []  # nothing plays any more


def test_plus_mod_off_in_config(sim):
    s, c, _ = plus(sim)
    s.control("mod off")
    wait_for(lambda: c.ask("hello", 2)[0].fields.get("code") == "off")
    s.control("mod on")
    wait_for(lambda: c.ask("hello", 2)[0].kind == "ok")


def test_plus_mod_off_answers_whole_requests(sim):
    s, c, _ = plus(sim)
    s.control("mod off")
    c.wait_event("live", on="0")
    c.serial.write(b"61 hel")
    time.sleep(0.1)
    c.serial.write(b"lo 2\n62 eval 9\nd1\n8 $ s\n63 status\n")
    wait_for(lambda: c.read() or [m for _, m in c.messages() if m.id == 63])
    replies = [(m.id, m.fields["code"]) for _, m in c.messages() if m.kind == "err"]
    assert replies == [(61, "off"), (62, "off"), (63, "off")]


def test_plus_each_play_and_stop_is_told(sim):
    s, c, _ = plus(sim)
    s.control("play")
    c.wait_event("transport", play="1")
    c.read_for(0.3)
    s.control("play")  # again, from the start
    wait_for(lambda: c.read() or len(c.events("transport")) == 2)
    assert float(c.events("transport")[1].fields["cycle"]) < 0.1


def test_plus_sample_replaced(sim):
    s, c, _ = plus(sim)
    s.control("sample 1 Boom.wav")
    c.wait_event("library")
    assert c.ask("list", "instruments")[1][0].fields["name"] == "boom"
    c.eval('d1 $ s "boom"')


def test_plus_overload(sim):
    s, c, _ = plus(sim)
    s.control("overload")
    s.control("overload")  # at most one a second
    assert "silenced its synths" in c.wait_event("warn", code="overload").fields["msg"]
    c.read_for(0.2)
    assert len(c.events("warn")) == 1


@pytest.mark.xdist_group("time")
def test_plus_usb_reset(sim, tmp_path):
    link = tmp_path / "tracker"
    s = sim("--tracker-plus", "--link", link)
    c = s.connect(str(link))
    c.ask("hello", 2)  # it has seen this host
    s.control("usb-reset")
    c.wait_event("bye")
    assert s.process.stdout.readline().startswith("port /dev/")
    assert s.connect(str(link)).ask("hello", 2)[0].kind == "ok"


def test_plus_unknown_control_lines(built):
    r = subprocess.run(
        [built("tracker-sim"), "--tracker-plus", "--exit-with-stdin"],
        input="frobnicate\nbpm 5\ntracks 7\nplay 64\nvoices 1\nplay\n", capture_output=True, text=True, timeout=10,
    )  # fmt: skip
    assert r.returncode == 0
    lines = r.stderr.splitlines()
    assert len(lines) == 5 and all(f"'{t}'" in line for t, line in zip(["frobnicate", "bpm 5", "tracks 7", "play 64", "voices 1"], lines))
