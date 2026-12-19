# SPDX-License-Identifier: GPL-3.0-or-later
"""No file gets another document's text, and no text is lost, whatever comes together.

First the cases that went wrong once, then a seeded walk through all that can be done to a document.
"""

import asyncio
import errno
import json
import os
import random
import subprocess
import sys
import threading
import time

import pytest
from desk import alone, until

from tracker_live import files, recovery
from tracker_live.recovery import Recovery
from tracker_live.ui.filing import Filing

FOLDER = "state/recovery"


class Disk:
    """The documents' disk: a save can be held up in the middle, or fail."""

    def __init__(self, monkeypatch):
        self.mode = "ok"  # slow: waits, with a part written; full: fails with a part written
        self.go = threading.Event()
        self.waits = 0
        self.waiting = 0  # now
        self._write = os.write
        monkeypatch.setattr(files.os, "write", self.write)

    def write(self, fd, data):
        of_document = threading.current_thread().name == "save" and bytes(data[:8]) != b'{"path":'
        if not of_document or self.mode == "ok" or len(data) < 2:
            return self._write(fd, data)
        count = self._write(fd, bytes(data[:1]))
        os.ftruncate(fd, os.lseek(fd, 0, os.SEEK_CUR))  # so that a file that is cut off can be told from the old one
        if self.mode == "slow":
            self.waits += 1
            self.waiting += 1
            self.go.wait(60)
            self.waiting -= 1
        if self.mode == "full":
            raise OSError(errno.ENOSPC, "No space left on device")
        return count

    def slow(self):
        self.go.clear()
        self.mode = "slow"

    def free(self, mode="ok"):
        self.mode = mode
        self.go.set()


@pytest.fixture
def disk(monkeypatch):
    d = Disk(monkeypatch)
    yield d
    d.free()


def texts(tmp_path):
    """Every text in a recovery file."""
    found = []
    for file in (tmp_path / FOLDER).glob("*.json"):
        try:
            found.append(json.loads(file.read_text())["text"])
        except FileNotFoundError:  # replaced at this moment
            pass
    return found


def lose(tmp_path, path, text):
    r = Recovery(tmp_path / FOLDER)
    r.write(path, text)
    r.close()


async def closed(d):
    await until(lambda: len(d.app.screen_stack) == 1)


async def ended(d):
    await until(lambda: not d.app.is_running)


async def answer(d, question, *keys):
    await d.asked(question)
    await d.press(*keys)


@pytest.fixture
def two(tmp_path):
    a, b = tmp_path / "a.tidal", tmp_path / "b.tidal"
    a.write_text("old a\n")
    b.write_text("text b\n")
    return a, b


# ---- a save that goes on after it was given up -------------------------------------------------


async def given_up(d, disk):
    """^X, Yes to saving, which hangs, then ^X again and Escape."""
    disk.slow()
    await d.press("ctrl+x")
    await answer(d, "Save changes?", "y")
    await until(lambda: disk.waits)
    await d.press("ctrl+x")
    await answer(d, "Save changes?", "escape")
    await closed(d)


async def test_an_old_save_does_not_take_over_the_next_document(tmp_path, disk, two):
    a, b = two
    async with alone(tmp_path, a) as d:
        await d.press("N")
        await given_up(d, disk)
        await d.press("ctrl+r")
        await until(lambda: "Still writing a.tidal" in d.app.status_text)
        await d.press("M")  # typing goes on, after a moment in which the prompt could have come
        await until(lambda: d.area.text == "NMold a\n")
        assert len(d.app.screen_stack) == 1
        disk.free()
        await answer(d, "Save changes first?", "d")
        await answer(d, "Open:", *"b.tidal", "enter")
        await until(lambda: d.area.text == "text b\n")
        await d.press("x", "ctrl+o")
        await d.says("Saved b.tidal")
        assert a.read_text() == "Nold a\n" and b.read_text() == "xtext b\n"
        assert "b.tidal" in d.app.header_text


