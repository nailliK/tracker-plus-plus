# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the simulated Tracker (build/tracker-sim) as a child process."""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from asyncio.subprocess import PIPE, Process
from pathlib import Path
from typing import Self

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = ROOT / "build" / "tracker-sim"

START_TIMEOUT = 10.0  # seconds
STOP_TIMEOUT = 2.0
RESTART_INTERVAL = 1.0  # at most one start in this time, if it keeps dying

_log = logging.getLogger(__name__)


class SimError(Exception):
    """The simulator can't be started; the message says why."""


class SimProcess:
    """`async with SimProcess(*args) as sim` runs tracker-sim and restarts it if it dies.

    `sim.port` is set on entering and stays the same: a link in a private folder, gone while the
    simulator is.
    """

    port: str

    def __init__(self, *args: str) -> None:
        self._args = args
        self._process: Process | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    async def __aenter__(self) -> Self:
        self._folder = tempfile.mkdtemp(prefix="tracker-live-")  # only for this user
        self.port = str(Path(self._folder) / "tracker")
        try:
            await self._start()
        except BaseException:
            await self._clean_up()
            raise
        self._keep_running_task = self._spawn(self._keep_running())
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._keep_running_task.cancel()
        await asyncio.wait([self._keep_running_task])
        await self._clean_up()

    async def _clean_up(self) -> None:
        try:
            await self._stop_process()
            if self._tasks:
                await asyncio.wait(self._tasks)
        finally:
            shutil.rmtree(self._folder, ignore_errors=True)

    def _spawn(self, coroutine) -> asyncio.Task[None]:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _start(self) -> None:
        """Returns when the port is there."""
        try:
            self._process = process = await asyncio.create_subprocess_exec(
                PROGRAM, *self._args, "--exit-with-stdin", "--link", self.port, stdin=PIPE, stdout=PIPE, stderr=PIPE
            )
        except FileNotFoundError:
            raise SimError(f"{PROGRAM} is missing. Build it with `make sim` in {ROOT}") from None
        except OSError as e:
            raise SimError(f"can't run {PROGRAM}: {e}") from e
        try:
            async with asyncio.timeout(START_TIMEOUT):
                line = await process.stdout.readline()
                if not line.startswith(b"port "):
                    message = (await process.stderr.read()).decode(errors="replace").strip()
                    raise SimError(message or f"tracker-sim ended with code {await process.wait()}")
        except TimeoutError:
            raise SimError(f"tracker-sim wasn't ready after {START_TIMEOUT:g} s") from None
        # Nobody needs the rest, such as notes, but a full pipe would stop the simulator.
        self._spawn(_drain(process.stdout))
        self._spawn(_drain(process.stderr))

    async def _keep_running(self) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        while True:
            if self._process:
                await self._process.wait()
            await asyncio.sleep(started + RESTART_INTERVAL - loop.time())
            started = loop.time()
            try:
                await self._start()
            except SimError as e:
                _log.error("can't restart the simulator: %s", e)
                await self._stop_process()

    async def _stop_process(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.stdin.close()  # --exit-with-stdin
        try:
            await asyncio.wait_for(process.wait(), STOP_TIMEOUT)
        except TimeoutError:
            process.kill()
            await process.wait()


async def _drain(stream: asyncio.StreamReader) -> None:
    while await stream.read(65536):
        pass
