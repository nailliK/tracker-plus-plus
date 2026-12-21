# SPDX-License-Identifier: GPL-3.0-or-later
"""The line with the state of every slot: the text of it, where the states come from, and how it is drawn."""

import asyncio
import os
import random
import re
import signal

import pytest
from desk import alone, until
from rich.cells import cell_len
from test_colours import cell
from test_popup import give, library, region
from test_session import err, fake, ok, put, session, slot_event  # noqa: F401

from tracker_live.document import fnv1a, split_blocks
from tracker_live.link import RequestTimeout
from tracker_live.ui import slot_line as module
from tracker_live.ui.slot_line import STATES, UNKNOWN, SlotLine, slot_line

SIGNS = {"playing": "▶", "queued": "…", "edited": "●", "muted": "■", "error": "!", None: "·"}
SKETCH = "1▶ 2▶ 3▶ 4! 5· 6· 7■ 8· 9▶ 10· 11· 12· 13· 14· 15· 16·"


def states_of(line):
    """What a line says, by slot."""
    names = {sign: name for name, sign in SIGNS.items()}
    return {int(number): names[sign] for number, sign in re.findall(r"(\d+)([▶…●■!·])", line)}


def states(count=16, **names):
    """states(16, playing=[1, 2])"""
    return dict.fromkeys(range(1, count + 1)) | {n: name for name, numbers in names.items() for n in numbers}


# ---- states and a width to a line ---------------------------------------------------------------


def test_the_agreed_sketch():
    assert slot_line(states(playing=[1, 2, 3, 9], error=[4], muted=[7]), 78).plain == SKETCH


@pytest.mark.parametrize("state, sign", SIGNS.items())
def test_each_state_has_its_sign(state, sign):
    assert slot_line({3: state}, 78).plain == f"3{sign}"


def test_the_colours_are_those_of_the_markers():
    line = slot_line({1: "playing", 2: "queued", 3: "edited", 4: "muted", 5: "error", 6: None}, 78)
    colours = {line.plain[s.start : s.end]: str(s.style) for s in line.spans}
    looks = {"1▶": "playing", "2…": "queued", "3●": "edited", "4■": "muted", "5!": "error"}
    assert colours == {text: STATES[name].colour for text, name in looks.items()} | {"6·": "default"}


@pytest.mark.parametrize("count", [1, 8, 24, 100])
def test_as_many_slots_as_there_are(count):
    assert states_of(slot_line(states(count), 1000).plain) == states(count)


@pytest.mark.parametrize("state", SIGNS)
def test_sixteen_slots_fit_in_eighty_columns(state):
    assert len(states_of(slot_line(dict.fromkeys(range(1, 17), state), 78).plain)) == 16


@pytest.mark.parametrize(
    "width, names, text",
    [
        (54, {"playing": [1, 2, 3, 9], "error": [4], "muted": [7]}, SKETCH),
        (53, {"playing": [1, 2, 3, 9], "error": [4], "muted": [7]}, "1▶ 2▶ 3▶ 4! 7■ 9▶"),
        (17, {"playing": [1, 2, 3, 9], "error": [4], "muted": [7]}, "1▶ 2▶ 3▶ 4! 7■ 9▶"),
        (16, {"playing": [1, 2, 3, 9], "error": [4], "muted": [7]}, "1▶ 2▶ 3▶ 4! 9▶ …"),
        (10, {"playing": [1, 2, 3], "error": [16]}, "1▶ 16! …"),
        (10, {}, "1· 2· 3· …"),
        (3, {"playing": [12]}, "12▶"),
        (2, {"playing": [12]}, "…"),
        (0, {"playing": [12]}, ""),
    ],
)
def test_narrow(width, names, text):
    assert slot_line(states(**names), width).plain == text


@pytest.mark.parametrize("seed", range(50))
def test_whatever_is_left_out_matters_less(seed):
    rng = random.Random(seed)
    rank = ["error", "playing", "edited", "queued", "muted", None]
    for _ in range(40):
        all_of_them = {n: rng.choice([*rank, None, None]) for n in range(1, rng.randint(2, 40))}
        width = rng.randint(1, 120)
        line = slot_line(all_of_them, width).plain
        shown = states_of(line)
        assert cell_len(line) <= width
        assert list(shown) == sorted(shown) and shown.items() <= all_of_them.items()
        left_out = [rank.index(state) for n, state in all_of_them.items() if n not in shown]
        assert not shown or not left_out or max(map(rank.index, shown.values())) <= min(left_out)
        if any(all_of_them[n] for n in all_of_them if n not in shown):
            assert line.endswith("…") and not line[-2:-1].isdigit()


