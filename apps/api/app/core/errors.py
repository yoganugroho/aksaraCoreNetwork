"""The API's error format (RFC 7807), used by every module."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


def problem(
    code: int, slug: str, title: str, detail: str, errors: dict[str, str] | None = None
) -> HTTPException:
    """An error to raise. `errors` maps a field to what's wrong with it."""
    body: dict[str, Any] = {
        "type": f"https://aksara.science/errors/{slug}",
        "title": title,
        "status": code,
        "detail": detail,
    }
    if errors:
        body["errors"] = [{"field": f, "message": m} for f, m in errors.items()]
    return HTTPException(status_code=code, detail=body)
