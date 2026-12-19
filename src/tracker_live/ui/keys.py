# SPDX-License-Identifier: GPL-3.0-or-later
"""Keys take effect in the order they were pressed, however fast they come.

Textual gives a key to the focused widget, and runs the action of a key with a binding only when the widget has
handed it back to the app. Three things go wrong if keys come faster than that:

- Characters overtake Backspace, the arrows and other keys with a binding. So our widgets run their own
  bindings themselves: see bindings.py.
- A key that opens or closes something takes a moment, and what is typed then would go to the widget before it.
  So the app holds back the keys behind such a key: `KeyOrder`. What opens gets them. If nothing opens, or not
  within `PATIENCE`, they are text like any other, where they can be seen and undone.
- ^V has to ask the system for its clipboard. So the keys behind it are held back too, until the text is in or
  will not come. If that takes longer than `PATIENCE`, they go first, and `CodeArea.paste_at` finds the place.

^K is never held back. It takes effect at once, and again in its turn if something was evaluated in between:
what was pressed before it must not sound after it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from textual import events

from tracker_live.faults import guarded
from tracker_live.ui.code_area import CodeArea
from tracker_live.ui.screens import CANCELS, ChoiceScreen, Over, PromptLine

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

PATIENCE = 0.5  # seconds that keys are held back, at most

# Keys of the editor whose command opens something. Save does only if it asks for a name.
OPENS = {"ctrl+p": "browse", "ctrl+f": "find", "ctrl+r": "open", "ctrl+g": "help", "ctrl+o": "save"}
PASTE = "paste"  # no command of the app's: the widget does it


@dataclass(eq=False)
class _Hold:
    """Keys are held back until this is over."""

    command: str | None  # that it waits for. None: it began with a key that can close what is open
    work: object | None = None  # of `Filing`, which asks and opens, or a paste
    over: bool = False


class KeyOrder:
    """`dispatch` is what the app does with a key or a paste. All of it runs in the app's own task, or is held."""

    def __init__(self, app: TrackerLiveApp, dispatch: Callable[[events.Event], Awaitable[None]]) -> None:
        self._app = app
        self._dispatch = dispatch
        self._hold: _Hold | None = None
        self.command = ""  # the last one that began
        self._held: deque[events.Key | events.Paste | int] = deque()  # int: a ^K, see `_hush_in_turn`

    @property
    def holding(self) -> bool:
        return self._hold is not None

    async def take(self, event: events.Key | events.Paste) -> None:
        if isinstance(event, events.Key) and event.key == "ctrl+k":
            evaluated = self._app.evaluated
            with guarded(asked=True):
                await self._dispatch(event)
            if self._hold:
                self._held.append(evaluated)
            else:
                self._hush_in_turn(evaluated)
        elif self._hold:
            self._held.append(event)
        else:
            await self._send(event)

    async def _send(self, event: events.Key | events.Paste) -> None:
        screen, key = self._app.screen, event.key if isinstance(event, events.Key) else ""
        with guarded(asked=True):
            if isinstance(screen, Over) and screen.can_close_on(key):
                # As a task: it can wait for the widgets, and ^K must not wait for it.
                self._app.spawn(self._close(event, screen, self._begin(None)))
                return
            command = None if isinstance(screen, Over) else OPENS.get(key)
            if command and (command != "save" or self._app.filing.asks_name):
                self._begin(command)
            if key == "ctrl+v" and isinstance(self._app.focused, CodeArea | PromptLine):
                self._begin(PASTE)
            await self._dispatch(event)

    def _hush_in_turn(self, evaluated: int) -> None:
        """Behind all keys that the widget still has. `evaluated`: how much was, at the ^K."""
        widget = self._app.focused or self._app.screen
        widget.call_later(self._app.hush_in_turn, evaluated)

    # ---- holding -------------------------------------------------------------------------------

    def _begin(self, command: str | None) -> _Hold:
        self._hold = hold = _Hold(command)
        self._app.set_timer(PATIENCE, partial(self._end, hold))
        return hold

    async def _close(self, event: events.Event, screen: Over, hold: _Hold) -> None:
        try:
            await self._dispatch(event)
            await screen.keys_done()
        finally:
            if self._app.screen is screen:  # it was no key to close it
                self._end(hold)

    @guarded()
    def _end(self, hold: _Hold) -> None:
        if hold is self._hold and not hold.over:
            hold.over = True
            self._app.call_later(self._send_held)  # in the app's task. Keys that come before are held too.

    async def _send_held(self) -> None:
        self._hold = None
        while self._held and not self._hold:  # one of them can begin another one
            held = self._held.popleft()
            if isinstance(held, int):
                self._hush_in_turn(held)
            else:
                await self._send(held)

    # ---- what `Filing`, the screens and a paste tell -------------------------------------------

    def pasting(self) -> object:
        """A ^V asks for the clipboard now. Returns what to call `done` with when it has had its effect."""
        work, hold = object(), self._hold  # of this ^V, or already of a later key
        if hold and hold.work is None and hold.command == PASTE:
            hold.work = work
        return work

    def belongs_to(self, work: object) -> None:
        """The command that has just begun asks for this work."""
        hold = self._hold  # of this command, or already of a later key
        if hold and hold.work is None and hold.command in (None, self.command):
            hold.work = work

    def done(self, work: object) -> None:
        """This work opens nothing more, or only after a while. Or this paste is over."""
        hold = self._hold
        if hold and (hold.command is None if hold.work is None else hold.work is work):
            self._end(hold)

    def ready(self, screen: Over) -> None:
        """It is open, and takes keys."""
        if self._hold and isinstance(screen, ChoiceScreen):
            # Typed before the question could be read, this is no answer, nor text. Escape and ^X are for it.
            while self._held and not (isinstance(self._held[0], events.Key) and self._held[0].key in CANCELS):
                if isinstance(held := self._held.popleft(), int):
                    self._hush_in_turn(held)
        if self._hold:
            self._end(self._hold)
