# SPDX-License-Identifier: GPL-3.0-or-later
"""The system's clipboard, through `pbcopy` and `pbpaste`.

Terminal.app doesn't know the escape code that Textual copies with.
"""

from __future__ import annotations

import asyncio
import os
import subprocess

TIMEOUT = 5.0  # seconds


class Clipboard:
    """One thing after the other, in the order of the calls."""

    def __init__(self) -> None:
        self._turn = asyncio.Lock()

    async def copy(self, text: str) -> bool:
        """False if the system's clipboard can't be used."""
        async with self._turn:
            return await asyncio.to_thread(_run, "pbcopy", text) is not None

    async def paste(self) -> str | None:
        """None if the system's clipboard can't be used."""
        async with self._turn:
            return await asyncio.to_thread(_run, "pbpaste")


def _run(program: str, text: str = "") -> str | None:
    env = {**os.environ, "LC_ALL": "en_US.UTF-8"}  # without it, everything but ASCII is lost
    try:
        done = subprocess.run(
            [program],
            input=text.encode("utf-8", "replace"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=TIMEOUT,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace")
