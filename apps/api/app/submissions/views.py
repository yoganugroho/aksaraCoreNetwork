"""
What authors and staff see of a submission (SPEC-submissions R9, task S7),
plus `identity_strings` for the files scan (files R4).

Both detail views read the latest *submitted* version's snapshot, never the
live rows, so staff don't see a revision draft in progress and an author
sees exactly what was sent. Phase 0 manuscripts, backfilled without a
snapshot (R10), fall back to the live rows.

Staff visibility is one function, `staff_scope`, so editorial-workflow E3
can narrow it for associate editors.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.dependencies import JournalAccess
from app.core.errors import problem
from app.files.access import ViewerRole, allowed_role, staff_visibility
from app.files.identity_scan import Identity
from app.files.service import FileService
from app.models.contributor import Contributor
from app.models.file import File
from app.models.journal import Journal
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User
from app.submissions import service
from app.submissions.submit import _LICENSE_URLS, display_number

# ── Who sees what ───────────────────────────────────────────────────────────


def _linked(user_id: uuid.UUID) -> ColumnElement[bool]:
    return exists().where(
        Contributor.manuscript_id == Manuscript.id, Contributor.user_id == user_id
    )


def author_scope(user: User) -> ColumnElement[bool]:
    """The user's journal manuscripts: their own, drafts included, and those
    they are a linked contributor of once submitted (drafts are the
    submitter's alone, R1)."""
    return and_(
        Manuscript.journal_id.is_not(None),
        or_(
            Manuscript.owner_id == user.id,
            and_(Manuscript.number.is_not(None), _linked(user.id)),
        ),
    )


def staff_scope(access: JournalAccess) -> ColumnElement[bool]:
    """The journal's submissions this staff member sees. Never a draft that
    was not submitted (decision 5), and never their own manuscript: staff
    who are authors get the author view (domain-model path 9). Of the rest,
    what `files.access.staff_visibility` allows (editorial-workflow R2);
    a platform admin sees all."""
    uid = access.user.id
    return and_(
        Manuscript.journal_id == access.journal.id,
        Manuscript.number.is_not(None),
        Manuscript.editorial_state != EditorialState.DRAFT.value,
        Manuscript.owner_id != uid,
        ~_linked(uid),
        true() if access.is_platform_admin else staff_visibility(uid, access.roles),
    )


# ── Lists ───────────────────────────────────────────────────────────────────


@dataclass
class _Versions:
    current: ManuscriptVersion
    submitted: list[ManuscriptVersion]  # oldest first


async def _versions(
    db: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, _Versions]:
    rows = await db.execute(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id.in_(ids))
        .order_by(ManuscriptVersion.number)
    )
    out: dict[uuid.UUID, _Versions] = {}
    for v in rows.scalars():
        entry = out.setdefault(v.manuscript_id, _Versions(v, []))
        entry.current = v
        if v.submitted_at is not None:
            entry.submitted.append(v)
    return out


async def _live_titles(
    db: AsyncSession, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, str | None]]:
    rows = await db.execute(
        select(
            ManuscriptText.manuscript_id, ManuscriptText.language, ManuscriptText.title
        ).where(ManuscriptText.manuscript_id.in_(ids))
    )
    out: dict[uuid.UUID, dict[str, str | None]] = {}
    for mid, lang, title in rows.all():
        out.setdefault(mid, {})[lang] = title
    return out


def _pick_title(titles: dict[str, str | None], primary: str | None) -> str | None:
    if primary in titles:
        return titles[primary]
    return next(iter(titles.values()), None)


