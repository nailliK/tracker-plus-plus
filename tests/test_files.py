# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and writing documents, with every way in which writing can fail. No screen."""

import errno
import os
import stat
import subprocess
import sys

import pytest

from tracker_live import files
from tracker_live.files import Conflict, NotOpened, NotSaved, Style, load, save


def no_need():
    pytest.fail("a recovery file isn't needed")


def put(path, text, style=Style(), known=None, secure=no_need):
    return save(path, text, style, known, secure)


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "a.tidal"
    path.write_bytes(b"old\n")
    return path


def only(path):
    """Nothing is left over next to the file."""
    return [p.name for p in path.parent.iterdir()] == [path.name]


# ---- reading -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data, text, style, mixed",
    [
        (b"", "", Style(), False),
        (b"a\nb\n", "a\nb\n", Style(), False),
        (b"a\r\nb\r\n", "a\nb\n", Style("\r\n"), False),
        (b"\xef\xbb\xbfa\r\nb", "a\nb", Style("\r\n", bom=True), False),
        (b"a\r\nb\r\nc\n", "a\nb\nc\n", Style("\r\n"), True),
        (b"a\nb\r\nc\n", "a\nb\nc\n", Style("\n"), True),
        (b"a\rb\x0cc\xc2\x85d\xe2\x80\xa8e\n", "a\rb\x0cc\x85d\u2028e\n", Style(), False),
        ("d1 $ s \"é😀\"".encode(), 'd1 $ s "é😀"', Style(), False),
    ],
)
def test_load(tmp_path, data, text, style, mixed):
    path = tmp_path / "a.tidal"
    path.write_bytes(data)
    opened = load(path)
    assert (opened.text, opened.style, opened.mixed, opened.data) == (text, style, mixed, data)
    if not mixed:
        save(path, text, style, opened.data, no_need)
        assert path.read_bytes() == (data if not data or data.endswith(b"\n") else data + style.newline.encode())


def test_a_file_that_is_not_there(tmp_path):
    opened = load(tmp_path / "a.tidal")
    assert opened.text == "" and opened.data is None


def test_what_cannot_be_opened(tmp_path):
    latin, fifo, locked = tmp_path / "latin", tmp_path / "fifo", tmp_path / "locked"
    latin.write_bytes(b"\xe9")
    os.mkfifo(fifo)  # opening it would wait for ever
    locked.write_bytes(b"a")
    locked.chmod(0)
    for path, reason in ((latin, "UTF-8"), (fifo, "file"), (locked, "denied"), (tmp_path, "it is a folder"), (latin / "x", "irectory")):
        with pytest.raises(NotOpened, match=reason):
            load(path)
    assert latin.read_bytes() == b"\xe9"


# ---- writing -----------------------------------------------------------------------------------


def test_exactly_the_text_with_a_newline_at_the_end(tmp_path):
    path = tmp_path / "a.tidal"
    assert put(path, 'd1 $ s "é"') == path.read_bytes() == 'd1 $ s "é"\n'.encode()
    put(path, "a\n\n", known=path.read_bytes())
    assert path.read_bytes() == b"a\n\n"
    put(path, "", known=path.read_bytes())
    assert path.read_bytes() == b""
    assert only(path)


def test_a_new_file_gets_the_usual_permissions(tmp_path):
    before = os.umask(0o027)
    try:
        put(tmp_path / "a.tidal", "a")
    finally:
        os.umask(before)
    assert stat.S_IMODE((tmp_path / "a.tidal").stat().st_mode) == 0o640


def test_permissions_stay(old):
    old.chmod(0o751)
    put(old, "new", known=b"old\n")
    assert stat.S_IMODE(old.stat().st_mode) == 0o751


def test_a_symlink_is_followed(tmp_path, old):
    (tmp_path / "links").mkdir()
    link = tmp_path / "links" / "link.tidal"
    link.symlink_to("../a.tidal")
    put(link, "new", known=b"old\n")
    assert link.is_symlink() and old.read_bytes() == b"new\n"
    dangling = tmp_path / "links" / "new.tidal"
    dangling.symlink_to("../b.tidal")
    put(dangling, "b")
    assert dangling.is_symlink() and (tmp_path / "b.tidal").read_bytes() == b"b\n"


def test_something_else_in_the_file_is_not_overwritten(old):
    for known in (None, b"older\n"):
        with pytest.raises(Conflict) as caught:
            put(old, "new", known=known)
        assert caught.value.data == old.read_bytes() == b"old\n"
    put(old, "new", known=caught.value.data)
    old.unlink()
    put(old, "again", known=b"new\n")  # deleted meanwhile: nothing to lose
    assert old.read_bytes() == b"again\n"


def test_a_folder_that_is_not_there_is_not_made(tmp_path):
    with pytest.raises(NotSaved, match="there is no folder .*no"):
        put(tmp_path / "no" / "a.tidal", "a")
    assert not (tmp_path / "no").exists()


def test_places_that_are_no_files(tmp_path):
    for path in (tmp_path, tmp_path / ("x" * 300), tmp_path / "a\0b"):
        with pytest.raises(NotSaved):
            put(path, "a")


def test_a_read_only_file(old):
    old.chmod(0o444)
    with pytest.raises(NotSaved, match="Permission denied"):
        put(old, "new", known=b"old\n")
    assert old.read_bytes() == b"old\n" and only(old)