async def test_save_as_waits_for_an_old_save(tmp_path, disk, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text="one") as d:
        disk.slow()
        await d.press("ctrl+x")
        await answer(d, "Save changes?", "y")
        await answer(d, "Save as:", *"a.tidal", "enter")
        await until(lambda: disk.waits)
        await d.press("ctrl+x")
        await answer(d, "Save changes?", "escape")
        await closed(d)
        await d.press("2", "ctrl+o")  # it has no name yet
        await until(lambda: "Still writing a.tidal" in d.app.status_text)
        await d.pilot.pause()
        assert disk.waits == 1 and len(d.app.screen_stack) == 1
        disk.free()
        await until(lambda: (tmp_path / "a.tidal").exists() and (tmp_path / "a.tidal").read_text() == "one2\n")
        await until(lambda: not d.app.filing.unsaved)
        assert d.app.path == tmp_path / "a.tidal"


async def test_a_save_that_fails_after_it_was_given_up_is_told(tmp_path, disk, two):
    a, _ = two
    async with alone(tmp_path, a) as d:
        await d.press("N")
        await given_up(d, disk)
        disk.free("full")
        await d.says("a.tidal was not saved: No space left on device")
        assert a.read_text() == "old a\n" and d.app.filing.unsaved


async def test_hush_and_leaving_do_not_wait_for_an_old_save(tmp_path, disk, two):
    a, _ = two
    async with alone(tmp_path, a) as d:
        await d.press("N")
        await given_up(d, disk)
        await d.press("ctrl+r", "ctrl+k")
        await until(lambda: "ot connected" in d.app.status_text)
        await d.press("ctrl+x")
        await answer(d, "Save changes?", "n")
        await ended(d)


async def test_what_is_typed_while_the_changes_are_saved_for_opening(tmp_path, disk, two):
    a, _ = two
    async with alone(tmp_path, a) as d:
        await d.press("N")
        disk.slow()
        await d.press("ctrl+r")
        await answer(d, "Save changes first?", "s")
        await until(lambda: disk.waits)
        await d.press("M")
        disk.free()
        await answer(d, "Save changes first?", "escape")  # about the M
        await closed(d)
        assert d.area.text == "NMold a\n"


# ---- recovered text ----------------------------------------------------------------------------


async def test_recovered_text_that_was_undone_is_offered_again(tmp_path, two):
    a, _ = two
    lose(tmp_path, a, "an hour of work")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: len(texts(tmp_path)) == 2)  # in the file of this editor, too
        await d.press("ctrl+z")
        await until(lambda: texts(tmp_path) == ["an hour of work"])
        await d.press("ctrl+x")
        await ended(d)
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: d.area.text == "an hour of work")
        await d.press("ctrl+z", "x", "ctrl+x")
        await answer(d, "Save changes?", "n")  # to the x
        await ended(d)
    assert texts(tmp_path) == ["an hour of work"]


@pytest.mark.parametrize("how", ["save", "no", "many edits"])
async def test_recovered_text_goes_with_a_save_or_a_no(tmp_path, two, how):
    a, _ = two
    lose(tmp_path, a, "an hour of work")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await closed(d)
        await d.press("x")
        if how == "many edits":  # more than undo goes back
            for _ in range(60):
                d.area.paste("y")
        if how == "no":
            await d.press("ctrl+x")
            await answer(d, "Save changes?", "n")
        else:
            await d.press("ctrl+o")
            await d.says("Saved a.tidal")
            assert texts(tmp_path) == []
            await d.press("ctrl+x")
        await ended(d)
    assert texts(tmp_path) == []


async def test_text_that_grew_out_of_a_recovered_one_takes_it_along(tmp_path, two):
    a, _ = two
    lose(tmp_path, a, "an hour")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await closed(d)
        await d.press("x")
        d.app.leave_at_once(143)
        await ended(d)
    assert sorted(texts(tmp_path)) == ["an hour", "xan hour"]
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: d.area.text == "xan hour")
        await d.press("ctrl+o")
        await d.says("Saved a.tidal")
        assert texts(tmp_path) == []