async def _rows(
    db: AsyncSession, found: list[tuple[Manuscript, Journal]]
) -> list[dict[str, Any]]:
    ids = [m.id for m, _ in found]
    versions = await _versions(db, ids)
    live = await _live_titles(db, ids)
    out = []
    for m, journal in found:
        v = versions[m.id]
        latest = v.submitted[-1] if v.submitted else None
        if latest is not None and latest.snapshot:
            titles = {t["language"]: t["title"] for t in latest.snapshot["texts"]}
        else:
            titles = live.get(m.id, {})  # a draft (submitter only) or Phase 0
        out.append(
            {
                "id": m.id,
                "journal_id": journal.id,
                "journal_name": journal.name,
                "number": m.number,
                "display_number": display_number(journal.short_name, m.number),
                "editorial_state": m.editorial_state,
                "version_number": v.current.number,
                "title": _pick_title(titles, journal.primary_language),
                "submitted_at": v.submitted[0].submitted_at if v.submitted else None,
                "updated_at": m.updated_at,
            }
        )
    return out


async def rows_for(db: AsyncSession, ids: list[uuid.UUID]) -> list[dict[str, Any]]:
    found = await db.execute(
        select(Manuscript, Journal)
        .join(Journal, Journal.id == Manuscript.journal_id)
        .where(Manuscript.id.in_(ids))
    )
    return await _rows(db, list(found.tuples()))


async def my_submissions(db: AsyncSession, user: User) -> list[dict[str, Any]]:
    found = await db.execute(
        select(Manuscript, Journal)
        .join(Journal, Journal.id == Manuscript.journal_id)
        .where(author_scope(user))
        .order_by(Manuscript.updated_at.desc(), Manuscript.id)
    )
    return await _rows(db, list(found.tuples()))


