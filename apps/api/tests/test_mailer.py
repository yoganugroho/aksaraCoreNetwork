"""
SMTP settings validation (notifications R1) and the pure mailer (B1).
No network: smtplib.SMTP and smtplib.SMTP_SSL are replaced with a fake.
"""
import logging
import smtplib

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services import mailer
from app.services.mailer import (
    OutgoingEmail,
    PermanentMailError,
    SmtpConfig,
    TemporaryMailError,
    build_message,
    send_email,
)

PASSWORD = "s3cret-smtp-pass"


def make_settings(**overrides) -> Settings:
    # _env_file=None: never read the developer's real .env in tests.
    return Settings(_env_file=None, **overrides)


def make_config(**overrides) -> SmtpConfig:
    values = {
        "host": "smtp.example.org",
        "port": 587,
        "username": "mailer",
        "password": PASSWORD,
        "security": "starttls",
        "mail_from": "noreply@example.org",
        "mail_from_name": "Aksara Core Network",
    }
    values.update(overrides)
    return SmtpConfig(**values)


def make_email(**overrides) -> OutgoingEmail:
    values = {
        "to": "author@example.org",
        "subject": "You are invited to review",
        "text": "Plain body",
        "html": "<p>HTML body</p>",
    }
    values.update(overrides)
    return OutgoingEmail(**values)


# ── Settings (R1) ─────────────────────────────────────────────────────────


def test_empty_smtp_host_disables_email_with_warning(caplog):
    with caplog.at_level(logging.WARNING):
        s = make_settings(smtp_host="")
    assert s.email_enabled is False
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "email is disabled" in warnings[0].getMessage().lower()


def test_smtp_host_without_mail_from_fails():
    with pytest.raises(ValidationError, match="MAIL_FROM"):
        make_settings(smtp_host="smtp.example.org", mail_from="")


def test_smtp_host_with_mail_from_enables_email():
    s = make_settings(smtp_host="smtp.example.org", mail_from="noreply@example.org")
    assert s.email_enabled is True


def test_security_none_refused_without_debug():
    with pytest.raises(ValidationError, match="SMTP_SECURITY=none"):
        make_settings(
            debug=False,
            smtp_host="smtp.example.org",
            mail_from="noreply@example.org",
            smtp_security="none",
        )


def test_security_none_allowed_with_debug():
    s = make_settings(
        debug=True,
        smtp_host="localhost",
        mail_from="noreply@localhost",
        smtp_security="none",
    )
    assert s.smtp_security == "none"


def test_security_none_allowed_for_allowlisted_host():
    s = make_settings(
        debug=False,
        smtp_host="mailpit",
        mail_from="noreply@localhost",
        smtp_security="none",
        smtp_insecure_allowlist=["mailpit"],
    )
    assert s.smtp_security == "none"


def test_unknown_security_value_refused():
    with pytest.raises(ValidationError):
        make_settings(
            smtp_host="smtp.example.org",
            mail_from="noreply@example.org",
            smtp_security="tls",
        )


def test_smtp_config_from_settings():
    s = make_settings(
        smtp_host="smtp.example.org",
        smtp_port=465,
        smtp_username="u",
        smtp_password="p",
        smtp_security="ssl",
        mail_from="noreply@example.org",
        mail_from_name="Journal X",
    )
    cfg = SmtpConfig.from_settings(s)
    assert cfg == SmtpConfig(
        host="smtp.example.org",
        port=465,
        username="u",
        password="p",
        security="ssl",
        mail_from="noreply@example.org",
        mail_from_name="Journal X",
    )


def test_smtp_config_repr_hides_password():
    assert PASSWORD not in repr(make_config())


# ── Message building ──────────────────────────────────────────────────────


def test_message_is_multipart_with_required_headers():
    msg = build_message(make_email(), make_config())
    assert msg["To"] == "author@example.org"
    assert msg["From"] == "Aksara Core Network <noreply@example.org>"
    assert msg["Subject"] == "You are invited to review"
    assert msg["Auto-Submitted"] == "auto-generated"
    assert msg["Message-ID"].startswith("<")
    assert msg["Message-ID"].endswith("@example.org>")
    assert msg.is_multipart()
    types = [part.get_content_type() for part in msg.iter_parts()]
    assert types == ["text/plain", "text/html"]
    assert msg.get_body(("plain",)).get_content().strip() == "Plain body"
    assert msg.get_body(("html",)).get_content().strip() == "<p>HTML body</p>"


def test_non_ascii_content_survives():
    email = make_email(subject="Undangan menelaah — revisão", text="Terima kasih, ação")
    msg = build_message(email, make_config())
    assert msg["Subject"] == "Undangan menelaah — revisão"
    assert "ação" in msg.get_body(("plain",)).get_content()


def test_crlf_stripped_from_subject_and_recipient():
    email = make_email(
        to="author@example.org\r\nBcc: victim@example.org",
        subject="Hello\r\nBcc: victim@example.org",
    )
    msg = build_message(email, make_config())
    assert "\r" not in msg["Subject"] and "\n" not in msg["Subject"]
    assert "\r" not in msg["To"] and "\n" not in msg["To"]
    assert msg["Bcc"] is None
    headers = msg.as_string().split("\n\n", 1)[0]
    assert not any(line.startswith("Bcc:") for line in headers.splitlines())


