# SPDX-License-Identifier: GPL-3.0-or-later
"""Session against a scripted request, and once against the real link and the simulator."""

import asyncio
import random
import subprocess
import time
import tracemalloc

import pytest

from tracker_live.document import Block, fnv1a, split_blocks
from tracker_live.evaluations import Evaluations
from tracker_live.link import Link, LinkDown, LiveOff, Reply, RequestTimeout
from tracker_live.protocol import LitStep, Message
from tracker_live.session import LIVE_OFF, PROJECT_SYNTHS, Library, Outcome, Session

pytestmark = pytest.mark.filterwarnings("error")

DOWN = "Not connected to a Tracker"


def ok(*items, **fields):
    return Reply(True, {k: str(v) for k, v in fields.items()}, [{k: str(v) for k, v in i.items()} for i in items])


def err(**fields):
    return Reply(False, {k: str(v) for k, v in fields.items()}, [])


def event(kind, /, **fields):
    return Message("event", None, kind, {k: str(v) for k, v in fields.items()})


def slot_event(slot, state="playing", hash=0, next=0, muted=0, **more):
    return event("slot", slot=slot, state=state, hash=f"{hash:08x}", next=f"{next:08x}", muted=muted, **more)


def lit(now, *steps):
    return Message("event", None, "lit", {"now": str(now), "steps": "x"}, tuple(steps))


class Fake:
    """A request function. `handlers[command](args, body)` gives a Reply, raises, or is awaited."""

    def __init__(self):
        self.sent: list[tuple] = []
        self.handlers = {}

    async def __call__(self, command, *args, body=None, timeout=2.0):
        text = None if body is None else body.decode()
        self.sent.append((command, *args) if text is None else (command, *args, text))
        handler = self.handlers.get(command)
        if handler is None:
            return ok()
        result = handler(args, text)
        if asyncio.iscoroutine(result):
            result = await result
        if isinstance(result, Exception):
            raise result
        return result

    def commands(self):
        return [s[0] for s in self.sent]


@pytest.fixture
def fake():
    return Fake()


@pytest.fixture
def session(fake):
    s = Session(fake, lambda: s.changes.append(1), synth_timeout=0.2)
    s.changes = []
    return s


blocks_of = split_blocks


def put(session, slot, state="playing", hash=0, next=0, muted=False, error="", error_hash=0, error_pos=None):
    from tracker_live.session import Slot

    session.slots[slot] = Slot(state, hash, next, muted, error, error_hash, error_pos)


async def settle(check, seconds=2.0):
    end = time.monotonic() + seconds
    while not (value := check()):
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)
    return value


# ---- markers -----------------------------------------------------------------------------------


def test_markers_playing_queued_edited(session):
    a, b = blocks_of('d1 $ s "a"\n\nd2 $ s "b"')
    put(session, 1, hash=fnv1a(a.body))
    put(session, 2, hash=fnv1a("old"))
    assert session.marker(a, [a, b]) == "playing"
    assert session.marker(b, [a, b]) == "edited"
    put(session, 2, hash=fnv1a("old"), next=fnv1a(b.body))
    assert session.marker(b, [a, b]) == "queued"
    put(session, 2, state="queued", hash=0, next=fnv1a(b.body))
    assert session.marker(b, [a, b]) == "queued"


def test_a_stopped_slot_and_other_blocks_have_no_marker(session):
    a, b, c = blocks_of('d1 $ s "a"\n\nsetcps 1\n\nd3 $ s "c"')
    put(session, 1, state="stopped", hash=0, next=0)
    assert session.marker(a, [a, b, c]) is None
    assert session.marker(b, [a, b, c]) is None
    assert session.marker(c, [a, b, c]) is None  # nothing known of slot 3


