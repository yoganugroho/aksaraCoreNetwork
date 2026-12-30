"""
The demo sandbox (docs/design/demo-mode.md §4, §5.4): three demo accounts, a
sample author, and the sample journal with something on every screen.

Rows are written directly, not through the services: the services pick their
own ids, and the users and journal need the fixed ids in app.demo.accounts.
The database constraints still apply. No events are emitted, so seeding sends
no notifications.

Idempotent: missing users and memberships are added, and the journal's
content is written only when the journal itself is missing.
"""

from __future__ import annotations

import io
import json
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.demo.accounts import (
    _NAMESPACE,
    ACCOUNTS,
    DEMO_JOURNAL_ID,
    SAMPLE_JOURNAL_SHORT_NAME,
)
from app.journal_setup.branding import process_image
from app.models import JournalMembership, User
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.models.contributor import Contributor
from app.models.decision import Decision
from app.models.domain_event import ActorType
from app.models.file import File, FileComponent, FileStage
from app.models.journal import Journal, SiteTemplate
from app.models.journal_membership import RoleEnum
from app.models.journal_site import AssetKind, JournalAsset
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleGalley,
    ArticleText,
    Issue,
)
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.submission_counter import SubmissionCounter

# Not a demo login: the author of the manuscript the demo user reviews (a
# researcher never reviews their own paper).
SAMPLE_AUTHOR_ID = uuid.uuid5(_NAMESPACE, "user:sample-author")
SAMPLE_AUTHOR_EMAIL = "amara.okafor@demo.aksara.science"

ADMIN = ACCOUNTS["admin"].user_id
MANAGER = ACCOUNTS["journal_manager"].user_id
RESEARCHER = ACCOUNTS["user"].user_id

PDF = "application/pdf"
IMAGES = Path(__file__).with_name("images")


def sample_pdf(title: str) -> bytes:
    """A one-page PDF with the title, so galleys and submissions open."""
    import fitz  # pymupdf

    doc = fitz.open()
    page = doc.new_page()
    page.insert_textbox(fitz.Rect(72, 72, 523, 300), title, fontsize=18)
    page.insert_text(
        (72, 340), "Sample content for the Aksara Core Network demo.", fontsize=11
    )
    data = doc.tobytes()
    doc.close()
    return data


# ── People ──────────────────────────────────────────────────────────────────


async def _ensure_user(
    db: AsyncSession, user_id: uuid.UUID, email: str, full_name: str
) -> None:
    if await db.get(User, user_id) is not None:
        return
    db.add(
        User(
            id=user_id,
            email=email,
            # Nobody knows it: visitors sign in through POST /auth/demo/login.
            hashed_password=hash_password(secrets.token_urlsafe(32)),
            full_name=full_name,
            affiliation="Aksara Demo University",
            is_verified=True,
            is_active=True,
        )
    )


async def _ensure_role(
    db: AsyncSession, user_id: uuid.UUID, journal_id: uuid.UUID | None, role: RoleEnum
) -> None:
    found = await db.execute(
        select(JournalMembership.id).where(
            JournalMembership.user_id == user_id,
            JournalMembership.journal_id.is_(None)
            if journal_id is None
            else JournalMembership.journal_id == journal_id,
            JournalMembership.role == role,
        )
    )
    if found.first() is None:
        db.add(JournalMembership(user_id=user_id, journal_id=journal_id, role=role))


# ── Files ───────────────────────────────────────────────────────────────────


def _upload(storage, key: str, title: str) -> int:
    data = sample_pdf(title)
    storage.upload(key, io.BytesIO(data), PDF)
    return len(data)


