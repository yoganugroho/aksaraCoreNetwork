"""
The publisher profile: one row, created on the first save. Without it the
portal shows no branding and `/` keeps the Aksara page.
"""

from __future__ import annotations

import io
import re
import uuid
from collections.abc import Callable, Mapping
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.errors import problem
from app.journal_setup.branding import ProcessedImage, check_accent, process_image
from app.journal_setup.site import asset_path
from app.models.journal import Journal
from app.models.journal_site import AssetKind, JournalAsset
from app.models.publisher import HomePage, PublisherProfile
from app.schemas.journal_site import PublicImage
from app.schemas.publisher import (
    JournalPublisher,
    PortalJournal,
    PublicPublisher,
    PublisherRead,
)
from app.services.storage_service import StorageService

_EMAIL = TypeAdapter(EmailStr)

# The images a publisher has; each follows the rules of a journal's own.
# The row keeps one in <name>_id, _media_type, _width and _height.
ImageName = Literal["logo", "cover"]
_KINDS: dict[ImageName, AssetKind] = {"logo": AssetKind.LOGO, "cover": AssetKind.COVER}


def _invalid(code: int, title: str, errors: dict[str, str]) -> HTTPException:
    detail = next(iter(errors.values()))
    return problem(code, "validation", title, detail, dict(sorted(errors.items())))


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


def _whatsapp(v: Any) -> str | None:
    """A phone number or wa.me link, kept as the digits wa.me takes."""
    v = _text(100)(v)
    if v is None:
        return None
    number = re.sub(r"^(https?://)?wa\.me/", "", v)
    # Numbers copied from a phone carry spaces, dashes and invisible marks
    digits = re.sub(r"^(\+|00)", "", re.sub(r"[^0-9+]", "", number))
    if re.search(r"[A-Za-z]", number) or not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError("Use the country code, like +62 812 3456 7890")
    return digits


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
    "address": (_text(500), True),
    "whatsapp": (_whatsapp, True),
    "accent": (_accent, True),
    "home_page": (_home_page, False),
}


# ── Reading ───────────────────────────────────────────────────────────────


def image_key(image_id: uuid.UUID) -> str:
    return f"publisher/branding/{image_id}"


def _image(p: PublisherProfile | None, name: ImageName) -> PublicImage | None:
    image_id = getattr(p, f"{name}_id", None)
    if image_id is None:
        return None
    return PublicImage(
        url=f"/public/publisher/{name}/{image_id}",
        width=getattr(p, f"{name}_width") or 0,
        height=getattr(p, f"{name}_height") or 0,
    )


def _read(p: PublisherProfile | None) -> PublisherRead:
    return PublisherRead(
        name=p.name if p else None,
        about=p.about if p else None,
        contact_email=p.contact_email if p else None,
        website_url=p.website_url if p else None,
        address=p.address if p else None,
        whatsapp=p.whatsapp if p else None,
        accent=p.accent if p else None,
        home_page=p.home_page if p else HomePage.MARKETING,
        logo=_image(p, "logo"),
        cover=_image(p, "cover"),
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


async def of_journal(
    db: AsyncSession, journal_publisher: str | None
) -> JournalPublisher | None:
    """The install's publisher; None without a name, or if the journal names another."""
    row = await _row(db)
    if row is None or not row.name:
        return None
    named = (journal_publisher or "").strip()
    if named and named.casefold() != row.name.casefold():
        return None
    return JournalPublisher(
        name=row.name, home_page=row.home_page, logo=_image(row, "logo")
    )


async def image_object(
    db: AsyncSession, name: ImageName, image_id: uuid.UUID
) -> tuple[str, str]:
    """(storage key, media type) of the current image; an old id is 404."""
    row = await _row(db)
    media_type = getattr(row, f"{name}_media_type", None)
    if getattr(row, f"{name}_id", None) != image_id or not media_type:
        raise problem(404, "not-found", "Not Found", "Image not found")
    return image_key(image_id), media_type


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


def _set_image(
    row: PublisherProfile,
    name: ImageName,
    image_id: uuid.UUID | None,
    image: ProcessedImage | None,
) -> None:
    setattr(row, f"{name}_id", image_id)
    setattr(row, f"{name}_media_type", image.media_type if image else None)
    setattr(row, f"{name}_width", image.width if image else None)
    setattr(row, f"{name}_height", image.height if image else None)


async def upload_image(
    db: AsyncSession, name: ImageName, data: bytes, *, storage: StorageService
) -> PublisherRead:
    """Re-encode and store the image (a journal's rules); the old one goes."""
    try:
        image = await run_in_threadpool(process_image, data, _KINDS[name])
    except ValueError as exc:
        raise _invalid(
            getattr(exc, "status", 415), "Image Not Accepted", {"file": str(exc)}
        ) from None

    row = await _row_or_new(db)
    old = getattr(row, f"{name}_id")
    new = uuid.uuid4()
    await run_in_threadpool(
        storage.upload, image_key(new), io.BytesIO(image.data), image.media_type
    )
    _set_image(row, name, new, image)
    await db.commit()
    if old is not None:
        await run_in_threadpool(storage.delete_file, image_key(old))
    return _read(row)


async def delete_image(
    db: AsyncSession, name: ImageName, *, storage: StorageService
) -> PublisherRead:
    row = await _row(db)
    old = getattr(row, f"{name}_id", None)
    if row is None or old is None:
        return _read(row)
    _set_image(row, name, None, None)
    await db.commit()
    await run_in_threadpool(storage.delete_file, image_key(old))
    return _read(row)