def test_a_muted_stopped_slot_shows_muted(session):
    (a,) = blocks_of('d1 $ s "a"')
    put(session, 1, state="stopped", muted=True)
    assert session.marker(a, [a]) == "muted"
    a, b = blocks_of('d1 $ s "a"\n\nd1 $ s "b"')
    assert [session.marker(x, [a, b]) for x in (a, b)] == [None, "muted"]
    put(session, 1, state="stopped", muted=True, hash=fnv1a(a.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["muted", None]
    put(session, 1, state="stopped", muted=True, error="no", error_hash=fnv1a(b.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == [None, "error"]


def test_muted_marks_exactly_one_block(session):
    a, b, c = blocks_of('d1 $ s "a"\n\nd1 $ s "b"\n\nd1 $ s "c"')
    put(session, 1, hash=fnv1a(a.body), next=fnv1a(b.body), muted=True)
    assert [session.marker(x, [a, b, c]) for x in (a, b, c)] == ["muted", None, None]
    put(session, 1, state="queued", next=fnv1a(b.body), muted=True)
    assert [session.marker(x, [a, b, c]) for x in (a, b, c)] == [None, "muted", None]
    put(session, 1, hash=fnv1a("old"), muted=True)
    assert [session.marker(x, [a, b, c]) for x in (a, b, c)] == [None, None, "muted"]


def test_two_blocks_of_a_slot(session):
    a, b = blocks_of('d1 $ s "a"\n\nd1 $ s "b"')
    put(session, 1, hash=fnv1a(a.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["playing", None]
    put(session, 1, hash=fnv1a("neither"))
    assert [session.marker(x, [a, b]) for x in (a, b)] == [None, "edited"]
    put(session, 1, hash=fnv1a(a.body), next=fnv1a(b.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["playing", "queued"]


def test_of_identical_blocks_the_last_one_has_the_marker(session):
    a, b = blocks_of('d1 $ s "a"\n\nd1 $ s "a"')
    put(session, 1, hash=fnv1a(a.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == [None, "playing"]


def test_muted_and_error_win(session):
    a, b = blocks_of('d1 $ s "a"\n\nd1 $ s "b"')
    put(session, 1, hash=fnv1a(a.body), muted=True)
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["muted", None]
    # b failed and the device went back to a: the error is b's, a is still what plays
    put(session, 1, hash=fnv1a(a.body), error="no", error_hash=fnv1a(b.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["playing", "error"]
    put(session, 1, hash=fnv1a(a.body), muted=True, error="no", error_hash=fnv1a(a.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == ["error", None]
    # nothing to go back to: stopped with an error
    put(session, 1, state="stopped", error="no", error_hash=fnv1a(b.body))
    assert [session.marker(x, [a, b]) for x in (a, b)] == [None, "error"]


def test_markers_of_all_blocks(session):
    blocks = blocks_of('d1 $ s "a"\n\nd2 $ s "b"\n\nd1 $ s "c"\n\nsetcps 1\n\nd1 $ s "a"\n\nd9 $ s "x"')
    put(session, 1, hash=fnv1a(blocks[0].body), next=fnv1a(blocks[2].body))
    put(session, 2, hash=fnv1a("old"))
    put(session, 7)
    assert session.markers(blocks) == {1: "edited", 2: "queued", 4: "playing"}
    assert [session.marker(b, blocks) for b in blocks] == [None, "edited", "queued", None, "playing", None]


def test_error_span_in_characters(session):
    (a,) = blocks_of('d1 $ s "é😀" # fats')
    start = a.body.index("fats")
    first = len(a.body[:start].encode())
    put(session, 1, error="unknown", error_hash=fnv1a(a.body), error_pos=(first, first + 4))
    assert session.error_span(a) == (start, start + 4)
    assert session.error_span(blocks_of("d1 $ other")[0]) is None


async def test_disconnected_clears_everything(fake, session):
    (a,) = blocks_of('d1 $ s "a"')
    put(session, 1, hash=fnv1a(a.body))
    session.disconnected()
    assert session.slots == {} and session.marker(a, [a]) is None
    assert session.changes


# ---- events -----------------------------------------------------------------------------------


def test_the_default_wait_for_a_load_is_ten_seconds(fake):
    assert Session(fake, lambda: None).synth_timeout == 10.0


def test_slot_event_sets_the_slot(session):
    session.on_event(slot_event(2, "playing", 0x9C1F02AA, muted=1, err="chord not found", errhash="58ea5612", pos="3:9"))
    s = session.slots[2]
    assert (s.state, s.hash, s.next, s.muted) == ("playing", 0x9C1F02AA, 0, True)
    assert (s.error, s.error_hash, s.error_pos) == ("chord not found", 0x58EA5612, (3, 9))
    assert session.changes


def test_bad_events_are_ignored(session):
    session.on_event(event("slot", slot="x"))
    session.on_event(event("synth"))
    session.on_event(event("whatever", a=1))
    assert session.slots == {}


async def test_library_event_fetches_the_lists_again(fake, session):
    fake.handlers["list"] = lambda args, body: ok({"slot": 1, "name": args[0]})
    session.on_event(event("library"))
    await settle(lambda: session.library.synths)
    assert sorted(fake.sent) == [("list", n) for n in ("functions", "instruments", "patches", "synths")]
    assert session.library.functions == [{"slot": "1", "name": "functions"}]


async def test_a_burst_of_library_events_is_one_fetch(fake, session):
    gate = asyncio.Event()

    async def slow(args, body):
        await gate.wait()
        return ok()

    fake.handlers["list"] = slow
    for _ in range(5):
        session.on_event(event("library"))
    await settle(lambda: len(fake.sent) == 4)
    session.on_event(event("library"))  # while fetching: one more afterwards, not five
    session.on_event(event("library"))
    gate.set()
    await settle(lambda: len(fake.sent) == 8 and session._fetching.done())
    await asyncio.sleep(0.02)
    assert len(fake.sent) == 8


# ---- sync -------------------------------------------------------------------------------------


async def test_sync_takes_limits_lists_and_status(fake, session):
    fake.handlers["list"] = lambda args, body: ok({"name": args[0]})
    fake.handlers["status"] = lambda args, body: ok(
        {"slot": 4, "state": "playing", "hash": "9c1f02aa", "next": "00000000", "muted": 0}, cps="0.55", load=12
    )
    await session.sync({"device": "x", "patterns": "16", "synths": "8", "voices": "8", "body": "4096"})
    assert session.limits == {"patterns": 16, "synths": 8, "voices": 8, "body": 4096}
    assert session.slots[4].hash == 0x9C1F02AA and session.cps == 0.55
    assert session.library.instruments == [{"name": "instruments"}]


async def test_sync_replaces_what_was_known(fake, session):
    put(session, 9)
    fake.handlers["status"] = lambda args, body: ok({"slot": 1, "state": "stopped", "muted": 1})
    await session.sync()
    assert list(session.slots) == [1]


async def test_a_slot_event_during_sync_wins_over_status(fake, session):
    def status(args, body):
        session.on_event(slot_event(1, "playing", 0xAAAAAAAA))  # newer than what the reply says
        session.on_event(slot_event(5, "playing", 0xBBBBBBBB))  # not in the reply at all
        return ok(
            {"slot": 1, "state": "playing", "hash": "11111111", "next": "00000000", "muted": 0},
            {"slot": 2, "state": "playing", "hash": "22222222", "next": "00000000", "muted": 0},
            cps=1,
        )

    fake.handlers["status"] = status
    await session.sync()
    assert {n: s.hash for n, s in session.slots.items()} == {1: 0xAAAAAAAA, 2: 0x22222222, 5: 0xBBBBBBBB}


async def test_sync_after_the_link_dropped_does_not_raise(fake, session):
    fake.handlers["status"] = lambda args, body: LinkDown("gone")
    await session.sync()


async def test_sync_that_ends_after_disconnect_leaves_nothing(fake, session):
    gate = asyncio.Event()

    async def status(args, body):
        await gate.wait()
        return ok({"slot": 1, "state": "playing", "hash": "1", "next": "0", "muted": 0})

    fake.handlers["status"] = status
    task = asyncio.create_task(session.sync())
    await settle(lambda: "status" in fake.commands())
    session.disconnected()
    gate.set()
    await task
    assert session.slots == {}


# ---- commands ---------------------------------------------------------------------------------


async def test_eval_pattern(fake, session):
    (b,) = blocks_of('d4 $ s "é" # n 1')
    fake.handlers["eval"] = lambda args, body: ok(slot=4, hash="9c1f02aa")
    assert await session.eval_block(b) == Outcome(True, "d4 ok")
    assert fake.sent == [("eval", b.body)]


async def test_eval_error_span_is_in_characters(fake, session):
    (b,) = blocks_of('d1 $ s "😀é" # fats')
    a = len(b.body[: b.body.index("fats")].encode())
    fake.handlers["eval"] = lambda args, body: err(code="check", pos=f"{a}:{a + 4}", msg="unknown function 'fats'")
    out = await session.eval_block(b)
    start = b.body.index("fats")
    assert out == Outcome(False, "unknown function 'fats'", (start, start + 4))
    assert b.body[slice(*out.span)] == "fats"


async def test_eval_setcps_and_hush(fake, session):
    fake.handlers["eval"] = lambda args, body: ok(cps="0.55")
    (c,) = blocks_of("setcps 0.55")
    assert await session.eval_block(c) == Outcome(True, "0.55 cps")
    assert session.cps == 0.55
    (h,) = blocks_of("hush")
    assert await session.eval_block(h) == Outcome(True, "hush ok")
    assert fake.commands() == ["eval", "hush"]


async def test_an_unknown_block_is_sent_so_the_device_explains(fake, session):
    other = Block("other", None, 0, 0, 7, "foo bar")
    fake.handlers["eval"] = lambda args, body: err(code="syntax", pos="0:3", msg="expected a statement")
    assert await session.eval_block(other) == Outcome(False, "expected a statement", (0, 3))
    assert fake.sent == [("eval", "foo bar")]


async def test_a_synth_block_that_cannot_be_read_says_the_right_form(fake, session):
    out = await session.eval_block(Block("synth", None, 0, 0, 9, "synth four"))
    assert not out.ok and 'synth 4 "name"' in out.message and 'synth 4 "name" 3' in out.message
    assert fake.sent == []


async def test_eval_synth_waits_for_the_event(fake, session):
    (b,) = blocks_of('synth 4 "glass_pad" 3')

    def accept(args, body):
        asyncio.get_running_loop().call_later(0.02, session.on_event, event("synth", slot=4, ok=1, engine="FAT", patch="G", name="glass_pad", voices=3))
        return ok()

    fake.handlers["synth"] = accept
    out = await session.eval_block(b)
    assert out == Outcome(True, "synth 4: glass_pad, 3 voices")
    assert fake.sent == [("synth", 4, 3, "glass_pad")]
    assert session.library.synths[0]["name"] == "glass_pad"


async def test_an_event_that_comes_before_the_reply_is_not_missed(fake, session):
    (b,) = blocks_of('synth 2 "x"')

    def quick(args, body):
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=2, ok=0, err="no patch 'x'"))
        return ok()

    fake.handlers["synth"] = quick
    assert await session.eval_block(b) == Outcome(False, "synth 2: no patch 'x'")


async def test_a_synth_event_that_never_comes(fake, session):
    (b,) = blocks_of('synth 2 "x"')
    out = await session.eval_block(b)
    assert not out.ok and "synth 2" in out.message and not session._loads.get(2)


async def test_the_link_dropping_ends_the_wait(fake, session):
    (b,) = blocks_of('synth 2 "x"')
    session.synth_timeout = 5
    task = asyncio.create_task(session.eval_block(b))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.01)
    session.disconnected()
    assert await asyncio.wait_for(task, 1) == Outcome(False, DOWN)


async def test_a_second_load_of_a_slot_that_is_busy(fake, session):
    one, two = blocks_of('synth 2 "x"\n\nsynth 2 "y"')
    replies = [ok(), err(code="busy", msg="slot 2 is loading")]
    fake.handlers["synth"] = lambda args, body: replies.pop(0)
    first = asyncio.create_task(session.eval_block(one))
    await settle(lambda: fake.sent)
    assert await session.eval_block(two) == Outcome(False, "synth 2: slot 2 is loading")
    session.on_event(event("synth", slot=2, ok=1, engine="FAT", patch="X", name="x", voices=4))
    assert await first == Outcome(True, "synth 2: x, 4 voices")


async def test_waits_for_different_slots_are_independent(fake, session):
    one, two = blocks_of('synth 1 "x"\n\nsynth 2 "y"')
    first = asyncio.create_task(session.eval_block(one))
    second = asyncio.create_task(session.eval_block(two))
    await settle(lambda: len(fake.sent) == 2)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="Y", name="y", voices=4))
    assert await second == Outcome(True, "synth 2: y, 4 voices")
    assert not first.done()
    session.on_event(event("synth", slot=1, ok=1, engine="E", patch="X", name="x", voices=4))
    assert (await first).ok


async def test_link_down(fake, session):
    fake.handlers["eval"] = lambda args, body: LinkDown("gone")
    (b,) = blocks_of("d1 $ s")
    assert await session.eval_block(b) == Outcome(False, DOWN)
    fake.handlers["hush"] = lambda args, body: LinkDown("gone")
    assert await session.hush() == Outcome(False, DOWN)


async def test_a_timeout_asks_for_status_and_does_not_repeat(fake, session):
    fake.handlers["eval"] = lambda args, body: RequestTimeout("slow")
    fake.handlers["status"] = lambda args, body: ok({"slot": 1, "state": "queued", "hash": "0", "next": "5", "muted": 0})
    (b,) = blocks_of("d1 $ s")
    out = await session.eval_block(b)
    assert not out.ok
    await settle(lambda: session.slots)
    assert fake.commands() == ["eval", "status"]
    assert session.slots[1].next == 5


@pytest.mark.parametrize("what", ["eval", "hush", "all"])
async def test_a_timeout_is_told_before_the_status_is_known(fake, session, what):
    """A frozen Tracker doesn't answer that either, which takes as long again."""
    gate = asyncio.Event()

    async def status(args, body):
        await gate.wait()
        return ok({"slot": 1, "state": "queued", "hash": "0", "next": "5", "muted": 0})

    fake.handlers |= {"eval": lambda *a: RequestTimeout("slow"), "hush": lambda *a: RequestTimeout("slow"), "status": status}
    (b,) = blocks_of("d1 $ s")
    asked = {"eval": lambda: session.eval_block(b), "hush": session.hush, "all": lambda: session.eval_all([b])}[what]()
    out = await asyncio.wait_for(asked, 1)
    assert "did not answer" in (out[0][1] if what == "all" else out).message
    assert fake.commands() == ["hush" if what == "hush" else "eval", "status"] and not session.slots
    gate.set()
    await settle(lambda: session.slots)
    assert session.slots[1].next == 5


async def test_after_a_mute_without_an_answer_the_next_one_knows_what_became_of_it(fake, session):
    gate = asyncio.Event()

    async def status(args, body):
        await gate.wait()
        return ok({"slot": 3, "state": "stopped", "muted": 1})

    fake.handlers |= {"mute": lambda *a: RequestTimeout("slow"), "status": status}
    assert (await asyncio.wait_for(session.toggle_mute(3), 1)).unanswered
    fake.handlers["mute"] = lambda *a: ok()
    second = asyncio.create_task(session.toggle_mute(3))
    await ticks()
    assert fake.commands() == ["mute", "status"]
    gate.set()
    assert await second == Outcome(True, "d3 unmuted")
    assert fake.sent[-1] == ("mute", 3, "off")


async def test_a_body_over_the_limit_is_an_outcome(fake, session):
    fake.handlers["eval"] = lambda args, body: ValueError("body of 5000 bytes; this device takes at most 4096")
    (b,) = blocks_of("d1 $ s")
    out = await session.eval_block(b)
    assert not out.ok and "4096" in out.message


async def test_toggle_mute(fake, session):
    assert await session.toggle_mute(3) == Outcome(True, "d3 muted")
    put(session, 3, muted=True)
    assert await session.toggle_mute(3) == Outcome(True, "d3 unmuted")
    assert fake.sent == [("mute", 3, "on"), ("mute", 3, "off")]


async def test_mute_pressed_twice_before_the_first_reply_ends_unmuted(fake, session):
    gate = asyncio.Event()

    async def slow(args, body):
        await gate.wait()
        return ok()

    fake.handlers["mute"] = slow
    presses = [asyncio.create_task(session.toggle_mute(3)) for _ in range(2)]
    await asyncio.sleep(0)
    gate.set()
    # the `slot` events come after the replies, so here none has come yet
    assert [o.message for o in await asyncio.gather(*presses)] == ["d3 muted", "d3 unmuted"]
    assert fake.sent == [("mute", 3, "on"), ("mute", 3, "off")]
    assert session.changes


async def test_an_outcome_tells_whether_the_tracker_answered(fake, session):
    (b,) = blocks_of('d1 $ s "a"')
    fake.handlers["eval"] = lambda args, body: err(code="check", msg="no")
    assert not (await session.eval_block(b)).unanswered
    for problem in (LinkDown("x"), RequestTimeout("x")):
        fake.handlers["eval"] = lambda args, body: problem
        assert (await session.eval_block(b)).unanswered
    (s,) = blocks_of('synth 1 "a"')
    assert (await session.eval_block(s)).unanswered  # its event never comes


# ---- evaluate all -----------------------------------------------------------------------------

FILE = """setcps 0.5

setcps 0.6

synth 1 "glass_pad"

synth 2 "fat/bass" 3

synth 3 "other"

d1 $ s "a"

d1 $ s "b"

d2 $ s "c"

hush

nonsense"""


async def loaded(fake, session, *lines):
    """The Tracker holds these synths, and the session has read them."""
    synths = [dict(slot=str(s), engine=e, patch="P", name=n, voices=str(v)) for s, e, n, v in lines]
    fake.handlers["list"] = lambda args, body: ok(*(synths if args[0] == "synths" else []))
    await session.sync()


async def test_eval_all_in_order(fake, session):
    blocks = blocks_of(FILE)
    await loaded(fake, session, (1, "FAT", "glass_pad", 4), (2, "FAT", "bass", 4))
    fake.handlers["eval"] = lambda args, body: ok(cps="0.6") if body.startswith("setcps") else ok(slot=body[1], hash="1")

    def accept(args, body):
        name = body.rpartition("/")[2]
        done = lambda: session.on_event(event("synth", slot=args[0], ok=1, engine="FAT", patch="P", name=name, voices=3))
        asyncio.get_running_loop().call_later(0.01, done)
        return ok()

    fake.handlers["synth"] = accept
    fake.sent.clear()
    results = await session.eval_all(blocks)
    # slot 1 is right (any voice count); slot 2 has 4 voices, not 3; slot 3 is empty
    assert fake.sent == [
        ("eval", "setcps 0.6"),
        ("synth", 2, 3, "fat/bass"),
        ("synth", 3, 0, "other"),
        ("eval", 'd1 $ s "b"'),
        ("eval", 'd2 $ s "c"'),
    ]
    assert [(b.body, o.ok) for b, o in results] == [
        ("setcps 0.6", True), ('synth 2 "fat/bass" 3', True), ('synth 3 "other"', True),
        ('d1 $ s "b"', True), ('d2 $ s "c"', True), ("nonsense", False),
    ]


async def test_eval_all_sends_patterns_only_after_every_synth_event(fake, session):
    blocks = blocks_of('synth 1 "a"\n\nsynth 2 "b"\n\nd1 $ s "a"')
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    await loaded(fake, session)
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks))
    await settle(lambda: len(fake.sent) == 2)
    session.on_event(event("synth", slot=1, ok=1, engine="E", patch="A", name="a", voices=4))
    await asyncio.sleep(0.05)
    assert fake.commands() == ["synth", "synth"]
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="B", name="b", voices=4))
    results = await asyncio.wait_for(task, 1)
    assert fake.commands() == ["synth", "synth", "eval"] and all(o.ok for _, o in results)


async def test_eval_all_goes_on_when_a_load_fails_or_never_answers(fake, session):
    blocks = blocks_of('synth 1 "a"\n\nsynth 2 "b"\n\nd1 $ s "a"')
    fake.handlers["eval"] = lambda args, body: ok(slot=1)

    def accept(args, body):
        if args[0] == 1:
            asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=1, ok=0, err="no patch 'a'"))
        return ok()  # slot 2: no event, ever

    fake.handlers["synth"] = accept
    begin = time.monotonic()
    results = await session.eval_all(blocks)
    assert time.monotonic() - begin < 1
    assert [o.message for _, o in results][0] == "synth 1: no patch 'a'"
    assert "synth 2: no answer" in results[1][1].message
    assert [o.ok for _, o in results] == [False, False, True]
    assert fake.commands()[-1] == "eval"


async def test_eval_all_reports_synth_lines_it_cannot_read(fake, session):
    blocks = blocks_of('synth 1 glass\n\nd1 $ s "a"')
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    results = await session.eval_all(blocks)
    assert [o.ok for _, o in results] == [False, True]
    assert fake.commands() == ["eval"]


async def test_eval_all_matches_synths_by_engine_when_given(fake, session):
    await loaded(fake, session, (2, "FAT", "bass", 3), (3, "VAP", "bass", 3))
    blocks = blocks_of('synth 2 "fat/bass" 3\n\nsynth 3 "fat/bass"')
    fake.handlers["synth"] = lambda args, body: (
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=3, ok=1, engine="FAT", name="bass")),
        ok(),
    )[1]
    fake.sent.clear()
    results = await session.eval_all(blocks)
    assert fake.sent == [("synth", 3, 0, "fat/bass")] and [o.ok for _, o in results] == [True]


async def test_one_event_ends_one_load_the_oldest(fake, session):
    # "x" is loading; "y" is asked for, and x's event comes before the reply to y: it is not y's
    x, y = blocks_of('synth 2 "x"\n\nsynth 2 "y"')
    gate = asyncio.Event()

    async def accept(args, body):
        if body == "y":
            await gate.wait()
        return ok()

    fake.handlers["synth"] = accept
    first = asyncio.create_task(session.eval_block(x))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.01)
    second = asyncio.create_task(session.eval_block(y))
    await settle(lambda: len(fake.sent) == 2)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4))
    assert await first == Outcome(True, "synth 2: x, 4 voices")
    gate.set()
    await asyncio.sleep(0.02)
    assert not second.done()
    session.on_event(event("synth", slot=2, ok=0, err="no memory"))
    assert await second == Outcome(False, "synth 2: no memory")


