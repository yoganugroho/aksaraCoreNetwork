"""
The Indonesian pack kept in the repository (language-packs/id.json) still
installs: every message is valid ICU with the English one's arguments and
tags, and no key is left over from English that has since gone. Keys added
to English later only show in English until the pack catches up, so full
coverage isn't required here.
"""

import json
from pathlib import Path

from app.i18n import packs

BUNDLED = Path(packs.__file__).parent / "bundled" / "id.json"
PACK = Path(__file__).resolve().parents[3] / "language-packs" / "id.json"


def test_the_indonesian_pack_installs():
    assert PACK.exists(), "run from the repository: language-packs/id.json"
    checked = packs.check(json.loads(PACK.read_text(encoding="utf-8")))
    assert checked.locale == "id"
    assert checked.dropped == [], (
        "keys English no longer has; remove them from language-packs/id.json"
    )
    print(f"id coverage: {checked.translated}/{checked.total}")


def test_the_api_ships_the_same_pack():
    assert BUNDLED.read_bytes() == PACK.read_bytes(), "run `make sync-messages`"
