# SPDX-License-Identifier: GPL-3.0-or-later
"""The search in the editor: as you type, from the cursor on."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.widgets.text_area import Selection

from tracker_live.find import find
from tracker_live.ui.code_area import CodeArea
from tracker_live.ui.screens import FindScreen

if TYPE_CHECKING:
    from tracker_live.ui.app import TrackerLiveApp


class Finding:
    def __init__(self, app: TrackerLiveApp, area: CodeArea) -> None:
        self._app = app
        self._area = area
        self._last = ""  # offered next time
        self._from = 0  # where the search begins
        self._note = ""
        self._searched = False

    async def ask(self) -> None:
        self._from, self._note, self._searched = self._cursor(), "", False
        text = await self._app.filing.ask(FindScreen(self._last, self._search))
        self._last = text or self._last
        if self._searched:
            self._area.move_cursor(self._area.cursor_location)  # nothing stays selected

    def _cursor(self) -> int:
        return self._area.location_to_offset(self._area.cursor_location)

    def _search(self, what: str, again: bool) -> str:
        """Go to the match and select it, with the cursor at its beginning."""
        if again and what:
            self._from = self._cursor() + 1
        self._searched = True
        place = self._area.offset_to_location
        found = find(self._area.text, what, self._from)
        if found:
            start, end, wrapped = found
            self._area.selection = Selection(place(end), place(start))
            self._area.scroll_cursor_visible()
            if again:
                self._from = start
        else:
            wrapped = False
            if again and what:
                self._from -= 1
            self._area.move_cursor(place(self._from))
        missing = bool(what) and not found
        note = "Search wrapped" if wrapped else f"Not found: {what}" if missing else ""
        if note or self._note:  # also in the message line, which is there when the prompt has gone
            self._app.show(note)
        self._note = note
        return "Not found" if missing else note  # the text is in the prompt already
