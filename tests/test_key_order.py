# SPDX-License-Identifier: GPL-3.0-or-later
"""Keys act in the order they were pressed, also if a terminal sends many at once."""

import asyncio
from random import Random

import pytest
from desk import alone, until
from textual import events
from textual.selection import SELECT_ALL
from textual.widgets import Input, TextArea
from test_popup import library

from tracker_live.document import split_blocks
from tracker_live.link import Reply
from tracker_live.session import Library
from tracker_live.ui.code_area import CodeArea
from tracker_live.ui.screens import ChoiceScreen

CHARACTERS = {"enter": "\r", "tab": "\t", "space": " "}


def burst(d, *keys):
    """As a terminal sends them all at once."""
    for key in keys:
        d.app.post_message(events.Key(key, key if len(key) == 1 else CHARACTERS.get(key)))


async def calm(d):
    """Wait until no key is held, and all have had their effect."""
    await d.pilot.pause()
    await until(lambda: not d.app.keys.holding)
    await d.pilot.pause()


def give(d, lib):
    d.app.session.library.__dict__.update(lib.__dict__)
    d.app._on_session_change()


@pytest.mark.parametrize(
    "keys,text,cursor",
    [
        ("a b backspace c", "ac", 2),
        ("a b left c", "acb", 2),
        ("a b home c", "cab", 1),
        ("a b home c end d", "cabd", 4),
        ("a b left left delete c", "cb", 1),
        ("a b shift+left c", "ac", 2),
        ("a space b ctrl+w c", "a c", 3),
        ("a b ctrl+z c", "c", 1),
        ("a b ctrl+z ctrl+y c", "abc", 3),
        ("a b ctrl+u c", "c", 1),
        ("a enter b up c", "ac\nb", 2),
        ("a space b ctrl+left c", "a cb", 3),
        ("b d x backspace tab", "bd  ", 4),
    ],
)
async def test_editing_and_moving_keys(tmp_path, keys, text, cursor):
    async with alone(tmp_path) as d:
        burst(d, *keys.split())
        await calm(d)
        assert (d.area.text, d.area.cursor_location[1]) == (text, cursor)


async def test_backspace_and_tab_in_the_popup(tmp_path):
    async with alone(tmp_path) as d:
        give(d, library())
        burst(d, *'d1 $ s "bdx', "backspace", "tab")
        await calm(d)
        assert d.area.text == 'd1 $ s "bd  '  # Backspace doesn't open it
        burst(d, "enter", "enter", *'d1 $ s "bd_', "backspace", "down", "tab")
        await calm(d)
        assert d.area.text.endswith('"bd_02')


@pytest.mark.faults("no way left")
async def test_a_fault_in_a_moving_key_does_not_stop_the_next(tmp_path, monkeypatch):
    def broken(self, select=False):
        raise RuntimeError("no way left")

    monkeypatch.setattr(TextArea, "action_cursor_left", broken)
    async with alone(tmp_path) as d:
        burst(d, "a", "left", "b")
        await calm(d)
        assert d.area.text == "ab" and "Something went wrong" in d.app.status_text


def test_what_this_needs_of_textual():
    """`run_bindings` looks keys up in `_bindings`, and the app takes keys in `on_event`.

    If this fails after an upgrade of Textual, see ui/bindings.py and ui/keys.py.
    """
    for widget in (TextArea(), CodeArea()):
        for key, action in {"backspace": "delete_left", "left": "cursor_left", "ctrl+z": "undo"}.items():
            assert [b.action for b in widget._bindings.key_to_bindings[key]] == [action]
    assert [b.action for b in Input()._bindings.key_to_bindings["backspace"]] == ["delete_left"]
    event = events.Key("a", "a")
    assert not event.is_forwarded
    event._set_forwarded()
    assert event.is_forwarded


# ---- commands ----------------------------------------------------------------------------------


async def test_commands_see_the_text_as_it_was_at_the_key(desk):
    async with desk() as d:
        sent = d.count_requests()
        burst(d, *'d1 $ s "bd_01x"', "left", "backspace", "ctrl+e", "backspace", "z")
        await until(lambda: ("eval", ) == tuple(s[0] for s in sent if s[0] == "eval"))
        await calm(d)
        await d.says("d1 ok")
        assert d.area.text == 'd1 $ s "bd_0z"'


