# SPDX-License-Identifier: GPL-3.0-or-later
"""The completion popup and the library browser, as they are drawn and as the keys work in them."""

import asyncio
import os
import signal
import time
from random import Random
from statistics import median

import pytest
from desk import alone, until
from rich.cells import cell_len
from textual import events

from tracker_live.recovery import Recovery
from tracker_live.protocol import parse_line
from tracker_live.session import Library

PATCHES = [
    {"engine": "FAT", "patch": "Glass Pad", "name": "glass_pad", "voices": "8"},
    {"engine": "VAP", "patch": "Glass Pad", "name": "glass_pad", "voices": "6"},
    {"engine": "ACD", "patch": "Acid", "name": "acid", "voices": "4"},
]


def library(*instruments, patches=PATCHES):
    return Library(
        instruments=[{"name": name} for name in instruments or ("bd_01", "bd_02", "sn_01", "kick")],
        synths=[{"slot": "2", "engine": "ACD", "patch": "Acid", "name": "acid", "voices": "4"}],
        patches=list(patches),
        functions=[
            {"name": "fast", "kind": "fn", "sig": "Pat Time -> Pat a -> Pat a"},
            {"name": "fastGap", "kind": "fn", "sig": "Pat Time -> Pat a -> Pat a"},
        ],
    )


def give(d, lib):
    """As if the Tracker had sent these lists."""
    ours = d.app.session.library
    ours.instruments, ours.synths, ours.patches, ours.functions = (
        lib.instruments, lib.synths, lib.patches, lib.functions,
    )
    d.app._on_session_change()


def burst(d, *keys):
    """As a terminal sends them all at once."""
    for key in keys:
        d.app.post_message(events.Key(key, key if len(key) == 1 else None))


def region(d):
    """Where the popup is drawn, or None."""
    for widget in d.app.screen_stack[0].query("CompletionPopup"):
        if widget.display and widget.region.area:
            return widget.region
    return None


def popup(d):
    """The rows of the popup, as drawn; [] if there is none."""
    if not (r := region(d)):
        return []
    strips = d.app.screen_stack[0]._compositor.render_strips(d.app.size)
    return ["".join(s.text for s in strips[y].crop(r.x, r.right)) for y in range(r.y, r.bottom)]


def names(d):
    return [row.lstrip("›").split()[0] for row in popup(d)]


def chosen(d):
    """The name in the popup that Tab would take, which looks different."""
    if not (r := region(d)):
        return None
    strips = d.app.screen_stack[0]._compositor.render_strips(d.app.size)
    [found] = [i for i in range(r.height) if list(strips[r.y + i].crop(r.x, r.x + 1))[0].style.bold]
    return names(d)[found]


@pytest.fixture
async def d(tmp_path):
    async with alone(tmp_path) as d:
        give(d, library())
        await d.pilot.pause()
        yield d


# ---- the popup ---------------------------------------------------------------------------------


async def test_typing_opens_it_and_tab_completes(d):
    await d.press(*'d1 $ s "bd')
    assert names(d) == ["bd_01", "bd_02"] and "instrument" in popup(d)[0] and chosen(d) == "bd_01"
    r, cursor = region(d), d.area.cursor_screen_offset
    assert r.y == cursor.y + 1
    assert r.x + popup(d)[0].index("bd_01") == cursor.x - 2  # under the word
    await d.press("tab")
    assert d.area.text == 'd1 $ s "bd_01' and not popup(d)
    await d.press("*")
    assert d.area.text == 'd1 $ s "bd_01*' and d.app.focused is d.area
    await d.press("ctrl+z", "ctrl+z")
    assert d.area.text == 'd1 $ s "bd' and d.area.cursor_location == (0, 10)
    await d.press("ctrl+y")
    assert d.area.text == 'd1 $ s "bd_01' and not popup(d)


async def test_functions_and_patches(d):
    await d.press(*"d1 $ fa")
    assert names(d) == ["fast", "fastGap"] and "Pat Time -> Pat a" in popup(d)[0]
    d.write("")
    await d.press(*'synth 4 "gl')
    assert names(d) == ["fat/glass_pad", "vap/glass_pad"] and "FAT · Glass Pad" in popup(d)[0]


