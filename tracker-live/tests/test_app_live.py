# SPDX-License-Identifier: GPL-3.0-or-later
"""What makes it feel live: lit steps, loading synths and evaluating all, with the real simulator."""

import asyncio
import os
import signal
from statistics import median

import pytest
from desk import alone, until
from test_slot_line import drawn, states_of

from tracker_live.session import LIVE_OFF, Library
from tracker_live.ui.app import USB_MODE
from tracker_live.ui.code_area import FLASH_ERROR_STYLE, FLASH_OK_STYLE

TWO = 'd1 $ s "bd_01 sn_01"'
LONG = 'setcps 0.25\n\nd1 $ n "0" # s "syn1"'  # one note for the four seconds of a cycle
NOTE = "0syn1"  # what is lit of it
SET = """setcps 2

synth 4 "acid"

synth 5 "deep_tom"

d1 $ s "bd_01*4"

d2 $ n "0*4" # s "acid"

d3 $ n "0*4" # s "deep_tom"
"""


async def long_note(d):
    """Plays LONG, and returns when its note is lit: the device's time when the note ends."""
    await d.press("ctrl+a")
    await until(lambda: d.lit(2) == NOTE)
    return d.notes(1)[-1] + 4000


# ---- lit steps ---------------------------------------------------------------------------------


@pytest.mark.xdist_group("time")
async def test_each_word_is_lit_when_it_sounds(desk):
    async with desk(text="setcps 1\n\n" + TWO) as d:
        asked = asyncio.get_running_loop().time() * 1000
        ahead = await d.now() - asked  # the device's clock of ours; if anything, this is too much
        await d.press("ctrl+a")
        seen = []  # (device time, word) when the lit text changes

        def look():
            word = d.lit(2)
            if word != (seen[-1][1] if seen else ""):
                seen.append((asyncio.get_running_loop().time() * 1000 + ahead, word))
            return len(seen) >= 24

        await until(look, 30)
        words = [word for _, word in seen]
        assert set(words) == {"bd_01", "sn_01", ""}
        lit = [(at, word) for at, word in seen if word]
        assert all(a[1] != b[1] for a, b in zip(lit, lit[1:]))  # in turn
        notes = d.notes(1)
        late = [at - max(n for n in notes if n <= at + 20) for at, _ in lit]
        assert median(late) < 100, late


async def test_lighting_follows_the_text(desk):
    async with desk(text=LONG) as d:
        ends = await long_note(d)
        d.area.insert("-- above\n\n", (0, 0))
        await until(lambda: d.lit(4) == NOTE)
        assert d.lit(2) == ""
        d.area.insert(" ", (2, 11))  # another block
        await d.pilot.pause()
        assert d.lit(4) == NOTE
        d.area.insert(" ", (4, 5))  # its own
        await until(lambda: d.lit(4) == "")
        assert await d.now() < ends, "the note was over before the test got here"
        await until(lambda: d.marker(4) == "● edited")
        d.area.move_cursor((4, 0))
        await d.press("ctrl+e")
        await until(lambda: d.lit(4) == NOTE)
        assert d.marker(4) == "▶ playing"


async def test_the_old_version_is_lit_only_where_its_text_is_shown(desk):
    old = 'd1 $ s "bd_01*8"'
    async with desk(text=f"{old}\n\njumpIn 1 200 $ s \"sn_01*8\"", cursor=(0, 0)) as d:
        await d.press("ctrl+e")
        await until(lambda: d.lit(0) == "bd_01")
        d.area.move_cursor((2, 0))
        await d.press("ctrl+e")
        await until(lambda: d.marker(2) == "… queued")
        for _ in range(3):
            await until(lambda: d.lit(0) == "")
            await until(lambda: d.lit(0) == "bd_01")
            assert d.lit(2) == ""


