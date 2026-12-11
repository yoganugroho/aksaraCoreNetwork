"""
Sending a decision (SPEC-decisions R4; task D4; criteria 1, 2, 3, 4 and 6):
who may send which type, the workflow's 409, the check that the letter names
no reviewer, the one transaction (frozen row, state, revision, event), the
notices after it, and the release of attachments to the author. Uses the
decision-page world (two rounds; Grace is Reviewer 1, Alan Reviewer 2).
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.decisions import events
from app.decisions.catalog import TYPES
from app.editorial_workflow import transitions
from app.models import Decision, Notification
from app.models.domain_event import DomainEvent
from app.models.file import AnonStatus, File, FileStage
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.notifications.types import NotificationType

from . import test_decisions_context as _page
from .test_decisions_letters import _create, _pdf, _url, fakes  # noqa: F401

# The decision-page fixtures
world, client = _page.world, _page.client

NOW = datetime.now(UTC)


async def _send(client, world, draft_id, expect=200):
    r = await client.post(_url(world, f"/{draft_id}/send"))
    assert r.status_code == expect, r.text
    return r.json()


async def _notices(db, type_):
    rows = await db.execute(
        select(Notification)
        .where(Notification.type == type_.value)
        .order_by(Notification.recipient_email)
    )
    return list(rows.scalars())


def test_the_event_matches_the_catalog_and_the_workflow():
    """decisions/events.py spells these out to avoid an import cycle."""
    assert events.DECISION_SENT == transitions.DECISION_SENT
    assert set(events.TYPE_IDS) == set(TYPES)


# ── Who and when (criteria 1, 2) ──────────────────────────────────────────


async def test_a_type_is_refused_for_a_role_that_may_not_send_it(world, client):
    """Criterion 1: only the EIC accepts or rejects."""
    world.current = world.eic
    draft = await _create(client, world, type="ACCEPT")
    world.current = world.editor
    r = await client.post(_url(world, f"/{draft['id']}/send"))
    assert r.status_code == 403
    assert r.json()["detail"]["type"].endswith("/type-not-allowed")
    world.current = world.manager
    assert (await client.post(_url(world, f"/{draft['id']}/send"))).status_code == 403
    for who in ("author", "staff_author", "unassigned"):
        world.current = getattr(world, who)
        r = await client.post(_url(world, f"/{draft['id']}/send"))
        assert r.status_code == 404, who


async def test_outside_awaiting_decision_the_workflow_refuses(
    world, client, db_session
):
    """Criterion 2: e.g. the round was reopened after the draft was started."""
    draft = await _create(client, world)
    world.m.editorial_state = "UNDER_REVIEW"
    await db_session.commit()
    r = await client.post(_url(world, f"/{draft['id']}/send"))
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/invalid-transition")
    assert (await db_session.get(Decision, draft["id"])).status == "DRAFT"


# ── The letter names no reviewer (criterion 3) ────────────────────────────


@pytest.mark.parametrize(
    "named",
    [
        "Grace",  # this round's reviewer
        "ALAN@example.org",  # an earlier round's, in any case
        "Barbara",  # one who never submitted
    ],
)
async def test_a_letter_that_names_a_reviewer_is_refused(
    world, client, db_session, named
):
    draft = await _create(client, world)
    r = await client.put(
        _url(world, f"/{draft['id']}"),
        json={"letter_text": f"Dear Author,\n\nAs {named} says, revise."},
    )
    assert r.status_code == 200, r.text
    r = await client.post(_url(world, f"/{draft['id']}/send"))
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/letter-names-a-reviewer")
    await db_session.refresh(world.m)
    assert world.m.editorial_state == "AWAITING_DECISION"


# ── Sending (R4) ──────────────────────────────────────────────────────────


async def test_sending_a_revision(world, client, db_session):
    draft = await _create(client, world)
    sent = await _send(client, world, draft["id"])
    assert (sent["status"], sent["letter_text"]) == ("SENT", draft["letter_text"])

    # The row is frozen with who sent it and when
    row = await db_session.get(Decision, draft["id"])
    await db_session.refresh(row)
    assert (row.status, row.sent_by) == ("SENT", world.editor.id)
    assert row.sent_at is not None
    assert row.included_review_ids == [str(world.rev3.id)]

    # The state moved and version 3 is open as the author's draft
    await db_session.refresh(world.m)
    assert world.m.editorial_state == "REVISION_REQUESTED"
    versions = (
        await db_session.execute(
            select(ManuscriptVersion.number, ManuscriptVersion.submitted_at).where(
                ManuscriptVersion.manuscript_id == world.m.id
            )
        )
    ).all()
    assert sorted(n for n, _ in versions) == [1, 2, 3]
    assert [s for n, s in versions if n == 3] == [None]

    [event] = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "decisions.decision.sent")
        )
    ).scalars()
    assert event.payload == {"decision_id": draft["id"], "type": "MAJOR_REVISION"}
    assert event.actor_id == world.editor.id


async def test_the_author_gets_the_letter_and_the_reviewers_the_outcome(
    world, client, db_session
):
    draft = await _create(client, world)
    await _send(client, world, draft["id"])

    [letter] = await _notices(db_session, NotificationType.DECISIONS_DECISION)
    assert letter.recipient_email == "author@example.org"
    assert letter.subject == "ECO-0007: Major revision"
    assert "Reviewer 1:\nNearly there." in letter.body_text

    # Only those who submitted in the deciding round (round 2: Grace)
    [outcome] = await _notices(db_session, NotificationType.DECISIONS_OUTCOME)
    assert outcome.recipient_email == "grace@example.org"
    assert "Major revision" in outcome.body_text
    for text in ("Nearly there.", "Add controls.", "Secret thing.", "Dear Author"):
        assert text not in outcome.body_text, text


async def test_the_eic_accepts(world, client, db_session):
    world.current = world.eic
    draft = await _create(client, world, type="ACCEPT")
    await _send(client, world, draft["id"])
    await db_session.refresh(world.m)
    assert world.m.editorial_state == "ACCEPTED"
    count = await db_session.scalar(
        select(ManuscriptVersion.number)
        .where(ManuscriptVersion.manuscript_id == world.m.id)
        .order_by(ManuscriptVersion.number.desc())
        .limit(1)
    )
    assert count == 2  # no revision opened


async def test_a_sent_decision_cant_be_sent_or_edited_again(world, client):
    """Criterion 6."""
    draft = await _create(client, world)
    await _send(client, world, draft["id"])
    r = await client.post(_url(world, f"/{draft['id']}/send"))
    assert r.status_code == 409
    r = await client.put(_url(world, f"/{draft['id']}"), json={"letter_text": "x"})
    assert r.status_code == 409


# ── Releasing attachments to the author (criterion 4) ─────────────────────


async def _file(db, world, version, stage, by=None, derived_from=None):
    f = File(
        manuscript_id=world.m.id,
        version_id=version.id,
        stage=stage,
        storage_key=f"k-{uuid.uuid4()}",
        original_filename="notes.pdf",
        media_type="application/pdf",
        size_bytes=10,
        uploaded_by=by,
        derived_from_id=derived_from,
        anon_status=AnonStatus.CLEAN if derived_from else None,
    )
    db.add(f)
    await db.flush()
    return f


async def test_the_author_gets_only_the_included_reviews_attachments(
    world, client, db_session
):
    # Round 2 gets a second review, by Alan, that the letter leaves out
    rnd2 = world.rounds[1]
    a = ReviewAssignment(
        round_id=rnd2.id,
        invited_email=world.r2.email,
        invited_name=world.r2.full_name,
        user_id=world.r2.id,
        status="SUBMITTED",
        invited_at=NOW,
    )
    db_session.add(a)
    await db_session.flush()
    db_session.add(
        Review(
            assignment_id=a.id,
            recommendation="REJECT",
            comments_to_author="No.",
            submitted_at=NOW,
        )
    )
    # Each reviewer's upload on version 2 with its stripped copy
    files = {}
    for name, user in (("grace", world.r1), ("alan", world.r2)):
        upload = await _file(
            db_session, world, world.v2, FileStage.REVIEW_ATTACHMENT, user.id
        )
        copy = await _file(
            db_session,
            world,
            world.v2,
            FileStage.REVIEW_ATTACHMENT,
            user.id,
            derived_from=upload.id,
        )
        files[name] = (upload, copy)
    await db_session.commit()

    draft = await _create(client, world, included_review_ids=[str(world.rev3.id)])
    r = await client.post(
        _url(world, f"/{draft['id']}/attachments"),
        files={"file": ("decision.pdf", _pdf(), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    decision_file = r.json()["id"]

    async def author_may(file_id):
        world.current = world.author
        r = await client.get(f"/files/{file_id}/download")
        world.current = world.editor
        assert r.status_code in (200, 404), r.text
        return r.status_code == 200

    grace_upload, grace_copy = files["grace"]
    alan_upload, alan_copy = files["alan"]
    assert not await author_may(grace_copy.id)
    assert not await author_may(decision_file)

    await _send(client, world, draft["id"])

    assert await author_may(grace_copy.id)
    assert await author_may(decision_file)
    assert not await author_may(grace_upload.id)  # never the upload itself
    assert not await author_may(alan_copy.id)  # not included
    assert not await author_may(alan_upload.id)
