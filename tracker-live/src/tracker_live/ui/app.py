# SPDX-License-Identifier: GPL-3.0-or-later
"""The editor's screen: what the keys do, and what the header, the markers and the message line show."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import suppress
from functools import partial
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult, RenderResult
from textual.binding import Binding
from textual.theme import Theme
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Static, TextArea
from textual.worker import Worker, WorkerFailed

from tracker_live.clipboard import Clipboard
from tracker_live.document import Block, block_at, parse_synth
from tracker_live.evaluations import Evaluation, Evaluations
from tracker_live.faults import LOGGER, FaultLog, fault, is_key
from tracker_live.lighting import Lighting
from tracker_live.link import Link, LinkDown, LinkState, RequestTimeout
from tracker_live.message_line import Line, MessageLine
from tracker_live.notices import SEPARATOR, Notices
from tracker_live.protocol import PROTOCOL_VERSION, Message
from tracker_live.session import LIVE_OFF, NOT_CONNECTED, NOT_SENT, Outcome, Session
from tracker_live.ui.browser import Browsing
from tracker_live.ui.code_area import Replacement
from tracker_live.ui.filing import Filing
from tracker_live.ui.finding import Finding
from tracker_live.ui.popup import CompletingArea
from tracker_live.ui.screens import HelpScreen, Over
from tracker_live.ui.slot_line import LEAST_HEIGHT, STATES, SlotLine

KEYS = " ^E Eval  ^A All  ^T Mute  ^K Hush  ^O Save  ^X Exit  ^G Help"
SEARCHING = "○ Looking for a Tracker…"
USB_MODE = "The Tracker is changing its USB mode"
IN_USE = "○ The Tracker's port is in use"
NOTHING_PLAYS = "Connected again, and nothing plays: ^A evaluates everything again"
NOTHING_HERE = "Nothing to evaluate here"
EVALUATING_ALL = "Evaluating all…"

LIT_INTERVAL = 1 / 30  # seconds between two pictures while something is lit

_log = logging.getLogger(__name__)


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
    playing: bool | None = None  # the Tracker's transport

    @property
    def _star(self) -> str:
        return " *" if self.unsaved else ""

    @property
    def _state(self) -> str:
        parts = [self.connection]
        if self.cps is not None:
            parts.append(f"{self.cps:g} cps")
        if self.playing is not None:
            parts.append("▶" if self.playing else "■")
        return "  ".join(parts)

    def render(self) -> RenderResult:
        start, name, end, state = " " + self.TITLE, self.file_name, f"{self._star}  ", self._state + " "
        room = self.size.width - cell_len(start + end + state)
        if room < cell_len(name):
            start, room = " ", room + cell_len(self.TITLE)
        room = max(0, room)
        if cell_len(name) > room:
            name = set_cell_size(name, room - 1) + "…" if room else ""
        return Text(start + name + end + " " * (room - cell_len(name)) + state, no_wrap=True)


class _Editor(CompletingArea):
    """Tells the app about commands, edits and keys at once, before the next key changes the text."""

    app: TrackerLiveApp

    def on_text_area_changed(self, message: TextArea.Changed) -> None:
        message.stop()
        self.app.filing.changed()  # first, as nothing else may keep it from being written
        self.app.text_changed()

    def action_paste(self) -> None:
        """The system's clipboard: the text goes where the cursor is when it comes."""
        self.app.paste_from_clipboard(self.paste)


# Only the terminal's own colours.
TERMINAL_THEME = Theme(
    "terminal",
    ansi=True,
    primary="ansi_default",
    error="ansi_red",
    foreground="ansi_default",
    background="ansi_default",
    variables={
        "ansi-background": "ansi_default",
        "ansi-foreground": "ansi_default",
        "scrollbar": "ansi_default",
        "scrollbar-hover": "ansi_cyan",
        "scrollbar-active": "ansi_cyan",
        "scrollbar-background": "ansi_default",
        "scrollbar-background-hover": "ansi_default",
        "scrollbar-background-active": "ansi_default",
        "input-cursor-text-style": "reverse",
    },
)


