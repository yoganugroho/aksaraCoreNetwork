"""
Every event type reads as words somewhere: in a manuscript's History
(timeline.events) or on the journal's Activity page (activity.events), so
nobody sees an internal code such as `pool_connector.job.posted`. The
messages are the API's copy of the web app's English (make sync-messages).
"""

import json
from pathlib import Path

from app.events.modules import load_modules
from app.events.registry import _REGISTRY

MESSAGES = Path(__file__).parents[1] / "app" / "i18n" / "en.json"


def test_every_event_type_has_a_label():
    load_modules()
    messages = json.loads(MESSAGES.read_text())
    labelled = set(messages["timeline"]["events"]) | set(messages["activity"]["events"])
    missing = sorted(t for t in _REGISTRY if t.replace(".", "_") not in labelled)
    assert missing == [], f"Add a label in messages/en.json for: {missing}"