async def test_tab_replaces_the_whole_name(d):
    d.write('d1 $ s "b_01*4 sn"', (0, 9))
    await d.press("d")
    assert names(d) == ["bd_01", "bd_02"]
    await d.press("down", "tab")
    assert d.area.text == 'd1 $ s "bd_02*4 sn"' and d.area.cursor_location == (0, 13)
    await d.press("ctrl+z")
    assert d.area.text == 'd1 $ s "bd_01*4 sn"' and d.area.cursor_location == (0, 10)


async def test_escape_closes_it_until_the_next_word(d):
    await d.press(*'d1 $ s "b')
    assert popup(d)
    await d.press("escape")
    assert not popup(d)
    await d.press("d", "x", "backspace", "_")
    assert not popup(d)
    await d.press("tab")
    assert d.area.text == 'd1 $ s "bd_  '
    await d.press("s")
    assert names(d)[0] == "sn_01"


async def test_up_and_down(d):
    d.write("one\n\nthree", (1, 0))
    await d.press("down", "up", "up")
    assert d.area.cursor_location == (0, 0)
    await d.press("down", *'  # s "bd')
    place = d.area.cursor_location
    assert chosen(d) == "bd_01"
    await d.press("down")
    assert chosen(d) == "bd_02"
    await d.press("down")
    assert chosen(d) == "bd_01"
    await d.press("up")
    assert chosen(d) == "bd_02" and d.area.cursor_location == place
    await d.press("tab", "up")
    assert d.area.cursor_location[0] == 0 and "bd_02" in d.area.text


async def test_a_long_list_moves_along(d):
    give(d, library(*(f"x{i:02}" for i in range(30))))
    await d.press(*'d1 $ s "x')
    assert names(d) == [f"x{i:02}" for i in range(8)]
    await d.press(*["down"] * 10)
    assert chosen(d) == "x10" and len(names(d)) == 8
    await d.press("tab")
    assert d.area.text == 'd1 $ s "x10'


async def test_enter_is_a_new_line(d):
    await d.press(*'d1 $ s "bd')
    assert popup(d)
    await d.press("enter")
    assert d.area.text == 'd1 $ s "bd\n' and not popup(d)


async def test_tab_without_it_is_two_spaces(d):
    await d.press("tab", "x", "tab", "y")
    assert d.area.text == "  x  y"
    await d.press(*" # fast")  # longer names are left
    await d.press("escape", "tab", "z")
    assert d.area.text == "  x  y # fast  z"


async def test_a_name_that_is_complete_offers_nothing(d):
    await d.press(*'d1 $ s "kick')
    assert not popup(d)
    await d.press("tab")
    assert d.area.text == 'd1 $ s "kick  '


@pytest.mark.parametrize(
    "key", ["home", "left left", "ctrl+left ctrl+left", "pageup", "shift+left", "ctrl+u", "ctrl+w", "ctrl+z"]
)
async def test_it_closes_when_the_cursor_leaves_the_word(d, key):
    d.write('\nd1 $ s "bd"', (1, 10))
    await d.press("_")
    assert popup(d)
    await d.press(*key.split())
    if key.startswith("left"):
        assert popup(d)  # still behind the b
        await d.press("left")
    assert not popup(d)
    before = d.area.text
    await d.press("right")
    assert not popup(d) and d.area.text == before


async def test_a_click_elsewhere_closes_it_and_one_on_it_does_no_harm(d):
    d.write("x" * 30 + "\n\n", (2, 0))
    await d.press(*"  # fa")
    r = region(d)
    await d.pilot.click(offset=(r.x + 2, r.y))
    await d.press("s")
    assert d.area.text.endswith("# fas") and popup(d)
    await d.pilot.click(offset=(20, 2))
    assert not popup(d) and d.area.cursor_location[0] == 0


async def test_backspace_goes_on_with_the_word(d):
    await d.press(*'d1 $ s "sn')
    await d.press("backspace")
    assert names(d)[0] == "sn_01"
    await d.press("backspace")  # nothing typed
    assert not popup(d)
    await d.press(*"bdx")
    assert not popup(d)
    await d.press("backspace")  # only typing opens it
    assert not popup(d)


