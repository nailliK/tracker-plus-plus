# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding text in a document."""

from __future__ import annotations

import re


def find(text: str, what: str, start: int) -> tuple[int, int, bool] | None:
    """The first match at or behind `start`, else the first of all: where it begins and ends, and whether
    the search went around. Ignores case."""
    if not what:
        return None
    pattern = re.compile(re.escape(what), re.IGNORECASE)
    if match := pattern.search(text, start):
        return *match.span(), False
    if match := pattern.search(text):
        return *match.span(), True
    return None