# ── Sending ───────────────────────────────────────────────────────────────


class FakeSMTP:
    """Records calls; `fail_on` maps a method name to the exception it raises."""

    instances: list["FakeSMTP"] = []
    fail_on: dict[str, BaseException] = {}

    def __init__(self, host, port, timeout=None, context=None, local_hostname=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.local_hostname = local_hostname
        self.calls: list[str] = []
        self.sent = None
        self.login_args = None
        FakeSMTP.instances.append(self)
        self._maybe_fail("connect")

    def _maybe_fail(self, name):
        if name in FakeSMTP.fail_on:
            raise FakeSMTP.fail_on[name]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("quit")
        return False

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self, context=None):
        self.calls.append("starttls")
        self.starttls_context = context
        self._maybe_fail("starttls")

    def login(self, user, password):
        self.calls.append("login")
        self.login_args = (user, password)
        self._maybe_fail("login")

    def send_message(self, msg):
        self.calls.append("send_message")
        self.sent = msg
        self._maybe_fail("send_message")


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.fail_on = {}
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTPSSL)
    return FakeSMTP


def test_send_starttls(fake_smtp):
    message_id = send_email(make_email(), make_config(security="starttls"))
    (conn,) = fake_smtp.instances
    assert type(conn) is FakeSMTP
    assert (conn.host, conn.port) == ("smtp.example.org", 587)
    assert conn.timeout
    assert conn.calls == ["ehlo", "starttls", "ehlo", "login", "send_message", "quit"]
    assert conn.starttls_context is not None
    assert conn.login_args == ("mailer", PASSWORD)
    assert conn.sent["Message-ID"] == message_id


def test_send_ssl(fake_smtp):
    send_email(make_email(), make_config(security="ssl", port=465))
    (conn,) = fake_smtp.instances
    assert type(conn) is FakeSMTPSSL
    assert conn.context is not None
    assert "starttls" not in conn.calls
    assert conn.calls == ["login", "send_message", "quit"]


def test_send_none_without_credentials_skips_login(fake_smtp):
    send_email(make_email(), make_config(security="none", username="", password=""))
    (conn,) = fake_smtp.instances
    assert type(conn) is FakeSMTP
    assert conn.calls == ["send_message", "quit"]


@pytest.mark.parametrize(
    "where, exc",
    [
        ("connect", ConnectionRefusedError("refused")),
        ("connect", TimeoutError("timed out")),
        ("send_message", smtplib.SMTPServerDisconnected("gone")),
        ("send_message", smtplib.SMTPDataError(451, b"try again later")),
        ("login", smtplib.SMTPAuthenticationError(454, b"temporary auth failure")),
    ],
)
def test_temporary_errors(fake_smtp, where, exc):
    fake_smtp.fail_on = {where: exc}
    with pytest.raises(TemporaryMailError):
        send_email(make_email(), make_config())


@pytest.mark.parametrize(
    "where, exc",
    [
        ("send_message", smtplib.SMTPDataError(554, b"rejected")),
        ("send_message", smtplib.SMTPSenderRefused(553, b"bad sender", "noreply@example.org")),
        (
            "send_message",
            smtplib.SMTPRecipientsRefused({"author@example.org": (550, b"no such user")}),
        ),
        ("login", smtplib.SMTPAuthenticationError(535, b"bad credentials")),
        ("starttls", smtplib.SMTPNotSupportedError("STARTTLS extension not supported")),
    ],
)
def test_permanent_errors(fake_smtp, where, exc):
    fake_smtp.fail_on = {where: exc}
    with pytest.raises(PermanentMailError):
        send_email(make_email(), make_config())


def test_recipients_refused_with_4xx_is_temporary(fake_smtp):
    fake_smtp.fail_on = {
        "send_message": smtplib.SMTPRecipientsRefused(
            {"author@example.org": (450, b"mailbox busy")}
        )
    }
    with pytest.raises(TemporaryMailError):
        send_email(make_email(), make_config())


def test_error_text_never_contains_password(fake_smtp):
    fake_smtp.fail_on = {
        "login": smtplib.SMTPAuthenticationError(535, f"bad password {PASSWORD}".encode())
    }
    with pytest.raises(PermanentMailError) as info:
        send_email(make_email(), make_config())
    err = info.value
    assert PASSWORD not in str(err)
    assert PASSWORD not in repr(err)
    assert err.__cause__ is None
    assert "535" in str(err)


@pytest.mark.parametrize("security", ["starttls", "ssl", "none"])
def test_ehlo_name_is_the_sender_domain(fake_smtp, security):
    """Without local_hostname, smtplib calls socket.getfqdn(), which can block
    for seconds on a reverse DNS lookup (10 s on a dev host)."""
    send_email(make_email(), make_config(security=security))
    (conn,) = fake_smtp.instances
    assert conn.local_hostname == "example.org"
