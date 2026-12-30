"""The public journal profile (SPEC-journal-setup R6). No sign-in."""

import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.apc import settings as apc_settings
from app.core.database import get_db
from app.core.dependencies import SITE_READS, limiter
from app.core.errors import problem
from app.journal_setup import site as journal_site
from app.journal_setup.catalog import ASSISTANTS, LICENSES
from app.journal_setup.service import ai_policy_summary, get_journal_settings
from app.models.journal import Journal
from app.models.publishing import Issue
from app.publisher import service as publisher
from app.schemas.journal_settings import OpenJournal, PublicAIPolicy, PublicJournal
from app.services.storage_service import open_for_download

router = APIRouter(prefix="/public/journals", tags=["public"])

_LICENSES = {lic.id: lic for lic in LICENSES}
_ASSISTANTS = {a.id: a for a in ASSISTANTS}


_NOT_FOUND = problem(404, "not-found", "Not Found", "Journal not found")


async def _public(db: AsyncSession, journal: Journal | None) -> PublicJournal:
    s = await get_journal_settings(db, journal.id) if journal else None
    if s is None:
        raise _NOT_FOUND
    site, board, indexers = await journal_site.public_site(db, journal)
    p = s.ai_policy
    license_ = _LICENSES.get(s.default_license or "")
    return PublicJournal(
        name=s.name,
        short_name=s.short_name,
        description=s.description,
        scope=s.scope,
        publisher=s.publisher,
        issn_print=s.issn_print,
        issn_online=s.issn_online,
        contact_email=s.contact_email,
        author_guidelines=s.author_guidelines,
        primary_language=s.primary_language,
        other_languages=list(s.other_languages),
        license=asdict(license_) if license_ else None,
        blind_mode=s.blind_mode,
        review_days=s.review_days,
        ai_policy=PublicAIPolicy(
            ai_enabled=p.ai_enabled,
            assistants=[asdict(_ASSISTANTS[a]) for a in p.allowed_assistants]
            if p.ai_enabled
            else [],
            local_only=p.local_only,
            providers=list(p.allowed_providers)
            if p.ai_enabled and not p.local_only
            else [],
            author_disclosure_required=p.author_disclosure_required,
            author_consent_required=p.author_consent_required,
            summary=ai_policy_summary(p),
        ),
        open_for_submissions=s.open_for_submissions,
        site=site,
        board=board,
        indexers=indexers,
        custom_domain=journal.custom_domain,
        published_by=await publisher.of_journal(db, s.publisher),
        apc=apc_settings.public(await apc_settings.get(db, journal.id)),
        has_issues=bool(
            await db.scalar(
                select(
                    exists().where(
                        Issue.journal_id == journal.id, Issue.status == "PUBLISHED"
                    )
                )
            )
        ),
    )


@router.get("", response_model=list[OpenJournal])
@limiter.limit(SITE_READS)
async def list_open_journals(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[OpenJournal]:
    """Journals open for submissions, by name: the submit page's picker."""
    journals = await db.scalars(
        select(Journal)
        .where(Journal.open_for_submissions.is_(True))
        .order_by(Journal.name)
    )
    return [OpenJournal.model_validate(j, from_attributes=True) for j in journals]


@router.get("/{short_name}", response_model=PublicJournal)
@limiter.limit(SITE_READS)
async def get_public_journal(
    request: Request,
    short_name: str,
    db: AsyncSession = Depends(get_db),
) -> PublicJournal:
    journal = await db.scalar(select(Journal).where(Journal.short_name == short_name))
    return await _public(db, journal)


@router.get("/by-domain/{host}", response_model=PublicJournal)
@limiter.limit(SITE_READS)
async def get_public_journal_by_domain(
    request: Request,
    host: str,
    db: AsyncSession = Depends(get_db),
) -> PublicJournal:
    """The journal served on a custom domain (SPEC-journal-setup R10)."""
    journal = await db.scalar(
        select(Journal).where(Journal.custom_domain == host.strip().lower().rstrip("."))
    )
    return await _public(db, journal)


@router.get("/{short_name}/assets/{asset_id}")
@limiter.limit("300/minute")
async def get_public_asset(
    request: Request,
    short_name: str,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """A branding image (SPEC-journal-setup R8). Assets never change, so cache hard."""
    asset = await journal_site.get_public_asset(db, short_name, asset_id)
    chunks, length = await open_for_download(db, asset.storage_key)
    headers = {
        "Cache-Control": "public, max-age=86400, immutable",
        "ETag": f'"{asset.id}"',
        "X-Content-Type-Options": "nosniff",
    }
    if length is not None:
        headers["Content-Length"] = str(length)
    return StreamingResponse(chunks, media_type=asset.media_type, headers=headers)


domains_router = APIRouter(prefix="/public/domains", tags=["public"])


@domains_router.get("/allowed", status_code=status.HTTP_200_OK)
async def domain_allowed(domain: str, db: AsyncSession = Depends(get_db)) -> dict:
    """
    For Caddy's on-demand TLS `ask` (SPEC-journal-setup R10): 200 only for a
    domain a journal has claimed, so nobody can make the server request
    certificates for arbitrary hosts. No rate limit: Caddy calls it from the
    internal network, and only when it has no certificate yet.
    """
    host = domain.strip().lower().rstrip(".")
    found = await db.scalar(select(Journal.id).where(Journal.custom_domain == host))
    if not found:
        raise _NOT_FOUND
    return {"domain": host}
