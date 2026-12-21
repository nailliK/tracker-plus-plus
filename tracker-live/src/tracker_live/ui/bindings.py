# SPDX-License-Identifier: GPL-3.0-or-later
"""What a key is bound to in a widget, run at once. keys.py says why.

This uses `_bindings` of Textual's widgets; tests/test_key_order.py checks it.
"""

from textual import events
from textual.widget import Widget

from tracker_live.faults import guarded


async def run_bindings(widget: Widget, event: events.Key) -> bool:
    """Run what this key is bound to in the widget, within the key press. Whether there is something."""
    for binding in widget._bindings.key_to_bindings.get(event.key, []):
        with guarded(asked=True):
            if not await widget.app.run_action(binding.action, widget):
                continue  # it has nothing to do, as ^C without a selection
        event.stop()
        return True
    return False
