# SPDX-License-Identifier: GPL-3.0-or-later
"""Unsaved text on the disk, for when the editor ends without having saved it. No screen.

Every open document has a recovery file of its own, `<key of its file>-<id>.json`, while its text differs from
the file's. The editor holds a lock on `<id>.lock` as long as it runs, and the system releases it however the
editor ends: a text whose lock is free is lost, and is offered.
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

# When the recovery file is written, as Vim writes its swap file, with Vim's defaults:
UPDATETIME = 4.0  # 'updatetime': seconds without a change
UPDATECOUNT = 200  # 'updatecount': or this many changes

type Wanted = tuple[Path | None, str]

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
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EACCES):
            return None
        raise
    return fd


def _lock_of(file: Path) -> Path:
    return file.with_name(f"{file.stem.rpartition('-')[2]}.lock")


@dataclass(eq=False)
class Claim:
    """The lost text of an editor that has ended. No other editor offers it until it is released."""

    path: Path | None
    time: float
    text: str
    file: Path
    _fd: int | None

    def delete(self) -> None:
        """Decided on. Nothing after `release`."""
        if self._fd is None:
            return
        self.file.unlink(missing_ok=True)
        _lock_of(self.file).unlink(missing_ok=True)
        self.release()

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)


class Recovery:
    """The recovery file of one open document. Can be used from any thread; nothing is written after `close`."""

    def __init__(self, folder: Path) -> None:
        self.written: Wanted | None = None  # what is in the file; None: there is none
        self._folder = folder
        self._id = f"{os.getpid()}x{secrets.token_hex(4)}"
        self._lock_file = folder / f"{self._id}.lock"
        self._fd: int | None = None
        self._file: Path | None = None
        self._turn = threading.Lock()
        self._closed = False

    def write(self, path: Path | None, text: str) -> None:
        """Keep this text in place of the one before."""
        with self._turn:
            if not self._closed:
                self._write(path, text)

    def remove(self) -> None:
        """There is nothing unsaved."""
        with self._turn:
            if not self._closed:
                self._remove()

    def close(self, last: Wanted | None) -> None:
        """The document is closed, with `last` as its unsaved text, which stays for the next editor."""
        with self._turn:
            if self._closed:
                return
            self._closed = True
            try:
                if last is None:
                    self._remove()
                elif last != self.written:
                    self._write(*last)
            finally:
                if self._fd is not None:
                    os.close(self._fd)
                    self._fd = None

    def find(self, path: Path | None) -> Claim | None:
        """The newest text of this document that an editor has left behind."""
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

    def _write(self, path: Path | None, text: str) -> None:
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
        if self._file:
            self._file.unlink(missing_ok=True)
            self._file = self.written = None
        if self._fd is not None:
            self._lock_file.unlink(missing_ok=True)
            os.close(self._fd)
            self._fd = None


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


def _contents(file: Path) -> tuple[Path | None, float, str, Path]:
    match json.loads(file.read_bytes()):
        case {"path": None | str() as path, "time": int() | float() as when, "text": str() as text}:
            return Path(path) if path is not None else None, when, text, file
    raise ValueError("not a recovery file")


class Keeper:
    """Keeps a document's recovery file up to date, in the background, on the event loop.

    `wanted` gives the document's path and text, or None if nothing is unsaved: then the file goes at once.
    `changed` must be called when that may have changed. `failed` is told once why nothing can be written;
    the next change tries again.
    """

    def __init__(self, recovery: Recovery, wanted: Callable[[], Wanted | None], failed: Callable[[str], object]) -> None:
        self._recovery = recovery
        self._wanted = wanted
        self._failed = failed
        self._has_failed = False
        self._task: asyncio.Task[None] | None = None
        self._changes = 0  # since the last write
        self._change = asyncio.Event()

    def changed(self) -> None:
        self._changes += 1
        self._change.set()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    def close(self, last: Wanted | None) -> None:
        """The document is closed: `last` stays in the recovery file, or with None nothing does."""
        if self._task:
            self._task.cancel()
        try:
            self._recovery.close(last)
        except OSError as e:
            _log.info("the last change is lost: %s", e)

    def keep(self) -> None:
        """The editor ends without having asked: write the last change."""
        self.close(self._wanted())

    async def _run(self) -> None:
        while self._changes:
            if self._changes < UPDATECOUNT and self._wanted() is not None:
                self._change.clear()
                with suppress(TimeoutError):
                    await asyncio.wait_for(self._change.wait(), UPDATETIME)
                    continue
            self._changes = 0
            try:
                wanted = self._wanted()
                if wanted is None:
                    await asyncio.to_thread(self._recovery.remove)
                elif wanted != self._recovery.written:
                    await asyncio.to_thread(self._recovery.write, *wanted)
            except OSError as e:
                if not self._has_failed:
                    self._has_failed = True
                    self._failed(e.strerror or str(e))
                return