async def test_a_late_event_of_an_earlier_load_is_not_credited(fake, session):
    # x's reply timed out, y was accepted; x's event waited in the device and comes after y's reply
    x, y = blocks_of('synth 2 "x"\n\nsynth 2 "y"')
    replies = [RequestTimeout("slow"), ok()]
    fake.handlers["synth"] = lambda args, body: replies.pop(0)
    assert not (await session.eval_block(x)).ok
    second = asyncio.create_task(session.eval_block(y))
    await settle(lambda: fake.commands().count("synth") == 2)
    await asyncio.sleep(0.01)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4))
    await asyncio.sleep(0.02)
    assert not second.done()
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="Y", name="y", voices=4))
    assert await second == Outcome(True, "synth 2: y, 4 voices")


async def test_a_late_event_with_another_voice_count_is_not_credited(fake, session):
    (b,) = blocks_of('synth 2 "x" 3')
    fake.handlers["synth"] = lambda args, body: ok()
    task = asyncio.create_task(session.eval_block(b))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.01)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4))
    await asyncio.sleep(0.02)
    assert not task.done()
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=3))
    assert (await task).ok


async def test_an_engine_in_the_line_must_match_the_event(fake, session):
    (b,) = blocks_of('synth 2 "fat/bass"')
    fake.handlers["synth"] = lambda args, body: ok()
    task = asyncio.create_task(session.eval_block(b))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.01)
    session.on_event(event("synth", slot=2, ok=1, engine="VAP", patch="Bass", name="bass", voices=4))
    await asyncio.sleep(0.02)
    assert not task.done()
    session.on_event(event("synth", slot=2, ok=1, engine="FAT", patch="Bass", name="bass", voices=4))
    assert (await task).ok


async def test_stale_synths_are_not_trusted_after_busy(fake, session):
    # the Tracker restarted, the list never came; busy; the other load fails: nothing is there
    await loaded(fake, session, (2, "FAT", "x", 4))
    session.disconnected()
    fake.handlers["list"] = lambda args, body: LinkDown("gone")
    await session.sync()
    blocks = blocks_of('synth 2 "x"')
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="slot 2 is loading")
    task = asyncio.create_task(session.eval_all(blocks))
    await settle(lambda: "synth" in fake.commands())
    await asyncio.sleep(0.01)
    session.on_event(event("synth", slot=2, ok=0, err="no memory"))
    results = await asyncio.wait_for(task, 1)
    assert not results[0][1].ok


async def test_eval_all_without_synth_lines_does_not_wait_for_the_lists(fake, session):
    session.disconnected()
    gate = asyncio.Event()

    async def slow(args, body):
        await gate.wait()
        return ok()

    fake.handlers["list"] = slow
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    syncing = asyncio.create_task(session.sync())
    await settle(lambda: "list" in fake.commands())
    results = await asyncio.wait_for(session.eval_all(blocks_of('d1 $ s "a"')), 1)
    assert results[0][1].ok
    gate.set()
    await syncing


async def test_eval_all_waits_for_a_load_it_did_not_start(fake, session):
    # something else is loading slot 2: busy. Wait for it, and do not load again if it is what we want.
    blocks = blocks_of('synth 2 "x"\n\nd1 $ s "a"')
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="slot 2 is loading")
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    await loaded(fake, session)
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.02)
    assert fake.commands() == ["synth"]  # the pattern waits
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4))
    results = await asyncio.wait_for(task, 1)
    assert fake.commands() == ["synth", "eval"] and [o.ok for _, o in results] == [True, True]


async def test_eval_all_loads_again_if_the_other_load_was_something_else(fake, session):
    blocks = blocks_of('synth 2 "x"\n\nd1 $ s "a"')
    replies = [err(code="busy", msg="slot 2 is loading"), ok()]

    def synth(args, body):
        reply = replies.pop(0)
        if reply.ok:
            asyncio.get_running_loop().call_soon(
                session.on_event, event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4)
            )
        return reply

    fake.handlers["synth"] = synth
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    await loaded(fake, session)
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks))
    await settle(lambda: fake.sent)
    await asyncio.sleep(0.02)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="Y", name="y", voices=4))
    results = await asyncio.wait_for(task, 1)
    assert fake.commands() == ["synth", "synth", "eval"] and [o.ok for _, o in results] == [True, True]


async def test_the_whole_wait_for_a_busy_slot_is_one_time_limit(fake, session):
    blocks = blocks_of('synth 2 "x"\n\nd1 $ s "a"')
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="slot 2 is loading")
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    begin = time.monotonic()
    results = await session.eval_all(blocks)
    assert time.monotonic() - begin < 1 and [o.ok for _, o in results] == [False, True]


async def test_eval_block_reports_busy(fake, session):
    (b,) = blocks_of('synth 2 "x"')
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="slot 2 is loading")
    assert await session.eval_block(b) == Outcome(False, "synth 2: slot 2 is loading")
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="synth 2 is still loading")
    assert await session.eval_block(b) == Outcome(False, "synth 2 is still loading")


async def test_one_voice_and_a_refused_patch(fake, session):
    (b,) = blocks_of('synth 2 "x"')
    fake.handlers["synth"] = lambda args, body: (
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=2, ok=1, name="x", voices=1)),
        ok(),
    )[1]
    assert (await session.eval_block(b)).message == "synth 2: x, 1 voice"
    fake.handlers["synth"] = lambda args, body: err(code="check", msg="no patch 'x'")
    assert (await session.eval_block(b)).message == "synth 2: no patch 'x'"


async def test_after_a_restart_the_synths_are_loaded_again(fake, session):
    blocks = blocks_of('synth 1 "glass_pad"')
    await loaded(fake, session, (1, "FAT", "glass_pad", 4))
    session.disconnected()  # the Tracker restarted and is empty: what the library holds is from before
    fake.handlers["list"] = lambda args, body: ok()
    fake.sent.clear()
    fake.handlers["synth"] = lambda args, body: (
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=1, ok=1, name="glass_pad", voices=4)),
        ok(),
    )[1]
    results = await session.eval_all(blocks)
    assert fake.commands() == ["list", "synth"] and results[0][1].ok


