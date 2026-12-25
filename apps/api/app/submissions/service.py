"""
Drafts (SPEC-submissions R1–R6, task S4): the one write path for a
submission's current data. Only its submitter sees or changes a draft;
anyone else, staff included, gets 404 (decision 5).

Submit (R7) is S5; co-author confirmation is S6.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import problem
from app.editorial_workflow.transitions import Role
from app.events import Actor, emit
from app.files.service import FileService
from app.journal_setup.service import JournalSettings, get_journal_settings
from app.models.contributor import Contributor, ContributorAffiliation
from app.models.file import File, FileComponent, FileStage
from app.models.manuscript import EditorialState, Manuscript, ManuscriptStatus
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.reviewer_suggestion import ReviewerSuggestion
from app.models.user import User
from app.submissions import validators as v
from app.submissions.catalog import (
    COVER_LETTER_MAX,
    REFERENCE_MAX,
    REFERENCES_MAX,
    JournalFacts,
)
from app.submissions.events import CONTRIBUTORS_CHANGED, MANUSCRIPT_CREATED

# States in which the author may change the current (unsubmitted) version.
EDITABLE_STATES = frozenset(
    {
        EditorialState.DRAFT.value,
        EditorialState.RETURNED_TO_AUTHOR.value,
        EditorialState.REVISION_REQUESTED.value,
    }
)
SUGGESTIONS_MAX = 10  # per kind
_DRAFT_STAGES = frozenset({FileStage.SUBMISSION, FileStage.SUPPLEMENT})


def _invalid(errors: dict[str, str]) -> HTTPException:
    return problem(
        422, "validation", "Invalid Submission", "Some fields are not valid", errors
    )


def facts(settings: JournalSettings) -> JournalFacts:
    return JournalFacts(
        open_for_submissions=settings.open_for_submissions,
        primary_language=settings.primary_language or "und",
        other_languages=settings.other_languages,
        blind_mode=settings.blind_mode,
        author_disclosure_required=settings.ai_policy.author_disclosure_required,
        author_consent_required=settings.ai_policy.author_consent_required,
    )


# ── Loading ─────────────────────────────────────────────────────────────────


async def current_version(db: AsyncSession, m: Manuscript) -> ManuscriptVersion:
    return (
        await db.execute(
            select(ManuscriptVersion)
            .where(ManuscriptVersion.manuscript_id == m.id)
            .order_by(ManuscriptVersion.number.desc())
            .limit(1)
        )
    ).scalar_one()


async def own_manuscript(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, lock: bool = False
) -> Manuscript:
    """A journal manuscript the user submitted; 404 for anyone else."""
    # builds on this module
    from app.editorial_workflow.actions import ManuscriptAction, act_on

    own = ManuscriptAction(frozenset({Role.SUBMITTER}), refusal=None)
    m, _ = await act_on(db, manuscript_id, user, own, lock=lock)
    return m


async def editable(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, *, lock: bool = False
) -> tuple[Manuscript, ManuscriptVersion, JournalSettings]:
    """The submitter's manuscript with an open version they may change."""
    m = await own_manuscript(db, manuscript_id, user, lock=lock)
    version = await current_version(db, m)
    if m.editorial_state not in EDITABLE_STATES or version.submitted_at is not None:
        raise problem(
            409, "not-a-draft", "Not a Draft", "This manuscript can't be changed now"
        )
    from app.submissions.coauthors import is_waiting  # builds on this module

    if await is_waiting(db, m.id):
        raise problem(
            409,
            "waiting-for-coauthors",
            "Waiting for Co-authors",
            "The co-authors are confirming; cancel the wait to make changes",
        )
    settings = await get_journal_settings(db, m.journal_id)
    return m, version, settings


def _touch(m: Manuscript) -> None:
    m.updated_at = datetime.now(UTC)


# ── R1: create and delete ───────────────────────────────────────────────────


