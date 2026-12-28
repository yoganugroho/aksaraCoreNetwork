"""
Notification type registry and email templates (SPEC-notifications R3/R7,
task B4). No DB.
"""
from dataclasses import replace

import jinja2
import pytest

from app.notifications import types
from app.notifications.types import (
    REGISTRY,
    NotificationType,
    RenderedEmail,
    render,
)


def test_every_type_is_registered():
    assert set(REGISTRY) == set(NotificationType)


@pytest.mark.parametrize("ntype", list(NotificationType), ids=lambda t: t.value)
def test_every_type_renders_from_its_example_context(ntype):
    spec = REGISTRY[ntype]
    assert spec.link_keys <= spec.example_context.keys()

    out = render(ntype, spec.example_context)

    assert isinstance(out, RenderedEmail)
    assert out.subject and "\n" not in out.subject and out.subject == out.subject.strip()
    assert out.text.strip()
    assert out.html.strip().startswith("<!doctype html>")


def test_missing_context_value_fails_loudly():
    with pytest.raises(jinja2.UndefinedError):
        render(NotificationType.SYSTEM_TEST_EMAIL, {})


def test_html_escapes_context_values():
    ctx = {"name": "<script>alert(1)</script>"}
    out = render(NotificationType.SYSTEM_TEST_EMAIL, ctx)
    assert "<script>" not in out.html
    assert "&lt;script&gt;" in out.html
    # The text part is plain text, not HTML: no entities.
    assert "<script>alert(1)</script>" in out.text


def test_emails_carry_the_sender_name(monkeypatch):
    monkeypatch.setattr(types.settings, "mail_from_name", "Example Press")
    spec = REGISTRY[NotificationType.SYSTEM_TEST_EMAIL]
    out = render(NotificationType.SYSTEM_TEST_EMAIL, spec.example_context)
    for part in (out.subject, out.text, out.html):
        assert "Example Press" in part
        assert "Aksara Core Network" not in part


def test_footer_says_why_the_email_was_sent():
    spec = REGISTRY[NotificationType.SYSTEM_TEST_EMAIL]
    out = render(NotificationType.SYSTEM_TEST_EMAIL, spec.example_context)
    for body in (out.text, out.html):
        assert "You received this email because" in body


def test_link_values_redacted_for_the_stored_copy(monkeypatch):
    # system.test_email has no token links yet, so declare `name` as one.
    ntype = NotificationType.SYSTEM_TEST_EMAIL
    monkeypatch.setitem(REGISTRY, ntype, replace(REGISTRY[ntype], link_keys=frozenset({"name"})))
    secret = "https://aksara.example.org/invite/RAW-TOKEN-abc123"
    ctx = {"name": secret}

    sent = render(ntype, ctx)
    stored = render(ntype, ctx, redact_links=True)

    assert secret in sent.text and secret in sent.html
    for part in (stored.subject, stored.text, stored.html):
        assert "RAW-TOKEN" not in part
    assert "[link]" in stored.text
    assert ctx == {"name": secret}  # the caller's context is not modified


def test_templates_live_next_to_the_package():
    assert (types.TEMPLATE_DIR / "base.html").is_file()
    assert (types.TEMPLATE_DIR / "base.txt").is_file()
