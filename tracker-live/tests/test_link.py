# SPDX-License-Identifier: GPL-3.0-or-later
"""The link to the Tracker: against the simulator, and against a scripted device for what it can't do."""

import asyncio
import fcntl
import os
import re
import select
import signal
import subprocess
import threading
import time
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import pytest
import serial

from tracker_live import link as link_module
from tracker_live import simproc
from tracker_live.link import Link, LinkDown, LiveOff, RequestTimeout, find_tracker
from tracker_live.simproc import SimError, SimProcess

# Tasks nobody awaited, files left open and exceptions in threads fail the test.
pytestmark = pytest.mark.filterwarnings("error")

HELLO = 'ok proto=2 device="fake" firmware="1" patterns=16 tracks=8 synths=8 voices=8 body=100 voicetotal=0 live=on'


async def until(check, seconds=5.0):
    """The first true value of check(), which is tried until then."""
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)
    return value


class Host:
    """A link and everything it reported."""

    def __init__(self, find_port):
        self.states: list[tuple[str, dict]] = []
        self.events = []
        self.link = Link(find_port, self.on_event, self.on_state)
        self.request = self.link.request

    def on_state(self, state, fields):
        self.states.append((state, fields))

    def on_event(self, message):
        self.events.append(message)

    @property
    def names(self):
        return [state for state, _ in self.states]

    async def connected(self, seconds=5.0):
        await until(lambda: self.states and self.states[-1][0] == "connected", seconds)


@pytest.fixture
async def host():
    """host(find_port or path) is a started Link. All are stopped at the end."""
    hosts = []

    async def start(port, connected=True) -> Host:
        h = Host(port if callable(port) else lambda: port)
        hosts.append(h)
        await h.link.start()
        if connected:
            await h.connected()
        return h

    yield start
    for h in hosts:
        await h.link.stop()


class Device:
    """The other end of a virtual port. `answer(id, words, body)` gives the lines to send, or None."""

    def __init__(self, path: Path, answer=None, hello=HELLO):
        self.answer = answer or (lambda id, words, body: [f"@{id} ok"])
        self.hello = hello
        self.requests: list[tuple[int, list[str], bytes]] = []
        self.arrivals: list[float] = []  # of every piece of input
        self.reading = True
        self.master, self._slave = os.openpty()
        self.path = str(path)
        path.unlink(missing_ok=True)
        path.symlink_to(os.ttyname(self._slave))
        self._stop = False
        self._thread = threading.Thread(target=self._run)
        self._thread.start()

    def commands(self):
        return [words[0] for _, words, _ in self.requests]

    def send(self, *lines: str):
        os.write(self.master, "".join(line + "\n" for line in lines).encode())

    def _run(self):
        data = b""
        while not self._stop:
            if not self.reading or not select.select([self.master], [], [], 0.01)[0]:
                time.sleep(0.001)
                continue
            data += os.read(self.master, 65536)
            self.arrivals.append(time.monotonic())
            while b"\n" in data:
                line, rest = data.split(b"\n", 1)
                id, *words = line.decode().split(" ")
                size = int(words[-1]) if words[0] in ("eval", "synth") else 0
                if len(rest) < size:
                    break
                body, data = rest[:size], rest[size:]
                self.requests.append((int(id), words, body))
                if words[0] == "hello":
                    lines = self.hello and [f"@{id} {self.hello}"]
                else:
                    lines = self.answer(int(id), words, body)
                if lines:
                    self.send(*lines)

    def unplug(self):
        if not self._stop:
            self._stop = True
            self._thread.join()
            os.close(self.master)
            os.close(self._slave)


@pytest.fixture
def device(tmp_path):
    """device(...) is a Device, by default at the same path every time. All are unplugged at the end."""
    devices = []

    def make(*args, name="port", **kwargs) -> Device:
        devices.append(Device(tmp_path / name, *args, **kwargs))
        return devices[-1]

    yield make
    for d in devices:
        d.unplug()


@pytest.fixture
def start_sim(built, tmp_path):
    """start_sim(*args) runs a simulator with --link tmp_path/"sim". All are stopped at the end."""
    processes = []

    def start(*args):
        command = [built("tracker-sim"), "--exit-with-stdin", "--link", tmp_path / "sim", *args]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        processes.append(process)
        assert process.stdout.readline().startswith("port ")
        return process

    yield start
    for process in processes:
        process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()