@pytest.mark.parametrize("key", ["ctrl+t", "ctrl+k", "cable"])
async def test_the_light_goes_out_at_once(desk, key):
    async with desk(text=LONG) as d:
        ends = await long_note(d)
        if key == "cable":
            before = asyncio.get_running_loop().time()
            left = ends - await d.now()
            os.kill(d.sim._process.pid, signal.SIGKILL)
            await until(lambda: d.lit(2) == "")
            assert (asyncio.get_running_loop().time() - before) * 1000 < left
        else:
            await d.press(key)
            await until(lambda: d.lit(2) == "")
            assert await d.now() < ends
        await until(lambda: d.app._lit_timer is None)


async def test_words_light_up_again_after_a_reconnect(desk):
    async with desk(text=TWO) as d:
        os.kill(d.sim._process.pid, signal.SIGKILL)
        await until(lambda: "○ Looking for a Tracker…" in d.app.header_text)
        await until(lambda: "● tracker-sim" in d.app.header_text)
        await d.press("ctrl+e")
        await until(lambda: d.lit(0) == "bd_01")


# ---- synths ------------------------------------------------------------------------------------


async def test_a_synth_loads_with_feedback(desk):
    async with desk(text='synth 4 "Acid"') as d:
        said = d.messages()
        await d.press("ctrl+e")
        await d.says("synth 4: loading…")
        await d.says("synth 4: acid, 4 voices")
        assert said == ["synth 4: loading…", "synth 4: acid, 4 voices"]
        d.write('synth 4 "rubber_bass" 1')
        await d.press("ctrl+e")
        await d.says("synth 4: rubber_bass, 1 voice")


async def test_a_synth_that_cannot_be_loaded(desk):
    async with desk("--fail-load", "acid", text='synth 4 "nosuch"') as d:
        await d.press("ctrl+e")
        await d.says("synth 4: no patch 'nosuch'")
        assert d.marker(0) == "error"
        d.write('synth 4 "acid"')
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "error")
        assert d.app.status_text.startswith("synth 4: ") and "acid" in d.app.status_text


async def test_pressed_again_while_it_loads_it_loads_again_afterwards(desk):
    async with desk(text='synth 4 "acid"') as d:
        sent, said = d.count_requests(), d.messages()
        await d.press("ctrl+e", "ctrl+e", "ctrl+e")
        await d.says("synth 4: acid, 4 voices")
        assert [s[0] for s in sent] == ["synth", "synth"]
        assert said == ["synth 4: loading…"] * 2 + ["synth 4: acid, 4 voices"]


# ---- evaluate all ------------------------------------------------------------------------------


async def test_evaluate_all_plays_the_whole_set(desk):
    async with desk(text=SET, cursor=(3, 0)) as d:
        sent, said, flashes = d.count_requests(), d.messages(), []
        flash = d.area.flash
        d.area.flash = lambda *args: (flashes.append(args[:3]), flash(*args))
        await d.press("ctrl+a")
        await until(lambda: 'Loading synth 4: acid…' in said)
        await d.says("All: 3 patterns, 2 synths loaded")
        assert [s[0] for s in sent] == ["eval", "synth", "synth", "eval", "eval", "eval"]
        assert len(flashes) == 6 and all(ok for _, _, ok in flashes)
        for slot in (1, 2, 3):
            await d.goes_on(slot)
        await until(lambda: [d.marker(y) for y in (6, 8, 10)] == ["▶ playing"] * 3)
        assert "2 cps" in d.app.header_text and d.area.cursor_location == (3, 0)
        sent.clear()
        await d.press("ctrl+a")
        await d.says("All: 3 patterns")
        assert [s[0] for s in sent] == ["eval"] * 4


async def test_a_patch_that_fails_does_not_keep_the_patterns_from_playing(desk):
    async with desk("--fail-load", "acid", text=SET, cursor=(8, 3)) as d:
        await d.press("ctrl+a")
        await until(lambda: d.app.status_text.startswith("synth 4: ") and "acid" in d.app.status_text)
        assert "more problem" not in d.app.status_text
        await d.goes_on(1)
        await d.goes_on(3)
        assert d.marker(2) == "error" and d.marker(4) == ""
        assert d.area.cursor_location == (8, 3)


