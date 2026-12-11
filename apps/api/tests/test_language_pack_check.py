"""
Checking a language pack before it is installed (tasks/web-i18n L3): the
file's format, its locale, and each message against the English one (valid
ICU, the same arguments and tags). Pure.
"""

import json
from pathlib import Path

import pytest

from app.i18n import packs
from app.i18n.icu import shape

WEB_EN = Path(__file__).resolve().parents[2] / "web" / "messages" / "en.json"


def _pack(**over):
    return {
        "format": 1,
        "locale": "id",
        "name": "Bahasa Indonesia",
        "version": "1.0.0",
        "messages": {
            "auth": {"login": {"title": "Masuk"}},
            "nav": {"version": "Versi {version}"},
        },
        **over,
    }


def test_the_english_copy_matches_the_web_app():
    assert (
        WEB_EN.exists()
    ), "run from the repository: apps/web/messages/en.json is the source"
    assert json.loads(packs.EN_PATH.read_text()) == json.loads(
        WEB_EN.read_text()
    ), "apps/api/app/i18n/en.json is out of date: run `make sync-messages`"


def test_every_english_message_is_valid_icu():
    for key, message in packs.flatten(json.loads(packs.EN_PATH.read_text())).items():
        shape(message)  # raises with the key's message if not
        assert key


def test_a_good_pack():
    checked = packs.check(_pack())
    assert (checked.locale, checked.name, checked.version) == (
        "id",
        "Bahasa Indonesia",
        "1.0.0",
    )
    assert checked.messages == {
        "auth": {"login": {"title": "Masuk"}},
        "nav": {"version": "Versi {version}"},
    }
    assert checked.translated == 2
    assert checked.total == len(packs.flatten(json.loads(packs.EN_PATH.read_text())))
    assert 0 < checked.coverage < 1
    assert checked.dropped == []


def test_unknown_keys_and_wrong_shapes_are_dropped():
    pack = _pack(
        messages={
            "auth": {"login": {"title": "Masuk", "gone": "Hilang"}},
            "nav": "not an object",
            "nope": {"x": "y"},
            "site": {"nav": {"about": 3, "scope": "  "}},
        }
    )
    checked = packs.check(pack)
    assert checked.messages == {"auth": {"login": {"title": "Masuk"}}}
    assert sorted(checked.dropped) == [
        "auth.login.gone",
        "nav",
        "nope.x",
        "site.nav.about",
        "site.nav.scope",
    ]


@pytest.mark.parametrize(
    ("over", "problem"),
    [
        ({"format": 2}, "format 1"),
        ({"locale": "en"}, "English"),
        ({"locale": "not a tag"}, "language tag"),
        ({"locale": None}, "language tag"),
        ({"name": ""}, "name"),
        ({"version": "x" * 30}, "version"),
        ({"messages": []}, "messages"),
        ({"messages": {"nav": {"version": "Versi {versi}"}}}, "nav.version"),
        ({"messages": {"nav": {"version": "Versi"}}}, "nav.version"),
        ({"messages": {"nav": {"version": "Versi {version"}}}, "nav.version"),
        (
            {
                "messages": {
                    "auth": {"login": {"noAccount": "Belum punya akun? Buat satu"}}
                }
            },
            "auth.login.noAccount",
        ),
    ],
)
def test_refusals(over, problem):
    with pytest.raises(packs.PackError) as exc:
        packs.check(_pack(**over))
    assert any(problem in p for p in exc.value.problems), exc.value.problems


def test_every_bad_message_is_listed_at_once():
    pack = _pack(messages={"nav": {"version": "{v}", "more": "+{n} lagi"}})
    with pytest.raises(packs.PackError) as exc:
        packs.check(pack)
    assert len(exc.value.problems) == 2


def test_region_tags_are_accepted():
    for tag in ("pt-BR", "zh-Hans", "sr-Latn-RS", "en-GB", "fil"):
        assert packs.check(_pack(locale=tag)).locale == tag