async def test_only_typing_opens_it(tmp_path, clipboard):
    path = tmp_path / "a.tidal"
    path.write_text('d1 $ s "bd')
    lost = Recovery(tmp_path / "state" / "recovery")
    lost.write(path, 'd1 $ s "sn')
    lost.close()
    clipboard.write_text('d1 $ s "bd')
    async with alone(tmp_path, path) as d:
        give(d, library())
        await d.asked("Recover")
        await d.press("y")
        await until(lambda: d.area.text == 'd1 $ s "sn')
        assert not popup(d)
        for how in ("paste", "ctrl+v"):
            d.write("")
            d.app.post_message(events.Paste('d1 $ s "bd')) if how == "paste" else await d.press("ctrl+v")
            await until(lambda: d.area.text == 'd1 $ s "bd')
            await d.pilot.pause()
            assert not popup(d)
        await d.press("_", "ctrl+z")
        assert d.area.text == 'd1 $ s "bd' and not popup(d)
        await d.press("ctrl+y")
        assert d.area.text == 'd1 $ s "bd_' and not popup(d)
        d.area.move_cursor((0, 9))
        await d.press("right")
        assert not popup(d)


async def test_a_paste_closes_it(d):
    await d.press(*'d1 $ s "b')
    assert popup(d)
    d.app.post_message(events.Paste("d"))
    await until(lambda: d.area.text.endswith("bd"))
    await d.pilot.pause()
    assert not popup(d)


async def test_keys_that_come_at_once_count_in_order(d):
    burst(d, *'d1 $ s "bd', "down", "tab", *" sn", "tab", *' bd"', "enter", "x")
    await until(lambda: d.area.text == 'd1 $ s "bd_02 sn_01 bd"\nx')


@pytest.mark.parametrize("size", [(80, 24), (40, 10), (40, 8), (20, 8)])
@pytest.mark.parametrize("place", ["top", "bottom", "right", "bottom right"])
async def test_it_stays_on_the_screen(tmp_path, size, place):
    async with alone(tmp_path, size=size) as d:
        give(d, library(*(f"bd_{i:02}_abcdefghi" for i in range(30))))
        area = d.area.content_region
        above = "\n" * (area.height - 1) if "bottom" in place else ""
        d.write(above + " " * (size[0] if "right" in place else 0) + '  # s "')
        await d.press("b")
        await until(lambda: popup(d) and area.contains_region(region(d)))
        cursor = d.area.cursor_screen_offset
        assert area.y <= cursor.y < area.bottom and cursor.y not in range(region(d).y, region(d).bottom)
        assert len(popup(d)) == min(8, max(cursor.y - area.y, area.bottom - cursor.y - 1))
        assert all(name.startswith("bd_") for name in names(d))
        await d.press("d", "tab")
        assert d.area.text.endswith('s "bd_00_abcdefghi')


async def test_it_moves_with_the_window_and_closes_when_the_word_is_out_of_sight(d):
    d.write("\n" * 10 + '  # s "' + "\n" * 100, (10, 7))
    await d.press("b")
    await d.pilot.resize_terminal(50, 12)
    await until(lambda: popup(d) and d.area.content_region.contains_region(region(d)))
    cursor = d.area.cursor_screen_offset
    assert cursor.y in (region(d).y - 1, region(d).bottom)
    d.area.scroll_to(y=60, animate=False)
    await until(lambda: not popup(d))
    await d.press("tab")
    assert '# s "b  \n' in d.area.text


async def test_names_are_plain_text(d):
    odd = ["b[red]x[/]", "b]]", "b鼓鼓鼓", "b\x1b[2Jx\ty\nz\u202e"]
    lines = [b'@1 item name="' + name.replace("\n", "\\n").encode() + b'"' for name in odd]
    give(d, library(*(parse_line(line).fields["name"] for line in lines)))  # which makes them fit to be drawn
    await d.press(*'d1 $ s "b')
    rows = popup(d)
    assert len(rows) == 4 and len({cell_len(row) for row in rows}) == 1
    assert len({cell_len(row[: row.index("instrument")]) for row in rows}) == 1
    assert "b[red]x[/]" in rows[0] and "b鼓鼓鼓" in rows[2] and "b?[2Jx y z\ufffd" in rows[3]