class TrackerLiveApp(App):
    """Edits one document and plays it on the Tracker that `find_port` finds."""

    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+k", "hush", show=False, priority=True),
        Binding("ctrl+x,ctrl+q", "exit", show=False, priority=True),
    ]
    # Textual would dim the screen behind a question, and draw text selected with the mouse as black on cyan.
    CSS = """
    Screen:ansi.-screen-suspended { text-style: none; }
    Screen > .screen--selection { background: ansi_default; color: ansi_default; text-style: reverse; }
    Screen { layers: default popup; }
    _Header { height: 1; }
    _Editor, _Editor:focus {
        border: none;
        border-top: solid $foreground;
        border-bottom: solid $foreground;
        padding: 0 1;
        background: $background;
    }
    #message { height: 1; padding: 0 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #message.error { color: $text-error; text-style: bold; }
    #keys { height: 1; text-wrap: nowrap; }
    """

    def __init__(self, path: Path | None, find_port: Callable[[], str | None], state_dir: Path) -> None:
        super().__init__(ansi_color=True)  # NO_COLOR is set up by it
        self.register_theme(TERMINAL_THEME)
        self.theme = TERMINAL_THEME.name
        self.state_dir = state_dir
        self._evaluated_count = 0  # how often ^E or ^A was carried out
        self.filing = Filing(self, path, state_dir)
        self._clipboard_of_system = Clipboard()

        self._header = _Header()
        self._area = _Editor(self.filing.text, lambda: self.session.library)
        self._finding = Finding(self, self._area)
        self._browsing = Browsing(self, self._area)
        self._slot_line = SlotLine()
        self._message = Static("", id="message", markup=False)

        self.link = Link(find_port, self._on_event, self._on_link_state)
        self.session = Session(self.link.request, self._on_session_change)
        self._evaluations = Evaluations(
            self._evaluate,
            self._evaluated,
            self.spawn,
            evaluate_all=self.session.eval_all,
            answered=self._answered_of_all,
            progress=self._show_progress,
            all_finished=self._all_evaluated,
        )
        self._evaluations.set_text(self._area.text)
        self._progress_text = ""  # the last thing said of an "evaluate all" that is under way
        self._lighting = Lighting()
        self._lit_timer: Timer | None = None  # only while something is lit
        self._device = "Tracker"  # what it calls itself
        self._standing = ""  # what the message line was told of the Tracker, until that is over
        self._played = False  # when the connection was lost; until the Tracker says what plays now
        self._evaluated_before = 0  # `evaluated` when it was there again
        self._refresh_due = False
        self._line = MessageLine(
            self._draw_line,
            self.set_timer,
            lambda: len(self.screen_stack) > 1,
            lambda: self._notices.check(),
        )
        self._notices = Notices(
            self._show,
            lambda: self._error_stands() or self._line.reading,
            lambda: self._message.content_size.width,
        )
        self._error_stands: Callable[[], bool] = _no  # the message line shows an error that is still marked
        self._play_errors: dict[int, tuple[str, int]] = {}  # the last one seen of each slot
        self._faults = FaultLog(
            state_dir / "errors.log",
            # In a callback of its own: it can come in the middle of anything.
            lambda message: self.call_later(self._line.fault, message),
        )

    def compose(self) -> ComposeResult:
        yield self._header
        yield self._area
        yield self._area.popup
        yield self._slot_line
        yield self._message
        yield Static(KEYS, id="keys", markup=False)

    def on_resize(self, event: events.Resize) -> None:
        self._slot_line.display = event.size.height >= LEAST_HEIGHT

    async def on_mount(self) -> None:
        logging.getLogger(LOGGER).addHandler(self._faults)
        self._refresh_header()
        if self.filing.problem or self.filing.note:
            self._show(self.filing.problem or self.filing.note, error=bool(self.filing.problem))
        self.filing.start()
        await self.link.start()

    async def on_unmount(self) -> None:
        """Nothing is sent: the Tracker plays on. Each step happens, whatever the others raise."""
        try:
            self.filing.keep_text()  # does nothing if it was saved or given up
        finally:
            try:
                await self.link.stop()
            finally:
                self.session.disconnected()
                logging.getLogger(LOGGER).removeHandler(self._faults)

    async def on_event(self, event: events.Event) -> None:
        """Textual would end the app with a fault of a handler, such as a key's action."""
        try:
            await super().on_event(event)
        except Exception as error:
            fault(error, asked=is_key(event))

    def _handle_exception(self, error: Exception) -> None:
        """Textual ends the app with a fault of a timer, a worker or a widget's drawing. Here it is logged."""
        fault(error.error if isinstance(error, WorkerFailed) else error)

    def spawn(self, work: Coroutine[None, None, object]) -> Worker[object]:
        return self.run_worker(work, exclusive=False)

    # ---- what the screen shows -----------------------------------------------------------------

    def _show(
        self, message: str, error: bool = False, marked: Callable[[], bool] = _no, answer: bool = False
    ) -> None:
        """Put this on the message line. While `marked()`, no warning of the device replaces it.

        `answer`: it is the direct answer to a key, and doesn't wait until a fault's message was read.
        """
        self._line.show(Line(" ".join(message.split()), error, marked), answer)

    def _draw_line(self, line: Line) -> None:
        self._error_stands = line.marked
        self._message.set_class(line.error, "error")
        self._message.update(line.text)
        self._notices.superseded()

    def _refresh_header(self) -> None:
        self._header.file_name = self.filing.name
        self._header.unsaved = self.filing.starred
        self._header.cps = self.session.cps
        self._header.playing = self.session.tracker.playing
        self._header.refresh()

    def _refresh_marks(self) -> None:
        """Markers, errors, flashes and lit words, at the places where their blocks are now, and the line of slots."""
        blocks, rejected = self._evaluations.blocks, self._evaluations.rejected
        shown = self.session.markers(blocks) | dict.fromkeys(rejected, "error")
        self._slot_line.show(self.session.slot_states(blocks, shown))
        markers, errors = {}, []
        for i, b in enumerate(blocks):
            marker = shown.get(i)
            if i in rejected:
                span = rejected[i]
            else:
                span = self.session.error_span(b) if marker == "error" else None
            if marker:
                look = STATES[marker]
                markers[self._area.offset_to_location(b.start)[0]] = look.marker, look.colour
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

    def _light(self, message: Message, came: float) -> None:
        """Light the steps of a `lit` event, from the next picture on."""
        self.text_changed()
        blocks = self._evaluations.blocks
        self._lighting.add(self.session.lit_spans(message, blocks), blocks, came)
        if self._lighting and self._lit_timer is None:
            self._lit_timer = self.set_interval(LIT_INTERVAL, self._next_picture)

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
        if text == self._evaluations.text:
            return
        self._lighting.follow(self._evaluations.set_text(text))
        self._refresh_marks()
        self._refresh_header()

    # ---- the Tracker ---------------------------------------------------------------------------

    def _on_event(self, message: Message) -> None:
        was_on = self.session.tracker.live_on
        self.session.on_event(message)
        if message.name == "bye":
            self._stand(USB_MODE)
        elif self.session.tracker.live_on != was_on:
            self._live_changed()
        if message.name == "lit":
            self.call_later(self._light, message, time.monotonic())
        else:
            self.call_later(self._notices.on_event, message)

    def _play_error_is_marked(self, number: int) -> bool:
        blocks = self._evaluations.blocks
        return any(m == "error" and blocks[i].slot == number for i, m in self.session.markers(blocks).items())

    def _on_link_state(self, state: LinkState, fields: dict[str, str]) -> None:
        if state == "connected":
            self._device = fields.get("device", "Tracker")
            self._evaluated_before = self._evaluated_count
            self.session.connected(fields)
            self._live_changed()
        elif state == "off":
            self._header.connection = f"○ {LIVE_OFF}"
            self._stand(LIVE_OFF)
        elif state == "version_mismatch":
            self._header.connection = (
                f"○ Tracker speaks protocol {fields.get('proto', '?')}, this editor speaks {PROTOCOL_VERSION}"
            )
        elif state == "bad_limits":
            self._header.connection = f"○ Can't use this Tracker: {fields['problem']}"
        else:
            self._header.connection = IN_USE if state == "port_in_use" else SEARCHING
            self._played = self._played or self.session.plays()
            self.session.disconnected()
            self.call_later(self._notices.clear)
        if state not in ("connected", "off") and self._standing != USB_MODE:
            self._stand("")
        self._on_session_change()

    def _live_changed(self) -> None:
        """Connected, or Live mode was switched on or off on the Tracker."""
        is_on = self.session.tracker.live_on
        self._header.connection = f"● {self._device if is_on else LIVE_OFF}"
        self._stand("" if is_on else LIVE_OFF)
        if is_on:
            self.spawn(self._ask_for_lit())
            self.spawn(self.session.sync())

    def _stand(self, message: str) -> None:
        """Show how it is with the Tracker, and take back what was said of that before."""
        before, self._standing = self._standing, message
        if before and before != message:
            self._line.take_back(before)
        if message and before != message:
            self._show(message)

    async def _ask_for_lit(self) -> None:
        """`lit` events are off after every connect, and can't be asked for while Live mode is off."""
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

    def _session_changed(self) -> None:
        self._refresh_due = False
        self._area.library_changed()
        self._browsing.library_changed()
        self.text_changed()
        self._refresh_header()
        for number, slot in self.session.slots.items():
            error = (slot.error, slot.error_hash)
            if slot.error and self._play_errors.get(number) != error:
                marked = partial(self._play_error_is_marked, number)
                self._show(f"d{number}: {slot.error}", error=True, marked=marked)
            self._play_errors[number] = error
        self._refresh_marks()
        if self._played and self.session.status_known:
            self._played = False
            self._tell_if_nothing_plays()

    def _tell_if_nothing_plays(self) -> None:
        """After a reconnect: the message line may still tell of patterns that a restart has ended."""
        is_newer = self._evaluated_count != self._evaluated_before or self._error_stands()
        if not is_newer and not self.session.plays() and any(b.kind == "pattern" for b in self._evaluations.blocks):
            self._show(NOTHING_PLAYS)

    # ---- commands ------------------------------------------------------------------------------

    def action_command(self, name: str) -> None:
        """Run `command_<name>` with the text as it is now."""
        self.text_changed()
        getattr(self, f"command_{name}")()

    def action_hush(self) -> None:
        """^K, whatever is on the screen: at once, and again if the keys before it evaluate something.

        So nothing pressed before it sounds after it.
        """
        evaluated = self._evaluated_count
        self.command_hush()
        (self.focused or self.screen).call_later(self._hush_in_turn, evaluated)

    def _hush_in_turn(self, evaluated: int) -> None:
        """When the keys before a ^K have had their effect. `evaluated`: the count at the ^K."""
        self._area.close_popup()
        if self._evaluated_count != evaluated:
            self.command_hush()

    def action_exit(self) -> None:
        """^X and ^Q: close what is over the editor, or else leave after the keys before it.

        Leaving needs nothing but the text and the file, so that it works whatever else fails.
        """
        if isinstance(self.screen, Over):
            self.screen.cancel()
        else:
            self._area.call_later(self.filing.leave)

    def _cursor(self) -> int:
        return self._area.location_to_offset(self._area.cursor_location)

    def _block_under_cursor(self) -> Block | None:
        return block_at(self._evaluations.blocks, self._cursor())

    def command_eval(self) -> None:
        self._evaluated_count += 1
        block = self._block_under_cursor()
        if block is None:
            self._show(NOTHING_HERE, answer=True)
            return
        if block.kind == "hush":
            self._evaluations.drop_for_hush()
        self._evaluations.submit(self._evaluations.blocks.index(block), self._place_after(block))

    async def _evaluate(self, block: Block) -> Outcome:
        if block.kind == "synth":
            with suppress(ValueError):  # the outcome says what is wrong with it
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
        self._flash_block(evaluation, outcome)
        self._on_session_change()  # one refresh of the marks for all that come together

    def command_eval_all(self) -> None:
        self._evaluated_count += 1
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
        for nobody_takes_it in (NOT_CONNECTED, LIVE_OFF):
            if nobody_takes_it in problems:
                self._show(nobody_takes_it, error=True)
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
        block = self._block_under_cursor()
        if block is None or block.kind != "pattern" or block.slot is None:
            self._show("Nothing to mute here", answer=True)
            return
        self._do(self.session.toggle_mute(block.slot))

    def command_hush(self) -> None:
        self._do(self.session.hush())  # first: it is in the link's queue before all that is evaluated from now on
        self._evaluations.drop_for_hush()  # what was evaluated before it and isn't in the queue yet

    def _do(self, action: Awaitable[Outcome]) -> None:
        """Run something that doesn't wait behind evaluations, and show its outcome."""

        async def run() -> None:
            outcome = await action
            self._show(outcome.message, error=not outcome.ok)

        self.spawn(run())

    def command_save(self) -> None:
        self.filing.save()

    def command_open(self) -> None:
        self.filing.open()

    def command_find(self) -> None:
        self.filing.in_turn(self._finding.ask)

    def command_browse(self) -> None:
        self.filing.in_turn(self._browsing.ask)

    def command_help(self) -> None:
        self.filing.in_turn(lambda: self.filing.ask(HelpScreen()))

    def leave_at_once(self, return_code: int) -> None:
        """Without a question: the music goes on, and unsaved text goes to the recovery file."""
        try:
            self.filing.keep_text()
        finally:
            self.exit(return_code=return_code)

    # ---- for `filing` and the clipboard --------------------------------------------------------

    @property
    def path(self) -> Path | None:
        return self.filing.path

    @property
    def document_text(self) -> str:
        return self._area.text

    def show(self, message: str, error: bool = False) -> None:
        """The answer to a key."""
        self._show(message, error, answer=True)

    def load_document(self, text: str) -> None:
        """Another document, without a way back to this one."""
        self._area.load_text(text)
        self.text_changed()
        self.document_renamed()

    def replace_document(self, text: str) -> Replacement:
        """Another text for this document; ^Z brings the old one back."""
        replacement = self._area.replace_all(text)
        self.text_changed()
        self.document_renamed()
        return replacement

    def document_renamed(self) -> None:
        """Its name is another one, or what is in the file."""
        self._refresh_header()

    def music_plays(self) -> bool:
        return self.session.plays()

    async def stop_the_music(self, patience: float) -> bool:
        """Hush. If the Tracker doesn't confirm it in time, say so."""
        hush = self.session.hush()
        self._evaluations.drop_for_hush()
        await asyncio.wait([hush], timeout=patience)
        if not hush.done():
            self.show("The Tracker did not answer: the music may still be playing", error=True)
            return False
        if not hush.result().ok:
            self.show(f"The music may still be playing: {hush.result().message}", error=True)
        return hush.result().ok

    def copy_to_clipboard(self, text: str) -> None:
        if not text:
            return  # what is there is worth more
        self._clipboard = text

        async def copy() -> None:
            if not await self._clipboard_of_system.copy(text):
                super(TrackerLiveApp, self).copy_to_clipboard(text)

        self.spawn(copy())

    def paste_from_clipboard(self, put: Callable[[str], object]) -> None:
        """For ^V: `put` gets the system's clipboard, or Textual's if that can't be used."""

        async def paste() -> None:
            text = await self._clipboard_of_system.paste()
            put(self.clipboard if text is None else text)

        self.spawn(paste())


def _visible(block: Block, span: tuple[int, int]) -> tuple[int, int]:
    """The place of a mistake in the document. An empty one, such as the end, becomes the character next to it."""
    a, b = span
    if a == b:
        a, b = (a, a + 1) if block.body[a : a + 1].strip() else (max(0, a - 1), a)
    return block.start + a, block.start + b
