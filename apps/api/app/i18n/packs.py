"""
Checking a language pack before it is installed (tasks/web-i18n L3).

A pack is one JSON file:

    {"format": 1, "locale": "id", "name": "Bahasa Indonesia",
     "version": "1.0.0", "for_app": "0.x", "messages": {...}}

`messages` has the shape of the web app's English messages (`en.json`, kept
next to this file by `make sync-messages`; a test checks it matches). Each
message must be valid ICU and use the same arguments and rich-text tags as
the English one, or the pack is refused with every such problem listed.
Keys English doesn't have, and values that aren't text, are dropped and
reported. What's left is stored; the web app shows English for any key the
pack lacks.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from app.i18n.icu import IcuError, shape

EN_PATH = Path(__file__).with_name("en.json")
FORMAT = 1
# language, then an optional script and region ("pt-BR", "zh-Hans", "sr-Latn-RS")
_TAG = re.compile(r"^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|\d{3}))?$")


class PackError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class CheckedPack:
    locale: str
    name: str
    version: str
    messages: dict[str, Any]
    translated: int
    total: int
    dropped: list[str] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        return self.translated / self.total if self.total else 0.0


def flatten(messages: Any, prefix: str = "") -> dict[str, Any]:
    """Dotted keys to their values; a non-object at the top is one key."""
    if not isinstance(messages, dict):
        return {prefix.rstrip("."): messages} if prefix else {}
    out: dict[str, Any] = {}
    for key, value in messages.items():
        if isinstance(value, dict):
            out.update(flatten(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def _nest(flat: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in flat.items():
        node = out
        *parents, last = key.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[last] = value
    return out


@cache
def english() -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    """Each English key with the arguments and tags its message uses."""
    flat = flatten(json.loads(EN_PATH.read_text(encoding="utf-8")))
    return {k: tuple(map(frozenset, shape(v))) for k, v in flat.items()}


def check(pack: Any) -> CheckedPack:
    """The pack's messages, ready to store; PackError with every problem."""
    if not isinstance(pack, dict):
        raise PackError(["A pack is a JSON object."])
    problems: list[str] = []
    if pack.get("format") != FORMAT:
        problems.append(f"This app reads pack format {FORMAT}.")
    locale = pack.get("locale")
    if not isinstance(locale, str) or not _TAG.match(locale):
        problems.append("locale must be a language tag such as 'id' or 'pt-BR'.")
    elif locale == "en":
        problems.append("English comes with the app and isn't installed as a pack.")
    name, version = pack.get("name"), pack.get("version")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        problems.append("name is the language's name, 1 to 100 characters.")
    if not isinstance(version, str) or not 1 <= len(version.strip()) <= 20:
        problems.append("version is 1 to 20 characters.")
    messages = pack.get("messages")
    if not isinstance(messages, dict):
        problems.append("messages must be an object, shaped like the English messages.")
        raise PackError(problems)

    en = english()
    kept: dict[str, str] = {}
    dropped: list[str] = []
    for key, value in flatten(messages).items():
        if key not in en or not isinstance(value, str) or not value.strip():
            dropped.append(key)
            continue
        try:
            args, tags = shape(value)
        except IcuError as exc:
            problems.append(f"{key}: {exc}.")
            continue
        want_args, want_tags = en[key]
        if args != want_args or tags != want_tags:
            problems.append(
                f"{key}: uses {_names(args, tags)}; the English message uses "
                f"{_names(want_args, want_tags)}."
            )
            continue
        kept[key] = value
    if problems:
        raise PackError(problems)
    return CheckedPack(
        locale=locale,
        name=name.strip(),
        version=version.strip(),
        messages=_nest(kept),
        translated=len(kept),
        total=len(en),
        dropped=sorted(dropped),
    )


def _names(args, tags) -> str:
    parts = [f"{{{a}}}" for a in sorted(args)] + [f"<{t}>" for t in sorted(tags)]
    return ", ".join(parts) or "no variables"