def test_slots_without_a_track():
    line = slot_line(states(4, playing=[1]) | {3: "unavailable", 4: "unavailable"}, 78)
    assert line.plain == "1▶ 2· 3× 4×"
    assert slot_line(states(4, playing=[1]) | {3: "unavailable", 4: "unavailable"}, 8).plain == "1▶"


def test_nothing_known():
    assert slot_line({}, 78).plain == UNKNOWN and not states_of(UNKNOWN)
    assert [cell_len(slot_line({}, width).plain) for width in (0, 1, 5)] == [0, 1, 5]


# ---- the session: from the markers to the slots -------------------------------------------------


async def know(session, count=16):  # noqa: F811
    await session.sync({"patterns": str(count)})


def seen(session, text, rejected=()):  # noqa: F811
    """The slots that have something."""
    blocks = split_blocks(text)
    markers = session.markers(blocks) | dict.fromkeys(rejected, "error")
    return {n: state for n, state in session.slot_states(blocks, markers).items() if state}


A, B = 'd1 $ s "a"', 'd1 $ s "b"'


async def test_the_state_of_a_slot_with_a_block(session):  # noqa: F811
    await know(session)
    for state, slot in {
        "playing": {"hash": fnv1a(A)},
        "queued": {"state": "queued", "next": fnv1a(A)},
        "edited": {"hash": 5},
        "muted": {"hash": fnv1a(A), "muted": True},
        "error": {"hash": 5, "error": "x", "error_hash": fnv1a(A)},
    }.items():
        put(session, 1, **slot)
        assert seen(session, A) == {1: state}
    put(session, 1, state="stopped")
    assert seen(session, A) == {} and seen(session, A, rejected=[0]) == {1: "error"}


async def test_the_state_of_a_slot_without_a_block(session):  # noqa: F811
    await know(session)
    for state, slot in {
        "playing": {"hash": 5},
        "queued": {"state": "queued", "next": 5},
        "muted": {"state": "stopped", "muted": True},
        "error": {"state": "stopped", "error": "x", "error_hash": 5},
    }.items():
        put(session, 1, **slot)
        assert seen(session, 'd2 $ s "a"\n\nsynth 1 "x"') == {1: state}
    put(session, 1, hash=5, error="x", error_hash=6)  # it fell back, and the version that failed is gone
    assert seen(session, "") == {1: "playing"}


async def test_the_most_urgent_of_several_markers(session):  # noqa: F811
    await know(session)
    both = f"{A}\n\n{B}"
    put(session, 1, hash=fnv1a(A), next=fnv1a(B))
    assert seen(session, both) == {1: "queued"}
    put(session, 1, hash=fnv1a(A))
    assert seen(session, both) == {1: "playing"}
    assert seen(session, both, rejected=[1]) == {1: "error"}
    put(session, 1, hash=fnv1a(A), muted=True)
    assert seen(session, both) == {1: "muted"}
    assert seen(session, both, rejected=[0]) == seen(session, both, rejected=[1]) == {1: "error"}


async def test_an_error_whose_version_was_edited_away(session):  # noqa: F811
    await know(session)
    put(session, 1, state="stopped", error="x", error_hash=5)
    assert seen(session, A) == {}  # as beside the code


async def test_marks_of_other_blocks_are_not_the_slots(session):  # noqa: F811
    await know(session, 4)
    text = 'synth 1 "x"\n\nsetcps 1\n\nwhat\n\nd9 $ s "a"'
    assert seen(session, text, rejected=range(4)) == {}


@pytest.mark.parametrize("count", [3, 16, 24])
async def test_the_slots_are_those_of_hello(session, count):  # noqa: F811
    await know(session, count)
    assert list(session.slot_states([], {})) == list(range(1, count + 1))


