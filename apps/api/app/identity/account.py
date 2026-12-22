"""
Download my data and delete my account (SPEC-identity R5).

Export: the user's profile, memberships, own manuscripts (metadata and links
to the files they uploaded), reviews they wrote, notifications, and personal
AI provider configs without keys.

Delete: personal-mode data (manuscripts with their files, knowledge base,
memories, provider keys, personal AI runs) and notifications are
hard-deleted. Records other people rely on
(journal submissions, reviews, decisions, audit entries) stay, and the account
is anonymised and signed out everywhere. A journal's last manager is refused
until another manager is added.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.security import hash_password
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, Audience
from app.models.file import File
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.notification import Notification
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.models.reviewer_knowledge_base import ReviewerKnowledgeBase
from app.models.reviewer_memory import ReviewerMemory
from app.models.user import User
from app.repositories.membership_repository import MembershipRepository
from app.submissions.service import problem

DELETED_NAME = "Deleted user"


async def export_data(db: AsyncSession, user: User) -> dict[str, Any]:
    """Everything R5 lists for this user, as JSON-ready data."""
    memberships = await db.execute(
        select(JournalMembership, Journal)
        .outerjoin(Journal, Journal.id == JournalMembership.journal_id)
        .where(JournalMembership.user_id == user.id)
        .order_by(JournalMembership.created_at)
    )
    manuscripts = (
        await db.scalars(
            select(Manuscript)
            .where(Manuscript.owner_id == user.id)
            .order_by(Manuscript.created_at)
        )
    ).all()
    journals = {
        j.id: j.short_name
        for j in await db.scalars(
            select(Journal).where(
                Journal.id.in_({m.journal_id for m in manuscripts if m.journal_id})
            )
        )
    }
    files: dict[uuid.UUID, list[File]] = {}
    for f in await db.scalars(
        select(File)
        .where(
            File.manuscript_id.in_([m.id for m in manuscripts]),
            File.uploaded_by == user.id,
        )
        .order_by(File.created_at)
    ):
        files.setdefault(f.manuscript_id, []).append(f)
    reviews = await db.execute(
        select(Review, ReviewRound.manuscript_id)
        .join(ReviewAssignment, ReviewAssignment.id == Review.assignment_id)
        .join(ReviewRound, ReviewRound.id == ReviewAssignment.round_id)
        .where(ReviewAssignment.user_id == user.id)
        .order_by(Review.created_at)
    )
    notifications = await db.scalars(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at)
    )
    providers = await db.scalars(
        select(AIProviderConfig)
        .where(AIProviderConfig.owner_id == user.id)
        .order_by(AIProviderConfig.created_at)
    )

    return jsonable_encoder(
        {
            "exported_at": datetime.now(UTC),
            "profile": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "orcid_id": user.orcid_id,
                "affiliation": user.affiliation,
                "expertise_keywords": user.expertise_keywords,
                "is_verified": user.is_verified,
                "ui_language": user.ui_language,
                "created_at": user.created_at,
            },
            "memberships": [
                {
                    "journal": j.short_name if j else None,
                    "role": m.role,
                    "since": m.created_at,
                }
                for m, j in memberships
            ],
            "manuscripts": [
                {
                    "id": m.id,
                    "journal": journals.get(m.journal_id),
                    "number": m.number,
                    "title": m.title,
                    "abstract": m.abstract,
                    "keywords": m.keywords,
                    "authors": m.authors,
                    "status": m.editorial_state or m.status,
                    "created_at": m.created_at,
                    "files": [
                        {
                            "name": f.original_filename,
                            "stage": f.stage,
                            "media_type": f.media_type,
                            "size_bytes": f.size_bytes,
                            "uploaded_at": f.created_at,
                            # Signed in, this returns a short-lived download link
                            "link": f"/files/{f.id}/download",
                        }
                        for f in files.get(m.id, [])
                    ],
                }
                for m in manuscripts
            ],
            "reviews": [
                {
                    "manuscript_id": manuscript_id,
                    "recommendation": r.recommendation,
                    "comments_to_author": r.comments_to_author,
                    "confidential_comments": r.confidential_comments,
                    "answers": r.answers,
                    "submitted_at": r.submitted_at,
                }
                for r, manuscript_id in reviews
            ],
            "notifications": [
                {
                    "type": n.type,
                    "subject": n.subject,
                    "body": n.body_text,
                    "link": n.link_path,
                    "created_at": n.created_at,
                    "read_at": n.read_at,
                }
                for n in notifications
            ],
            "ai_provider_configs": [
                {
                    "provider": p.provider,
                    "base_url": p.base_url,
                    "preferred_model": p.preferred_model,
                    "is_active": p.is_active,
                    "created_at": p.created_at,
                }
                for p in providers
            ],
        }
    )


async def delete_account(db: AsyncSession, user: User) -> list[str]:
    """
    Hard-delete personal-mode data and anonymise the account, without
    committing. Returns the storage keys of the deleted files, to remove once
    the commit succeeds. The password is checked by the caller.
    """
    managed = (
        await db.execute(
            select(Journal.id, Journal.name)
            .join(JournalMembership, JournalMembership.journal_id == Journal.id)
            .where(
                JournalMembership.user_id == user.id,
                JournalMembership.role == RoleEnum.JOURNAL_MANAGER,
            )
            .order_by(Journal.name)
        )
    ).all()
    repo = MembershipRepository(db)
    # Locked until the transaction ends, like removing a manager
    alone = [name for jid, name in managed if len(await repo.lock_managers(jid)) == 1]
    if alone:
        # get_db rolls back on the way out, releasing the row locks.
        raise problem(
            409,
            "last-manager",
            "Last Manager",
            "You are the only manager of "
            + ", ".join(alone)
            + ". Add another manager before deleting your account.",
        )

    personal = select(Manuscript.id).where(
        Manuscript.owner_id == user.id, Manuscript.journal_id.is_(None)
    )
    keys = list(
        await db.scalars(
            select(File.storage_key).where(File.manuscript_id.in_(personal))
        )
    )
    # Versions, files, AI jobs, sections and comments go with them (FK cascade)
    await db.execute(
        delete(Manuscript).where(Manuscript.id.in_(personal)),
        execution_options={"synchronize_session": False},
    )
    await db.execute(
        delete(ReviewerKnowledgeBase).where(
            ReviewerKnowledgeBase.owner_id == user.id,
            ReviewerKnowledgeBase.journal_id.is_(None),
        )
    )
    await db.execute(
        delete(ReviewerMemory).where(
            or_(
                ReviewerMemory.reviewer_id == user.id,
                ReviewerMemory.user_id == user.id,
            )
        )
    )
    await db.execute(
        delete(AIProviderConfig).where(AIProviderConfig.owner_id == user.id)
    )
    # Personal-mode AI runs hold output about personal manuscripts
    await db.execute(
        delete(AIRun).where(
            AIRun.requester_id == user.id, AIRun.audience == Audience.OWNER
        )
    )
    await db.execute(delete(Notification).where(Notification.user_id == user.id))

    user.full_name = DELETED_NAME
    # A reserved domain: unique, passes email validation, never delivered
    user.email = f"deleted-{uuid.uuid4().hex}@deleted.example.org"
    user.orcid_id = None
    user.affiliation = None
    user.expertise_keywords = []
    user.hashed_password = await run_in_threadpool(
        hash_password, secrets.token_urlsafe(32)
    )
    user.is_active = False
    user.tokens_valid_after = datetime.now(UTC)
    return keys