@pytest.fixture
def sim_port(tmp_path):
    return str(tmp_path / "sim")


# ---- with the simulator -------------------------------------------------------------------------


async def test_connects(host, start_sim, sim_port):
    start_sim()
    h = await host(sim_port)
    assert h.names == ["connected"]
    assert h.states[0][1]["synths"] == "8" and h.states[0][1]["device"] == "tracker-sim"
    reply = await h.request("list", "synths")
    assert reply.ok and [i["slot"] for i in reply.items] == ["1", "2", "3"]
    reply = await h.request("eval", body=b"d1 $ fats")
    assert not reply.ok and reply.fields["code"] == "check"


async def test_many_requests_at_once(host, start_sim, sim_port):
    start_sim()
    h = await host(sim_port)
    evals = [h.request("eval", body=f'd{slot} $ s "bd_01"'.encode()) for slot in range(1, 17)]
    lists = [h.request("list", what) for what in ("instruments", "synths", "patches", "functions")]
    replies = await asyncio.gather(*evals, *lists)
    assert [r.fields["slot"] for r in replies[:16]] == [str(slot) for slot in range(1, 17)]
    instruments, synths, patches, functions = (r.items for r in replies[16:])
    assert (len(instruments), len(synths), len(patches)) == (12, 3, 10)
    assert "fast" in [f["name"] for f in functions]


async def test_noise(host, start_sim, sim_port):
    start_sim("--noise")
    h = await host(sim_port)
    for _ in range(20):
        assert len((await h.request("list", "patches")).items) == 10
        await asyncio.sleep(0.01)


@pytest.mark.xdist_group("time")
async def test_late_reply(host, start_sim, sim_port):
    start_sim("--reply-delay", "3000")
    h = await host(sim_port)
    before = time.monotonic()
    with pytest.raises(RequestTimeout):
        await h.request("list", "instruments")
    assert 1.95 < time.monotonic() - before < 2.5
    reply = await h.request("list", "synths", timeout=5)  # the instruments arrive during this
    assert time.monotonic() - before > 3 and len(reply.items) == 3


@pytest.mark.xdist_group("time")
async def test_killed_and_restarted(host, start_sim, sim_port):
    process = start_sim("--reply-delay", "1500")
    h = await host(sim_port)
    pending = [asyncio.create_task(h.request("status")) for _ in range(3)]
    await asyncio.sleep(0.1)
    process.kill()
    before = time.monotonic()
    results = await asyncio.gather(*pending, return_exceptions=True)
    assert [type(r) for r in results] == [LinkDown] * 3 and time.monotonic() - before < 1
    await until(lambda: h.names[-1] == "searching", 1)
    with pytest.raises(LinkDown):
        await h.request("status")
    await asyncio.sleep(0.5)
    start_sim()
    await h.connected(2)
    assert (await h.request("status")).ok
    assert h.names == ["connected", "searching", "connected"] and h.states[1][1] == {}


async def test_other_version(host, start_sim, sim_port):
    start_sim("--proto", "3")
    h = await host(sim_port, connected=False)
    await until(lambda: h.states)
    assert h.names == ["version_mismatch"] and h.states[0][1]["proto"] == "3"
    with pytest.raises(LinkDown):
        await h.request("status")


# ---- finding the Tracker ------------------------------------------------------------------------


def test_the_tracker_plus_is_found_by_its_usb_id(monkeypatch):
    plus = SimpleNamespace(device="/dev/cu.usbmodem1", vid=0x16D0, pid=0x1119)
    monkeypatch.setattr(link_module.list_ports, "comports", lambda: [plus])
    assert find_tracker() == plus.device


