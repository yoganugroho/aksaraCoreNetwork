"""
An in-process stand-in for Aksara Reviewer Network, for the pool connector's
tests (tasks/pool-connector). It answers as ARN's contract says
(tests/fixtures/arn_pool_api.yaml, a copy of ARN's pool-api.yaml); routes are
added task by task, and test_pool_contract.py checks each one is in the
contract.

Keys belong to journals in ARN accounts, as on ARN: a key only reaches its
own journal. Every request is kept in `requests`, so tests can check what
left the install (the anonymity suite reads them).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.pool_connector import client

BASE_URL = "https://arn.test"
# pool-api.yaml Listing: these, additionalProperties false; a paid job adds
# fee_cents, a free one sends free: true and no fee
LISTING_REQUIRED = {
    "job_id",
    "field",
    "keywords",
    "country",
    "language",
    "deadline_days",
}
LISTING_FIELDS = LISTING_REQUIRED | {"free", "fee_cents"}


@dataclass
class ArnJournal:
    account: str
    name: str
    country: str
    key: str
    webhook_secret: str
    # The account declared the journal charges no APC (pool-api.yaml ping)
    free_jobs_allowed: bool = False


@dataclass
class FakeArn:
    journals: dict[str, ArnJournal] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    revoked: set[str] = field(default_factory=set)
    # job id → (the journal it was posted for, the listing as received)
    jobs: dict[str, tuple[ArnJournal, dict]] = field(default_factory=dict)
    # job id → applicant cards (pool-api.yaml Reviewer), newest first
    applicants: dict[str, list[dict]] = field(default_factory=dict)
    # Approved reviewers, for search
    reviewers: list[dict] = field(default_factory=list)
    # (call, job id, body) for approve, revision-request, reject-review,
    # release-final and cancel, in order
    calls: list[tuple[str, str, dict | None]] = field(default_factory=list)
    # call → (status, code) to refuse it with
    refuse: dict[str, tuple[int, str]] = field(default_factory=dict)
    # (call, job id) → the job status ARN answers with
    job_status: dict[tuple[str, str], str] = field(default_factory=dict)
    # job id → the confirmed reviewer id
    confirmed: dict[str, str] = field(default_factory=dict)
    # (job id, reviewer id) invited
    invited: list[tuple[str, str]] = field(default_factory=list)
    # Each journal's event queue, oldest first, by key
    queues: dict[str, list[dict]] = field(default_factory=dict)

    def event(self, journal: ArnJournal, type: str, job_id: str, data: dict) -> dict:
        """Add an event to the journal's queue, as ARN's outbox does; returns
        its body, for delivering as a webhook too."""
        n = sum(len(q) for q in self.queues.values()) + 1
        body = {
            "id": f"evt_{n:04d}",
            "type": type,
            "created_at": "2026-11-20T00:00:00Z",
            "job_id": job_id,
            "data": data,
        }
        self.queues.setdefault(journal.key, []).append(body)
        return body

    def add_journal(self, account: str, name: str, country: str = "ID") -> ArnJournal:
        n = len(self.journals) + 1
        journal = ArnJournal(
            account,
            name,
            country,
            key=f"arnk_test{n:04d}keyKEY{n:04d}",
            webhook_secret=f"whsec_test{n:04d}secret",
        )
        self.journals[journal.key] = journal
        return journal

    def app(self) -> FastAPI:
        app = FastAPI()

        def journal_of(request: Request) -> ArnJournal | JSONResponse:
            auth = request.headers.get("authorization", "")
            key = auth.removeprefix("Bearer ")
            if key in self.revoked:
                return _error(401, "key_revoked", "This key was revoked.")
            journal = self.journals.get(key)
            if journal is None:
                return _error(401, "unauthorized", "Unknown key.")
            return journal

        @app.post("/api/v1/jobs", status_code=201)
        async def post_job(request: Request):
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            body = await request.json()
            extra = set(body) - LISTING_FIELDS
            if extra:
                return _error(422, "unknown_field", f"Not allowed: {sorted(extra)}")
            missing = LISTING_REQUIRED - set(body)
            if missing:
                return _error(422, "validation_error", f"Missing: {sorted(missing)}")
            free = body.get("free", False)
            if free == ("fee_cents" in body):
                return _error(422, "validation_error", "Free, or a fee: one of them.")
            if free and not journal.free_jobs_allowed:
                return _error(422, "free_jobs_not_allowed", "No free jobs here.")
            if not free and body["fee_cents"] < 2000:
                return _error(422, "fee_below_floor", "The fee is below the floor.")
            job = {
                "job_id": body["job_id"],
                "status": "open",
                "free": free,
                "language": body["language"],
                "fee_cents": body.get("fee_cents"),
                "confirmed_reviewer_id": None,
                "rounds": [],
                "dispute_open": False,
            }
            self.jobs[body["job_id"]] = (journal, body)
            return job

        def own_job(request: Request, job_id: str) -> JSONResponse | None:
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            posted = self.jobs.get(job_id)
            if posted is None or posted[0].key != journal.key:
                return _error(404, "not_found", "No such job for this journal.")
            return None

        @app.get("/api/v1/jobs/{job_id}/applicants")
        async def list_applicants(request: Request, job_id: str):
            refused = own_job(request, job_id)
            if refused is not None:
                return refused
            return {"applicants": self.applicants.get(job_id, [])}

        @app.post("/api/v1/jobs/{job_id}/invite", status_code=202)
        async def invite(request: Request, job_id: str):
            refused = own_job(request, job_id)
            if refused is not None:
                return refused
            body = await request.json()
            if set(body) != {"reviewer_id"}:
                return _error(422, "unknown_field", "Only reviewer_id.")
            pair = (job_id, body["reviewer_id"])
            reviewer = next(
                (r for r in self.reviewers if r["reviewer_id"] == pair[1]), None
            )
            if self._free(job_id) and reviewer and not reviewer["free_jobs"]:
                return _error(409, "not_available_for_free", "Not for free jobs.")
            if pair in self.invited:
                return _error(409, "already_invited", "Already invited.")
            self.invited.append(pair)
            return None

        @app.post("/api/v1/jobs/{job_id}/confirm")
        async def confirm(request: Request, job_id: str):
            refused = own_job(request, job_id)
            if refused is not None:
                return refused
            body = await request.json()
            ids = {c["reviewer_id"] for c in self.applicants.get(job_id, [])}
            if body.get("reviewer_id") not in ids:
                return _error(409, "not_an_applicant", "Not an applicant.")
            self.confirmed[job_id] = body["reviewer_id"]
            if self._free(job_id):
                return {
                    **self._job(job_id),
                    "status": "awaiting_acceptance",
                    "confirmed_reviewer_id": body["reviewer_id"],
                    "pay_url": None,
                    "acceptance_deadline": "2026-11-23T12:00:00+00:00",
                    "rounds": [{"round": 1, "status": "awaiting_acceptance"}],
                }
            return {
                **self._job(job_id),
                "status": "awaiting_funding",
                "confirmed_reviewer_id": body["reviewer_id"],
                "pay_url": f"{BASE_URL}/publisher/pay/{job_id}",
                "funding_deadline": "2026-11-23T12:00:00+00:00",
                "rounds": [{"round": 1, "status": "awaiting_funding"}],
            }

        def review_call(name: str):
            async def handler(request: Request, job_id: str):
                refused = own_job(request, job_id)
                if refused is not None:
                    return refused
                body = await request.json() if await request.body() else None
                self.calls.append((name, job_id, body))
                if self.refuse.get(name):
                    status, code = self.refuse[name]
                    return _error(status, code, "Refused.")
                return {
                    **self._job(job_id),
                    "status": self.job_status.get((name, job_id), "funded"),
                }

            return handler

        for name in (
            "approve",
            "revision-request",
            "reject-review",
            "release-final",
            "cancel",
        ):
            app.add_api_route(
                f"/api/v1/jobs/{{job_id}}/{name}", review_call(name), methods=["POST"]
            )

        @app.get("/api/v1/reviewers/search")
        async def search(
            request: Request,
            topic: str,
            field: str | None = None,
            limit: int = 20,
            cursor: str | None = None,
        ):
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            found = [
                r
                for r in self.reviewers
                if topic.lower() in " ".join(r["topics"]).lower()
            ]
            start = int(cursor or 0)
            page = found[start : start + limit]
            more = start + limit < len(found)
            return {
                "reviewers": page,
                "next_cursor": str(start + limit) if more else None,
            }

        @app.get("/api/v1/connections/me/events")
        async def events(request: Request, after: str | None = None, limit: int = 100):
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            queue = self.queues.get(journal.key, [])
            start = 0
            if after is not None:
                ids = [e["id"] for e in queue]
                start = ids.index(after) + 1 if after in ids else 0
            page = queue[start : start + limit]
            return {"events": page, "has_more": start + limit < len(queue)}

        @app.get("/api/v1/fields")
        async def fields(request: Request):
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            return {
                "fields": [
                    {
                        "id": "ecology",
                        "name": "Ecology",
                        "suggested_min_cents": 4000,
                        "suggested_max_cents": 9000,
                    },
                    {
                        "id": "economics",
                        "name": "Economics",
                        "suggested_min_cents": 5000,
                        "suggested_max_cents": 12000,
                    },
                ],
                "floor_cents": 2000,
                "addon_floor_cents": 1000,
            }

        @app.get("/api/v1/ping")
        async def ping(request: Request):
            journal = journal_of(request)
            if isinstance(journal, JSONResponse):
                return journal
            return {
                "journal_name": journal.name,
                "journal_country": journal.country,
                "free_jobs_allowed": journal.free_jobs_allowed,
            }

        return app

    def _free(self, job_id: str) -> bool:
        return bool(self.jobs[job_id][1].get("free"))

    def _job(self, job_id: str) -> dict:
        """The job's own fields (pool-api.yaml Job), as listed."""
        listing = self.jobs[job_id][1]
        return {
            "job_id": job_id,
            "free": self._free(job_id),
            "language": listing["language"],
            "fee_cents": listing.get("fee_cents"),
            "rounds": [],
            "dispute_open": False,
        }


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