@pytest.mark.parametrize("call", ["open", "write", "flush", "replace"])
@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO])
def test_a_failure_on_the_way(old, monkeypatch, call, number):
    def fails(*args, **kw):
        raise OSError(number, os.strerror(number))

    if call == "flush":
        monkeypatch.setattr(files, "flush", fails)
    else:
        monkeypatch.setattr(files.os, call, fails)
    with pytest.raises(NotSaved, match=os.strerror(number)):
        put(old, "new", known=b"old\n")
    monkeypatch.undo()
    assert old.read_bytes() == b"old\n" and only(old)


def test_a_disk_that_fills_up_in_the_middle(old, monkeypatch):
    right = os.write
    monkeypatch.setattr(files.os, "write", lambda fd, data: right(fd, data[:2]) if len(data) > 2 else full())

    def full():
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(NotSaved, match="No space"):
        put(old, "something new", known=b"old\n")
    monkeypatch.undo()
    assert old.read_bytes() == b"old\n" and only(old)


@pytest.fixture
def closed_folder(old):
    old.parent.chmod(0o555)
    yield old
    old.parent.chmod(0o755)


def test_a_read_only_folder(closed_folder):
    """The file is written in place, but only when the text is safe somewhere else."""
    safe = []

    def secure():
        assert closed_folder.read_bytes() == b"old\n"
        safe.append(1)

    put(closed_folder, "new", known=b"old\n", secure=secure)
    assert closed_folder.read_bytes() == b"new\n" and safe == [1]
    with pytest.raises(NotSaved):
        put(closed_folder.parent / "b.tidal", "b")


def test_a_read_only_folder_without_a_recovery_file(closed_folder):
    def secure():
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(NotSaved, match="No space"):
        put(closed_folder, "new", known=b"old\n", secure=secure)
    assert closed_folder.read_bytes() == b"old\n"


def test_writing_in_place_that_fails_puts_the_old_text_back(closed_folder, monkeypatch):
    right, calls = os.write, []

    def full_once(fd, data):
        calls.append(1)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return right(fd, data[:1])

    monkeypatch.setattr(files.os, "write", full_once)
    with pytest.raises(NotSaved, match="No space"):
        put(closed_folder, "something new", known=b"old\n", secure=lambda: None)
    monkeypatch.undo()
    assert closed_folder.read_bytes() == b"old\n"


def test_a_file_system_that_counts_no_links(old, monkeypatch):
    class Stat:
        st_nlink = 0

        def __init__(self, real):
            self._real = real

        def __getattr__(self, name):
            return getattr(self._real, name)

    real = files.Path.stat
    monkeypatch.setattr(files.Path, "stat", lambda self, **kw: Stat(real(self, **kw)))
    put(old, "new", known=b"old\n")  # not in place
    assert old.read_bytes() == b"new\n"


def test_hard_links_stay_together(old):
    """Written in place, so only when the text is safe somewhere else."""
    other, safe = old.parent / "other.tidal", []
    os.link(old, other)

    def secure():
        assert old.read_bytes() == b"old\n"
        safe.append(1)

    put(old, "new", known=b"old\n", secure=secure)
    assert other.read_bytes() == old.read_bytes() == b"new\n" and safe == [1]
    assert os.path.samefile(old, other)

    def full():
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.raises(NotSaved, match="No space"):
        put(old, "newer", known=b"new\n", secure=full)
    assert other.read_bytes() == old.read_bytes() == b"new\n"


# ---- what a kill leaves ------------------------------------------------------------------------

KILLED = """
import os, signal, sys
from pathlib import Path
from tracker_live import files
files.flush = lambda fd: os.kill(os.getpid(), signal.SIGKILL)
files.save(Path(sys.argv[1]), "half", files.Style(), None, lambda: None)
"""


def killed_while_saving(path):
    """The temporary file that is left."""
    before = set(path.parent.iterdir())
    subprocess.run([sys.executable, "-c", KILLED, str(path)])
    (left,) = set(path.parent.iterdir()) - before
    return left


def test_the_next_save_removes_what_a_kill_left(tmp_path):
    path = tmp_path / "a.tidal"
    killed_while_saving(path)
    killed_while_saving(path)
    of_others = {killed_while_saving(tmp_path / name) for name in ("b.tidal", "A.tidal")}
    put(path, "new")
    assert set(tmp_path.iterdir()) == {path, *of_others}


def test_nothing_else_is_removed(tmp_path):
    path = tmp_path / "a.tidal"
    name = killed_while_saving(path).name
    key, number = name.removesuffix(".tmp").rsplit("-", 1)
    kept = [f"{key}-{number}.tmp.bak", f"{key}-{number}x.tmp", f"{key}-.tmp", f"x{name}", ".tracker-live-mine.tmp"]
    for other in kept:
        (tmp_path / other).write_text("mine")
    (tmp_path / f"{key}-{'0' * len(number)}.tmp").mkdir()
    (tmp_path / f"{key}-{'1' * len(number)}.tmp").symlink_to("a.tidal")
    os.mkfifo(tmp_path / f"{key}-{'2' * len(number)}.tmp")
    before = {p.name for p in tmp_path.iterdir()} - {name}
    put(path, "new")
    assert {p.name for p in tmp_path.iterdir()} == before | {"a.tidal"}


def test_the_temporary_file_of_a_running_editor_is_left_alone(old, monkeypatch):
    """Also in the moment before it gets its name."""
    for name in ("flush", "replace"):
        holder = files if name == "flush" else files.os
        right, done = getattr(holder, name), []

        def meanwhile(*args, holder=holder, name=name, right=right, done=done):
            if not done:
                done.append(1)
                put(old, "theirs", known=old.read_bytes())  # another editor
            return right(*args)

        with monkeypatch.context() as m:
            m.setattr(holder, name, meanwhile)
            put(old, "ours", known=old.read_bytes())
        assert old.read_bytes() == b"ours\n" and only(old)
