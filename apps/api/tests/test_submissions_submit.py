"""
Submit (SPEC-submissions R7, task S5; criteria 1–4 and 6): the verified-email
gate, every failed check in one 422, and what a successful submit does in one
transaction. Real database (create_all); object storage is faked.
"""

import asyncio
import uuid

import fitz
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.files.types import DOCX
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.contributor import Contributor
from app.models.file import File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.services.storage_service import StorageService
from app.submissions import submit as submit_module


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

    w.author = user("author")
    w.coauthor = user("coauthor", orcid_id=ORCID)
    w.editor, w.manager = user("editor"), user("manager")
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        default_license="CC-BY-4.0",
    )
    db_session.add_all([w.author, w.coauthor, w.editor, w.manager, w.journal])
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(
                user_id=w.editor.id,
                journal_id=w.journal.id,
                role=RoleEnum.EDITOR_IN_CHIEF,
            ),
            JournalMembership(
                user_id=w.manager.id,
                journal_id=w.journal.id,
                role=RoleEnum.JOURNAL_MANAGER,
            ),
        ]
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


async def _ready(client, world, components=("MANUSCRIPT",)):
    """A draft that passes every check."""
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    await client.put(
        f"/manuscripts/{mid}/texts/en", json={"title": "T", "abstract": "A"}
    )
    await client.put(
        f"/manuscripts/{mid}/declarations",
        json={"declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}},
    )
    for c in components:
        await _upload(client, mid, c)
    return mid


async def _submit(client, mid, agreed=True):
    return await client.post(
        f"/manuscripts/{mid}/submit", json={"license_agreed": agreed}
    )


# ── Criterion 1: verified email ────────────────────────────────────────────


async def test_unverified_gets_403_then_submits_after_verifying(
    world, client, db_session
):
    mid = await _ready(client, world)
    world.author.is_verified = False
    await db_session.commit()
    r = await _submit(client, mid)
    assert r.status_code == 403
    assert r.json()["detail"]["type"].endswith("/email-not-verified")

    world.author.is_verified = True
    await db_session.commit()
    assert (await _submit(client, mid)).status_code == 200


# ── Criteria 2 and 3: the checks ──────────────────────────────────────────


async def test_double_blind_needs_blinded_manuscript_and_title_page(
    world, client, db_session
):
    world.journal.blind_mode = BlindMode.DOUBLE_BLIND
    await db_session.commit()
    mid = await _ready(client, world)
    r = await _submit(client, mid)
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["detail"]["errors"]} == {
        "files.BLINDED_MANUSCRIPT",
        "files.TITLE_PAGE",
    }
    await _upload(client, mid, "BLINDED_MANUSCRIPT")
    await _upload(client, mid, "TITLE_PAGE")
    assert (await _submit(client, mid)).status_code == 200


async def test_single_blind_docx_needs_a_review_pdf(world, client, db_session):
    mid = await _ready(client, world, components=())
    version = (
        await db_session.execute(
            select(ManuscriptVersion).where(
                ManuscriptVersion.manuscript_id == uuid.UUID(mid)
            )
        )
    ).scalar_one()
    db_session.add(
        File(
            manuscript_id=uuid.UUID(mid),
            version_id=version.id,
            stage=FileStage.SUBMISSION,
            component=FileComponent.MANUSCRIPT,
            storage_key="k",
            original_filename="paper.docx",
            media_type=DOCX,
        )
    )
    await db_session.commit()
    r = await _submit(client, mid)
    assert [e["field"] for e in r.json()["detail"]["errors"]] == ["files.MANUSCRIPT"]
    await _upload(client, mid)
    assert (await _submit(client, mid)).status_code == 200


async def test_every_missing_thing_in_one_422(world, client):
    mid = (await client.post(f"/journals/{world.journal.id}/manuscripts")).json()["id"]
    await client.put(
        f"/manuscripts/{mid}/contributors",
        json={"contributors": [{"display_name": "Nobody"}]},
    )
    r = await _submit(client, mid, agreed=False)
    assert r.status_code == 422
    assert r.json()["detail"]["type"].endswith("/submission-incomplete")
    assert [e["check"] for e in r.json()["detail"]["errors"]] == [
        "files",
        "texts",
        "texts",
        "corresponding-author",
        "declarations",
        "declarations",
        "license",
    ]


# ── Criterion 4 and R7: what a submit does ────────────────────────────────