def test_find_tracker(monkeypatch):
    def port(device, vid=None, pid=None):
        return SimpleNamespace(device=device, vid=vid, pid=pid)

    ports = [
        port("/dev/cu.Bluetooth-Incoming-Port"),
        port("/dev/cu.usbmodem1", 0x2341, 0x0043),
        port("/dev/cu.usbmodem2", 0x16D0, 0x0001),
        port("/dev/tty.usbmodem5", 0x16D0, 0x1118),
    ]

    def no_opening(*args, **kwargs):
        raise AssertionError("opened a port")

    monkeypatch.setattr(link_module.list_ports, "comports", lambda: ports)
    monkeypatch.setattr(serial, "Serial", no_opening)
    assert find_tracker() is None
    ports.append(port("/dev/cu.usbmodem9", 0x16D0, 0x1118))
    assert find_tracker() == "/dev/cu.usbmodem9"
    ports.append(port("/dev/cu.usbmodem5", 0x16D0, 0x1119))
    assert find_tracker() == "/dev/cu.usbmodem5"
    ports.reverse()
    assert find_tracker() == "/dev/cu.usbmodem5"


# ---- requests -----------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
@pytest.mark.parametrize("code", ["timeout", "toolong", "range"])
async def test_silence_after_bad_input(host, device, code):
    """Nothing is sent for 250 ms after the reply, whatever the device sends in that time."""
    replied = []

    def answer(id, words, body):
        if words[0] != "eval":
            return [f"@{id} ok"]
        replied.append(time.monotonic())
        return [f'@{id} err code={code} msg="x"']

    d = device(answer)
    h = await host(d.path)
    for _ in range(2):
        assert (await h.request("eval", body=b"x")).fields["code"] == code
        waiting = [asyncio.create_task(h.request(c)) for c in ("hush", "unmute")]
        async with asyncio.timeout(5):
            while not all(task.done() for task in waiting):
                d.send("@! lit now=1 steps=")
                await asyncio.sleep(0.04)
        assert [task.result().ok for task in waiting] == [True, True]
        after = [at for at in d.arrivals if at > replied[-1]]
        assert 0.25 <= after[0] - replied[-1]
    took = []
    for _ in range(5):
        before = time.monotonic()
        await h.request("hush")
        took.append(time.monotonic() - before)
    assert min(took) < 0.25  # only once per error


@pytest.mark.parametrize("how", ["stop and start", "port lost"])
async def test_silence_goes_on_after_reconnecting(host, device, how):
    replied = []

    def answer(id, words, body):
        replied.append(time.monotonic())
        return [f"@{id} err code=toolong"]

    d = device(answer)
    h = await host(d.path)
    if how == "port lost":
        await asyncio.sleep(1.1)  # so that the next attempt comes at once
        new = device()  # takes over the path
        await h.request("status")
        d.unplug()
    else:
        new = d
        await h.request("status")
        await h.link.stop()
        await h.link.start()
    await until(lambda: h.names == ["connected", "searching", "connected"])
    assert new.commands()[-1] == "hello"
    assert 0.25 <= new.arrivals[-1] - replied[0]


async def test_limits(host, device):
    d = device()
    h = await host(d.path)
    assert (await h.request("eval", body=b"x" * 100)).ok
    with pytest.raises(ValueError, match="101 bytes.*100"):
        await h.request("eval", body=b"x" * 101)
    with pytest.raises(ValueError, match="1024"):
        await h.request("x" * 1024)
    assert (await h.request("x" * 1000)).ok
    assert d.commands() == ["hello", "eval", "x" * 1000]


@pytest.mark.xdist_group("time")
@pytest.mark.parametrize("size", [4096, 10])
async def test_device_stops_reading(host, device, size):
    d = device(hello=HELLO.replace("body=100", "body=4096"))
    h = await host(d.path)
    d.reading = False
    await asyncio.sleep(0.05)  # it may be about to read once more
    slowest = 0.0

    async def tick():
        nonlocal slowest
        while True:
            before = time.monotonic()
            await asyncio.sleep(0.01)
            slowest = max(slowest, time.monotonic() - before)

    ticking = asyncio.create_task(tick())
    before, cpu = time.monotonic(), time.process_time()
    requests = [h.request("eval", body=b"x" * size) for _ in range(300)]
    results = await asyncio.gather(*requests, return_exceptions=True)
    ticking.cancel()
    assert {type(r) for r in results} <= {LinkDown, RequestTimeout}
    assert time.monotonic() - before < 10 and slowest < 1  # a write that froze the loop would take 2 s
    assert time.process_time() - cpu < 1  # as would a busy loop
    before = time.monotonic()
    await h.link.stop()
    assert time.monotonic() - before < 1