async def test_the_recovery_file_is_gone_when_the_save_is_told(tmp_path, two):
    """Else a kill right after it would leave an older text than the file's."""
    a, _ = two
    async with alone(tmp_path, a) as d:
        await d.press("N")
        await until(lambda: texts(tmp_path) == ["Nold a\n"])
        await d.press("ctrl+o")
        await until(lambda: d.app.status_text == "Saved a.tidal")
        assert texts(tmp_path) == []


@pytest.mark.parametrize("name", ["a", "n" * 60])
@pytest.mark.parametrize("days", [0, 3])
async def test_the_offer_says_when_the_file_is_newer(tmp_path, monkeypatch, name, days):
    a = tmp_path / f"{name}.tidal"
    a.write_text("x")
    with monkeypatch.context() as m:
        then = time.time() - days * 86400 - 1
        m.setattr(recovery.time, "time", lambda: then)
        lose(tmp_path, a, "an hour")
    async with alone(tmp_path, a) as d:
        await d.asked("(the file is newer)? Yes / No")
        assert d.bottom.startswith("Recover ") and f"text of {name[:7]}" in d.bottom


# ---- writing in place --------------------------------------------------------------------------


@pytest.fixture
def linked(tmp_path):
    a = tmp_path / "a.tidal"
    a.write_text("old a\n")
    os.link(a, tmp_path / "other")
    return a


async def cut_off(d, disk, tmp_path):
    """^O, which waits with one character written in place."""
    disk.slow()
    await d.press("N", "ctrl+o")
    await until(lambda: disk.waits)
    assert (tmp_path / "other").read_text().startswith("N") and "Nold a\n" in texts(tmp_path)


async def test_undoing_while_it_is_written_in_place(tmp_path, disk, linked, monkeypatch):
    monkeypatch.setattr(recovery, "INTERVAL", 0.05)
    monkeypatch.setattr(recovery, "DELAY", 0.01)
    async with alone(tmp_path, linked) as d:
        await cut_off(d, disk, tmp_path)
        await d.press("ctrl+z")
        await until(lambda: texts(tmp_path) == ["old a\n"])
        for _ in range(5):
            d.app.filing.changed()
            await d.pilot.pause(0.05)
            assert texts(tmp_path) == ["old a\n"]
        disk.free()
        await d.says("Saved a.tidal")
        await until(lambda: texts(tmp_path) == ["old a\n"])  # unsaved now
        assert linked.read_text() == "Nold a\n" and d.app.filing.unsaved


@pytest.mark.parametrize("ends", ["never", "well", "badly"])
async def test_no_while_it_is_written_in_place(tmp_path, disk, linked, ends):
    async with alone(tmp_path, linked) as d:
        await cut_off(d, disk, tmp_path)
        await d.press("ctrl+x")
        await answer(d, "Save changes?", "n")
        await ended(d)
        assert linked.read_text().startswith("N") and texts(tmp_path) == ["Nold a\n"]
        if ends == "well":
            disk.free()
            await until(lambda: texts(tmp_path) == [])
            assert linked.read_text() == (tmp_path / "other").read_text() == "Nold a\n"
        elif ends == "badly":
            disk.free("full")  # nor can the old text be put back
            await until(lambda: not [t for t in threading.enumerate() if t.name == "save"])
            assert texts(tmp_path) == ["Nold a\n"]
            assert Recovery(tmp_path / FOLDER).find(linked).text == "Nold a\n"  # nobody has it any more


STILL_WRITING = "Save changes? (Still writing; No keeps a copy if it fails) Yes / No / Cancel"


