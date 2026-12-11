"""
Field validators for journal settings (SPEC-journal-setup R1, R2, R4). Pure:
each returns the value to store or raises ValueError with a message for the
problem response, which the settings service (J3) attaches to the field.
"""

import re
from urllib.parse import urlsplit

from app.core.config import settings
from app.journal_setup.catalog import ASSISTANTS, LANGUAGES, LICENSES
from app.services.ai_provider_service import SUPPORTED_PROVIDERS

_ISSN = re.compile(r"([0-9]{4})-([0-9]{3})([0-9X])")
_SHORT_NAME = re.compile(r"[a-z0-9-]{2,20}")

_LANGUAGE_TAGS = frozenset(lang.tag for lang in LANGUAGES)
_LICENSE_IDS = frozenset(lic.id for lic in LICENSES)
_ASSISTANT_IDS = frozenset(a.id for a in ASSISTANTS)


def check_issn(value: str) -> str:
    """`NNNN-NNNC` with a valid check digit; a lowercase x is stored as X."""
    issn = value.strip().upper()
    match = _ISSN.fullmatch(issn)
    if not match:
        raise ValueError(
            "An ISSN looks like 2049-3630: four digits, a hyphen, four more"
        )
    digits = match.group(1) + match.group(2)
    total = sum(int(d) * w for d, w in zip(digits, range(8, 1, -1), strict=True))
    check = (11 - total % 11) % 11
    if match.group(3) != ("X" if check == 10 else str(check)):
        raise ValueError("This ISSN's check digit is wrong")
    return issn


def check_short_name(value: str) -> str:
    if not _SHORT_NAME.fullmatch(value):
        raise ValueError("Use 2–20 characters: lowercase letters, digits and hyphens")
    return value


_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def check_custom_domain(value: str) -> str:
    """A bare hostname with at least one dot: no scheme, port, path or IP."""
    host = value.strip().lower().rstrip(".")
    if not host:
        raise ValueError("Enter a domain, or clear the field")
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or not all(_LABEL.fullmatch(label) for label in labels)
        or labels[-1].isdigit()
    ):
        raise ValueError(
            "Use a domain name like journal.university.edu, without https:// or a path"
        )
    # *.localhost resolves to this machine: fine for trying it locally only.
    if host.endswith(".localhost") and not settings.debug:
        raise ValueError("Use a public domain name")
    if host in platform_hosts():
        raise ValueError("That is the platform's own address")
    return host


def platform_hosts() -> frozenset[str]:
    """Hosts the platform itself answers on; no journal may claim them."""
    hosts = {urlsplit(settings.public_web_url).hostname}
    for origin in settings.cors_origins:
        hosts.add(urlsplit(origin).hostname)
    return frozenset(h for h in hosts if h)


def check_language(tag: str) -> str:
    if tag not in _LANGUAGE_TAGS:
        raise ValueError(f"Unknown language: {tag}")
    return tag


def check_license(license_id: str) -> str:
    if license_id not in _LICENSE_IDS:
        raise ValueError(f"Unknown license: {license_id}")
    return license_id


def check_assistants(ids: list[str]) -> list[str]:
    """Known assistant ids, duplicates dropped, order kept."""
    unknown = [i for i in ids if i not in _ASSISTANT_IDS]
    if unknown:
        raise ValueError(f"Unknown assistant: {', '.join(unknown)}")
    return list(dict.fromkeys(ids))


def check_providers(ids: list[str]) -> list[str]:
    """The instance's supported providers (owned by ai-gateway from M1-6)."""
    unknown = [i for i in ids if i not in SUPPORTED_PROVIDERS]
    if unknown:
        raise ValueError(f"Unknown provider: {', '.join(unknown)}")
    return list(dict.fromkeys(ids))