@pytest.mark.xdist_group("time")
async def test_stop_while_writing(host, device):
    d = device(hello=HELLO.replace("body=100", "body=4096"))
    h = await host(d.path)
    d.reading = False
    await asyncio.sleep(0.05)  # it may be about to read once more
    request = asyncio.create_task(h.request("eval", body=b"x" * 4096))
    await asyncio.sleep(0.2)
    before = time.monotonic()
    await h.link.stop()
    with pytest.raises(LinkDown):
        await request
    assert time.monotonic() - before < 1


@pytest.mark.parametrize("how", ["cancelled", "timed out"])
async def test_abandoned_request(host, device, how):
    late = []

    def answer(id, words, body):
        if words == ["list", "patches"]:
            late.append(id)
            return [f"@{id} item name=early"]
        if late:
            return [f"@{late[0]} item name=late", f"@{id} item name=own", f"@{late[0]} ok late=1", f"@{id} ok"]

    d = device(answer)
    h = await host(d.path)
    first = asyncio.create_task(h.request("list", "patches", timeout=0.2))
    await until(lambda: late)
    if how == "cancelled":
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
    else:
        with pytest.raises(RequestTimeout):
            await first
    for _ in range(3):
        reply = await h.request("list", "synths")
        assert reply.ok and reply.fields == {} and reply.items == [{"name": "own"}]
    ids = [id for id, _, _ in d.requests]
    assert len(set(ids)) == len(ids)


async def test_cancelled_before_it_is_sent(host, device):
    d = device(lambda id, words, body: [f"@{id} " + ("err code=toolong" if words[0] == "eval" else "ok")])
    h = await host(d.path)
    await h.request("eval", body=b"x")
    request = asyncio.create_task(h.request("hush"))  # waits for the silence
    await asyncio.sleep(0.05)
    request.cancel()
    assert (await h.request("unmute")).ok
    assert d.commands() == ["hello", "eval", "unmute"]


# ---- events and callbacks -----------------------------------------------------------------------


async def test_events_between_items(host, device):
    def answer(id, words, body):
        return [
            "@! slot slot=1", f"@{id} item n=1", "@! slot slot=2", "log line", "@! slot slot=3", f"@{id} item n=2",
            f"@{id} ok", "@! slot slot=4",
        ]  # fmt: skip

    h = await host(device(answer).path)
    reply = await h.request("status")
    assert reply.items == [{"n": "1"}, {"n": "2"}]
    assert [e.fields["slot"] for e in h.events] == ["1", "2", "3"]  # the reply comes before its events
    await until(lambda: len(h.events) == 4)
    assert h.events[3].fields["slot"] == "4"


async def test_endless_line(host, device):
    d = device()
    h = await host(d.path)
    await asyncio.to_thread(d.send, "x" * 200_000)
    d.send("@! library")
    assert (await h.request("status")).ok and len(h.events) == 1


async def test_events_before_hello_are_dropped(host, device):
    d = device(hello="item x=1\n@! slot slot=1\n@! slot slot=2")
    h = await host(d.path, connected=False)
    await until(lambda: d.requests)
    d.send("@! slot slot=3", f"@{d.requests[0][0]} {HELLO}", "@! slot slot=4")
    await until(lambda: h.events)
    assert h.names == ["connected"] and [e.fields["slot"] for e in h.events] == ["4"]


@pytest.mark.faults("bad callback")
async def test_callbacks_that_raise(device, caplog):
    loop_thread = threading.get_ident()
    threads = set()

    def bad(*args):
        threads.add(threading.get_ident())
        raise RuntimeError("bad callback")

    d = device(lambda id, words, body: ["@! library", f"@{id} ok"])
    link = Link(lambda: d.path, bad, bad)
    await link.start()
    try:
        await until(lambda: threads)
        for _ in range(3):
            assert (await link.request("status")).ok
    finally:
        await link.stop()
    assert threads == {loop_thread}
    assert sum("callback" in r.message for r in caplog.records) >= 3


# ---- losing and finding the port ----------------------------------------------------------------


def link_threads():
    return [t for t in threading.enumerate() if t.name == link_module.THREAD_NAME]


