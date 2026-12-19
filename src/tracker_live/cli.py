# SPDX-License-Identifier: GPL-3.0-or-later
"""The `tracker-live` command."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys
from asyncio.subprocess import DEVNULL
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from tracker_live import simproc
from tracker_live.link import find_tracker
from tracker_live.simproc import SimError, SimProcess
from tracker_live.ui.app import TrackerLiveApp

STOP_TIMEOUT = 2.0  # seconds
STATE_DIR = Path.home() / ".local" / "state" / "tracker-live"


class _Problem(Exception):
    """Something the user has to change; the message says what."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _Problem(f"{message} (see tracker-live --help)")


def _parser() -> _Parser:
    parser = _Parser(
        prog="tracker-live",
        description="Live code Tidal patterns on a Polyend Tracker+. Finds the Tracker by itself, unless told otherwise.",
        allow_abbrev=False,
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--port", metavar="PATH", help="use this serial port")
    where.add_argument("--sim", action="store_true", help="start a simulated Tracker and connect to it")
    parser.add_argument("file", nargs="?", type=Path, help="the .tidal file to open; it doesn't have to exist yet")
    return parser


async def build_simulator() -> None:
    """Build the simulator if it isn't there, as after a fresh clone."""
    if simproc.PROGRAM.exists():
        return
    print("Building the simulator, once…", file=sys.stderr)
    try:
        make = await asyncio.create_subprocess_exec(
            "make", "sim", cwd=simproc.ROOT, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, start_new_session=True
        )
        try:
            built = await make.wait() == 0
        finally:
            await _end(make)
    except OSError:
        built = False
    if not built:
        raise _Problem(f"can't build the simulator. To see why, run `make sim` in {simproc.ROOT}")


async def _end(leader: asyncio.subprocess.Process) -> None:
    """End a process and its children, all in a session of their own, if they still run."""
    with suppress(ProcessLookupError, PermissionError):  # none left, or only ones that have ended
        os.killpg(leader.pid, signal.SIGTERM)  # make then removes what is half built
        with suppress(TimeoutError):
            await asyncio.wait_for(leader.wait(), STOP_TIMEOUT)
        os.killpg(leader.pid, signal.SIGKILL)


async def _run(args: argparse.Namespace) -> int:
    """Everything that must be cleaned up after, also when a signal ends it."""
    app: TrackerLiveApp | None = None
    code = 0  # set by a signal
    main_task = asyncio.current_task()

    def stop(number: int) -> None:
        nonlocal code
        first, code = not code, 128 + number
        if app:
            app.exit(return_code=code)
        elif first:  # a second one must not cut off the cleaning up
            main_task.cancel()

    async def edit(find_port: Callable[[], str | None]) -> int:
        nonlocal app
        app = TrackerLiveApp(args.file, find_port, STATE_DIR)
        await app.run_async()
        return app.return_code or 0

    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(number, stop, number)
    try:
        if args.sim:
            await build_simulator()
            async with SimProcess() as sim:
                return await edit(lambda: sim.port)
        if args.port is None:
            return await edit(find_tracker)
        return await edit(lambda: args.port if Path(args.port).exists() else None)
    except asyncio.CancelledError:
        if not code:
            raise
        return code


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        if args.port is not None and not Path(args.port).is_char_device():
            raise _Problem(f"there is no serial port {args.port}")
        return asyncio.run(_run(args))
    except SystemExit as e:  # --help
        return int(e.code or 0)
    except KeyboardInterrupt:  # before or after `_run`
        return 128 + signal.SIGINT
    except (_Problem, SimError) as e:
        print(f"tracker-live: {' '.join(str(e).split())}", file=sys.stderr)
        return 1
