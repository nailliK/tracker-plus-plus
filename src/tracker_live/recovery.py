# SPDX-License-Identifier: GPL-3.0-or-later
"""Unsaved text on the disk, for when the editor ends without having saved it. No screen.

Every running editor has a file of its own, `<key of the document>-<editor>.json`, and holds a lock on
`<editor>.lock`. The system releases the lock however the editor ends, so a text whose lock is free is lost.
"""

from __future__ import annotations

import asyncio
import errno
import fcntl
import hashlib
import json
import logging
import os
import secrets
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from tracker_live import files
from tracker_live.background import in_thread
from tracker_live.faults import guarded

DELAY = 0.3  # seconds from a change until it is written
INTERVAL = 1.0  # seconds between two writes, at least
RETRY = 5.0  # seconds until the next try if writing fails
PATIENCE = 1.0  # seconds that the end of the editor waits for a write that hangs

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


@dataclass(eq=False)
class Claim:
    """The lost text of an editor that has ended. No other editor offers it until it is released."""

    path: Path | None
    time: float
    text: str
    _file: Path
    _lock_file: Path
    _fd: int | None

    def delete(self) -> None:
        self._file.unlink(missing_ok=True)
        self._lock_file.unlink(missing_ok=True)
        self.release()

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


class Recovery:
    """The recovery file of this editor. Can be used from any thread."""

    def __init__(self, folder: Path) -> None:
        self.written: tuple[Path | None, str] | None = None  # what is in the file; None: there is none
        self._folder = folder
        self._id = f"{os.getpid()}x{secrets.token_hex(4)}"
        self._lock_file = folder / f"{self._id}.lock"
        self._fd: int | None = None
        self._file: Path | None = None
        self._turn = threading.Lock()
        self._closed = False

    def write(self, path: Path | None, text: str) -> None:
        """Keep this text in place of the one before. Does nothing after `close`."""
        with self._turn:
            self._write(path, text)

    def remove(self) -> None:
        with self._turn:
            self._remove()

    def close(self, last: tuple[Path | None, str] | None = None, keep: bool = True) -> None:
        """The editor ends: write `last`, if given, or delete the file, and give up the lock."""
        free = self._turn.acquire(timeout=PATIENCE)
        try:
            if self._closed:
                return
            try:
                if not keep:
                    self._remove()
                elif last and last != self.written:
                    self._write(*last)
            finally:
                self._closed = True
                if self._fd is not None:
                    os.close(self._fd)
                    self._fd = None
        finally:
            if free:
                self._turn.release()

    def find(self, path: Path | None) -> Claim | None:
        """The newest text of this document that an editor has left behind."""
        found = []
        for file in self._folder.glob(f"{_key(path)}-*.json"):
            with suppress(OSError, ValueError):
                found.append((_contents(file)[1], file))
        for _, file in sorted(found, reverse=True):
            with suppress(OSError, ValueError):
                if claim := self._claim(file, path):
                    return claim
        return None

    def _claim(self, file: Path, path: Path | None) -> Claim | None:
        lock_file = self._folder / f"{file.stem.rpartition('-')[2]}.lock"
        fd = _lock(lock_file)
        if fd is None:
            return None
        try:
            its_path, when, text = _contents(file)  # again: it may have changed or gone before we had the lock
            if path and its_path and path.exists() and its_path.exists() and not files.same(path, its_path):
                raise ValueError("the document of another name")
        except (OSError, ValueError):
            if not file.exists():
                lock_file.unlink(missing_ok=True)
            os.close(fd)
            raise
        return Claim(its_path, when, text, file, lock_file, fd)

    def _write(self, path: Path | None, text: str) -> None:
        if self._closed:
            return
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._fd is None:
            self._fd = _lock(self._lock_file)
        contents = {"path": None if path is None else os.path.abspath(path), "time": time.time(), "text": text}
        file = self._folder / f"{_key(path)}-{self._id}.json"
        temporary = self._folder / f"{self._id}-{secrets.token_hex(4)}.tmp"
        files.replace_file(file, temporary, json.dumps(contents).encode(), mode=0o600)
        old, self._file, self.written = self._file, file, (path, text)
        if old and old != file:
            old.unlink(missing_ok=True)

    def _remove(self) -> None:
        if self._closed:
            return
        if self._file:
            self._file.unlink(missing_ok=True)
            self._file = self.written = None
        if self._fd is not None:
            self._lock_file.unlink(missing_ok=True)
            os.close(self._fd)
            self._fd = None


def _contents(file: Path) -> tuple[Path | None, float, str]:
    contents = json.loads(file.read_bytes())
    match contents:
        case {"path": None | str() as path, "time": int() | float() as when, "text": str() as text}:
            return Path(path) if path is not None else None, when, text
    raise ValueError("not a recovery file")


class Keeper:
    """Keeps the recovery file up to date, in the background.

    `wanted` gives the document's path and text, or None if nothing is unsaved. `changed` must be called
    when that may have changed. `failed` is told once why nothing can be written. Runs on the event loop.
    """

    def __init__(
        self,
        recovery: Recovery,
        wanted: Callable[[], tuple[Path | None, str] | None],
        failed: Callable[[str], object],
    ) -> None:
        self._recovery = recovery
        self._wanted = wanted
        self._failed = failed
        self._has_failed = False
        self._task: asyncio.Task[None] | None = None
        self._again = False
        self._last = -INTERVAL  # when the last write began
        self._claims: list[Claim] = []
        self._in_the_file = False  # what was taken over was saved
        self._closed = False

    def saved(self) -> None:
        """The document was saved."""
        self._in_the_file = True
        self.changed()

    def changed(self) -> None:
        self._again = True
        if not self._closed and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run())

    def take_over(self, claim: Claim) -> None:
        """The editor has this text now. Its old file goes when the text is safe in the editor's own."""
        self._claims.append(claim)
        self._in_the_file = False

    def close(self, keep: bool) -> None:
        """The editor ends. `keep` the text that is unsaved, with the last change. Only the first call counts."""
        if self._closed:
            return
        self._closed = True
        if self._task:
            self._task.cancel()
        last, keep_file = None, keep
        if keep:
            with guarded():  # if this fails, what is on the disk stays
                last = self._wanted()
                keep_file = last is not None
        try:
            with guarded():
                try:
                    self._recovery.close(last, keep_file)
                    if last or not keep or self._in_the_file:
                        self._drop_claims()
                except OSError as e:
                    _log.info("the last change is lost: %s", e)
        finally:
            for claim in self._claims:
                claim.release()

    async def _run(self) -> None:
        clock = asyncio.get_running_loop().time
        while self._again and not self._closed:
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
            if self._in_the_file:
                await in_thread(self._drop_claims)
            return
        if wanted != self._recovery.written:
            await in_thread(self._recovery.write, *wanted)
        if self._recovery.written == wanted:
            await in_thread(self._drop_claims)

    def _drop_claims(self) -> None:
        while self._claims:
            self._claims.pop().delete()
