# SPDX-License-Identifier: GPL-3.0-or-later
"""What a key is bound to in a widget, run in the widget's turn.

Textual runs a widget's bindings only after the widget has handed the key back to the app, so the characters
behind such a key, such as Backspace or an arrow, would overtake it. Our widgets run their own bindings with this.
It uses `_bindings` of Textual's widgets; tests/test_key_order.py checks it.
"""

from textual import events
from textual.widget import Widget



async def run_bindings(widget: Widget, event: events.Key) -> bool:
    """Run what this key is bound to in the widget, within the key press. Whether there is something."""
    for binding in widget._bindings.key_to_bindings.get(event.key, []):
        if not await widget.app.run_action(binding.action, widget):
            continue  # it has nothing to do, as ^C without a selection
        event.stop()
        return True
    return False