async def test_several_mistakes_are_counted_and_each_is_marked(desk):
    text = 'synth 4 "nosuch"\n\nd1 $ s "bd_01*4"\n\nd2 $ s "bd_01" # fats 3\n\nwhat is this\n\n-- here'
    async with desk(text=text) as d:
        flashes, flash = [], d.area.flash
        d.area.flash = lambda *args: (flashes.append(args[:3]), flash(*args), d.area._flash_timer.pause())
        await d.press("ctrl+a")
        await d.says("synth 4: no patch 'nosuch' · 2 more problems")
        assert [d.marker(y) for y in (0, 4, 6)] == ["error"] * 3
        assert d.area.cursor_location == (8, 7)
        assert sorted(ok for _, _, ok in flashes) == [False, False, False, True]
        assert d.styled(FLASH_OK_STYLE, 2) == 'd1 $ s "bd_01*4"'
        assert d.styled(FLASH_ERROR_STYLE, 6) == "what is this"
        await d.goes_on(1)


@pytest.mark.parametrize("text", ["", "-- only a comment\n", "hush"])
async def test_nothing_to_evaluate(tmp_path, text):
    async with alone(tmp_path, text=text) as d:
        await d.press("ctrl+a")
        assert d.app.status_text == "Nothing to evaluate here"


@pytest.mark.parametrize("text, says", [
    ('d1 $ s "bd_01"\n\nwhat is this', "Not connected to a Tracker"),
    ("what is this", "Not a statement the Tracker understands"),
])  # fmt: skip
async def test_evaluate_all_that_ends_at_once(tmp_path, text, says):
    """Without a Tracker there is nothing to wait for."""
    async with alone(tmp_path, text=text) as d:
        for _ in range(2):
            said = d.messages()
            await d.press("ctrl+a")
            assert said == ["Evaluating all…", says]


async def test_hush_cancels_the_rest(desk):
    async with desk("--load-time", "1000", text=SET) as d:
        sent = d.count_requests()
        await d.press("ctrl+a")
        await d.says("Loading synth 4: acid…")
        await d.press("ctrl+a", "ctrl+k")
        await d.says("hush ok")
        synths = d.app.session.library
        await until(lambda: {"4", "5"} <= {s["slot"] for s in synths.synths})
        await until(lambda: d.app._evaluations._all is None)
        await d.pilot.pause()
        assert [s[0] for s in sent] == ["eval", "synth", "synth", "hush"]
        assert d.app.status_text == "hush ok"
        assert all(slot.state == "stopped" for slot in d.app.session.slots.values())


async def test_mute_and_a_newer_version_during_evaluate_all(desk):
    async with desk("--load-time", "1000", text=SET, cursor=(6, 0)) as d:
        await d.press("ctrl+a")
        await d.says("Loading synth 4: acid…")
        await d.press("ctrl+t")
        await d.says("d1 muted")
        await d.press("ctrl+t")
        await d.says("d1 unmuted")
        d.area.replace("sn_01", (6, 8), (6, 13))
        await d.press("ctrl+e")
        await d.says("d1 ok")
        await d.says("All: 2 patterns, 2 synths loaded")
        await until(lambda: [d.marker(y) for y in (6, 8, 10)] == ["▶ playing"] * 3)


async def test_losing_the_tracker_ends_it(desk):
    async with desk("--load-time", "5000", text=SET) as d:
        sent = d.count_requests()
        await d.press("ctrl+a")
        await d.says("Loading synth 4: acid…")
        os.kill(d.sim._process.pid, signal.SIGKILL)
        await d.says("Not connected to a Tracker")
        await until(lambda: "● tracker-sim" in d.app.header_text and d.app.session.cps)
        assert [s[0] for s in sent if s[0] in ("eval", "synth")] == ["eval", "synth", "synth"]
        assert d.app.status_text == "Not connected to a Tracker"
        assert [d.marker(y) for y in (2, 4, 6, 8, 10)] == [""] * 5


async def test_many_mistakes_do_not_hold_up_the_editor(tmp_path):
    async with alone(tmp_path, text="\n\n".join(f"word {i}" for i in range(300))) as d:
        refreshed, refresh = [], d.app._refresh_marks
        d.app._refresh_marks = lambda: (refreshed.append(1), refresh())
        await d.press("ctrl+a")
        await d.says("Not a statement the Tracker understands · 299 more problems")
        await until(lambda: refreshed)
        await d.pilot.pause()
        assert len(d.area._markers) == 300 and len(refreshed) < 10


