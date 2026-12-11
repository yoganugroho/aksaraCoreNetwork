"""
Keep credentials out of httpx's request log (tasks/indexing plan: "logs
redact them"). Crossref's submission log and DOAJ's API take credentials in
the query string (`pwd`, `api_key`), and httpx logs every request URL at
INFO, which the Celery worker prints. Installed once by the indexing clients.
"""

from __future__ import annotations

import logging
import re

_SECRET = re.compile(r"((?:api_key|pwd|login_passwd)=)[^&\s\"']+", re.IGNORECASE)


def redact(text: str) -> str:
    return _SECRET.sub(r"\1[redacted]", text)


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.msg = redact(record.getMessage())
            record.args = None
        else:
            record.msg = redact(str(record.msg))
        return True


_FILTER = _Redact()


def install() -> None:
    logger = logging.getLogger("httpx")
    if _FILTER not in logger.filters:
        logger.addFilter(_FILTER)
