# SPDX-License-Identifier: GPL-3.0-or-later
"""Saving, opening, recovering and leaving, as a person does them at the keyboard."""

import errno
import os
import threading
from datetime import datetime, timedelta

import pytest
from desk import alone, until
from textual import events

from tracker_live import files, recovery
from tracker_live.recovery import Recovery

GOOD = 'd1 $ s "bd_01*8"'


async def ended(d):
    await until(lambda: not d.app.is_running)


async def closed(d):
    """No question is open any more."""
    await until(lambda: len(d.app.screen_stack) == 1)


@pytest.fixture
def lost(tmp_path):
    """lost(path, text): what an editor leaves that was killed."""

    def leave(path, text, when=None):
        r = Recovery(tmp_path / "state" / "recovery")
        with pytest.MonkeyPatch.context() as m:
            if when:
                m.setattr(recovery.time, "time", when.timestamp)
            r.write(path, text)
        r.close()

    return leave


# ---- saving ------------------------------------------------------------------------------------


async def test_a_new_document_asks_for_a_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text=GOOD) as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        assert d.bottom == "Save as:"
        await d.press(*"set2.tidal", "left", "left", "left", "left", "left", "left", "backspace", "1", "enter")
        await d.says("Saved set1.tidal")
        assert (tmp_path / "set1.tidal").read_text() == GOOD + "\n"
        assert d.app.path == tmp_path / "set1.tidal" and d.area.text == GOOD
        assert " set1.tidal  " in d.app.header_text
        await d.press("x", "ctrl+o")
        await until(lambda: (tmp_path / "set1.tidal").read_text() == GOOD + "x\n")
        await until(lambda: "*" not in d.app.header_text)
        assert len(d.app.screen_stack) == 1


@pytest.mark.parametrize("key", ["escape", "ctrl+c", "ctrl+x", "ctrl+q", "enter"])
async def test_a_prompt_is_cancelled(tmp_path, key):
    async with alone(tmp_path, text="abc") as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        if key != "enter":  # on an empty line
            await d.press("x")
        await d.press(key)
        await closed(d)
        await d.press("d")
        assert d.area.text == "abcd" and d.app.path is None and d.app.is_running
        assert "untitled.tidal *" in d.app.header_text


async def test_names_count_from_the_folder_of_the_open_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for folder in ("home", "sets"):
        (tmp_path / folder).mkdir()
    path = tmp_path / "sets" / "a.tidal"
    path.write_text("a")
    async with alone(tmp_path, path, text="b") as d:
        for typed, folder in (("b.tidal", "sets"), ("~/c.tidal", "home"), ("../d.tidal", ".")):
            path.chmod(0o444)
            d.app.filing.doc.path = path
            await d.press("ctrl+o")
            await until(lambda: "a.tidal was not saved: Permission denied" in d.app.status_text)
            await d.press("ctrl+o")
            await d.asked("Save as: a.tidal")
            await d.press("ctrl+u", *typed, "enter")
            name = typed.rpartition("/")[2]
            await d.says(f"Saved {name}")
            assert (tmp_path / folder / name).read_text() == "b\n"
            d.app._show("")


async def test_a_missing_folder_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text="abc") as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        await d.press(*"no/a.tidal", "enter")
        await until(lambda: "there is no folder" in d.app.status_text)
        assert not (tmp_path / "no").exists() and d.app.path is None and d.area.text == "abc"
        await d.press("ctrl+o")
        await d.asked("Save as: no/a.tidal")


