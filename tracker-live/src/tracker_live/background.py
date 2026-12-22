# SPDX-License-Identifier: GPL-3.0-or-later
"""Work that may not wait."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine


def at_once[T](coroutine: Coroutine[None, None, T]) -> asyncio.Task[T]:
    """Run this now, up to the first thing it waits for, and from there on as a task."""
    return asyncio.Task(coroutine, loop=asyncio.get_running_loop(), eager_start=True)
