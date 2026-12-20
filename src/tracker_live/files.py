# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and writing documents. Whatever happens, the old or the new text is whole on the disk.

Everything here blocks: call it in a thread.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import re
import secrets
import stat
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from tracker_live.background import at_most

BOM = "\ufeff"


class NotOpened(Exception):
    """The message says why."""


class NotSaved(Exception):
    """The message says why. The file is as it was, unless `torn`: then it was cut off and nothing helped."""

    def __init__(self, reason: str, torn: bool = False) -> None:
        super().__init__(reason)
        self.torn = torn


class Conflict(Exception):
    """The file has something in it that the editor doesn't know of."""

    def __init__(self, data: bytes) -> None:
        super().__init__("there is something else in the file")
        self.data = data


@dataclass(frozen=True)
class Style:
    """What the file has and the text doesn't show."""

    newline: str = "\n"
    bom: bool = False

    @property
    def newline_name(self) -> str:
        return "CRLF" if self.newline == "\r\n" else "LF"


@dataclass(frozen=True)
class Opened:
    text: str  # lines end with \n; every other character is as it was
    style: Style
    data: bytes | None  # None: there is no such file yet
    mixed: bool  # some lines end in the other way than `style` says


def load(path: Path) -> Opened:
    try:
        data = _read(path)
    except (OSError, ValueError) as e:
        raise NotOpened(_reason(e)) from e
    if data is None:
        return Opened("", Style(), None, False)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise NotOpened("it isn't UTF-8 text") from e
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    style = Style("\r\n" if crlf > lf else "\n", text.startswith(BOM))
    return Opened(text.removeprefix(BOM).replace("\r\n", "\n"), style, data, bool(crlf and lf))


def save(path: Path, text: str, style: Style, known: bytes | None, secure: Callable[[], object]) -> bytes:
    """Write the text, with a newline at its end, and return what is in the file now.

    `known` is what the file had when it was last read or written; anything else in it raises `Conflict`.
    `secure` must put the text somewhere else on the disk. It is called if the file must be written in place.
    """
    try:
        return _save(Path(os.path.realpath(path)), _encoded(text, style), known, secure)
    except UnicodeEncodeError as e:
        raise NotSaved("it has characters that can't be written as UTF-8") from e
    except (OSError, ValueError) as e:
        raise NotSaved(_reason(e)) from e


def is_saved_as(text: str, style: Style, data: bytes | None) -> bool:
    """Whether a file with `data` has this text as `save` would write it."""
    with suppress(UnicodeEncodeError):
        return _encoded(text, style) == data
    return False


_ended = False
_unfinished: set[Path] = set()  # temporary files that are there now
_jobs = 0  # saves that go on now
_state = threading.Condition()


@contextmanager
def job() -> Iterator[None]:
    """A save, with all that belongs to it: `finish` waits for its end."""
    global _jobs
    with _state:
        _jobs += 1
    try:
        yield
    finally:
        with _state:
            _jobs -= 1
            _state.notify_all()


def finish(patience: float) -> None:
    """The program ends: wait a moment for what is being written, then leave no temporary file behind."""
    global _ended
    with _state:
        _state.wait_for(lambda: not _unfinished and not _jobs, patience)
        _ended = True

    def clear() -> None:
        for file in list(_unfinished):
            with suppress(OSError):
                file.unlink()

    at_most(patience, clear)


def same(a: Path | None, b: Path | None) -> bool:
    """Whether both name one file, which need not exist."""
    if a is None or b is None:
        return False
    with suppress(OSError, ValueError):
        return os.path.samefile(a, b)
    return os.path.realpath(a) == os.path.realpath(b)


def flush(fd: int) -> None:
    """Returns when it is on the disk itself."""
    if hasattr(fcntl, "F_FULLFSYNC"):
        with suppress(OSError):  # not every file system can
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
            return
    os.fsync(fd)


def replace_file(target: Path, temporary: Path, data: bytes, like: os.stat_result | None = None, mode: int = 0o666) -> None:
    """Write `temporary` and give it the name of `target`. If that fails, nothing has changed.

    It gets the permissions of `like`, or `mode` as the user's umask leaves it. `temporary` is locked
    until it has its new name: without a lock it is something that a kill has left.
    """
    with _state:
        if _ended:
            raise OSError(errno.ECANCELED, "the editor has ended")
        _unfinished.add(temporary)
    try:
        _replace_file(target, temporary, data, like, mode)
    finally:
        with _state:
            _unfinished.discard(temporary)
            _state.notify_all()