async def test_the_same_version_again_is_not_waited_for(session):  # noqa: F811
    await know(session)
    put(session, 1, hash=fnv1a(A), next=fnv1a(A))
    assert seen(session, A) == seen(session, "") == {1: "playing"}
    put(session, 1, hash=fnv1a(A), next=fnv1a(B))
    assert seen(session, "") == {1: "queued"}


async def test_nothing_is_claimed_before_the_status_is_known(session, fake, monkeypatch):  # noqa: F811
    """Every other way but an answer leaves all slots unknown, whatever is known of one; then it is asked again."""
    monkeypatch.setattr("tracker_live.session.STATUS_PAUSE", 0.01)
    assert session.slot_states([], {}) == {}
    answers, timeouts, gate = [err(code="busy"), RequestTimeout("late"), RequestTimeout("late")], [], asyncio.Event()
    request = session._request

    async def timed(command, *args, **kw):
        if command == "status":
            timeouts.append(kw.get("timeout"))
        return await request(command, *args, **kw)

    async def status(args, body):
        assert session.slot_states(split_blocks(A), {0: "error"}) == {}
        if answers:
            return answers.pop(0)
        await gate.wait()
        return ok({"slot": 1, "state": "playing", "hash": "1", "next": "0", "muted": 0}, cps=1)

    session._request = timed
    fake.handlers["status"] = status
    learning = asyncio.create_task(know(session))
    await until(lambda: fake.commands().count("status") == 4)
    put(session, 2)  # an event
    blocks = split_blocks('d2 $ s "a"')
    assert session.slot_states(blocks, {0: "error"}) == {} and session.markers(blocks) == {0: "edited"}
    assert (await session.hush()).ok  # nothing waits for it
    await asyncio.sleep(0.1)
    assert fake.commands().count("status") == 4  # one at a time
    assert timeouts == sorted(timeouts) and timeouts[0] < timeouts[-1] <= 10  # more patience with a slow device
    session.on_event(slot_event(2, hash=5))
    gate.set()
    await learning
    assert session.slot_states([], {}) == states(playing=[1, 2])
    await asyncio.sleep(0.05)
    assert fake.commands().count("status") == 4
    session.disconnected()
    assert session.slot_states(blocks, {0: "error"}) == {}


@pytest.mark.parametrize("how", ["disconnected", "another status"])
async def test_the_status_is_not_asked_for_longer_than_needed(session, fake, monkeypatch, how):  # noqa: F811
    monkeypatch.setattr("tracker_live.session.STATUS_PAUSE", 0.05)
    fake.handlers["status"] = lambda args, body: RequestTimeout("late")
    learning = asyncio.create_task(know(session))
    await until(lambda: fake.commands().count("status") == 2)
    if how == "disconnected":
        session.disconnected()
    else:
        fake.handlers["status"] = lambda args, body: ok(cps=1)
        await session._load_status()
    count = fake.commands().count("status")
    await asyncio.wait_for(learning, 1)
    assert fake.commands().count("status") == count


async def test_the_lists_are_used_although_there_is_no_status(session, fake):  # noqa: F811
    told = []
    session._on_change = lambda: told.append(bool(session.library.functions))
    fake.handlers["status"] = lambda args, body: RequestTimeout("late")
    fake.handlers["list"] = lambda args, body: ok({"name": args[0]})
    learning = asyncio.create_task(know(session))
    await until(lambda: True in told)
    assert not learning.done()
    learning.cancel()


# ---- on the screen ------------------------------------------------------------------------------


def slots(d):
    return d.app.screen_stack[0].query_one(SlotLine)


def drawn(d):
    """The line as it is on the screen, with its margin; "" if it isn't there."""
    line = slots(d)
    return d.screen()[line.region.y].rstrip() if line.display and line.region.height else ""


async def says(d, **names):
    count = d.app.session.limits["patterns"]
    await until(lambda: states_of(drawn(d)) == states(count, **names))
    agrees(d)


SET = 'd1 $ s "bd_01*8"\n\nd2 $ s "sn_01*8"\n\nd3 $ fats'


