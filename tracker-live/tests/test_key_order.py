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

CHARACTERS = {"enter": "\r", "tab": "\t", "space": " "}


def burst(d, *keys):
    """As a terminal sends them all at once."""
    for key in keys:
        d.app.post_message(events.Key(key, key if len(key) == 1 else CHARACTERS.get(key)))


async def calm(d):
    """Wait until all keys have had their effect."""
    await d.pilot.pause()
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
        assert d.area.text == "ab" and "Something went wrong" in d.message


def test_what_this_needs_of_textual():
    """`run_bindings` looks keys up in `_bindings`. If this fails after an upgrade of Textual, see ui/bindings.py."""
    for widget in (TextArea(), CodeArea()):
        for key, action in {"backspace": "delete_left", "left": "cursor_left", "ctrl+z": "undo"}.items():
            assert [b.action for b in widget._bindings.key_to_bindings[key]] == [action]
    assert [b.action for b in Input()._bindings.key_to_bindings["backspace"]] == ["delete_left"]


# ---- commands ----------------------------------------------------------------------------------


async def test_commands_see_the_text_as_it_was_at_the_key(desk):
    async with desk() as d:
        sent = d.count_requests()
        burst(d, *'d1 $ s "bd_01x"', "left", "backspace", "ctrl+e", "backspace", "z")
        await until(lambda: ("eval", ) == tuple(s[0] for s in sent if s[0] == "eval"))
        await calm(d)
        await d.says("d1 ok")
        assert d.area.text == 'd1 $ s "bd_0z"'


async def test_what_is_typed_after_a_key_that_asks_goes_to_the_question(tmp_path, monkeypatch):
    """As in nano: ^F and then the word, at once, finds the word."""
    monkeypatch.chdir(tmp_path)
    async with alone(tmp_path, text="x bd") as d:
        burst(d, "ctrl+f", "b", "d", "escape")
        await calm(d)
        await until(lambda: len(d.app.screen_stack) == 1)
        assert d.area.text == "x bd" and d.area.cursor_location == (0, 2)
        burst(d, "ctrl+o", "s", ".", "t", "i", "d", "a", "l", "enter", "y")
        await calm(d)
        await until(lambda: (tmp_path / "s.tidal").exists())
        assert (tmp_path / "s.tidal").read_text().rstrip("\n") == "x bd"
        assert d.area.text == "x ybd"  # at the cursor that ^F left


@pytest.mark.parametrize("what", ["editor", "prompt"])
async def test_hush_waits_for_nothing(tmp_path, what):
    """It goes out although the widgets are stuck."""
    async with alone(tmp_path) as d:
        hushed, go = [], asyncio.Event()
        hush = d.app.command_hush
        d.app.command_hush = lambda: (hushed.append(1), hush())
        if what == "prompt":
            await d.press("ctrl+f")
            await d.asked("Find:")
        d.app.focused.call_later(go.wait)
        burst(d, "a", "ctrl+k")
        try:
            await until(lambda: hushed, 0.3)
        finally:
            go.set()


async def test_nothing_that_was_evaluated_before_a_hush_plays_after_it(desk):
    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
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


E, A, K = "ctrl+e", "ctrl+a", "ctrl+k"
TWO = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01*8"'
SYNTH = 'synth 2 "acid"\n\n'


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
        (TWO + "\n\nhush", [E, E, E, A], set()),  # all of it, the hush last
        (TWO + "\n\nhush", [A, E], set()),
    ],
)
async def test_what_was_evaluated_after_the_last_hush_plays_and_nothing_else(desk, text, keys, plays):
    """On the wire, and on the Tracker."""
    async with desk("--load-time", "200", text=text) as d:
        for _ in range(3):  # at first, everything is stopped; then there is something to stop
            wire = d.wire()
            d.area.move_cursor(d.area.document.end)
            burst(d, *keys)
            await calm(d)
            await d.settled()
            last = max((i for i, (command, _) in enumerate(wire) if command == "hush"))
            after = {int(body[1]) for command, body in wire[last:] if command == "eval"}
            status = await d.app.link.request("status")
            playing = {int(slot["slot"]) for slot in status.items if slot["state"] != "stopped"}
            assert (after, playing) == (plays, plays), wire


# ---- paste -------------------------------------------------------------------------------------


async def test_copy_never_takes_what_is_selected_later(tmp_path, clipboard):
    clipboard.write_text("CLIP")
    async with alone(tmp_path, text="T") as d:
        burst(d, "ctrl+c", "shift+home")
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


# ---- at random ---------------------------------------------------------------------------------

KEYS = [*'bdskf_ "*$', "tab", "enter", "escape", "backspace", "delete"]
KEYS += ["left", "right", "up", "down", "home", "end", "pageup", "pagedown", "ctrl+left", "ctrl+right"]
KEYS += ["shift+left", "shift+right", "shift+up", "shift+down", "shift+home", "shift+end"]
KEYS += ["ctrl+shift+left", "ctrl+shift+right", "f6", "f7"]
KEYS += ["ctrl+z", "ctrl+z", "ctrl+y", "ctrl+u", "ctrl+w", "ctrl+d", "alt+delete", "ctrl+shift+k"]
KEYS += [E, E, E, K, K, "ctrl+c", "ctrl+c"]
EVALUATED = [[E, K, E], [A, K, E], [E, K, A], [A, K, A], [E, K, "left", "backspace", E]]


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


@pytest.mark.seeds(8)
async def test_a_burst_does_what_the_same_keys_do_one_at_a_time(tmp_path, seed, clipboard):
    """After each burst: the text, the cursor, the selection, the clipboard, the popup, and what plays."""
    random = Random(seed)
    first = 'synth 2 "gl"\n\nd1 $ s "bd sn" # fast 2\n  # s "kick"\n'
    bursts = []
    for _ in range(12):
        keys = random.choices(KEYS, k=random.randint(2, 12))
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
