# SPDX-License-Identifier: GPL-3.0-or-later
"""The simulated Tracker as a child process: its port, its end, and what it can't start with."""

import asyncio
import os
import select
import signal
import time
from contextlib import suppress
from pathlib import Path

import pytest

from tracker_live import simproc
from tracker_live.link import Link
from tracker_live.simproc import SimError, SimProcess

pytestmark = pytest.mark.filterwarnings("error")


async def until(check, seconds=5.0):
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)
    return value


class Host:
    """A link to the simulator, and every state it reported."""

    def __init__(self, link, states):
        self.link, self.request, self.states = link, link.request, states

    @property
    def names(self):
        return [state for state, _ in self.states]


@pytest.fixture
async def host():
    """host(find_port) is a Link that has connected. All are stopped at the end."""
    links = []

    async def start(find_port):
        states = []
        link = Link(find_port, lambda message: None, lambda state, fields: states.append((state, fields)))
        links.append(link)
        await link.start()
        await until(lambda: states and states[-1][0] == "connected")
        return Host(link, states)

    yield start
    for link in links:
        await link.stop()


async def test_sim_process(built, host, tmp_path):
    built("tracker-sim")
    project = tmp_path / "my.project"
    project.write_text("tracks 3\n")
    async with SimProcess("--project", str(project), "--notes", "-") as sim:
        folder = Path(sim.port).parent
        assert folder.stat().st_mode & 0o777 == 0o700
        h = await host(lambda: sim.port)
        assert h.states[0][1]["tracks"] == "3"
        process = sim._process
    assert process.returncode == 0  # a clean end
    assert not folder.exists()
    await until(lambda: h.names[-1] == "searching")


async def test_dead_sim_leaves_no_link(built, host):
    """macOS gives the name of its port to the next terminal window, which is none of our business."""
    built("tracker-sim")
    terminals = []
    async with SimProcess() as sim:
        h = await host(lambda: sim.port)
        target = os.readlink(sim.port)
        os.kill(sim._process.pid, signal.SIGKILL)
        await until(lambda: h.names[-1] == "searching")
        try:
            while len(terminals) < 60 and not (terminals and os.ttyname(terminals[-1][1]) == target):
                terminals.append(os.openpty())
            await asyncio.sleep(2.5)  # a few attempts by the link: the simulator isn't started again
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


async def test_sim_process_notes_on_stdout(built, host):
    """Nobody wants the notes, but they must not fill the pipe."""
    built("tracker-sim")
    async with SimProcess("--notes", "-") as sim:
        h = await host(lambda: sim.port)
        await h.request("eval", body=b"setcps 3")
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