async def test_the_library_changes_while_it_is_open(d):
    await d.press(*'d1 $ s "b', "down")
    assert chosen(d) == "bd_02"
    give(d, library("bass", "bd_02", "bongo"))
    await until(lambda: names(d) == ["bass", "bd_02", "bongo"])
    assert chosen(d) == "bd_02"
    ours = d.app.session.library
    ours.instruments = [{"name": "bell"}]  # the screen doesn't know yet
    await d.press("tab")
    assert d.area.text == 'd1 $ s "b' and names(d) == ["bell"]  # nobody has seen that name
    await d.press("tab")
    assert d.area.text == 'd1 $ s "bell'
    await d.press(*'" # s "b')
    assert popup(d)
    give(d, Library())
    await until(lambda: not popup(d))
    await d.press("e", "tab")
    assert d.area.text.endswith('# s "be  ')


async def test_a_choice_stays_when_only_its_detail_changes(d):
    await d.press(*'d1 $ s "syn')
    d.app.session.library.synths = [{"slot": str(n), "engine": "FAT", "name": f"p{n}"} for n in (1, 2, 3)]
    d.app._on_session_change()
    await until(lambda: len(names(d)) == 3)
    await d.press("down")  # from syn2
    assert chosen(d) == "syn3"
    d.app.session.library.synths = [
        *d.app.session.library.synths[:2], {"slot": "3", "engine": "ACD", "name": "acid"},
    ]
    d.app._on_session_change()
    await until(lambda: "ACD" in popup(d)[2])
    assert chosen(d) == "syn3"
    await d.press("tab")
    assert d.area.text == 'd1 $ s "syn3'


async def test_a_choice_survives_a_load_by_the_tracker(desk):
    async with desk(text='synth 3 "acid"\n\n', cursor=(0, 0)) as d:
        d.area.move_cursor((2, 0))
        await d.press(*'d1 $ s "syn', "down", "down")
        assert chosen(d) == "syn3" and "FAT" in popup(d)[2]
        d.app.spawn(d.app.session.eval_block(d.app._evaluations.blocks[0]))
        await until(lambda: "ACD" in popup(d)[2])
        await d.press("tab")
        assert d.area.text.endswith('d1 $ s "syn3')


@pytest.mark.parametrize("told", [True, False])
@pytest.mark.parametrize("now", [("bell", "bongo"), ("kick",), ("b",)])
async def test_tab_right_behind_a_change_never_inserts_a_name_not_seen(d, told, now):
    await d.press(*'d1 $ s "b', "down")
    assert chosen(d) == "bd_02"
    if told:
        give(d, library(*now))
        await until(lambda: "bd_02" not in names(d))
    else:
        d.app.session.library.instruments = library(*now).instruments
        d.app._on_session_change()  # drawn later than the key comes
    burst(d, "tab")
    await d.pilot.pause()
    assert d.area.text == 'd1 $ s "b'
    await d.press("tab")  # has been seen now
    assert d.area.text == 'd1 $ s "' + ("bell" if len(now) == 2 else "b  ")


@pytest.mark.parametrize("keys,typed", [(["ctrl+w"], "bd"), (["ctrl+z"], "b"), (["backspace"] * 2, "bd")])
async def test_escape_does_not_silence_another_word_at_the_same_place(d, keys, typed):
    d.write('d1 $ s "')
    await d.press(*typed, "escape")
    assert not popup(d)
    await d.press(*keys, "s")
    assert names(d)[0] == "sn_01"


@pytest.mark.faults("no candidates today")
async def test_a_fault_does_not_stop_typing(d, monkeypatch):
    await d.press(*'d1 $ s "b')
    assert popup(d)

    def broken(*args, **kw):
        raise RuntimeError("no candidates today")

    monkeypatch.setattr("tracker_live.ui.popup.candidates", broken)
    await d.press("d", "_")
    assert d.area.text == 'd1 $ s "bd_' and not popup(d)
    await d.press("tab", "x", "enter")
    assert d.area.text == 'd1 $ s "bd_  x\n'


