# SPDX-License-Identifier: GPL-3.0-or-later
"""The connection to the Tracker: finds it, matches replies to requests, and reconnects by itself.

Everything here runs on the event loop, except for what may block: each open port has a thread that
opens, reads and closes it (`_Port`), and writes run in a worker thread.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import random
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Literal

import serial
from serial.tools import list_ports

from tracker_live.protocol import MAX_ID, PROTOCOL_VERSION, Message, encode_request, parse_line, read_limits

LinkState = Literal["searching", "connected", "version_mismatch", "bad_limits", "port_in_use", "off"]

USB_IDS = {(0x16D0, 0x1118), (0x16D0, 0x1119)}
MAX_LINE = 1024  # bytes, including the LF

REPLY_TIMEOUT = 2.0  # seconds, all of these
WRITE_TIMEOUT = 2.0  # a device that takes no input for so long is lost
RETRY_INTERVAL = 1.0
OFF_INTERVAL = 2.0  # between two `hello`s while Live mode is off in the Tracker's settings
BYE_PATIENCE = 5.0  # for the port to go away after `bye`
SILENCE = 0.25  # after a reply that says the device discards its input
PATH_CHECK_INTERVAL = 0.5
CLOSE_TIMEOUT = 2.0

DISCARDING_CODES = {"timeout", "toolong", "range"}

THREAD_NAME = "tracker-live port"
IN_USE = "the port is in use"  # reasons for losing a connection
BYE = "the Tracker changes its USB mode"

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reply:
    ok: bool
    fields: dict[str, str]
    items: list[dict[str, str]]


class LinkDown(Exception):
    """There is no usable connection, or it was lost before the reply came."""


class LiveOff(LinkDown):
    """There is a Tracker, but Live mode is switched off in its settings."""


class RequestTimeout(Exception):
    """The device didn't reply in time. It may still have carried out the request."""


def find_tracker() -> str | None:
    """The Tracker's port, by USB ID; the first by name if there are several. Opens nothing."""
    return min(
        (p.device for p in list_ports.comports() if (p.vid, p.pid) in USB_IDS and p.device.startswith("/dev/cu.")),
        default=None,
    )


class _Port:
    """One serial port, opened once. Its thread opens, reads and closes it, so nothing is closed while in use.

    The callbacks run on the event loop. `on_lost` is the last one, also if the port can't be opened.
    """

    _MAX_REST = 65536

    def __init__(
        self,
        path: str,
        on_open: Callable[[], object],
        on_lines: Callable[[list[bytes]], object],
        on_lost: Callable[[str], object],
    ) -> None:
        self._path = path
        self._on_open, self._on_lines, self._on_lost = on_open, on_lines, on_lost
        self._loop = asyncio.get_running_loop()
        self._closing = False
        self._serial: serial.Serial | None = None  # None while it may not be used
        self._using = threading.Lock()  # for _serial and _closing; held briefly
        self._writing = threading.Lock()  # held during a write, and to close
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._thread.start()

    def write(self, data: bytes) -> None:
        """Blocks until everything is written; raises OSError otherwise. Not for the event loop."""
        with self._writing:
            port = self._serial
            if port is None:
                raise OSError("the port is closed")
            port.write(data)

    def close(self) -> None:
        """Make the thread close the port and end, and cut off a write. Doesn't wait for that."""
        with self._using:
            self._closing = True
            if self._serial:
                self._serial.cancel_read()

    async def closed(self) -> None:
        # With a limit: a driver that hangs must not keep the editor from ending.
        await asyncio.to_thread(self._thread.join, CLOSE_TIMEOUT)

    def _post(self, callback: Callable[..., object], *args: object) -> None:
        with suppress(RuntimeError):  # the event loop has ended
            self._loop.call_soon_threadsafe(callback, *args)

    def _run(self) -> None:
        # Any exception means that the port can't be used: pyserial also lets termios.error, TypeError
        # and others through when a device disappears.
        try:
            port = serial.Serial(
                self._path, exclusive=True, timeout=PATH_CHECK_INTERVAL, write_timeout=WRITE_TIMEOUT
            )
        except Exception as e:
            in_use = isinstance(e, OSError) and e.errno in (errno.EWOULDBLOCK, errno.EBUSY)
            self._post(self._on_lost, IN_USE if in_use else str(e))
            return
        with self._using:
            self._serial = port
        reason = "the port was closed"
        try:
            self._post(self._on_open)
            self._read(port)
        except Exception as e:
            reason = str(e)
        self._post(self._on_lost, reason)
        with self._using:
            self._serial = None
        with suppress(Exception):
            port.cancel_write()
        with self._writing:
            with suppress(Exception):
                port.reset_output_buffer()  # or closing could wait for a device that doesn't read
            with suppress(Exception):
                port.close()

    def _read(self, port: serial.Serial) -> None:
        rest = b""
        while not self._closing:
            data = port.read(port.in_waiting or 1)
            if data:
                *lines, rest = (rest + data).split(b"\n")
                if lines:
                    self._post(self._on_lines, lines)
                if len(rest) > self._MAX_REST:
                    rest = b"?"  # whatever the line goes on with, it is ignored as a log line
            elif not os.path.exists(self._path):
                raise OSError(f"{self._path} is gone")