async def test_after_a_brief_drop_the_right_synths_stay(fake, session):
    blocks = blocks_of('synth 1 "glass_pad"\n\nd1 $ s "a"')
    await loaded(fake, session, (1, "FAT", "glass_pad", 4))
    session.disconnected()
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    gate = asyncio.Event()
    lists = fake.handlers["list"]

    async def slow(args, body):
        await gate.wait()
        return lists(args, body)

    fake.handlers["list"] = slow
    fake.sent.clear()
    syncing = asyncio.create_task(session.sync())
    await settle(lambda: "list" in fake.commands())
    task = asyncio.create_task(session.eval_all(blocks))  # waits for the lists under way
    await asyncio.sleep(0.02)
    assert "eval" not in fake.commands() and "synth" not in fake.commands()
    gate.set()
    await syncing
    await task
    assert "synth" not in fake.commands() and fake.commands()[-1] == "eval"


async def test_when_the_list_does_not_come_the_synths_are_loaded(fake, session):
    blocks = blocks_of('synth 1 "glass_pad"')
    await loaded(fake, session, (1, "FAT", "glass_pad", 4))
    session.disconnected()
    fake.sent.clear()
    fake.handlers["list"] = lambda args, body: LinkDown("gone")
    await session.sync()
    fake.handlers["synth"] = lambda args, body: (
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=1, ok=1, name="glass_pad", voices=4)),
        ok(),
    )[1]
    await session.eval_all(blocks)
    assert "synth" in fake.commands()


async def test_the_other_lists_stay_while_offline(fake, session):
    session.library = Library(functions=[{"name": "fast"}])
    session.disconnected()
    assert session.library.functions == [{"name": "fast"}]


async def test_eval_all_stops_at_a_timeout(fake, session):
    blocks = blocks_of('setcps 1\n\nd1 $ s "a"\n\nd2 $ s "b"')
    fake.handlers["eval"] = lambda args, body: RequestTimeout("slow")
    results = await session.eval_all(blocks)
    assert fake.commands() == ["eval", "status"]
    assert [o.ok for _, o in results] == [False, False, False]
    assert [o.message for _, o in results][1:] == ["Not sent: the Tracker did not answer"] * 2


async def test_eval_all_ends_when_the_link_is_lost(fake, session):
    blocks = blocks_of('synth 1 "x"\n\nd1 $ s "a"\n\nd2 $ s "b"')
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    await loaded(fake, session)
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks))
    await ticks()
    session.disconnected()  # and the next connection is there already
    assert [o.message for _, o in await asyncio.wait_for(task, 1)] == [DOWN] * 3
    assert fake.commands() == ["synth"]


async def test_eval_all_asks_before_each_request_and_reports_each_outcome_at_once(fake, session):
    text = 'setcps 1\n\nsynth 1 "a"\n\nsynth 2 "x"\n\nd1 $ s "a"\n\nd2 $ s "b"\n\njumpMod $ s "c"\n\nnonsense'
    blocks = blocks_of(text)
    await loaded(fake, session, (1, "E", "a", 4))
    fake.handlers["eval"] = lambda args, body: ok(cps=1) if "cps" in body else ok(slot=1)
    fake.sent.clear()
    reported, refused = [], {blocks[3].body}
    task = asyncio.create_task(
        session.eval_all(
            blocks,
            may_send=lambda b: b.body not in refused,
            report=lambda b, o: reported.append((b.body, o.ok, o.unchanged)),
        )
    )
    await ticks()
    assert fake.commands() == ["eval", "synth"]
    assert reported == [("nonsense", False, False), ("setcps 1", True, False), ('synth 1 "a"', True, True)]
    refused.add(blocks[4].body)
    session.on_event(synth_ok(2, "x"))
    results = await asyncio.wait_for(task, 1)
    assert [b.body for b, _ in results] == ["setcps 1", 'synth 2 "x"', 'jumpMod $ s "c"', "nonsense"]
    assert fake.sent[2:] == [("eval", 'jumpMod $ s "c"')]  # no slot: the device says what is wrong


async def test_eval_all_with_indented_synth_lines_and_the_real_queue(fake, session):
    """`Evaluations` and `Session` must agree on the slot of every line."""
    tasks, results = [], []
    e = Evaluations(
        session.eval_block,
        lambda *a: None,
        lambda coroutine: tasks.append(asyncio.create_task(coroutine)),
        evaluate_all=session.eval_all,
        answered=lambda *a: None,
        progress=lambda blocks: None,
        all_finished=results.extend,
    )
    e.set_text('  synth 1 "a"\n\n\tsynth 2 "b"\n\nd1 $ s "a"')
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    await loaded(fake, session)
    e.submit_all()
    await ticks()
    assert set(e._running) == {("synth", 1), ("synth", 2)}
    session.on_event(synth_ok(1, "a"))
    session.on_event(synth_ok(2, "b"))
    await asyncio.wait_for(asyncio.gather(*tasks), 1)
    assert [o.ok for _, o in results] == [True] * 3 and e._running == {}


async def test_a_load_that_waits_for_another_asks_again_before_it_is_sent(fake, session):
    other = await other_load(fake, session)
    allowed = [True]
    task = asyncio.create_task(session.eval_all(blocks_of('synth 1 "a"'), may_send=lambda b: allowed[0]))
    await ticks()
    allowed[0] = False
    session.on_event(synth_ok(1, "b"))
    assert await asyncio.wait_for(task, 1) == [] and (await other).ok
    assert fake.sent == []


# ---- what the synths are, in every order of events and replies ---------------------------------


class Lists:
    """Holds every `list` request until the test answers it. `asked` has (name, future), in order."""

    def __init__(self, fake):
        self.asked: list[tuple[str, asyncio.Future]] = []
        fake.handlers["list"] = self._ask

    async def _ask(self, args, body):
        future = asyncio.get_running_loop().create_future()
        self.asked.append((args[0], future))
        return await future

    def waiting(self, name):
        return [f for n, f in self.asked if n == name and not f.done()]

    async def answer(self, name, *items, which=0):
        self.waiting(name)[which].set_result(ok(*items))
        await ticks()

    async def answer_others(self):
        for name in ("instruments", "patches", "functions"):
            for future in self.waiting(name):
                future.set_result(ok())
        await ticks()


async def ticks():
    """Let everything run that can, without any time passing."""
    for _ in range(30):
        await asyncio.sleep(0)


def held(slot, name):
    return {"slot": str(slot), "engine": "E", "patch": "P", "name": name, "voices": "4"}


def synth_ok(slot, name):
    return event("synth", ok=1, **held(slot, name))


def names(session):
    return {s["slot"]: s["name"] for s in session.library.synths}


async def loads_of(fake, session, text):
    """The slots that `eval_all` loads, without letting it finish."""
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks_of(text)))
    await ticks()
    slots = [s[1] for s in fake.sent if s[0] == "synth"]
    task.cancel()
    await ticks()
    return slots


THREE = 'synth 1 "a"\n\nsynth 2 "b"\n\nsynth 3 "c"'


@pytest.mark.parametrize("when", ["before the reply", "before the other replies", "after all"])
async def test_a_synth_event_wins_over_a_list_asked_for_earlier(fake, session, when):
    await loaded(fake, session, (2, "E", "old", 4), (3, "E", "c", 4))
    lists = Lists(fake)
    session.on_event(event("library"))
    await ticks()
    written = [held(1, "a"), held(2, "old"), held(3, "c")]  # before slot 2 got its new patch
    if when == "before the reply":
        session.on_event(synth_ok(2, "b"))
        await lists.answer("synths", *written)
    else:
        await lists.answer("synths", *written)
        if when == "after all":
            await lists.answer_others()
        session.on_event(synth_ok(2, "b"))
    await lists.answer_others()
    assert names(session) == {"1": "a", "2": "b", "3": "c"}
    assert await loads_of(fake, session, THREE) == []


async def test_the_list_of_synths_counts_before_the_other_lists_come(fake, session):
    await loaded(fake, session)
    lists = Lists(fake)
    session.on_event(event("library"))
    await ticks()
    await lists.answer("synths", held(1, "a"))
    assert names(session) == {"1": "a"}


@pytest.mark.parametrize("kept", [True, False])
@pytest.mark.parametrize("when", ["no list", "before the reply", "before the other replies"])
async def test_after_a_failed_load_the_slot_is_asked_for_again(fake, session, when, kept):
    # The slot keeps its previous patch "if possible": neither the library nor an older reply can tell.
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "b", 4))
    lists = Lists(fake)
    before = [held(1, "a"), held(2, "b")]
    now = before if kept else before[1:]
    if when != "no list":
        session.on_event(event("library"))
        await ticks()
        if when == "before the other replies":
            await lists.answer("synths", *before)
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    if when == "before the reply":
        await lists.answer("synths", *before)
    await lists.answer_others()
    assert len(lists.waiting("synths")) == 1  # asked by itself: no `library` event follows a failure

    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks_of('synth 1 "a"\n\nsynth 2 "b"')))
    await ticks()
    assert "synth" not in fake.commands()  # not known yet
    while lists.waiting("synths"):
        await lists.answer("synths", *now)
    assert [s[1] for s in fake.sent if s[0] == "synth"] == ([] if kept else [1])
    assert names(session) == ({"1": "a", "2": "b"} if kept else {"2": "b"})
    task.cancel()
    await ticks()


async def test_a_success_after_a_failure_needs_no_list(fake, session):
    await loaded(fake, session, (1, "E", "old", 4))
    lists = Lists(fake)
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    await ticks()
    session.on_event(synth_ok(1, "a"))
    assert await loads_of(fake, session, 'synth 1 "a"') == []
    await lists.answer("synths")  # written before the success
    assert names(session) == {"1": "a"}


async def test_the_older_of_two_lists_under_way_does_not_undo_the_newer(fake, session):
    lists = Lists(fake)
    syncing = asyncio.create_task(session.sync())
    await ticks()
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    session.on_event(synth_ok(2, "b"))
    session.on_event(event("library"))
    await ticks()
    assert len(lists.waiting("synths")) == 3  # sync's, the one after the failure, the `library` event's
    await lists.answer("synths", held(2, "b"), which=2)
    await lists.answer("synths", held(2, "b"), which=1)
    for name in ("instruments", "patches", "functions"):
        await lists.answer(name, which=1)
    await lists.answer("synths", held(1, "a"), held(2, "old"))
    await lists.answer_others()
    await syncing
    assert names(session) == {"2": "b"}


async def test_a_list_that_fails_does_not_make_another_miss_events(fake, session):
    lists = Lists(fake)
    syncing = asyncio.create_task(session.sync())
    await ticks()
    session.on_event(event("library"))
    await ticks()
    lists.waiting("synths")[1].set_result(RequestTimeout("slow"))  # the newer one
    await ticks()
    session.on_event(synth_ok(1, "a"))
    await lists.answer("synths", held(1, "old"), held(2, "b"))  # the older one, written before the event
    assert names(session) == {"1": "a", "2": "b"}
    await lists.answer_others()
    await syncing


