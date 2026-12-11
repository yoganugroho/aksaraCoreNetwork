"""
Decision drafts and their letters (SPEC-decisions R3; task D3; criteria 3
and 6): the template rendered with the reviews block by alias, the included
reviews and due date, editing, preview, attachments, one draft per
manuscript. Uses the decision-page world (two rounds; Grace is Reviewer 1).
"""

from datetime import UTC, date, datetime, timedelta

import fitz
import pytest

from app.models import Decision
from app.services.storage_service import StorageService

from . import test_decisions_context as _page

# The decision-page fixtures
world, client = _page.world, _page.client


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Decision notes")
    return doc.tobytes()


def _url(world, tail=""):
    return f"/manuscripts/{world.m.id}/decisions{tail}"


def _day(days):
    return (datetime.now(UTC).date() + timedelta(days=days)).isoformat()


LEAKS = ("Grace", "grace@example.org", "Alan", "Overclaimed.", "Secret thing.")


async def _create(client, world, **body):
    r = await client.post(_url(world), json={"type": "MAJOR_REVISION", **body})
    assert r.status_code == 201, r.text
    return r.json()


# ── Creating (R3) ─────────────────────────────────────────────────────────


async def test_a_draft_starts_from_the_template_with_the_latest_rounds_reviews(
    world, client
):
    draft = await _create(client, world)
    assert (draft["type"], draft["status"]) == ("MAJOR_REVISION", "DRAFT")
    assert draft["included_review_ids"] == [str(world.rev3.id)]
    assert draft["revision_due_on"] == _day(60)
    letter = draft["letter_text"]
    assert letter.startswith("Dear Author,")
    assert "ECO-0007" in letter and "Journal of Ecology" in letter
    assert "Reviewer 1:\nNearly there." in letter
    assert "Editor" in letter  # the editor's name signs it
    due = date.fromisoformat(_day(60))
    assert f"{due.day} {due:%B %Y}" in letter
    for leak in LEAKS:
        assert leak not in letter, leak


async def test_the_reviews_block_holds_the_chosen_reviews_by_alias_only(world, client):
    draft = await _create(
        client, world, included_review_ids=[str(world.rev2.id), str(world.rev1.id)]
    )
    letter = draft["letter_text"]
    assert "Reviewer 1:\nAdd controls." in letter
    assert letter.index("Reviewer 1:") < letter.index("Reviewer 2:")
    assert "Nearly there." not in letter
    for leak in LEAKS:
        assert leak not in letter, leak


async def test_the_editors_own_text_and_due_date(world, client):
    draft = await _create(
        client,
        world,
        type="MINOR_REVISION",
        revision_due_on="2027-03-01",
        letter_text="Dear Author, see below.",
        included_review_ids=[],
    )
    assert (draft["letter_text"], draft["revision_due_on"]) == (
        "Dear Author, see below.",
        "2027-03-01",
    )
    assert draft["included_review_ids"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"type": "TRANSFER"},
        {"type": "ACCEPT", "revision_due_on": "2027-01-01"},  # not a revision
        {"type": "MAJOR_REVISION", "included_review_ids": ["unknown"]},
    ],
)
async def test_create_checks(world, client, body):
    world.current = world.eic
    assert (await client.post(_url(world), json=body)).status_code == 422


async def test_only_submitted_reviews_of_this_manuscript_can_be_included(world, client):
    for rid in (world.unsubmitted.id, world.m.id):
        r = await client.post(
            _url(world),
            json={"type": "MAJOR_REVISION", "included_review_ids": [str(rid)]},
        )
        assert r.status_code == 422, rid


async def test_who_may_draft_which_type(world, client):
    """Decision 1: a handling editor drafts revisions, the EIC anything."""
    for type_ in ("ACCEPT", "REJECT"):
        r = await client.post(_url(world), json={"type": type_})
        assert r.status_code == 403, type_
    world.current = world.manager
    assert (
        await client.post(_url(world), json={"type": "MINOR_REVISION"})
    ).status_code == 403
    for who in ("staff_author", "author", "unassigned"):
        world.current = getattr(world, who)
        r = await client.post(_url(world), json={"type": "MINOR_REVISION"})
        assert r.status_code == 404, who
    world.current = world.eic
    draft = await _create(client, world, type="ACCEPT")
    assert draft["revision_due_on"] is None
    assert "accepted for publication" in draft["letter_text"]


