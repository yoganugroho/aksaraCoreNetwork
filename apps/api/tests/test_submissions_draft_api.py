"""
Submission drafts (SPEC-submissions R1–R6, task S4): starting a draft, each
wizard step's endpoint, who may reach a draft, draft files, and the hooks
into files (linked contributors) and the gateway (consent). Real database
(create_all); object storage is faked.
"""

import uuid

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai_gateway import policy
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.files.access import ViewerRole, viewer_role
from app.main import create_app
from app.models import DomainEvent
from app.models.contributor import Contributor
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.services.storage_service import StorageService


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A manuscript")
    return doc.tobytes()


PDF = _pdf()


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    puts = {}

    def fake_init(self):
        self.bucket = "test"

    def fake_upload(self, key, file_obj, content_type):
        puts[key] = file_obj.read()
        return key

    monkeypatch.setattr(StorageService, "__init__", fake_init)
    monkeypatch.setattr(StorageService, "upload", fake_upload)
    return puts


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
            **kw,
        )

    w.author = user("author", orcid_id="0000-0002-1825-0097")
    w.coauthor, w.editor, w.stranger = (
        user("coauthor"),
        user("editor"),
        user("stranger"),
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        other_languages=["id"],
        open_for_submissions=True,
        blind_mode=BlindMode.DOUBLE_BLIND,
    )
    w.closed = Journal(name="Closed", short_name="closed", primary_language="en")
    db_session.add_all(
        [w.author, w.coauthor, w.editor, w.stranger, w.journal, w.closed]
    )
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


@pytest.fixture
async def draft(world, client):
    r = await client.post(f"/journals/{world.journal.id}/manuscripts")
    assert r.status_code == 201, r.text
    return r.json()


def _fields(r):
    return {e["field"] for e in r.json()["detail"]["errors"]}


async def _event_types(db_session):
    rows = await db_session.execute(
        select(DomainEvent.type)
        .where(DomainEvent.type.like("submissions.%"))
        .order_by(DomainEvent.seq)
    )
    return list(rows.scalars())


# ── R1: starting, reaching and deleting a draft ───────────────────────────


async def test_start_a_draft(world, draft, db_session):
    assert draft["editorial_state"] == "DRAFT"
    assert draft["version_number"] == 1
    [me] = draft["contributors"]
    assert (me["display_name"], me["email"], me["is_corresponding"], me["linked"]) == (
        "Author",
        "author@example.org",
        True,
        True,
    )
    assert me["orcid_id"] == "0000-0002-1825-0097" and me["orcid_verified"]
    assert await _event_types(db_session) == ["submissions.manuscript.created"]


async def test_a_closed_journal_takes_no_drafts(world, client):
    r = await client.post(f"/journals/{world.closed.id}/manuscripts")
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/journal-closed")
    r = await client.post(f"/journals/{uuid.uuid4()}/manuscripts")
    assert r.status_code == 404


@pytest.mark.parametrize("who", ["stranger", "editor"])
async def test_only_the_submitter_reaches_a_draft(world, client, draft, who):
    world.current = getattr(world, who)
    mid = draft["id"]
    assert (await client.get(f"/manuscripts/{mid}/draft")).status_code == 404
    r = await client.put(f"/manuscripts/{mid}/texts/en", json={"title": "Mine now"})
    assert r.status_code == 404
    assert (await client.delete(f"/manuscripts/{mid}")).status_code == 404


async def test_resume_returns_everything_entered(world, client, draft):
    mid = draft["id"]
    await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": "T", "abstract": "A"}
    )
    await client.put(
        f"/manuscripts/{mid}/references", json={"references": ["Ref 1", " "]}
    )
    await client.put(
        f"/manuscripts/{mid}/cover-letter", json={"cover_letter": "Dear editor"}
    )
    r = await client.get(f"/manuscripts/{mid}/draft")
    body = r.json()
    assert body["texts"] == [
        {
            "language": "en",
            "title": "T",
            "abstract": "A",
            "keywords": None,
            # machine-translation flags (PB8), output only
            "machine_translated": False,
            "approved_at": None,
        }
    ]
    assert body["reference_list"] == ["Ref 1"]
    assert body["cover_letter"] == "Dear editor"


async def test_delete_a_draft(world, client, draft, db_session):
    assert (await client.delete(f"/manuscripts/{draft['id']}")).status_code == 204
    assert await db_session.get(Manuscript, uuid.UUID(draft["id"])) is None


async def test_a_submitted_version_is_not_a_draft(world, client, draft, db_session):
    version = (
        await db_session.execute(
            select(ManuscriptVersion).where(
                ManuscriptVersion.manuscript_id == uuid.UUID(draft["id"])
            )
        )
    ).scalar_one()
    from datetime import UTC, datetime

    version.submitted_at = datetime.now(UTC)
    await db_session.commit()
    r = await client.put(f"/manuscripts/{draft['id']}/texts/en", json={"title": "Late"})
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/not-a-draft")
    assert (await client.delete(f"/manuscripts/{draft['id']}")).status_code == 409


