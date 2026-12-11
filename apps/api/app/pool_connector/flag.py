"""`feature_reviewer_pool` (SPEC-pool-connector R1, criterion 1). The pool
router depends on `require_pool`, so every route on it, the webhook
included, is 404 while the flag is off."""

from fastapi import HTTPException, status

from app.core.config import settings


def require_pool() -> None:
    if not settings.feature_reviewer_pool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
