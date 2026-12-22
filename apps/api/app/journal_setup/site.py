"""
Branding images, the editorial board and the "Indexed in" badges of a
journal's public site (SPEC-journal-setup R8, R9). Routers call these; they
commit.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Sequence
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.events import Actor, emit
from app.journal_setup.branding import check_orcid, process_image
from app.journal_setup.events import SETTINGS_CHANGED
from app.models.journal import Journal
from app.models.journal_site import (
    AssetKind,
    JournalAsset,
    JournalBoardMember,
    JournalIndexer,
)
from app.schemas.journal_site import (
    AssetRead,
    BoardMemberRead,
    BoardMemberWrite,
    IndexerRead,
    IndexerWrite,
    PublicBoardMember,
    PublicImage,
    PublicIndexer,
    PublicSite,
    SiteRead,
)
from app.services.storage_service import StorageService
from app.submissions.service import problem


def _problem(
    code: int, title: str, detail: str, field: str | None = None
) -> HTTPException:
    body = {
        "type": "https://aksara.science/errors/validation",
        "title": title,
        "status": code,
        "detail": detail,
    }
    if field:
        body["errors"] = [{"field": field, "message": detail}]
    return HTTPException(status_code=code, detail=body)


def _not_found(what: str) -> HTTPException:
    return problem(404, "not-found", "Not Found", f"{what} not found")


def _record(db: AsyncSession, journal: Journal, user_id: uuid.UUID, field: str) -> None:
    """Every change is an event (spec boundary); images and names aren't copied."""
    emit(
        db,
        SETTINGS_CHANGED,
        journal_id=journal.id,
        actor=Actor.user(user_id),
        payload={"fields": [field], "changes": {}},
    )


_FIELD = {AssetKind.LOGO: "site_logo", AssetKind.COVER: "site_cover"}
_LIST_FIELD = {AssetKind.BOARD_PHOTO: "board", AssetKind.INDEXER_LOGO: "indexers"}


# ── Read ───────────────────────────────────────────────────────────────────


def asset_path(journal: Journal, asset: JournalAsset) -> str:
    return f"/public/journals/{journal.short_name}/assets/{asset.id}"


def _image(journal: Journal, asset: JournalAsset | None) -> PublicImage | None:
    if asset is None:
        return None
    return PublicImage(
        url=asset_path(journal, asset), width=asset.width, height=asset.height
    )


async def _assets(
    db: AsyncSession, journal_id: uuid.UUID
) -> dict[uuid.UUID, JournalAsset]:
    rows = await db.scalars(
        select(JournalAsset).where(JournalAsset.journal_id == journal_id)
    )
    return {a.id: a for a in rows}


async def _board(db: AsyncSession, journal_id: uuid.UUID) -> list[JournalBoardMember]:
    rows = await db.scalars(
        select(JournalBoardMember)
        .where(JournalBoardMember.journal_id == journal_id)
        .order_by(JournalBoardMember.position, JournalBoardMember.created_at)
    )
    return list(rows)


async def _indexers(db: AsyncSession, journal_id: uuid.UUID) -> list[JournalIndexer]:
    rows = await db.scalars(
        select(JournalIndexer)
        .where(JournalIndexer.journal_id == journal_id)
        .order_by(JournalIndexer.position, JournalIndexer.created_at)
    )
    return list(rows)


def _single(
    assets: dict[uuid.UUID, JournalAsset], kind: AssetKind
) -> JournalAsset | None:
    return next((a for a in assets.values() if a.kind == kind), None)


async def public_site(
    db: AsyncSession, journal: Journal
) -> tuple[PublicSite, list[PublicBoardMember], list[PublicIndexer]]:
    assets = await _assets(db, journal.id)
    site = PublicSite(
        template=journal.site_template,
        font=journal.site_font,
        accent=journal.site_accent,
        logo=_image(journal, _single(assets, AssetKind.LOGO)),
        cover=_image(journal, _single(assets, AssetKind.COVER)),
    )
    board = [
        PublicBoardMember(
            name=m.name,
            title=m.title,
            affiliation=m.affiliation,
            orcid_ref=m.orcid_ref,
            photo=_image(journal, assets.get(m.photo_asset_id))
            if m.photo_asset_id
            else None,
        )
        for m in await _board(db, journal.id)
    ]
    indexers = [
        PublicIndexer(
            name=i.name,
            url=i.url,
            logo=_image(journal, assets.get(i.logo_asset_id))
            if i.logo_asset_id
            else None,
            badge_url=i.badge_url,
        )
        for i in await _indexers(db, journal.id)
    ]
    return site, board, indexers


