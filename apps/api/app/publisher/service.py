"""
The publisher profile: one row, created on the first save. Without it the
portal shows no branding and `/` keeps the Aksara page.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.journal_setup.branding import check_accent, process_image
from app.journal_setup.site import asset_path
from app.models.journal import Journal
from app.models.journal_site import AssetKind, JournalAsset
from app.models.publisher import HomePage, PublisherProfile
from app.schemas.journal_site import PublicImage
from app.schemas.publisher import PortalJournal, PublicPublisher, PublisherRead
from app.services.storage_service import StorageService
from app.submissions.service import problem

_EMAIL = TypeAdapter(EmailStr)


def _invalid(code: int, title: str, errors: dict[str, str]) -> HTTPException:
    return HTTPException(
        status_code=code,
        detail={
            "type": "https://aksara.science/errors/validation",
            "title": title,
            "status": code,
            "detail": next(iter(errors.values())),
            "errors": [{"field": f, "message": m} for f, m in sorted(errors.items())],
        },
    )


# ── Field checks: each returns the value to store, None to clear ──────────


def _text(max_length: int) -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if not isinstance(v, str):
            raise ValueError("Must be text")
        v = v.strip()
        if len(v) > max_length:
            raise ValueError(f"At most {max_length} characters")
        return v or None

    return check


def _email(v: Any) -> str | None:
    v = _text(255)(v)
    if v is None:
        return None
    try:
        return str(_EMAIL.validate_python(v))
    except ValidationError:
        raise ValueError("Not a valid email address") from None


def _website(v: Any) -> str | None:
    v = _text(500)(v)
    if v is None:
        return None
    parts = urlsplit(v)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Use a full address like https://press.example.org")
    return v


def _accent(v: Any) -> str | None:
    return check_accent(v) if v else None


def _home_page(v: Any) -> HomePage:
    try:
        return HomePage(v)
    except ValueError:
        raise ValueError("Use MARKETING or PORTAL") from None


# Field -> (checker, may be null)
_FIELDS: dict[str, tuple[Callable[[Any], Any], bool]] = {
    "name": (_text(255), True),
    "about": (_text(2000), True),
    "contact_email": (_email, True),
    "website_url": (_website, True),
    "accent": (_accent, True),
    "home_page": (_home_page, False),
}


# ── Reading ───────────────────────────────────────────────────────────────


def logo_key(logo_id: uuid.UUID) -> str:
    return f"publisher/branding/{logo_id}"


def _logo(p: PublisherProfile | None) -> PublicImage | None:
    if p is None or p.logo_id is None:
        return None
    return PublicImage(
        url=f"/public/publisher/logo/{p.logo_id}",
        width=p.logo_width or 0,
        height=p.logo_height or 0,
    )


def _read(p: PublisherProfile | None) -> PublisherRead:
    return PublisherRead(
        name=p.name if p else None,
        about=p.about if p else None,
        contact_email=p.contact_email if p else None,
        website_url=p.website_url if p else None,
        accent=p.accent if p else None,
        home_page=p.home_page if p else HomePage.MARKETING,
        logo=_logo(p),
    )


async def _row(db: AsyncSession) -> PublisherProfile | None:
    return await db.get(PublisherProfile, 1)


async def _row_or_new(db: AsyncSession) -> PublisherProfile:
    row = await _row(db)
    if row is None:
        row = PublisherProfile(id=1, home_page=HomePage.MARKETING)
        db.add(row)
    return row


async def admin_view(db: AsyncSession) -> PublisherRead:
    return _read(await _row(db))


async def public_view(db: AsyncSession) -> PublicPublisher:
    """The profile and every journal on the install, by name, open or not."""
    journals = list(await db.scalars(select(Journal).order_by(Journal.name)))
    logos = {
        a.journal_id: a
        for a in await db.scalars(
            select(JournalAsset).where(
                JournalAsset.kind == AssetKind.LOGO,
                JournalAsset.journal_id.in_([j.id for j in journals]),
            )
        )
    }

    def logo(j: Journal) -> PublicImage | None:
        a = logos.get(j.id)
        return (
            PublicImage(url=asset_path(j, a), width=a.width, height=a.height)
            if a
            else None
        )

    return PublicPublisher(
        **_read(await _row(db)).model_dump(),
        journals=[
            PortalJournal(
                name=j.name,
                short_name=j.short_name,
                description=j.description,
                open_for_submissions=j.open_for_submissions,
                custom_domain=j.custom_domain,
                logo=logo(j),
            )
            for j in journals
        ],
    )


async def logo_object(db: AsyncSession, logo_id: uuid.UUID) -> tuple[str, str]:
    """(storage key, media type) of the current logo; an old id is 404."""
    row = await _row(db)
    if row is None or row.logo_id != logo_id or not row.logo_media_type:
        raise problem(404, "not-found", "Not Found", "Image not found")
    return logo_key(logo_id), row.logo_media_type


# ── Changing ──────────────────────────────────────────────────────────────


async def update(db: AsyncSession, sent: Mapping[str, Any]) -> PublisherRead:
    values, errors = {}, {}
    for field, value in sent.items():
        check, nullable = _FIELDS[field]
        if value is None:
            if nullable:
                values[field] = None
            else:
                errors[field] = "Can't be empty"
            continue
        try:
            values[field] = check(value)
        except ValueError as exc:
            errors[field] = str(exc)
    if errors:
        raise _invalid(422, "Invalid Settings", errors)

    row = await _row_or_new(db)
    for field, value in values.items():
        setattr(row, field, value)
    await db.commit()
    return _read(row)


async def upload_logo(
    db: AsyncSession, data: bytes, *, storage: StorageService
) -> PublisherRead:
    """Re-encode and store the logo (journal logo rules); the old one goes."""
    try:
        image = process_image(data, AssetKind.LOGO)
    except ValueError as exc:
        raise _invalid(
            getattr(exc, "status", 415), "Image Not Accepted", {"file": str(exc)}
        ) from None

    row = await _row_or_new(db)
    old = row.logo_id
    new = uuid.uuid4()
    await run_in_threadpool(
        storage.upload, logo_key(new), io.BytesIO(image.data), image.media_type
    )
    row.logo_id = new
    row.logo_media_type = image.media_type
    row.logo_width = image.width
    row.logo_height = image.height
    await db.commit()
    if old is not None:
        await run_in_threadpool(storage.delete_file, logo_key(old))
    return _read(row)


async def delete_logo(db: AsyncSession, *, storage: StorageService) -> PublisherRead:
    row = await _row(db)
    if row is None or row.logo_id is None:
        return _read(row)
    old = row.logo_id
    row.logo_id = row.logo_media_type = row.logo_width = row.logo_height = None
    await db.commit()
    await run_in_threadpool(storage.delete_file, logo_key(old))
    return _read(row)
