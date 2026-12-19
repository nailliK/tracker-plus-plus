# SPDX-License-Identifier: GPL-3.0-or-later
"""Recovery files. Each `Recovery` stands for one running editor."""

import asyncio
import errno
import os
import stat
import time

import pytest
from desk import until

from tracker_live import recovery
from tracker_live.recovery import Keeper, Recovery


@pytest.fixture
def editor(tmp_path):
    started = []

    def start():
        started.append(Recovery(tmp_path / "state" / "recovery"))
        return started[-1]

    yield start
    for r in started:
        r.close()


def files_in(tmp_path):
    return sorted(p.name for p in (tmp_path / "state" / "recovery").iterdir())


def test_the_text_of_an_editor_that_ended_is_found(tmp_path, editor):
    a, path = editor(), tmp_path / "set1.tidal"
    before = time.time()
    a.write(path, "one")
    a.write(path, "two 😀\x0c")
    a.close()
    claim = editor().find(path)
    assert (claim.path, claim.text) == (path, "two 😀\x0c") and before <= claim.time <= time.time()
    assert editor().find(tmp_path / "set2.tidal") is None
    assert editor().find(None) is None


def test_only_the_user_can_read_it(tmp_path, editor):
    editor().write(None, "one")
    folder = tmp_path / "state" / "recovery"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert [stat.S_IMODE(p.stat().st_mode) & 0o077 for p in folder.iterdir()] == [0, 0]


def test_the_text_of_a_running_editor_is_not_offered_nor_overwritten(tmp_path, editor):
    a, b, path = editor(), editor(), tmp_path / "set1.tidal"
    a.write(path, "a")
    b.write(path, "b")
    c = editor()
    assert a.find(path) is None and c.find(path) is None
    a.close()
    claim = c.find(path)
    assert claim.text == "a"
    assert editor().find(path) is None  # it is being offered already
    claim.release()
    assert editor().find(path).text == "a"


def test_the_newest_document_without_a_name(tmp_path, editor, monkeypatch):
    for n, text in enumerate(["first", "third", "second"]):
        monkeypatch.setattr(recovery.time, "time", lambda n=n: [100.0, 300.0, 200.0][n])
        a = editor()
        a.write(None, text)
        a.close()
    b = editor()
    for text in ("third", "second", "first"):
        claim = b.find(None)
        assert claim.text == text and claim.path is None
        claim.delete()
    assert b.find(None) is None and files_in(tmp_path) == []


def test_remove_leaves_nothing(tmp_path, editor):
    a = editor()
    a.write(tmp_path / "a", "one")
    a.write(tmp_path / "b", "one")  # it has another name now
    assert len(files_in(tmp_path)) == 2  # with the lock
    assert a.written == (tmp_path / "b", "one")
    a.remove()
    a.remove()
    assert files_in(tmp_path) == [] and a.written is None
    a.write(None, "again")
    assert len(files_in(tmp_path)) == 2


def test_other_names_of_the_same_file(tmp_path, editor):
    (tmp_path / "Set.tidal").write_text("x")
    (tmp_path / "link").symlink_to("Set.tidal")
    a = editor()
    a.write(tmp_path / "link", "one")
    a.close()
    claim = editor().find(tmp_path / "Set.tidal")
    assert claim.text == "one"


def test_a_damaged_file_is_passed_over(tmp_path, editor):
    for text in ("one", "two"):
        a = editor()
        a.write(None, text)
        a.close()
    first = next((tmp_path / "state" / "recovery").glob("*.json"))
    for junk in ("{", "[]", '{"text": 3, "time": "x", "path": null}'):
        first.write_text(junk)
        claim = editor().find(None)
        assert claim.text in ("one", "two")
        claim.release()


def test_a_failure_leaves_the_last_one(tmp_path, editor, monkeypatch):
    a = editor()
    a.write(None, "one")

    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    for name in ("write", "replace"):
        with monkeypatch.context() as m:
            m.setattr(os, name, full)
            with pytest.raises(OSError):
                a.write(None, "two")
    assert len(files_in(tmp_path)) == 2
    a.close()
    assert editor().find(None).text == "one"


def test_nothing_is_written_after_the_end(tmp_path, editor):
    a = editor()
    a.write(None, "last")
    a.close()
    a.write(None, "a thread that was late")
    a.remove()
    assert editor().find(None).text == "last"


class Text:
    def __init__(self):
        self.now = None

    def __call__(self):
        return None if self.now is None else (None, self.now)


async def test_the_keeper_writes_soon_and_not_too_often(tmp_path, editor):
    text, r = Text(), editor()
    times, write = [], r.write
    r.write = lambda *args: (times.append(time.monotonic()), write(*args))
    keeper = Keeper(r, text, pytest.fail)
    begin = time.monotonic()
    while time.monotonic() < begin + 2.5:
        text.now = str(time.monotonic())
        keeper.changed()
        await asyncio.sleep(0.01)
    await until(lambda: r.written == (None, text.now))
    assert times[0] - begin < 1
    assert all(b - a > 0.99 for a, b in zip(times, times[1:]))
    text.now = None
    keeper.changed()
    await until(lambda: files_in(tmp_path) == [])
    keeper.close(keep=True)


async def test_the_keeper_says_once_that_it_cannot_write_and_goes_on_trying(tmp_path, editor, monkeypatch):
    text, r, said = Text(), editor(), []
    monkeypatch.setattr(recovery, "RETRY", 0.01)
    (tmp_path / "state").write_text("not a folder")
    keeper = Keeper(r, text, said.append)
    text.now = "one"
    keeper.changed()
    await until(lambda: said)
    await asyncio.sleep(0.1)
    assert len(said) == 1
    (tmp_path / "state").unlink()
    await until(lambda: r.written == (None, "one"))
    keeper.close(keep=True)


@pytest.mark.parametrize("keep", [True, False])
async def test_the_end(tmp_path, editor, keep):
    text, r = Text(), editor()
    keeper = Keeper(r, text, pytest.fail)
    text.now = "one"
    keeper.changed()
    await until(lambda: r.written)
    text.now = "two"
    keeper.close(keep)
    keeper.close(not keep)  # only the first one counts
    claim = editor().find(None)
    assert (claim.text == "two") if keep else (claim is None and files_in(tmp_path) == [])


async def test_what_was_taken_over_is_deleted_when_the_text_is_safe_again(tmp_path, editor):
    a = editor()
    a.write(None, "lost")
    a.close()
    text, r = Text(), editor()
    keeper = Keeper(r, text, pytest.fail)
    keeper.take_over(r.find(None))
    assert len(files_in(tmp_path)) == 2
    text.now = "lost"
    keeper.changed()
    await until(lambda: r.written)
    await until(lambda: len(files_in(tmp_path)) == 2)
    keeper.close(keep=True)
    assert editor().find(None).text == "lost"