async def test_indented_synth_lines(desk):
    text = '  synth 4 "acid"\n\n  synth 5 "deep_tom"\n\nd1 $ s "bd_01"'
    async with desk(text=text, cursor=(0, 0)) as d:
        await d.press("ctrl+a")
        await d.says("All: 1 pattern, 2 synths loaded")
        sent = d.count_requests()
        await d.press("ctrl+e", "ctrl+e")
        d.area.move_cursor((2, 0))
        await d.press("ctrl+e")
        await until(lambda: [s[1] for s in sent] == [4, 5, 4])  # 5 doesn't wait for 4
        await d.says("synth 4: acid, 4 voices")


async def test_the_error_of_a_block_evaluated_meanwhile_stays_on_the_line(desk):
    async with desk("--load-time", "1000", text=SET, cursor=(6, 0)) as d:
        await d.press("ctrl+a")
        await d.says("Loading synth 4: acid…")
        d.area.replace("xx ", (6, 3), (6, 5))
        await d.press("ctrl+e")
        await until(lambda: "'xx'" in d.app.status_text)
        error, said = d.app.status_text, d.messages()
        await d.goes_on(3)
        await until(lambda: d.app._evaluations._all is None)
        assert d.app.status_text == error and said == []
        await d.press("ctrl+a")  # a new press is to be seen, whatever was there
        assert said[0] == "Evaluating all…"
        await until(lambda: d.app._evaluations._all is None)
        assert d.app.status_text == error


async def test_nothing_is_said_if_newer_blocks_took_every_slot(desk):
    old, new = 'd1 $ s "bd_01"', 'd1 $ s "sn_01"'
    async with desk(text=old) as d:
        gate, said = d.hold_replies(), d.messages()
        await d.press("ctrl+e", "ctrl+a")
        d.write(new)
        await d.press("ctrl+e")
        gate.set()
        await d.says("d1 ok")
        await until(lambda: d.app._evaluations._all is None)
        assert said == ["Evaluating all…", "d1 ok"]


async def test_all_after_a_hush_shows_at_once_that_it_is_waiting(desk):
    async with desk("--load-time", "1500", text=SET) as d:
        await d.press("ctrl+a")
        await d.says("Loading synth 4: acid…")
        await d.press("ctrl+k")
        await d.says("hush ok")
        await d.press("ctrl+a")
        assert d.app.status_text == "Evaluating all…" and d.app._evaluations._all.hushed
        await d.says("All: 3 patterns")


async def test_a_long_first_mistake_leaves_room_for_the_count(desk):
    async with desk(text="synth four\n\nsynth five") as d:
        await d.press("ctrl+a")
        await until(lambda: d.app.status_text.endswith("… · 1 more problem"))
        assert len(d.app.status_text) <= 78


# ---- a Tracker that does not answer at first ------------------------------------------------------


async def test_names_are_offered_although_the_first_lists_got_no_answer(desk):
    async with desk(text="", connected=False) as d:
        pid, on_state = d.sim._process.pid, d.app.link._on_state

        def freeze(state, fields):
            if state == "connected":
                os.kill(pid, signal.SIGSTOP)
            on_state(state, fields)

        d.app.link._on_state = freeze
        if d.app.link._connection:  # it was faster
            d.app.link._connection.lose("pulled out")
        d.app.session.library = Library()
        await until(lambda: "● tracker-sim" in d.app.header_text and d.app.link._connection)
        d.app.link._on_state = on_state
        await asyncio.sleep(2.4)
        library = d.app.session.library
        assert not (library.functions or library.patches or library.instruments)
        os.kill(pid, signal.SIGCONT)
        await until(lambda: library.functions and library.patches and library.instruments, 30)
        await d.press(*"d1 ", "dollar_sign", *" fas")
        await until(lambda: any("fastGap" in line for line in d.screen()))


# ---- a Tracker+ ------------------------------------------------------------------------------------

