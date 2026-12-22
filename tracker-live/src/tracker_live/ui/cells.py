# SPDX-License-Identifier: GPL-3.0-or-later
"""Text in the cells of the terminal."""

from __future__ import annotations

from rich.cells import cell_len, set_cell_size


def cut(text: str, width: int) -> str:
    """At most `width` cells of the text, ending with … if that isn't all of it."""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, width - 1).rstrip() + "…" if width > 0 else ""
