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
from tracker_live.recovery import Keeper, Outdated, Recovery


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
    with pytest.raises(OSError):
        a.write(None, "a thread that was late")
    a.remove()
    assert editor().find(None).text == "last"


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


def test_the_keeper_writes_soon_and_not_too_often(tmp_path, editor, monkeypatch):
    async def at_once(function, *args, name=""):
        return function(*args)

    async def work(clock):
        text, r = Text(), editor()
        times, write = [], r.write
        r.write = lambda *args: (times.append(clock()), write(*args))
        keeper = Keeper(r, text, pytest.fail)
        begin = clock()
        for n in range(250):
            text.now = str(n)
            keeper.changed()
            await asyncio.sleep(0.01)
        await asyncio.sleep(1)
        assert r.written == (None, "249")
        assert times[0] - begin < 1 and len(times) >= 3
        assert all(b - a > 0.99 for a, b in zip(times, times[1:]))
        text.now = None
        keeper.changed()
        await asyncio.sleep(1)
        assert files_in(tmp_path) == []
        keeper.close()

    monkeypatch.setattr(recovery, "in_thread", at_once)
    in_virtual_time(work)


def test_what_a_kill_left_half_written_is_removed(tmp_path, editor):
    a = editor()
    a.write(None, "one")
    folder = tmp_path / "state" / "recovery"
    left, other = folder / "12x0123abcd-0123abcd.tmp", folder / "mine.tmp"
    for do in (lambda: editor().find(None), lambda: editor().write(None, "two")):
        left.write_text('{"path"')
        other.write_text("mine")
        do()
        assert not left.exists() and other.exists()


def test_an_older_text_that_comes_late_does_not_count(tmp_path, editor):
    a = editor()
    first, second, third = (a.next_order() for _ in range(3))
    a.write(None, "second", second)
    a.write(None, "first", first)
    a.saved(first)
    assert a.written == (None, "second")
    a.saved(third)
    a.write(None, "second", second)
    assert a.written is None and files_in(tmp_path) == []


def test_an_older_text_is_not_ensured(tmp_path, editor):
    a = editor()
    first, second, third, fourth = (a.next_order() for _ in range(4))
    a.write(None, "second", second)
    with pytest.raises(Outdated):
        a.ensure(None, "first", first)
    assert a.written == (None, "second")
    a.ensure(None, "second", first)  # it is there, and nothing newer
    a.ensure(None, "third", third)
    a.saved(third)
    for text, order in (("second", second), ("third", third)):
        with pytest.raises(Outdated):
            a.ensure(None, text, order)
    assert a.written is None and files_in(tmp_path) == []
    a.ensure(None, "fourth", fourth)
    assert a.written == (None, "fourth")


def test_a_text_that_is_there_already_counts_as_the_newest(tmp_path, editor):
    a = editor()
    first, second, third = (a.next_order() for _ in range(3))
    a.write(None, "A", first)
    a.ensure(None, "A", third)
    a.write(None, "B", second)
    assert a.written == (None, "A")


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
    keeper.close()


@pytest.mark.parametrize("unsaved", [True, False])
async def test_the_end(tmp_path, editor, unsaved):
    text, r = Text(), editor()
    keeper = Keeper(r, text, pytest.fail)
    text.now = "one"
    keeper.changed()
    await until(lambda: r.written)
    text.now = "two" if unsaved else None
    keeper.close()
    text.now = "three"
    keeper.close()  # only the first one counts
    claim = editor().find(None)
    assert claim.text == "two" if unsaved else claim is None and files_in(tmp_path) == []


def test_what_was_replaced_goes_along(tmp_path, editor):
    outside = tmp_path / "state" / "x-1x00000000.json"
    for n, replaces in enumerate(["", "0", "1"]):
        a = editor()
        names = [f.name for f in (tmp_path / "state" / "recovery").glob("*.json") if f"text {replaces}" in f.read_text()]
        a.write(None, f"text {n}", replaces=(*(names if replaces else ()), "../x-1x00000000.json"))
        a.close()
    outside.write_text('{"path": null, "time": 1, "text": "mine"}')
    b = editor()
    claim = b.find(None)
    assert claim.text == "text 2"
    claim.delete()
    assert files_in(tmp_path) == [] and outside.exists()