def _asset_read(journal: Journal, a: JournalAsset | None) -> AssetRead | None:
    if a is None:
        return None
    return AssetRead(
        id=a.id, kind=a.kind, url=asset_path(journal, a), width=a.width, height=a.height
    )


def _member_read(
    journal: Journal, m: JournalBoardMember, assets: dict[uuid.UUID, JournalAsset]
) -> BoardMemberRead:
    photo = assets.get(m.photo_asset_id) if m.photo_asset_id else None
    return BoardMemberRead(
        id=m.id,
        name=m.name,
        title=m.title,
        affiliation=m.affiliation,
        orcid_ref=m.orcid_ref,
        photo=_image(journal, photo),
        photo_asset_id=m.photo_asset_id,
        position=m.position,
    )


def _indexer_read(
    journal: Journal, i: JournalIndexer, assets: dict[uuid.UUID, JournalAsset]
) -> IndexerRead:
    logo = assets.get(i.logo_asset_id) if i.logo_asset_id else None
    return IndexerRead(
        id=i.id,
        name=i.name,
        url=i.url,
        logo=_image(journal, logo),
        badge_url=i.badge_url,
        logo_asset_id=i.logo_asset_id,
        position=i.position,
    )


async def site_view(db: AsyncSession, journal: Journal) -> SiteRead:
    assets = await _assets(db, journal.id)
    return SiteRead(
        logo=_asset_read(journal, _single(assets, AssetKind.LOGO)),
        cover=_asset_read(journal, _single(assets, AssetKind.COVER)),
        board=[_member_read(journal, m, assets) for m in await _board(db, journal.id)],
        indexers=[
            _indexer_read(journal, i, assets) for i in await _indexers(db, journal.id)
        ],
    )


async def get_public_asset(
    db: AsyncSession, short_name: str, asset_id: uuid.UUID
) -> JournalAsset:
    asset = await db.scalar(
        select(JournalAsset)
        .join(Journal, Journal.id == JournalAsset.journal_id)
        .where(Journal.short_name == short_name, JournalAsset.id == asset_id)
    )
    if asset is None:
        raise _not_found("Image")
    return asset


# ── Images ─────────────────────────────────────────────────────────────────


