"""
The production run (SPEC-production; task T7; criteria 1, 2, 4, 6, 7), over
HTTP from an accepted manuscript to a signed-off galley:

1. the handling editor sends copyedit round 1; the corresponding author asks
   for changes with their own file
2. the editor sends round 2; the submitter approves it (IN_PRODUCTION)
3. the editor uploads a galley and requests a proof; the author sends
   corrections
4. the editor uploads a new galley and requests a second proof; the author
   approves; the editor signs off
5. the production view says it is ready to schedule, and the queue agrees

After each step the state, the events (one per action, ids only) and the
notifications sent are checked. Production has no AI, so it runs twice:
with the instance's AI on and with it off (criterion 7), and must behave the
same. Storage is a dict; the world comes from the production tests.
"""

from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.domain_event import DomainEvent
from app.models.manuscript import Manuscript
from app.models.notification import Notification
from app.notifications.types import NotificationType

from .. import test_production_copyedit as _copyedit
from ..test_pdf_anonymize import _active_pdf
from ..test_production_galley import stored  # noqa: F401

world, client = _copyedit.world, _copyedit.client
N = NotificationType
_pdf, _url = _copyedit._pdf, _copyedit._url


class Run:
    def __init__(self, world, client, db):
        self.w, self.client, self.db = world, client, db
        self.events: Counter = Counter()
        self.notices: Counter = Counter()

    def as_(self, who):
        self.w.current = getattr(self.w, who)

    async def post(self, tail, expect=200, **kw):
        r = await self.client.post(_url(self.w, tail), **kw)
        assert r.status_code == expect, (tail, r.text)
        return r.json()

    async def check(self, state, events, notices):
        """The state, and exactly these new events and notifications since the
        last check."""
        m = await self.db.get(Manuscript, self.w.m.id)
        await self.db.refresh(m)
        assert m.editorial_state == state
        found = await self.db.execute(
            select(DomainEvent).where(
                DomainEvent.manuscript_id == self.w.m.id,
                DomainEvent.type.like("production.%"),
            )
        )
        rows = list(found.scalars())
        for e in rows:  # ids only (events R1)
            assert all(isinstance(v, str) for v in e.payload.values()), e.type
        now = Counter(e.type for e in rows)
        assert now - self.events == Counter(events), now - self.events
        self.events = now
        sent = await self.db.execute(
            select(Notification.type, Notification.user_id).where(
                Notification.type.like("production.%")
            )
        )
        now = Counter(sent.tuples().all())
        new = now - self.notices
        assert new == Counter(notices), new
        self.notices = now


def _file(data, name="file.pdf"):
    return {"file": (name, data, "application/pdf")}


@pytest.mark.parametrize("mode", ["ai_on", "ai_off"])
async def test_production_run(world, client, db_session, monkeypatch, mode):
    monkeypatch.setattr(settings, "feature_ai_reviewer", mode == "ai_on")
    run = Run(world, client, db_session)
    w = world

    def to_authors(t):  # the submitter and the corresponding author
        return [(t.value, w.author.id), (t.value, w.corresponding.id)]

    def to_editor(t):  # the handling editor (who also sent everything)
        return [(t.value, w.handler.id)]

    # 1. Round 1, the corresponding author asks for changes
    run.as_("handler")
    await run.post(
        "copyedit-rounds",
        201,
        data={"note": "Edits to the methods"},
        files=_file(_pdf()),
    )
    await run.check(
        "IN_COPYEDIT",
        ["production.copyedit.sent"],
        to_authors(N.PRODUCTION_COPYEDIT_SENT),
    )
    run.as_("corresponding")
    r = await run.post(
        "copyedit-rounds/1/request-changes",
        data={"note": "Keep the original figure 3 caption"},
        files=_file(_pdf(), "mine.pdf"),
    )
    assert r["status"] == "CHANGES_REQUESTED" and r["author_file_id"]
    await run.check(
        "IN_COPYEDIT",
        ["production.copyedit.changes_requested"],
        to_editor(N.PRODUCTION_COPYEDIT_ANSWERED),
    )

    # 2. Round 2, approved by the submitter
    run.as_("handler")
    await run.post(
        "copyedit-rounds", 201, data={"note": "Caption restored"}, files=_file(_pdf())
    )
    await run.check(
        "IN_COPYEDIT",
        ["production.copyedit.sent"],
        to_authors(N.PRODUCTION_COPYEDIT_SENT),
    )
    run.as_("author")
    await run.post("copyedit-rounds/2/approve")
    await run.check(
        "IN_PRODUCTION",
        ["production.copyedit.approved"],
        to_editor(N.PRODUCTION_COPYEDIT_ANSWERED),
    )

    # 3. A galley (with active content, which is removed), a proof, corrections
    run.as_("handler")
    galley = await run.post("galleys", 201, files=_file(_active_pdf(), "g1.pdf"))
    assert galley["warnings"] == []
    proof = await run.post("proofs", 201)
    await run.check(
        "IN_PRODUCTION",
        ["production.galley.uploaded", "production.proof.requested"],
        to_authors(N.PRODUCTION_PROOF_REQUESTED),
    )
    run.as_("author")
    await run.post(
        f"proofs/{proof['id']}/corrections", data={"note": "Typo in the abstract"}
    )
    await run.check(
        "IN_PRODUCTION",
        ["production.proof.corrections_sent"],
        to_editor(N.PRODUCTION_PROOF_ANSWERED),
    )

    # 4. A new galley, a second proof, approval, sign-off
    run.as_("handler")
    second = await run.post("galleys", 201, files=_file(_pdf(), "g2.pdf"))
    proof = await run.post("proofs", 201)
    assert proof["galley_file_id"] == second["file_id"]
    run.as_("corresponding")
    await run.post(f"proofs/{proof['id']}/approve")
    run.as_("handler")
    signed = await run.post(f"proofs/{proof['id']}/sign-off")
    assert signed["status"] == "SIGNED_OFF" and signed["override_reason"] is None
    await run.check(
        "IN_PRODUCTION",
        [
            "production.galley.uploaded",
            "production.proof.requested",
            "production.proof.approved",
            "production.proof.signed_off",
        ],
        to_authors(N.PRODUCTION_PROOF_REQUESTED)
        + to_editor(N.PRODUCTION_PROOF_ANSWERED),
    )

    # 5. Ready to schedule: the view and the queue agree
    view = (await client.get(f"/manuscripts/{w.m.id}/production")).json()
    assert (view["turn"], view["actions"]) == ("publishing", ["upload_galley"])
    assert [g["signed_off"] for g in view["galleys"]] == [False, True]
    assert [len(view["rounds"]), len(view["proofs"])] == [2, 2]
    run.as_("eic")
    [row] = (await client.get(f"/journals/{w.journal.id}/production-queue")).json()[
        "items"
    ]
    assert (row["id"], row["turn"]) == (str(w.m.id), "publishing")