async def test_submit_freezes_numbers_and_notifies(world, client, db_session):
    mid = await _ready(client, world)
    r = await _submit(client, mid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["number"], body["display_number"], body["editorial_state"]) == (
        1,
        "ECO-0001",
        "SUBMITTED",
    )

    m = await db_session.get(Manuscript, uuid.UUID(mid), populate_existing=True)
    assert m.license_id == "CC-BY-4.0"
    version = (
        await db_session.execute(
            select(ManuscriptVersion)
            .where(ManuscriptVersion.manuscript_id == m.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    snap = version.snapshot
    assert snap["texts"] == [
        {
            "language": "en",
            "title": "T",
            "abstract": "A",
            "keywords": None,
            # submissions M2 delta 1 (PB8)
            "machine_translated": False,
            "ai_run_id": None,
            "approved_at": None,
        }
    ]
    assert snap["contributors"][0]["display_name"] == "Author"
    assert snap["license"]["url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert snap["license"]["agreed_by"] == str(world.author.id)

    # Frozen: no more edits or files, and a second submit is refused
    r = await client.put(f"/manuscripts/{mid}/texts/en", json={"title": "Changed"})
    assert r.status_code == 409
    r = await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUPPLEMENT"},
        files={"file": ("s.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 409
    assert (await _submit(client, mid)).status_code == 409

    member = await db_session.execute(
        select(JournalMembership).where(
            JournalMembership.user_id == world.author.id,
            JournalMembership.role == RoleEnum.AUTHOR,
        )
    )
    assert member.scalar_one().journal_id == world.journal.id

    events = await db_session.execute(
        select(DomainEvent.type, DomainEvent.payload).where(
            DomainEvent.type == "submissions.manuscript.submitted"
        )
    )
    [(_, payload)] = events.all()
    assert payload == {"version_id": str(version.id), "number": 1}

    notes = await db_session.execute(
        select(Notification.type, Notification.recipient_email)
    )
    assert sorted(notes.all()) == [
        ("submissions.new_submission", "editor@example.org"),
        ("submissions.new_submission", "manager@example.org"),
        ("submissions.receipt", "author@example.org"),
    ]


async def test_numbers_count_up_per_journal(world, client):
    first, second = await _ready(client, world), await _ready(client, world)
    assert (await _submit(client, second)).json()["display_number"] == "ECO-0001"
    assert (await _submit(client, first)).json()["display_number"] == "ECO-0002"


async def test_parallel_submits_get_different_numbers(world, client, db_session):
    mids = [uuid.UUID(await _ready(client, world)) for _ in range(2)]
    make = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async def one(mid):
        async with make() as db:
            user = await db.get(User, world.author.id)
            m, _, _ = await submit_module.submit(db, mid, user, license_agreed=True)
            return m.number

    assert sorted(await asyncio.gather(*(one(mid) for mid in mids))) == [1, 2]


# ── Criterion 6 and R4: linking and ORCID verification ────────────────────


async def test_linking_and_orcid_verification(world, client, db_session):
    mid = await _ready(client, world)
    await client.put(
        f"/manuscripts/{mid}/contributors",
        json={
            "contributors": [
                {
                    "display_name": "Author",
                    "email": "author@example.org",
                    "is_corresponding": True,
                },
                {
                    "display_name": "Co",
                    "email": "CoAuthor@Example.org",
                    "orcid_ref": ORCID,
                },
                {
                    "display_name": "Typed",
                    "email": "nobody@example.org",
                    "orcid_ref": ORCID,
                },
            ]
        },
    )
    assert (await _submit(client, mid)).status_code == 200

    rows = await db_session.execute(
        select(
            Contributor.display_name, Contributor.user_id, Contributor.orcid_verified
        )
        .where(Contributor.manuscript_id == uuid.UUID(mid))
        .order_by(Contributor.position)
        .execution_options(populate_existing=True)
    )
    assert rows.all() == [
        ("Author", world.author.id, False),
        ("Co", world.coauthor.id, True),
        ("Typed", None, False),
    ]
    receipts = await db_session.execute(
        select(Notification.recipient_email).where(
            Notification.type == "submissions.receipt"
        )
    )
    assert sorted(receipts.scalars()) == ["author@example.org", "coauthor@example.org"]


async def test_an_unverified_account_is_not_linked(world, client, db_session):
    world.coauthor.is_verified = False
    await db_session.commit()
    mid = await _ready(client, world)
    await client.put(
        f"/manuscripts/{mid}/contributors",
        json={
            "contributors": [
                {
                    "display_name": "Author",
                    "email": "author@example.org",
                    "is_corresponding": True,
                },
                {
                    "display_name": "Co",
                    "email": "coauthor@example.org",
                    "orcid_ref": ORCID,
                },
            ]
        },
    )
    assert (await _submit(client, mid)).status_code == 200
    co = (
        await db_session.execute(
            select(Contributor)
            .where(
                Contributor.manuscript_id == uuid.UUID(mid), Contributor.position == 2
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (co.user_id, co.orcid_verified) == (None, False)


async def test_closed_after_drafting_is_refused(world, client, db_session):
    mid = await _ready(client, world)
    world.journal.open_for_submissions = False
    await db_session.commit()
    r = await _submit(client, mid)
    assert [e["check"] for e in r.json()["detail"]["errors"]] == ["journal-open"]


async def test_the_draft_contributor_is_linked_by_default(world, client, db_session):
    """The submitter row from R1 keeps its link through a submit."""
    mid = await _ready(client, world)
    assert (await _submit(client, mid)).status_code == 200
    me = (
        await db_session.execute(
            select(Contributor).where(Contributor.manuscript_id == uuid.UUID(mid))
        )
    ).scalar_one()
    assert me.user_id == world.author.id


# ── The same paper twice at once ──────────────────────────────────────────


async def test_two_submits_of_one_draft_submit_it_once(world, client, db_session):
    mid = uuid.UUID(await _ready(client, world))
    make = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with make() as first, make() as second:
        # Loaded before the first commits, and held as the request holds them
        seen = await second.get(Manuscript, mid)
        version = await submit_module.service.current_version(second, seen)
        await submit_module.submit(
            first, mid, await first.get(User, world.author.id), license_agreed=True
        )
        with pytest.raises(HTTPException) as refused:
            await submit_module.submit(
                second,
                mid,
                await second.get(User, world.author.id),
                license_agreed=True,
            )
    assert refused.value.status_code == 409
    assert version.number == 1
    m = await db_session.get(Manuscript, mid, populate_existing=True)
    assert (m.editorial_state, m.number) == ("SUBMITTED", 1)
    receipts = await db_session.execute(
        select(Notification).where(Notification.type == "submissions.receipt")
    )
    assert len(receipts.all()) == 1
