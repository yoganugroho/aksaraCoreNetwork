"""
Submit (SPEC-submissions R7, task S5): check the draft, then, in one
transaction, link contributors, freeze a snapshot and the files, take the
manuscript number, make the submitter an AUTHOR of the journal and move the
state to SUBMITTED. Notifications are queued to send after the commit.

Co-author confirmation (R5) arrives in S6; until then submit completes at once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.events import Actor
from app.files.service import FileService
from app.journal_setup.catalog import LICENSES
from app.journal_setup.service import JournalSettings
from app.models.contributor import Contributor
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.submission_counter import SubmissionCounter
from app.models.user import User
from app.notifications.types import NotificationType
from app.services.notification_service import notify
from app.submissions import service
from app.submissions.state import transition
from app.submissions.validators import (
    ContributorDraft,
    FileDraft,
    SubmissionDraft,
    TextDraft,
    check_submission,
)

_LICENSE_URLS = {lic.id: lic.url for lic in LICENSES}


def display_number(short_name: str, number: int | None) -> str | None:
    """`ECO-0042` (decision 4)."""
    return None if number is None else f"{short_name.upper()}-{number:04d}"


async def _texts(db: AsyncSession, m: Manuscript) -> list[ManuscriptText]:
    rows = await db.execute(
        select(ManuscriptText)
        .where(ManuscriptText.manuscript_id == m.id)
        .order_by(ManuscriptText.language)
    )
    return list(rows.scalars())


async def _draft(
    db: AsyncSession,
    m: Manuscript,
    version: ManuscriptVersion,
    texts: list[ManuscriptText],
    contributors: list[Contributor],
    license_agreed: bool,
) -> SubmissionDraft:
    files = await service.list_draft_files(db, m, version)
    return SubmissionDraft(
        version_number=version.number,
        revision_requested=m.editorial_state == EditorialState.REVISION_REQUESTED.value,
        texts={
            t.language: TextDraft(
                t.title,
                t.abstract,
                unapproved_translation=t.machine_translated and t.approved_at is None,
            )
            for t in texts
        },
        contributors=tuple(
            ContributorDraft(
                display_name=c.display_name,
                email=c.email,
                orcid_id=c.orcid_id,
                ror_ids=tuple(a.ror_id for a in c.affiliations if a.ror_id),
                is_corresponding=c.is_corresponding,
            )
            for c in contributors
        ),
        files=tuple(FileDraft(f.component, f.media_type) for f in files),
        declarations=m.declarations or {},
        license_agreed=license_agreed,
        consent_given=m.ai_consent_at is not None,
        response_to_reviewers=m.response_to_reviewers,
    )


def _failures_problem(failures) -> Exception:
    exc = problem(
        422,
        "submission-incomplete",
        "Submission Incomplete",
        "Some things are still missing",
    )
    exc.detail["errors"] = [
        {"check": f.check, "field": f.field or f.check, "message": f.message}
        for f in failures
    ]
    return exc


async def _link_contributors(db: AsyncSession, contributors: list[Contributor]) -> dict:
    """Link each contributor to a verified account with the same email, and
    mark the ORCID iD verified only when it is that account's signed-in iD."""
    emails = {c.email.lower() for c in contributors if c.email and c.user_id is None}
    by_email = {}
    if emails:
        rows = await db.execute(
            select(User).where(
                func.lower(User.email).in_(emails), User.is_verified.is_(True)
            )
        )
        by_email = {u.email.lower(): u for u in rows.scalars()}
    linked_ids = {c.user_id for c in contributors if c.user_id}
    users = {u.id: u for u in by_email.values()}
    if linked_ids - users.keys():
        rows = await db.execute(
            select(User).where(User.id.in_(linked_ids - users.keys()))
        )
        users.update({u.id: u for u in rows.scalars()})
    for c in contributors:
        if c.user_id is None and c.email:
            match = by_email.get(c.email.lower())
            c.user_id = match.id if match else None
        account = users.get(c.user_id) if c.user_id else None
        c.orcid_verified = bool(
            account
            and c.orcid_id
            and account.orcid_id
            and c.orcid_id == account.orcid_id
        )
    return users


def _snapshot(
    m: Manuscript,
    texts: list[ManuscriptText],
    contributors: list[Contributor],
    license_id: str | None,
    user: User,
    now: datetime,
) -> dict[str, Any]:
    """What was submitted, frozen on the version (R7). Never updated."""
    return {
        "texts": [
            {
                "language": t.language,
                "title": t.title,
                "abstract": t.abstract,
                "keywords": t.keywords,
                # Submissions M2 delta 1; copied onto the article
                "machine_translated": t.machine_translated,
                "ai_run_id": str(t.ai_run_id) if t.ai_run_id else None,
                "approved_at": t.approved_at.isoformat() if t.approved_at else None,
            }
            for t in texts
        ],
        "contributors": [
            {
                "position": c.position,
                "given_name": c.given_name,
                "family_name": c.family_name,
                "display_name": c.display_name,
                "email": c.email,
                "orcid_id": c.orcid_id,
                "orcid_verified": c.orcid_verified,
                "credit_roles": list(c.credit_roles),
                "is_corresponding": c.is_corresponding,
                "user_id": str(c.user_id) if c.user_id else None,
                "affiliations": [
                    {"name": a.name, "ror_id": a.ror_id} for a in c.affiliations
                ],
            }
            for c in contributors
        ],
        "declarations": m.declarations or {},
        "references": list(m.reference_list or []),
        "cover_letter": m.cover_letter,
        "response_to_reviewers": m.response_to_reviewers,
        "license": {
            "id": license_id,
            "url": _LICENSE_URLS.get(license_id),
            "agreed_by": str(user.id),
            "agreed_at": now.isoformat(),
        },
    }


