# SPDX-License-Identifier: GPL-3.0-or-later
"""The `tracker-live` command."""

from __future__ import annotations

import argparse
import asyncio
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from tracker_live import simproc
from tracker_live.link import find_tracker
from tracker_live.simproc import SimError, SimProcess
from tracker_live.ui.app import TrackerLiveApp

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


def build_simulator() -> None:
    """Build the simulator if it isn't there, as after a fresh clone."""
    if simproc.PROGRAM.exists():
        return
    print("Building the simulator, once…", file=sys.stderr)
    try:
        built = subprocess.run(["make", "sim"], cwd=simproc.ROOT, capture_output=True).returncode == 0
    except OSError:
        built = False
    if not built:
        raise _Problem(f"can't build the simulator. To see why, run `make sim` in {simproc.ROOT}")


async def _edit(path: Path | None, find_port: Callable[[], str | None]) -> int:
    app = TrackerLiveApp(path, find_port, STATE_DIR)
    loop = asyncio.get_running_loop()
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    for s in signals:  # or the terminal would be left as it is
        loop.add_signal_handler(s, lambda s=s: app.exit(return_code=128 + s))
    await app.run_async()
    return app.return_code or 0


async def _edit_with_simulator(path: Path | None) -> int:
    async with SimProcess() as sim:
        return await _edit(path, lambda: sim.port)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        if args.sim:
            build_simulator()
            return asyncio.run(_edit_with_simulator(args.file))
        if args.port is None:
            return asyncio.run(_edit(args.file, find_tracker))
        if not Path(args.port).is_char_device():
            raise _Problem(f"there is no serial port {args.port}")
        return asyncio.run(_edit(args.file, lambda: args.port if Path(args.port).exists() else None))
    except SystemExit as e:  # --help
        return int(e.code or 0)
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
    except (_Problem, SimError) as e:
        print(f"tracker-live: {' '.join(str(e).split())}", file=sys.stderr)
        return 1
