# SPDX-License-Identifier: GPL-3.0-or-later
"""When work runs: what may take long, such as files, away from the event loop; and what may not wait, at once."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine
from contextlib import suppress


def at_once[T](coroutine: Coroutine[None, None, T]) -> asyncio.Task[T]:
    """Run this now, up to the first thing it waits for, and from there on as a task."""
    return asyncio.Task(coroutine, loop=asyncio.get_running_loop(), eager_start=True)


def at_most(seconds: float, function: Callable[[], object]) -> None:
    """Run this and wait, but not for ever: a disk may hang. Then it goes on in the background."""
    thread = threading.Thread(target=function, name="background", daemon=True)
    thread.start()
    thread.join(seconds)


async def in_thread[T](function: Callable[..., T], *args: object, name: str = "background") -> T:
    """Like `asyncio.to_thread`, but a disk that hangs doesn't keep the program from ending."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()

    def finish(result: T | None, error: BaseException | None) -> None:
        if future.done():  # nobody waits any more
            return
        if error:
            future.set_exception(error)
        else:
            future.set_result(result)  # type: ignore[arg-type]

    def run() -> None:
        result = error = None
        try:
            result = function(*args)
        except BaseException as e:
            error = e
        with suppress(RuntimeError):  # the loop has ended
            loop.call_soon_threadsafe(finish, result, error)

    threading.Thread(target=run, name=name, daemon=True).start()
    return await future