async def test_it_follows_what_is_done(desk):
    async with desk(text=SET, cursor=(0, 0), quick=True) as d:
        await says(d)
        assert drawn(d) == " " + " ".join(f"{n}·" for n in range(1, 17))
        assert d.screen().index(drawn(d).ljust(80)) == 24 - 3  # right above the message line
        await d.press("ctrl+a")
        await says(d, playing=[1, 2], error=[3])
        await d.press("ctrl+t")
        await says(d, muted=[1], playing=[2], error=[3])
        await d.press("ctrl+t")
        await says(d, playing=[1, 2], error=[3])
        await d.press("end", "space")
        await says(d, edited=[1], playing=[2], error=[3])
        d.write("")  # every block is deleted, and d1 and d2 play on
        await says(d, playing=[1, 2])
        await d.press("ctrl+k")
        await says(d)


async def test_a_version_that_waits(desk):
    async with desk(text='jumpIn 12 200 $ s "bd_01"') as d:
        await d.press("ctrl+e")
        await says(d, queued=[12])


async def test_no_tracker(tmp_path):
    async with alone(tmp_path, text=SET) as d:
        assert drawn(d) == f" {UNKNOWN}"
        await d.press("ctrl+e")
        await d.pilot.pause()
        assert drawn(d) == f" {UNKNOWN}"


async def test_the_cable_and_a_restart(desk):
    async with desk(text=SET, cursor=(0, 0), quick=True) as d:
        await d.press("ctrl+a")
        await says(d, playing=[1, 2], error=[3])
        place = slots(d).region, d.area.region
        os.kill(d.sim._process.pid, signal.SIGKILL)
        await until(lambda: "Looking for" in d.app.header_text)
        await until(lambda: drawn(d) == f" {UNKNOWN}")
        assert (slots(d).region, d.area.region) == place
        await until(lambda: "● tracker-sim" in d.app.header_text)
        await says(d, error=[3])  # restarted: nothing plays, and the mark in the code is still there
        assert (slots(d).region, d.area.region) == place


async def test_a_tracker_that_is_silent_after_hello(desk):
    """The line never shows a part of what plays."""
    async with desk(text='setcps 2\n\nd1 $ s "bd_01"\n\nd2 $ s "sn_01"\n\nd3 $ s "rim"', cursor=(4, 0)) as d:
        await d.press("ctrl+a")
        await says(d, playing=[1, 2, 3])
        pid, seen_lines, on_state = d.sim._process.pid, set(), d.app.link._on_state

        def freeze(state, fields):
            if state == "connected":
                os.kill(pid, signal.SIGSTOP)
            on_state(state, fields)

        d.app.link._on_state = freeze
        d.app.link._connection.lose("pulled out")
        await until(lambda: drawn(d) == f" {UNKNOWN}")
        await until(lambda: "● tracker-sim" in d.app.header_text)
        d.app.link._on_state = on_state
        await asyncio.sleep(2.4)
        os.kill(pid, signal.SIGCONT)
        await d.press("ctrl+e")
        await until(lambda: 2 in d.app.session.slots)

        def complete():
            seen_lines.add(drawn(d))
            return len(states_of(drawn(d))) == 16

        await until(complete)
        assert seen_lines - {f" {UNKNOWN}"} == {drawn(d)}
        await says(d, playing=[1, 2, 3])


def agrees(d):
    """The line and the markers beside the code, both as drawn."""
    app = d.app
    blocks, shown = app._evaluations.blocks, states_of(drawn(d))
    beside = {}
    words = {look.marker: name for name, look in STATES.items()}
    for row, (marker, _) in d.area._markers.items():
        block = next(b for b in blocks if d.area.offset_to_location(b.start)[0] == row)
        if block.kind == "pattern" and block.slot in shown:
            beside.setdefault(block.slot, set()).add(words[marker])
    assert len(shown) == 16
    for number, state in shown.items():
        slot = app.session.slots.get(number)
        if number in beside:
            assert state in beside[number], (number, state, beside)
        elif state:
            assert slot and not any(b.slot == number and b.kind == "pattern" for b in blocks), (number, state)
        if slot and slot.state != "stopped":
            assert state, number


