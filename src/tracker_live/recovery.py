# SPDX-License-Identifier: GPL-3.0-or-later
"""Unsaved text on the disk, for when the editor ends without having saved it. No screen.

Every open document has a recovery file of its own, `<key of the document>-<id>.json`, and a lock on `<id>.lock`.
The system releases the lock however the editor ends, so a text whose lock is free is lost, and is offered.

The rules, for every way through the editor:

1. An own file belongs to one open document (`Recovery`). It is there as long as the document's text differs
   from what its file is known to have. While the file is being written that isn't known.
2. It is deleted when the document was saved with this text or a newer one, when the text is the file's again,
   or when the user gives it up with No. But No keeps it, with the newest text, if a save still runs, or ran
   when the question was asked and failed since: the user may have said No only because the disk hangs. Then it
   goes if that save ends well before the editor has gone; if not, it stays and is offered again.
   The question promises this copy only when the newest text is in the file already (`ensure`).
   Whatever the user says, it stays while the document's file is written in place, and when that ended badly
   (`held`): the file may be cut off, and this is the only whole text.
3. A lost text of another editor (`Claim`) is deleted only by No, by a save after it was recovered, or if the
   document's file has the same text. Recovered and then undone, or passed over with Escape, it stays. An own
   file that has grown out of a recovered text names that text's file, and takes it along when it is decided on.
4. Nothing is written after `close`: `write` and `hold` raise.
"""

from __future__ import annotations

import asyncio
import errno
import fcntl
import hashlib
import itertools
import json
import logging
import os
import re
import secrets
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from tracker_live import files
from tracker_live.background import at_most, in_thread
from tracker_live.faults import guarded

DELAY = 0.3  # seconds from a change until it is written
INTERVAL = 1.0  # seconds between two writes, at least
RETRY = 5.0  # seconds until the next try if writing fails
PATIENCE = 1.0  # seconds that the end of the editor waits for a write that hangs

type Wanted = tuple[Path | None, str]

_ID = r"\d+x[0-9a-f]{8}"

_log = logging.getLogger(__name__)


def _key(path: Path | None) -> str:
    """The same for all names of one file, also on a disk that ignores case."""
    if path is None:
        return "untitled"
    name = unicodedata.normalize("NFC", os.path.realpath(path)).casefold()
    return hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _lock(file: Path) -> int | None:
    """Take the lock. None if an editor that runs has it."""
    fd = os.open(file, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EACCES):
            os.close(fd)
            return None
        # A file system without locks: better offer a text too often than lose it.
    return fd


def _lock_of(file: Path) -> Path:
    return file.with_name(f"{file.stem.rpartition('-')[2]}.lock")


class Outdated(OSError):
    """A newer text was written or saved first."""


@dataclass(eq=False)
class Claim:
    """The lost text of an editor that has ended. No other editor offers it until it is released."""

    path: Path | None
    time: float
    text: str
    file: Path
    _replaces: list[str]
    _fd: int | None

    def delete(self) -> None:
        """Decided on, and so are the older texts that this one has grown out of. Nothing after `release`."""
        if self._fd is None:
            return
        self.file.unlink(missing_ok=True)
        _lock_of(self.file).unlink(missing_ok=True)
        self.release()
        for name in self._replaces:
            if re.fullmatch(rf"[0-9a-z]+-{_ID}\.json", name):
                with suppress(OSError, ValueError):
                    if older := _claim(self.file.with_name(name)):
                        older.delete()

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)