async def test_stop_and_start(host, device):
    d = device(lambda id, words, body: [f"@{id} ok"] if words[0] == "hush" else None)
    h = await host(d.path)
    pending = asyncio.create_task(h.request("status"))
    await asyncio.sleep(0.05)
    await h.link.stop()
    with pytest.raises(LinkDown):
        await pending
    with pytest.raises(LinkDown):
        await h.request("hush")
    assert not link_threads()
    serial.Serial(d.path, exclusive=True).close()  # it is free
    assert h.names == ["connected"]
    await h.link.stop()  # no harm

    await h.link.start()
    await h.link.start()
    await until(lambda: len(h.states) == 3)
    assert h.names == ["connected", "searching", "connected"] and len(link_threads()) == 1
    assert (await h.request("hush")).ok


@pytest.mark.xdist_group("time")
@pytest.mark.parametrize("when", ["searching", "opening", "waiting for hello"])
async def test_stop_before_connected(host, device, when):
    d = device(hello=None)
    h = await host((lambda: None) if when == "searching" else d.path, connected=False)
    if when == "opening":
        await until(link_threads)
    elif when == "waiting for hello":
        await until(lambda: d.requests)
    before = time.monotonic()
    await h.link.stop()
    assert time.monotonic() - before < 1 and not link_threads() and h.states == []


@pytest.mark.faults("OSError: no")
async def test_find_port_that_raises(host, device):
    d = device()
    results = [OSError("no"), d.path]

    def find_port():
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    await host(find_port)


@pytest.mark.xdist_group("time")
async def test_no_answer_to_hello(host, device):
    d = device(hello=None)
    h = await host(d.path, connected=False)
    before, cpu = time.monotonic(), time.process_time()
    await until(lambda: len(d.requests) >= 3, 20)
    assert set(d.commands()) == {"hello"} and h.states == []
    assert time.monotonic() - before > 3.5  # 2 s each, so no busy loop
    assert time.process_time() - cpu < 2
    d.hello = HELLO
    await h.connected()