@pytest.mark.parametrize("what", ["editor", "prompt", "opening", "closing"])
async def test_hush_waits_for_nothing(tmp_path, what):
    """It goes out although the widgets are stuck, and although keys are held."""
    async with alone(tmp_path) as d:
        hushed, go = [], asyncio.Event()
        hush = d.app.command_hush
        d.app.command_hush = lambda: (hushed.append(1), hush())
        if what == "prompt" or what == "closing":
            await d.press("ctrl+f")
            await d.asked("Find:")
        if what == "opening":
            await d.app.filing._turn.acquire()
            burst(d, "ctrl+f", "a")
        else:
            (d.app.focused).call_later(go.wait)
        burst(d, "a", *(["escape", "b"] if what == "closing" else []), "ctrl+k")
        try:
            await until(lambda: hushed, 0.3)
        finally:
            go.set()
            if what == "opening":
                d.app.filing._turn.release()


async def test_nothing_that_was_evaluated_before_a_hush_plays_after_it(desk):
    async with desk(text='d1 $ s "bd_01*8"') as d:
        for opened in (False, True):
            hushed = d.hushed_at()
            if opened:
                await d.press("ctrl+p")
                await until(lambda: len(d.app.screen_stack) > 1)
                await calm(d)
            burst(d, "ctrl+e", "ctrl+k")
            await until(lambda: hushed)
            await d.pilot.pause(0.6)
            assert not d.app.session.plays()
            await d.press("ctrl+e")  # and this one counts
            await until(lambda: d.app.session.plays())
            await d.press("ctrl+k")
            await until(lambda: not d.app.session.plays())


E, A, K, V = "ctrl+e", "ctrl+a", "ctrl+k", "ctrl+v"
TWO = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01*8"'
SYNTH = 'synth 4 "acid"\n\n'


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize(
    "text, keys, plays",
    [
        (TWO, [E, K, E], {2}),
        (TWO, [E, K, A], {1, 2}),
        (TWO, [A, K, E], {2}),
        (TWO, [A, K, A], {1, 2}),
        (TWO, [E, K], set()),
        (TWO, [A, K], set()),
        (TWO, [E, E, K, E, E], {2}),
        (TWO, [E, K, E, K, E], {2}),
        (TWO, [A, A, K, K, A, A], {1, 2}),
        (TWO, [A, K, E, K, A, K], set()),
        (TWO, [E, "up", "up", E, K, E], {1}),
        (TWO, [E, "up", "up", E, K, E, "down", "down", E], {1, 2}),
        (TWO, [A, K, "up", "up", E], {1}),
        (SYNTH + TWO, [A, K, A], {1, 2}),
        (SYNTH + TWO, [A, K, E], {2}),
        (SYNTH + TWO, [A, K, A, K, E], {2}),
        (TWO + "\n\n" + SYNTH.strip(), [E, K, E, "up", "up", E], {2}),
        (TWO + "\n\n" + SYNTH.strip(), [E, A, K, E, A], {1, 2}),
        (TWO + "\n\nhush", ["up", "up", E, "down", "down", E, "up", "up", E], {2}),
        (TWO + "\n\nhush", ["up", "up", E, "down", "down", E, E, "up", "up", E], {2}),
        (TWO + "\n\nhush", [E, E, E, A], {1, 2}),
        (TWO + "\n\nhush", [A, E], set()),
    ],
)
async def test_what_was_evaluated_after_the_last_hush_plays_and_nothing_else(desk, text, keys, plays, held):
    """On the wire, and on the Tracker."""
    async with desk("--load-time", "200", text=text) as d:
        for _ in range(3):  # at first, everything is stopped; then there is something to stop
            wire = d.wire()
            d.area.move_cursor(d.area.document.end)
            burst(d, *(["ctrl+f", "escape"] if held else []), *keys)
            await calm(d)
            await d.settled()
            last = max((i for i, (command, _) in enumerate(wire) if command == "hush"))
            after = {int(body[1]) for command, body in wire[last:] if command == "eval"}
            status = await d.app.link.request("status")
            playing = {int(slot["slot"]) for slot in status.items if slot["state"] != "stopped"}
            assert (after, playing) == (plays, plays), wire