async def test_another_file_is_overwritten_only_after_a_question(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    other = tmp_path / "other.tidal"
    other.write_text("precious")
    async with alone(tmp_path, text="abc") as d:
        for answer in ("n", "c", "escape", "ctrl+x"):
            await d.press("ctrl+o")
            await d.asked("Save as:")
            await d.press("ctrl+u", *"other.tidal", "enter")
            await d.asked("other.tidal exists. Overwrite it? Yes / No / Cancel")
            await d.press("enter", "space")
            assert "Overwrite" in d.bottom
            await d.press(answer)
            await closed(d)
            assert other.read_text() == "precious" and d.app.path is None
        await d.press("ctrl+o")
        await d.asked("Save as:")
        await d.press("enter")
        await d.asked("other.tidal exists")
        await d.press("Y")
        await d.says("Saved other.tidal")
        assert other.read_text() == "abc\n"


async def test_a_file_that_changed_on_disk(tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text("one")
    async with alone(tmp_path, path, text="mine") as d:
        path.write_text("theirs")
        await d.press("ctrl+o")
        await d.asked("a.tidal has changed on disk. Overwrite it? Yes / No / Cancel")
        await d.press("n")
        await closed(d)
        assert path.read_text() == "theirs" and "*" in d.app.header_text
        await d.press("ctrl+o")
        await d.asked("Save as: a.tidal")
        await d.press("enter")
        await d.asked("a.tidal has changed on disk")
        await d.press("y")
        await d.says("Saved a.tidal")
        assert path.read_text() == "mine\n"
        os.utime(path, (1, 1))  # touched, but the same
        await d.press("x", "ctrl+o")
        await until(lambda: path.read_text() == "minex\n")


async def test_line_ends_and_the_byte_order_mark_stay(tmp_path):
    path = tmp_path / "a.tidal"
    path.write_bytes(b"\xef\xbb\xbfone\r\ntwo\x0c\r\n")
    async with alone(tmp_path, path) as d:
        assert "*" not in d.app.header_text and d.app.status_text == ""
        assert d.area.document.line_count == 3 and "two" in d.row(1)
        await d.press("x", "enter", "ctrl+o")
        await d.says("Saved a.tidal")
        assert path.read_bytes() == b"\xef\xbb\xbfx\r\none\r\ntwo\x0c\r\n"


async def test_mixed_line_ends_are_mentioned(tmp_path):
    path = tmp_path / "a.tidal"
    path.write_bytes(b"one\r\ntwo\r\nthree\n")
    async with alone(tmp_path, path) as d:
        assert d.app.status_text == "a.tidal has mixed line endings; saving makes them all CRLF"
        await d.press("ctrl+o")
        await d.says("Saved a.tidal")
        assert path.read_bytes() == b"one\r\ntwo\r\nthree\r\n"


async def test_characters_that_are_no_line_breaks_to_the_engine_stay(tmp_path):
    text = 'd1 $ s "a"\x0c\x0b\x1b[31m\u2028\x85 # n 1\rx'
    path = tmp_path / "a.tidal"
    path.write_bytes(text.encode())
    async with alone(tmp_path, path) as d:
        assert d.area.text == text and d.area.document.line_count == 1
        assert "*" not in d.app.header_text
        assert "\x1b" not in d.row(0) and "# n 1" in d.row(0)
        await d.press("enter", "ctrl+z", "a", "ctrl+z")
        assert d.area.text == text


async def test_a_full_disk(tmp_path, monkeypatch):
    path = tmp_path / "a.tidal"
    path.write_text("old")
    async with alone(tmp_path, path, text="new") as d:

        def full(*args):
            raise OSError(errno.ENOSPC, "No space left on device")

        with monkeypatch.context() as m:
            m.setattr(files, "flush", full)
            await d.press("ctrl+o")
            await d.says("a.tidal was not saved: No space left on device")
        assert path.read_text() == "old" and d.area.text == "new" and "*" in d.app.header_text
        await d.press("ctrl+o")
        await d.asked("Save as: a.tidal")
        await d.press("enter")
        await d.says("Saved a.tidal")


async def test_in_a_read_only_folder(tmp_path):
    folder = tmp_path / "closed"
    folder.mkdir()
    path = folder / "a.tidal"
    path.write_text("old")
    folder.chmod(0o555)
    try:
        async with alone(tmp_path, path, text="new") as d:
            await d.press("ctrl+o")
            await d.says("Saved a.tidal")
            assert path.read_text() == "new\n"
            await until(lambda: not d.recovery_files())
    finally:
        folder.chmod(0o755)


async def test_typing_goes_on_while_a_file_is_written(tmp_path, monkeypatch):
    path, gate = tmp_path / "a.tidal", threading.Event()
    path.write_text("old")
    right = files.flush
    async with alone(tmp_path, path, text="new") as d:
        monkeypatch.setattr(files, "flush", lambda fd: (gate.wait(10), right(fd)))
        await d.press("ctrl+o", "x")
        assert d.area.text == "newx"
        gate.set()
        await d.says("Saved a.tidal")
        assert path.read_text() == "new\n" and "a.tidal *" in d.app.header_text


# ---- opening -----------------------------------------------------------------------------------


async def test_open_another_file(desk, tmp_path):
    (tmp_path / "a.tidal").write_text(GOOD)
    (tmp_path / "b.tidal").write_text("-- b\n\n" + GOOD)
    async with desk(path=tmp_path / "a.tidal") as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        await d.press("ctrl+r")
        await d.asked("Open:")
        await d.press(*"b.tidal", "enter")
        await until(lambda: "b.tidal " in d.app.header_text and "*" not in d.app.header_text)
        assert d.area.text == "-- b\n\n" + GOOD and d.area.cursor_location == (0, 0)
        await until(lambda: d.marker(2) == "▶ playing")
        await d.goes_on(1)
        await d.press("ctrl+z")
        assert d.area.text == "-- b\n\n" + GOOD


async def test_a_name_that_does_not_exist_is_a_new_file(tmp_path):
    (tmp_path / "a.tidal").write_text("a")
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        await d.press("ctrl+r")
        await d.asked("Open:")
        await d.press(*"new.tidal", "enter")
        await until(lambda: "new.tidal *" in d.app.header_text)
        assert d.area.text == "" and not (tmp_path / "new.tidal").exists()
        await d.press("b", "ctrl+o")
        await d.says("Saved new.tidal")
        assert (tmp_path / "a.tidal").read_text() == "a"


async def test_opening_asks_about_unsaved_text(tmp_path):
    a, b = tmp_path / "a.tidal", tmp_path / "b.tidal"
    a.write_text("a")
    b.write_text("b")
    async with alone(tmp_path, a, text="mine") as d:
        await d.press("ctrl+r")
        await d.asked("Save changes first? Save / Don't save / Cancel")
        await d.press("c")
        await closed(d)
        await d.press("ctrl+r")
        await d.asked("Save changes first?")
        await d.press("d")
        await d.asked("Open:")
        await d.press("escape")
        await closed(d)
        assert d.area.text == "mine" and a.read_text() == "a"
        await until(lambda: d.recovery_files())
        await d.press("ctrl+r")
        await d.asked("Save changes first?")
        await d.press("s")
        await d.asked("Open:")
        assert a.read_text() == "mine\n"
        await d.press(*"b.tidal", "enter")
        await until(lambda: d.area.text == "b")
        await d.press("x", "ctrl+r")
        await d.asked("Save changes first?")
        await d.press("d")
        await d.asked("Open:")
        await d.press(*"a.tidal", "enter")
        await until(lambda: d.area.text == "mine\n")
        assert b.read_text() == "b"
        await until(lambda: not d.recovery_files())


async def test_what_cannot_be_opened_leaves_the_document(tmp_path):
    (tmp_path / "latin.tidal").write_bytes(b"\xe9")
    (tmp_path / "a.tidal").write_text("a")
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        await d.press("ctrl+r")
        await d.asked("Open:")
        await d.press(*"latin.tidal", "enter")
        await until(lambda: "latin.tidal was not opened" in d.app.status_text and "UTF-8" in d.app.status_text)
        assert d.area.text == "a" and d.app.path == tmp_path / "a.tidal"


async def test_text_typed_while_a_file_is_read_is_not_lost(tmp_path, monkeypatch):
    (tmp_path / "a.tidal").write_text("a")
    (tmp_path / "b.tidal").write_text("b")
    gate, right = threading.Event(), files.load
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        monkeypatch.setattr(files, "load", lambda path: (gate.wait(10), right(path))[1])
        await d.press("ctrl+r")
        await d.asked("Open:")
        await d.press(*"b.tidal", "enter", "x")
        await until(lambda: d.area.text == "xa")  # it waits only a moment for the file
        gate.set()
        await until(lambda: "b.tidal was not opened" in d.app.status_text)
        assert d.area.text == "xa"


# ---- recovery ----------------------------------------------------------------------------------


async def test_recovered_text_is_unsaved_text_on_top_of_the_files(tmp_path, lost):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    now = datetime.now()
    lost(path, "new\ntext", now)
    async with alone(tmp_path, path) as d:
        await d.asked(f"Recover unsaved text of set1.tidal from {now:%H:%M}? Yes / No")
        await d.press("y")
        await until(lambda: d.area.text == "new\ntext")
        await d.says("Recovered; ^Z brings the file's text back")
        assert "set1.tidal *" in d.app.header_text and path.read_text() == "old"
        await d.press("ctrl+z")
        assert d.area.text == "old" and "*" not in d.app.header_text
        await d.press("ctrl+y", "ctrl+o")
        await d.says("Saved set1.tidal")
        assert path.read_text() == "new\ntext\n"
        await until(lambda: not d.recovery_files())


async def test_declining_deletes_it(tmp_path, lost):
    lost(None, "new")
    async with alone(tmp_path) as d:
        await d.asked("Recover unsaved text of untitled.tidal from ")
        await d.press("n")
        await closed(d)
        await until(lambda: not d.recovery_files())
        assert d.area.text == ""
    async with alone(tmp_path) as d:
        await d.pilot.pause()
        assert len(d.app.screen_stack) == 1


@pytest.mark.parametrize("key", ["escape", "ctrl+c", "ctrl+x", "signal"])
async def test_any_other_way_keeps_it(tmp_path, lost, key):
    path = tmp_path / "set1.tidal"
    lost(path, "new")
    async with alone(tmp_path, path) as d:
        await d.asked("Recover")
        if key == "signal":
            d.app.leave_at_once(143)
            await ended(d)
        else:
            await d.press(key)
            await closed(d)
            await d.press(*"other")
            await until(lambda: len(d.recovery_files()) == 2)
            await d.press("ctrl+o")
            await until(lambda: len(d.recovery_files()) == 1)
            path.unlink()
    async with alone(tmp_path, path) as d:
        await d.asked("Recover")
        await d.press("y")
        await until(lambda: d.area.text == "new")


OTHERS = "Unsaved text of untitled.tidal is kept: start without a file name to get it"


async def test_text_without_a_name_is_told_of_when_a_file_is_opened(tmp_path, lost):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    lost(None, "new")
    for _ in range(2):  # it stays
        async with alone(tmp_path, path) as d:
            await d.says(OTHERS)
            assert OTHERS in d.screen()[-2] and len(d.app.screen_stack) == 1 and len(d.recovery_files()) == 1
    lost(path, "newer")
    async with alone(tmp_path, path) as d:
        await d.asked("Recover unsaved text of set1.tidal")
        await d.press("n")
        await closed(d)
        assert d.bottom == OTHERS
    async with alone(tmp_path) as d:
        await d.asked("Recover unsaved text of untitled.tidal")
        assert d.app.status_text == ""
        await d.press("y")
        await d.says("Recovered; ^Z takes it out again")
        assert d.area.text == "new"


@pytest.mark.parametrize("text", [None, "", "\n"])
async def test_there_is_nothing_to_tell_without_such_a_text(tmp_path, lost, text):
    if text is not None:
        lost(None, text)
    async with alone(tmp_path, tmp_path / "set1.tidal") as d:
        await d.pilot.pause()
        assert d.app.status_text == ""


async def test_the_text_of_an_untitled_document_that_is_open_elsewhere_is_not_lost(tmp_path):
    async with alone(tmp_path, text="first") as a:
        await until(a.recovery_files)
        async with alone(tmp_path, tmp_path / "set1.tidal") as d:
            await d.pilot.pause()
            assert d.app.status_text == ""


async def test_why_a_file_was_not_opened_is_not_covered(tmp_path, lost):
    (tmp_path / "set1.tidal").write_bytes(b"\xff")
    lost(None, "new")
    async with alone(tmp_path, tmp_path / "set1.tidal") as d:
        await d.says("set1.tidal was not opened: it isn't UTF-8 text")


async def test_the_name_of_a_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sets").mkdir()
    (tmp_path / "file").write_text("x")
    async with alone(tmp_path, text="a") as d:
        for typed, says in (
            ("sets", "sets was not saved: it is a folder"),
            ("file/b", f"b was not saved: there is no folder {os.path.realpath(tmp_path)}/file"),
        ):
            await d.press("ctrl+o")
            await d.asked("Save as:")
            await d.press("ctrl+u", *typed, "enter")
            await d.says(says)
    async with alone(tmp_path, tmp_path / "sets") as d:
        await d.says("sets was not opened: it is a folder")


async def test_the_text_that_is_in_the_file_is_not_offered(tmp_path, lost):
    path = tmp_path / "set1.tidal"
    path.write_text("new\n")
    lost(path, "new")
    async with alone(tmp_path, path) as d:
        await d.pilot.pause()
        assert len(d.app.screen_stack) == 1 and not d.recovery_files()


async def test_text_from_another_day_comes_with_the_date(tmp_path, lost):
    when = datetime.now() - timedelta(days=3)
    lost(None, "new", when)
    async with alone(tmp_path) as d:
        await d.asked(f"from {when:%Y-%m-%d %H:%M}? Yes / No")


async def test_a_file_that_was_cut_off_while_it_was_written_in_place(tmp_path, lost):
    path = tmp_path / "set1.tidal"
    path.write_bytes("é".encode()[:1])
    lost(path, "é")
    async with alone(tmp_path, path) as d:
        await d.asked("Recover")
        await d.press("y")
        await until(lambda: d.area.text == "é")
        assert d.app.path == path
        await d.press("ctrl+o")
        await d.asked("set1.tidal has changed on disk. Overwrite it?")
        await d.press("y")
        await d.says("Saved set1.tidal")
        assert path.read_text() == "é\n"


async def test_opening_a_file_offers_its_text_too(tmp_path, lost):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    lost(path, "new")
    (tmp_path / "a.tidal").write_text("a")
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        await d.press("ctrl+r")
        await d.asked("Open:")
        await d.press(*"set1.tidal", "enter")
        await d.asked("Recover unsaved text of set1.tidal")
        await d.press("y")
        await until(lambda: d.area.text == "new")


async def test_two_editors_with_the_same_file(tmp_path):
    path = tmp_path / "set1.tidal"
    path.write_text("old")
    async with alone(tmp_path, path, text="first") as a:
        await until(lambda: len(a.recovery_files()) == 1)
        async with alone(tmp_path, path) as b:
            await b.pilot.pause()
            assert len(b.app.screen_stack) == 1
            await b.press("x")
            await until(lambda: len(b.recovery_files()) == 2)


async def test_a_recovery_file_that_cannot_be_written(tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "recovery").write_text("in the way")
    async with alone(tmp_path) as d:
        said = d.messages()
        await d.press("a")
        await until(lambda: "recovery file" in d.app.status_text)
        d.app._show("")
        await d.press("b")
        await d.pilot.pause(1.2)  # the next try
        assert len([s for s in said if "recovery file" in s]) == 1 and d.area.text == "ab"


# ---- leaving -----------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["ctrl+x", "ctrl+q"])
async def test_leaving_asks_about_unsaved_text(tmp_path, key):
    path = tmp_path / "a.tidal"
    path.write_text("abc")
    async with alone(tmp_path, path, text="") as d:  # an emptied file counts
        for cancel in ("c", "C", "escape", "ctrl+c", key):
            await d.press(key)
            await d.asked("Save changes? Yes / No / Cancel")
            await d.press("enter", "z")
            assert "Save changes?" in d.bottom
            await d.press(cancel)
            await closed(d)
            assert d.app.is_running
        await d.press("x")
        assert d.area.text == "x"
        await until(d.recovery_files)
        await d.press(key)
        await d.asked("Save changes?")
        await d.press("n")
        await ended(d)
    assert d.app.return_code == 0 and path.read_text() == "abc" and not d.recovery_files()


@pytest.mark.parametrize(
    "content, saved, then, asks",
    [
        (None, "abc", "abc\n", False),  # saved without a last line break, which the file got
        (None, "abc\n", "abc", False),
        (None, "abc", "abc\n\n", True),
        (None, "abc\n\n", "abc\n", True),
        (None, "\n", "", True),
        ("abc", None, "abc\n", True),  # this file has none
        ("a\r\nb\r\n", None, "a\nb", False),
    ],
)
async def test_unsaved_is_what_saving_would_change(tmp_path, content, saved, then, asks):
    path = tmp_path / "a.tidal"
    if content is not None:
        path.write_bytes(content.encode())
    async with alone(tmp_path, path, text=saved) as d:
        if saved is not None:
            await d.press("ctrl+o")
            await d.says("Saved a.tidal")
        before = path.read_bytes()
        d.write(then)
        await d.pilot.pause()
        assert ("*" in d.app.header_text) == asks
        await d.press("ctrl+x")
        if asks:
            await d.asked("Save changes?")
            await d.press("y")
        await ended(d)
        assert (path.read_bytes() != before) == asks


async def test_saving_on_the_way_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text="abc") as d:
        await d.press("ctrl+x")
        await d.asked("Save changes?")
        await d.press("y")
        await d.asked("Save as:")
        await d.press("escape")
        await closed(d)
        assert d.app.is_running
        await d.press("ctrl+x")
        await d.asked("Save changes?")
        await d.press("y")
        await d.asked("Save as:")
        await d.press(*"a.tidal", "enter")
        await ended(d)
    assert (tmp_path / "a.tidal").read_text() == "abc\n" and not d.recovery_files()


async def test_if_saving_fails_the_editor_stays(tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text("old")
    path.chmod(0o444)
    async with alone(tmp_path, path, text="new") as d:
        await d.press("ctrl+x")
        await d.asked("Save changes?")
        await d.press("y")
        await d.says("a.tidal was not saved: Permission denied")
        await closed(d)
        assert d.app.is_running and d.area.text == "new"


async def test_save_and_leave_in_one_go(tmp_path, monkeypatch):
    path, right = tmp_path / "a.tidal", files.flush
    path.write_text("old")
    gate = threading.Event()
    async with alone(tmp_path, path, text="new") as d:
        monkeypatch.setattr(files, "flush", lambda fd: (gate.wait(10), right(fd)))
        await d.press("ctrl+o", "ctrl+x")
        assert d.app.is_running
        gate.set()
        await ended(d)
    assert path.read_text() == "new\n"


async def test_a_disk_that_hangs_does_not_keep_the_editor(tmp_path, monkeypatch):
    path, gate = tmp_path / "a.tidal", threading.Event()
    path.write_text("old")
    async with alone(tmp_path, path, text="new") as d:
        right = files.flush
        monkeypatch.setattr(files, "flush", lambda fd: gate.wait(60) if threading.current_thread().name == "save" else right(fd))
        await d.press("ctrl+o", "ctrl+x")
        await d.asked("Save changes?")
        await d.press("y", "ctrl+x")  # that hangs as well
        await d.asked("Save changes?")
        await d.press("n")
        await ended(d)
        gate.set()


async def playing(d):
    await d.press("ctrl+e")
    await d.goes_on(1)


async def test_leaving_the_music_on(desk, tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text(GOOD)
    async with desk(path=path, quick=True) as d:
        await playing(d)
        sent = d.count_requests()
        for cancel in ("c", "ctrl+x", "escape"):
            await d.press("ctrl+x")
            await d.asked("Stop the music? Yes / No / Cancel")
            await d.press(cancel)
            await closed(d)
        await d.press("ctrl+x")
        await d.asked("Stop the music?")
        await d.press("n")
        await ended(d)
        await d.goes_on(1, 8)
        assert sent == []


async def test_stopping_the_music(desk, tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text(GOOD)
    async with desk(path=path, quick=True) as d:
        await playing(d)
        sent = d.count_requests()
        await d.press("ctrl+x")
        await d.asked("Stop the music?")
        await d.press("y")
        await ended(d)
        assert sent == [("hush",)]


async def test_a_tracker_that_does_not_answer_the_hush(desk, tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text(GOOD)
    async with desk(path=path, quick=True) as d:
        await playing(d)
        request, gate = d.app.session._request, threading.Event()

        async def silent(command, *args, **kw):
            while command == "hush" and not gate.is_set():
                await until(gate.is_set, 60)
            return await request(command, *args, **kw)

        d.app.session._request = silent
        await d.press("ctrl+x")
        await d.asked("Stop the music?")
        await d.press("y")
        await until(lambda: "did not answer" in d.app.status_text)
        assert d.app.is_running
        gate.set()


async def test_a_queued_pattern_counts_as_music_and_a_lost_tracker_does_not(desk, tmp_path):
    path = tmp_path / "a.tidal"
    path.write_text("jumpIn 1 8 $ s \"bd_01*4\"")
    async with desk(path=path) as d:
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "… queued")
        await d.press("ctrl+x")
        await d.asked("Stop the music?")
        await d.press("c")
        await closed(d)
        d.app.session.disconnected()
        await d.press("ctrl+x")
        await ended(d)


async def test_hush_works_in_every_prompt_and_leaves_it_open(desk, tmp_path):
    async with desk(text=GOOD, quick=True) as d:
        for open_it in ("ctrl+o", "ctrl+x", "ctrl+f", "ctrl+g"):
            await playing(d)
            sent = d.count_requests()
            await d.press(open_it)
            await until(lambda: len(d.app.screen_stack) == 2)
            await d.press("ctrl+k")
            await until(lambda: d.app.session.slots[1].state == "stopped")
            assert sent == [("hush",)] and len(d.app.screen_stack) == 2
            await d.press("escape")
            await closed(d)


async def test_lights_go_on_behind_a_prompt(desk):
    async with desk(text=GOOD) as d:
        await playing(d)
        await d.press("ctrl+o")
        await d.asked("Save as:")
        await until(lambda: d.lit(0) == "")
        await until(lambda: d.lit(0) == "bd_01")


def boom(*args, **kw):
    raise RuntimeError("injected")


@pytest.mark.faults("injected")
@pytest.mark.parametrize("what", ["ChoiceScreen", "unsaved", "plays"])
async def test_leaving_works_even_if_it_cannot_ask(tmp_path, monkeypatch, what):
    async with alone(tmp_path, text="abc") as d:
        if what == "ChoiceScreen":
            monkeypatch.setattr("tracker_live.ui.filing.ChoiceScreen", boom)
        elif what == "unsaved":
            await until(d.recovery_files)
            monkeypatch.setattr(type(d.app.filing), "unsaved", property(boom))
        else:
            monkeypatch.setattr(d.app.session, "plays", boom)
        await d.press("ctrl+x")
        if what == "plays":
            await d.asked("Save changes?")
            await d.press("n")
        else:
            await until(lambda: "Something went wrong" in d.app.status_text)
            await d.press("ctrl+x")
        await ended(d)
    assert bool(d.recovery_files()) == (what != "plays")  # nobody said that it may go


@pytest.mark.faults("injected")
@pytest.mark.parametrize("what", ["_next_picture", "_session_changed"])
async def test_after_a_hush_the_lights_go_out_whatever_fails(desk, monkeypatch, what):
    async with desk(text=GOOD, quick=True) as d:
        await playing(d)
        await until(lambda: d.lit(0) == "bd_01")
        monkeypatch.setattr(d.app, "text_changed", boom)
        await d.press("ctrl+k")
        if what == "_next_picture":
            await until(lambda: d.lit(0) == "" and d.app._lit_timer is None)
        else:
            await until(lambda: d.marker(0) == "")


# ---- long names --------------------------------------------------------------------------------


async def test_a_long_name_is_shown_from_its_end(tmp_path, monkeypatch):
    """With the cursor there, also after the window has another size."""
    monkeypatch.chdir(tmp_path)
    name = "no/" + "".join(f"{i:03}/" for i in range(40)) + "end.tidal"
    async with alone(tmp_path, text="a") as d:
        await d.press("ctrl+o")
        await d.asked("Save as:")
        d.app.post_message(events.Paste(name))
        await d.press("enter")
        await until(lambda: "was not saved" in d.app.status_text)
        await d.press("ctrl+o")
        await d.asked("Save as:")
        for width in (80, 60, 100):
            await d.pilot.resize_terminal(width, 24)
            await until(lambda: d.bottom.endswith("038/039/end.tidal"))
            line = d.app.focused
            assert line.cursor_position == len(name)
            assert len(d.screen()[-2].rstrip()) == width - 2  # then the cursor, then the margin
        await d.press("2")
        assert d.bottom.endswith("039/end.tidal2")
        await d.press("home")
        await until(lambda: d.bottom.startswith("Save as: no/000/"))


async def test_a_long_name_to_open_too(tmp_path):
    async with alone(tmp_path) as d:
        await d.press("ctrl+r")
        await d.asked("Open:")
        d.app.post_message(events.Paste("/".join(f"{i:03}" for i in range(40)) + "/end.tidal"))
        await until(lambda: d.bottom.endswith("039/end.tidal"))
        for width in (60, 100):
            await d.pilot.resize_terminal(width, 24)
            await until(lambda: d.bottom.endswith("039/end.tidal"), 3)