async def test_port_in_use(host, device):
    d = device()
    other = os.open(d.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        looked = []
        before = time.monotonic()
        h = await host(lambda: looked.append(1) or d.path, connected=False)
        await until(lambda: len(looked) >= 3, 15)
        assert time.monotonic() - before > 1.5  # 1 s between attempts, so no busy loop
        assert d.requests == [] and h.states == [("port_in_use", {})]
        d.unplug()
        Path(d.path).unlink()
        await until(lambda: h.names == ["port_in_use", "searching"])
    finally:
        os.close(other)
    device()
    await h.connected(10)


async def test_unplugged_before_hello_is_answered(host, device):
    d = device(hello=None)
    h = await host(d.path, connected=False)
    await until(lambda: d.requests)
    d.unplug()
    device()
    await h.connected(10)
    assert h.names == ["connected"] and (await h.request("status")).ok


async def test_stop_while_closing(host, device, monkeypatch):
    close = serial.Serial.close
    closed = []

    def slow_close(port):
        time.sleep(0.5)
        close(port)
        closed.append(port)

    monkeypatch.setattr(serial.Serial, "close", slow_close)
    d = device()
    h = await host(d.path)
    d.unplug()
    await until(lambda: h.names[-1] == "searching")
    await asyncio.sleep(0.05)
    assert not closed
    await h.link.stop()
    assert closed and not link_threads()


@pytest.mark.xdist_group("time")
@pytest.mark.parametrize("how", ["unplugged", "path gone"])
async def test_unplugged(host, device, how):
    d = device(lambda id, words, body: None)
    h = await host(d.path)
    pending = asyncio.create_task(h.request("status"))
    await until(lambda: "status" in d.commands())
    before = time.monotonic()
    if how == "unplugged":
        d.unplug()
    else:
        os.unlink(d.path)
    with pytest.raises(LinkDown):
        await pending
    assert time.monotonic() - before < 1
    await until(lambda: h.names[-1] == "searching")
    device()
    await h.connected(2)
    assert (await h.request("status")).ok


@pytest.mark.parametrize("bad", ["patterns=400000000", "patterns=²", "synths=257", "body=zz", "body=0", "voicetotal=257", "live=1"])
async def test_impossible_limits_are_like_a_wrong_version(host, device, bad):
    name = bad.partition("=")[0]
    d = device(hello=re.sub(rf"{name}=\w+", bad, HELLO))
    h = await host(d.path, connected=False)
    await until(lambda: h.states)
    assert h.states == [("bad_limits", {"problem": bad})]
    with pytest.raises(LinkDown):
        await h.request("status")
    await asyncio.sleep(1.2)
    assert d.commands() == ["hello"]
    new = device(name="new")
    d.unplug()
    Path(d.path).unlink()
    Path(d.path).symlink_to(os.readlink(new.path))
    await h.connected()
    assert h.names == ["bad_limits", "searching", "connected"]


async def test_right_version_after_wrong_one(host, device):
    old = device(hello='err code=version proto=1 msg="protocol 1 only"')
    paths = [old.path]
    h = await host(lambda: paths[0], connected=False)
    await until(lambda: h.states)
    await asyncio.sleep(1.5)
    assert set(old.commands()) == {"hello"} and h.names == ["version_mismatch"]
    paths[0] = device(name="another").path  # the old one is still there
    await h.connected()
    assert h.names == ["version_mismatch", "searching", "connected"]


async def test_wrong_version_unplugged(host, device):
    old = device(hello="err code=version proto=1")
    h = await host(old.path, connected=False)
    await until(lambda: h.states)
    old.unplug()
    device()
    await h.connected(2)
    assert h.names == ["version_mismatch", "searching", "connected"]


async def test_live_mode_off_in_the_settings(host, device, monkeypatch):
    """`hello` goes on being asked, on the same port, until it is accepted."""
    monkeypatch.setattr(link_module, "OFF_INTERVAL", 0.2)
    d = device(hello='err code=off msg="Live mode is off in Config > Mods"')
    h = await host(d.path, connected=False)
    await until(lambda: len(d.requests) >= 4)
    assert h.names == ["off"] and set(d.commands()) == {"hello"}
    assert d.arrivals[3] - d.arrivals[0] >= 0.6
    with pytest.raises(LiveOff):
        await h.request("status")
    d.hello = HELLO
    await h.connected()
    assert h.names == ["off", "connected"] and (await h.request("status")).ok


@pytest.mark.xdist_group("time")
async def test_hello_is_sent_every_two_seconds_while_live_mode_is_off(host, device):
    d = device(hello="err code=off")
    await host(d.path, connected=False)
    await until(lambda: d.requests)
    await asyncio.sleep(4.5)
    assert d.commands() == ["hello"] * 3


@pytest.mark.parametrize("how", ["unplugged", "another one"])
async def test_a_tracker_whose_live_mode_is_off_goes_away(host, device, how):
    old = device(hello="err code=off")
    paths = [old.path]
    h = await host(lambda: paths[0], connected=False)
    await until(lambda: h.names == ["off"])
    if how == "unplugged":
        old.unplug()
        device()
    else:
        paths[0] = device(name="another").path
    await h.connected()
    assert h.names == ["off", "searching", "connected"]


@pytest.mark.parametrize("hello", [HELLO, "err code=off"])
async def test_bye_closes_the_port_at_once(host, device, hello):
    """And it isn't opened again before it has gone away: the Tracker is still about to change it."""
    d = device(hello=hello)
    h = await host(d.path, connected=False)
    await until(lambda: h.states)
    await asyncio.sleep(1.1)  # so that the next attempt could come at once
    before = time.monotonic()
    d.send("@! bye")
    await until(lambda: not link_threads(), 1)
    assert time.monotonic() - before < 0.5
    assert [e.name for e in h.events] == ["bye"]
    count = len(d.requests)
    await asyncio.sleep(1.5)
    assert len(d.requests) == count and not link_threads()
    d.unplug()
    Path(d.path).unlink()
    await asyncio.sleep(0.3)
    device()
    await h.connected()
    assert h.names[-2:] == ["searching", "connected"]


async def test_a_port_that_stays_after_bye_is_opened_again(host, device, monkeypatch):
    monkeypatch.setattr(link_module, "BYE_PATIENCE", 0.3)
    d = device()
    h = await host(d.path)
    d.send("@! bye")
    await until(lambda: h.names == ["connected", "searching", "connected"])


# ---- SimProcess ---------------------------------------------------------------------------------


async def test_sim_process(built, host, tmp_path):
    built("tracker-sim")
    project = tmp_path / "my.project"
    project.write_text("synthslots 3\n")
    async with SimProcess("--project", str(project), "--notes", "-") as sim:
        port = sim.port
        folder = Path(port).parent
        assert folder.stat().st_mode & 0o777 == 0o700
        h = await host(lambda: sim.port)
        assert h.states[0][1]["synths"] == "3"
        for _ in range(2):
            old = sim._process
            os.kill(old.pid, signal.SIGKILL)
            await until(lambda: h.names[-1] == "searching")
            await h.connected(3)
            assert sim.port == port and sim._process.pid != old.pid
        process = sim._process
    assert process.returncode == 0  # a clean end
    assert not folder.exists()
    await until(lambda: h.names[-1] == "searching")


@pytest.mark.faults("is missing")
async def test_dead_sim_leaves_no_link(built, host, monkeypatch, tmp_path):
    """macOS gives the name of its port to the next terminal window, which is none of our business."""
    built("tracker-sim")
    terminals = []
    async with SimProcess() as sim:
        h = await host(lambda: sim.port)
        target = os.readlink(sim.port)
        monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "missing")
        os.kill(sim._process.pid, signal.SIGKILL)
        await until(lambda: h.names[-1] == "searching")
        try:
            while len(terminals) < 60 and not (terminals and os.ttyname(terminals[-1][1]) == target):
                terminals.append(os.openpty())
            await asyncio.sleep(2.5)  # a few attempts by both
            assert not select.select([master for master, _ in terminals], [], [], 0)[0]
            assert not os.path.lexists(sim.port) and h.names == ["connected", "searching"]
        finally:
            for pair in terminals:
                os.close(pair[0])
                os.close(pair[1])