# ── R3: details ───────────────────────────────────────────────────────────


async def test_texts_per_language(world, client, draft):
    mid = draft["id"]
    r = await client.put(
        f"/manuscripts/{mid}/texts/id",
        json={"title": " Judul ", "keywords": [" a ", "b"]},
    )
    assert r.status_code == 200
    assert r.json() == {
        "language": "id",
        "title": "Judul",
        "abstract": None,
        "keywords": ["a", "b"],
        # machine-translation flags (PB8), output only
        "machine_translated": False,
        "approved_at": None,
    }
    # PUT replaces the row
    r = await client.put(f"/manuscripts/{mid}/texts/id", json={"abstract": "Abstrak"})
    assert r.json()["title"] is None
    assert (await client.delete(f"/manuscripts/{mid}/texts/id")).status_code == 204
    assert (await client.get(f"/manuscripts/{mid}/draft")).json()["texts"] == []


async def test_text_validation(world, client, draft):
    mid = draft["id"]
    r = await client.put(f"/manuscripts/{mid}/texts/fr", json={"title": "Titre"})
    assert r.status_code == 422 and _fields(r) == {"language"}
    r = await client.put(
        f"/manuscripts/{mid}/texts/en",
        json={"title": "x" * 501, "abstract": " ", "keywords": ["k"] * 11},
    )
    assert _fields(r) == {"title", "abstract", "keywords"}


async def test_references_limits(world, client, draft):
    r = await client.put(
        f"/manuscripts/{draft['id']}/references",
        json={"references": ["ok", "x" * 2001]},
    )
    assert r.status_code == 422 and _fields(r) == {"references.1"}


# ── R4: contributors ──────────────────────────────────────────────────────

ADA = {
    "given_name": "Ada",
    "family_name": "Lovelace",
    "display_name": "Ada Lovelace",
    "email": "ada@example.org",
    "orcid_ref": "https://orcid.org/0000-0002-1825-0097",
    "credit_roles": ["software", "methodology", "software"],
    "is_corresponding": True,
    "affiliations": [{"name": "Caltech", "ror_id": "https://ror.org/05dxps055"}],
}


async def test_replace_contributors_in_order(world, client, draft, db_session):
    mid = draft["id"]
    r = await client.put(
        f"/manuscripts/{mid}/contributors",
        json={"contributors": [{"display_name": "Charles Babbage"}, ADA]},
    )
    assert r.status_code == 200, r.text
    first, second = r.json()
    assert (first["position"], first["display_name"]) == (1, "Charles Babbage")
    assert second["orcid_id"] == "0000-0002-1825-0097"
    assert not second["orcid_verified"]  # typed: unverified until S5 links accounts
    assert second["credit_roles"] == ["software", "methodology"]
    assert second["affiliations"] == [{"name": "Caltech", "ror_id": "05dxps055"}]
    assert (await _event_types(db_session))[-1] == "submissions.contributors.changed"


async def test_contributor_validation(world, client, draft):
    bad = {
        **ADA,
        "orcid_ref": "0000-0002-1825-0098",
        "credit_roles": ["coffee"],
        "affiliations": [{"name": "X", "ror_id": "05dxps056"}],
    }
    r = await client.put(
        f"/manuscripts/{draft['id']}/contributors",
        json={"contributors": [bad, {**ADA, "display_name": " "}]},
    )
    assert r.status_code == 422
    assert _fields(r) == {
        "contributors.0.orcid_id",
        "contributors.0.credit_roles",
        "contributors.0.affiliations.0.ror_id",
        "contributors.1.display_name",
        "contributors",  # two corresponding authors
    }


async def test_a_linked_contributor_gets_the_author_view_even_as_staff(
    world, draft, db_session
):
    m = await db_session.get(Manuscript, uuid.UUID(draft["id"]))
    assert await viewer_role(db_session, world.editor, m) == ViewerRole.STAFF
    db_session.add(
        Contributor(
            manuscript_id=m.id,
            position=2,
            display_name="Editor",
            user_id=world.editor.id,
        )
    )
    await db_session.commit()
    assert await viewer_role(db_session, world.editor, m) == ViewerRole.AUTHOR
    assert await viewer_role(db_session, world.stranger, m) is None


# ── R6: declarations and consent ──────────────────────────────────────────


async def test_declarations(world, client, draft):
    mid = draft["id"]
    r = await client.put(
        f"/manuscripts/{mid}/declarations",
        json={
            "declarations": {
                "ai_use": {"used": False},
                "conflicts": {"none": True},
                "ethics": None,
            }
        },
    )
    assert r.json() == {
        "declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}
    }
    r = await client.put(
        f"/manuscripts/{mid}/declarations",
        json={"declarations": {"ai_use": {}, "x": 1}},
    )
    assert r.status_code == 422 and _fields(r) == {
        "declarations.ai_use",
        "declarations.x",
    }


