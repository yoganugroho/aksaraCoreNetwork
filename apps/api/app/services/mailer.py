"""
Build and send one email over SMTP (notifications R1/R4).

Pure: takes a rendered message and SMTP settings and knows nothing about the
DB, templates or Celery. The worker task (B6) decides what to do with a
TemporaryMailError (retry) or a PermanentMailError (mark FAILED).
"""

import re
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.core.config import Settings

SMTP_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    security: Literal["starttls", "ssl", "none"]
    mail_from: str
    mail_from_name: str

    @classmethod
    def from_settings(cls, s: "Settings") -> "SmtpConfig":
        return cls(
            host=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password,
            security=s.smtp_security,
            mail_from=s.mail_from,
            mail_from_name=s.mail_from_name,
        )


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    text: str
    html: str


class MailError(Exception):
    """A send failed. The message never contains the SMTP password."""

    permanent = False


class TemporaryMailError(MailError):
    """Connection problem or 4xx reply: worth retrying."""


class PermanentMailError(MailError):
    """5xx reply or a server that can't do what the config asks: don't retry."""

    permanent = True


def _one_line(value: str) -> str:
    # No CR/LF in headers: stops header injection (R7).
    return re.sub(r"[\r\n]+", " ", value).strip()


def build_message(email: OutgoingEmail, cfg: SmtpConfig) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.mail_from_name, cfg.mail_from))
    msg["To"] = _one_line(email.to)
    msg["Subject"] = _one_line(email.subject)
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain=cfg.mail_from.rpartition("@")[2] or None)
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(email.text)
    msg.add_alternative(email.html, subtype="html")
    return msg


def send_email(email: OutgoingEmail, cfg: SmtpConfig) -> str:
    """Send one message and return its Message-ID.

    Raises TemporaryMailError or PermanentMailError.
    """
    msg = build_message(email, cfg)
    context = ssl.create_default_context()
    # EHLO name. Left unset, smtplib calls socket.getfqdn(), which can block
    # for seconds on a reverse DNS lookup.
    local_hostname = cfg.mail_from.rpartition("@")[2] or "localhost"
    try:
        if cfg.security == "ssl":
            conn: smtplib.SMTP = smtplib.SMTP_SSL(
                cfg.host,
                cfg.port,
                timeout=SMTP_TIMEOUT_SECONDS,
                context=context,
                local_hostname=local_hostname,
            )
        else:
            conn = smtplib.SMTP(
                cfg.host,
                cfg.port,
                timeout=SMTP_TIMEOUT_SECONDS,
                local_hostname=local_hostname,
            )
        with conn:
            if cfg.security == "starttls":
                conn.ehlo()
                conn.starttls(context=context)
                conn.ehlo()
            if cfg.username:
                conn.login(cfg.username, cfg.password)
            conn.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        # `from None`: the original exception may quote the server's reply,
        # which we don't control; only the redacted text goes on.
        raise _classify(exc, cfg.password) from None
    return str(msg["Message-ID"])


def _text(reply: bytes | str) -> str:
    return reply.decode(errors="replace") if isinstance(reply, bytes) else reply


def _classify(exc: BaseException, password: str) -> MailError:
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        replies = list(exc.recipients.values())
        permanent = bool(replies) and all(code >= 500 for code, _ in replies)
        detail = "; ".join(f"{code} {_text(reply)}" for code, reply in replies)
    elif isinstance(exc, smtplib.SMTPResponseException):
        permanent = exc.smtp_code >= 500
        detail = f"{exc.smtp_code} {_text(exc.smtp_error)}"
    elif isinstance(exc, smtplib.SMTPNotSupportedError):
        permanent = True
        detail = str(exc)
    else:
        # Disconnects, refused connections, timeouts, TLS errors
        permanent = False
        detail = str(exc)
    text = f"{type(exc).__name__}: {detail}"
    if password:
        text = text.replace(password, "***")
    return (PermanentMailError if permanent else TemporaryMailError)(text)
