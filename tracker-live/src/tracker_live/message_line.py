# SPDX-License-Identifier: GPL-3.0-or-later
"""What the message line shows, and that a fault's message is there long enough to be read. No screen."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from tracker_live.notices import READING_TIME


def _no() -> bool:
    return False


@dataclass(frozen=True)
class Line:
    text: str
    error: bool = False
    marked: Callable[[], bool] = _no  # whether the error that it tells of is still marked in the text


class MessageLine:
    """A fault's message stays for `READING_TIME`; only an error or the answer to a key can replace it sooner.

    Then it comes back after that time, and what replaced it after that. What was held back is dropped but
    for the newest, which is shown when the fault was read. `draw` puts a line on the screen, `later` calls
    back after some seconds, `asking` says whether the line asks a question, which a fault doesn't cover, and
    `was_read` is called when a fault was read.
    """

    def __init__(
        self,
        draw: Callable[[Line], None],
        later: Callable[[float, Callable[[], None]], object],
        asking: Callable[[], bool],
        was_read: Callable[[], None],
    ) -> None:
        self._draw = draw
        self._later = later
        self._asking = asking
        self._was_read = was_read
        self._now = Line("")
        self._next: Line | None = None  # for when the fault was read
        self._fault = ""  # not read yet
        self._fault_line: Line | None = None  # the last one on the line
        self._wait_number = 0
        self.reading = False  # the fault is on the line

    def show(self, line: Line, answer: bool = False) -> None:
        if self.reading:
            if not (line.error or answer):
                self._next = line
                return
            self.reading = False
            self._next = None
            self._wait()
        self._now = line
        self._draw(line)

    def take_back(self, text: str) -> None:
        """This is no longer true: off the line with it, if it is there or waits."""
        if self._next and self._next.text == text:
            self._next = None
        if self._now.text == text:
            self._now = Line("")
            self._draw(self._now)

    def fault(self, text: str) -> None:
        if text == self._fault:
            return  # it is there, or will be again
        self._fault = text
        if self._asking():
            self._wait()
        else:
            # An error comes back when the fault was read, but not a fault that was read before.
            error = self._now if self._now.error and self._now is not self._fault_line else None
            self._show_fault(then=self._next if self.reading else error)

    def _show_fault(self, then: Line | None) -> None:
        self._next = then
        self.reading = True
        self._wait()  # before drawing, which can fail
        self._now = self._fault_line = Line(self._fault, error=True)
        self._draw(self._now)

    def _wait(self) -> None:
        self._wait_number += 1
        self._later(READING_TIME, partial(self._time_is_up, self._wait_number))

    def _time_is_up(self, number: int) -> None:
        if number != self._wait_number:
            return
        if self.reading:
            self.reading = False
            self._fault = ""
            line, self._next = self._next, None
            if line:
                self.show(line)
            self._was_read()
        elif self._asking():
            self._wait()
        else:
            self._show_fault(then=self._now if self._now.text else None)
