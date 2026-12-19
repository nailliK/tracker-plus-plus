# SPDX-License-Identifier: GPL-3.0-or-later
"""Which file the document is, and everything that could lose its text: save, open, recover and leave."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Coroutine
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from rich.cells import cell_len, set_cell_size

from tracker_live import files
from tracker_live.background import in_thread
from tracker_live.files import Conflict, NotOpened, NotSaved, Opened, Style
from tracker_live.recovery import Claim, Keeper, Recovery
from tracker_live.ui.screens import Bottom, ChoiceScreen, PromptScreen

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

UNTITLED = "untitled.tidal"
YES_NO = [("y", "Yes"), ("n", "No")]
YES_NO_CANCEL = [*YES_NO, ("c", "Cancel")]
PATIENCE = 2.0  # seconds that leaving waits for a save or a hush


class Filing:
    """One question at a time: `_turn` is held by what asks, or works on a file.

    The name, `saved` and the rest are set on the event loop only; files are read and written in threads.
    """

    def __init__(self, app: TrackerLiveApp, path: Path | None, state_dir: Path) -> None:
        self._app = app
        self.path: Path | None = None  # None: the document has no name yet
        self.saved: str | None = None  # the text as it is in the file; None: there is no file
        self._style = Style()
        self._known: bytes | None = None  # what is in the file, as far as we know
        self.text = ""  # at the start
        self.problem = ""  # at the start
        self.note = ""  # at the start
        self._asked_for = path
        self._offered_name: str | None = None  # saving failed: the next ^O asks for a name, beginning with this
        self._turn = asyncio.Lock()
        self._writing: set[asyncio.Task[None]] = set()
        self._leaving: Callable[[], object] | None = None  # cancels it
        self._leave_number = 0
        self._leaving_waits = False  # for a save or a hush, and not for an answer
        self._cannot_ask = False
        self._recovery = Recovery(state_dir / "recovery")
        self._keeper = Keeper(self._recovery, self._unsaved_text, self._no_recovery)
        if path is not None:
            try:
                opened = files.load(path)
            except NotOpened as e:
                # It stays without a name, so that saving can't overwrite what was not opened.
                self.problem = f"{path.name} was not opened: {e}"
            else:
                self._take(path, opened)
                self.text, self.note = opened.text, self._about(path, opened)

    # ---- the document --------------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.path.name if self.path else UNTITLED

    @property
    def unsaved(self) -> bool:
        """Whether text would be lost. An empty new document has none."""
        return self._app.document_text != (self.saved or "")

    def changed(self) -> None:
        """The text, its file or its name has changed."""
        self._keeper.changed()

    def _unsaved_text(self) -> tuple[Path | None, str] | None:
        return (self.path, self._app.document_text) if self.unsaved else None

    def _no_recovery(self, reason: str) -> None:
        self._app.show(f"Unsaved text is not kept: can't write a recovery file: {reason}", error=True)

    def _take(self, path: Path, opened: Opened) -> None:
        self.path, self._style, self._known = path, opened.style, opened.data
        self.saved = None if opened.data is None else opened.text
        self._offered_name = None

    @staticmethod
    def _about(path: Path, opened: Opened) -> str:
        if opened.mixed:
            return f"{path.name} has mixed line endings; saving makes them all {opened.style.newline_name}"
        return ""

    def _resolved(self, typed: str) -> Path:
        """Relative names count from the open file's folder."""
        return (self.path.parent if self.path else Path()).absolute() / os.path.expanduser(typed)

    # ---- asking --------------------------------------------------------------------------------

    async def _ask(self, screen: Bottom) -> str | None:
        return await self._app.push_screen_wait(screen)

    def in_turn(self, work: Callable[[], Coroutine[None, None, object]]) -> None:
        """Run this when nothing else asks or works on a file."""

        async def run() -> None:
            async with self._turn:
                await work()

        self._app.spawn(run())

    # ---- saving --------------------------------------------------------------------------------

    def save(self) -> None:
        self.in_turn(self._save)

    async def _save(self) -> bool:
        """Whether the text as it was is in the file now."""
        path, typed = self.path, self._offered_name
        if path is None or typed is not None:
            typed = await self._ask(PromptScreen("Save as:", typed or ""))
            if not typed:
                self._app.show("Not saved")
                return False
            path = self._resolved(typed)
        ours = await in_thread(files.same, path, self.path)
        known = self._known if ours else None
        again = typed if typed is not None else path.name
        while True:
            task = asyncio.create_task(self._write(path, known))
            self._writing.add(task)
            task.add_done_callback(self._write_ended)
            try:
                await asyncio.shield(task)
            except Conflict as e:
                why = "has changed on disk" if ours else "exists"
                question = f"{_short(path.name)} {why}. Overwrite it?"
                if await self._ask(ChoiceScreen(question, YES_NO_CANCEL)) != "y":
                    self._offered_name = again
                    self._app.show("Not saved")
                    return False
                known = e.data
            except NotSaved as e:
                self._offered_name = again
                self._app.show(f"{path.name} was not saved: {e}", error=True)
                return False
            else:
                self._app.show(f"Saved {path.name}")
                return True

    async def _write(self, path: Path, known: bytes | None) -> None:
        """Goes on if leaving is given up, so that the editor knows what is in the file."""
        text, style = self._app.document_text, self._style

        def secure() -> None:
            self._recovery.write(path, text)

        data = await in_thread(files.save, path, text, style, known, secure, name="save")
        self.path, self.saved, self._known, self._offered_name = path, text, data, None
        self._app.document_renamed()
        self._keeper.saved()

    def _write_ended(self, task: asyncio.Task[None]) -> None:
        self._writing.discard(task)
        if not task.cancelled():
            task.exception()  # if nobody waits for it any more

    # ---- opening -------------------------------------------------------------------------------

    def open(self) -> None:
        self.in_turn(self._open)

    async def _open(self) -> None:
        if self.unsaved:
            choices = [("s", "Save"), ("d", "Don't save"), ("c", "Cancel")]
            answer = await self._ask(ChoiceScreen("Save changes first?", choices))
            if answer == "s":
                if not await self._save():
                    return
            elif answer != "d":
                return
        text = self._app.document_text
        typed = await self._ask(PromptScreen("Open:"))
        if not typed:
            return
        path = self._resolved(typed)
        try:
            opened = await in_thread(files.load, path)
        except NotOpened as e:
            self._app.show(f"{path.name} was not opened: {e}", error=True)
            return
        if self._app.document_text != text:
            self._app.show(f"{path.name} was not opened: the text has changed meanwhile", error=True)
            return
        self._take(path, opened)
        self._app.load_document(opened.text)
        about = "New file" if opened.data is None else "Opened"
        self._app.show(self._about(path, opened) or f"{about} {path.name}")
        self.changed()
        claim = await in_thread(self._lost, path, opened.text)
        if claim:
            await self._offer(claim)

    # ---- recovering ----------------------------------------------------------------------------

    def start(self) -> None:
        """Offer what an editor that has ended left of this document."""
        claim = self._lost(self._asked_for, self.text)
        if claim:
            self.in_turn(lambda: self._offer(claim))

    def _lost(self, path: Path | None, text: str) -> Claim | None:
        with suppress(OSError, ValueError):
            while claim := self._recovery.find(path):
                if claim.text.removesuffix("\n") != text.removesuffix("\n"):
                    return claim
                claim.delete()  # nothing was lost
        return None

    async def _offer(self, claim: Claim) -> None:
        try:
            when = datetime.fromtimestamp(claim.time)
            day = "" if when.date() == datetime.now().date() else f"{when:%Y-%m-%d} "
            name = _short(claim.path.name if claim.path else UNTITLED)
            question = f"Recover unsaved text of {name} from {day}{when:%H:%M}?"
            answer = await self._ask(ChoiceScreen(question, YES_NO))
            if answer == "n":
                await in_thread(claim.delete)
            elif answer == "y":
                if self.path is None:  # the file couldn't be read
                    self.path = claim.path
                self._app.replace_document(claim.text)
                self._keeper.take_over(claim)
                self.changed()
                return
        except BaseException:
            claim.release()
            raise
        claim.release()

    # ---- leaving -------------------------------------------------------------------------------

    def leave(self) -> None:
        """Leave, after the questions there are. Never depends on a disk or on the Tracker."""
        if self._cannot_ask:
            self._app.leave_at_once(0)
            return
        if self._leaving:
            if not self._leaving_waits:
                return  # the question is about to come
            self._leaving()
        self._leaving_waits = False
        self._leave_number += 1
        self._leaving = self._app.spawn(self._leave_or_fail(self._leave_number)).cancel

    async def _leave_or_fail(self, number: int) -> None:
        try:
            await self._leave()
        except Exception:
            self._cannot_ask = True  # the next ^X just leaves, and the recovery file stays
            raise
        finally:
            if self._leave_number == number:
                self._leaving = None

    async def _leave(self) -> None:
        self._leaving_waits = True
        if self._writing:
            await asyncio.wait(self._writing, timeout=PATIENCE)
        has_turn = False
        if not self._writing:  # else it hangs, and has the turn
            with suppress(TimeoutError):
                has_turn = await asyncio.wait_for(self._turn.acquire(), PATIENCE)
        self._leaving_waits = False
        try:
            if await self._may_leave():
                self._keeper.close(keep=False)
                self._app.exit()
        finally:
            if has_turn:
                self._turn.release()

    async def _may_leave(self) -> bool:
        given_up: str | None = None
        while True:
            if self.unsaved and self._app.document_text != given_up:
                answer = await self._ask(ChoiceScreen("Save changes?", YES_NO_CANCEL))
                if answer == "y":
                    self._leaving_waits = True
                    if not await self._save():
                        return False
                    self._leaving_waits = False
                elif answer == "n":
                    given_up = self._app.document_text
                else:
                    return False
            if self._app.music_plays():
                answer = await self._ask(ChoiceScreen("Stop the music?", YES_NO_CANCEL))
                if answer == "y":
                    self._leaving_waits = True
                    if not await self._app.stop_the_music(PATIENCE):
                        return False
                    self._leaving_waits = False
                elif answer != "n":
                    return False
            # While it waited for the disk or the Tracker, something may have been typed.
            if not self.unsaved or self._app.document_text == given_up:
                return True

    def keep_text(self) -> None:
        """The editor ends without having asked: write the last change to the recovery file."""
        self._keeper.close(keep=True)


def _short(name: str, width: int = 30) -> str:
    """So that a question fits on the line."""
    return name if cell_len(name) <= width else set_cell_size(name, width - 1) + "…"