@pytest.mark.parametrize("links", [1, 2])
@pytest.mark.parametrize("ends", ["never", "well", "badly", "badly before the No", "well before the No"])
async def test_no_while_the_disk_hangs(tmp_path, disk, monkeypatch, links, ends):
    """The newest text stays, unless the save ends well after all."""
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    a = tmp_path / "a.tidal"
    a.write_text("old a\n")
    if links == 2:
        os.link(a, tmp_path / "other")
    lose(tmp_path, a, "lost")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        disk.slow()
        await d.press("N", "ctrl+o")
        await until(lambda: disk.waits)
        await d.press("M", "ctrl+x")
        await d.asked(STILL_WRITING)
        if "before" in ends:
            disk.free("full" if "badly" in ends else "ok")
            await until(lambda: not d.app.filing._writing)
        await d.press("n")
        await ended(d)
        if ends == "well before the No":
            assert texts(tmp_path) == [] and a.read_text() == "Nlost\n"
            return
        assert "NMlost" in texts(tmp_path)
        if ends == "never":
            return
        disk.free("ok" if ends == "well" else "full")
        await until(lambda: not [t for t in threading.enumerate() if t.name == "save"])
        if ends == "well":
            assert texts(tmp_path) == [] and a.read_text() == "Nlost\n"
            return
    disk.free()
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: d.area.text == "NMlost")
        await d.press("ctrl+o")
        await d.says("Saved a.tidal")
        assert texts(tmp_path) == []


NO_COPY = "Save changes? (Still writing; no copy can be kept) Yes / No / Cancel"


@pytest.fixture
def broken(tmp_path, monkeypatch):
    """broken(how): from now on no recovery file can be written. `broken.tried`: somebody has tried."""
    folder, right, go = tmp_path / FOLDER, files.flush, threading.Event()

    def hang(fd):
        broken.tried.set()
        go.wait(60)
        right(fd)

    def broken(how):
        if how == "hangs":
            monkeypatch.setattr(files, "flush", hang)
        else:
            folder.chmod(0o555)

    broken.tried = threading.Event()
    yield broken
    folder.chmod(0o700)
    go.set()


@pytest.fixture(params=[1, 2], ids=["rename", "in place"])
async def hung(request, tmp_path, disk, monkeypatch):
    """A save that hangs; its text is in the recovery file."""
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    a = tmp_path / "a.tidal"
    a.write_text("old a\n")
    if request.param == 2:
        os.link(a, tmp_path / "other")
    async with alone(tmp_path, a) as d:
        disk.slow()
        await d.press("N", "ctrl+o")
        await until(lambda: disk.waits)
        await until(lambda: texts(tmp_path) == ["Nold a\n"])
        d.file, d.left = a, "old a\n" if request.param == 1 else "N"
        yield d


@pytest.mark.parametrize("how", ["read-only", "hangs"])
async def test_no_copy_is_promised_that_cannot_be_kept(tmp_path, hung, broken, how):
    d = hung
    broken(how)
    await d.press("M", "ctrl+x")
    if how == "hangs":
        await until(broken.tried.is_set)
        await d.press("L")  # typing goes on
        assert d.area.text == "NMLold a\n"
    await d.asked(NO_COPY)
    await d.press("n")
    await ended(d)
    assert d.file.read_text() == d.left and texts(tmp_path) == ["Nold a\n"]


async def test_a_recovery_folder_that_was_never_writable(tmp_path, disk, two, broken, monkeypatch):
    a, _ = two
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    (tmp_path / FOLDER).mkdir(parents=True)
    broken("read-only")
    async with alone(tmp_path, a) as d:
        disk.slow()
        await d.press("N", "ctrl+o")
        await until(lambda: disk.waits)
        await d.press("M", "ctrl+x")
        await answer(d, NO_COPY, "escape")
        await closed(d)
        (tmp_path / FOLDER).chmod(0o700)
        await d.press("ctrl+x")
        await answer(d, STILL_WRITING, "n")  # now it can
        await ended(d)
    assert a.read_text() == "old a\n" and texts(tmp_path) == ["NMold a\n"]


@pytest.mark.parametrize("how", ["read-only", "hangs"])
async def test_a_promise_that_breaks_after_the_question(tmp_path, hung, broken, how):
    d = hung
    await d.press("M", "ctrl+x")
    await d.asked(STILL_WRITING)
    assert texts(tmp_path) == ["NMold a\n"]  # it is there already
    for file in (tmp_path / FOLDER).iterdir():
        file.unlink()
    broken(how)
    await d.press("n")
    await d.says("The copy can't be kept after all, so the editor is still open")
    await closed(d)
    assert d.app.is_running and d.area.text == "NMold a\n" and texts(tmp_path) == []
    await d.press("ctrl+x")
    await answer(d, NO_COPY, "n")
    await ended(d)
    assert d.file.read_text() == d.left and texts(tmp_path) == []