async def create_draft(
    db: AsyncSession, journal_id: uuid.UUID, user: User
) -> Manuscript:
    settings = await get_journal_settings(db, journal_id)
    if settings is None:
        raise problem(404, "not-found", "Not Found", "No such journal")
    if not settings.open_for_submissions:
        raise problem(
            422,
            "journal-closed",
            "Journal Closed",
            "This journal isn't taking submissions now",
        )
    m = Manuscript(
        id=uuid.uuid4(),
        owner_id=user.id,
        journal_id=journal_id,
        editorial_state=EditorialState.DRAFT.value,
        # Phase 0 columns, still NOT NULL; journal files live in `files`.
        file_path="",
        original_filename="",
        status=ManuscriptStatus.UPLOADED,
    )
    db.add(m)
    await db.flush()
    version = await FileService(db).create_version(m, 1)
    # The submitter is the first author by default and can remove themself (R4).
    db.add(
        Contributor(
            id=uuid.uuid4(),
            manuscript_id=m.id,
            position=1,
            display_name=user.full_name,
            email=user.email,
            orcid_id=user.orcid_id,
            orcid_verified=user.orcid_id is not None,
            user_id=user.id,
            is_corresponding=True,
        )
    )
    emit(
        db,
        MANUSCRIPT_CREATED,
        actor=Actor.user(user.id),
        journal_id=journal_id,
        manuscript_id=m.id,
        payload={"version_id": version.id},
    )
    await db.commit()
    await db.refresh(m)
    return m


async def create_draft_by_short_name(
    db: AsyncSession, short_name: str, user: User
) -> Manuscript:
    """The journal site's Submit button knows the short name only (the public
    profile has no id)."""
    from app.models.journal import Journal

    journal_id = (
        await db.execute(select(Journal.id).where(Journal.short_name == short_name))
    ).scalar_one_or_none()
    if journal_id is None:
        raise problem(404, "not-found", "Not Found", "No such journal")
    return await create_draft(db, journal_id, user)


async def delete_draft(db: AsyncSession, manuscript_id: uuid.UUID, user: User) -> None:
    """A draft that was never submitted, with its rows; stored objects stay (files R1)."""
    m = await own_manuscript(db, manuscript_id, user)
    version = await current_version(db, m)
    if (
        m.editorial_state != EditorialState.DRAFT.value
        or version.number != 1
        or version.submitted_at is not None
    ):
        raise problem(
            409,
            "not-a-draft",
            "Not a Draft",
            "Only a draft that was never submitted can be deleted",
        )
    await db.delete(m)
    await db.commit()


# ── R3: details ─────────────────────────────────────────────────────────────


async def put_text(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    language: str,
    *,
    title: str | None,
    abstract: str | None,
    keywords: list[str] | None,
) -> ManuscriptText:
    m, _, settings = await editable(db, manuscript_id, user)
    row = await write_text(
        db, m, settings, language, title=title, abstract=abstract, keywords=keywords
    )
    await db.commit()
    await db.refresh(row)
    return row


