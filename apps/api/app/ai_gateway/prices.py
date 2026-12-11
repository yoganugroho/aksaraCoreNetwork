"""
Prices per million tokens in USD (SPEC-ai-gateway R4), kept as data.

Each entry says when it was checked. A model that isn't listed costs
"unknown" (None), never a guess; local providers cost 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

LOCAL_PROVIDERS = frozenset({"ollama", "fake-local"})


@dataclass(frozen=True)
class Price:
    input: Decimal  # USD per million input tokens
    output: Decimal  # USD per million output tokens
    checked: str  # when the entry was last checked against the provider's page


# Not re-verified when this table was written: check each provider's price
# page and update the date before relying on the figures.
_UNVERIFIED = "2024-12, from memory; verify"

_NOV_2026 = "2026-11-18, provider docs"

PRICES: dict[tuple[str, str], Price] = {
    ("openai", "gpt-6.2-astra"): Price(Decimal("8.00"), Decimal("40.00"), _NOV_2026),
    ("openai", "gpt-6.2-sol"): Price(Decimal("2.00"), Decimal("10.00"), _NOV_2026),
    ("openai", "gpt-6.1-terra"): Price(Decimal("1.00"), Decimal("5.00"), _NOV_2026),
    ("openai", "gpt-6-luna"): Price(Decimal("0.10"), Decimal("0.50"), _NOV_2026),
    ("anthropic", "claude-fable-5-2"): Price(
        Decimal("8.00"), Decimal("40.00"), _NOV_2026
    ),
    ("anthropic", "claude-opus-5-5"): Price(
        Decimal("4.00"), Decimal("20.00"), _NOV_2026
    ),
    ("anthropic", "claude-sonnet-5-5"): Price(
        Decimal("2.00"), Decimal("10.00"), _NOV_2026
    ),
    # Rises to $4 / $20 on 2026-12-01 per Google's pricing page.
    ("google", "gemini-4-carbon"): Price(Decimal("2.00"), Decimal("10.00"), _NOV_2026),
    ("google", "gemini-4-hydrogen"): Price(Decimal("1.50"), Decimal("7.50"), _NOV_2026),
    # Rises to $1.50 / $7.50 on 2027-01-01 per Google's pricing page.
    ("google", "gemini-3.8-flash"): Price(Decimal("0.75"), Decimal("3.75"), _NOV_2026),
    ("google", "gemini-3.5-flash-lite"): Price(
        Decimal("0.30"), Decimal("2.50"), _NOV_2026
    ),
    ("openai", "gpt-4o"): Price(Decimal("2.50"), Decimal("10.00"), _UNVERIFIED),
    ("openai", "gpt-4o-mini"): Price(Decimal("0.15"), Decimal("0.60"), _UNVERIFIED),
    ("openai", "o1"): Price(Decimal("15.00"), Decimal("60.00"), "2024-12, OpenAI docs"),
    ("openai", "o3-mini"): Price(
        Decimal("1.10"), Decimal("4.40"), "2025-01, OpenAI docs"
    ),
    ("openai", "text-embedding-3-small"): Price(
        Decimal("0.02"), Decimal("0"), _UNVERIFIED
    ),
    ("anthropic", "claude-3-7-sonnet-20250219"): Price(
        Decimal("3.00"), Decimal("15.00"), "2025-02, Anthropic docs"
    ),
    ("anthropic", "claude-3-5-sonnet-20241022"): Price(
        Decimal("3.00"), Decimal("15.00"), _UNVERIFIED
    ),
    ("anthropic", "claude-3-5-haiku-20241022"): Price(
        Decimal("0.80"), Decimal("4.00"), "2024-10, Anthropic docs"
    ),
    ("anthropic", "claude-3-opus-20240229"): Price(
        Decimal("15.00"), Decimal("75.00"), "2024-03, Anthropic docs"
    ),
    ("google", "gemini-2.0-flash"): Price(
        Decimal("0.10"), Decimal("0.40"), _UNVERIFIED
    ),
    ("google", "gemini-2.5-flash"): Price(
        Decimal("0.15"), Decimal("0.60"), "2025-02, Google docs"
    ),
}

_MILLION = Decimal(1_000_000)
_SIX_PLACES = Decimal("0.000001")


def cost(
    provider: str, model: str, tokens_in: int | None, tokens_out: int | None
) -> Decimal | None:
    if provider in LOCAL_PROVIDERS:
        return Decimal("0")
    price = PRICES.get((provider, model))
    if price is None or tokens_in is None or tokens_out is None:
        return None
    total = (price.input * tokens_in + price.output * tokens_out) / _MILLION
    return total.quantize(_SIX_PLACES)
