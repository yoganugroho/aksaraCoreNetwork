"""
The "Test" button for a provider key (SPEC-ai-gateway R1). The one call to a
provider that doesn't go through run(): it sends no manuscript content and
writes no ledger row. It lives here so no provider address is named outside
the gateway package.
"""

from __future__ import annotations

import asyncio

from app.core.url_safety import UnsafeURLError, check_base_url


async def check_connection(provider: str, api_key: str, base_url: str | None) -> dict:
    """
    Make a minimal test call to verify the API key works.

    Upstream response bodies are never returned: base_url is user-controlled,
    so echoing them would turn this endpoint into an SSRF read primitive.
    """
    import httpx

    if provider == "openai":
        url, headers = (
            "https://api.openai.com/v1/models",
            {"Authorization": f"Bearer {api_key}"},
        )
    elif provider == "openrouter":
        url, headers = (
            "https://openrouter.ai/api/v1/models",
            {"Authorization": f"Bearer {api_key}"},
        )
    elif provider == "anthropic":
        url = "https://api.anthropic.com/v1/models"
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    elif provider == "google":
        # Use Google's OpenAI-compatible endpoint — no extra SDK required
        url = "https://generativelanguage.googleapis.com/v1beta/openai/models"
        headers = {"Authorization": f"Bearer {api_key}"}
    elif provider == "ollama":
        try:
            ollama_url = await asyncio.to_thread(check_base_url, provider, base_url)
        except UnsafeURLError as exc:
            return {"status": "error", "provider": provider, "detail": str(exc)}
        url, headers = f"{ollama_url or 'http://localhost:11434'}/api/tags", {}
    else:
        return {
            "status": "unknown",
            "provider": provider,
            "detail": "Test not implemented for this provider",
        }

    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            resp = await client.get(url, headers=headers, timeout=10.0)
    except httpx.HTTPError:
        return {
            "status": "error",
            "provider": provider,
            "detail": "Provider not reachable",
        }
    if resp.status_code == 200:
        return {"status": "ok", "provider": provider}
    return {
        "status": "error",
        "provider": provider,
        "detail": f"Provider returned HTTP {resp.status_code}",
    }
