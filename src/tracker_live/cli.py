# SPDX-License-Identifier: GPL-3.0-or-later
"""The `tracker-live` command."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys
from codecs import getincrementaldecoder
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from subprocess import DEVNULL, Popen

from textual.drivers import linux_driver

from tracker_live import files, simproc
from tracker_live.link import find_tracker
from tracker_live.simproc import SimError, SimProcess
from tracker_live.ui.app import TrackerLiveApp

STOP_TIMEOUT = 2.0  # seconds
FILES_TIMEOUT = 1.0  # seconds that the end waits for a file that is being written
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


def accept_any_input() -> None:
    """Bytes on the keyboard that aren't UTF-8 become U+FFFD. Textual's input thread would end with them."""
    linux_driver.getincrementaldecoder = lambda name: partial(getincrementaldecoder(name), errors="replace")


async def build_simulator() -> None:
    """Build the simulator if it isn't there, as after a fresh clone."""
    if simproc.PROGRAM.exists():
        return
    print("Building the simulator, once…", file=sys.stderr)
    try:
        # Not asyncio's: that collects a process by itself, and then its number can be used again.
        make = Popen(
            ["make", "sim"], cwd=simproc.ROOT, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, start_new_session=True
        )
    except OSError:
        make = None
    if make:
        try:
            await _ended(make)
            make.wait()
        finally:
            if make.returncode is None:
                await _end(make)
    if not make or make.returncode:
        raise _Problem(f"can't build the simulator. To see why, run `make sim` in {simproc.ROOT}")


async def _ended(process: Popen) -> None:
    """Returns when the process has ended, but leaves it to be collected."""
    await asyncio.to_thread(os.waitid, os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)


async def _end(leader: Popen) -> None:
    """End a process and its children, all in a session of their own.

    The process is collected last: until then its number, and so the group's, can't be anybody else's.
    """
    with suppress(ProcessLookupError, PermissionError):  # all have ended
        os.killpg(leader.pid, signal.SIGTERM)  # make then removes what is half built
    with suppress(TimeoutError):
        await asyncio.wait_for(_ended(leader), STOP_TIMEOUT)
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(leader.pid, signal.SIGKILL)
    leader.wait()


async def _run(args: argparse.Namespace) -> int:
    """Everything that must be cleaned up after, also when a signal ends it."""
    app: TrackerLiveApp | None = None
    code = 0  # set by a signal
    main_task = asyncio.current_task()

    def stop(number: int) -> None:
        nonlocal code
        first, code = not code, 128 + number
        if app:
            app.leave_at_once(code)
        elif first:  # a second one must not cut off the cleaning up
            main_task.cancel()

    async def edit(find_port: Callable[[], str | None]) -> int:
        nonlocal app
        app = TrackerLiveApp(args.file, find_port, STATE_DIR)
        accept_any_input()
        try:
            await app.run_async()
        finally:
            app.filing.keep_text()  # does nothing if the app got as far as that
            files.finish(FILES_TIMEOUT)
        return 1 if app.return_code is None else app.return_code  # None: Textual gave up by itself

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