async def journal_submissions(
    db: AsyncSession,
    access: JournalAccess,
    *,
    state: EditorialState | None,
    submitted_from: date | None,
    submitted_to: date | None,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    """Filtered by state and by the date of first submission (inclusive)."""
    first = aliased(ManuscriptVersion)
    query = (
        select(Manuscript, Journal)
        .join(Journal, Journal.id == Manuscript.journal_id)
        .join(first, and_(first.manuscript_id == Manuscript.id, first.number == 1))
        .where(staff_scope(access))
    )
    if state is not None:
        query = query.where(Manuscript.editorial_state == state.value)
    if submitted_from is not None:
        start = datetime.combine(submitted_from, time.min, tzinfo=UTC)
        query = query.where(first.submitted_at >= start)
    if submitted_to is not None:
        end = datetime.combine(submitted_to + timedelta(days=1), time.min, tzinfo=UTC)
        query = query.where(first.submitted_at < end)
    total = (
        await db.execute(select(func.count()).select_from(query.subquery()))
    ).scalar_one()
    found = await db.execute(
        query.order_by(first.submitted_at.desc(), Manuscript.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return await _rows(db, list(found.tuples())), total


# ── Details ─────────────────────────────────────────────────────────────────


async def _live_snapshot(db: AsyncSession, m: Manuscript) -> dict[str, Any]:
    """A snapshot-shaped dict from the live rows, for a Phase 0 version."""
    texts = await db.execute(
        select(ManuscriptText)
        .where(ManuscriptText.manuscript_id == m.id)
        .order_by(ManuscriptText.language)
    )
    contributors = await service.list_contributors(db, m.id)
    return {
        "texts": [
            {
                "language": t.language,
                "title": t.title,
                "abstract": t.abstract,
                "keywords": t.keywords,
            }
            for t in texts.scalars()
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
            "id": m.license_id,
            "url": _LICENSE_URLS.get(m.license_id),
            "agreed_by": None,
            "agreed_at": None,
        },
    }


async def _snapshot_of(
    db: AsyncSession, m: Manuscript, version: ManuscriptVersion
) -> dict[str, Any]:
    return version.snapshot or await _live_snapshot(db, m)


def _key(c: dict[str, Any]) -> str:
    """Who a snapshot contributor is, across versions."""
    if c.get("orcid_id"):
        return f"orcid:{c['orcid_id']}"
    if c.get("email"):
        return f"email:{c['email'].lower()}"
    return f"name:{c['display_name'].strip().lower()}"


def contributor_changes(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, Any]:
    """Who was added, who was removed, and whether the order of those in
    both changed, between two snapshots (decision 2)."""
    old = {_key(c): c for c in before["contributors"]}
    new = {_key(c): c for c in after["contributors"]}
    kept_old = [k for k in old if k in new]
    kept_new = [k for k in new if k in old]
    return {
        "added": [new[k]["display_name"] for k in new if k not in old],
        "removed": [old[k]["display_name"] for k in old if k not in new],
        "order_changed": kept_old != kept_new,
    }


@dataclass
class Detail:
    manuscript: Manuscript
    journal: Journal
    versions: list[ManuscriptVersion]  # every version, oldest first
    latest: dict[str, Any] | None  # the latest submitted version's snapshot
    latest_version: ManuscriptVersion | None
    previous: dict[str, Any] | None  # the one before it, if any
    files: list[tuple[File, int]]  # (file, version number), submitted versions


async def _detail(
    db: AsyncSession, m: Manuscript, user: User, role: ViewerRole
) -> Detail:
    journal = await db.get(Journal, m.journal_id)
    rows = await db.execute(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id == m.id)
        .order_by(ManuscriptVersion.number)
    )
    versions = list(rows.scalars())
    submitted = [x for x in versions if x.submitted_at is not None]
    numbers = {s.id: s.number for s in submitted}
    files = [
        (f, numbers[f.version_id])
        for f in await FileService(db).list_files(m.id)
        if f.version_id in numbers and await allowed_role(db, user, f, m, role)
    ]
    latest_version = submitted[-1] if submitted else None
    return Detail(
        manuscript=m,
        journal=journal,
        versions=versions,
        latest=latest_version and await _snapshot_of(db, m, latest_version),
        latest_version=latest_version,
        # Only a real snapshot: the live rows already belong to the latest.
        previous=submitted[-2].snapshot if len(submitted) > 1 else None,
        files=files,
    )


async def author_detail(
    db: AsyncSession, manuscript_id: uuid.UUID, user: User
) -> Detail:
    m = (
        await db.execute(
            select(Manuscript).where(Manuscript.id == manuscript_id, author_scope(user))
        )
    ).scalar_one_or_none()
    if m is None:
        raise problem(404, "not-found", "Not Found", "No such manuscript")
    return await _detail(db, m, user, ViewerRole.AUTHOR)


async def staff_detail(
    db: AsyncSession, access: JournalAccess, manuscript_id: uuid.UUID
) -> Detail:
    m = (
        await db.execute(
            select(Manuscript).where(
                Manuscript.id == manuscript_id, staff_scope(access)
            )
        )
    ).scalar_one_or_none()
    if m is None:
        raise problem(404, "not-found", "Not Found", "No such manuscript")
    return await _detail(db, m, access.user, ViewerRole.STAFF)


# ── For the files scan (files R4) ───────────────────────────────────────────


async def identity_strings(db: AsyncSession, m: Manuscript) -> list[Identity]:
    """Each contributor's names, email, ORCID iD and affiliations, from the
    live rows and the latest submitted snapshot together: scanning for too
    much is safe, missing a name is not."""
    v = (await _versions(db, [m.id])).get(m.id)
    people = (await _live_snapshot(db, m))["contributors"]
    if v and v.submitted and v.submitted[-1].snapshot:
        people = people + v.submitted[-1].snapshot["contributors"]
    found: dict[tuple[str, str], Identity] = {}

    def add(kind: str, value: str | None) -> None:
        value = (value or "").strip()
        if value:
            found.setdefault((kind, value.lower()), Identity(kind, value))

    for c in people:
        add("NAME", c["display_name"])
        add("NAME", " ".join(p for p in (c["given_name"], c["family_name"]) if p))
        add("EMAIL", c["email"])
        add("ORCID", c["orcid_id"])
        for a in c["affiliations"]:
            add("AFFILIATION", a["name"])
    return list(found.values())