@dataclass(eq=False)
class _Request:
    command: str
    data: bytes
    timeout: float
    reply: asyncio.Future[Reply]
    items: list[dict[str, str]] = field(default_factory=list)
    timer: asyncio.TimerHandle | None = None  # runs from when the request has been written

    def expire(self) -> None:
        if not self.reply.done():
            self.reply.set_exception(RequestTimeout(f"no reply to {self.command!r} within {self.timeout:g} s"))


class _Silence:
    """Whether the device discards its input until it was quiet. Outlives connections."""

    def __init__(self) -> None:
        self.needed = False
        self.since = 0.0  # when the device last got or may have got something, or asked for silence

    async def wait(self) -> None:
        # What counts is that the device receives nothing. What it sends, such as `lit`, doesn't matter.
        loop = asyncio.get_running_loop()
        while self.needed:
            wait = self.since + SILENCE - loop.time()
            if wait <= 0:
                self.needed = False
            else:
                await asyncio.sleep(wait)


class _Connection:
    """The requests and replies on one open port, from opening to losing it."""

    def __init__(
        self,
        path: str,
        next_id: Callable[[], int],
        silence: _Silence,
        on_event: Callable[[_Connection, Message], None],
    ) -> None:
        self.lost = asyncio.Event()
        self.body_limit = 0  # set from `hello`
        self.reason = ""  # for losing it
        self._next_id = next_id
        self._on_event = on_event
        self._loop = asyncio.get_running_loop()
        self._requests: dict[int, _Request] = {}  # everything unanswered, sent or not
        self._unsent: asyncio.Queue[_Request] = asyncio.Queue()
        self._silence = silence
        self._opened = asyncio.Event()
        self._port = _Port(path, self._opened.set, self._receive, self.lose)
        self._writer = asyncio.create_task(self._write_requests())

    async def request(self, command: str, *args: object, body: bytes | None = None, timeout: float) -> Reply:
        if self.lost.is_set():
            raise LinkDown(self.reason)
        if body is not None and len(body) > self.body_limit:
            raise ValueError(f"body of {len(body)} bytes; this device takes at most {self.body_limit}")
        id = self._next_id()
        data = encode_request(id, command, *args, body=body)
        line = len(data) - len(body or b"")
        if line > MAX_LINE:
            raise ValueError(f"request line of {line} bytes; at most {MAX_LINE} are allowed")
        request = _Request(command, data, timeout, self._loop.create_future())
        self._requests[id] = request
        self._unsent.put_nowait(request)
        try:
            return await request.reply
        finally:
            del self._requests[id]  # a late reply finds nothing
            if request.timer:
                request.timer.cancel()

    def lose(self, reason: str) -> None:
        """Fail every request, now and from now on. Only the first reason counts."""
        if self.lost.is_set():
            return
        self.reason = reason
        self.lost.set()
        for request in self._requests.values():
            if not request.reply.done():
                request.reply.set_exception(LinkDown(reason))

    async def close(self) -> None:
        self.lose("the link was closed")
        self._writer.cancel()
        self._port.close()
        await asyncio.wait([self._writer])
        await self._port.closed()
        self._silence.since = self._loop.time()  # a write may have gone on until now

    async def _write_requests(self) -> None:
        """Writes one request after the other, each one whole, even if it is cancelled meanwhile."""
        await self._opened.wait()
        while True:
            request = await self._unsent.get()
            await self._silence.wait()
            if request.reply.done():
                continue
            try:
                await asyncio.to_thread(self._port.write, request.data)
            except Exception as e:
                # Part of the request may have been sent, so nothing can follow it.
                self.lose(str(e))
                return
            self._silence.since = self._loop.time()
            if not request.reply.done():
                request.timer = self._loop.call_later(request.timeout, request.expire)

    def _receive(self, lines: list[bytes]) -> None:
        for line in lines:
            if message := parse_line(line):
                self._dispatch(message)

    def _dispatch(self, message: Message) -> None:
        if message.kind == "event":
            # Not at once: whoever waits for a reply that came before the event runs first.
            self._loop.call_soon(self._on_event, self, message)
            return
        if message.kind == "err" and message.fields.get("code") in DISCARDING_CODES:
            # Also for a request that nobody waits for any more. `range` can be about a slot number,
            # when no silence is needed, but the reply doesn't tell. Requests already sent are not
            # repeated: they time out if the device discarded them.
            self._silence.needed = True
            self._silence.since = self._loop.time()
        request = self._requests.get(message.id or 0)
        if request is None or request.reply.done():
            return
        if message.kind == "item":
            request.items.append(message.fields)
        else:
            request.reply.set_result(Reply(message.kind == "ok", message.fields, request.items))