async def test_commands_work_with_it_open(desk):
    async with desk(text='d1 $ s "bd_01*4"\n\n') as d:
        await d.press(*"d2 $ fast 2 $ ")
        for key, said in (("ctrl+a", None), ("ctrl+k", "Hushed"), ("ctrl+e", None)):
            await d.press("s")
            assert popup(d), key
            before = d.app.status_text
            await d.press(key)
            await until(lambda: d.app.status_text != before)
            assert not popup(d)
            await d.press("backspace")
        hushed = d.hushed_at()
        await d.press("s")
        assert popup(d)
        await d.press("ctrl+k")
        await until(lambda: hushed)
        await d.press("s", "ctrl+x")
        await d.asked("Save changes?")


@pytest.mark.parametrize("seed", range(8))
async def test_a_random_mix_of_keys(tmp_path, seed):
    """The popup is there only for the word at the cursor, and everything can be undone."""
    random = Random(seed)
    first = 'synth 4 "gl"\n\nd1 $ s "bd sn" # fast 2\n  # s "ki"'
    keys = [*'bdskfag_ "*', "tab", "tab", "escape", "up", "down", "left", "right", "enter", "backspace"]
    keys += ["delete", "ctrl+z", "ctrl+y", "ctrl+u", "ctrl+w", "home", "shift+left", "pagedown"]
    async with alone(tmp_path, size=(40, random.randint(6, 12))) as d:
        give(d, library())
        d.app.load_document(first)
        opened = 0
        for _ in range(60):
            if random.random() < 0.3:
                burst(d, "enter", *random.choice(['d1 $ s "b', "d2 $ fa", 'synth 4 "a']))
            else:
                burst(d, *random.choices(keys, k=random.randint(1, 4)))
            if random.random() < 0.1:
                d.app.post_message(events.Paste(random.choice(["bd", "x\ny", 's "sn'])))
            if random.random() < 0.1:
                give(d, random.choice([Library(), library(), library(), library("bass", "kick", "sun")]))
            if random.random() < 0.1:
                await d.pilot.resize_terminal(random.randint(8, 60), random.randint(6, 14))
            await d.pilot.pause(0.002)
            await d.pilot.pause()
            if popup(d):
                opened += 1
                (row, column), word = d.area.cursor_location, d.area._word.prefix
                assert word and d.area.document.get_line(row)[:column].endswith(word)
                assert d.area.content_region.contains_region(region(d))
                have = d.app.session.library
                known = {i["name"] for i in [*have.instruments, *have.synths, *have.functions]} | {"syn2"}
                assert {name.rpartition("/")[2] for name in names(d) if "…" not in name} <= known | {"glass_pad"}
        assert opened
        for _ in range(500):
            d.area.undo()
        assert d.area.text == first


# ---- how fast ----------------------------------------------------------------------------------


def many():
    return library(
        *(f"b{i:04}_sample" for i in range(1000)),
        patches=[{"engine": "FAT", "patch": f"B {i}", "name": f"b{i:04}_patch"} for i in range(1000)],
    )


@pytest.mark.xdist_group("time")
async def test_from_the_key_to_the_text(tmp_path):
    """With 2000 items, and the popup open: also until the popup is drawn."""
    async with alone(tmp_path) as d:
        give(d, many())
        for start in ('d1 $ s "', 'synth 4 "'):
            times = []
            for _ in range(15):
                d.write(start)
                await d.pilot.pause()
                begin = time.perf_counter()
                burst(d, "b")
                while not d.area.text.endswith("b") or not d.area.popup.display:
                    await asyncio.sleep(0)
                times.append(time.perf_counter() - begin)
                await d.pilot.pause()
                assert len(popup(d)) == 8
            assert median(times) < 0.030, times


@pytest.mark.xdist_group("time")
@pytest.mark.parametrize("opens", [True, False])
async def test_the_editors_own_work_per_key(tmp_path, opens):
    async with alone(tmp_path) as d:
        give(d, many())
        blocks = "\n\n".join(f'd{i % 16 + 1} $ s "bd*{i}" # gain 1' for i in range(1000))
        times = []
        for _ in range(25):
            d.write(blocks + '\n\nd1 $ s "' + ("" if opens else "sn*"))
            await d.pilot.pause()
            begin = time.perf_counter()
            await d.area._dispatch_message(events.Key("b", "b"))
            d.app.text_changed()
            times.append(time.perf_counter() - begin)
            await d.pilot.pause()
            assert bool(popup(d)) == opens
        assert median(times) < 0.005, times


