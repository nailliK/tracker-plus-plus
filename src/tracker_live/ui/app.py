# SPDX-License-Identifier: GPL-3.0-or-later
"""The editor's screen: what the keys do, and what the header, the markers and the message line show."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Coroutine
from contextlib import suppress
from functools import partial
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.text import Text
from textual import events
from textual.app import ComposeResult, RenderResult
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Static, TextArea

from tracker_live.document import Block, block_at, parse_synth
from tracker_live.evaluations import Evaluation, Evaluations
from tracker_live.faults import LOGGER, FaultLog, guarded
from tracker_live.lighting import Lighting
from tracker_live.link import Link, LinkDown, LinkState, RequestTimeout
from tracker_live.message_line import Line, MessageLine
from tracker_live.notices import SEPARATOR, Notices
from tracker_live.protocol import PROTOCOL_VERSION, Message
from tracker_live.session import NOT_CONNECTED, NOT_SENT, Outcome, Session
from tracker_live.ui.code_area import CodeArea, CodeAreaApp

KEYS = " ^E Eval  ^A All  ^T Mute  ^K Hush  ^O Save  ^X Exit  ^G Help"
UNTITLED = "untitled.tidal"
SEARCHING = "○ Looking for a Tracker…"
UNSAVED = "Unsaved text: press ^X again to leave without saving"
NOTHING_HERE = "Nothing to evaluate here"
EVALUATING_ALL = "Evaluating all…"

LIT_INTERVAL = 1 / 30  # seconds between two pictures while something is lit

_log = logging.getLogger(__name__)

MARKERS = {
    "playing": ("▶ playing", "#00af5f"),
    "queued": ("… queued", "#5f87ff"),
    "edited": ("● edited", "#d78700"),
    "muted": ("muted", "#8a8a8a"),
    "error": ("error", "#ff5f5f"),
}

# Commands that have no `command_` method yet.
NOT_YET = {
    "save": "^O (save)",
    "open": "^R (open)",
    "find": "^F (find)",
    "help": "^G (help)",
    "browse": "^P (browse)",
}


def _no() -> bool:
    return False


def _count(n: int, thing: str) -> str:
    return f"{n} {thing}" if n == 1 else f"{n} {thing}s"


class _Header(Widget):
    """Name and state. If there is too little room the program's and the file's name give way."""

    TITLE = "tracker-live  "

    file_name = ""
    unsaved = False
    connection = SEARCHING
    cps: float | None = None

    @property
    def text(self) -> str:
        return f" {self.TITLE}{self.file_name}{self._star}  {self._state}"

    @property
    def _star(self) -> str:
        return " *" if self.unsaved else ""

    @property
    def _state(self) -> str:
        return self.connection if self.cps is None else f"{self.connection}  {self.cps:g} cps"

    def render(self) -> RenderResult:
        with guarded():
            return self._line()
        return ""

    def _line(self) -> Text:
        start, name, end, state = " " + self.TITLE, self.file_name, f"{self._star}  ", self._state + " "
        room = self.size.width - cell_len(start + end + state)
        if room < cell_len(name):
            start, room = " ", room + cell_len(self.TITLE)
        room = max(0, room)
        if cell_len(name) > room:
            name = set_cell_size(name, room - 1) + "…" if room else ""
        return Text(start + name + end + " " * (room - cell_len(name)) + state, no_wrap=True)


class _Editor(CodeArea):
    """Tells the app about commands, edits and keys at once, before the next key changes the text."""

    app: TrackerLiveApp

    @guarded(asked=True)
    def on_code_area_command(self, message: CodeArea.Command) -> None:
        message.stop()
        self.app.run_command(message.name)

    @guarded()
    def on_text_area_changed(self, message: TextArea.Changed) -> None:
        message.stop()
        self.app.text_changed()

    @guarded()
    def on_key(self, event: events.Key) -> None:
        self.app.stay()

    def action_cut(self) -> None:
        with guarded():
            self.app.stay()  # ^U is a priority binding: it never comes to on_key
        super().action_cut()


class TrackerLiveApp(CodeAreaApp):
    """Edits one document and plays it on the Tracker that `find_port` finds.

    Whatever is called from outside, by Textual or by the link, and every worker is `guarded`.
    """

    CSS = """
    _Header { height: 1; }
    _Editor, _Editor:focus {
        border: none;
        border-top: solid $foreground 40%;
        border-bottom: solid $foreground 40%;
        padding: 0 1;
        background: $background;
    }
    #message { height: 1; padding: 0 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #message.error { color: $text-error; }
    #keys { height: 1; text-wrap: nowrap; color: $text-muted; }
    """

    def __init__(self, path: Path | None, find_port: Callable[[], str | None], state_dir: Path) -> None:
        super().__init__()
        self.state_dir = state_dir
        self.path = path  # None: the document has no name yet
        self.status_text = ""  # the message line
        text, problem = "", ""
        self._saved: str | None = None  # the text as it is in the file; None: there is no file
        if path is not None:
            try:
                text = self._saved = path.read_text(encoding="utf-8-sig")
            except FileNotFoundError:
                pass
            except UnicodeDecodeError:
                problem = f"{path.name} was not opened: it isn't UTF-8 text"
            except (OSError, ValueError) as e:
                problem = f"{path.name} was not opened: {getattr(e, 'strerror', None) or e}"
        if problem:
            self.path = None  # so that saving can't overwrite what was not opened
        self._problem = problem

        self._header = _Header()
        self._area = _Editor(text)
        if self._saved is not None:
            self._saved = self._area.text  # unusual line breaks become ordinary ones
        self._message = Static("", id="message", markup=False)

        self.link = Link(find_port, self._on_event, self._on_link_state)
        self.session = Session(self.link.request, self._on_session_change)
        self._evaluations = Evaluations(
            self._evaluate,
            self._evaluated,
            self._spawn,
            evaluate_all=self.session.eval_all,
            answered=self._answered_of_all,
            progress=self._show_progress,
            all_finished=self._all_evaluated,
        )
        self._seen_text = self._area.text  # for `stay`; `Evaluations` has its own, which can be older after a fault
        with guarded():
            self._evaluations.set_text(self._area.text)
        self._progress_text = ""  # the last thing said of an "evaluate all" that is under way
        self._lighting = Lighting()
        self._lit_timer: Timer | None = None  # only while something is lit
        self._refresh_due = False
        self._line = MessageLine(
            self._draw_line,
            lambda seconds, callback: self.set_timer(seconds, guarded()(callback)),
            lambda: self._leaving,
            lambda: self._notices.check(),
        )
        self._notices = Notices(
            self._show,
            lambda: self._error_stands() or self._line.reading,
            lambda: self._message.content_size.width,
        )
        self._error_stands: Callable[[], bool] = _no  # the message line shows an error that is still marked
        self._play_errors: dict[int, tuple[str, int]] = {}  # the last one seen of each slot
        self._leaving = False  # the message line asks for a second ^X
        self._faults = FaultLog(
            state_dir / "errors.log",
            # Later: it can be in the middle of anything.
            lambda message: self.call_later(guarded()(self._line.fault), message),
        )

    def compose(self) -> ComposeResult:
        yield self._header
        yield self._area
        yield self._message
        yield Static(KEYS, id="keys", markup=False)

    async def on_mount(self) -> None:
        logging.getLogger(LOGGER).addHandler(self._faults)
        with guarded():
            self._refresh_header()
            if self._problem:
                self._show(self._problem, error=True)
        with guarded():
            await self.link.start()

    async def on_unmount(self) -> None:
        # Nothing is sent: the Tracker plays on.
        with guarded():
            await self.link.stop()
        with guarded():
            self.session.disconnected()
        logging.getLogger(LOGGER).removeHandler(self._faults)

    def _spawn(self, coroutine: Coroutine[None, None, None]) -> None:
        async def run() -> None:
            with guarded(asked=True):
                await coroutine

        self.run_worker(run(), exclusive=False)

    # ---- what the screen shows -----------------------------------------------------------------

    @property
    def header_text(self) -> str:
        return self._header.text

    def _show(
        self, message: str, error: bool = False, marked: Callable[[], bool] = _no, answer: bool = False
    ) -> None:
        """Put this on the message line. While `marked()`, no warning of the device replaces it.

        `answer`: it is the direct answer to a key, and doesn't wait until a fault's message was read.
        """
        self._line.show(Line(" ".join(message.split()), error, marked), answer)

    def _draw_line(self, line: Line) -> None:
        self._leaving = False
        self._error_stands = line.marked
        self.status_text = line.text
        self._message.set_class(line.error, "error")
        self._message.update(line.text)
        with guarded():
            self._notices.superseded()

    def _refresh_header(self) -> None:
        self._header.file_name = self.path.name if self.path else UNTITLED
        self._header.unsaved = self._area.text != self._saved
        self._header.cps = self.session.cps
        self._header.refresh()

    def _refresh_marks(self) -> None:
        """Markers, errors, flashes and lit words, at the places where their blocks are now."""
        blocks = self._evaluations.blocks
        playing = self.session.markers(blocks)
        markers, errors = {}, []
        for i, b in enumerate(blocks):
            if i in self._evaluations.rejected:
                marker, span = "error", self._evaluations.rejected[i]
            else:
                marker = playing.get(i)
                span = self.session.error_span(b) if marker == "error" else None
            if marker:
                markers[self._area.offset_to_location(b.start)[0]] = MARKERS[marker]
            if span:
                errors.append(_visible(b, span))
        self._area.set_markers(markers)
        self._area.set_errors(errors)
        self._area.move_flashes(self._place_of)
        self._lighting.keep(lambda i: self.session.sounds(blocks[i].slot))
        self._draw_lit()
        self._notices.check()

    def _place_of(self, evaluation: Evaluation) -> tuple[int, int]:
        if evaluation.index is None:
            return 0, 0
        block = self._evaluations.blocks[evaluation.index]
        return block.start, block.end

    @guarded()
    def _light(self, message: Message, came: float) -> None:
        """Light the steps of a `lit` event, from the next picture on."""
        self.text_changed()
        blocks = self._evaluations.blocks
        self._lighting.add(self.session.lit_spans(message, blocks), blocks, came)
        if self._lighting and self._lit_timer is None:
            self._lit_timer = self.set_interval(LIT_INTERVAL, self._next_picture)

    @guarded()
    def _next_picture(self) -> None:
        self.text_changed()
        self._draw_lit()
        if not self._lighting and self._lit_timer:
            self._lit_timer.stop()
            self._lit_timer = None

    def _draw_lit(self) -> None:
        self._area.set_lit(self._lighting.spans(self._evaluations.blocks, time.monotonic()))

    def text_changed(self) -> None:
        """Take in the text as it is now. Does nothing if it is the same.

        The editor calls this after an edit. Whatever uses blocks or offsets calls it first, as the
        message about the last edit may still be on its way.
        """
        text = self._area.text
        if text != self._seen_text:
            self._seen_text = text
            with guarded():
                self.stay()
        if text == self._evaluations.text:
            return
        self._lighting.follow(self._evaluations.set_text(text))
        self._refresh_marks()
        self._refresh_header()

    # ---- the Tracker ---------------------------------------------------------------------------

    @guarded()
    def _on_event(self, message: Message) -> None:
        self.session.on_event(message)
        if message.name == "lit":
            self.call_later(self._light, message, time.monotonic())
        else:
            self.call_later(guarded()(self._notices.on_event), message)

    def _play_error_is_marked(self, number: int) -> bool:
        blocks = self._evaluations.blocks
        return any(m == "error" and blocks[i].slot == number for i, m in self.session.markers(blocks).items())

    @guarded()
    def _on_link_state(self, state: LinkState, fields: dict[str, str]) -> None:
        if state == "connected":
            self._header.connection = f"● {fields.get('device', 'Tracker')}"
            for task in (self._ask_for_lit, partial(self.session.sync, fields)):
                with guarded():  # neither depends on the other
                    self._spawn(task())
        elif state == "version_mismatch":
            self._header.connection = (
                f"○ Tracker speaks protocol {fields.get('proto', '?')}, this editor speaks {PROTOCOL_VERSION}"
            )
        else:
            self._header.connection = SEARCHING
            with guarded():
                self.session.disconnected()
            self.call_later(guarded()(self._notices.clear))
        self._on_session_change()

    async def _ask_for_lit(self) -> None:
        """`lit` events are off after every connect."""
        for _ in range(3):
            try:
                await self.link.request("lit", "on")
                return
            except LinkDown:
                return
            except RequestTimeout as e:  # asking twice does no harm
                _log.info("lit on: %s", e)

    def _on_session_change(self) -> None:
        # Events can come in bursts, and typing must not wait for them: one refresh for all.
        if not self._refresh_due:
            self._refresh_due = self.call_later(self._session_changed)

    @guarded()
    def _session_changed(self) -> None:
        self._refresh_due = False
        self.text_changed()
        self._refresh_header()
        for number, slot in self.session.slots.items():
            error = (slot.error, slot.error_hash)
            if slot.error and self._play_errors.get(number) != error:
                marked = partial(self._play_error_is_marked, number)
                self._show(f"d{number}: {slot.error}", error=True, marked=marked)
            self._play_errors[number] = error
        self._refresh_marks()

    # ---- commands ------------------------------------------------------------------------------

    def run_command(self, name: str) -> None:
        """Run `command_<name>`, for a key of CodeArea's.

        Hush and exit must work whatever else fails: they depend on nothing but the link and the exit itself.
        """
        if name == "hush":
            self.command_hush()
        with guarded(asked=True):
            self.text_changed()
        if name != "exit":
            with guarded():
                self.stay()
        if name == "hush":
            return
        command = getattr(self, f"command_{name}", None)
        if command:
            command()
        else:
            self._show(f"{NOT_YET[name]} isn't there yet", answer=True)

    def _text_is_known(self) -> bool:
        """False after a fault in `text_changed`, which is shown: an older text must not be evaluated."""
        return self._evaluations.text == self._area.text

    def _cursor(self) -> int:
        return self._area.location_to_offset(self._area.cursor_location)

    def _block_under_cursor(self) -> Block | None:
        return block_at(self._evaluations.blocks, self._cursor())

    def command_eval(self) -> None:
        if not self._text_is_known():
            return
        block = self._block_under_cursor()
        if block is None:
            self._show(NOTHING_HERE, answer=True)
            return
        if block.kind == "hush":
            with guarded(asked=True):
                self._evaluations.drop_for_hush()
        self._evaluations.submit(self._evaluations.blocks.index(block), self._place_after(block))

    async def _evaluate(self, block: Block) -> Outcome:
        if block.kind == "synth":
            with guarded(), suppress(ValueError):  # the outcome says what is wrong with it
                self._show(f"synth {parse_synth(block.body).slot}: loading…")
        return await self.session.eval_block(block)

    def _evaluated(self, evaluation: Evaluation, outcome: Outcome) -> None:
        self._show(
            outcome.message,
            error=not outcome.ok,
            marked=lambda: evaluation.index in self._evaluations.rejected,
        )
        self._flash_block(evaluation, outcome)
        self._refresh_marks()
        if evaluation.index is not None and outcome.span:
            block = self._evaluations.blocks[evaluation.index]
            if self._cursor_is_still_at(evaluation, block):
                self._area.move_cursor(self._area.offset_to_location(block.start + outcome.span[0]))

    def _flash_block(self, evaluation: Evaluation, outcome: Outcome) -> None:
        """Show on the block that it was accepted or rejected."""
        self.text_changed()
        if evaluation.index is not None and not outcome.unanswered and not outcome.unchanged:
            self._area.flash(*self._place_of(evaluation), outcome.ok, evaluation)

    def _answered_of_all(self, evaluation: Evaluation, outcome: Outcome) -> None:
        with guarded(asked=True):
            self._flash_block(evaluation, outcome)
        self._on_session_change()  # one refresh of the marks for all that come together

    def command_eval_all(self) -> None:
        if not self._text_is_known():
            return
        self._progress_text = ""
        self._error_stands = _no  # the answer to this key replaces whatever is there
        if not self._evaluations.submit_all():
            self._show(NOTHING_HERE, answer=True)

    def _show_progress(self, on_their_way: list[Block]) -> None:
        text = EVALUATING_ALL
        for block in on_their_way:
            if block.kind == "synth":
                line = parse_synth(block.body)
                text = f"Loading synth {line.slot}: {line.name}…"
                break
        # Not again and again over other messages, and not over a mistake that was made meanwhile.
        if text != self._progress_text and not self._error_stands():
            self._progress_text = text
            self._show(text)

    def _all_evaluated(self, results: list[tuple[Evaluation, Outcome]]) -> None:
        failed = [(evaluation, outcome) for evaluation, outcome in results if not outcome.ok]
        if not failed:
            if not results or self._error_stands():  # newer blocks took every slot, or one of them is wrong
                return
            done = [e.block.kind for e, outcome in results if not outcome.unchanged]
            patterns, synths = done.count("pattern"), done.count("synth")
            parts = [_count(patterns, "pattern")] if patterns else []
            parts += [f"{_count(synths, 'synth')} loaded"] if synths else []
            self._show(f"All: {', '.join(parts)}" if parts else "All ok")
            return
        problems = [outcome.message for _, outcome in failed if outcome.message != NOT_SENT]
        if NOT_CONNECTED in problems:
            self._show(NOT_CONNECTED, error=True)
            return
        self._show(
            self._first_of(problems),
            error=True,
            marked=lambda: any(evaluation.index in self._evaluations.rejected for evaluation, _ in failed),
        )

    def _first_of(self, problems: list[str]) -> str:
        """The first one and how many more there are, which must not be cut off."""
        first = " ".join(problems[0].split())
        if len(problems) == 1:
            return first
        more = f"{SEPARATOR}{_count(len(problems) - 1, 'more problem')}"
        room = self._message.content_size.width - cell_len(more)
        if 0 < room < cell_len(first):
            first = set_cell_size(first, room - 1).rstrip() + "…"
        return first + more

    def _cursor_is_still_at(self, evaluation: Evaluation, block: Block) -> bool:
        """In the block, or where it was at the evaluation: that can be a blank line below the block."""
        if self._block_under_cursor() != block:
            return False
        return self._cursor() <= block.end or self._place_after(block) == evaluation.cursor

    def _place_after(self, block: Block) -> tuple[int, str]:
        """How far behind the block the cursor is, and the text from there to the end of the cursor's line."""
        row, _ = self._area.cursor_location
        line_end = self._area.location_to_offset((row, len(self._area.document.get_line(row))))
        return self._cursor() - block.end, self._area.text[block.end : line_end]

    def command_mute(self) -> None:
        if not self._text_is_known():
            return
        block = self._block_under_cursor()
        if block is None or block.kind != "pattern" or block.slot is None:
            self._show("Nothing to mute here", answer=True)
            return
        self._do(self.session.toggle_mute(block.slot))

    def command_hush(self) -> None:
        self._do(self.session.hush())
        with guarded(asked=True):  # before the request goes out, as that is a task of its own
            self._evaluations.drop_for_hush()

    def _do(self, action: Coroutine[None, None, Outcome]) -> None:
        """Run something that doesn't wait behind evaluations, and show its outcome."""

        async def run() -> None:
            outcome = await action
            self._show(outcome.message, error=not outcome.ok)

        self._spawn(run())

    def command_exit(self) -> None:
        if self._leaving or self._area.text == (self._saved or ""):
            self.exit()
            return
        with guarded(asked=True):
            self._show(UNSAVED, answer=True)
        self._leaving = True

    def stay(self) -> None:
        """Any key but ^X takes the question away. Any other message has done so already."""
        if self._leaving:
            self._leaving = False
            self._show("")


def _visible(block: Block, span: tuple[int, int]) -> tuple[int, int]:
    """The place of a mistake in the document. An empty one, such as the end, becomes the character next to it."""
    a, b = span
    if a == b:
        a, b = (a, a + 1) if block.body[a : a + 1].strip() else (max(0, a - 1), a)
    return block.start + a, block.start + b
