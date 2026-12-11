"""
A journal connected to the fake ARN, with a manuscript in review, for the
pool connector's tests (tasks/pool-connector PC3 on). Not a test module:
test files build it in their own fixtures.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models.contributor import Contributor, ContributorAffiliation
from app.models.editor_assignment import EditorAssignment
from app.models.file import AnonStatus, File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.pool import PoolSettings
from app.models.user import User
from app.pool_connector import connections

from .fake_arn import BASE_URL, FakeArn

NOW = datetime.now(UTC)


class World:
    pass


async def build(
    db: AsyncSession,
    *,
    journal_name: str = "Journal of Ecology",
    author_name: str = "Ada Author",
    author_email: str = "author@example.org",
    author_orcid: str | None = None,
    affiliation: str = "University of Somewhere",
    title: str = "On Engines",
    blind_mode: BlindMode = BlindMode.DOUBLE_BLIND,
) -> World:
    """The world; the journal is connected to `w.arn` but nothing is wired
    yet (use fake_arn.wired)."""
    w = World()
    # Several worlds can share one database (two journals on one install)
    tag = "" if await db.get(PoolSettings, 1) is None else uuid.uuid4().hex[:6]

    def user(name: str) -> User:
        return User(
            email=f"{name}{tag}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    w.author, w.editor, w.eic, w.other_editor, w.manager = (
        user("author"),
        user("editor"),
        user("eic"),
        user("othereditor"),
        user("manager"),
    )
    w.journal = Journal(
        name=journal_name,
        short_name=f"j{uuid.uuid4().hex[:6]}",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=blind_mode,
        review_days=21,
    )
    db.add_all([w.author, w.editor, w.eic, w.other_editor, w.manager, w.journal])
    await db.flush()
    for u, role in (
        (w.editor, RoleEnum.ASSOCIATE_EDITOR),
        (w.other_editor, RoleEnum.ASSOCIATE_EDITOR),
        (w.eic, RoleEnum.EDITOR_IN_CHIEF),
        (w.manager, RoleEnum.JOURNAL_MANAGER),
    ):
        db.add(JournalMembership(user_id=u.id, journal_id=w.journal.id, role=role))
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="DESK_REVIEW",
        number=1,
        file_path="",
        original_filename="",
    )
    db.add(w.m)
    await db.flush()
    v = ManuscriptVersion(manuscript_id=w.m.id, number=1, submitted_at=NOW)
    db.add(v)
    await db.flush()
    for component in (FileComponent.MANUSCRIPT, FileComponent.BLINDED_MANUSCRIPT):
        db.add(
            File(
                manuscript_id=w.m.id,
                version_id=v.id,
                stage=FileStage.SUBMISSION,
                component=component,
                storage_key=f"k-{component.value}",
                original_filename="m.pdf",
                media_type="application/pdf",
            )
        )
    contributor = Contributor(
        manuscript_id=w.m.id,
        position=1,
        display_name=author_name,
        email=author_email,
        orcid_id=author_orcid,
        user_id=w.author.id,
        is_corresponding=True,
    )
    db.add_all(
        [
            ManuscriptText(
                manuscript_id=w.m.id,
                language="en",
                title=title,
                abstract="We study engines.",
            ),
            contributor,
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
            ),
        ]
    )
    if not tag:
        db.add(PoolSettings(id=1, arn_base_url=BASE_URL))
    await db.flush()
    db.add(
        ContributorAffiliation(
            contributor_id=contributor.id, position=1, name=affiliation
        )
    )

    w.arn = FakeArn()
    w.arn_journal = w.arn.add_journal("account-a", journal_name, "ID")
    await connections.connect(
        db,
        w.journal.id,
        key=w.arn_journal.key,
        webhook_secret=w.arn_journal.webhook_secret,
        user_id=w.manager.id,
    )
    await db.commit()
    w.current = w.editor
    return w


async def client_for(w: World, db: AsyncSession) -> AsyncClient:
    app = create_app()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: w.current
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def open_round(w: World, client: AsyncClient, db: AsyncSession) -> dict:
    """Round 1, with its review copy confirmed (a double-blind journal needs
    that before any reviewer, from the pool or not)."""
    response = await client.post(f"/manuscripts/{w.m.id}/rounds")
    assert response.status_code == 201, response.text
    body = response.json()
    if body["review_copy_file_id"]:
        copy = await db.get(File, uuid.UUID(body["review_copy_file_id"]))
        copy.anon_status, copy.confirmed_at = AnonStatus.CLEAN, NOW
        await db.commit()
    return body
