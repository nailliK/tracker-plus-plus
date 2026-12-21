# SPDX-License-Identifier: GPL-3.0-or-later
"""An exception nobody expected must not end the editor: it would take the text along.

Everything of ours that Textual or the event loop calls runs in `guarded`, which logs what goes wrong.
`FaultLog` writes it to a file, with all other errors that the package logs, and tells the user.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

LOGGER = "tracker_live"  # the parent of all our loggers

_log = logging.getLogger(__name__)


@contextmanager
def guarded(asked: bool = False) -> Iterator[None]:
    """Log an exception and go on behind the block. Also a decorator, but not for `async` functions.

    `asked`: the user has just asked for this, and is told every time, not only the first.
    """
    try:
        yield
    except Exception:
        _log.exception("unexpected", extra={"asked": asked})


class FaultLog(logging.Handler):
    """Writes each error to `path`, once: a fault in a timer would fill the disk. `show` gets a message."""

    def __init__(self, path: Path, show: Callable[[str], object]) -> None:
        super().__init__(logging.ERROR)
        self.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
        self.path = path
        self._show = show
        self._seen: set[object] = set()
        self._broken = False

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._emit(record)
        except Exception:
            if not self._broken or getattr(record, "asked", False):
                self._broken = True
                with suppress(Exception):
                    self._show("Something went wrong, and the details could not be written")

    def _emit(self, record: logging.LogRecord) -> None:
        error = record.exc_info[1] if record.exc_info else None
        if error:
            place = tuple((f.filename, f.lineno) for f in traceback.extract_tb(error.__traceback__))
            fault: object = (type(error), place)
        else:
            fault = record.getMessage()
        new = fault not in self._seen
        details = f"details are in {_short(self.path)}"
        if new:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8", errors="backslashreplace") as file:
                    file.write(self.format(record) + "\n\n")
                self._seen.add(fault)
            except OSError:
                self._seen.add(fault)
                details = f"{type(error).__name__}: {error}"
        if error and (new or getattr(record, "asked", False)):
            self._show(f"Something went wrong; {details}")


def _short(path: Path) -> str:
    """So that it fits on the message line."""
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)