class Recovery:
    """The recovery file of one open document. Can be used from any thread.

    `next_order` numbers the texts as they are taken from the editor, so that an older one never replaces a
    newer one, whatever the threads do.
    """

    def __init__(self, folder: Path) -> None:
        self.written: Wanted | None = None  # what is in the file; None: there is none
        self.held: Path | None = None  # this file may be cut off, or soon be
        self._folder = folder
        self._replaces: tuple[str, ...] = ()  # as written
        self._id = f"{os.getpid()}x{secrets.token_hex(4)}"
        self._lock_file = folder / f"{self._id}.lock"
        self._fd: int | None = None
        self._file: Path | None = None
        self._count = itertools.count(1)
        self._order = 0  # of the newest text that was written or saved
        self._turn = threading.Lock()
        self._runs = False  # a save, from `begin` to `saved` or `failed`
        self._has_failed = False  # the last save
        self._holds = False  # the save that runs is in place
        self._held_before: Path | None = None
        self._closed = False
        self._refused = False  # with No, while a save ran

    def next_order(self) -> int:
        return next(self._count)

    def write(
        self, path: Path | None, text: str, order: int | None = None, replaces: tuple[str, ...] = ()
    ) -> None:
        """Keep this text in place of the one before. `replaces`: the claimed files that it has grown out of."""
        with self._turn:
            self._write(self.held or path, text, self.next_order() if order is None else order, replaces)

    def remove(self) -> None:
        """There is nothing unsaved. Does nothing while the file is `held`."""
        with self._turn:
            if not self._closed and not self.held:
                self._remove()

    def ensure(self, path: Path | None, text: str, order: int, replaces: tuple[str, ...] = ()) -> None:
        """When this returns, the text is in the recovery file, which was looked at.

        Raises OSError if it can't be, and Outdated if a newer one was written, or this or a newer one saved.
        """
        with self._turn:
            if self._closed:
                raise OSError(errno.ECANCELED, "the document is closed")
            if self.written == (self.held or path, text) and self._is_there(text):
                self._order = max(order, self._order)
                return
            if order < self._order or (order == self._order and not self.written):
                raise Outdated(errno.ECANCELED, "a newer text came first")
            if not self._lock_file.exists():  # somebody has deleted it
                self._give_up_lock()
            self._write(self.held or path, text, order, replaces)

    def _is_there(self, text: str) -> bool:
        with suppress(OSError, ValueError):
            return self._file is not None and _contents(self._file)[2] == text
        return False

    def begin(self) -> None:
        """A save of the document begins. `saved` or `failed` must follow. Doesn't wait for other threads."""
        self._runs, self._has_failed = True, False

    def hold(self, path: Path, text: str, order: int, replaces: tuple[str, ...] = ()) -> None:
        """The file `path` is about to be written in place with this text. Raises if it can't be kept first."""
        with self._turn:
            if self.written and self._order > order:
                text, order, replaces = self.written[1], self._order, self._replaces
            self._write(path, text, max(order, self._order), replaces)
            self._held_before, self.held, self._holds = self.held, path, True

    def saved(self, order: int) -> None:
        """The text of this number is in the document's file. Also after `close`."""
        with self._turn:
            self.held, self._holds, self._runs = None, False, False
            if self._order <= order or self._refused:
                self._order = max(order, self._order)
                self._remove()
            elif self._closed:
                self._give_up_lock()

    def failed(self, torn: bool) -> None:
        """Saving has ended, and the document's file is as it was, unless `torn`. Also after `close`."""
        with self._turn:
            if self._holds and not torn:
                self.held = self._held_before
            self._holds, self._runs, self._has_failed = False, False, True
            if self._closed:
                self._give_up_lock()

    def close(
        self,
        last: Wanted | None = None,
        keep: bool = True,
        replaces: tuple[str, ...] = (),
        promised: bool = False,
    ) -> bool:
        """The document is closed, with `last` as its unsaved text. Whether no recovery file is left.

        Without `keep` the text is given up, as rule 2 says. `promised`: a save ran when the user was asked.
        """
        free = self._turn.acquire(timeout=PATIENCE)
        try:
            if self._closed:
                return False
            try:
                if not free:
                    return False
                if keep or self.held or self._runs or (promised and self._has_failed):
                    self._refused = not keep and self._runs
                    if last and last != self.written:
                        self._write(self.held or last[0], last[1], self.next_order(), replaces)
                else:
                    self._remove()
                return self._file is None
            finally:
                self._closed = True
                if not self._runs:  # else the save gives it up when it ends
                    self._give_up_lock()
        finally:
            if free:
                self._turn.release()

    @property
    def runs(self) -> bool:
        return self._runs

    @property
    def has_failed(self) -> bool:
        """The last save."""
        return self._has_failed

    def find(self, path: Path | None) -> Claim | None:
        """The newest text of this document that an editor has left behind."""
        self._tidy()
        found = []
        for file in self._folder.glob(f"{_key(path)}-*.json"):
            with suppress(OSError, ValueError):
                found.append((_contents(file)[1], file))
        for _, file in sorted(found, reverse=True):
            with suppress(OSError, ValueError):
                claim = _claim(file)
                if claim and _is_other(path, claim.path):
                    claim.release()
                elif claim:
                    return claim
        return None

    def _write(self, path: Path | None, text: str, order: int, replaces: tuple[str, ...]) -> None:
        if self._closed:
            raise OSError(errno.ECANCELED, "the document is closed")
        if order < self._order:
            return
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._fd is None:
            self._tidy()
            self._fd = _lock(self._lock_file)
        contents = {
            "path": None if path is None else os.path.abspath(path),
            "time": time.time(),
            "text": text,
            "replaces": replaces,
        }
        file = self._folder / f"{_key(path)}-{self._id}.json"
        temporary = self._folder / f"{self._id}-{secrets.token_hex(4)}.tmp"
        files.replace_file(file, temporary, json.dumps(contents).encode(), mode=0o600)
        old, self._file, self.written, self._order = self._file, file, (path, text), order
        self._replaces = replaces
        if old and old != file:
            old.unlink(missing_ok=True)

    def _remove(self) -> None:
        if self._file:
            self._file.unlink(missing_ok=True)
            self._file = self.written = None
        if self._fd is not None:
            self._lock_file.unlink(missing_ok=True)
            self._give_up_lock()

    def _give_up_lock(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _tidy(self) -> None:
        """Remove half-written files that a kill has left. Those that are being written are locked."""
        files.remove_leftovers(self._folder, rf"{_ID}-[0-9a-f]{{8}}\.tmp")


def _claim(file: Path) -> Claim | None:
    """None if an editor that runs has it."""
    fd = _lock(_lock_of(file))
    if fd is None:
        return None
    try:
        # Read with the lock: it may have changed or gone before.
        return Claim(*_contents(file), fd)
    except (OSError, ValueError):
        if not file.exists():
            _lock_of(file).unlink(missing_ok=True)
        os.close(fd)
        raise


def _is_other(path: Path | None, its_path: Path | None) -> bool:
    """Whether these are two files after all, as on a disk that doesn't ignore case."""
    return bool(path and its_path and path.exists() and its_path.exists() and not files.same(path, its_path))


def _contents(file: Path) -> tuple[Path | None, float, str, Path, list[str]]:
    contents = json.loads(file.read_bytes())
    match contents:
        case {"path": None | str() as path, "time": int() | float() as when, "text": str() as text}:
            replaces = contents.get("replaces", [])
            names = [name for name in replaces if isinstance(name, str)] if isinstance(replaces, list) else []
            return Path(path) if path is not None else None, when, text, file, names
    raise ValueError("not a recovery file")


class Keeper:
    """Keeps a document's recovery file up to date, in the background.

    `wanted` gives the document's path and text, or None if nothing is unsaved. `changed` must be called
    when that may have changed. `failed` is told once why nothing can be written. Runs on the event loop.
    """

    def __init__(
        self,
        recovery: Recovery,
        wanted: Callable[[], Wanted | None],
        failed: Callable[[str], object],
        replaces: Callable[[], tuple[str, ...]] = tuple,
    ) -> None:
        self._recovery = recovery
        self._wanted = wanted
        self._failed = failed
        self._replaces = replaces
        self._has_failed = False
        self._task: asyncio.Task[None] | None = None
        self._again = False
        self._last = -INTERVAL  # when the last write began
        self._stopped = False

    def changed(self) -> None:
        self._again = True
        if not self._stopped and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        """Before the recovery file is closed."""
        self._stopped = True
        if self._task:
            self._task.cancel()

    def close(self) -> None:
        """The editor ends without having asked: write the last change. Does nothing after `stop`."""
        if self._stopped:
            return
        self.stop()
        last, keep, replaces = None, True, ()
        with guarded():  # if this fails, what is on the disk stays
            replaces = self._replaces()
            last = self._wanted()
            keep = last is not None

        @guarded()
        def write() -> None:
            try:
                self._recovery.close(last, keep, replaces)
            except OSError as e:
                _log.info("the last change is lost: %s", e)

        with guarded():
            at_most(2 * PATIENCE, write)

    async def _run(self) -> None:
        clock = asyncio.get_running_loop().time
        while self._again and not self._stopped:
            if self._wanted_or_fault():
                await asyncio.sleep(max(DELAY, self._last + INTERVAL - clock()))
            self._again = False
            self._last = clock()
            with guarded():
                try:
                    await self._update()
                except OSError as e:
                    if not self._has_failed:
                        self._has_failed = True
                        self._failed(e.strerror or str(e))
                    self._again = True
                    await asyncio.sleep(RETRY)

    def _wanted_or_fault(self) -> bool:
        with guarded():
            return self._wanted() is not None
        return True

    async def _update(self) -> None:
        wanted = self._wanted()
        if wanted is None:
            await in_thread(self._recovery.remove)
        elif wanted != self._recovery.written:
            await in_thread(self._recovery.write, *wanted, self._recovery.next_order(), self._replaces())
