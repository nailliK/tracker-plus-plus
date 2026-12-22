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
        end(r)


def end(r):
    """The editor ends: what is in the file stays."""
    r.close(r.written)


def files_in(tmp_path):
    folder = tmp_path / "state" / "recovery"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_the_text_of_an_editor_that_ended_is_found(tmp_path, editor):
    a, path = editor(), tmp_path / "set1.tidal"
    before = time.time()
    a.write(path, "one")
    a.write(path, "two 😀\x0c")
    end(a)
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
    end(a)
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
        end(a)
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
    end(a)
    claim = editor().find(tmp_path / "Set.tidal")
    assert claim.text == "one"


def test_a_damaged_file_is_passed_over(tmp_path, editor):
    for text in ("one", "two"):
        a = editor()
        a.write(None, text)
        end(a)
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
    end(a)
    assert editor().find(None).text == "one"


def test_nothing_is_written_after_the_end(tmp_path, editor):
    a = editor()
    a.write(None, "one")
    a.close((None, "last"))
    a.write(None, "a thread that was late")
    a.remove()
    a.close(None)
    assert editor().find(None).text == "last"


def test_closing_without_a_text_leaves_nothing(tmp_path, editor):
    a = editor()
    a.write(tmp_path / "a", "one")
    a.close(None)
    assert files_in(tmp_path) == []


class Text:
    def __init__(self):
        self.now = None

    def __call__(self):
        return None if self.now is None else (None, self.now)


def in_virtual_time(work):
    """Run it on an event loop whose clock jumps to the next thing to do."""
    loop, offset = asyncio.SelectorEventLoop(), 0.0
    real_select, real_time = loop._selector.select, loop.time

    def select(timeout):
        nonlocal offset
        offset += timeout or 0
        return real_select(0)

    loop._selector.select = select
    loop.time = lambda: real_time() + offset
    try:
        loop.run_until_complete(work(loop.time))
    finally:
        loop.close()


def keeping(tmp_path, editor, monkeypatch, work):
    """Run work(clock, text, r, keeper, times) in virtual time, with the times that r was written at."""

    async def at_once(function, *args):
        return function(*args)

    async def run(clock):
        text, r, times = Text(), editor(), []
        write = r.write
        r.write = lambda *args: (times.append(clock()), write(*args))
        said = []
        keeper = Keeper(r, text, said.append)
        await work(clock, text, r, keeper, times, said)
        keeper.close(None)

    monkeypatch.setattr(recovery.asyncio, "to_thread", at_once)
    in_virtual_time(run)


def test_the_keeper_writes_as_vim_writes_its_swap_file(tmp_path, editor, monkeypatch):
    async def work(clock, text, r, keeper, times, said):
        begin = clock()
        for n in range(250):  # a change every 0.01 s
            text.now = str(n)
            keeper.changed()
            await asyncio.sleep(0.01)
        assert len(times) == 1 and r.written == (None, "199")  # after `updatecount` changes
        await asyncio.sleep(recovery.UPDATETIME - 0.1)
        assert len(times) == 1
        await asyncio.sleep(0.2)
        assert r.written == (None, "249") and times[1] - begin == pytest.approx(2.5 + recovery.UPDATETIME, abs=0.05)
        text.now = None
        keeper.changed()
        await asyncio.sleep(0)
        assert files_in(tmp_path) == []  # at once

    keeping(tmp_path, editor, monkeypatch, work)


def test_the_keeper_says_once_that_it_cannot_write_and_tries_again_at_the_next_change(tmp_path, editor, monkeypatch):
    async def work(clock, text, r, keeper, times, said):
        (tmp_path / "state").write_text("not a folder")
        for word in ("one", "two"):
            text.now = word
            keeper.changed()
            await asyncio.sleep(recovery.UPDATETIME + 1)
        assert len(said) == 1 and len(times) == 2
        (tmp_path / "state").unlink()
        text.now = "three"
        keeper.changed()
        await asyncio.sleep(recovery.UPDATETIME + 1)
        assert r.written == (None, "three") and len(said) == 1

    keeping(tmp_path, editor, monkeypatch, work)


@pytest.mark.parametrize("unsaved", [True, False])
async def test_the_end(tmp_path, editor, unsaved):
    text, r = Text(), editor()
    keeper = Keeper(r, text, pytest.fail)
    text.now = "one"
    keeper.changed()
    text.now = "two" if unsaved else None
    keeper.keep()
    text.now = "three"
    keeper.keep()  # only the first one counts
    claim = editor().find(None)
    assert claim.text == "two" if unsaved else claim is None and files_in(tmp_path) == []