def _submission_file(
    storage, m: Manuscript, v: ManuscriptVersion, title: str, now: datetime
) -> File:
    file_id = uuid.uuid4()
    key = f"journals/{m.journal_id}/{file_id}"
    return File(
        id=file_id,
        manuscript_id=m.id,
        version_id=v.id,
        stage=FileStage.SUBMISSION,
        component=FileComponent.MANUSCRIPT,
        storage_key=key,
        original_filename="manuscript.pdf",
        size_bytes=_upload(storage, key, title),
        media_type=PDF,
        uploaded_by=m.owner_id,
        frozen_at=now,
    )


# ── Manuscripts ─────────────────────────────────────────────────────────────


def _snapshot(m: Manuscript, title: str, abstract: str, author: dict) -> dict:
    """The shape app.submissions.submit freezes on a version."""
    return {
        "texts": [
            {
                "language": "en",
                "title": title,
                "abstract": abstract,
                "keywords": m.keywords or [],
                "machine_translated": False,
                "ai_run_id": None,
                "approved_at": None,
            }
        ],
        "contributors": [
            {
                "position": 1,
                "given_name": author["given"],
                "family_name": author["family"],
                "display_name": author["name"],
                "email": author["email"],
                "orcid_id": None,
                "orcid_verified": False,
                "credit_roles": [],
                "is_corresponding": True,
                "user_id": str(author["id"]),
                "affiliations": [{"name": "Aksara Demo University", "ror_id": None}],
            }
        ],
        "declarations": {},
        "references": [],
        "cover_letter": None,
        "response_to_reviewers": None,
        "license": {
            "id": "CC-BY-4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "agreed_by": str(author["id"]),
            "agreed_at": m.created_at.isoformat() if m.created_at else None,
        },
    }


async def _submitted(
    db: AsyncSession,
    storage,
    *,
    number: int,
    state: EditorialState,
    author: dict,
    title: str,
    abstract: str,
    keywords: list[str],
    submitted: datetime,
) -> tuple[Manuscript, ManuscriptVersion, File]:
    m = Manuscript(
        id=uuid.uuid4(),
        owner_id=author["id"],
        journal_id=DEMO_JOURNAL_ID,
        title=title,
        abstract=abstract,
        keywords=keywords,
        file_path="",
        original_filename="",
        number=number,
        editorial_state=state.value,
        license_id="CC-BY-4.0",
        created_at=submitted,
    )
    v = ManuscriptVersion(
        id=uuid.uuid4(), manuscript_id=m.id, number=1, submitted_at=submitted
    )
    v.snapshot = _snapshot(m, title, abstract, author)
    # No relationships tie these rows together, so parents are flushed first.
    db.add(m)
    await db.flush()
    db.add(v)
    await db.flush()
    db.add_all(
        [
            ManuscriptText(
                manuscript_id=m.id,
                language="en",
                title=title,
                abstract=abstract,
                keywords=keywords,
            ),
            Contributor(
                manuscript_id=m.id,
                position=1,
                given_name=author["given"],
                family_name=author["family"],
                display_name=author["name"],
                email=author["email"],
                is_corresponding=True,
                user_id=author["id"],
            ),
        ]
    )
    f = _submission_file(storage, m, v, title, submitted)
    db.add(f)
    await db.flush()
    return m, v, f


SUBMISSION_CHECK_FLAGS = {
    "flags": [
        {
            "group": "completeness",
            "message": "The data availability statement doesn't say where the "
            "survey responses are deposited.",
            "evidence": "Data are available from the authors on request.",
        },
        {
            "group": "format",
            "message": "The abstract is about 320 words; the author guidelines ask "
            "for 250 at most.",
            "evidence": None,
        },
        {
            "group": "scope",
            "message": "Fits the journal's scope: open research practices in "
            "higher education.",
            "evidence": None,
        },
    ]
}


