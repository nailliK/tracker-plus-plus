# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and writing documents, with every way in which writing can fail. No screen."""

import errno
import os
import stat

import pytest

from tracker_live import files
from tracker_live.files import Conflict, NotOpened, NotSaved, load, save


def put(path, text, newline="\n", known=None):
    return save(path, text, newline, known)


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
    "data, text, newline",
    [
        (b"", "", "\n"),
        (b"a\nb\n", "a\nb\n", "\n"),
        (b"a\r\nb\r\n", "a\nb\n", "\r\n"),
        (b"a\r\nb", "a\nb", "\r\n"),
        (b"a\r\nb\r\nc\n", "a\nb\nc\n", "\r\n"),  # mixed: the most common one
        (b"a\nb\r\nc\n", "a\nb\nc\n", "\n"),
        (b"a\rb\x0cc\xc2\x85d\xe2\x80\xa8e\n", "a\rb\x0cc\x85d\u2028e\n", "\n"),
        ("d1 $ s \"é😀\"".encode(), 'd1 $ s "é😀"', "\n"),
    ],
)
def test_load(tmp_path, data, text, newline):
    path = tmp_path / "a.tidal"
    path.write_bytes(data)
    opened = load(path)
    assert (opened.text, opened.newline, opened.data) == (text, newline, data)
    save(path, text, newline, opened.data)
    assert path.read_text(newline="") == text.replace("\n", newline) + ("" if not text or text.endswith("\n") else newline)


def test_a_file_that_is_not_there(tmp_path):
    opened = load(tmp_path / "a.tidal")
    assert opened.text == "" and opened.data is None


def test_a_file_in_a_folder_that_is_not_there(tmp_path):
    """It is a mistake in the path, or the wrong folder to start in: not a new file, which couldn't be saved."""
    with pytest.raises(NotOpened, match="there is no folder .*/sets$"):
        load(tmp_path / "other" / ".." / "sets" / "a.tidal")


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
    with pytest.raises(NotSaved, match="No such file or directory"):
        put(tmp_path / "no" / "a.tidal", "a")
    assert not (tmp_path / "no").exists()


def test_places_that_are_no_files(tmp_path):
    for path in (tmp_path, tmp_path / ("x" * 300), tmp_path / "a\0b"):
        with pytest.raises(NotSaved):
            put(path, "a")


def test_a_read_only_file_is_replaced_and_stays_read_only(old):
    old.chmod(0o444)
    put(old, "new", known=b"old\n")
    assert old.read_bytes() == b"new\n" and only(old) and stat.S_IMODE(old.stat().st_mode) == 0o444


@pytest.mark.parametrize("call", ["open", "write", "flush", "replace"])
@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EIO])
def test_a_failure_on_the_way(old, monkeypatch, call, number):
    def fails(*args, **kw):
        raise OSError(number, os.strerror(number))

    if call == "flush":
        monkeypatch.setattr(files, "_flush", fails)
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


def test_a_read_only_folder(old):
    old.parent.chmod(0o555)
    try:
        with pytest.raises(NotSaved, match="Permission denied"):
            put(old, "new", known=b"old\n")
    finally:
        old.parent.chmod(0o755)
    assert old.read_bytes() == b"old\n" and only(old)


def test_a_hard_link_gets_a_file_of_its_own(old):
    other = old.parent / "other.tidal"
    os.link(old, other)
    put(old, "new", known=b"old\n")
    assert old.read_bytes() == b"new\n" and other.read_bytes() == b"old\n"


def test_the_temporary_file_of_a_running_editor_is_left_alone(old, monkeypatch):
    """Also in the moment before it gets its name."""
    for name in ("_flush", "replace"):
        holder = files if name == "_flush" else files.os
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
