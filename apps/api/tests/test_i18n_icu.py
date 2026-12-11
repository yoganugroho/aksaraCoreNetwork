"""
The ICU message checker for language packs (tasks/web-i18n L3): syntax, and
the arguments and rich-text tags a message uses, so a pack's message can be
compared with the English one. Pure.
"""

import pytest

from app.i18n.icu import IcuError, shape


@pytest.mark.parametrize(
    ("message", "args", "tags"),
    [
        ("Sign in", set(), set()),
        ("Version {version}", {"version"}, set()),
        ("Theme: {theme}. Switch to {next}", {"theme", "next"}, set()),
        ("{count, plural, one {# article} other {# articles}}", {"count"}, set()),
        (
            "{count, plural, =0 {None} one {One} other {# of {total}}}",
            {"count", "total"},
            set(),
        ),
        ("{count, plural, offset:1 one {x} other {y}}", {"count"}, set()),
        (
            "{issn} ({kind, select, print {print} other {online}})",
            {"issn", "kind"},
            set(),
        ),
        ("{n, selectordinal, one {#st} two {#nd} few {#rd} other {#th}}", {"n"}, set()),
        (
            "Paid {amount, number, ::currency/EUR} on {d, date, short}",
            {"amount", "d"},
            set(),
        ),
        ("No account yet? <link>Create one</link>", set(), {"link"}),
        ("We sent it to <strong>{email}</strong>.", {"email"}, {"strong"}),
        ("A line<br/>break", set(), {"br"}),
        ("It''s {name}''s", {"name"}, set()),
        ("Braces: '{literal}' and '<b>'", set(), set()),
        ("a < b and 3 > 2", set(), set()),
    ],
)
def test_shapes(message, args, tags):
    assert shape(message) == (args, tags)


@pytest.mark.parametrize(
    ("message", "why"),
    [
        ("Hello {name", "isn't closed"),
        ("Hello name}", "unexpected }"),
        ("{}", "argument name"),
        ("{count, plural, one {x}}", "other"),
        ("{kind, select, a {x} b {y}}", "other"),
        ("{count, plural, one x other {y}}", "{"),
        ("{x, bogus}", "bogus"),
        ("<b>bold</i>", "</b>"),
        ("<b>bold", "isn't closed"),
        ("'{unterminated", "quote"),
    ],
)
def test_errors(message, why):
    with pytest.raises(IcuError, match=why):
        shape(message)