async def _pipeline(db: AsyncSession, storage, now: datetime) -> None:
    researcher = {
        "id": RESEARCHER,
        "given": "Demo",
        "family": "Researcher",
        "name": "Demo Researcher",
        "email": ACCOUNTS["user"].email,
    }
    sample_author = {
        "id": SAMPLE_AUTHOR_ID,
        "given": "Amara",
        "family": "Okafor",
        "name": "Amara Okafor",
        "email": SAMPLE_AUTHOR_EMAIL,
    }

    # 1. Desk review, with the AI submission check already run (no API key needed)
    m1, v1, f1 = await _submitted(
        db,
        storage,
        number=1,
        state=EditorialState.DESK_REVIEW,
        author=researcher,
        title="Preregistration Uptake in Graduate Theses: A Mixed-Methods Survey",
        abstract="We surveyed 412 graduate students across 9 universities about "
        "preregistering thesis research, and interviewed 24 of them.",
        keywords=["preregistration", "graduate research", "open science"],
        submitted=now - timedelta(days=2),
    )
    await db.flush()
    db.add(
        AIRun(
            assistant="SUBMISSION_CHECK",
            journal_id=DEMO_JOURNAL_ID,
            manuscript_id=m1.id,
            version_id=v1.id,
            input_file_id=f1.id,
            audience=Audience.STAFF,
            requester_type=ActorType.USER,
            requester_id=MANAGER,
            provider="demo",
            model="pre-generated sample",
            status=AIRunStatus.SUCCEEDED,
            output=json.dumps(SUBMISSION_CHECK_FLAGS),
            disposition=Disposition.PENDING,
        )
    )

    # 2. Under review, by another author; the demo user has accepted the review
    m2, v2, _ = await _submitted(
        db,
        storage,
        number=2,
        state=EditorialState.UNDER_REVIEW,
        author=sample_author,
        title="Open Peer Review Reports and Citation Impact in Ecology Journals",
        abstract="Across 3,100 articles in 14 ecology journals, we compare "
        "citation counts of papers published with and without open review reports.",
        keywords=["open peer review", "citations", "ecology"],
        submitted=now - timedelta(days=12),
    )
    rnd = ReviewRound(
        id=uuid.uuid4(),
        manuscript_id=m2.id,
        version_id=v2.id,
        number=1,
        blind_mode="DOUBLE_BLIND",
        started_by=MANAGER,
        started_at=now - timedelta(days=9),
    )
    db.add(rnd)
    await db.flush()
    db.add(
        ReviewAssignment(
            round_id=rnd.id,
            invited_email=researcher["email"],
            invited_name=researcher["name"],
            user_id=RESEARCHER,
            status=AssignmentStatus.ACCEPTED.value,
            invited_by=MANAGER,
            invited_at=now - timedelta(days=9),
            responded_at=now - timedelta(days=8),
            due_at=now + timedelta(days=12),
            editor_message="Thanks for taking this on. Please focus on the "
            "statistical model in section 3.",
        )
    )

    # 3. Accepted, waiting in the production queue
    m3, v3, _ = await _submitted(
        db,
        storage,
        number=3,
        state=EditorialState.ACCEPTED,
        author=researcher,
        title="Teaching Reproducible Workflows with Version Control: A Course Report",
        abstract="We report on three runs of a 10-week course that teaches "
        "undergraduate researchers reproducible workflows with Git.",
        keywords=["reproducibility", "teaching", "version control"],
        submitted=now - timedelta(days=60),
    )
    await db.flush()
    db.add(
        Decision(
            manuscript_id=m3.id,
            version_id=v3.id,
            kind="DECISION",
            type="ACCEPT",
            status="SENT",
            letter_text="Dear Demo Researcher,\n\nI'm pleased to accept your "
            "manuscript for publication in the Journal of Open Scholarship. "
            "It now moves to copyediting and production.\n\nBest wishes,\n"
            "Demo Journal Manager",
            created_by=MANAGER,
            sent_by=MANAGER,
            sent_at=now - timedelta(days=5),
        )
    )
    db.add(SubmissionCounter(journal_id=DEMO_JOURNAL_ID, last_number=3))


