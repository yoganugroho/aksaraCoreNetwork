"""
The pool connector in the anonymity suite (SPEC-pool-connector R7,
criterion 2; task PC3). In double-blind, with a canary author (name, email,
ORCID iD, affiliation, and the title) and a canary journal name, posting a
job sends ARN nothing that carries either: every request the fake ARN
received (URL, headers, body) is searched.

The listing schema is registered in app/peer_review/registry.py, and must be
exactly ARN's contract `Listing` and the allowlist the spec names.
"""

from pathlib import Path

import pytest
import yaml

from app.core.config import settings
from app.models.journal import BlindMode
from app.peer_review import registry
from app.pool_connector.schemas_listing import Listing
from app.workers import file_tasks

from ..fake_arn import wired
from ..pool_world import build, client_for, open_round

AUTHOR = "zqxcanaryauthor"
JOURNAL = "zqxcanaryjournal"
ALLOWED = {
    "job_id",
    "field",
    "keywords",
    "country",
    "language",
    "free",
    "fee_cents",
    "deadline_days",
}
CONTRACT = Path(__file__).parents[1] / "fixtures" / "arn_pool_api.yaml"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setattr(settings, "feature_reviewer_pool", True)
    monkeypatch.setattr(
        file_tasks.process_review_copy, "apply_async", lambda *a, **k: None
    )


def test_the_listing_is_registered_and_is_the_allowlist():
    assert Listing in registry.OUTBOUND_SCHEMAS
    assert set(Listing.model_fields) == ALLOWED
    contract = yaml.safe_load(CONTRACT.read_text())["components"]["schemas"]
    listing = contract["Listing"]
    assert set(listing["properties"]) == ALLOWED
    assert listing["additionalProperties"] is False


async def test_no_canary_reaches_arn(db_session):
    w = await build(
        db_session,
        journal_name=f"Jurnal {JOURNAL.title()}",
        author_name=f"Ada {AUTHOR.title()}",
        author_email=f"{AUTHOR}@uni.example",
        author_orcid="0000-0002-1825-0097",
        affiliation=f"{AUTHOR.title()} University",
        title=f"On {AUTHOR} engines",
        blind_mode=BlindMode.DOUBLE_BLIND,
    )
    with wired(w.arn):
        async with await client_for(w, db_session) as client:
            await open_round(w, client, db_session)
            response = await client.post(
                f"/manuscripts/{w.m.id}/rounds/1/pool-jobs",
                json={
                    "field": "engineering",
                    "keywords": ["combustion", "efficiency"],
                    "language": "en",
                    "fee_cents": 3000,
                    "deadline_days": 14,
                },
            )
    assert response.status_code == 201, response.text
    assert len(w.arn.requests) == 2  # the ping and the job
    for request in w.arn.requests:
        sent = " ".join(
            [str(request.url), *(f"{k}: {v}" for k, v in request.headers.items())]
        )
        sent += request.content.decode()
        lowered = sent.lower()
        for canary in (AUTHOR, JOURNAL, "0000-0002-1825-0097", "on engines"):
            assert canary not in lowered, (canary, sent[:300])