async def test_a_list_that_times_out_stops_neither_the_others_nor_the_next_fetch(fake, session):
    await loaded(fake, session)
    lists = Lists(fake)
    session.on_event(event("library"))
    await ticks()
    session.on_event(event("library"))
    lists.waiting("patches")[0].set_result(RequestTimeout("slow"))
    await lists.answer("synths", held(1, "a"))
    assert names(session) == {"1": "a"}
    await lists.answer_others()
    await lists.answer("synths", held(1, "a"), held(2, "b"))
    assert names(session) == {"1": "a", "2": "b"}


ALL_LISTS = ["synths", "instruments", "patches", "functions"]


def unanswered(fake, *names, times=1):
    """These lists get no answer, the first `times` times. Returns all lists asked for, and a set of those waited for."""
    asked, waiting = [], set()

    async def answer(args, body):
        name = args[0]
        asked.append(name)
        waiting.add(name)
        await asyncio.sleep(0)
        waiting.discard(name)
        if name in names and asked.count(name) <= times:
            return RequestTimeout("late")
        return ok({"slot": 1, "name": f"of {name}"})

    fake.handlers["list"] = answer
    return asked, waiting


@pytest.fixture
def soon(monkeypatch):
    monkeypatch.setattr("tracker_live.session.LIST_PAUSE", 0.01)


@pytest.mark.parametrize("missing", [["patches"], ["synths"], ALL_LISTS])
async def test_lists_without_an_answer_are_asked_for_again(fake, session, soon, missing):
    asked, _ = unanswered(fake, *missing, times=2)
    await session.sync()
    session.changes.clear()
    await settle(lambda: all(getattr(session.library, name) for name in ALL_LISTS))
    assert session.changes
    await asyncio.sleep(0.1)
    assert sorted(asked) == sorted(ALL_LISTS + 2 * missing)
    assert all(getattr(session.library, name)[0]["name"] == f"of {name}" for name in ALL_LISTS)


async def test_a_list_that_is_refused_is_asked_for_again(fake, session, soon):
    replies = [err(code="busy")]
    fake.handlers["list"] = lambda args, body: replies.pop() if args[0] == "patches" and replies else ok({"name": "x"})
    await session.sync()
    await settle(lambda: session.library.patches)


async def test_one_of_a_library_event_too(fake, session, soon):
    await loaded(fake, session)
    unanswered(fake, "functions")
    session.on_event(event("library"))
    await settle(lambda: session.library.functions)


@pytest.mark.parametrize("busy", ["status", "hush", "eval", "synth event"])
async def test_lists_are_asked_for_again_only_when_nothing_else_waits(fake, session, soon, busy):
    asked, _ = unanswered(fake, *ALL_LISTS)
    gate = asyncio.Event()

    async def held_back(args, body):
        await gate.wait()
        return ok(cps=1)

    session.synth_timeout = 5
    if busy != "synth event":
        fake.handlers[busy] = held_back
    syncing = asyncio.create_task(session.sync())
    await ticks()
    other = {
        "hush": 'hush', "eval": 'd1 $ s "a"', "synth event": 'synth 1 "a"', "status": None
    }[busy]  # fmt: skip
    doing = asyncio.create_task(session.eval_block(blocks_of(other)[0])) if other else syncing
    await asyncio.sleep(0.1)
    assert len(asked) == 4
    gate.set()
    if busy == "synth event":
        session.on_event(synth_ok(1, "a"))
    await doing
    await settle(lambda: len(asked) == 8)
    await syncing


async def test_lists_are_asked_for_again_one_at_a_time_and_ever_more_seldom(fake, session, soon):
    asked, running, most, timeouts = [], 0, 0, []
    request = session._request

    async def timed(command, *args, timeout=2.0, **kw):
        nonlocal running, most
        if command != "list":
            return await request(command, *args, **kw)
        asked.append(time.monotonic())
        timeouts.append(timeout)
        if len(asked) > 4:
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.005)
            running -= 1
        raise RequestTimeout("late")

    session._request = timed
    await session.sync()
    await settle(lambda: len(asked) == 9)
    assert most == 1
    gaps = [b - a for a, b in zip(asked[4:], asked[5:])]
    assert gaps == sorted(gaps) and gaps[-1] > 0.15  # 0.02, 0.04, 0.08, 0.16 s between them
    assert set(timeouts[4:]) == {8.0}  # for a device that is only slow


@pytest.mark.parametrize("name", ALL_LISTS)
async def test_an_older_answer_does_not_hide_that_a_newer_list_is_missing(fake, session, soon, name):
    """A list is asked for again, a `library` event comes, its request gets no answer, and then the older one does."""
    lists = Lists(fake)
    syncing = asyncio.create_task(session.sync())
    await ticks()
    lists.waiting(name)[0].set_result(RequestTimeout("slow"))
    for other in ALL_LISTS:
        if other != name:
            await lists.answer(other, {"slot": "1", "name": "first"})
    await syncing
    await settle(lambda: lists.waiting(name))  # asked for again
    session.on_event(event("library"))
    await ticks()
    assert len(lists.waiting(name)) == 2
    lists.waiting(name)[1].set_result(RequestTimeout("slow"))
    for other in ALL_LISTS:
        if other != name:
            await lists.answer(other, {"slot": "1", "name": "new"})
    await ticks()
    await lists.answer(name, {"slot": "1", "name": "old"})
    assert name == "synths" or getattr(session.library, name) == []
    await settle(lambda: lists.waiting(name))
    await lists.answer(name, {"slot": "1", "name": "new"})
    assert [x["name"] for n in ALL_LISTS for x in getattr(session.library, n)] == ["new"] * 4
    await asyncio.sleep(0.1)
    assert not any(lists.waiting(n) for n in ALL_LISTS)


@pytest.mark.parametrize("older", [RequestTimeout("slow"), ok({"name": "old"})])
async def test_an_older_answer_changes_nothing_after_the_newer_one(fake, session, older):
    lists = Lists(fake)
    both = [asyncio.create_task(session._load_list("patches")) for _ in range(2)]
    await ticks()
    lists.waiting("patches")[1].set_result(ok({"name": "new"}))
    await ticks()
    lists.waiting("patches")[0].set_result(older)
    await asyncio.gather(*both, return_exceptions=True)
    assert session.library.patches == [{"name": "new"}] and session._missing == []


async def test_the_connection_ends_while_a_list_is_asked_for_again(fake, session, soon):
    asked, _ = unanswered(fake, *ALL_LISTS, times=100)
    await session.sync()
    await settle(lambda: len(asked) > 5)
    session.disconnected()
    await ticks()
    count = len(asked)
    await asyncio.sleep(0.1)
    assert len(asked) == count
    asked, _ = unanswered(fake, "patches")
    await session.sync()
    await settle(lambda: session.library.patches)
    await asyncio.sleep(0.05)
    assert sorted(asked) == sorted([*ALL_LISTS, "patches"])


async def test_lists_that_came_by_another_way_are_not_asked_for_again(fake, session, monkeypatch):
    monkeypatch.setattr("tracker_live.session.LIST_PAUSE", 0.1)
    asked, _ = unanswered(fake, *ALL_LISTS)
    await session.sync()
    session.on_event(event("library"))
    await asyncio.sleep(0.3)
    assert len(asked) == 8


async def test_nothing_of_the_old_connection_counts_after_a_reconnect(fake, session):
    await loaded(fake, session, (1, "E", "a", 4))
    lists = Lists(fake)
    syncing = [asyncio.create_task(session.sync())]
    await ticks()
    session.on_event(synth_ok(2, "b"))  # the newest there is, on the old connection
    session.on_event(event("synth", slot=3, ok=0, err="no memory"))
    await ticks()
    old = lists.waiting("synths")
    session.disconnected()  # and the Tracker restarts
    syncing.append(asyncio.create_task(session.sync()))
    await ticks()
    session.on_event(synth_ok(3, "c"))
    await lists.answer("synths", held(1, "a"), held(2, "b"), held(3, "old"))  # a reply from before, late
    assert all(f.done() for f in old)
    await lists.answer("synths")  # written before slot 3 was loaded
    await lists.answer_others()
    await asyncio.gather(*syncing)
    assert names(session) == {"3": "c"}
    assert await loads_of(fake, session, THREE) == [1, 2]


async def test_a_library_event_right_after_a_reconnect_is_not_lost(fake, session):
    lists = Lists(fake)
    session.on_event(event("library"))
    await ticks()
    session.disconnected()
    session.on_event(event("library"))  # the fetch of the old connection has not ended yet
    await ticks()
    await lists.answer("synths", held(1, "a"))
    assert names(session) == {"1": "a"}


async def test_eval_all_compares_with_what_came_while_the_tempo_was_set(fake, session):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "old", 4))
    gate = asyncio.Event()

    async def tempo(args, body):
        await gate.wait()
        return ok(cps=1)

    fake.handlers["eval"] = tempo
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks_of('setcps 1\n\nsynth 1 "a"\n\nsynth 2 "b"')))
    await ticks()
    session.on_event(synth_ok(1, "other"))
    session.on_event(synth_ok(2, "b"))
    gate.set()
    await ticks()
    assert fake.sent == [("eval", "setcps 1"), ("synth", 1, 0, "a")]
    task.cancel()
    await ticks()


@pytest.mark.parametrize("kept", [True, False])
async def test_when_the_load_that_made_it_busy_fails_the_slot_is_asked_for(fake, session, kept):
    await loaded(fake, session, (1, "E", "old", 4))
    gate = asyncio.Event()
    replies = [err(code="busy", msg="loading"), ok()]

    async def synth(args, body):
        await gate.wait()
        return replies.pop(0)

    fake.handlers["synth"] = synth
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks_of('synth 1 "a"')))
    await ticks()
    session.on_event(synth_ok(1, "a"))  # it was right, but then one more load failed
    fake.handlers["list"] = lambda args, body: ok(*([held(1, "a")] if kept and args[0] == "synths" else []))
    gate.set()
    await ticks()
    assert fake.commands().count("synth") == 1  # the success came before `busy`: it was another load's
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    await ticks()
    assert fake.commands().count("synth") == (1 if kept else 2)
    if not kept:
        session.on_event(synth_ok(1, "a"))
    assert [o.message for _, o in await asyncio.wait_for(task, 1)] == ["synth 1: a, 4 voices"]


async def other_load(fake, session, *replies):
    """Slot 1 holds "a", and `eval_block` has "b" under way there. Gives its task."""
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    replies = [ok(), *replies]
    fake.handlers["synth"] = lambda args, body: replies.pop(0)
    fake.handlers["eval"] = lambda args, body: ok(slot=1)
    (b,) = blocks_of('synth 1 "b"')
    task = asyncio.create_task(session.eval_block(b))
    await ticks()
    fake.sent.clear()
    return task


BACK = 'synth 1 "a"\n\nsynth 2 "c"\n\nd1 $ s "a"'  # slot 2 is right, and nothing loads there


