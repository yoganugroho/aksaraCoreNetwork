"""
The eval harness (SPEC-ai-gateway R7): which provider to run against, the
ledger rows of a run (for tokens and cost), pass marks and the report.

Against the fake provider (the default, and what CI runs) every answer comes
from a recorded file. Against a real one, set:

    EVAL_PROVIDER   openai | anthropic | google | openrouter | azure_openai | ollama
    EVAL_API_KEY    the key (not needed for ollama)
    EVAL_MODEL      the model
    EVAL_BASE_URL   optional, as in a provider config

`make eval PROVIDER=<name>` sets EVAL_PROVIDER.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.ai_gateway import gateway
from app.ai_gateway.gateway import Key
from app.ai_gateway.providers.fake import FakeProvider
from app.models.ai_run import AIRunStatus, Audience, KeySource
from app.models.domain_event import ActorType


def eval_key() -> Key:
    provider = os.environ.get("EVAL_PROVIDER") or "fake"
    if provider == "fake":
        return Key("fake", "fake-model", "unused", None, KeySource.USER)
    model = os.environ.get("EVAL_MODEL")
    api_key = os.environ.get("EVAL_API_KEY", "")
    if not model or (not api_key and provider != "ollama"):
        pytest.fail(f"EVAL_PROVIDER={provider} needs EVAL_MODEL and EVAL_API_KEY")
    return Key(
        provider, model, api_key, os.environ.get("EVAL_BASE_URL"), KeySource.USER
    )


@contextmanager
def provider_for(key: Key, recorded: Path, case: str) -> Iterator[None]:
    """Answers from `recorded/<template_id>/<case>.txt` when the key is fake."""
    if key.provider != "fake":
        yield
        return
    with gateway.fake_provider(FakeProvider(recorded, case=case)):
        yield


def eval_context(assistant: str):
    """A gateway context for an eval run: personal mode, no manuscript."""
    return gateway.context(
        assistant=assistant,
        audience=Audience.OWNER,
        requester_type=ActorType.SYSTEM,
    )


@dataclass
class LedgerCapture:
    rows: list[dict[str, Any]] = field(default_factory=list)

    def record(self, **fields: Any) -> uuid.UUID:
        self.rows.append(fields)
        return uuid.uuid4()

    def mark(self) -> int:
        return len(self.rows)

    def usage(self, since: int = 0) -> dict[str, Any]:
        rows = self.rows[since:]
        ok = [r for r in rows if r["status"] == AIRunStatus.SUCCEEDED]
        costs = [r.get("cost_usd") for r in ok]
        return {
            "calls": len(rows),
            "failed": len(rows) - len(ok),
            "tokens_in": sum(r.get("tokens_in") or 0 for r in ok),
            "tokens_out": sum(r.get("tokens_out") or 0 for r in ok),
            "tokens_unknown": sum(1 for r in ok if r.get("tokens_in") is None),
            "cost_usd": sum((c for c in costs if c is not None), Decimal(0)),
            "cost_unknown": sum(1 for c in costs if c is None),
        }


def load_pass_marks(folder: Path) -> dict[str, float]:
    return json.loads((folder / "pass_marks.json").read_text())


def report(title: str, key: Key, rows: list[dict[str, Any]], totals: dict[str, Any],
           usage: dict[str, Any], marks: dict[str, float]) -> str:  # fmt: skip
    """A plain-text report: one line per case, then the totals against the marks."""
    lines = [f"== Eval: {title} on {key.provider}/{key.model}"]
    for row in rows:
        lines.append("  " + "  ".join(f"{k}={v}" for k, v in row.items()))
    for name, mark in marks.items():
        value = totals[name]
        verdict = "pass" if value >= mark else "FAIL"
        lines.append(f"  {name}: {value:.3f} (pass mark {mark}) {verdict}")
    tokens = f"{usage['tokens_in']} in / {usage['tokens_out']} out"
    if usage["tokens_unknown"]:
        tokens += f" ({usage['tokens_unknown']} calls without counts)"
    cost = f"${usage['cost_usd']:.6f}"
    if usage["cost_unknown"]:
        cost += f" (+{usage['cost_unknown']} calls of unknown cost)"
    lines.append(f"  calls: {usage['calls']} ({usage['failed']} failed)")
    lines.append(f"  tokens: {tokens}")
    lines.append(f"  cost: {cost}")
    return "\n".join(lines)