async def write_text(
    db: AsyncSession,
    m: Manuscript,
    settings: JournalSettings,
    language: str,
    *,
    title: str | None,
    abstract: str | None,
    keywords: list[str] | None,
) -> ManuscriptText:
    """Check and write, in the caller's transaction; like the other `write_*`,
    for a manuscript the caller got from `editable`."""
    values, errors = {}, {}
    for name, check, value in (
        ("language", lambda x: v.check_language(x, facts(settings)), language),
        ("title", v.check_title, title),
        ("abstract", v.check_abstract, abstract),
        ("keywords", v.check_keywords, keywords),
    ):
        if value is None:
            values[name] = None
            continue
        try:
            values[name] = check(value)
        except ValueError as exc:
            errors[name] = str(exc)
    if errors:
        raise _invalid(errors)
    row = (
        await db.execute(
            select(ManuscriptText).where(
                ManuscriptText.manuscript_id == m.id,
                ManuscriptText.language == language,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = ManuscriptText(id=uuid.uuid4(), manuscript_id=m.id, language=language)
        db.add(row)
    row.title, row.abstract, row.keywords = (
        values["title"],
        values["abstract"],
        values["keywords"],
    )
    _touch(m)
    return row


async def delete_text(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, language: str
) -> None:
    m, _, _ = await editable(db, manuscript_id, user)
    await db.execute(
        delete(ManuscriptText).where(
            ManuscriptText.manuscript_id == m.id, ManuscriptText.language == language
        )
    )
    _touch(m)
    await db.commit()


async def put_references(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, references: list[str]
) -> list[str]:
    m, _, _ = await editable(db, manuscript_id, user)
    cleaned = write_references(m, references)
    await db.commit()
    return cleaned


def write_references(m: Manuscript, references: list[str]) -> list[str]:
    cleaned = [r.strip() for r in references if r.strip()]
    if len(cleaned) > REFERENCES_MAX:
        raise _invalid({"references": f"Use at most {REFERENCES_MAX} references"})
    long = [i for i, r in enumerate(cleaned) if len(r) > REFERENCE_MAX]
    if long:
        raise _invalid(
            {f"references.{long[0]}": f"Keep a reference to {REFERENCE_MAX} characters"}
        )
    m.reference_list = cleaned
    return cleaned


async def put_cover_letter(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, text: str | None
) -> str | None:
    m, _, _ = await editable(db, manuscript_id, user)
    text = (text or "").strip() or None
    if text and len(text) > COVER_LETTER_MAX:
        raise _invalid(
            {"cover_letter": f"Keep the cover letter to {COVER_LETTER_MAX} characters"}
        )
    m.cover_letter = text
    await db.commit()
    return text


# ── R4: contributors ────────────────────────────────────────────────────────


def _check_contributors(items: list[dict]) -> tuple[list[dict], dict[str, str]]:
    out, errors = [], {}
    for i, item in enumerate(items):
        row = dict(item)
        if not (row.get("display_name") or "").strip():
            errors[f"contributors.{i}.display_name"] = "Enter the author's name"
        else:
            row["display_name"] = row["display_name"].strip()
        if row.get("orcid_id"):
            try:
                row["orcid_id"] = v.check_orcid(row["orcid_id"])
            except ValueError as exc:
                errors[f"contributors.{i}.orcid_id"] = str(exc)
        try:
            row["credit_roles"] = v.check_credit_roles(row.get("credit_roles") or [])
        except ValueError as exc:
            errors[f"contributors.{i}.credit_roles"] = str(exc)
        affiliations = []
        for j, a in enumerate(row.get("affiliations") or []):
            name = (a.get("name") or "").strip()
            if not name:
                errors[f"contributors.{i}.affiliations.{j}.name"] = (
                    "Enter the organisation"
                )
            ror = a.get("ror_id")
            if ror:
                try:
                    ror = v.check_ror(ror)
                except ValueError as exc:
                    errors[f"contributors.{i}.affiliations.{j}.ror_id"] = str(exc)
            affiliations.append({"name": name, "ror_id": ror or None})
        row["affiliations"] = affiliations
        out.append(row)
    if sum(1 for r in out if r.get("is_corresponding")) > 1:
        errors["contributors"] = "Mark only one corresponding author"
    return out, errors


async def put_contributors(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, items: list[dict]
) -> list[Contributor]:
    """Replace the whole ordered list (R4), so the order can't drift."""
    m, version, _ = await editable(db, manuscript_id, user)
    await write_contributors(db, m, version, user, items)
    await db.commit()
    return await list_contributors(db, m.id)


async def write_contributors(
    db: AsyncSession,
    m: Manuscript,
    version: ManuscriptVersion,
    user: User,
    items: list[dict],
) -> None:
    rows, errors = _check_contributors(items)
    if errors:
        raise _invalid(errors)
    await db.execute(delete(Contributor).where(Contributor.manuscript_id == m.id))
    await db.flush()
    for position, row in enumerate(rows, start=1):
        contributor = Contributor(
            id=uuid.uuid4(),
            manuscript_id=m.id,
            position=position,
            given_name=row.get("given_name"),
            family_name=row.get("family_name"),
            display_name=row["display_name"],
            email=row.get("email"),
            orcid_id=row.get("orcid_id"),
            # Verified and linked again at submit (S5), from the accounts.
            orcid_verified=False,
            credit_roles=row["credit_roles"],
            is_corresponding=bool(row.get("is_corresponding")),
        )
        contributor.affiliations = [
            ContributorAffiliation(id=uuid.uuid4(), position=k, **a)
            for k, a in enumerate(row["affiliations"], start=1)
        ]
        db.add(contributor)
    emit(
        db,
        CONTRIBUTORS_CHANGED,
        actor=Actor.user(user.id),
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"version_id": version.id, "count": len(rows)},
    )
    _touch(m)


async def list_contributors(
    db: AsyncSession, manuscript_id: uuid.UUID
) -> list[Contributor]:
    rows = await db.execute(
        select(Contributor)
        .where(Contributor.manuscript_id == manuscript_id)
        .order_by(Contributor.position)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


# ── R6: declarations and consent ────────────────────────────────────────────


async def put_declarations(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, values: dict[str, Any]
) -> dict[str, Any]:
    """The whole set; whether a declaration is required is checked at submit."""
    m, _, _ = await editable(db, manuscript_id, user)
    out, errors = {}, {}
    for key, value in values.items():
        if value is None:
            continue
        try:
            out[key] = v.check_declaration(key, value)
        except ValueError as exc:
            errors[f"declarations.{key}"] = str(exc)
    if errors:
        raise _invalid(errors)
    m.declarations = out
    await db.commit()
    return out


async def give_consent(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> datetime:
    m, _, settings = await editable(db, manuscript_id, user)
    if not settings.ai_policy.author_consent_required:
        raise problem(
            422,
            "consent-not-asked",
            "Consent Not Asked",
            "This journal doesn't ask for consent to AI processing",
        )
    if m.ai_consent_at is None:
        m.ai_consent_at, m.ai_consent_by = datetime.now(UTC), user.id
        await db.commit()
    return m.ai_consent_at


# ── Suggested and excluded reviewers (journal toggle) ───────────────────────


async def put_reviewer_suggestions(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, items: list[dict]
) -> list[ReviewerSuggestion]:
    m, _, settings = await editable(db, manuscript_id, user)
    if not settings.allow_suggested_reviewers:
        raise problem(
            422,
            "suggestions-off",
            "Suggestions Off",
            "This journal doesn't take suggested or excluded reviewers",
        )
    errors = {}
    for kind in ("SUGGESTED", "EXCLUDED"):
        if sum(1 for i in items if i["kind"] == kind) > SUGGESTIONS_MAX:
            errors["reviewer_suggestions"] = (
                f"List at most {SUGGESTIONS_MAX} of each kind"
            )
    for i, item in enumerate(items):
        if not (item.get("name") or "").strip():
            errors[f"reviewer_suggestions.{i}.name"] = "Enter the reviewer's name"
    if errors:
        raise _invalid(errors)
    await db.execute(
        delete(ReviewerSuggestion).where(ReviewerSuggestion.manuscript_id == m.id)
    )
    for item in items:
        db.add(
            ReviewerSuggestion(
                id=uuid.uuid4(),
                manuscript_id=m.id,
                kind=item["kind"],
                name=item["name"].strip(),
                email=item.get("email"),
                reason=(item.get("reason") or "").strip() or None,
            )
        )
    await db.commit()
    return await list_suggestions(db, m.id)


async def list_suggestions(
    db: AsyncSession, manuscript_id: uuid.UUID
) -> list[ReviewerSuggestion]:
    rows = await db.execute(
        select(ReviewerSuggestion)
        .where(ReviewerSuggestion.manuscript_id == manuscript_id)
        .order_by(ReviewerSuggestion.kind.desc(), ReviewerSuggestion.name)
    )
    return list(rows.scalars())


# ── R2: draft files ─────────────────────────────────────────────────────────


async def add_draft_file(
    db: AsyncSession,
    manuscript_id: uuid.UUID,
    user: User,
    *,
    stage: FileStage,
    component: FileComponent | None,
    data: bytes,
    filename: str,
) -> tuple[File, int]:
    m, version, _ = await editable(db, manuscript_id, user)
    errors = {}
    if stage not in _DRAFT_STAGES:
        errors["stage"] = "Upload a submission file or a supplement"
    elif stage == FileStage.SUBMISSION and component is None:
        errors["component"] = "Say which file this is"
    elif stage == FileStage.SUPPLEMENT and component is not None:
        errors["component"] = "A supplement has no component"
    if component == FileComponent.RESPONSE_TO_REVIEWERS and version.number == 1:
        errors["component"] = "A response to reviewers belongs to a revision"
    if errors:
        raise _invalid(errors)
    file = await FileService(db).add_file(
        manuscript=m,
        version=version,
        stage=stage,
        component=component,
        data=data,
        original_filename=filename,
        uploaded_by=user.id,
    )
    _touch(m)
    await db.commit()
    await db.refresh(file)
    return file, version.number


async def remove_draft_file(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User, file_id: uuid.UUID
) -> None:
    m, version, _ = await editable(db, manuscript_id, user)
    file = await db.get(File, file_id)
    if file is None or file.manuscript_id != m.id or file.version_id != version.id:
        raise problem(404, "not-found", "Not Found", "No such file in this draft")
    await FileService(db).remove_file(file)
    _touch(m)
    await db.commit()


async def list_draft_files(
    db: AsyncSession, m: Manuscript, version: ManuscriptVersion
) -> list[File]:
    return await FileService(db).list_files(m.id, version_id=version.id)