@pytest.mark.parametrize("seed", range(6))
async def test_it_agrees_with_the_markers(desk, seed):
    rng = random.Random(seed)
    sounds = ['s "bd_01*8"', 's "sn_01*4"', 's "rim*2"', 's "clap"', "fats", 'n "c\'mni7" # s "syn1"', 's "bd_01" #']
    ways = ["d{}", "d{}", "d{}", "jumpIn {} 1", "jumpIn {} 200"]

    def some_block():
        return f"{rng.choice(ways).format(rng.randint(1, 6))} $ {rng.choice(sounds)}"

    async with desk(text='setcps 4\n\nd1 $ s "bd_01"\n\nd2 $ s "rim"') as d:
        for _ in range(60):
            rows = d.area.document.line_count
            match rng.randint(0, 9):
                case 0 | 1 | 2:
                    d.area.move_cursor((rng.randrange(rows), 0))
                    await d.press("ctrl+e")
                case 3:
                    await d.press("ctrl+a")
                case 4:
                    d.area.move_cursor((rng.randrange(rows), 0))
                    await d.press("ctrl+t")
                case 5:
                    if rng.random() < 0.4:
                        await d.press("ctrl+k")
                case 6:
                    d.area.move_cursor((rng.randrange(rows), 99))
                    await d.press(rng.choice(["space", "backspace", "ctrl+z"]))
                case 7:
                    row = rng.randrange(rows)
                    d.area.replace("", (row, 0), (row, 999))
                case _:
                    d.area.insert(f"\n\n{some_block()}\n\n", d.area.document.end)
            await d.pilot.pause(rng.choice([0, 0.01, 0.1]))
            if not d.app._refresh_due and d.app._evaluations.text == d.area.text:
                agrees(d)
        await d.settled()
        await d.pilot.pause()
        agrees(d)


async def test_it_is_drawn_only_when_it_changes(desk, monkeypatch):
    async with desk(text='d1 $ s "bd_01*8"') as d:
        await d.press("ctrl+e")
        await says(d, playing=[1])
        await until(lambda: d.lit(0))
        pictures, render = [], SlotLine.render
        monkeypatch.setattr(SlotLine, "render", lambda self: pictures.append(1) or render(self))
        await d.press("enter", "enter", *"-- some words")
        await until(lambda: d.lit(0) == "")
        await until(lambda: d.lit(0))
        d.app._on_session_change()
        await d.pilot.pause()
        assert not pictures
        await d.press("ctrl+k")
        await says(d)
        assert len(pictures) == 1


@pytest.mark.parametrize("size", [(80, 24), (40, 10), (20, 8)])
async def test_its_place(tmp_path, size):
    """One line between the text and the message line."""
    async with alone(tmp_path, text="a\n" * 50, size=size) as d:
        width, height = size
        r = slots(d).region
        assert (r.x, r.y, r.width, r.height) == (0, height - 3, width, 1)
        assert d.area.region.bottom == r.y and d.area.region.y == 1
        assert "^E Eval" in d.screen()[-1]


async def test_a_low_window_shows_text_instead(tmp_path):
    long = "x" * 200  # with a scrollbar below it
    async with alone(tmp_path, text=f"{long}\n" * 50, size=(40, 24)) as d:
        for height in (10, 8, 7, 6, 8, 5, 24, 7):
            await d.pilot.resize_terminal(40, height)
            await d.pilot.pause()
            assert bool(drawn(d)) == (height >= 8)
            rows = d.area.scrollable_content_region.height
            assert rows >= 1 or height < 7, height
            assert "^E Eval" in d.screen()[-1]
        await d.press("ctrl+g")  # and if the window changes while something is over the editor
        await d.pilot.resize_terminal(40, 24)
        await d.press("escape")
        await until(lambda: len(d.app.screen_stack) == 1)
        await d.pilot.pause()
        assert drawn(d) and slots(d).region.y == 21


async def test_it_takes_no_focus(tmp_path):
    async with alone(tmp_path, text="abc") as d:
        await d.pilot.click(SlotLine)
        await d.press("tab", "x")
        assert d.app.focused is d.area and d.area.text == "abc  x"
        assert not d.app.screen.get_selected_text()


@pytest.mark.parametrize("size", [(80, 24), (40, 10), (40, 8), (40, 7)])
async def test_the_popup_does_not_cover_it(tmp_path, size):
    async with alone(tmp_path, size=size) as d:
        give(d, library(*(f"bd_{i:02}" for i in range(20))))
        for above in range(size[1]):
            d.write("\n" * above)
            await d.press(*'s "b')
            await d.pilot.pause()
            line = slots(d).region
            assert region(d) is None or region(d).bottom < size[1] - 2 - line.height
            assert drawn(d) == (f" {UNKNOWN}" if size[1] >= 8 else "")