async def upload_asset(
    db: AsyncSession,
    journal: Journal,
    kind: AssetKind,
    data: bytes,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> AssetRead:
    """Re-encode and store an image. A new logo or cover replaces the old one."""
    try:
        image = process_image(data, kind)
    except ValueError as exc:
        code = getattr(exc, "status", 415)
        raise _problem(code, "Image Not Accepted", str(exc), "file") from None

    old = None
    if kind in (AssetKind.LOGO, AssetKind.COVER):
        old = await db.scalar(
            select(JournalAsset).where(
                JournalAsset.journal_id == journal.id, JournalAsset.kind == kind
            )
        )
    asset_id = uuid.uuid4()
    key = f"journals/{journal.id}/branding/{asset_id}"
    await run_in_threadpool(
        storage.upload, key, io.BytesIO(image.data), image.media_type
    )
    if old is not None:
        await db.delete(old)
        await db.flush()  # free the one-logo slot before inserting
    asset = JournalAsset(
        id=asset_id,
        journal_id=journal.id,
        kind=kind,
        storage_key=key,
        media_type=image.media_type,
        width=image.width,
        height=image.height,
        size=len(image.data),
        created_by=user_id,
    )
    db.add(asset)
    if kind in _FIELD:
        _record(db, journal, user_id, _FIELD[kind])
    await db.commit()
    if old is not None:
        await run_in_threadpool(storage.delete_file, old.storage_key)
    return _asset_read(journal, asset)


async def delete_asset(
    db: AsyncSession,
    journal: Journal,
    asset_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> None:
    asset = await db.get(JournalAsset, asset_id)
    if asset is None or asset.journal_id != journal.id:
        raise _not_found("Image")
    await db.delete(asset)
    _record(db, journal, user_id, _FIELD.get(asset.kind, _LIST_FIELD[asset.kind]))
    await db.commit()
    await run_in_threadpool(storage.delete_file, asset.storage_key)


# ── Editorial board ────────────────────────────────────────────────────────


async def _checked(db: AsyncSession, journal: Journal, body: BoardMemberWrite) -> dict:
    values = body.model_dump()
    values["name"] = values["name"].strip()
    if not values["name"]:
        raise _problem(
            422, "Invalid Board Member", "A board member needs a name", "name"
        )
    for field in ("title", "affiliation"):
        values[field] = (values[field] or "").strip() or None
    if values["orcid_ref"]:
        try:
            values["orcid_ref"] = check_orcid(values["orcid_ref"])
        except ValueError as exc:
            raise _problem(422, "Invalid Board Member", str(exc), "orcid_ref") from None
    else:
        values["orcid_ref"] = None
    if values["photo_asset_id"]:
        photo = await db.get(JournalAsset, values["photo_asset_id"])
        if (
            photo is None
            or photo.journal_id != journal.id
            or photo.kind != AssetKind.BOARD_PHOTO
        ):
            raise _problem(
                422,
                "Invalid Board Member",
                "Upload the photo as a board photo first",
                "photo_asset_id",
            )
    return values


async def _member(
    db: AsyncSession, journal: Journal, member_id: uuid.UUID
) -> JournalBoardMember:
    m = await db.get(JournalBoardMember, member_id)
    if m is None or m.journal_id != journal.id:
        raise _not_found("Board member")
    return m


async def add_member(
    db: AsyncSession, journal: Journal, body: BoardMemberWrite, *, user_id: uuid.UUID
) -> SiteRead:
    values = await _checked(db, journal, body)
    board = await _board(db, journal.id)
    db.add(
        JournalBoardMember(
            journal_id=journal.id,
            position=(board[-1].position + 1) if board else 0,
            **values,
        )
    )
    _record(db, journal, user_id, "board")
    await db.commit()
    return await site_view(db, journal)


async def update_member(
    db: AsyncSession,
    journal: Journal,
    member_id: uuid.UUID,
    body: BoardMemberWrite,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> SiteRead:
    m = await _member(db, journal, member_id)
    values = await _checked(db, journal, body)
    replaced = (
        m.photo_asset_id if m.photo_asset_id != values["photo_asset_id"] else None
    )
    for k, v in values.items():
        setattr(m, k, v)
    _record(db, journal, user_id, "board")
    await db.commit()
    if replaced:
        await _drop_unused_photo(db, replaced, storage)
    return await site_view(db, journal)


async def remove_member(
    db: AsyncSession,
    journal: Journal,
    member_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> SiteRead:
    m = await _member(db, journal, member_id)
    photo_id = m.photo_asset_id
    await db.delete(m)
    _record(db, journal, user_id, "board")
    await db.commit()
    if photo_id:
        await _drop_unused_photo(db, photo_id, storage)
    return await site_view(db, journal)


async def _drop_unused_photo(
    db: AsyncSession, asset_id: uuid.UUID, storage: StorageService
) -> None:
    in_use = await db.scalar(
        select(JournalBoardMember.id).where(
            JournalBoardMember.photo_asset_id == asset_id
        )
    )
    if in_use:
        return
    asset = await db.get(JournalAsset, asset_id)
    if asset is not None:
        await db.delete(asset)
        await db.commit()
        await run_in_threadpool(storage.delete_file, asset.storage_key)


async def reorder(
    db: AsyncSession, journal: Journal, ids: Sequence[uuid.UUID], *, user_id: uuid.UUID
) -> SiteRead:
    board = await _board(db, journal.id)
    if sorted(ids) != sorted(m.id for m in board):
        raise _problem(
            422, "Invalid Order", "Send every board member exactly once", "ids"
        )
    by_id = {m.id: m for m in board}
    for position, member_id in enumerate(ids):
        by_id[member_id].position = position
    _record(db, journal, user_id, "board")
    await db.commit()
    return await site_view(db, journal)


# ── Indexing badges ────────────────────────────────────────────────────────

MAX_INDEXERS = 30
# Badge images are hotlinked, so only these hosts may serve them. Keep in
# sync with apps/web/src/lib/badge-embed.ts (the CSP img-src allows them).
BADGE_HOSTS = frozenset({"www.scimagojr.com", "scimagojr.com", "openjr.org"})


def _bad_indexer(detail: str, field: str) -> HTTPException:
    return _problem(422, "Invalid Indexing Entry", detail, field)


async def _checked_indexer(
    db: AsyncSession, journal: Journal, body: IndexerWrite
) -> dict:
    values = body.model_dump()
    values["name"] = values["name"].strip()
    if not values["name"]:
        raise _bad_indexer("An indexing entry needs a name", "name")
    values["url"] = values["url"].strip()
    parts = urlsplit(values["url"])
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise _bad_indexer("Give a full web address starting with https://", "url")
    values["badge_url"] = (values["badge_url"] or "").strip() or None
    if values["badge_url"]:
        badge = urlsplit(values["badge_url"])
        if badge.scheme != "https" or badge.hostname not in BADGE_HOSTS:
            raise _bad_indexer(
                "Badges can only come from: " + ", ".join(sorted(BADGE_HOSTS)),
                "badge_url",
            )
    if values["logo_asset_id"]:
        logo = await db.get(JournalAsset, values["logo_asset_id"])
        if (
            logo is None
            or logo.journal_id != journal.id
            or logo.kind != AssetKind.INDEXER_LOGO
        ):
            raise _bad_indexer(
                "Upload the logo as an indexing logo first", "logo_asset_id"
            )
    return values


async def _indexer(
    db: AsyncSession, journal: Journal, indexer_id: uuid.UUID
) -> JournalIndexer:
    i = await db.get(JournalIndexer, indexer_id)
    if i is None or i.journal_id != journal.id:
        raise _not_found("Indexing entry")
    return i


async def _drop_unused_logo(
    db: AsyncSession, asset_id: uuid.UUID, storage: StorageService
) -> None:
    in_use = await db.scalar(
        select(JournalIndexer.id).where(JournalIndexer.logo_asset_id == asset_id)
    )
    if in_use:
        return
    asset = await db.get(JournalAsset, asset_id)
    if asset is not None:
        await db.delete(asset)
        await db.commit()
        await run_in_threadpool(storage.delete_file, asset.storage_key)


async def add_indexer(
    db: AsyncSession, journal: Journal, body: IndexerWrite, *, user_id: uuid.UUID
) -> SiteRead:
    values = await _checked_indexer(db, journal, body)
    current = await _indexers(db, journal.id)
    if len(current) >= MAX_INDEXERS:
        raise _bad_indexer(
            f"A journal can list at most {MAX_INDEXERS} indexing entries", "name"
        )
    db.add(
        JournalIndexer(
            journal_id=journal.id,
            position=(current[-1].position + 1) if current else 0,
            **values,
        )
    )
    _record(db, journal, user_id, "indexers")
    await db.commit()
    return await site_view(db, journal)


async def update_indexer(
    db: AsyncSession,
    journal: Journal,
    indexer_id: uuid.UUID,
    body: IndexerWrite,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> SiteRead:
    i = await _indexer(db, journal, indexer_id)
    values = await _checked_indexer(db, journal, body)
    replaced = i.logo_asset_id if i.logo_asset_id != values["logo_asset_id"] else None
    for k, v in values.items():
        setattr(i, k, v)
    _record(db, journal, user_id, "indexers")
    await db.commit()
    if replaced:
        await _drop_unused_logo(db, replaced, storage)
    return await site_view(db, journal)


async def remove_indexer(
    db: AsyncSession,
    journal: Journal,
    indexer_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    storage: StorageService,
) -> SiteRead:
    i = await _indexer(db, journal, indexer_id)
    logo_id = i.logo_asset_id
    await db.delete(i)
    _record(db, journal, user_id, "indexers")
    await db.commit()
    if logo_id:
        await _drop_unused_logo(db, logo_id, storage)
    return await site_view(db, journal)


async def reorder_indexers(
    db: AsyncSession, journal: Journal, ids: Sequence[uuid.UUID], *, user_id: uuid.UUID
) -> SiteRead:
    current = await _indexers(db, journal.id)
    if sorted(ids) != sorted(i.id for i in current):
        raise _problem(
            422, "Invalid Order", "Send every indexing entry exactly once", "ids"
        )
    by_id = {i.id: i for i in current}
    for position, indexer_id in enumerate(ids):
        by_id[indexer_id].position = position
    _record(db, journal, user_id, "indexers")
    await db.commit()
    return await site_view(db, journal)