async def test_consent_only_when_the_journal_asks(world, client, draft, db_session):
    mid = draft["id"]
    r = await client.post(f"/manuscripts/{mid}/consent")
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/consent-not-asked"
    )

    world.journal.author_consent_required = True
    await db_session.commit()
    assert (await client.post(f"/manuscripts/{mid}/consent")).status_code == 200

    # The gateway's rule 6 reads it; test_submissions_extraction runs that rule.
    assert policy.author_consented.__module__ == "app.submissions.hooks"


# ── Suggested and excluded reviewers ──────────────────────────────────────


async def test_reviewer_suggestions_follow_the_toggle(world, client, draft, db_session):
    mid = draft["id"]
    body = {
        "reviewer_suggestions": [
            {"kind": "SUGGESTED", "name": "Grace Hopper", "email": "grace@example.org"},
            {"kind": "EXCLUDED", "name": "Rival", "reason": "Competing group"},
        ]
    }
    r = await client.put(f"/manuscripts/{mid}/reviewer-suggestions", json=body)
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/suggestions-off"
    )

    world.journal.allow_suggested_reviewers = True
    await db_session.commit()
    r = await client.put(f"/manuscripts/{mid}/reviewer-suggestions", json=body)
    assert r.status_code == 200
    assert [s["kind"] for s in r.json()] == ["SUGGESTED", "EXCLUDED"]


# ── R2: draft files ───────────────────────────────────────────────────────


async def test_upload_and_remove_a_draft_file(world, client, draft, storage):
    mid = draft["id"]
    r = await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUBMISSION", "component": "BLINDED_MANUSCRIPT"},
        files={"file": ("blinded.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    file = r.json()
    assert (
        file["component"] == "BLINDED_MANUSCRIPT"
        and file["original_filename"] == "blinded.pdf"
    )
    assert any(k.startswith(f"journals/{world.journal.id}/") for k in storage)
    assert [
        f["id"] for f in (await client.get(f"/manuscripts/{mid}/draft")).json()["files"]
    ] == [file["id"]]
    assert (
        await client.delete(f"/manuscripts/{mid}/files/{file['id']}")
    ).status_code == 204
    assert (await client.get(f"/manuscripts/{mid}/draft")).json()["files"] == []


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"stage": "SUBMISSION"}, "component"),
        ({"stage": "SUPPLEMENT", "component": "MANUSCRIPT"}, "component"),
        ({"stage": "REVIEW_ATTACHMENT"}, "stage"),
        ({"stage": "SUBMISSION", "component": "RESPONSE_TO_REVIEWERS"}, "component"),
    ],
)
async def test_draft_file_rules(world, client, draft, data, field):
    r = await client.post(
        f"/manuscripts/{draft['id']}/files",
        data=data,
        files={"file": ("f.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 422 and _fields(r) == {field}


async def test_another_drafts_file_cant_be_removed(world, client, draft):
    other = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()
    r = await client.post(
        f"/manuscripts/{other['id']}/files",
        data={"stage": "SUBMISSION", "component": "MANUSCRIPT"},
        files={"file": ("m.pdf", PDF, "application/pdf")},
    )
    r = await client.delete(f"/manuscripts/{draft['id']}/files/{r.json()['id']}")
    assert r.status_code == 404


# ── For the web wizard (task S10) ─────────────────────────────────────────


async def test_start_from_the_journal_short_name(world, client):
    r = await client.post("/submissions/drafts", json={"short_name": "eco"})
    assert r.status_code == 201, r.text
    assert r.json()["journal_id"] == str(world.journal.id)
    r = await client.post("/submissions/drafts", json={"short_name": "nope"})
    assert r.status_code == 404
    r = await client.post("/submissions/drafts", json={"short_name": "closed"})
    assert r.status_code == 422


async def test_the_draft_carries_what_the_wizard_needs(
    world, client, draft, db_session, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "feature_ai_reviewer", True)  # also under test-api-ai-off
    journal = draft["journal"]
    assert journal["short_name"] == "eco" and journal["blind_mode"] == "DOUBLE_BLIND"
    assert (journal["primary_language"], journal["other_languages"]) == ("en", ["id"])
    assert journal["extraction_allowed"] is False
    assert journal["ai_policy"]  # the plain-words summary

    world.journal.ai_enabled = True
    world.journal.allowed_assistants = ["METADATA_EXTRACTION"]
    world.journal.ai_local_only = True
    await db_session.commit()
    again = (await client.get(f"/manuscripts/{draft['id']}/draft")).json()["journal"]
    assert again["extraction_allowed"] is True