async def test_eval_all_waits_for_our_other_load_and_loads_again(fake, session):
    other = await other_load(fake, session, ok())
    task = asyncio.create_task(session.eval_all(blocks_of(BACK)))
    await ticks()
    assert fake.sent == []  # the patterns wait too
    session.on_event(synth_ok(1, "b"))
    await ticks()
    assert fake.sent == [("synth", 1, 0, "a")]
    session.on_event(synth_ok(1, "a"))
    assert [o.message for _, o in await asyncio.wait_for(task, 1)] == ["synth 1: a, 4 voices", "d1 ok"]
    assert fake.commands() == ["synth", "eval"] and (await other).ok


async def test_eval_all_does_not_repeat_our_other_load_of_the_same_patch(fake, session):
    other = await other_load(fake, session)
    task = asyncio.create_task(session.eval_all(blocks_of(BACK.replace('synth 1 "a"', 'synth 1 "b"'))))
    await ticks()
    session.on_event(synth_ok(1, "b"))
    assert [o.message for _, o in await asyncio.wait_for(task, 1)] == ["synth 1: b, 4 voices", "d1 ok"]
    assert fake.commands() == ["eval"] and (await other).ok


@pytest.mark.parametrize("kept", [True, False])
async def test_eval_all_when_our_other_load_fails(fake, session, kept):
    other = await other_load(fake, session, ok())
    task = asyncio.create_task(session.eval_all(blocks_of(BACK)))
    await ticks()
    assert fake.sent == []
    now = [held(1, "a"), held(2, "c")] if kept else [held(2, "c")]
    fake.handlers["list"] = lambda args, body: ok(*(now if args[0] == "synths" else []))
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    await ticks()
    assert fake.commands().count("synth") == (0 if kept else 1)
    if not kept:
        assert "eval" not in fake.commands()
        session.on_event(synth_ok(1, "a"))
    assert [o.message for _, o in await asyncio.wait_for(task, 1)] == ["synth 1: a, 4 voices", "d1 ok"]
    assert (await other).message == "synth 1: no memory"


async def test_eval_all_when_our_other_load_never_answers(fake, session):
    other = await other_load(fake, session, *[err(code="busy", msg="loading")] * 2, ok())
    begin = time.monotonic()
    results = await session.eval_all(blocks_of(BACK))
    assert time.monotonic() - begin < 2 * session.synth_timeout  # one limit for all of it
    assert "synth 1: no answer" in results[0][1].message and results[1][1].ok
    assert not (await other).ok
    # It may still be loading, whatever the library says: the next time the Tracker is asked to load.
    fake.sent.clear()
    task = asyncio.create_task(session.eval_all(blocks_of(BACK)))
    await ticks()
    assert fake.sent == [("synth", 1, 0, "a")]  # busy
    session.on_event(synth_ok(1, "b"))
    await ticks()
    session.on_event(synth_ok(1, "a"))
    assert all(o.ok for _, o in await asyncio.wait_for(task, 1))
    assert await loads_of(fake, session, BACK) == []  # right, and nothing under way


@pytest.mark.parametrize("busy", [False, True])
async def test_the_link_drops_while_eval_all_waits_for_another_load(fake, session, busy):
    other = await other_load(fake, session, err(code="busy", msg="loading"))
    if busy:  # a load of the device's own: it says so when asked for another patch
        session.on_event(synth_ok(1, "b"))
        await ticks()
    task = asyncio.create_task(session.eval_all(blocks_of(BACK)))
    await ticks()
    assert fake.commands() == (["synth"] if busy else [])
    fake.handlers["eval"] = lambda args, body: LinkDown("gone")
    session.disconnected()
    results = await asyncio.wait_for(task, 0.1)
    assert [o.message for _, o in results] == [DOWN, DOWN]
    assert fake.commands().count("synth") == int(busy)
    await other
    # nothing of it is left for the next connection
    fake.handlers["list"] = lambda args, body: ok(*([held(1, "a"), held(2, "c")] if args[0] == "synths" else []))
    await session.sync()
    assert await loads_of(fake, session, BACK) == []


async def test_eval_all_after_our_other_load_is_refused(fake, session):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    gate = asyncio.Event()

    async def refuse(args, body):
        await gate.wait()
        return err(code="check", msg="no patch 'b'")

    fake.handlers["synth"] = refuse
    (b,) = blocks_of('synth 1 "b"')
    other = asyncio.create_task(session.eval_block(b))
    await ticks()
    task = asyncio.create_task(session.eval_all(blocks_of(BACK)))
    await ticks()
    assert "eval" not in fake.commands()
    gate.set()  # no event will come
    assert [o.ok for _, o in await asyncio.wait_for(task, 0.1)] == [True, True]
    assert fake.commands().count("synth") == 1 and not (await other).ok


async def test_after_busy_the_slot_is_not_skipped(fake, session):
    # `eval_block` was told `busy`: something loads there, though the library still has the old patch
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    fake.handlers["synth"] = lambda args, body: err(code="busy", msg="loading")
    (b,) = blocks_of('synth 1 "b"')
    assert not (await session.eval_block(b)).ok
    assert await loads_of(fake, session, BACK) == [1]


async def test_a_load_that_was_never_sent_is_not_under_way(fake, session):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    fake.handlers["synth"] = lambda args, body: ValueError("body of 9000 bytes; this device takes at most 4096")
    (b,) = blocks_of('synth 1 "b"')
    assert not (await session.eval_block(b)).ok
    assert await loads_of(fake, session, BACK) == []


async def reconnect_and_eval_all(fake, session):
    """The link is back and the Tracker holds what `BACK` asks for: the slots that `^A` loads."""
    here = [held(1, "a"), held(2, "c")]
    fake.handlers["list"] = lambda args, body: ok(*(here if args[0] == "synths" else []))
    fake.handlers["synth"] = lambda args, body: ok()
    await session.sync()
    return await loads_of(fake, session, BACK)


@pytest.mark.parametrize("press", ["^A", "^E"])
async def test_what_was_pressed_offline_leaves_no_mark(fake, session, press):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    session.disconnected()
    for command in ("list", "synth", "eval", "status"):
        fake.handlers[command] = lambda args, body: LinkDown("gone")
    blocks = blocks_of(BACK)
    if press == "^A":
        assert [o.message for _, o in await session.eval_all(blocks)] == [DOWN] * 3
    else:
        assert (await session.eval_block(blocks[0])).message == DOWN
    assert await reconnect_and_eval_all(fake, session) == []


@pytest.mark.parametrize("first", ["disconnected()", "the exception"])
@pytest.mark.parametrize("during", ["the request", "the load"])
async def test_a_load_cut_off_by_the_link_leaves_no_mark(fake, session, during, first):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    reply = asyncio.get_running_loop().create_future()

    async def synth(args, body):
        return await reply

    fake.handlers["synth"] = synth
    (b,) = blocks_of('synth 1 "a"')
    task = asyncio.create_task(session.eval_block(b))
    await ticks()
    if during == "the load":
        reply.set_result(ok())
        await ticks()
        cut = session._loads[1][0].future
    else:
        cut = reply
    if first == "the exception":
        cut.set_exception(LinkDown("gone"))
        await ticks()
        session.disconnected()
    else:
        session.disconnected()
        await ticks()
        if not cut.done():
            cut.set_exception(LinkDown("gone"))
    assert (await task).message == DOWN
    assert await reconnect_and_eval_all(fake, session) == []


@pytest.mark.parametrize("code,asked", [("check", True), ("range", False)])
async def test_a_refusal_for_the_patch_says_that_nothing_loads(fake, session, code, asked):
    await loaded(fake, session, (1, "E", "a", 4), (2, "E", "c", 4))
    replies = [err(code="busy", msg="loading"), err(code=code, msg="no")]
    fake.handlers["synth"] = lambda args, body: replies.pop(0)
    (b,) = blocks_of('synth 1 "x"')
    for _ in range(2):
        assert not (await session.eval_block(b)).ok
    fake.handlers["synth"] = lambda args, body: ok()
    # The list tells what the load left there. `range` can come before the device looks whether it is busy.
    assert await loads_of(fake, session, BACK) == ([] if asked else [1])
    assert (("list", "synths") in fake.sent) == asked


async def test_a_failed_load_asks_only_for_the_synths(fake, session):
    await loaded(fake, session, (1, "E", "a", 4))
    fake.sent.clear()
    session.on_event(event("synth", slot=1, ok=0, err="no memory"))
    await ticks()
    assert fake.sent == [("list", "synths")]


async def test_one_failed_status_does_not_make_another_miss_events(fake, session):
    asked = []

    async def status(args, body):
        asked.append(asyncio.get_running_loop().create_future())
        return await asked[-1]

    fake.handlers["status"] = status
    older = asyncio.create_task(session.sync())
    await ticks()
    newer = asyncio.create_task(session._load_status())  # `sync` would ask again
    await ticks()
    asked[1].set_result(RequestTimeout("slow"))
    with pytest.raises(RequestTimeout):
        await newer
    session.on_event(slot_event(1, hash=2))
    item = {"state": "playing", "next": "0", "muted": 0}
    asked[0].set_result(ok({"slot": 1, "hash": "1", **item}, {"slot": 2, "hash": "3", **item}))
    await older
    assert {n: x.hash for n, x in session.slots.items()} == {1: 2, 2: 3}


@pytest.mark.parametrize("seed", range(40))
async def test_any_order_of_events_and_replies(fake, session, seed):
    """A Tracker that changes its synths at random, and a wire that is read one line at a time."""
    rng = random.Random(seed)
    lists = Lists(fake)
    device: dict[int, str] = {}
    wire: list = []  # (what to do when the line is read, the device's synths when it was written)
    tasks = []

    def write(action):
        wire.append((action, dict(device)))

    def load():
        slot = rng.randint(1, 3)
        if rng.random() < 0.4:
            if rng.random() < 0.5:
                device.pop(slot, None)
            write(lambda: session.on_event(event("synth", slot=slot, ok=0, err="no")))
        else:
            name = device[slot] = rng.choice("abc")
            write(lambda: session.on_event(synth_ok(slot, name)))
            write(lambda: session.on_event(event("library")))

    answered = 0

    def answer():  # the device takes requests in order
        nonlocal answered
        if answered < len(lists.asked):
            name, future = lists.asked[answered]
            answered += 1
            items = [held(s, n) for s, n in sorted(device.items())] if name == "synths" else []
            write(lambda: future.done() or future.set_result(ok(*items)))

    def reconnect():
        nonlocal answered
        wire.clear()
        answered = len(lists.asked)
        if rng.random() < 0.5:
            device.clear()
        for _, future in lists.asked:
            if not future.done():
                future.set_result(LinkDown("gone"))
        session.disconnected()
        tasks.append(asyncio.create_task(session.sync()))

    async def read():
        action, truth = wire.pop(0)
        action()
        await ticks()
        for slot in (1, 2, 3):
            for name in "abc":
                if session._has_synth(slot, name, None):
                    assert truth.get(slot) == name

    tasks.append(asyncio.create_task(session.sync()))
    await ticks()
    for _ in range(80):
        rng.choices([load, answer, reconnect], [3, 6, 0.3])[0]()
        await ticks()
        while wire and rng.random() < 0.6:
            await read()
    while wire or answered < len(lists.asked):
        answer()
        while wire:
            await read()
    await asyncio.gather(*tasks)
    assert names(session) == {str(s): n for s, n in device.items()}
    assert all(session._has_synth(s, n, 4) for s, n in device.items())