class Link:
    """Keeps a connection to the Tracker at `find_port()`, which runs in a worker thread.

    The callbacks run on the event loop. The state is "searching" until `on_state` says otherwise,
    and `on_state` is called once per change. Its dict has the fields of the reply to `hello`, and
    is empty for "searching" and "port_in_use", when the port is there, but another program has it. For "bad_limits" it has the `problem`: nothing but `hello` is sent to a device with
    impossible limits, as to one with another version. "off" is a Tracker whose Live mode is off in its settings:
    `hello` is sent again until it is accepted. `stop` itself reports nothing.
    """

    def __init__(
        self,
        find_port: Callable[[], str | None],
        on_event: Callable[[Message], None],
        on_state: Callable[[LinkState, dict[str, str]], None],
    ) -> None:
        self._find_port = find_port
        self._on_event = on_event
        self._on_state = on_state
        self._state: LinkState = "searching"
        self._connection: _Connection | None = None  # only while connected
        self._task: asyncio.Task[None] | None = None
        # Ids go on over reconnects, and don't start where the last run of the editor did: a late
        # reply must not fit a new request.
        self._id = random.randrange(MAX_ID)
        self._silence = _Silence()

    async def start(self) -> None:
        """Begin to search. Returns at once; does nothing if already started."""
        if self._task and self._task.cancelling():
            await self.stop()
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Close the port; pending requests raise LinkDown. `start` can follow."""
        task = self._task
        if task is None:
            return
        if not task.cancelling():
            task.cancel()
        await asyncio.wait([task])
        if self._task is task:
            self._task = None

    async def request(
        self, command: str, *args: object, body: bytes | None = None, timeout: float = REPLY_TIMEOUT
    ) -> Reply:
        """Send a request and wait for its reply, `ok` or `err`. Nothing is sent twice.

        `timeout` runs from when the request has been written. Raises LinkDown, RequestTimeout, or
        ValueError for a request that breaks the protocol's or the device's limits.
        """
        if self._connection is None:
            raise LiveOff("Live mode is off") if self._state == "off" else LinkDown("not connected to a Tracker")
        return await self._connection.request(command, *args, body=body, timeout=timeout)

    def _new_id(self) -> int:
        self._id = self._id % MAX_ID + 1
        return self._id

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        self._set_state("searching")
        while True:
            started = loop.time()
            try:
                await self._connect()
            except Exception:  # find_port's, above all: try again
                _log.exception("the link failed")
                self._set_state("searching")
            await asyncio.sleep(started + RETRY_INTERVAL - loop.time())

    async def _connect(self) -> None:
        """One attempt. Returns when there is no connection, or no longer one."""
        path = await asyncio.to_thread(self._find_port)
        if path is None:
            self._set_state("searching")
            return
        connection = _Connection(path, self._new_id, self._silence, self._event)
        try:
            with suppress(LinkDown, RequestTimeout):
                await self._use(connection, path)
            self._connection = None
            self._set_state("port_in_use" if connection.reason == IN_USE else "searching")
        finally:
            self._connection = None
            closing = asyncio.create_task(connection.close())
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:  # `stop` returns when the port is closed
                await asyncio.wait([closing])
                raise
        if connection.reason == BYE:
            await self._gone(path)

    async def _gone(self, path: str) -> None:
        """Wait until the port has gone away: it is still there for a moment after `bye`, and must not be used."""
        with suppress(TimeoutError):
            async with asyncio.timeout(BYE_PATIENCE):
                while os.path.exists(path):
                    await asyncio.sleep(0.05)

    async def _use(self, connection: _Connection, path: str) -> None:
        while True:
            hello = await connection.request("hello", PROTOCOL_VERSION, timeout=REPLY_TIMEOUT)
            if hello.ok or hello.fields.get("code") != "off":
                break
            self._set_state("off")
            if await self._is_over(connection, path, OFF_INTERVAL):
                return
        if hello.ok:
            limits, problem = read_limits(hello.fields)
            if not problem:
                connection.body_limit = limits["body"]
                self._connection = connection
                self._set_state("connected", hello.fields)
                await connection.lost.wait()
                return
            self._set_state("bad_limits", {"problem": problem})
        elif hello.fields.get("code") == "version":
            self._set_state("version_mismatch", hello.fields)
        else:
            return
        while not await self._is_over(connection, path, RETRY_INTERVAL):
            pass

    async def _is_over(self, connection: _Connection, path: str, seconds: float) -> bool:
        """After so long, or sooner if it is lost: whether this device is gone, or there is another one."""
        with suppress(TimeoutError):
            await asyncio.wait_for(connection.lost.wait(), seconds)
            return True
        return await asyncio.to_thread(self._find_port) not in (None, path)

    def _event(self, connection: _Connection, message: Message) -> None:
        if message.name == "bye" and not connection.lost.is_set():  # also before `hello` was accepted
            self._call(self._on_event, message)
            connection.lose(BYE)
            return
        if connection is self._connection:  # not from before `hello`, or after the end
            self._call(self._on_event, message)

    def _set_state(self, state: LinkState, fields: dict[str, str] | None = None) -> None:
        if state != self._state:
            self._state = state
            self._call(self._on_state, state, fields or {})

    def _call(self, callback: Callable[..., None], *args: object) -> None:
        try:
            callback(*args)
        except Exception:
            _log.exception("a callback of the link failed")
