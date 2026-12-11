"""
Views, withdrawal and revisions (SPEC-submissions R8–R9, task S7; criterion 7).
Real database (create_all); object storage is faked.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.events import Actor
from app.main import create_app
from app.models import DomainEvent
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.services.storage_service import StorageService
from app.submissions import revision, views


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A manuscript")
    return doc.tobytes()


PDF = _pdf()
ORCID = "0000-0002-1825-0097"


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    def fake_init(self):
        self.bucket = "test"

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name, **kw):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
            **kw,
        )

    w.author, w.coauthor = user("author"), user("coauthor", orcid_id=ORCID)
    w.editor, w.stranger = user("editor"), user("stranger")
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        default_license="CC-BY-4.0",
        allow_suggested_reviewers=True,
    )
    db_session.add_all([w.author, w.coauthor, w.editor, w.stranger, w.journal])
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=w.editor.id, journal_id=w.journal.id, role=RoleEnum.EDITOR_IN_CHIEF
        )
    )
    await db_session.commit()
    w.current = w.author
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def _upload(client, mid, component="MANUSCRIPT"):
    r = await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUBMISSION", "component": component},
        files={"file": (f"{component.lower()}.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    return r.json()


AUTHOR_ROW = {
    "display_name": "Author",
    "email": "author@example.org",
    "is_corresponding": True,
    "affiliations": [{"name": "Uni A", "ror_id": "05dxps055"}],
}
COAUTHOR_ROW = {
    "display_name": "Coauthor",
    "given_name": "Co",
    "family_name": "Author",
    "email": "coauthor@example.org",
    "orcid_ref": ORCID,
    "affiliations": [{"name": "Uni B"}],
}


async def _draft(client, world, title="T", contributors=None):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": title, "abstract": "A"}
    )
    await client.put(
        f"/manuscripts/{mid}/declarations",
        json={"declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}},
    )
    r = await client.put(
        f"/manuscripts/{mid}/contributors",
        json={"contributors": contributors or [AUTHOR_ROW, COAUTHOR_ROW]},
    )
    assert r.status_code == 200, r.text
    await client.put(
        f"/manuscripts/{mid}/cover-letter", json={"cover_letter": "Dear editor"}
    )
    r = await client.put(
        f"/manuscripts/{mid}/reviewer-suggestions",
        json={"reviewer_suggestions": [{"kind": "SUGGESTED", "name": "Dr Rev"}]},
    )
    assert r.status_code == 200, r.text
    await _upload(client, mid)
    return mid


async def _submit(client, mid):
    return await client.post(
        f"/manuscripts/{mid}/submit", json={"license_agreed": True}
    )


async def _submitted(client, world, **kw):
    mid = await _draft(client, world, **kw)
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text
    return mid


async def _request_revision(db, mid):
    """What `decisions` does in M1-11: open a version, move the state."""
    m = await db.get(Manuscript, uuid.UUID(mid))
    version = await revision.open_revision(db, m, Actor.system())
    m.editorial_state = EditorialState.REVISION_REQUESTED.value
    await db.commit()
    return version


# ── Lists ───────────────────────────────────────────────────────────────────


async def test_my_submissions_submitter_and_linked_coauthor(world, client):
    submitted = await _submitted(client, world, title="Submitted")
    draft = await _draft(client, world, title="Draft")

    rows = (await client.get("/me/submissions")).json()
    assert {r["id"] for r in rows} == {submitted, draft}
    row = next(r for r in rows if r["id"] == submitted)
    assert row["display_number"] == "ECO-0001"
    assert row["journal_name"] == "Journal of Ecology"
    assert row["editorial_state"] == "SUBMITTED"
    assert row["version_number"] == 1
    assert row["title"] == "Submitted"
    assert row["submitted_at"] and row["updated_at"]

    world.current = world.coauthor  # linked at submit by verified email
    rows = (await client.get("/me/submissions")).json()
    assert [r["id"] for r in rows] == [submitted]  # never the draft

    world.current = world.stranger
    assert (await client.get("/me/submissions")).json() == []


async def test_staff_list_is_staff_only_without_drafts(world, client):
    submitted = await _submitted(client, world)
    await _draft(client, world)

    r = await client.get(f"/journals/{world.journal.id}/submissions")
    assert r.status_code == 403  # the author isn't staff

    world.current = world.editor
    page = (await client.get(f"/journals/{world.journal.id}/submissions")).json()
    assert page["total"] == 1
    assert [r["id"] for r in page["items"]] == [submitted]


async def test_staff_list_filters_and_pages(world, client, db_session):
    ids = [await _submitted(client, world, title=f"P{i}") for i in range(3)]
    await client.post(f"/manuscripts/{ids[0]}/withdraw", json={"reason": "Oops"})
    old = (
        await db_session.execute(
            select(ManuscriptVersion).where(
                ManuscriptVersion.manuscript_id == uuid.UUID(ids[1])
            )
        )
    ).scalar_one()
    old.submitted_at = datetime.now(UTC) - timedelta(days=30)
    await db_session.commit()

    world.current = world.editor
    url = f"/journals/{world.journal.id}/submissions"
    by_state = (await client.get(url, params={"state": "WITHDRAWN"})).json()
    assert [r["id"] for r in by_state["items"]] == [ids[0]]

    recent = (
        await client.get(url, params={"submitted_from": str(date.today())})
    ).json()
    assert {r["id"] for r in recent["items"]} == {ids[0], ids[2]}
    older = (
        await client.get(
            url, params={"submitted_to": str(date.today() - timedelta(days=1))}
        )
    ).json()
    assert [r["id"] for r in older["items"]] == [ids[1]]

    p1 = (await client.get(url, params={"page_size": 2})).json()
    p2 = (await client.get(url, params={"page_size": 2, "page": 2})).json()
    assert p1["total"] == p2["total"] == 3
    assert len(p1["items"]) == 2 and len(p2["items"]) == 1
    assert not {r["id"] for r in p1["items"]} & {r["id"] for r in p2["items"]}


async def test_staff_who_are_authors_get_the_author_view(world, client):
    world.current = world.editor
    mid = await _submitted(client, world)
    page = (await client.get(f"/journals/{world.journal.id}/submissions")).json()
    assert page["total"] == 0
    r = await client.get(f"/journals/{world.journal.id}/submissions/{mid}")
    assert r.status_code == 404
    assert (await client.get(f"/me/submissions/{mid}")).status_code == 200


# ── Details (criterion 7) ──────────────────────────────────────────────────


async def test_author_and_staff_views_differ(world, client):
    mid = await _submitted(client, world)

    author = (await client.get(f"/me/submissions/{mid}")).json()
    sub = author["submitted"]
    assert sub["texts"][0]["title"] == "T"
    assert sub["license"]["id"] == "CC-BY-4.0"
    assert "reviewer_suggestions" not in author
    assert "cover_letter" not in sub
    assert all("email" not in c for c in sub["contributors"])

    world.current = world.editor
    staff = (await client.get(f"/journals/{world.journal.id}/submissions/{mid}")).json()
    assert staff["submitted"]["cover_letter"] == "Dear editor"
    assert staff["submitted"]["declarations"]["conflicts"] == {"none": True}
    assert [s["name"] for s in staff["reviewer_suggestions"]] == ["Dr Rev"]
    assert staff["submitted"]["contributors"][1]["email"] == "coauthor@example.org"
    assert staff["submitted"]["contributors"][1]["linked"] is True
    assert staff["contributor_changes"] is None
    assert len(staff["files"]) == 1


async def test_linked_coauthor_opens_author_view_and_downloads(world, client):
    mid = await _submitted(client, world)
    world.current = world.coauthor
    view = (await client.get(f"/me/submissions/{mid}")).json()
    assert view["submitted"]["contributors"][1]["orcid_verified"] is True
    (f,) = view["files"]
    r = await client.get(f"/files/{f['id']}/download")
    assert r.status_code == 200, r.text

    world.current = world.stranger
    assert (await client.get(f"/me/submissions/{mid}")).status_code == 404


async def test_coauthor_and_staff_cant_open_a_draft(world, client):
    mid = await _draft(client, world)
    assert (await client.get(f"/me/submissions/{mid}")).json()["submitted"] is None
    world.current = world.editor
    r = await client.get(f"/journals/{world.journal.id}/submissions/{mid}")
    assert r.status_code == 404


# ── Withdrawal ──────────────────────────────────────────────────────────────


async def test_withdraw_from_draft_and_submitted(world, client, db_session):
    draft = await _draft(client, world)
    r = await client.post(f"/manuscripts/{draft}/withdraw", json={"reason": "No"})
    assert r.status_code == 200, r.text
    assert r.json()["editorial_state"] == "WITHDRAWN"

    mid = await _submitted(client, world)
    world.current = world.coauthor  # only the submitter
    r = await client.post(f"/manuscripts/{mid}/withdraw", json={"reason": "x"})
    assert r.status_code == 404
    world.current = world.author
    r = await client.post(f"/manuscripts/{mid}/withdraw", json={"reason": ""})
    assert r.status_code == 422
    r = await client.post(
        f"/manuscripts/{mid}/withdraw", json={"reason": "Found an error"}
    )
    assert r.status_code == 200

    events = (
        await db_session.execute(
            select(DomainEvent).where(
                DomainEvent.manuscript_id == uuid.UUID(mid),
                DomainEvent.type == "submissions.manuscript.withdrawn",
            )
        )
    ).scalars()
    assert len(list(events)) == 1

    world.current = world.editor
    staff = (await client.get(f"/journals/{world.journal.id}/submissions/{mid}")).json()
    assert staff["withdrawal_reason"] == "Found an error"
    assert staff["withdrawn_at"]


@pytest.mark.parametrize(
    "state",
    [
        "WITHDRAWN",
        "ACCEPTED",
        "REJECTED",
        "DESK_REJECTED",
        # M2: no withdrawal after acceptance (editorial-workflow M2 delta 3)
        "IN_COPYEDIT",
        "IN_PRODUCTION",
        "SCHEDULED",
        "PUBLISHED",
    ],
)
async def test_withdraw_refused_from_a_final_state(world, client, db_session, state):
    mid = await _submitted(client, world)
    m = await db_session.get(Manuscript, uuid.UUID(mid))
    m.editorial_state = state
    await db_session.commit()
    r = await client.post(f"/manuscripts/{mid}/withdraw", json={"reason": "x"})
    assert r.status_code == 409


async def test_a_submitted_manuscript_cant_be_deleted(world, client):
    mid = await _submitted(client, world)
    assert (await client.delete(f"/manuscripts/{mid}")).status_code == 409


# ── Revisions ───────────────────────────────────────────────────────────────


async def test_open_revision_creates_a_draft_version(world, client, db_session):
    mid = await _submitted(client, world)
    version = await _request_revision(db_session, mid)
    assert version.number == 2 and version.submitted_at is None

    draft = (await client.get(f"/manuscripts/{mid}/draft")).json()
    assert draft["version_number"] == 2
    assert draft["texts"][0]["title"] == "T"
    assert len(draft["contributors"]) == 2
    assert draft["declarations"]["conflicts"] == {"none": True}
    assert draft["files"] == []

    opened = (
        await db_session.execute(
            select(DomainEvent).where(DomainEvent.type == "submissions.version.opened")
        )
    ).scalar_one()
    assert opened.payload["number"] == 2

    m = await db_session.get(Manuscript, uuid.UUID(mid))
    with pytest.raises(Exception) as exc:
        await revision.open_revision(db_session, m, Actor.system())
    assert exc.value.status_code == 409


async def test_revision_needs_a_response_to_reviewers(world, client, db_session):
    first = await _draft(client, world)
    r = await client.put(
        f"/manuscripts/{first}/response-to-reviewers",
        json={"response_to_reviewers": "x"},
    )
    assert r.status_code == 422  # version 1 has no reviewers to answer

    mid = await _submitted(client, world)
    await _request_revision(db_session, mid)
    await _upload(client, mid)
    r = await _submit(client, mid)
    assert r.status_code == 422
    assert "response-to-reviewers" in {e["check"] for e in r.json()["detail"]["errors"]}

    r = await client.put(
        f"/manuscripts/{mid}/response-to-reviewers",
        json={"response_to_reviewers": "We fixed it"},
    )
    assert r.status_code == 200
    assert (await client.get(f"/manuscripts/{mid}/draft")).json()[
        "response_to_reviewers"
    ] == "We fixed it"
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text
    assert r.json()["version_number"] == 2
    assert r.json()["display_number"] == "ECO-0001"  # the number carries over

    versions = (
        await db_session.execute(
            select(ManuscriptVersion)
            .where(ManuscriptVersion.manuscript_id == uuid.UUID(mid))
            .order_by(ManuscriptVersion.number)
        )
    ).scalars()
    v1, v2 = list(versions)
    assert v1.snapshot["response_to_reviewers"] is None
    assert v2.snapshot["response_to_reviewers"] == "We fixed it"

    world.current = world.editor
    staff = (await client.get(f"/journals/{world.journal.id}/submissions/{mid}")).json()
    assert staff["submitted"]["response_to_reviewers"] == "We fixed it"
    assert [v["number"] for v in staff["versions"]] == [1, 2]


async def test_a_response_pdf_satisfies_the_check(world, client, db_session):
    mid = await _submitted(client, world)
    await _request_revision(db_session, mid)
    await _upload(client, mid)
    await _upload(client, mid, "RESPONSE_TO_REVIEWERS")
    assert (await _submit(client, mid)).status_code == 200


async def test_staff_see_contributor_changes(world, client, db_session):
    mid = await _submitted(client, world)
    await _request_revision(db_session, mid)
    third = {"display_name": "New Person", "email": "new@example.org"}
    await client.put(
        f"/manuscripts/{mid}/contributors",
        json={"contributors": [COAUTHOR_ROW, AUTHOR_ROW, third]},
    )
    await client.put(
        f"/manuscripts/{mid}/response-to-reviewers",
        json={"response_to_reviewers": "Done"},
    )
    await _upload(client, mid)

    world.current = world.editor
    url = f"/journals/{world.journal.id}/submissions/{mid}"
    before = (await client.get(url)).json()  # the draft isn't shown to staff
    assert before["submitted"]["number"] == 1
    assert len(before["submitted"]["contributors"]) == 2

    world.current = world.author
    assert (await _submit(client, mid)).status_code == 200
    world.current = world.editor
    after = (await client.get(url)).json()
    assert after["contributor_changes"] == {
        "added": ["New Person"],
        "removed": [],
        "order_changed": True,
    }


# ── identity_strings (files R4) ────────────────────────────────────────────


async def test_identity_strings(world, client, db_session):
    mid = await _submitted(client, world)
    m = await db_session.get(Manuscript, uuid.UUID(mid))
    found = {(i.kind, i.value) for i in await views.identity_strings(db_session, m)}
    assert {
        ("NAME", "Author"),
        ("NAME", "Coauthor"),
        ("NAME", "Co Author"),
        ("EMAIL", "author@example.org"),
        ("EMAIL", "coauthor@example.org"),
        ("ORCID", ORCID),
        ("AFFILIATION", "Uni A"),
        ("AFFILIATION", "Uni B"),
    } <= found