# ---- lit --------------------------------------------------------------------------------------


def test_lit_spans(session):
    text = '-- ü😀\nd1 $ s "ké😀 bd"\n\nd2 $ s "x"'
    blocks = blocks_of(text)
    b = blocks[0]
    put(session, 1, hash=fnv1a(b.body))
    raw = b.body.encode()
    a = raw.index("bd".encode())
    m = lit(1000, LitStep(1, fnv1a(b.body), a, a + 2, 990, 125), LitStep(1, fnv1a(b.body), 0, 2, 900, 50))
    spans = session.lit_spans(m, blocks)
    start = text.index("bd")
    assert spans == [(start, start + 2, 115)]
    assert text[start : start + 2] == "bd"


def test_lit_spans_wrap_and_unknown_hashes(session):
    blocks = blocks_of('d1 $ s "bd"')
    b = blocks[0]
    h = fnv1a(b.body)
    put(session, 1, hash=h)
    m = lit(0xFFFFFFF0, LitStep(1, h, 7, 9, 0xFFFFFFF8, 30), LitStep(1, h, 7, 9, 8, 30), LitStep(1, h, 7, 9, 5, 30),
            LitStep(1, 0xDEAD, 7, 9, 0xFFFFFFF8, 30), LitStep(2, h, 7, 9, 0xFFFFFFF8, 30))
    # now is 16 ms before the wrap: the first step ends 22 after it (38 ms from now), the third at 35 (51)
    # and the second at 38 (54); a step of another version or slot is not shown
    assert [(s, e, ms) for s, e, ms in session.lit_spans(m, blocks)] == [(7, 9, 38), (7, 9, 54), (7, 9, 51)]


def test_lit_spans_of_identical_blocks_use_the_one_with_the_marker(session):
    blocks = blocks_of('d1 $ s "bd"\n\nd1 $ s "bd"')
    h = fnv1a(blocks[0].body)
    put(session, 1, hash=h)
    spans = session.lit_spans(lit(0, LitStep(1, h, 7, 9, 0, 50)), blocks)
    assert spans == [(blocks[1].start + 7, blocks[1].start + 9, 50)]


def test_lit_spans_of_short_steps_that_are_just_over(session):
    blocks = blocks_of('d1 $ s "bd"')
    h = fnv1a(blocks[0].body)
    put(session, 1, hash=h)
    m = lit(1000, LitStep(1, h, 7, 9, 930, 20), LitStep(1, h, 7, 9, 920, 20))  # 70 and 80 ms ago
    assert session.lit_spans(m, blocks) == [(7, 9, 0)]


@pytest.mark.parametrize("slot", [None, {"muted": True}, {"state": "stopped"}, {"state": "queued"}])
def test_no_lit_spans_of_a_slot_that_does_not_sound(session, slot):
    blocks = blocks_of('d1 $ s "bd"')
    h = fnv1a(blocks[0].body)
    if slot is not None:
        put(session, 1, hash=h, **slot)
    assert session.lit_spans(lit(0, LitStep(1, h, 7, 9, 0, 50)), blocks) == []


@pytest.mark.xdist_group("time")
def test_the_work_per_lit_event_does_not_grow_with_the_steps(session):
    blocks = blocks_of("\n\n".join(f'd{i % 8 + 1} $ s "bd*{i}"' for i in range(1000)))
    for n in range(1, 9):
        put(session, n, hash=fnv1a(blocks[n - 1].body))

    def fastest(steps):
        m = lit(0, *(LitStep(i % 8 + 1, fnv1a(blocks[i % 8].body), 8, 10, 0, 50) for i in range(steps)))
        times = []
        for _ in range(20):
            start = time.perf_counter()
            assert len(session.lit_spans(m, blocks)) == steps
            times.append(time.perf_counter() - start)
        return min(times)

    assert fastest(32) < 6 * fastest(1)  # going through all blocks for each step: about 32 times


def test_versions_of_a_long_block_take_no_memory_but_long_blocks_cost_no_time(session, monkeypatch):
    counted = []
    monkeypatch.setattr("tracker_live.session._Hashes.ROOM", 400_000)
    monkeypatch.setattr("tracker_live.session.fnv1a", lambda body: counted.append(len(body)) or fnv1a(body))
    for n in range(1, 9):
        put(session, n)
    others = "\n\n".join(f'd{i % 8 + 1} $ s "{"bd " * 100}{i}"' for i in range(200))
    tracemalloc.start()
    try:
        for i in range(60):  # as if a letter was typed each time
            session.markers(blocks_of(f'{others}\n\nd1 $ s "{"bd " * 7000}{i}"'))
        assert tracemalloc.get_traced_memory()[0] < 900_000  # all of it would be 1.3 million
    finally:
        tracemalloc.stop()
    assert len(counted) == 200 + 60


# ---- the real link ----------------------------------------------------------------------------


@pytest.fixture
def sim(built, tmp_path, request):
    command = [built("tracker-sim"), "--exit-with-stdin", "--link", tmp_path / "sim"]
    if project := request.node.get_closest_marker("project"):
        (tmp_path / "p.project").write_text(project.args[0])
        command += ["--project", tmp_path / "p.project"]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline().startswith("port ")
    yield str(tmp_path / "sim")
    process.kill()
    process.wait()
    process.stdin.close()
    process.stdout.close()


async def test_with_the_link_and_the_simulator(sim):
    states = []
    holder = {}

    def on_state(state, fields):
        states.append((state, fields))

    link = Link(lambda: sim, lambda m: holder["session"].on_event(m), on_state)
    session = holder["session"] = Session(link.request, lambda: None, synth_timeout=5)
    await link.start()
    try:
        hello = await settle(lambda: states and states[-1][0] == "connected" and states[-1][1], 5)
        await session.sync(hello)
        assert session.limits["synths"] == 8 and session.library.instruments
        first = session.library.patches[0]
        patch = f"{first['engine'].lower()}/{first['name']}"  # some names belong to two engines
        text = 'setcps 1\n\nsynth 5 "' + patch + '"\n\nd1 $ s "' + session.library.instruments[0]["name"] + '*4"'
        blocks = blocks_of(text)
        results = await session.eval_all(blocks)
        assert [o.message for _, o in results] == ["1 cps", f"synth 5: {first['name']}, 4 voices", "d1 ok"]
        pattern = blocks[-1]
        await link.request("lit", "on")
        marker = await settle(lambda: session.marker(pattern, blocks) in ("queued", "playing") and session.marker(pattern, blocks), 5)
        assert marker in ("queued", "playing")
        await settle(lambda: session.marker(pattern, blocks) == "playing", 5)
        seen = []

        def collect(m):
            spans = session.lit_spans(m, blocks)
            seen.extend(spans)

        original = holder["session"].on_event
        holder["session"].on_event = lambda m: (original(m), collect(m) if m.name == "lit" else None)
        await settle(lambda: seen, 5)
        start, end, ms = seen[0]
        assert pattern.start <= start < end <= pattern.end and ms > 0
    finally:
        await link.stop()


PROJECT = """tracks 8
synthslots 8
budget 24
instrument oneshot "kick.wav"
patch FAT 8 "Glass Pad"
patch VAP 6 "Glass Pad"
patch FAT 4 "Café Pad"
patch FAT 4 "Warm.patch"
patch FAT 4 "Ünïcode Löng Pätch"
patch FAT 4 "a/b"
"""


@pytest.mark.project(PROJECT)
async def test_names_the_device_shortens_differently_load_and_stay_loaded(sim):
    states = []
    holder = {}
    link = Link(lambda: sim, lambda m: holder["session"].on_event(m), lambda state, fields: states.append((state, fields)))
    session = holder["session"] = Session(link.request, lambda: None, synth_timeout=5)
    sent = []

    async def request(command, *args, **kw):
        sent.append(command)
        return await link.request(command, *args, **kw)

    session._request = request
    await link.start()
    try:
        hello = await settle(lambda: states and states[-1][0] == "connected" and states[-1][1], 5)
        await session.sync(hello)
        text = 'synth 1 "Café Pad" 3\n\nsynth 2 "Warm.patch"\n\nsynth 3 "Ünïcode Löng Pätch"\n\nsynth 4 "fat/a/b"\n\nd1 $ s "syn1"'
        blocks = blocks_of(text)
        results = await session.eval_all(blocks)
        assert [o.message for _, o in results] == [
            "synth 1: caf___pad, 3 voices",
            "synth 2: warm, 4 voices",
            "synth 3: __n__code_l__ng, 4 voices",
            "synth 4: a_b, 4 voices",
            "d1 ok",
        ]
        assert sent.count("synth") == 4
        sent.clear()
        await session.eval_all(blocks)  # all right already: nothing is loaded again
        assert "synth" not in sent
    finally:
        await link.stop()


# ---- numbers that can't be -----------------------------------------------------------------------

BAD_SLOTS = ["zz", "0", "-1", "²", "257", "400000000", "9" * 5000]
LIMITS = {"patterns": "16", "tracks": "8", "synths": "12", "voices": "8", "body": "4096"}


@pytest.mark.parametrize("bad", BAD_SLOTS)
async def test_one_bad_item_does_not_spoil_a_list(fake, session, bad):
    good, odd = held(12, "pad"), held(bad, "odd")
    fake.handlers["list"] = lambda args, body: ok(odd, good, {"name": "none"}) if args == ("synths",) else ok()
    fake.handlers["status"] = lambda args, body: ok(
        {"slot": bad, "state": "playing", "hash": "2"}, {"slot": 16, "state": "playing", "hash": "1"}, cps=1
    )
    await session.sync(LIMITS)
    assert session.library.synths == [good]
    assert list(session.slots) == [16] and session.cps == 1
    assert not session._missing


async def test_a_bad_count_of_voices_leaves_an_item_out(fake, session):
    items = {
        "synths": [held(1, "a") | {"voices": "400000000"}, held(2, "b")],
        "patches": [{"name": "a", "voices": "²"}, {"name": "b", "voices": "16"}],
    }
    fake.handlers["list"] = lambda args, body: ok(*items.get(args[0], []))
    await session.sync(LIMITS)
    assert [s["name"] for s in session.library.synths] == ["b"]
    assert [p["name"] for p in session.library.patches] == ["b"]


