# SPDX-License-Identifier: GPL-3.0-or-later
"""All names of the library, to look through and insert one."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Static

from tracker_live.complete import Candidate, Context, candidates, on_synth_line
from tracker_live.faults import guarded
from tracker_live.session import Library
from tracker_live.ui.popup import CompletingArea, Lists, Names, lists_of, same_lists
from tracker_live.ui.screens import Over, PromptLine
from tracker_live.ui.slot_line import LEAST_HEIGHT

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp


class _Filter(PromptLine):
    """Hands on the keys for the list, and those of the editor's commands. Tells every change at once."""

    BINDINGS = [
        Binding("up", "screen.move(-1)"),
        Binding("down", "screen.move(1)"),
        Binding("pageup", "screen.page(-1)"),
        Binding("pagedown", "screen.page(1)"),
        Binding("ctrl+e", "screen.command('eval')"),
        Binding("ctrl+a", "screen.command('eval_all')"),
        Binding("ctrl+t", "screen.command('mute')"),
        Binding("ctrl+f", "screen.leave_for('find')"),
        Binding("ctrl+o", "screen.leave_for('save')"),
        Binding("ctrl+r", "screen.leave_for('open')"),
        Binding("ctrl+g", "screen.leave_for('help')"),
    ]

    @guarded()
    def watch_value(self, value: str) -> None:
        if self.is_attached:
            self.screen.look(value)


class BrowserScreen(Over):
    """Every instrument and patch, or only the patches. Closes with the chosen name.

    It lies over the text only: the Tracker's state, the slots and the messages stay in sight.
    """

    DEFAULT_CSS = """
    BrowserScreen { background: transparent; }
    BrowserScreen Vertical {
        margin: 1 0 3 0; background: $background;
        border-top: solid $foreground; border-bottom: solid $foreground;
    }
    BrowserScreen.-low Vertical { margin: 1 0 2 0; }
    BrowserScreen Horizontal { height: 1; padding: 0 1; }
    BrowserScreen Static { width: auto; height: 1; }
    BrowserScreen Input, BrowserScreen Input:focus {
        width: 1fr; height: 1; border: none; padding: 0; background: $background; background-tint: transparent;
    }
    BrowserScreen Names { height: 1fr; }
    """
    BINDINGS = [Binding("ctrl+p", "cancel", show=False, priority=True)]
    VERTICAL_BREAKPOINTS = [(0, "-low"), (LEAST_HEIGHT, "-high")]  # where the line of slots is
    CLOSES_ON = ("enter", "ctrl+p", "ctrl+f", "ctrl+o", "ctrl+r", "ctrl+g")

    def __init__(self, library: Library, only_patches: bool = False) -> None:
        super().__init__()
        self._library = library
        self._known: Lists = ()
        self._only_patches = only_patches
        self._typed = ""
        self._line = _Filter(compact=True)
        self._note = Static("", markup=False)
        self._names = Names()

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_subtitle = "Enter Insert  ↑↓ Choose  Esc Close"
            with Horizontal():
                yield Static("Insert: ", markup=False)
                yield self._line
                yield self._note
            yield self._names

    def on_mount(self) -> None:
        with guarded():
            self._fill()

    def _fill(self) -> None:
        self._show(self._names.fill)

    def _show(self, fill: Callable[[list[Candidate]], None]) -> None:
        self._known = lists_of(self._library)
        names = self._matching()
        fill(names)
        self._note.update("" if names else " No match")

    def _matching(self) -> list[Candidate]:
        typed = "_".join(self._typed.lower().split())  # as the Tracker makes names
        if self._only_patches:
            return candidates(Context("patch", typed, 0), self._library, sys.maxsize)
        only_instruments = Library(instruments=self._library.instruments)
        instruments = candidates(Context("sound", typed, 0), only_instruments, sys.maxsize)
        # `engine/name` is for synth lines. In a pattern, a patch has its name only.
        patches = [
            replace(patch, text=patch.text.rpartition("/")[2])
            for patch in candidates(Context("patch", "", 0), self._library, sys.maxsize)
        ]
        found = [patch for patch in patches if typed in patch.text.lower()]
        return instruments + sorted(found, key=lambda patch: not patch.text.lower().startswith(typed))

    def library_changed(self) -> None:
        """To be called when it may have changed."""
        if not same_lists(self._known, lists_of(self._library)):
            self._show(self._names.update_rows)

    def look(self, typed: str) -> None:
        """Show what goes with this."""
        if typed != self._typed:
            self._typed = typed
            self._fill()

    @guarded()
    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.look(event.value)
        self.library_changed()
        if name := self._names.take():
            self.close(name.text)

    def action_move(self, by: int) -> None:
        self._names.move(by)

    def action_page(self, by: int) -> None:
        self._names.move(by * max(1, self._names.size.height - 1), around=False)

    def action_command(self, name: str) -> None:
        """Runs in the text below."""
        self.app.run_command(name)

    def action_leave_for(self, name: str) -> None:
        """Asks something itself, so this must be closed."""
        self.close(None)
        self.app.run_command(name)


class Browsing:
    def __init__(self, app: TrackerLiveApp, area: CompletingArea) -> None:
        self._app = app
        self._area = area
        self._screen: BrowserScreen | None = None

    async def ask(self) -> None:
        area, library, document = self._area, self._app.session.library, self._app.filing.doc
        text, selection = area.text, area.selection
        only_patches = on_synth_line(text, area.location_to_offset(area.cursor_location))
        if not library.patches and (only_patches or not library.instruments):
            what = "patches" if only_patches else "instruments or patches"
            self._app.show(f"No {what} are known: the Tracker lists them")
            return
        self._screen = BrowserScreen(library, only_patches)
        try:
            name = await self._app.filing.ask(self._screen)
        finally:
            self._screen = None
        if name is None:
            return
        if self._app.filing.doc is not document or area.text != text:
            self._app.show(f"{name} was not inserted: the text has changed meanwhile", error=True)
            return
        area.insert_name(name, selection)

    def library_changed(self) -> None:
        if self._screen and self._screen.is_mounted:
            self._screen.library_changed()