@pytest.mark.parametrize("size", [(80, 24), (40, 10), (40, 8), (40, 7)])
async def test_the_browser_leaves_it_in_sight(tmp_path, size):
    async with alone(tmp_path, size=size) as d:
        give(d, library())
        await d.press("ctrl+p")
        await until(lambda: len(d.app.screen_stack) > 1 and "Insert:" in d.screen()[2])
        await d.pilot.pause()
        assert d.app.screen._names.region.height >= 1 and "›bd_01" in d.screen()[3]
        under = d.app.screen_stack[0]._compositor.render_strips(d.app.size)
        box = d.app.screen._names.parent.region
        assert box.bottom + 1 == size[1] - 2 + (0 if size[1] >= 8 else 1)
        if size[1] >= 8:
            assert UNKNOWN in "".join(s.text for s in under[box.bottom])
            assert UNKNOWN in d.screen()[box.bottom]
        for height in (24, 7, 10):
            await d.pilot.resize_terminal(40, height)
            await d.pilot.pause()
            assert d.app.screen._names.parent.region.bottom == height - (3 if height >= 8 else 2)


@pytest.mark.parametrize("keys, asks", [("ctrl+f", "Find:"), ("ctrl+o", "Save as:"), ("ctrl+x", "Save")])
async def test_a_prompt_leaves_it_in_sight(tmp_path, keys, asks):
    async with alone(tmp_path, text="abc", size=(40, 10)) as d:
        await d.press(keys)
        await d.asked(asks)
        assert UNKNOWN in d.screen()[-3] and asks in d.screen()[-2] and "^E Eval" in d.screen()[-1]


async def test_the_help_explains_the_signs_in_one_line(tmp_path):
    async with alone(tmp_path) as d:
        await d.press("ctrl+g")
        await until(lambda: "^E" in "\n".join(d.screen()))
        words = [f"{sign} {name or 'nothing'}" for name, sign in SIGNS.items()]
        assert any(all(word in line for word in words) for line in d.screen())


async def test_its_colours(desk):
    async with desk(text=SET, cursor=(0, 0), quick=True) as d:
        await d.press("ctrl+a")
        await says(d, playing=[1, 2], error=[3])
        y = slots(d).region.y
        looks = [cell(d, x, y) for x in range(1, 12)]
        green, red, none = (((), (colour, "default")) for colour in (2, 1, "default"))
        assert looks == [green, green, none, green, green, none, red, red, none, none, none]


@pytest.mark.faults("injected")
async def test_a_fault_in_the_markers_leaves_the_slots_unknown(desk, monkeypatch):
    def boom(*args, **kw):
        raise RuntimeError("injected")

    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
        await d.press("ctrl+e")
        await says(d, playing=[1])
        monkeypatch.setattr(d.app.session, "markers", boom)
        await d.press("enter", *"abc")
        await until(lambda: drawn(d) == f" {UNKNOWN}")
        assert d.area.text.endswith("\nabc")
        monkeypatch.undo()
        await d.press("ctrl+k")
        await says(d)


@pytest.mark.faults("injected")
@pytest.mark.parametrize("where", ["states", "show", "render"])
async def test_a_fault_in_it_stops_nothing(desk, monkeypatch, where):
    def boom(*args, **kw):
        raise RuntimeError("injected")

    async with desk(text='d1 $ s "bd_01*8"', quick=True) as d:
        holder, name = {
            "states": (d.app.session, "slot_states"),
            "show": (slots(d), "show"),
            "render": (module, "slot_line"),
        }[where]
        monkeypatch.setattr(holder, name, boom)
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "▶ playing")
        await d.press("enter", "enter", *"abc")
        assert d.area.text.endswith("\n\nabc")
        await until(lambda: not states_of(drawn(d)) or where == "show")
        await d.press("ctrl+k")
        await until(lambda: d.marker(0) == "")
        assert d.app.is_running
        monkeypatch.undo()
        d.area.move_cursor((0, 0))
        await d.press("ctrl+e")
        await says(d, playing=[1])