# ---- paste -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "keys, text",
    [
        ("a ctrl+v backspace b", "TaCLIb"),
        ("ctrl+v b", "TCLIPb"),
        ("ctrl+v ctrl+v b ctrl+v", "TCLIPCLIPbCLIP"),
        ("a shift+home ctrl+v left b", "CLIbP"),
        ("ctrl+v ctrl+z b", "Tb"),
        ("a ctrl+v b ctrl+z", "TaCLIP"),
        ("ctrl+f ctrl+v escape ctrl+v b", "TCLIPb"),
        ("shift+home ctrl+c end ctrl+v b", "TTb"),
        ("shift+home ctrl+u ctrl+v b", "Tb"),
    ],
)
async def test_a_paste_comes_before_the_keys_behind_it(tmp_path, clipboard, keys, text):
    clipboard.write_text("CLIP")
    async with alone(tmp_path, text="T") as d:
        burst(d, *keys.split())
        await calm(d)
        await calm(d)
        assert d.area.text == text


@pytest.mark.parametrize("before", [[], ["ctrl+f", "b"], ["ctrl+p", "b"]])
async def test_copy_never_takes_what_is_selected_later(tmp_path, clipboard, before):
    clipboard.write_text("CLIP")
    async with alone(tmp_path, text="T") as d:
        give(d, library())
        burst(d, *before, "ctrl+c", "shift+home")
        await calm(d)
        await until(lambda: d.area.selected_text == "T")
        assert (d.app.clipboard, clipboard.read_text()) == ("", "CLIP")


async def test_copy_takes_what_the_mouse_selected_elsewhere(tmp_path, clipboard):
    async with alone(tmp_path, text="T") as d:
        d.app.show("a message")
        await d.pilot.pause()
        d.app.screen.selections = {d.app._message: SELECT_ALL}
        burst(d, "ctrl+c", "shift+home")
        await until(lambda: clipboard.exists() and clipboard.read_text() == "a message")


async def test_a_paste_in_a_prompt_too(tmp_path, clipboard):
    clipboard.write_text("CLIP")
    async with alone(tmp_path, text="T") as d:
        give(d, library())
        burst(d, "ctrl+f", "ctrl+v", "b")
        await d.asked("Find: CLIPb")
        burst(d, "left", "ctrl+v", "backspace", "x", "escape", "y")
        await closed(d)
        assert d.area.text == "Ty" and d.app._finding._last == "CLIPCLIxb"
        clipboard.write_text("sn")
        burst(d, "ctrl+p", "ctrl+v", "backspace", "enter", "z")  # what `s` finds first
        await closed(d)
        assert d.area.text.startswith("Ty") and d.area.text.endswith("z") and len(d.area.text) > 4