async def test_a_copy_that_was_deleted_is_written_again(tmp_path, hung):
    d = hung
    await d.press("M", "ctrl+x")
    await d.asked(STILL_WRITING)
    for file in (tmp_path / FOLDER).iterdir():
        file.unlink()
    await d.press("n")
    await ended(d)
    assert texts(tmp_path) == ["NMold a\n"]
    assert Recovery(tmp_path / FOLDER).find(d.file) is None  # the save still runs, and has it


async def test_a_copy_is_promised_although_a_newer_text_came_first(tmp_path, hung):
    d = hung
    r, path, ensure = d.app.filing.doc.recovery, d.app.filing.path, d.app.filing.doc.recovery.ensure
    typed = threading.Event()

    def late(*args):
        if not typed.is_set():
            asyncio.run_coroutine_threadsafe(d.press("L"), loop).result(10)
            r.write(path, "NMLold a\n", r.next_order())
            typed.set()
        ensure(*args)

    loop, r.ensure = asyncio.get_running_loop(), late
    await d.press("M", "ctrl+x")
    await answer(d, STILL_WRITING, "n")
    await ended(d)
    assert texts(tmp_path) == ["NMLold a\n"]


@pytest.mark.parametrize("how", ["read-only", "hangs"])
async def test_a_promise_holds_if_only_the_folder_breaks(tmp_path, hung, broken, how):
    d = hung
    await d.press("M", "ctrl+x")
    await d.asked(STILL_WRITING)
    broken(how)
    await d.press("n")
    await ended(d)
    assert d.file.read_text() == d.left and texts(tmp_path) == ["NMold a\n"]


async def test_leaving_when_the_recovery_files_disk_hangs_too(tmp_path, disk, two, monkeypatch):
    a, _ = two
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    async with alone(tmp_path, a) as d:
        disk.slow()
        await d.press("N", "ctrl+o")
        await until(lambda: disk.waits)
        await until(lambda: texts(tmp_path) == ["Nold a\n"])
        right, go = files.flush, threading.Event()
        monkeypatch.setattr(files, "flush", lambda fd: (go.wait(60), right(fd)))
        await d.press("M", "ctrl+x")
        await answer(d, "Still writing", "n")
        await ended(d)
        go.set()


async def test_a_file_that_stays_cut_off_keeps_its_recovery_file(tmp_path, disk, linked):
    async with alone(tmp_path, linked) as d:
        disk.mode = "full"
        await d.press("N", "ctrl+o")
        await d.says("a.tidal was not saved: No space left on device")
        await d.press("ctrl+z")
        assert d.app.filing.unsaved and "*" in d.app.header_text  # the file hasn't the old text any more
        await d.press("ctrl+x")
        await answer(d, "Save changes?", "n")
        await ended(d)
    assert len(texts(tmp_path)) == 1


def test_nothing_is_written_in_place_after_the_end(tmp_path, linked):
    r = Recovery(tmp_path / FOLDER)
    r.close()
    with pytest.raises(files.NotSaved):
        files.save(linked, "new", files.Style(), b"old a\n", lambda: r.hold(linked, "new", r.next_order()))
    assert linked.read_text() == "old a\n"


# ---- a kill at any moment ----------------------------------------------------------------------

OLD, NEW = "old! " * 9 + "\n", "new? " * 9