@pytest.mark.parametrize("bad", BAD_SLOTS)
async def test_events_with_a_bad_slot_are_ignored(session, bad):
    session.on_event(event("slot", slot=bad, state="playing", hash="1"))
    session.on_event(event("synth", slot=bad, ok=1, engine="E", patch="P", name="p", voices=4))
    session.on_event(event("synth", slot=bad, ok=0, err="x"))
    session.on_event(event("synth", slot=1, ok=1, engine="E", patch="P", name="p", voices="9" * 5000))
    assert session.slots == {} and session.library.synths == [] and not session._asking


async def test_slots_beyond_those_of_hello_are_ignored(fake, session):
    await session.sync(LIMITS)
    session.on_event(event("slot", slot=17, state="playing", hash="1"))
    session.on_event(event("synth", slot=13, ok=1, engine="E", patch="P", name="p", voices=4))
    assert session.slots == {} and session.library.synths == []
    session.on_event(event("slot", slot=16, state="playing", hash="1"))
    session.on_event(event("synth", slot=12, ok=1, engine="E", patch="P", name="p", voices=4))
    assert list(session.slots) == [16] and len(session.library.synths) == 1


@pytest.mark.parametrize("bad", ["1e999", "inf", "nan", "-1", "1001", "9" * 5000])
async def test_an_impossible_tempo_is_not_shown(fake, session, bad):
    fake.handlers["status"] = lambda args, body: ok(cps=bad)
    fake.handlers["eval"] = lambda args, body: ok(cps=bad)
    await session.sync(LIMITS)
    assert await session.eval_block(blocks_of("setcps 1")[0]) == Outcome(True, "setcps ok")
    assert session.cps is None


async def test_a_mistake_at_an_impossible_place_has_none(fake, session):
    (b,) = blocks_of("d1 $ fats")
    fake.handlers["eval"] = lambda args, body: err(code="check", pos=f"5:{'9' * 5000}", msg="no")
    assert await session.eval_block(b) == Outcome(False, "no")
    session.on_event(slot_event(1, hash=1, err="x", errhash="1", pos=f"{'9' * 5000}:3"))
    assert session.slots[1].error == "x" and session.slots[1].error_pos is None


async def test_lit_with_an_impossible_time_lights_nothing(session):
    (b,) = blocks_of('d1 $ s "bd"')
    put(session, 1, hash=fnv1a(b.body))
    step = LitStep(1, fnv1a(b.body), 8, 10, 0, 125)
    assert session.lit_spans(lit(0, step), [b])
    for bad in ("²", "9" * 5000, 2**32):
        assert session.lit_spans(lit(bad, step), [b]) == []


# ---- a Tracker+ ------------------------------------------------------------------------------------

PLUS = {"patterns": "16", "tracks": "16", "synths": "12", "voices": "8", "body": "4096", "voicetotal": "32", "live": "on"}


async def test_what_hello_says_of_a_tracker_plus(session):
    await session.sync(PLUS)
    t = session.tracker
    assert (t.tracks, t.voice_total, t.live_on) == (16, 32, True)
    session.disconnected()
    assert (t.tracks, t.voice_total, t.playing, t.cycle) == (None, 0, None, None)


async def test_the_transport(fake, session):
    t = session.tracker
    assert t.playing is None
    fake.handlers["status"] = lambda args, body: ok(cps=0.5, play=1, cycle="0.5731")
    await session.sync(PLUS)
    assert (t.playing, t.cycle) == (True, 0.5731)
    before = len(session.changes)
    session.on_event(event("transport", play=0, cycle=0))
    assert (t.playing, t.cycle) == (False, 0) and len(session.changes) > before
    session.on_event(event("transport", play=2, cycle=5))  # means nothing
    assert (t.playing, t.cycle) == (False, 0)
    session.on_event(event("transport", play=1, cycle="1e9"))
    assert (t.playing, t.cycle) == (True, 0)  # as if there were no `cycle`
    assert session.cps == 0.5
    session.on_event(event("transport", play=1, cycle=3, cps="0.75"))  # turned on the Tracker
    assert session.cps == 0.75
    session.on_event(event("transport", play=1, cycle=3, cps="fast"))
    assert session.cps == 0.75


async def test_what_waits_for_play_is_shown_as_waiting(session):
    a, b = blocks_of('d1 $ s "a"\n\nd1 $ s "b"')
    await session.sync(PLUS)
    put(session, 1, hash=fnv1a(a.body))
    assert session.markers([a, b]) == {0: "playing"} and session.sounds(1)
    session.on_event(event("transport", play=0, cycle=0))
    assert session.markers([a, b]) == {0: "queued"} and not session.sounds(1)
    assert session.slot_states([], {})[1] == "queued"
    put(session, 1, hash=fnv1a(a.body), next=fnv1a(b.body))
    assert session.markers([a, b]) == {1: "queued"}  # what will play
    session.on_event(event("transport", play=1, cycle=0))
    assert session.markers([a, b]) == {0: "playing", 1: "queued"}


async def test_other_tracks_or_voices_the_synths_are_asked_again(fake, session):
    await session.sync(PLUS)
    fake.sent.clear()
    fake.handlers["list"] = lambda args, body: ok(held(1, "pad"))
    session.on_event(event("tracks", tracks=8, voicetotal=24))
    assert (session.tracker.tracks, session.tracker.voice_total) == (8, 24)
    await settle(lambda: session.library.synths == [held(1, "pad")])
    assert fake.sent == [("list", "synths")]
    fake.sent.clear()
    session.on_event(event("tracks", tracks=8, voicetotal=24))  # a synth's voices have changed
    await settle(lambda: fake.sent == [("list", "synths")])
    fake.sent.clear()
    for bad in ({"tracks": 257, "voicetotal": 24}, {"tracks": 4}, {"voicetotal": 1}):
        session.on_event(event("tracks", **bad))
    await asyncio.sleep(0.02)
    assert (session.tracker.tracks, session.tracker.voice_total) == (8, 24) and not fake.sent


async def test_a_library_event_while_the_synths_are_asked(fake, session):
    """Neither fetch swallows the other."""
    await session.sync(PLUS)
    fake.sent.clear()
    gate = asyncio.Event()

    async def slow(args, body):
        await gate.wait()
        return ok()

    fake.handlers["list"] = slow
    session.on_event(event("tracks", tracks=8, voicetotal=24))
    await settle(lambda: fake.sent)
    session.on_event(event("library"))
    session.on_event(event("tracks", tracks=4, voicetotal=24))
    gate.set()
    await settle(lambda: session._fetching.done())
    assert [s[1] for s in fake.sent] == ["synths", "synths", "instruments", "patches", "functions"]


async def test_slots_without_a_track(session):
    await session.sync(PLUS | {"tracks": "8"})
    put(session, 9, state="stopped", error="the project has 8 tracks", error_hash=5)
    states = session.slot_states([], {})
    assert [n for n, state in states.items() if state == "unavailable"] == list(range(9, 17))
    assert states[8] is None
    session.on_event(event("tracks", tracks=16, voicetotal=32))
    assert "unavailable" not in session.slot_states([], {}).values()
    await session.sync(PLUS | {"tracks": "8", "voicetotal": "0"})  # its patterns share the tracks
    assert "unavailable" not in session.slot_states([], {}).values()


async def test_the_projects_synths(fake, session):
    fake.handlers["synth"] = lambda args, body: err(code="unsupported", msg="the project's synths play: none can be loaded")
    synth, pattern = blocks_of('synth 1 "fat/pad"\n\nd1 $ s "syn1"')
    refused = Outcome(False, "Live mode plays the project's synths; set them up on the Tracker.")
    assert refused.message == PROJECT_SYNTHS
    assert await session.eval_block(synth) == refused
    results = await session.eval_all([synth, pattern])
    assert [o for _, o in results] == [refused, Outcome(True, "ok")]


async def test_nothing_is_asked_while_live_is_off(fake, session, monkeypatch):
    monkeypatch.setattr("tracker_live.session.STATUS_PAUSE", 0.01)
    await session.sync(PLUS | {"live": "off"})
    assert not session.tracker.live_on and fake.sent == [] and not session.status_known
    session.on_event(event("tracks", tracks=8, voicetotal=32))
    session.on_event(event("library"))
    await asyncio.sleep(0.03)
    assert fake.sent == []


async def test_live_is_switched_off_and_on(fake, session, monkeypatch):
    monkeypatch.setattr("tracker_live.session.STATUS_PAUSE", 0.01)
    fake.handlers["status"] = lambda args, body: ok({"slot": 1, "state": "playing", "hash": "1"}, cps=1)
    await session.sync(PLUS)
    assert session.plays()
    session.on_event(event("live", on=0))
    assert not session.tracker.live_on and not session.plays() and session.slot_states([], {}) == {}
    assert session.cps is None
    session.on_event(event("live", on=7))
    assert not session.tracker.live_on
    session.on_event(event("live", on=1))
    assert session.tracker.live_on
    await session.sync()
    assert session.plays() and session.cps == 1


async def test_the_status_is_no_longer_asked_for_when_live_goes_off(fake, session, monkeypatch):
    monkeypatch.setattr("tracker_live.session.STATUS_PAUSE", 0.01)
    fake.handlers["status"] = lambda args, body: err(code="off")
    learning = asyncio.create_task(session.sync(PLUS))
    await settle(lambda: fake.commands().count("status") >= 2)
    session.on_event(event("live", on=0))
    await asyncio.wait_for(learning, 1)


async def test_a_stopped_live_mode_says_so(fake, session):
    """The Tracker's own reason, when it is more than the switch: a restart is needed."""
    stopped = "Live mode has stopped: switch the Tracker off and on again"
    fake.handlers["eval"] = lambda args, body: err(code="off", msg=stopped)
    outcome = await session.eval_block(blocks_of('d1 $ s "a"')[0])
    assert outcome.message == stopped and not outcome.ok and outcome.unanswered


@pytest.mark.parametrize("how", ["answered", "no session"])
async def test_what_is_sent_while_live_is_off(fake, session, how):
    """It says nothing about the block, and the rest isn't sent."""

    def off(args, body):
        return err(code="off", msg="Live mode is off in Config > Mods") if how == "answered" else LiveOff("off")

    fake.handlers = dict.fromkeys(("eval", "synth", "mute", "hush", "list", "status"), off)
    refused = Outcome(False, "Live mode is off on the Tracker")
    assert refused.message == LIVE_OFF
    blocks = blocks_of('setcps 1\n\nsynth 1 "pad"\n\nd1 $ s "a"')
    for outcome in [*[await session.eval_block(b) for b in blocks], await session.hush(), await session.toggle_mute(1)]:
        assert outcome == refused and outcome.unanswered
    fake.sent.clear()
    results = await session.eval_all(blocks)
    assert [o for _, o in results] == [refused] * 3 and all(o.unanswered for _, o in results)
    assert fake.commands() == ["eval"]
