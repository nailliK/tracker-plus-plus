# SPDX-License-Identifier: GPL-3.0-or-later
"""No file gets another document's text, and no text is lost, whatever comes together."""

import json
import subprocess
import sys
import time

import pytest
from desk import alone, until

from tracker_live import recovery
from tracker_live.recovery import Recovery

FOLDER = "state/recovery"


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
    r.close((path, text))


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


# ---- recovered text ----------------------------------------------------------------------------


async def test_recovered_text_is_this_editor_s_unsaved_text(tmp_path, two):
    a, _ = two
    lose(tmp_path, a, "an hour of work")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: d.area.text == "an hour of work")
        assert texts(tmp_path) == ["an hour of work"]
        d.app.leave_at_once(143)
        await ended(d)
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await until(lambda: d.area.text == "an hour of work")
        await d.press("ctrl+z")  # the file's text, so nothing is unsaved
        await until(lambda: texts(tmp_path) == [])


@pytest.mark.parametrize("how", ["save", "no"])
async def test_recovered_text_goes_with_a_save_or_a_no(tmp_path, two, how):
    a, _ = two
    lose(tmp_path, a, "an hour of work")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await closed(d)
        await d.press("x")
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


async def test_text_that_grew_out_of_a_recovered_one_takes_its_place(tmp_path, two):
    a, _ = two
    lose(tmp_path, a, "an hour")
    async with alone(tmp_path, a) as d:
        await answer(d, "Recover", "y")
        await closed(d)
        await d.press("x")
        d.app.leave_at_once(143)
        await ended(d)
    assert texts(tmp_path) == ["xan hour"]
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
        await until(lambda: d.message == "Saved a.tidal")
        await until(lambda: texts(tmp_path) == [])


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
files.save(path, NEW, "\\n", path.read_bytes())
r.close(None)
"""


def test_a_kill_at_any_moment_of_a_save_leaves_a_whole_text(tmp_path):
    """The old or the new one in the file, and the new one in recovery until the file has it."""
    path, seen, number, code = tmp_path / "a.tidal", set(), 0, -9
    while code == -9:
        number += 1
        for file in tmp_path.glob("*.tidal"):
            file.unlink()
        path.write_text(OLD)
        folder = tmp_path / f"recovery{number}"
        code = subprocess.run([sys.executable, "-c", SAVE, str(path), str(folder), str(number), NEW]).returncode
        assert code in (0, -9)
        seen.add(path.read_text())
        claim = Recovery(folder).find(path)
        assert path.read_text() in (OLD, NEW + "\n")
        if code == -9 and path.read_text() != NEW + "\n":
            assert claim.text == NEW
        if claim:
            claim.release()
    assert number > 10 and seen == {OLD, NEW + "\n"}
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