SAVE = """
import fcntl, os, signal, sys
from pathlib import Path
from tracker_live import files
from tracker_live.recovery import Recovery

NEW = sys.argv[4]
path, folder, left = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])

def counted(right):
    def call(*args, **kw):
        global left
        left -= 1
        if left == 0:
            os.kill(os.getpid(), signal.SIGKILL)
        return right(*args, **kw)
    return call

r = Recovery(folder)
r.write(path, NEW)
write = os.write
os.write = lambda fd, data: write(fd, data[:2])  # more moments
for module, names in ((os, "open write ftruncate fchmod fchown fsync replace unlink close"), (fcntl, "fcntl flock")):
    for name in names.split():
        setattr(module, name, counted(getattr(module, name)))
order = r.next_order()
files.save(path, NEW, files.Style(), path.read_bytes(), lambda: r.hold(path, NEW, order))
r.saved(order)
"""


@pytest.mark.parametrize("links", [1, 2])
def test_a_kill_at_any_moment_of_a_save_leaves_a_whole_text(tmp_path, links):
    """The old or the new one in the file itself, or, if it is written in place, the new one in recovery."""
    path, seen, number, code = tmp_path / "a.tidal", set(), 0, -9
    while code == -9:
        number += 1
        for file in tmp_path.glob("*.tidal"):
            file.unlink()
        path.write_text(OLD)
        if links == 2:
            os.link(path, tmp_path / "other.tidal")
        folder = tmp_path / f"recovery{number}"
        code = subprocess.run([sys.executable, "-c", SAVE, str(path), str(folder), str(number), NEW]).returncode
        assert code in (0, -9)
        seen.add(path.read_text())
        claim = Recovery(folder).find(path)
        assert path.read_text() in (OLD, NEW + "\n") or (links == 2 and claim.text == NEW)
        if code == -9 and path.read_text() != NEW + "\n":
            assert claim.text == NEW
        if claim:
            claim.release()
    assert number > 10 and {OLD, NEW + "\n"} <= seen and (len(seen) > 2) == (links == 2)
    assert not list(folder.iterdir())


# ---- names -------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["ctrl+o", "ctrl+r"])
async def test_a_name_of_spaces_is_no_name(tmp_path, monkeypatch, key):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path) as d:
        await d.press(key)
        await answer(d, "Save as:" if key == "ctrl+o" else "Open:", "space", "space", "enter")
        await closed(d)
        await until(lambda: not d.app.filing._turn.locked())
        assert d.app.path is None and not [p for p in tmp_path.iterdir() if not p.name.strip()]


# ---- a walk ------------------------------------------------------------------------------------