# ── The published issue ─────────────────────────────────────────────────────

PUBLISHED = [
    (
        "Who Shares Code? Software Availability in Five Years of Education Research",
        "We checked 1,240 empirical articles for links to analysis code. "
        "Availability rose from 4% to 19%, mostly in journals that ask for it.",
        ["code sharing", "education research", "open science"],
        ("Lena", "Hartmann"),
    ),
    (
        "Diamond Open Access Journals in Southeast Asia: A Census",
        "We identify 1,018 journals that charge neither readers nor authors, "
        "and describe who runs them and how they are funded.",
        ["diamond open access", "scholarly publishing", "Southeast Asia"],
        ("Rizal", "Pratama"),
    ),
]


async def _issue(db: AsyncSession, storage, now: datetime) -> None:
    published_at = now - timedelta(days=30)
    issue = Issue(
        id=uuid.uuid4(),
        journal_id=DEMO_JOURNAL_ID,
        volume=1,
        number="1",
        year=published_at.year,
        title="Inaugural Issue",
        cover_date=date(published_at.year, published_at.month, 1),
        status="PUBLISHED",
        published_at=published_at,
    )
    db.add(issue)
    await db.flush()
    for position, (title, abstract, keywords, (given, family)) in enumerate(PUBLISHED):
        article = Article(
            id=uuid.uuid4(),
            journal_id=DEMO_JOURNAL_ID,
            issue_id=issue.id,
            source="MANUAL",
            status="PUBLISHED",
            position=position,
            article_type="Research article",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            published_at=published_at,
        )
        db.add(article)
        await db.flush()
        file_id = uuid.uuid4()
        key = f"journals/{DEMO_JOURNAL_ID}/{file_id}"
        db.add(
            File(
                id=file_id,
                article_id=article.id,
                stage=FileStage.GALLEY,
                storage_key=key,
                original_filename="article.pdf",
                size_bytes=_upload(storage, key, title),
                media_type=PDF,
                uploaded_by=MANAGER,
            )
        )
        await db.flush()
        db.add_all(
            [
                ArticleText(
                    id=uuid.uuid4(),
                    article_id=article.id,
                    language="en",
                    title=title,
                    abstract=abstract,
                    keywords=keywords,
                ),
                ArticleContributor(
                    id=uuid.uuid4(),
                    article_id=article.id,
                    position=1,
                    given_name=given,
                    family_name=family,
                    display_name=f"{given} {family}",
                    is_corresponding=True,
                ),
                ArticleGalley(id=uuid.uuid4(), article_id=article.id, file_id=file_id),
            ]
        )


# ── Logo and cover ──────────────────────────────────────────────────────────


def _branding(db: AsyncSession, storage) -> None:
    for kind in (AssetKind.LOGO, AssetKind.COVER):
        data = (IMAGES / f"{kind.value.lower()}.webp").read_bytes()
        image = process_image(data, kind)
        # Fixed, so a page the web app cached before a reset still finds them
        asset_id = uuid.uuid5(_NAMESPACE, f"asset:{kind.value}")
        key = f"journals/{DEMO_JOURNAL_ID}/branding/{asset_id}"
        storage.upload(key, io.BytesIO(image.data), image.media_type)
        db.add(
            JournalAsset(
                id=asset_id,
                journal_id=DEMO_JOURNAL_ID,
                kind=kind,
                storage_key=key,
                media_type=image.media_type,
                width=image.width,
                height=image.height,
                size=len(image.data),
                created_by=MANAGER,
            )
        )


# ── Entry points ────────────────────────────────────────────────────────────


