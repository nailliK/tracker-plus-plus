# SPDX-License-Identifier: GPL-3.0-or-later
"""What a key is bound to in a widget, run in the widget's turn.

Textual runs a widget's bindings only after the widget has handed the key back to the app, so the characters
behind such a key, such as Backspace or an arrow, would overtake it. Our widgets run their own bindings with this.
It uses `_bindings` of Textual's widgets; tests/test_key_order.py checks it.
"""

from textual import events
from textual.widget import Widget


def hand_on(widget: Widget, event: events.Key) -> bool:
    """A key that came to a widget whose screen is not the one in front any more is for the one in front.

    So the keys after one that opens or closes a question go where they would go one at a time, as in nano.
    Whether it was handed on.
    """
    if widget.app.screen is widget.screen:
        return False
    event.stop()
    event.prevent_default()
    widget.app.post_message(events.Key(event.key, event.character))
    return True


async def run_bindings(widget: Widget, event: events.Key) -> bool:
    """Run what this key is bound to in the widget, within the key press. Whether there is something."""
    for binding in widget._bindings.key_to_bindings.get(event.key, []):
        if not await widget.app.run_action(binding.action, widget):
            continue  # it has nothing to do, as ^C without a selection
        event.stop()
        return True
    return False
