# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and writing documents. Whatever happens, the old or the new text is whole on the disk.

Everything here blocks: call it in a thread.
"""

from __future__ import annotations

import fcntl
import os
import secrets
import stat
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path


class NotOpened(Exception):
    """The message says why."""


class NotSaved(Exception):
    """The message says why. The file is as it was."""


class Conflict(Exception):
    """The file has something in it that the editor doesn't know of."""

    def __init__(self, data: bytes) -> None:
        super().__init__("there is something else in the file")
        self.data = data


@dataclass(frozen=True)
class Opened:
    text: str  # lines end with \n; every other character is as it was
    newline: str  # of the file: "\n" or "\r\n"
    data: bytes | None  # None: there is no such file yet


def load(path: Path) -> Opened:
    try:
        data = _read(path)
    except (OSError, ValueError) as e:
        raise NotOpened(_reason(e)) from e
    if data is None:
        folder = os.path.dirname(os.path.realpath(path))
        if not os.path.isdir(folder):  # a mistake in the path: an empty page would hide it
            raise NotOpened(f"there is no folder {folder}")
        return Opened("", "\n", None)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise NotOpened("it isn't UTF-8 text") from e
    crlf = text.count("\r\n")
    newline = "\r\n" if crlf > text.count("\n") - crlf else "\n"
    return Opened(text.replace("\r\n", "\n"), newline, data)


def save(path: Path, text: str, newline: str, known: bytes | None) -> bytes:
    """Write the text, with a newline at its end, and return what is in the file now.

    `known` is what the file had when it was last read or written; anything else in it raises `Conflict`.
    """
    try:
        target, data = Path(os.path.realpath(path)), _encoded(text, newline)
        current = _read(target)
        if current is not None and current != known:
            raise Conflict(current)
        like = target.stat() if current is not None else None
        temporary = target.parent / f".tracker-live-{secrets.token_hex(6)}.tmp"
        replace_file(target, temporary, data, like)
        return data
    except UnicodeEncodeError as e:
        raise NotSaved("it has characters that can't be written as UTF-8") from e
    except (OSError, ValueError) as e:
        raise NotSaved(_reason(e)) from e


def is_saved_as(text: str, newline: str, data: bytes | None) -> bool:
    """Whether a file with `data` has this text as `save` would write it."""
    with suppress(UnicodeEncodeError):
        return _encoded(text, newline) == data
    return False


def same(a: Path | None, b: Path | None) -> bool:
    """Whether both name one file, which need not exist."""
    if a is None or b is None:
        return False
    with suppress(OSError, ValueError):
        return os.path.samefile(a, b)
    return os.path.realpath(a) == os.path.realpath(b)


def replace_file(target: Path, temporary: Path, data: bytes, like: os.stat_result | None = None, mode: int = 0o666) -> None:
    """Write `temporary`, wait until it is on the disk, and give it the name of `target`. If that fails, nothing
    has changed. It gets the permissions of `like`, or `mode` as the user's umask leaves it.
    """
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if like else mode)
    try:
        rest = memoryview(data)
        while rest:
            rest = rest[os.write(fd, rest) :]
        if like:
            with suppress(OSError):  # only some users and file systems can
                os.fchown(fd, like.st_uid, like.st_gid)
            with suppress(OSError):
                os.fchmod(fd, stat.S_IMODE(like.st_mode))
        _flush(fd)
        os.replace(temporary, target)
    except BaseException:
        with suppress(OSError):
            os.unlink(temporary)
        raise
    finally:
        os.close(fd)
    with suppress(OSError):  # the new name, too
        folder = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


def _flush(fd: int) -> None:
    """Returns when it is on the disk itself."""
    if hasattr(fcntl, "F_FULLFSYNC"):
        with suppress(OSError):  # not every file system can
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
            return
    os.fsync(fd)


def _encoded(text: str, newline: str) -> bytes:
    if text and not text.endswith("\n"):
        text += "\n"
    return text.replace("\n", newline).encode("utf-8")


def _read(path: Path) -> bytes | None:
    """None if there is no such file."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None
    if stat.S_ISDIR(mode):
        raise ValueError("it is a folder")
    if not stat.S_ISREG(mode):  # reading a pipe could wait for ever
        raise ValueError("it isn't an ordinary file")
    return path.read_bytes()


def _reason(error: Exception) -> str:
    return getattr(error, "strerror", None) or str(error)