async def seed(db: AsyncSession, storage) -> bool:
    """Seed what is missing; returns True if the journal's content was created."""
    for a in ACCOUNTS.values():
        await _ensure_user(db, a.user_id, a.email, a.full_name)
    await _ensure_user(db, SAMPLE_AUTHOR_ID, SAMPLE_AUTHOR_EMAIL, "Amara Okafor")
    await db.flush()
    await _ensure_role(db, ADMIN, None, RoleEnum.SUPER_ADMIN)

    created = await db.get(Journal, DEMO_JOURNAL_ID) is None
    if created:
        now = datetime.now(UTC)
        db.add(
            Journal(
                id=DEMO_JOURNAL_ID,
                name="Journal of Open Scholarship",
                short_name=SAMPLE_JOURNAL_SHORT_NAME,
                scope="Research on open research practices: open access, open "
                "data and code, preregistration, peer review and research "
                "assessment, in any discipline.",
                description="A sample journal for the Aksara Core Network live "
                "demo. Everything here resets daily.",
                publisher="Aksara Demo Press",
                issn_online="0000-0000",
                contact_email="editor@demo.aksara.science",
                author_guidelines="Abstracts of 250 words at most. Include a "
                "data availability statement.",
                primary_language="en",
                default_license="CC-BY-4.0",
                open_for_submissions=True,
                site_template=SiteTemplate.COVER,
            )
        )
        await db.flush()
        _branding(db, storage)
        await _issue(db, storage, now)
        await _pipeline(db, storage, now)

    for user_id, role in (
        (MANAGER, RoleEnum.JOURNAL_MANAGER),
        # Desk review and decisions need the EIC (or handling editor) role
        (MANAGER, RoleEnum.EDITOR_IN_CHIEF),
        (RESEARCHER, RoleEnum.AUTHOR),
        (RESEARCHER, RoleEnum.REVIEWER),
        (SAMPLE_AUTHOR_ID, RoleEnum.AUTHOR),
    ):
        await _ensure_role(db, user_id, DEMO_JOURNAL_ID, role)
    await _connect_pool(db)
    await db.commit()
    return created


async def _connect_pool(db: AsyncSession) -> None:
    """ARN's address and the sample journal's key, from DEMO_ARN_*. Written
    on every seed, so a key changed in the environment takes effect on the
    next deploy. Visitors can't change them (the pool routes refuse)."""
    from app.core.config import settings
    from app.pool_connector import connections

    if not settings.feature_reviewer_pool:
        return
    values = (
        settings.demo_arn_base_url,
        settings.demo_arn_key,
        settings.demo_arn_webhook_secret,
    )
    if not all(values):
        print(
            "Reviewer pool not connected: set DEMO_ARN_BASE_URL, DEMO_ARN_KEY "
            "and DEMO_ARN_WEBHOOK_SECRET."
        )
        return
    await connections.set_base_url(db, settings.demo_arn_base_url)
    await connections.connect(
        db,
        DEMO_JOURNAL_ID,
        key=settings.demo_arn_key,
        webhook_secret=settings.demo_arn_webhook_secret,
        user_id=MANAGER,
    )


async def wipe(db: AsyncSession, storage) -> None:
    """Empty every table but alembic_version, and the storage bucket. The
    caller has checked feature_demo_mode."""
    tables = (
        await db.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = "
                "current_schema() AND tablename <> 'alembic_version'"
            )
        )
    ).scalars()
    names = ", ".join(f'"{t}"' for t in tables)
    if names:
        await db.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    await db.commit()
    paginator = storage.client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=storage.bucket):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:
            storage.client.delete_objects(
                Bucket=storage.bucket, Delete={"Objects": keys}
            )


async def run(*, reset: bool) -> bool | None:
    """Seed (after a wipe, with reset) in its own engine; None when demo mode
    is off, so a self-host's migrate step can always call it."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import settings
    from app.i18n.service import install_bundled
    from app.services.storage_service import StorageService

    if not settings.feature_demo_mode:
        return None
    storage = StorageService()
    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if reset:
                await wipe(db, storage)
                await install_bundled(db)  # the wipe took the language packs too
            return await seed(db, storage)
    finally:
        await engine.dispose()