class Walk:
    """Does things at random, and knows which texts must still be somewhere.

    Every document has a letter of its own, which all its texts are made of.
    """

    def __init__(self, tmp_path, disk, seed):
        self.folder, self.disk, self.random = tmp_path, disk, random.Random(seed)
        self.letter = {f"{letter}.tidal": letter for letter in "abc"}
        for name, letter in self.letter.items():
            (tmp_path / name).write_text(letter * 3 + "\n")
        os.link(tmp_path / "c.tidal", tmp_path / "link")  # written in place
        self.lost = {}  # each text that an editor left, and the texts that it had grown out of
        self.may_go = set()  # of those, what was refused, or recovered and then saved or refused
        self.refused = set()
        self.whole = {letter * 3 for letter in "abc"}  # every text that the editor had
        self.offered = None
        self.no_copy = False  # the last answer was No, with the question saying that the text goes
        self.steps = []
        self.start = "a.tidal"
        self.names = 0

    def name(self, d):
        return d.app.path.name

    def decide(self, text):
        self.may_go.add(text)
        for older in self.lost.get(text, ()):
            if older not in self.may_go:
                self.decide(older)

    def decide_on_recovered(self, d):
        for text in self.standing(d):
            self.decide(text)

    def standing(self, d):
        return [r.claim.text for r in d.app.filing.doc.recovered if r.edit.stands]

    async def life(self, count):
        """One editor, from the start to the end."""
        async with alone(self.folder, self.folder / self.start) as d:
            for _ in range(count):
                await self.questions(d)
                if d.app.is_running:
                    does = [self.type] * 3 + [self.save] * 2 + [self.disk_changes] * 2 + [self.undo, self.redo]
                    if self.disk.waiting and self.random.random() < 0.4:
                        does = [self.leave_without_recovery]
                    elif d.app.filing._writing:  # the disk is slow: the time for trouble
                        does = [self.type, self.undo, self.save, self.disk_changes] + [self.open, self.leave] * 2
                    else:
                        does += [self.give_up_a_save] * 2
                    if does != [self.leave_without_recovery]:
                        does += [self.open, self.leave]
                    step = self.random.choice(does)
                    self.steps.append(f"{step.__name__} {self.name(d)}")
                    await step(d)
                await self.check(d)
                if not d.app.is_running:
                    break
            else:
                await self.signal(d)
            text, name = d.area.text, self.name(d)
            hangs = self.disk.waiting > 0 and not self.no_copy
            self.no_copy = False
            if hangs:
                assert self.is_kept(text), (text, self.steps)  # also if it was refused
            fails = hangs and self.random.random() < 0.5
            self.disk.free("full" if fails else "ok")
        await until(lambda: not [t for t in threading.enumerate() if t.name in ("save", "background")])
        if fails:
            assert text in texts(self.folder), (text, self.steps)
            self.lost.setdefault(text, set())
            self.may_go.discard(text)
            self.start = name
        self.disk.free()

    async def type(self, d):
        await d.press(*self.letter[self.name(d)] * self.random.randint(1, 3))

    async def undo(self, d):
        await d.press(*["ctrl+z"] * self.random.randint(1, 4))

    async def redo(self, d):
        await d.press("ctrl+y")

    async def save(self, d):
        if self.random.random() < 0.3:
            self.names += 1
            d.app.filing.doc.offered_name = f"new{self.names}.tidal"
        self.decide_on_recovered(d)
        await d.press("ctrl+o")

    async def open(self, d):
        await d.press("ctrl+r")

    async def leave(self, d):
        await d.press("ctrl+x")

    async def give_up_a_save(self, d):
        """It goes on, and the next questions are asked meanwhile."""
        await self.type(d)
        self.disk.slow()
        before = self.disk.waits
        await d.press("ctrl+x")
        await until(lambda: d.bottom.startswith("Save changes?") or not d.app.is_running)
        if not d.app.is_running:  # it was the text of the file again
            return
        self.decide_on_recovered(d)
        await answer(d, "Save changes?", "y")
        await until(lambda: self.disk.waits > before or d.bottom.startswith("Save as:"))
        await d.press("ctrl+x")
        await until(lambda: d.app.filing._question or not d.app.filing._leaving)
        if self.disk.waits > before:
            await answer(d, "Save changes?", "escape")
            await closed(d)
            await d.press("ctrl+r")
            if self.random.random() < 0.5:
                await d.pilot.pause(0.05)
                self.disk.free(self.random.choice(["ok", "full"]))

    async def leave_without_recovery(self, d):
        """The last change can't be written to the recovery file."""
        folder = self.folder / FOLDER
        folder.chmod(0o555)
        try:
            await self.type(d)
            await d.press("ctrl+x")
            await until(lambda: d.app.filing._question or not d.app.filing._leaving)
            if d.app.filing._question:
                screen = d.app.screen
                await until(lambda: d.bottom)
                await d.pilot.pause()
                await self.answer(d, d.bottom, self.name(d), d.area.text, "nnnyc")
                await until(lambda: not d.app.is_running or d.app.screen is not screen)
                await until(lambda: not d.app.is_running or d.app.filing._question or not d.app.filing._leaving
                            or d.app.filing._leaving_waits)
        finally:
            folder.chmod(0o700)

    async def disk_changes(self, d):
        self.disk.free(self.random.choice(["ok", "ok", "full"]))
        if self.random.random() < 0.3:
            self.disk.slow()

    async def signal(self, d):
        self.steps.append("signal")
        text, unsaved, name, standing = d.area.text, d.app.filing.unsaved, self.name(d), self.standing(d)
        d.app.leave_at_once(143)
        await ended(d)
        self.start = name
        if unsaved:
            assert self.is_kept(text), (text, self.steps)  # or the save has just ended
            self.lost[text] = {*self.lost.get(text, ()), *standing}
            self.may_go.discard(text)

    async def questions(self, d):
        """Answer what is asked, until nothing is."""
        filing = d.app.filing
        for _ in range(15):
            # Nothing happens by itself now, but for a save
            await until(
                lambda: not d.app.is_running or filing._question or filing._writing
                or not (filing._turn.locked() or filing._leaving)
            )
            await d.pilot.pause()
            await self.files_are_right(d)
            if not d.app.is_running or len(d.app.screen_stack) == 1:
                return
            screen = d.app.screen
            await until(lambda: d.bottom)
            await d.pilot.pause()
            await self.answer(d, d.bottom, self.name(d), d.area.text)
            await until(lambda: not d.app.is_running or d.app.screen is not screen)
        raise AssertionError(("too many questions", self.steps))

    async def answer(self, d, asked, name, text, on_leaving="ync"):
        if asked.startswith("Save as:"):
            new = asked.removeprefix("Save as:").strip()
            key = self.random.choice(["enter"] * 4 + ["escape"])
            self.letter.setdefault(new, self.letter[name])
            keys = [key]
        elif asked.startswith("Open:"):
            others = [n for n, letter in self.letter.items() if letter != self.letter[name]]
            new = self.random.choice([*others, *others, *others, *self.letter])
            key = new
            keys = ["ctrl+u", *new, "enter"]
        else:
            choices = "sddc" if "first?" in asked else "yyne" if "Recover" in asked else on_leaving
            key = self.random.choice(choices)
            keys = ["escape" if key == "e" else key]
            if "Recover" in asked:
                if key == "n":
                    self.decide(self.offered)
            elif key != "c":
                self.decide_on_recovered(d)
                self.no_copy = key == "n" and "no copy" in asked
                if key in "dn" and "Save changes" in asked:
                    self.refused.add(text)
        self.steps.append(f"{asked} {key}")
        await d.press(*keys)

    async def files_are_right(self, d):
        self.whole.add(d.area.text.removesuffix("\n"))
        for file in self.folder.iterdir():
            if file.name in self.letter:
                text = file.read_text()
                assert set(text) <= {self.letter[file.name], "\n"}, (file.name, text, self.steps)
                await until(lambda file=file: self.is_whole(file))
                self.may_go.update(t for t in self.lost if t.removesuffix("\n") == text.removesuffix("\n"))
        if d.app.is_running:
            assert set(d.area.text) <= {self.letter[self.name(d)], "\n"}, (d.area.text, self.steps)

    def is_whole(self, file):
        """Or its text is in a recovery file."""
        if file.read_text().removesuffix("\n") in self.whole | {""}:
            return True
        return any(set(text) & {self.letter[file.name]} for text in texts(self.folder))

    def is_kept(self, text):
        kept = texts(self.folder) + [f.read_text() for f in self.folder.iterdir() if f.name in self.letter]
        return any(text.removesuffix("\n") == t.removesuffix("\n") for t in kept)

    async def check(self, d):
        await self.files_are_right(d)
        text = d.area.text
        if text and (d.app.is_running or text not in self.refused):
            end = time.monotonic() + 5
            while not self.is_kept(text) and d.area.text == text:
                assert time.monotonic() < end, (text, self.steps)
                await asyncio.sleep(0.005)
        for lost in self.lost:
            assert lost in self.may_go or self.is_kept(lost), (lost, self.steps)


@pytest.mark.parametrize("seed", range(12))
async def test_a_walk(tmp_path, disk, monkeypatch, seed):
    monkeypatch.setattr(recovery, "DELAY", 0.01)
    monkeypatch.setattr(recovery, "INTERVAL", 0.02)
    monkeypatch.setattr(recovery, "RETRY", 0.02)
    monkeypatch.setattr("tracker_live.ui.filing.PATIENCE", 0.1)
    walk, offer_text = Walk(tmp_path, disk, seed), Filing._offer_text

    def offered(self, claim, *args):
        walk.offered = claim.text
        return offer_text(self, claim, *args)

    monkeypatch.setattr(Filing, "_offer_text", offered)
    for _ in range(4):
        await walk.life(12)