async def test_port_of_a_sim_that_just_died(built):
    """Asking for the port is enough to have the link removed, before the event loop knows of the death."""
    built("tracker-sim")
    async with SimProcess() as sim:
        pid = sim._process.pid
        assert os.path.lexists(sim.port)
        os.kill(pid, signal.SIGKILL)
        with suppress(ChildProcessError):  # asyncio's own thread may have been faster
            os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
        assert not os.path.lexists(sim.port)


@pytest.mark.faults("bad luck", "worse luck")
async def test_restart_that_fails(built, monkeypatch, caplog):
    built("tracker-sim")
    async with SimProcess() as sim:
        start, old = sim._start, sim._process
        failures = [simproc.SimError("bad luck"), RuntimeError("worse luck")]

        async def bad_start():
            if failures:
                raise failures.pop(0)
            await start()

        monkeypatch.setattr(sim, "_start", bad_start)
        os.kill(old.pid, signal.SIGKILL)
        await until(lambda: sim._process not in (None, old) and os.path.lexists(sim.port), 15)
    assert "bad luck" in caplog.text and "worse luck" in caplog.text


async def test_sim_process_notes_on_stdout(built, host):
    """Nobody wants the notes, but they must not fill the pipe."""
    built("tracker-sim")
    async with SimProcess("--notes", "-") as sim:
        h = await host(lambda: sim.port)
        await h.request("eval", body=b"setcps 50")
        for slot in range(1, 9):
            await h.request("eval", body=f'd{slot} $ s "bd_01*16"'.encode())
        await asyncio.sleep(1)
        assert (await h.request("status")).ok


async def test_sim_process_that_hangs_is_killed(built):
    built("tracker-sim")
    async with SimProcess() as sim:
        process = sim._process
        os.kill(process.pid, signal.SIGSTOP)
    assert process.returncode == -signal.SIGKILL


async def test_sim_process_that_cannot_start(built, monkeypatch, tmp_path):
    built("tracker-sim")
    monkeypatch.setattr(simproc.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(SimError, match="nowhere"):
        async with SimProcess("--project", "nowhere"):
            pass
    monkeypatch.setattr(simproc, "PROGRAM", tmp_path / "tracker-sim")
    with pytest.raises(SimError, match="make sim"):
        async with SimProcess():
            pass
    assert list(tmp_path.iterdir()) == []
