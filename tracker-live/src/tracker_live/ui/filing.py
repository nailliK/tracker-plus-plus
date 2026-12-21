# SPDX-License-Identifier: GPL-3.0-or-later
"""Which file the document is, and everything that could lose its text: save, open, recover and leave.

Whose text is where, and when a recovery file may go, is written down in recovery.py. Here:

- Each open document is a `_Document`, with a recovery file of its own. Whatever comes late (a write, a read,
  an answer) is applied to the document it was started for, or not at all.
- A write goes on if whoever waits for it is cancelled. Until it has really ended, no other save and no
  opening begins, and the document counts as unsaved. Typing and ^K don't wait for it, and ^X only a moment.
- While a write runs, No (and "Don't save") doesn't delete the unsaved text: it stays in the recovery file
  unless the write ends well before the editor has gone. The question on leaving promises that only if the
  newest text is in that file already, and else says that there will be no copy. The promise is checked again
  before leaving: if it can't be kept, the editor stays open, once, and the next question doesn't promise.
- Recovered text that stands is decided on together with the document's. If it was undone, it is kept.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable, Coroutine
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from rich.cells import cell_len, set_cell_size

from tracker_live import files
from tracker_live.background import at_most, in_thread
from tracker_live.faults import guarded
from tracker_live.files import Conflict, NotOpened, NotSaved, Opened, Style
from tracker_live.recovery import Claim, Keeper, Outdated, Recovery
from tracker_live.ui.code_area import Replacement
from tracker_live.ui.screens import ChoiceScreen, Over, PromptScreen

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp

_log = logging.getLogger(__name__)

UNTITLED = "untitled.tidal"
KEPT = f"Unsaved text of {UNTITLED} is kept: start without a file name to get it"
YES_NO = [("y", "Yes"), ("n", "No")]
YES_NO_CANCEL = [*YES_NO, ("c", "Cancel")]
COPY_PATIENCE = 1.0  # seconds that a question waits for the recovery file
PATIENCE = 2.0  # seconds that leaving waits for a save or a hush


@dataclass(eq=False)
class _Recovered:
    claim: Claim
    edit: Replacement  # that put it in the document


class _Document:
    """From opening to closing."""

    def __init__(self, path: Path | None, opened: Opened | None, recovery: Recovery) -> None:
        self.path = path  # None: it has no name yet
        self.style = opened.style if opened else Style()
        self.known = opened.data if opened else None  # what is in the file, as far as we know
        self.saved = opened.text if opened and opened.data is not None else None  # its text; None: there is no file
        self.offered_name: str | None = None  # saving failed: the next ^O asks for a name, beginning with this
        self.writing = False
        self.closed = False
        self.torn = False  # writing in place failed in the middle
        self.asked_in_write = False  # the last question on leaving came while a write ran
        self.promised = False  # and it said that No keeps a copy if the write fails
        self.broke_promise = False  # during this write
        self.recovered: list[_Recovered] = []
        self.recovery = recovery
        self.keeper: Keeper

    def is_unsaved(self, text: str) -> bool:
        """Whether saving this would change the file."""
        saved = self.saved or ""
        if text == saved or self.saved is None:
            return text != saved
        # Saving ends the last line, which can be all that differs. Only then is the file itself compared.
        same = text.removesuffix("\n") == saved.removesuffix("\n")
        return not (same and files.is_saved_as(text, self.style, self.known))

    def standing(self) -> list[Claim]:
        """The recovered texts that this one has grown out of."""
        return [r.claim for r in self.recovered if r.edit.stands]

    def replaces(self) -> tuple[str, ...]:
        return tuple(claim.file.name for claim in self.standing())

    def close(self, refused: str | None) -> None:
        """Its text is saved, or `refused` with No. `keeper.stop` comes before. Can be called in a thread."""
        self.closed = True
        last = None if refused is None else (self.path, refused)
        promised = self.asked_in_write and refused is not None
        gone = False
        try:
            gone = self.recovery.close(last, keep=False, replaces=self.replaces(), promised=promised)
        except OSError as e:
            _log.info("the last change is lost: %s", e)
        standing = self.standing()
        if refused is not None and gone:
            for claim in standing:
                with suppress(OSError):
                    claim.delete()
        for recovered in self.recovered:
            # A write that runs does that when it ends, or deletes what it has saved.
            if not (self.recovery.runs and recovered.claim in standing):
                recovered.claim.release()

    def release(self) -> None:
        for recovered in self.recovered:
            recovered.claim.release()


class Filing:
    """One question at a time: `_turn` is held by what asks, or works on a file.

    A document's fields are set on the event loop only; files are read and written in threads.
    """

    def __init__(self, app: TrackerLiveApp, path: Path | None, state_dir: Path) -> None:
        self._app = app
        self._folder = state_dir / "recovery"
        self.text = ""  # at the start
        self.problem = ""  # at the start
        self.note = ""  # at the start
        self._asked_for = path
        self._turn = asyncio.Lock()
        self._writing: set[asyncio.Task[None]] = set()
        self._written_name = ""
        self._given_up: set[asyncio.Task[None]] = set()  # writes that nobody waits for
        self._questions = 0  # asked so far
        self._question: Over | None = None  # that is open
        self._leaving: Callable[[], object] | None = None  # cancels it
        self._leave_number = 0
        self._leaving_waits = False  # for a save or a hush, and not for an answer
        self._leave_begins = False  # it waits for what was asked for before
        self._cannot_ask = False
        self._work: object = None  # what has the turn
        self._no_recovery_told = False
        opened = None
        if path is not None:
            try:
                opened = files.load(path)
            except NotOpened as e:
                # It stays without a name, so that saving can't overwrite what was not opened.
                self.problem = f"{path.name} was not opened: {e}"
            else:
                self.text, self.note = opened.text, self._about(path, opened)
        self.doc = self._document(path if opened else None, opened)

    # ---- the document --------------------------------------------------------------------------

    def _document(self, path: Path | None, opened: Opened | None) -> _Document:
        doc = _Document(path, opened, Recovery(self._folder))
        doc.keeper = Keeper(doc.recovery, lambda: self._unsaved_text(doc), self._no_recovery, doc.replaces)
        return doc

    @property
    def path(self) -> Path | None:
        return self.doc.path

    @property
    def saved(self) -> str | None:
        return self.doc.saved

    @property
    def torn(self) -> bool:
        return self.doc.torn

    @property
    def name(self) -> str:
        return self.path.name if self.path else UNTITLED

    @property
    def unsaved(self) -> bool:
        """Whether text would be lost. An empty new document has none."""
        return self.doc.is_unsaved(self._app.document_text) or self.doc.writing or self.doc.torn

    @property
    def starred(self) -> bool:
        """Whether the file isn't this text, also if there is no file yet."""
        return self.saved is None or self.doc.is_unsaved(self._app.document_text) or self.torn

    @property
    def asks_name(self) -> bool:
        """Whether saving does."""
        return self.path is None or self.doc.offered_name is not None

    @property
    def moment(self) -> tuple[_Document, int]:
        """Changes when another document is opened, or a question."""
        return self.doc, self._questions

    def changed(self) -> None:
        """The text, its file or its name has changed."""
        self.doc.keeper.changed()

    def _unsaved_text(self, doc: _Document) -> tuple[Path | None, str] | None:
        assert doc is self.doc, "the keeper of a closed document"
        return (doc.path, self._app.document_text) if self.unsaved else None

    def _no_recovery(self, reason: str) -> None:
        if not self._no_recovery_told:
            self._no_recovery_told = True
            self._app.show(f"Unsaved text is not kept: can't write a recovery file: {reason}", error=True)

    @staticmethod
    def _about(path: Path, opened: Opened) -> str:
        if opened.mixed:
            return f"{path.name} has mixed line endings; saving makes them all {opened.style.newline_name}"
        return ""

    def _resolved(self, typed: str) -> Path:
        """Relative names count from the open file's folder."""
        return (self.path.parent if self.path else Path()).absolute() / os.path.expanduser(typed)

    # ---- asking --------------------------------------------------------------------------------

    async def ask(self, screen: Over) -> str | None:
        """Every question, prompt and help goes through here."""
        if self._leave_begins and self._leaving:  # ^X came behind the key that asks
            self._leaving()
            if not isinstance(screen, ChoiceScreen):
                return None
        self._questions += 1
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
        self._tell_of_writing()
        this = object()
        self._app.keys.belongs_to(this)

        async def run() -> None:
            try:
                async with self._turn:
                    self._work = this
                    await work()
            finally:
                self._app.keys.done(this)

        self._app.spawn(run())

    # ---- saving --------------------------------------------------------------------------------

    def _tell_of_writing(self) -> None:
        if self._writing:
            self._app.show(f"Still writing {self._written_name}…")

    async def _no_write_runs(self) -> None:
        """A write that was given up may go on."""
        while self._writing:
            self._tell_of_writing()
            await asyncio.wait(self._writing)
            await asyncio.sleep(0)  # what it has to say comes first

    def save(self) -> None:
        self.in_turn(self._save)

    async def _save(self) -> bool:
        """Whether the text as it was is in the file now."""
        await self._no_write_runs()
        doc = self.doc
        path, typed = doc.path, doc.offered_name
        if path is None or typed is not None:
            typed = await self._ask_name("Save as:", typed or "")
            if not typed:
                self._app.show("Not saved")
                return False
            path = self._resolved(typed)
        ours = await in_thread(files.same, path, doc.path)
        known = doc.known if ours else None
        again = typed if typed is not None else path.name
        while True:
            await self._no_write_runs()
            if self.doc is not doc:
                self._app.show("Not saved")
                return False
            self._written_name = path.name
            task = asyncio.create_task(self._write(doc, path, known, again))
            self._writing.add(task)
            task.add_done_callback(self._write_ended)
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                self._given_up.add(task)
                raise
            except Conflict as e:
                why = "has changed on disk" if ours else "exists"
                question = f"{_short(path.name)} {why}. Overwrite it?"
                if await self.ask(ChoiceScreen(question, YES_NO_CANCEL)) != "y":
                    self._app.show("Not saved")
                    return False
                known = e.data
            except NotSaved as e:
                self._app.show(f"{path.name} was not saved: {e}", error=True)
                return False
            else:
                self._app.show(f"Saved {path.name}")
                return True

    async def _write(self, doc: _Document, path: Path, known: bytes | None, again: str) -> None:
        """Goes on if leaving is given up, so that the editor knows what is in the file."""
        text, style, order = self._app.document_text, doc.style, doc.recovery.next_order()
        standing, replaces = doc.standing(), doc.replaces()

        def write() -> bytes:
            with files.job():
                try:
                    data = files.save(
                        path, text, style, known, lambda: doc.recovery.hold(path, text, order, replaces)
                    )
                except BaseException as e:
                    doc.recovery.failed(getattr(e, "torn", False))
                    if doc.closed:
                        doc.release()
                    raise
                for decided in (lambda: doc.recovery.saved(order), *(claim.delete for claim in standing)):
                    with suppress(OSError):
                        decided()
                return data

        doc.recovery.begin()
        doc.broke_promise = False
        doc.writing = True
        self._app.keys.done(self._work)  # it can take long, and what is typed now is not in the file
        try:
            data = await in_thread(write, name="save")
        except (Conflict, NotSaved) as e:
            doc.offered_name = again
            doc.torn = doc.torn or getattr(e, "torn", False)
            raise
        else:
            doc.path, doc.saved, doc.known, doc.offered_name, doc.torn = path, text, data, None, False
        finally:
            doc.writing = False
            if doc is self.doc:
                self._app.document_renamed()
                doc.keeper.changed()

    def _write_ended(self, task: asyncio.Task[None]) -> None:
        self._writing.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if task not in self._given_up:
            return
        self._given_up.discard(task)
        name = self._written_name
        match error:
            case None:
                self._app.show(f"Saved {name}")
            case Conflict():
                self._app.show(f"{name} was not saved: there is something else in the file", error=True)
            case _:
                self._app.show(f"{name} was not saved: {error}", error=True)

    # ---- opening -------------------------------------------------------------------------------

    def open(self) -> None:
        self.in_turn(self._open)

    async def _open(self) -> None:
        await self._no_write_runs()
        doc, text = self.doc, self._app.document_text
        while self.unsaved:
            choices = [("s", "Save"), ("d", "Don't save"), ("c", "Cancel")]
            text = self._app.document_text
            answer = await self.ask(ChoiceScreen("Save changes first?", choices))
            if answer == "d":
                break
            if answer != "s" or not await self._save():
                return
            text = self._app.document_text  # if it isn't what was saved, ask again
        typed = await self._ask_name("Open:")
        if not typed:
            return
        path, moment = self._resolved(typed), self.moment
        try:
            opened = await in_thread(files.load, path)
        except NotOpened as e:
            self._app.show(f"{path.name} was not opened: {e}", error=True)
            return
        if self._app.document_text != text:
            self._app.show(f"{path.name} was not opened: the text has changed meanwhile", error=True)
            return
        if self.moment != moment or self._writing:
            self._app.show(f"{path.name} was not opened: something else was asked meanwhile", error=True)
            return
        refused = text if self.unsaved else None
        doc.keeper.stop()
        self.doc = new = self._document(path, opened)
        self._app.load_document(opened.text)
        about = "New file" if opened.data is None else "Opened"
        self._app.show(self._about(path, opened) or f"{about} {path.name}")
        self.changed()
        await in_thread(doc.close, refused)
        lost = await in_thread(self._lost, new, path, opened.text)
        if lost:
            await self._offer(new, *lost)

    # ---- recovering ----------------------------------------------------------------------------

    def start(self) -> None:
        """Offer what an editor that has ended left of this document, and tell of a text without a name.

        Nothing else would: it belongs to no file, so it is offered only to an editor started without one.
        """
        doc = self.doc
        if self._asked_for and not self.problem and not self.note and (kept := self._lost(doc, None, "")):
            kept[0].release()  # not taken, only looked at
            self._app.show(KEPT)
        lost = self._lost(doc, self._asked_for, self.text)
        if lost:
            self.in_turn(lambda: self._offer(doc, *lost))

    @staticmethod
    def _lost(doc: _Document, path: Path | None, text: str) -> tuple[Claim, bool] | None:
        """The newest lost text, and whether the file is newer."""
        with suppress(OSError, ValueError):
            while claim := doc.recovery.find(path):
                if claim.text.removesuffix("\n") == text.removesuffix("\n"):
                    claim.delete()  # nothing was lost
                    continue
                with suppress(OSError):
                    return claim, path is not None and path.stat().st_mtime > claim.time
                return claim, False
        return None

    async def _offer(self, doc: _Document, claim: Claim, file_is_newer: bool) -> None:
        try:
            question = self._offer_text(claim, file_is_newer)
            answer = await self.ask(ChoiceScreen(question, YES_NO))
            if answer == "n":
                await in_thread(claim.delete)
            elif answer == "y" and doc is self.doc:
                if doc.path is None:  # the file couldn't be read
                    doc.path = claim.path
                is_the_files = doc.saved is not None and self._app.document_text == doc.saved
                doc.recovered.append(_Recovered(claim, self._app.replace_document(claim.text)))
                self.changed()
                undo = "brings the file's text back" if is_the_files else "takes it out again"
                self._app.show(f"Recovered; ^Z {undo}")
                return
        except BaseException:
            claim.release()
            raise
        claim.release()

    def _offer_text(self, claim: Claim, file_is_newer: bool) -> str:
        when = datetime.fromtimestamp(claim.time)
        day = "" if when.date() == datetime.now().date() else f"{when:%Y-%m-%d} "
        end = f" from {day}{when:%H:%M}{' (the file is newer)' if file_is_newer else ''}?"
        start = "Recover unsaved text of "
        room = self._app.size.width - 2 - len(" Yes / No") - len(end)
        if room - len(start) < 10:
            start = "Recover text of "
        name = claim.path.name if claim.path else UNTITLED
        return start + _short(name, max(8, min(30, room - len(start)))) + end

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
            self._app.keys.done(None)
            if self._leave_number == number:
                self._leaving = None
                self._leave_begins = False

    async def _leave(self) -> None:
        if self._question:  # ^X came right behind the key that opened it, and is for it
            await self._question.action_cancel()
            return
        self._leaving_waits = self._leave_begins = True
        if self._writing:
            await asyncio.wait(self._writing, timeout=PATIENCE)
        has_turn = False
        if not self._writing:  # else it hangs, and has the turn
            with suppress(TimeoutError):
                has_turn = await asyncio.wait_for(self._turn.acquire(), PATIENCE)
        self._leaving_waits = self._leave_begins = False
        try:
            if await self._may_leave():
                doc, refused = self.doc, self._app.document_text if self.unsaved else None
                doc.keeper.stop()
                with guarded():
                    at_most(PATIENCE, guarded()(partial(doc.close, refused)))
                self._app.exit()
        finally:
            if has_turn:
                self._turn.release()

    async def _may_leave(self) -> bool:
        given_up: tuple[_Document, str] | None = None
        while True:
            if self.unsaved and (self.doc, self._app.document_text) != given_up:
                doc, question = self.doc, "Save changes?"
                doc.asked_in_write, doc.promised = doc.writing, False
                if doc.writing:
                    doc.promised = not doc.broke_promise and await self._copy(doc)
                    if doc is not self.doc or not doc.writing:
                        continue
                    copy = "No keeps a copy if it fails" if doc.promised else "no copy can be kept"
                    question += f" (Still writing; {copy})"
                now = doc, self._app.document_text
                answer = await self.ask(ChoiceScreen(question, YES_NO_CANCEL))
                if answer == "y":
                    self._leaving_waits = True
                    if not await self._save():
                        return False
                    self._leaving_waits = False
                elif answer == "n":
                    given_up = now
                else:
                    return False
            if self._app.music_plays():
                answer = await self.ask(ChoiceScreen("Stop the music?", YES_NO_CANCEL))
                if answer == "y":
                    self._leaving_waits = True
                    if not await self._app.stop_the_music(PATIENCE):
                        return False
                    self._leaving_waits = False
                elif answer != "n":
                    return False
            # While it waited for the disk or the Tracker, something may have been typed.
            if not self.unsaved:
                return True
            if (self.doc, self._app.document_text) == given_up:
                if not await self._keeps_promise(self.doc):
                    return False
                if not self.unsaved or (self.doc, self._app.document_text) == given_up:
                    return True

    async def _keeps_promise(self, doc: _Document) -> bool:
        """The user has said No. Whether the copy is there, if one was promised and is still needed."""

        def is_needed() -> bool:
            return doc.promised and (doc.recovery.runs or doc.recovery.has_failed)

        text = self._app.document_text
        if not is_needed() or await self._copy(doc) or not is_needed() or self._app.document_text != text:
            return True
        doc.broke_promise = True
        self._app.show("The copy can't be kept after all, so the editor is still open", error=True)
        return False

    async def _copy(self, doc: _Document) -> bool:
        """Put the text into the recovery file, with a time limit. Whether it is there, as it is now."""
        with suppress(TimeoutError, OSError):
            async with asyncio.timeout(COPY_PATIENCE):
                while True:
                    text, order = self._app.document_text, doc.recovery.next_order()
                    try:
                        await in_thread(doc.recovery.ensure, doc.path, text, order, doc.replaces())
                    except Outdated:
                        continue
                    if self._app.document_text == text:
                        return True
        return False

    def keep_text(self) -> None:
        """The editor ends without having asked: write the last change to the recovery file."""
        if not self.doc.closed:
            self.doc.keeper.close()
            self.doc.release()


def _short(name: str, width: int = 30) -> str:
    """So that a question fits on the line."""
    return name if cell_len(name) <= width else set_cell_size(name, width - 1) + "…"