# ---- the browser -------------------------------------------------------------------------------


def listed(d):
    """The names in the browser, as drawn."""
    return [line.lstrip(" ›").split()[0] for line in d.screen()[3:-4] if line.strip()]


async def browse(d):
    await d.press("ctrl+p")
    await until(lambda: len(d.app.screen_stack) > 1 and "Insert:" in "\n".join(d.screen()))
    await d.pilot.pause()


async def closed(d):
    await until(lambda: len(d.app.screen_stack) == 1)


async def test_browse_filter_and_insert(d):
    d.write('d1 $ s "*4"', (0, 8))
    await browse(d)
    assert listed(d) == ["bd_01", "bd_02", "sn_01", "kick", "glass_pad", "glass_pad", "acid"]
    shown = "\n".join(d.screen())
    assert "instrument" in shown and "FAT · Glass Pad" in shown and "VAP · Glass Pad" in shown
    await d.press(*"glass p")
    assert listed(d) == ["glass_pad", "glass_pad"] and d.area.text == 'd1 $ s "*4"'
    await d.press(*["backspace"] * 7, "down", "down", "down", "up", "enter")
    await closed(d)
    assert d.area.text == 'd1 $ s "sn_01*4"' and d.area.cursor_location == (0, 13) and not popup(d)
    await d.press("ctrl+z")
    assert d.area.text == 'd1 $ s "*4"'


async def test_matches_at_the_beginning_come_first(d):
    await browse(d)
    await d.press("a")
    assert listed(d) == ["acid", "glass_pad", "glass_pad"]
    await d.press("backspace", *"fat")  # an engine, which is no part of a name in a pattern
    assert listed(d) == []


async def test_on_a_synth_line_there_are_only_patches(d):
    d.write('d1 $ s "x"\n\nsynth 4 ""', (2, 9))
    await browse(d)
    assert listed(d) == ["fat/glass_pad", "vap/glass_pad", "acid"]
    await d.press("down", "enter")
    await closed(d)
    assert d.area.text.endswith('synth 4 "vap/glass_pad"')


@pytest.mark.parametrize("key", ["escape", "ctrl+c", "ctrl+x", "ctrl+p"])
async def test_closing_it_inserts_nothing(d, key):
    d.write("abc")
    await browse(d)
    await d.press("b", key)
    await closed(d)
    assert d.area.text == "abc" and d.app.is_running
    await d.press("x")
    assert d.area.text == "abcx"


async def test_enter_without_a_match_waits(d):
    await browse(d)
    await d.press(*"zzz")
    assert listed(d) == [] and "No match" in "\n".join(d.screen()[:3])
    await d.press("enter", "backspace", "backspace", "backspace", "enter")
    await closed(d)
    assert d.area.text == "bd_01"


async def test_browsing_without_a_library(tmp_path):
    async with alone(tmp_path) as d:
        await d.press("ctrl+p")
        await d.says("No instruments or patches are known: the Tracker lists them")
        give(d, library(patches=[]))
        await d.press(*'synth 4 "', "ctrl+p")
        await d.says("No patches are known: the Tracker lists them")
        assert len(d.app.screen_stack) == 1


async def test_the_library_changes_while_browsing(d):
    await browse(d)
    await d.press("b", "down")
    give(d, library("bass", "bd_02"))
    await until(lambda: listed(d) == ["bass", "bd_02"])
    d.app.session.library.instruments = [{"name": "bell"}]
    await d.press("enter")
    await until(lambda: listed(d) == ["bell"])  # nobody has seen that name
    give(d, Library())
    await until(lambda: listed(d) == [])
    await d.press("enter")
    give(d, library())
    await until(lambda: listed(d) == ["bd_01", "bd_02"])
    await d.press("enter")  # it was not there before
    assert len(d.app.screen_stack) == 2
    await d.press("enter")
    await closed(d)
    assert d.area.text == "bd_01"