PLUS = "--tracker-plus"


async def test_the_header_shows_the_transport(desk):
    async with desk(PLUS, text=TWO) as d:
        await until(lambda: d.app.header_text.endswith("● tracker-sim  0.5 cps  ■"))
        await d.press("ctrl+e")
        await until(lambda: d.marker(0) == "… queued" and drawn(d).startswith(" 1… 2·"))
        d.control("play")
        await until(lambda: d.app.header_text.endswith("0.5 cps  ▶") and d.marker(0) == "▶ playing")
        await until(lambda: d.lit(0))
        assert "▶" in d.screen()[0]
        d.control("stop")
        await until(lambda: d.app.header_text.endswith("0.5 cps  ■"))
        await until(lambda: d.marker(0) == "… queued" and d.lit(0) == "")


async def test_tracks_that_the_project_does_not_have(desk):
    async with desk(PLUS) as d:
        await until(lambda: drawn(d).endswith("8· 9× 10× 11× 12× 13× 14× 15× 16×"))
        d.control("tracks 16")
        await until(lambda: len(states_of(drawn(d))) == 16)
        d.control("voices 1 6")
        await until(lambda: d.app.session.library.synths[0]["voices"] == "6")


async def test_a_synth_of_the_project_cannot_be_loaded(desk):
    async with desk(PLUS, text='synth 4 "acid"') as d:
        await d.press("ctrl+e")
        await d.says("Live mode plays the project's synths; set them up on the Tracker.")
        assert d.marker(0) == "error"


async def test_an_overload_is_shown(desk):
    async with desk(PLUS) as d:
        d.control("overload")
        await d.says("the Tracker silenced its synths for a moment: they took too long")


async def test_live_off_and_on(desk):
    async with desk(PLUS, text=TWO) as d:
        await d.press("ctrl+e")
        d.control("play")
        await until(lambda: d.lit(0))
        d.control("live off")
        await d.says(LIVE_OFF)
        await until(lambda: f"● {LIVE_OFF}" in d.app.header_text and d.marker(0) == "")
        d.app._show("")
        await d.press("ctrl+e")
        await d.says(LIVE_OFF)
        assert d.marker(0) == ""  # nothing is wrong with the block
        await d.press("ctrl+a")
        await until(lambda: d.app._evaluations._all is None and d.app.status_text == LIVE_OFF)
        d.control("live on")
        await d.says("")
        await until(lambda: "● tracker-sim  0.5 cps" in d.app.header_text and d.app.session.status_known)
        await d.press("ctrl+e")
        await until(lambda: d.lit(0))  # asked for again


async def test_live_is_off_when_the_editor_connects(desk):
    async with desk(PLUS, text=TWO, connected=False) as d:
        d.control("live off")
        if d.app.link._connection:  # it was faster
            d.app.link._connection.lose("pulled out")
        await until(lambda: f"● {LIVE_OFF}" in d.app.header_text)
        await d.says(LIVE_OFF)
        d.control("live on")
        await until(lambda: "● tracker-sim" in d.app.header_text and d.app.session.library.functions)
        assert d.app.status_text == ""


async def test_the_mod_is_off_in_config(desk):
    async with desk(PLUS, text=TWO, connected=False) as d:
        d.control("mod off")
        if d.app.link._connection:
            d.app.link._connection.lose("pulled out")
        await until(lambda: f"○ {LIVE_OFF}" in d.app.header_text)
        await d.says(LIVE_OFF)
        d.app._show("")
        await d.press("ctrl+e")
        await d.says(LIVE_OFF)
        d.control("mod on")
        await until(lambda: "● tracker-sim" in d.app.header_text)
        await d.says("")


async def test_bye(desk):
    async with desk(PLUS, text=TWO) as d:
        d.control("usb-reset")
        await d.says(USB_MODE)
        await until(lambda: "○ Looking for a Tracker…" in d.app.header_text)
        await until(lambda: "● tracker-sim" in d.app.header_text)
        assert d.app.status_text == ""
        d.control("play")
        await d.press("ctrl+e")
        await until(lambda: d.lit(0))
