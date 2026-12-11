"""
Crossref's HTTPS POST deposit and submission log (task X11). Endpoints from
Crossref's docs (checked 2026-11-18):

- deposit: POST {base}/servlet/deposit, multipart: operation=doMDUpload,
  login_id, login_passwd, fname (the file)
- result: GET {base}/servlet/submissionDownload?usr&pwd&file_name&type=result,
  a <doi_batch_diagnostic> document

A deposit is only queued by the POST; whether the DOI registered is known
from the submission log, which may still say "not processed yet".

Network trouble (timeouts, connection errors, 5xx, 429) raises httpx errors
for the caller to retry. Anything else Crossref answers is a CrossrefRefusedError
with its text, not retried. Credentials are never logged or returned.
The log is parsed with defusedxml, like the OJS import: DTDs and entities
are refused, so a log that carries them reads as "not yet".
"""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx
from defusedxml import DefusedXmlException, ElementTree

from app.core.config import settings
from app.indexing import http_logs

TIMEOUT = httpx.Timeout(30.0)
http_logs.install()  # the result URL carries the password
# Tests swap in an httpx.MockTransport; None is the real network
TRANSPORT: httpx.AsyncBaseTransport | None = None


class CrossrefRefusedError(Exception):
    """Crossref answered and said no; `text` is its response, verbatim."""

    def __init__(self, text: str) -> None:
        super().__init__(text[:200])
        self.text = text


@dataclass
class SubmissionResult:
    done: bool  # False: Crossref hasn't processed it yet
    registered: bool = False
    messages: list[str] = field(default_factory=list)
    log: str = ""


def _check(response: httpx.Response) -> None:
    if response.status_code == 429 or response.status_code >= 500:
        response.raise_for_status()  # HTTPStatusError: retried
    if response.status_code >= 400:
        raise CrossrefRefusedError(f"HTTP {response.status_code}: {response.text}")


async def submit(xml: bytes, file_name: str, username: str, password: str) -> str:
    """Queue the deposit; returns Crossref's response text."""
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=TRANSPORT) as client:
        response = await client.post(
            f"{settings.crossref_base_url}/servlet/deposit",
            data={
                "operation": "doMDUpload",
                "login_id": username,
                "login_passwd": password,
            },
            files={"fname": (file_name, xml, "application/xml")},
        )
    _check(response)
    if "FAILURE" in response.text.upper():
        raise CrossrefRefusedError(response.text)
    return response.text


async def result(file_name: str, username: str, password: str) -> SubmissionResult:
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=TRANSPORT) as client:
        response = await client.get(
            f"{settings.crossref_base_url}/servlet/submissionDownload",
            params={
                "usr": username,
                "pwd": password,
                "file_name": file_name,
                "type": "result",
            },
        )
    _check(response)
    return parse_result(response.text)


def parse_result(text: str) -> SubmissionResult:
    """Read a submission log. Anything but a completed one is "not yet"."""
    try:
        root = ElementTree.fromstring(text.encode())
    except (ElementTree.ParseError, DefusedXmlException):
        return SubmissionResult(done=False, log=text)
    if root.tag != "doi_batch_diagnostic" or root.get("status") != "completed":
        return SubmissionResult(done=False, log=text)
    records = root.findall("record_diagnostic")
    messages = [
        (r.findtext("msg") or "").strip()
        for r in records
        if r.get("status") == "Failure"
    ]
    registered = bool(records) and not messages
    return SubmissionResult(
        done=True,
        registered=registered,
        messages=[m for m in messages if m] or ([] if registered else [text]),
        log=text,
    )
