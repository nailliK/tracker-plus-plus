# SPDX-License-Identifier: GPL-3.0-or-later
"""Session against a scripted request, and once against the real link and the simulator."""

import asyncio
import subprocess
import time

import pytest

from tracker_live.document import Block, fnv1a, split_blocks
from tracker_live.link import Link, LinkDown, Reply, RequestTimeout
from tracker_live.protocol import LitStep, Message
from tracker_live.session import Library, Outcome, Session

pytestmark = pytest.mark.filterwarnings("error")

DOWN = "Not connected to a Tracker"


def ok(*items, **fields):
    return Reply(True, {k: str(v) for k, v in fields.items()}, [dict(i) for i in items])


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


def test_warn_is_the_notice(session):
    session.on_event(event("warn", code="voices", slot=4, msg="dropped oldest note"))
    assert session.notice == "dropped oldest note"


async def test_library_event_fetches_the_lists_again(fake, session):
    fake.handlers["list"] = lambda args, body: ok({"name": args[0]})
    session.on_event(event("library"))
    await settle(lambda: session.library.synths)
    assert sorted(fake.sent) == [("list", n) for n in ("functions", "instruments", "patches", "synths")]
    assert session.library.functions == [{"name": "functions"}]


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
    assert out == Outcome(True, "synth 4 ok")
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
    assert await session.eval_block(two) == Outcome(False, "slot 2 is loading")
    session.on_event(event("synth", slot=2, ok=1, engine="FAT", patch="X", name="x", voices=4))
    assert await first == Outcome(True, "synth 2 ok")


async def test_waits_for_different_slots_are_independent(fake, session):
    one, two = blocks_of('synth 1 "x"\n\nsynth 2 "y"')
    first = asyncio.create_task(session.eval_block(one))
    second = asyncio.create_task(session.eval_block(two))
    await settle(lambda: len(fake.sent) == 2)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="Y", name="y", voices=4))
    assert await second == Outcome(True, "synth 2 ok")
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
    assert fake.commands() == ["eval", "status"]
    assert session.slots[1].next == 5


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
    assert await first == Outcome(True, "synth 2 ok")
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
    await settle(lambda: len(fake.sent) == 2)
    await asyncio.sleep(0.01)
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="X", name="x", voices=4))
    await asyncio.sleep(0.02)
    assert not second.done()
    session.on_event(event("synth", slot=2, ok=1, engine="E", patch="Y", name="y", voices=4))
    assert await second == Outcome(True, "synth 2 ok")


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
    assert await session.eval_block(b) == Outcome(False, "slot 2 is loading")


async def test_after_a_restart_the_synths_are_loaded_again(fake, session):
    blocks = blocks_of('synth 1 "glass_pad"')
    await loaded(fake, session, (1, "FAT", "glass_pad", 4))
    session.disconnected()  # the Tracker restarted and is empty: what the library holds is from before
    fake.sent.clear()
    fake.handlers["synth"] = lambda args, body: (
        asyncio.get_running_loop().call_soon(session.on_event, event("synth", slot=1, ok=1, name="glass_pad", voices=4)),
        ok(),
    )[1]
    results = await session.eval_all(blocks)
    assert fake.commands() == ["synth"] and results[0][1].ok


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
        assert [o.message for _, o in results] == ["1 cps", "synth 5 ok", "d1 ok"]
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
        assert [o.message for _, o in results] == ["synth 1 ok", "synth 2 ok", "synth 3 ok", "synth 4 ok", "d1 ok"]
        assert sent.count("synth") == 4
        sent.clear()
        await session.eval_all(blocks)  # all right already: nothing is loaded again
        assert "synth" not in sent
    finally:
        await link.stop()