async def test_one_draft_per_manuscript(world, client):
    """Criterion 6."""
    await _create(client, world)
    world.current = world.eic
    r = await client.post(_url(world), json={"type": "REJECT"})
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/draft-exists")


async def test_only_while_awaiting_a_decision(world, client, db_session):
    world.m.editorial_state = "UNDER_REVIEW"
    await db_session.commit()
    assert (
        await client.post(_url(world), json={"type": "MAJOR_REVISION"})
    ).status_code == 409


# ── Editing ───────────────────────────────────────────────────────────────


async def test_editing_a_draft(world, client):
    draft = await _create(client, world)
    url = _url(world, f"/{draft['id']}")

    r = await client.put(url, json={"letter_text": "Dear Author, edited."})
    assert r.status_code == 200, r.text
    assert r.json()["letter_text"] == "Dear Author, edited."

    # A new type gets its due-date default; the edited text stays
    r = await client.put(url, json={"type": "MINOR_REVISION"})
    assert (r.json()["revision_due_on"], r.json()["letter_text"]) == (
        _day(14),
        "Dear Author, edited.",
    )

    # letter_text null: start again from the template, with the new reviews
    r = await client.put(
        url, json={"letter_text": None, "included_review_ids": [str(world.rev1.id)]}
    )
    letter = r.json()["letter_text"]
    assert "minor revisions" in letter and "Reviewer 1:\nAdd controls." in letter

    assert (
        await client.put(url, json={"type": "ACCEPT"})
    ).status_code == 403  # a handling editor can't turn it into an accept
    assert (
        await client.put(url, json={"revision_due_on": None})
    ).status_code == 422  # a revision has a due date


async def test_a_sent_decision_cant_be_edited(world, client, db_session):
    """Criterion 6."""
    draft = await _create(client, world)
    row = await db_session.get(Decision, draft["id"])
    row.status, row.sent_by, row.sent_at = "SENT", world.editor.id, datetime.now(UTC)
    await db_session.commit()
    r = await client.put(_url(world, f"/{draft['id']}"), json={"letter_text": "x"})
    assert r.status_code == 409
    r = await client.post(
        _url(world, f"/{draft['id']}/attachments"),
        files={"file": ("n.pdf", _pdf(), "application/pdf")},
    )
    assert r.status_code == 409


async def test_another_manuscripts_or_a_recommendations_id_is_404(world, client):
    r = await client.post(
        f"/manuscripts/{world.m.id}/recommendations",
        json={"type": "ACCEPT", "note": "Good."},
    )
    rec = r.json()["id"]
    assert (
        await client.put(_url(world, f"/{rec}"), json={"letter_text": "x"})
    ).status_code == 404
    assert (await client.get(_url(world, f"/{rec}/preview"))).status_code == 404


# ── Preview and attachments ───────────────────────────────────────────────


async def test_preview_and_attachments(world, client):
    draft = await _create(client, world)
    url = _url(world, f"/{draft['id']}")

    r = await client.post(
        f"{url}/attachments", files={"file": ("notes.pdf", _pdf(), "application/pdf")}
    )
    assert r.status_code == 201, r.text
    attachment = r.json()
    assert attachment["original_filename"] == "notes.pdf"
    r = await client.post(
        f"{url}/attachments", files={"file": ("notes.txt", b"hello", "text/plain")}
    )
    assert r.status_code == 415

    r = await client.get(f"{url}/preview")
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["subject"] == "ECO-0007: Major revision"
    assert preview["letter_text"] == draft["letter_text"]
    assert preview["reviews"] == [
        {"review_id": str(world.rev3.id), "alias": "Reviewer 1"}
    ]
    assert preview["revision_due_on"] == _day(60)
    assert [a["id"] for a in preview["attachments"]] == [attachment["id"]]
    for leak in LEAKS:
        assert leak not in str(preview), leak

    # The decision page shows the open draft
    [att] = (await client.get(f"/manuscripts/{world.m.id}/decision-context")).json()[
        "draft"
    ]["attachments"]
    assert att["id"] == attachment["id"]