def _replace_file(target: Path, temporary: Path, data: bytes, like: os.stat_result | None, mode: int) -> None:
    fd = _create_locked(temporary, 0o600 if like else mode)
    try:
        if _ended:  # meanwhile
            raise OSError(errno.ECANCELED, "the editor has ended")
        _fill(fd, data)
        if like:
            with suppress(OSError):  # only some users and file systems can
                os.fchown(fd, like.st_uid, like.st_gid)
            with suppress(OSError):
                os.fchmod(fd, stat.S_IMODE(like.st_mode))
        flush(fd)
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


def _create_locked(file: Path, mode: int) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_EXLOCK"):  # both at once
        try:
            return os.open(file, flags | os.O_EXLOCK, mode)
        except OSError as e:
            if e.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
                raise
            with suppress(FileNotFoundError):  # some systems make it before they notice
                os.unlink(file)
    fd = os.open(file, flags, mode)
    with suppress(OSError):  # a file system without locks: there nothing is ever taken for a leftover
        fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _encoded(text: str, style: Style) -> bytes:
    if text and not text.endswith("\n"):
        text += "\n"
    return ((BOM if style.bom else "") + text.replace("\n", style.newline)).encode("utf-8")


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


def _save(target: Path, data: bytes, known: bytes | None, secure: Callable[[], object]) -> bytes:
    if target.is_file() and not os.access(target, os.W_OK):  # replacing it would work nevertheless
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
    if not target.parent.is_dir():
        raise ValueError(f"there is no folder {target.parent}")
    current = _read(target)
    if current is not None and current != known:
        raise Conflict(current)
    _remove_leftovers(target)
    if current is None:
        replace_file(target, _temporary(target), data)
        return data
    now, temporary = target.stat(), _temporary(target)
    if now.st_nlink <= 1:  # some file systems say 0
        try:
            replace_file(target, temporary, data, like=now)
            return data
        except PermissionError as e:
            if e.filename != str(temporary) or e.filename2:  # it could be made, and something else went wrong
                raise
    # The folder allows no other file, or the file has several names, which would part.
    secure()
    _write_in_place(target, data, current)
    return data


def _temporary(target: Path) -> Path:
    return target.parent / f"{_prefix(target)}{secrets.token_hex(6)}.tmp"


def _prefix(target: Path) -> str:
    """Of the temporary files of this document, and no other in the folder."""
    return f".tracker-live-{hashlib.sha256(os.fsencode(target.name)).hexdigest()[:16]}-"


def _remove_leftovers(target: Path) -> None:
    """Temporary files of this document that a kill has left. Those of a running editor are locked."""
    remove_leftovers(target.parent, re.escape(_prefix(target)) + r"[0-9a-f]{12}\.tmp")


def remove_leftovers(folder: Path, pattern: str) -> None:
    """Remove the files whose whole name matches and that nobody has locked."""
    with suppress(OSError):
        for name in os.listdir(folder):
            if re.fullmatch(pattern, name):
                with suppress(OSError):
                    _remove_if_unlocked(folder / name)


def _remove_if_unlocked(file: Path) -> None:
    if not stat.S_ISREG(file.lstat().st_mode):
        return
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if an editor has it
        if os.path.samestat(os.fstat(fd), file.lstat()):
            file.unlink()
    finally:
        os.close(fd)


def _write_in_place(target: Path, data: bytes, old: bytes) -> None:
    fd = os.open(target, os.O_WRONLY)
    try:
        try:
            _fill(fd, data)
            flush(fd)
        except OSError as e:
            try:
                _fill(fd, old)
                flush(fd)
            except OSError:
                raise NotSaved(_reason(e), torn=True) from e
            raise
    finally:
        os.close(fd)


def _fill(fd: int, data: bytes) -> None:
    """Make this the whole content of the file."""
    os.lseek(fd, 0, os.SEEK_SET)
    rest = memoryview(data)
    while rest:
        rest = rest[os.write(fd, rest) :]
    os.ftruncate(fd, len(data))


def _reason(error: Exception) -> str:
    return getattr(error, "strerror", None) or str(error)