@contextmanager
def wired(fake: FakeArn) -> Iterator[FakeArn]:
    """Route the connector's HTTP client to the fake, keeping each request."""
    transport = httpx.ASGITransport(app=fake.app())

    async def keep(request: httpx.Request) -> None:
        fake.requests.append(request)

    def http() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport, event_hooks={"request": [keep]})

    original = client._http
    client._http = http
    try:
        yield fake
    finally:
        client._http = original


def signed(secret: str, body: dict, timestamp: int) -> tuple[bytes, dict]:
    """A webhook as ARN sends it: the raw body and the three headers."""
    import hashlib
    import hmac
    import json

    raw = json.dumps(body, separators=(",", ":")).encode()
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw, hashlib.sha256)
    headers = {
        "ARN-Event-Id": body["id"],
        "ARN-Timestamp": str(timestamp),
        "ARN-Signature": f"v1={mac.hexdigest()}",
        "Content-Type": "application/json",
    }
    return raw, headers


def card(
    name: str, orcid: str, topics: list[str] | None = None, *, free_jobs: bool = False
) -> dict:
    """A pool reviewer as ARN describes them (pool-api.yaml Reviewer)."""
    import uuid

    return {
        "reviewer_id": str(uuid.uuid4()),
        "name": name,
        "orcid": orcid,
        "bio": "Reviews things.",
        "topics": topics or ["Assessment"],
        "country": "ID",
        "languages": ["id", "en"],
        "free_jobs": free_jobs,
        "rating": None,
        "past_jobs": 0,
    }