async def _next_number(db: AsyncSession, journal_id: uuid.UUID) -> int:
    await db.execute(
        pg_insert(SubmissionCounter)
        .values(journal_id=journal_id, last_number=0)
        .on_conflict_do_nothing(index_elements=["journal_id"])
    )
    counter = (
        await db.execute(
            select(SubmissionCounter)
            .where(SubmissionCounter.journal_id == journal_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    counter.last_number += 1
    return counter.last_number


async def _ensure_author(db: AsyncSession, user: User, journal_id: uuid.UUID) -> None:
    found = await db.execute(
        select(JournalMembership.id).where(
            JournalMembership.user_id == user.id,
            JournalMembership.journal_id == journal_id,
            JournalMembership.role == RoleEnum.AUTHOR,
        )
    )
    if found.first() is None:
        db.add(
            JournalMembership(
                user_id=user.id, journal_id=journal_id, role=RoleEnum.AUTHOR
            )
        )


async def _notify(
    db: AsyncSession,
    m: Manuscript,
    settings: JournalSettings,
    texts: list[ManuscriptText],
    authors: list[User],
    version_number: int,
) -> None:
    primary = next((t for t in texts if t.language == settings.primary_language), None)
    context = {
        "title": primary.title if primary else "",
        "journal_name": settings.name,
        "number": display_number(settings.short_name, m.number),
        "version_number": version_number,
    }
    for user in authors:
        await notify(
            db,
            type=NotificationType.SUBMISSIONS_RECEIPT,
            recipient=user,
            context={**context, "name": user.full_name},
            journal_id=m.journal_id,
            link_path="/dashboard/submissions",
        )
    author_ids = {u.id for u in authors}
    staff = await db.execute(
        select(User)
        .join(JournalMembership, JournalMembership.user_id == User.id)
        .where(
            JournalMembership.journal_id == m.journal_id,
            JournalMembership.role.in_(
                [RoleEnum.EDITOR_IN_CHIEF, RoleEnum.JOURNAL_MANAGER]
            ),
        )
        .distinct()
    )
    for user in staff.scalars():
        if user.id in author_ids:
            continue  # an author never gets the editors' notice (domain-model path 9)
        await notify(
            db,
            type=NotificationType.SUBMISSIONS_NEW_SUBMISSION,
            recipient=user,
            context={**context, "name": user.full_name},
            journal_id=m.journal_id,
            link_path=f"/dashboard/journals/{m.journal_id}/submissions",
        )


async def submit(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, license_agreed: bool
) -> tuple[Manuscript, ManuscriptVersion, JournalSettings]:
    """
    Check the draft. With co-author confirmation on (R5), start the wait and
    leave the manuscript a draft; otherwise finish the submission now.
    """
    m, version, settings = await service.editable(db, manuscript_id, user, lock=True)
    texts = await _texts(db, m)
    contributors = await service.list_contributors(db, m.id)

    failures = check_submission(
        await _draft(db, m, version, texts, contributors, license_agreed),
        service.facts(settings),
    )
    from app.submissions import coauthors  # builds on this module

    coauthors_to_ask = (
        coauthors.to_ask(contributors, user)
        if settings.require_coauthor_confirmation
        else []
    )
    failures += coauthors.missing_emails(coauthors_to_ask)
    if failures:
        raise _failures_problem(failures)

    if coauthors_to_ask:
        await coauthors.start_wait(db, m, settings, texts, user, coauthors_to_ask)
        await db.commit()
        await db.refresh(m)
        return m, version, settings

    await finish(db, m, version, settings, user, texts, contributors)
    await db.commit()
    await db.refresh(m)
    return m, version, settings


async def finish(
    db: AsyncSession,
    m: Manuscript,
    version: ManuscriptVersion,
    settings: JournalSettings,
    user: User,
    texts: list[ManuscriptText],
    contributors: list[Contributor],
) -> None:
    """The submission itself, in the caller's transaction; `user` is the submitter."""
    now = datetime.now(UTC)
    accounts = await _link_contributors(db, contributors)
    if m.license_id is None:  # copied at first submission; revisions keep it
        m.license_id = settings.default_license
    version.snapshot = _snapshot(m, texts, contributors, m.license_id, user, now)
    await FileService(db).freeze_version(version)
    if m.number is None:
        m.number = await _next_number(db, m.journal_id)
    await _ensure_author(db, user, m.journal_id)
    await transition(
        db,
        m,
        EditorialState.SUBMITTED,
        Actor.user(user.id),
        {"version_id": version.id, "number": m.number},
    )

    authors = {user.id: user}
    for c in contributors:
        if c.user_id and c.user_id in accounts:
            authors.setdefault(c.user_id, accounts[c.user_id])
    await _notify(db, m, settings, texts, list(authors.values()), version.number)