@pytest.fixture
def stuck(tmp_path, monkeypatch):
    """`pbpaste` waits until this is called."""
    (tmp_path / "bin").mkdir()
    program = tmp_path / "bin" / "pbpaste"
    program.write_text(f"#!/bin/sh\nwhile [ ! -e {tmp_path}/go ]; do sleep 0.01; done\nprintf CLIP\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    yield (tmp_path / "go").touch
    (tmp_path / "go").touch()


async def test_keys_do_not_wait_for_ever_for_a_paste_and_hush_not_at_all(tmp_path, stuck):
    async with alone(tmp_path, text="T") as d:
        hushed, hush = [], d.app.command_hush
        d.app.command_hush = lambda: (hushed.append((d.app.keys.holding, "b" in d.area.text)), hush())
        burst(d, "a", "ctrl+v", "b", "ctrl+k")
        await until(lambda: hushed)
        assert hushed[0] == (True, False)  # at that moment
        await until(lambda: d.area.text == "Tab", 2)
        burst(d, "ctrl+v", "c")  # this one waits for the first one
        stuck()
        await calm(d)
        assert d.area.text == "TaCLIPbCLIPc"


@pytest.mark.faults("no paste")
@pytest.mark.parametrize("what", ["refused", "failed", "nothing"])
async def test_a_paste_that_comes_to_nothing_holds_nothing(tmp_path, clipboard, monkeypatch, what):
    """The limit is so high here that the test would fail if it were needed."""
    monkeypatch.setattr("tracker_live.ui.keys.PATIENCE", 60)

    def fail(*args):
        raise RuntimeError("no paste")

    async with alone(tmp_path, text="T") as d:
        if what == "nothing":
            clipboard.write_text("")
        elif what == "failed":
            monkeypatch.setattr(d.area, "paste_at", fail)
        else:
            paste = d.app._clipboard_of_system.paste

            async def late():
                d.app.filing._questions += 1
                return await paste()

            monkeypatch.setattr(d.app._clipboard_of_system, "paste", late)
        burst(d, "ctrl+v", "b")
        await until(lambda: d.area.text == "Tb")
        assert not d.app.keys.holding


async def test_a_paste_key_where_nothing_is_pasted_holds_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("tracker_live.ui.keys.PATIENCE", 60)
    async with alone(tmp_path, text="T") as d:
        burst(d, "ctrl+g", "ctrl+v", "escape", "b")
        await until(lambda: d.area.text == "Tb")


async def test_keys_behind_a_paste_are_no_answer_to_a_question(tmp_path, stuck):
    async with alone(tmp_path, text="T") as d:
        burst(d, "ctrl+x", "ctrl+v", "y")
        await d.asked("Save changes?")
        stuck()
        await calm(d)
        await d.pilot.pause(0.6)
        assert isinstance(d.app.screen, ChoiceScreen) and "Save changes?" in d.bottom
        await d.press("escape")
        await closed(d)


# ---- what a key opens --------------------------------------------------------------------------


async def closed(d):
    await until(lambda: len(d.app.screen_stack) == 1)
    await calm(d)


async def test_letters_behind_a_key_that_opens_something(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.tidal").write_text("text b")
    async with alone(tmp_path) as d:
        give(d, library())
        burst(d, *'d1 $ s "', "ctrl+p", *"bd", "down", "enter", *'x"')
        await until(lambda: d.area.text.endswith('x"'))
        assert d.area.text == 'd1 $ s "bd_02x"'
        burst(d, "ctrl+f", *"bd", "escape", "y")
        await until(lambda: "y" in d.area.text)
        await closed(d)
        assert d.area.text == 'd1 $ s "ybd_02x"'
        burst(d, "ctrl+o", *"a.tidal", "enter", "z")
        await until((tmp_path / "a.tidal").exists)
        await closed(d)
        assert d.area.text == 'd1 $ s "yzbd_02x"'
        assert (tmp_path / "a.tidal").read_text() == 'd1 $ s "ybd_02x"\n'
        await d.press("ctrl+o")
        await d.says("Saved a.tidal")
        burst(d, "ctrl+r", *"b.tidal", "enter", "z")
        await until(lambda: d.area.text == "ztext b")


async def test_a_paste_behind_it_too(tmp_path):
    async with alone(tmp_path, text="one two") as d:
        burst(d, "ctrl+f")
        d.app.post_message(events.Paste("two"))
        await d.asked("Find: two")
        assert d.area.text == "one two"


async def test_a_command_of_the_browser_that_opens_another_prompt(tmp_path):
    async with alone(tmp_path, text="two one") as d:
        give(d, library())
        burst(d, "ctrl+p", "b", "ctrl+f", *"one")
        await d.asked("Find: one")
        assert d.area.text == "two one"


async def test_letters_are_no_answer_to_a_question_that_came_instead(tmp_path):
    (tmp_path / "a.tidal").write_text("text a")
    async with alone(tmp_path, tmp_path / "a.tidal") as d:
        await d.press("x")
        burst(d, "ctrl+r", *"sdsd", "enter", *"sd")
        await d.asked("Save changes first?")
        await calm(d)
        assert isinstance(d.app.screen, ChoiceScreen) and d.area.text == "xtext a"
        await d.press("escape")
        await closed(d)
        burst(d, "ctrl+r", "s", "escape", "y")
        await until(lambda: d.area.text == "xytext a")


async def test_if_nothing_opens_the_letters_are_text(tmp_path):
    async with alone(tmp_path, text="a ") as d:
        burst(d, "ctrl+p", *"bd")
        await until(lambda: d.area.text == "a bd")
        assert "are known" in d.app.status_text and len(d.app.screen_stack) == 1
        await d.press("ctrl+z")
        assert d.area.text == "a "


async def test_if_it_has_to_wait_the_letters_are_text_after_a_moment(tmp_path):
    async with alone(tmp_path, text="a ") as d:
        await d.app.filing._turn.acquire()
        burst(d, "ctrl+f", *"bd")
        await d.pilot.pause(0.1)
        assert d.area.text == "a "
        await until(lambda: d.area.text == "a bd", 2)
        d.app.filing._turn.release()
        await d.asked("Find:")


async def test_a_save_under_a_known_name_holds_nothing(tmp_path):
    async with alone(tmp_path, tmp_path / "a.tidal", text="a") as d:
        burst(d, "ctrl+o", "b", "ctrl+f", *"ab")
        await d.asked("Find: ab")
        assert d.area.text == "ab"


# ---- at random ---------------------------------------------------------------------------------

KEYS = [*'bdskf_ "*$', "tab", "enter", "escape", "backspace", "delete"]
KEYS += ["left", "right", "up", "down", "home", "end", "pageup", "pagedown", "ctrl+left", "ctrl+right"]
KEYS += ["shift+left", "shift+right", "shift+up", "shift+down", "shift+home", "shift+end"]
KEYS += ["ctrl+shift+left", "ctrl+shift+right", "f6", "f7"]
KEYS += ["ctrl+z", "ctrl+z", "ctrl+y", "ctrl+u", "ctrl+w", "ctrl+d", "alt+delete", "ctrl+shift+k"]
KEYS += [V, V, V, E, E, E, K, K, "ctrl+c", "ctrl+c"]
OPENED = [
    ["ctrl+f", "b", "d", "enter", "escape"],
    ["ctrl+f", "s", "backspace", "k", "ctrl+x"],
    ["ctrl+p", "b", "d", "down", "enter"],
    ["ctrl+p", "s", "escape"],
    ["ctrl+p", "x", "ctrl+f", "d", "left", "s", "escape"],
    ["ctrl+g", "x", "escape"],
    ["ctrl+o", "n", "escape"],
    ["ctrl+f", "b", V, "backspace", "d", "escape"],
    ["ctrl+p", V, "backspace", "escape"],
    ["ctrl+f", "b", "ctrl+c", "shift+home"],
    ["ctrl+p", "b", E, K, E, "escape"],
]
# Not more than two ^A: only the newest text waits, so that of three the second one can be left out.
EVALUATED = [[E, K, E], [A, K, E], [E, K, A], [A, K, A], [E, K, "left", "backspace", E], ["b", V, "backspace", E]]


class Player:
    """Answers like a Tracker that accepts every pattern and has no patches. `plays`: the body in each slot."""

    def __init__(self, random):
        self.plays, self._random = {}, random

    async def request(self, command, *args, body=b"", **kw):
        if command == "hush":
            self.plays.clear()
        elif command == "eval":
            for block in split_blocks(body.decode()):
                if block.kind == "pattern":
                    self.plays[block.slot] = block.body
        await asyncio.sleep(self._random.random() * 0.01)
        return Reply(command != "synth", {}, [])


@pytest.mark.parametrize("seed", range(8))
async def test_a_burst_does_what_the_same_keys_do_one_at_a_time(tmp_path, seed, clipboard, monkeypatch):
    """After each burst: the text, the cursor, the selection, the clipboard, the popup, and what plays."""
    monkeypatch.setattr("tracker_live.ui.keys.PATIENCE", 10)  # a slow computer is no reason for another order
    random = Random(seed)
    first = 'synth 4 "gl"\n\nd1 $ s "bd sn" # fast 2\n  # s "kick"\n'
    bursts = []
    for _ in range(12):
        keys = random.choices(KEYS, k=random.randint(2, 12))
        if random.random() < 0.3:
            at = random.randint(0, len(keys))
            keys[at:at] = ["escape", *random.choice(OPENED)]
        if random.random() < 0.6:
            at = random.randint(0, len(keys))
            keys[at:at] = random.choice(EVALUATED)
        bursts.append(keys)

    def state(d):
        area = d.area
        shown = [row.text for row in area.popup.rows] if area.popup.display else []
        return area.text, area.selection, d.app.clipboard, shown, len(d.app.screen_stack)

    async def run(folder, at_once):
        states, player = [], Player(Random(seed))
        clipboard.write_text("CL\nIP")
        async with alone(folder, size=(60, 16)) as d:
            d.app.session._request = player.request
            give(d, library() if seed % 5 else Library())
            for i, keys in enumerate(bursts):
                if i % 3 == 0:  # soon there would be nothing left to evaluate
                    d.app.load_document(first)
                    await calm(d)
                for part in [keys] if at_once else [[key] for key in keys]:
                    burst(d, *part)
                    await calm(d)
                    await d.settled()
                states.append((*state(d), dict(player.plays)))
                d.area.history.checkpoint()  # else it depends on the time what one ^Z takes back
        return states

    for keys, once, slowly in zip(bursts, await run(tmp_path / "a", True), await run(tmp_path / "b", False)):
        assert once == slowly, keys
