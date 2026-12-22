# SPDX-License-Identifier: GPL-3.0-or-later
"""Which file the document is, and everything that could lose its text: save, open, recover and leave.

One thing at a time: whatever asks a question or works on a file holds `_turn`. Typing and ^K never wait for it.
Each open document has a recovery file of its own, which `Keeper` keeps up to date while the text is unsaved.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Coroutine
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from rich.cells import cell_len

from tracker_live import files
from tracker_live.files import Conflict, NotOpened, NotSaved, Opened
from tracker_live.recovery import Claim, Keeper, Recovery
from tracker_live.ui.cells import cut
from tracker_live.ui.screens import ChoiceScreen, Over, PromptScreen

if TYPE_CHECKING:
    from textual.worker import Worker

    from tracker_live.ui.app import TrackerLiveApp

UNTITLED = "untitled.tidal"
KEPT = f"Unsaved text of {UNTITLED} is kept: start without a file name to get it"
YES_NO = [("y", "Yes"), ("n", "No")]
YES_NO_CANCEL = [*YES_NO, ("c", "Cancel")]
LEAVE_WAIT = 2.0  # seconds that leaving waits for what has the turn, and for the hush: the protocol's reply limit


class _Document:
    """From opening to closing."""

    def __init__(self, path: Path | None, opened: Opened | None, recovery: Recovery) -> None:
        self.path = path  # None: it has no name yet
        self.newline = opened.newline if opened else "\n"
        self.known = opened.data if opened else None  # what is in the file, as far as we know
        self.saved = opened.text if opened and opened.data is not None else None  # its text; None: there is no file
        self.offered_name: str | None = None  # saving failed: the next ^O asks for a name, beginning with this
        self.recovery = recovery
        self.keeper: Keeper

    def is_unsaved(self, text: str) -> bool:
        """Whether saving this would change the file."""
        saved = self.saved or ""
        if text == saved or self.saved is None:
            return text != saved
        # Saving ends the last line, which can be all that differs. Only then is the file itself compared.
        same = text.removesuffix("\n") == saved.removesuffix("\n")
        return not (same and files.is_saved_as(text, self.newline, self.known))


class Filing:
    def __init__(self, app: TrackerLiveApp, path: Path | None, state_dir: Path) -> None:
        self._app = app
        self._folder = state_dir / "recovery"
        self.text = ""  # at the start
        self.problem = ""  # at the start
        self._asked_for = path
        self._turn = asyncio.Lock()
        self._question: Over | None = None  # that is open
        self._leaving: Worker[object] | None = None
        self._cannot_ask = False  # leaving failed once: the next ^X leaves at once
        self._no_recovery_told = False
        opened = None
        if path is not None:
            try:
                opened = files.load(path)
            except NotOpened as e:
                # It stays without a name, so that saving can't overwrite what was not opened.
                self.problem = f"{path.name} was not opened: {e}"
            else:
                self.text = opened.text
        self.doc = self._document(path if opened else None, opened)

    # ---- the document --------------------------------------------------------------------------

    def _document(self, path: Path | None, opened: Opened | None) -> _Document:
        doc = _Document(path, opened, Recovery(self._folder))
        doc.keeper = Keeper(doc.recovery, self._unsaved_text, self._no_recovery)
        return doc

    @property
    def path(self) -> Path | None:
        return self.doc.path

    @property
    def name(self) -> str:
        return self.path.name if self.path else UNTITLED

    @property
    def unsaved(self) -> bool:
        """Whether text would be lost. An empty new document has none."""
        return self.doc.is_unsaved(self._app.document_text)

    @property
    def starred(self) -> bool:
        """Whether the file isn't this text, also if there is no file yet."""
        return self.doc.saved is None or self.unsaved

    def changed(self) -> None:
        """The text, its file or its name has changed."""
        self.doc.keeper.changed()

    def _unsaved_text(self) -> tuple[Path | None, str] | None:
        return (self.doc.path, self._app.document_text) if self.unsaved else None

    def _no_recovery(self, reason: str) -> None:
        if not self._no_recovery_told:
            self._no_recovery_told = True
            self._app.show(f"Unsaved text is not kept: can't write a recovery file: {reason}", error=True)

    def _resolved(self, typed: str) -> Path:
        """Relative names count from the open file's folder."""
        return (self.path.parent if self.path else Path()).absolute() / os.path.expanduser(typed)

    def _close(self, last: tuple[Path | None, str] | None = None) -> None:
        """The document goes: its recovery file keeps `last`, or with None it goes too."""
        self.doc.keeper.close(last)

    def keep_text(self) -> None:
        """The editor ends without having asked: the last change goes to the recovery file."""
        self.doc.keeper.keep()

    # ---- asking --------------------------------------------------------------------------------

    async def ask(self, screen: Over) -> str | None:
        """Every question, prompt and help goes through here."""
        before, self._question = self._question, screen
        try:
            return await self._app.push_screen_wait(screen)
        finally:
            self._question = before

    async def _ask_name(self, label: str, initial: str = "") -> str | None:
        typed = await self.ask(PromptScreen(label, initial))
        return typed if typed and typed.strip() else None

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
        doc = self.doc
        path, typed = doc.path, doc.offered_name
        if path is None or typed is not None:
            typed = await self._ask_name("Save as:", typed or "")
            if not typed:
                self._app.show("Not saved")
                return False
            path = self._resolved(typed)
        ours = await asyncio.to_thread(files.same, path, doc.path)
        known = doc.known if ours else None
        while True:
            text = self._app.document_text
            try:
                data = await asyncio.to_thread(files.save, path, text, doc.newline, known)
            except Conflict as e:
                why = "has changed on disk" if ours else "exists"
                if await self.ask(ChoiceScreen(f"{path.name} {why}. Overwrite it?", YES_NO_CANCEL)) == "y":
                    known = e.data
                    continue
                failure = "Not saved"
            except NotSaved as e:
                failure = f"{path.name} was not saved: {e}"
            else:
                break
            doc.offered_name = typed if typed is not None else path.name
            self._app.show(failure, error=failure != "Not saved")
            return False
        doc.path, doc.saved, doc.known, doc.offered_name = path, text, data, None
        self._app.document_renamed()
        if not self.unsaved:  # before it is told: else a kill right after it would leave the text that was saved
            with suppress(OSError):
                await asyncio.to_thread(doc.recovery.remove)
        self.changed()
        self._app.show(f"Saved {path.name}")
        return True

    # ---- opening -------------------------------------------------------------------------------

    def open(self) -> None:
        self.in_turn(self._open)

    async def _open(self) -> None:
        while self.unsaved:
            choices = [("s", "Save"), ("d", "Don't save"), ("c", "Cancel")]
            answer = await self.ask(ChoiceScreen("Save changes first?", choices))
            if answer == "d":
                break
            if answer != "s" or not await self._save():
                return
        text = self._app.document_text
        typed = await self._ask_name("Open:")
        if not typed:
            return
        path = self._resolved(typed)
        try:
            opened = await asyncio.to_thread(files.load, path)
        except NotOpened as e:
            self._app.show(f"{path.name} was not opened: {e}", error=True)
            return
        if self._app.document_text != text:
            self._app.show(f"{path.name} was not opened: the text has changed meanwhile", error=True)
            return
        self._close()
        self.doc = self._document(path, opened)
        self._app.load_document(opened.text)
        self._app.show(f"{'New file' if opened.data is None else 'Opened'} {path.name}")
        if lost := await asyncio.to_thread(self._lost, path, opened.text):
            await self._offer(*lost)

    # ---- recovering ----------------------------------------------------------------------------

    def start(self) -> None:
        """Offer what an editor that has ended left of this document, and tell of a text without a name.

        Nothing else would: it belongs to no file, so it is offered only to an editor started without one.
        """
        if self._asked_for and not self.problem and (kept := self._lost(None, "")):
            kept[0].release()  # not taken, only looked at
            self._app.show(KEPT)
        if lost := self._lost(self._asked_for, self.text):
            self.in_turn(lambda: self._offer(*lost))

    def _lost(self, path: Path | None, text: str) -> tuple[Claim, bool] | None:
        """The newest lost text, and whether the file is newer."""
        with suppress(OSError, ValueError):
            while claim := self.doc.recovery.find(path):
                if claim.text.removesuffix("\n") == text.removesuffix("\n"):
                    claim.delete()  # nothing was lost
                    continue
                with suppress(OSError):
                    return claim, path is not None and path.stat().st_mtime > claim.time
                return claim, False
        return None

    async def _offer(self, claim: Claim, file_is_newer: bool) -> None:
        try:
            when = datetime.fromtimestamp(claim.time)
            day = "" if when.date() == datetime.now().date() else f"{when:%Y-%m-%d} "
            start, newer = "Recover unsaved text of ", " (the file is newer)" if file_is_newer else ""
            end = f" from {day}{when:%H:%M}{newer}?"
            room = self._app.size.width - 2 - cell_len(end + " Yes / No")  # 2: the margins
            if room - len(start) < 10:
                start = "Recover text of "
            question = start + cut(claim.path.name if claim.path else UNTITLED, max(8, room - len(start))) + end
            answer = await self.ask(ChoiceScreen(question, YES_NO))
            if answer == "y":
                doc = self.doc
                if doc.path is None:  # the file couldn't be read
                    doc.path = claim.path
                is_the_files = doc.saved is not None and self._app.document_text == doc.saved
                self._app.replace_document(claim.text)
                undo = "brings the file's text back" if is_the_files else "takes it out again"
                self._app.show(f"Recovered; ^Z {undo}")
                try:
                    await asyncio.to_thread(doc.recovery.write, doc.path, claim.text)
                except OSError:
                    return  # the old file stays until the keeper has written this one
            if answer in ("y", "n"):
                with suppress(OSError):
                    await asyncio.to_thread(claim.delete)
        finally:
            claim.release()

    # ---- leaving -------------------------------------------------------------------------------

    def leave(self) -> None:
        """Leave, after the questions there are. Waits at most LEAVE_WAIT for a save or the Tracker."""
        if self._cannot_ask:
            self._app.leave_at_once(0)
        elif self._leaving is None or self._leaving.is_finished:
            self._leaving = self._app.spawn(self._leave_or_fail())

    async def _leave_or_fail(self) -> None:
        try:
            await self._leave()
        except Exception:
            self._cannot_ask = True  # the recovery file stays
            raise

    async def _leave(self) -> None:
        has_turn = False
        with suppress(TimeoutError):
            has_turn = await asyncio.wait_for(self._turn.acquire(), LEAVE_WAIT)
        try:
            if await self._may_leave():
                self._close()
                self._app.exit()
        finally:
            if has_turn:
                self._turn.release()

    async def _may_leave(self) -> bool:
        given_up: str | None = None  # the text that No was the answer for
        while True:
            if self.unsaved and self._app.document_text != given_up:
                text = self._app.document_text
                answer = await self.ask(ChoiceScreen("Save changes?", YES_NO_CANCEL))
                if answer == "n":
                    given_up = text
                elif answer != "y" or not await self._save():
                    return False
            if self._app.music_plays():
                answer = await self.ask(ChoiceScreen("Stop the music?", YES_NO_CANCEL))
                if answer == "y" and not await self._app.stop_the_music(LEAVE_WAIT):
                    return False
                if answer not in ("y", "n"):
                    return False
            # While it waited for the disk or the Tracker, something may have been typed.
            if not self.unsaved or self._app.document_text == given_up:
                return True