async def test_enter_right_behind_a_change_never_inserts_a_name_not_seen(d):
    await browse(d)
    await d.press("b", "down")
    give(d, library("bell", "bongo"))
    burst(d, "enter")
    await until(lambda: listed(d) == ["bell", "bongo"])
    await d.pilot.pause()
    assert len(d.app.screen_stack) == 2 and d.area.text == ""
    await d.press("down", "enter")
    await closed(d)
    assert d.area.text == "bongo"


async def test_two_rows_with_one_name(d):
    await browse(d)
    await d.press(*"glass", "down")
    other = {**PATCHES[1], "patch": "GLASS PAD"}
    for patches in ([PATCHES[0], PATCHES[1], PATCHES[2]], [PATCHES[0], other], [PATCHES[0]]):
        give(d, library(patches=patches))
        await d.pilot.pause()
        here = d.app.screen._names
        assert here.chosen.text == "glass_pad" and (len(patches) < 3 or "VAP" in here.chosen.detail)
    await d.press("enter")
    await closed(d)
    assert d.area.text == "glass_pad"


async def test_nothing_goes_into_a_text_that_has_changed(d):
    for change in (lambda: d.area.insert("new", (0, 0)), lambda: d.app.load_document("another")):
        d.write("abc")
        await browse(d)
        change()
        text = d.area.text
        await d.press("enter")
        await closed(d)
        await d.says("bd_01 was not inserted: the text has changed meanwhile")
        assert d.area.text == text


async def test_keys_in_the_browser_that_come_at_once_count_in_order(d):
    await browse(d)
    burst(d, *"bd", "down", "enter")
    await closed(d)
    await until(lambda: d.area.text == "bd_02")


async def test_commands_work_in_the_browser(desk):
    async with desk(text='d1 $ s "bd_01*4"', quick=True) as d:
        await browse(d)
        await d.press("ctrl+e")
        await d.says("d1 ok")
        assert len(d.app.screen_stack) == 2
        await until(lambda: len(d.notes(1)) >= 2)
        await d.press("ctrl+t")
        await until(lambda: d.app.session.slots[1].muted)
        hushed = d.hushed_at()
        await d.press("ctrl+k")
        await until(lambda: hushed)
        await d.press("ctrl+a")
        await d.says("All: 1 pattern")
        assert len(d.app.screen_stack) == 2
        for key, prompt in (("ctrl+f", "Find:"), ("ctrl+o", "Save as:")):
            await d.press(key)
            await d.asked(prompt)
            await d.press("escape")
            await closed(d)
            await browse(d)
        assert d.area.text == 'd1 $ s "bd_01*4"'


async def test_known_names_stay_when_the_tracker_has_gone(desk):
    async with desk() as d:
        await d.press(*'d1 $ s "am')
        os.kill(d.sim._process.pid, signal.SIGKILL)
        await until(lambda: "Looking for" in d.app.header_text)
        assert names(d) == ["amen_break"]
        await d.press("tab", "space", "ctrl+p")
        await until(lambda: len(d.app.screen_stack) > 1)
        await d.press(*"neon", "enter")
        await closed(d)
        assert d.area.text == 'd1 $ s "amen_break neon_keys'


async def test_the_names_of_the_real_library(desk):
    async with desk() as d:
        await browse(d)
        assert "bd_01" in listed(d)
        await d.press(*"neon", "enter")
        await closed(d)
        assert d.area.text == "neon_keys"


@pytest.mark.parametrize("size", [(80, 24), (40, 10)])
async def test_the_browser_fits(tmp_path, size):
    async with alone(tmp_path, size=size) as d:
        give(d, library("鼓" * 40, "b[red]x[/]", *(f"x{i:03}" for i in range(50))))
        await browse(d)
        lines = d.screen()
        assert len(lines) == size[1] and {cell_len(line) for line in lines} == {size[0]}
        assert "…" in lines[3] and "b[red]x[/]" in lines[4]
        assert any("Enter" in line and "Esc" in line for line in lines)
        await d.press(*["up"])
        assert listed(d)[-1] == "acid"
        await d.press("down", "pagedown", "pagedown")
        assert "x0" in "".join(listed(d))
        row = listed(d)
        await d.press("enter")
        await closed(d)
        assert d.area.text in row
