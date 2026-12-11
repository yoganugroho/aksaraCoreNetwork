"""
The author's view of decisions (SPEC-decisions R6; task D5): the sent
letters, the reviews block by alias, the released attachments; no drafts,
recommendations, reviewer ids, names or confidential comments. Uses the
decision-page world: one decision already sent on version 1 (Grace's and
Alan's round-1 reviews), Grace again in round 2.
"""

import uuid

from sqlalchemy import select

from app.models.file import AnonStatus, File, FileStage

from . import test_decisions_context as _page
from .test_decisions_letters import _create, _pdf, _url, fakes  # noqa: F401

world, client = _page.world, _page.client

# Reviewer names, emails and confidential comments in the world
LEAKS = ("Grace", "grace@", "Alan", "alan@", "Barbara", "Overclaimed.", "Secret thing.")


async def _view(client, world, who="author", expect=200):
    world.current = getattr(world, who)
    r = await client.get(f"/manuscripts/{world.m.id}/decisions")
    world.current = world.editor
    assert r.status_code == expect, (who, r.text)
    return r.json() if expect == 200 else None


def _clean(body) -> None:
    text = str(body)
    for leak in LEAKS:
        assert leak not in text, leak


async def test_the_author_sees_the_sent_letters_by_alias(world, client):
    [d] = await _view(client, world)
    assert (d["id"], d["type"], d["version_number"]) == (
        str(world.earlier.id),
        "MAJOR_REVISION",
        1,
    )
    assert d["letter_text"] == "Dear Author, please revise."
    assert d["reviews"] == [
        {"alias": "Reviewer 1", "comments_to_author": "Add controls."},
        {"alias": "Reviewer 2", "comments_to_author": None},
    ]
    assert d["sent_at"]
    # No ids of reviews or reviewers, and no sender
    assert set(d) == {
        "id",
        "type",
        "version_number",
        "letter_text",
        "revision_due_on",
        "sent_at",
        "reviews",
        "attachments",
    }
    _clean(d)


async def test_no_drafts_or_recommendations(world, client):
    await client.post(
        f"/manuscripts/{world.m.id}/recommendations",
        json={"type": "ACCEPT", "note": "Grace convinced me."},
    )
    await _create(client, world, letter_text="Dear Author, a draft.")
    body = await _view(client, world)
    assert [d["id"] for d in body] == [str(world.earlier.id)]
    _clean(body)


async def test_who_gets_the_view(world, client):
    # A staff member who is an author gets the author view (path 9)
    assert len(await _view(client, world, "staff_author")) == 1
    # Staff who aren't authors, and reviewers, use their own pages
    for who in ("editor", "eic", "manager", "r1"):
        await _view(client, world, who, expect=404)


async def test_released_attachments_only(world, client, db_session):
    # Grace's round-1 upload (in the world) gets its stripped copy
    upload = (
        await db_session.execute(
            select(File).where(File.stage == FileStage.REVIEW_ATTACHMENT)
        )
    ).scalar_one()
    copy = File(
        manuscript_id=world.m.id,
        version_id=upload.version_id,
        stage=FileStage.REVIEW_ATTACHMENT,
        storage_key=f"k-{uuid.uuid4()}",
        original_filename="reviewer-attachment.pdf",
        media_type="application/pdf",
        size_bytes=10,
        derived_from_id=upload.id,
        anon_status=AnonStatus.CLEAN,
    )
    db_session.add(copy)
    await db_session.commit()

    # A second decision, with an attachment of its own
    draft = await _create(client, world)
    r = await client.post(
        _url(world, f"/{draft['id']}/attachments"),
        files={"file": ("decision.pdf", _pdf(), "application/pdf")},
    )
    decision_file = r.json()["id"]
    assert (await client.post(_url(world, f"/{draft['id']}/send"))).status_code == 200

    first, second = await _view(client, world)
    assert [a["id"] for a in first["attachments"]] == [str(copy.id)]
    assert [a["id"] for a in second["attachments"]] == [decision_file]
    assert second["reviews"] == [
        {"alias": "Reviewer 1", "comments_to_author": "Nearly there."}
    ]
    assert second["revision_due_on"]
    _clean([first, second])
