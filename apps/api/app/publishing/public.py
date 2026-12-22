"""
What publishing shows without sign-in (SPEC-publishing R6; task PB5).

Every response is built field by field from an allowlist (domain-model
ground rule 4): no email, no user id, no reviewer data. Only published
content: a draft issue or a scheduled article is 404; a withdrawn article is
410 with a tombstone. A machine-translated text is public only once
approved. The PDF is streamed from storage under the article's own path,
never redirected to a short-lived link (decision 4).
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Iterator, Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.file import File
from app.models.journal import Journal
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleGalley,
    ArticleReference,
    ArticleText,
    Issue,
)
from app.publishing.service import _not_found
from app.services.storage_service import open_for_download

PUBLIC_STATUSES = ("PUBLISHED", "WITHDRAWN")


class ArticleWithdrawnError(Exception):
    """A withdrawn article: the router answers 410 with this tombstone."""

    def __init__(self, tombstone: dict[str, Any]) -> None:
        self.tombstone = tombstone


async def journal_by_short_name(db: AsyncSession, short_name: str) -> Journal:
    journal = await db.scalar(select(Journal).where(Journal.short_name == short_name))
    if journal is None:
        raise _not_found("journal")
    return journal


def _issue_summary(issue: Issue) -> dict[str, Any]:
    return {
        "id": issue.id,
        "volume": issue.volume,
        "number": issue.number,
        "year": issue.year,
        "title": issue.title,
        "cover_date": issue.cover_date,
        "published_at": issue.published_at,
    }


def _journal_summary(journal: Journal) -> dict[str, Any]:
    return {
        "short_name": journal.short_name,
        "name": journal.name,
        "issn_print": journal.issn_print,
        "issn_online": journal.issn_online,
        "publisher": journal.publisher,
    }


async def _public_texts(
    db: AsyncSession, article_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ArticleText]]:
    found = await db.execute(
        select(ArticleText)
        .where(ArticleText.article_id.in_(article_ids))
        .order_by(ArticleText.language)
    )
    texts = defaultdict(list)
    for t in found.scalars():
        if not t.machine_translated or t.approved_at is not None:
            texts[t.article_id].append(t)
    return texts


def _title(texts: list[ArticleText], primary: str | None) -> str | None:
    by_language = {t.language: t.title for t in texts}
    return by_language.get(primary) or next(iter(by_language.values()), None)


async def _contributors(
    db: AsyncSession, article_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ArticleContributor]]:
    found = await db.execute(
        select(ArticleContributor)
        .where(ArticleContributor.article_id.in_(article_ids))
        .order_by(ArticleContributor.position)
    )
    people = defaultdict(list)
    for c in found.scalars():
        people[c.article_id].append(c)
    return people


def pdf_url(journal: Journal, article: Article) -> str:
    """On the platform host, under the article's path (decision 4)."""
    base = settings.public_web_url.rstrip("/")
    return f"{base}/j/{journal.short_name}/articles/{article.id}/pdf"


def page_url(journal: Journal, article: Article) -> str:
    base = settings.public_web_url.rstrip("/")
    return f"{base}/j/{journal.short_name}/articles/{article.id}"


# ── Issues ────────────────────────────────────────────────────────────────


async def published_issues(db: AsyncSession, short_name: str) -> list[dict[str, Any]]:
    journal = await journal_by_short_name(db, short_name)
    counts = (
        select(Article.issue_id, func.count(Article.id).label("n"))
        .where(Article.status.in_(PUBLIC_STATUSES))
        .group_by(Article.issue_id)
        .subquery()
    )
    rows = await db.execute(
        select(Issue, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.issue_id == Issue.id)
        .where(Issue.journal_id == journal.id, Issue.status == "PUBLISHED")
        .order_by(Issue.published_at.desc(), Issue.id)
    )
    return [{**_issue_summary(i), "article_count": n} for i, n in rows.tuples()]


async def _published_issue(
    db: AsyncSession, journal: Journal, issue_id: uuid.UUID
) -> Issue:
    issue = await db.get(Issue, issue_id)
    if issue is None or issue.journal_id != journal.id or issue.status != "PUBLISHED":
        raise _not_found("issue")
    return issue


async def table_of_contents(
    db: AsyncSession, short_name: str, issue_id: uuid.UUID
) -> dict[str, Any]:
    journal = await journal_by_short_name(db, short_name)
    issue = await _published_issue(db, journal, issue_id)
    found = await db.execute(
        select(Article)
        .where(Article.issue_id == issue.id, Article.status.in_(PUBLIC_STATUSES))
        .order_by(Article.position, Article.created_at)
    )
    rows = found.scalars().all()
    ids = [a.id for a in rows]
    texts = await _public_texts(db, ids)
    people = await _contributors(db, ids)
    articles = [
        {
            "id": a.id,
            "status": a.status,
            "title": _title(texts[a.id], journal.primary_language),
            "authors": [c.display_name for c in people[a.id]],
            "article_type": a.article_type,
            "doi": a.doi,
            "first_page": a.first_page,
            "last_page": a.last_page,
            "article_number": a.article_number,
        }
        for a in rows
    ]
    return {**_issue_summary(issue), "articles": articles}


# ── Articles ──────────────────────────────────────────────────────────────


async def _public_article(
    db: AsyncSession, journal: Journal, article_id: uuid.UUID
) -> Article:
    article = await db.get(Article, article_id)
    if (
        article is None
        or article.journal_id != journal.id
        or article.status not in PUBLIC_STATUSES
    ):
        raise _not_found("article")
    return article


async def _tombstone(
    db: AsyncSession, journal: Journal, article: Article
) -> dict[str, Any]:
    texts = (await _public_texts(db, [article.id]))[article.id]
    people = (await _contributors(db, [article.id]))[article.id]
    return {
        "id": article.id,
        "status": article.status,
        "title": _title(texts, journal.primary_language),
        "authors": [c.display_name for c in people],
        "doi": article.doi,
        "journal": _journal_summary(journal),
        "issue": _issue_summary(await db.get(Issue, article.issue_id)),
        "published_at": article.published_at,
        "withdrawn_at": article.withdrawn_at,
        "withdrawn_reason": article.withdrawn_reason,
    }


async def article(
    db: AsyncSession, short_name: str, article_id: uuid.UUID
) -> dict[str, Any]:
    journal = await journal_by_short_name(db, short_name)
    a = await _public_article(db, journal, article_id)
    if a.status == "WITHDRAWN":
        raise ArticleWithdrawnError(await _tombstone(db, journal, a))
    return (await article_views(db, [(journal, a)]))[a.id]


async def article_views(
    db: AsyncSession, published: Sequence[tuple[Journal, Article]]
) -> dict[uuid.UUID, dict[str, Any]]:
    """What `article` answers for each of these published articles, by article
    id. The number of queries doesn't grow with the number of articles."""
    ids = [a.id for _, a in published]
    issues = {
        i.id: i
        for i in await db.scalars(
            select(Issue).where(Issue.id.in_({a.issue_id for _, a in published}))
        )
    }
    texts = await _public_texts(db, ids)
    people = await _contributors(db, ids)
    affiliations = defaultdict(list)
    for x in await db.scalars(
        select(ArticleContributorAffiliation)
        .join(
            ArticleContributor,
            ArticleContributor.id == ArticleContributorAffiliation.contributor_id,
        )
        .where(ArticleContributor.article_id.in_(ids))
        .order_by(ArticleContributorAffiliation.position)
    ):
        affiliations[x.contributor_id].append(x)
    references = defaultdict(list)
    for r in await db.scalars(
        select(ArticleReference)
        .where(ArticleReference.article_id.in_(ids))
        .order_by(ArticleReference.position)
    ):
        references[r.article_id].append(r)

    return {
        a.id: {
            "id": a.id,
            "status": a.status,
            "journal": _journal_summary(journal),
            "issue": _issue_summary(issues[a.issue_id]),
            "texts": [
                {
                    "language": t.language,
                    "title": t.title,
                    "abstract": t.abstract,
                    "keywords": list(t.keywords),
                    "machine_translated": t.machine_translated,
                }
                for t in texts[a.id]
            ],
            "contributors": [
                {
                    "display_name": c.display_name,
                    "given_name": c.given_name,
                    "family_name": c.family_name,
                    "orcid": f"https://orcid.org/{c.orcid_id}" if c.orcid_id else None,
                    "orcid_verified": c.orcid_verified,
                    "is_corresponding": c.is_corresponding,
                    "credit_roles": list(c.credit_roles),
                    "affiliations": [
                        {
                            "name": x.name,
                            "ror": f"https://ror.org/{x.ror_id}" if x.ror_id else None,
                        }
                        for x in affiliations[c.id]
                    ],
                }
                for c in people[a.id]
            ],
            "references": [
                {"raw": r.raw, "doi": r.doi, "structured": r.structured}
                for r in references[a.id]
            ],
            "article_type": a.article_type,
            "license_url": a.license_url,
            "doi": a.doi,
            "doi_url": f"https://doi.org/{a.doi}" if a.doi else None,
            "first_page": a.first_page,
            "last_page": a.last_page,
            "article_number": a.article_number,
            "published_at": a.published_at,
            "updated_at": a.updated_at,
            "url": page_url(journal, a),
            "pdf_url": pdf_url(journal, a),
        }
        for journal, a in published
    }


# ── The PDF ───────────────────────────────────────────────────────────────


def _slug(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-") or "0"


async def pdf(
    db: AsyncSession, short_name: str, article_id: uuid.UUID
) -> tuple[Iterator[bytes], int | None, str]:
    """(chunks, length, file name) of the article's galley; closes `db`."""
    journal = await journal_by_short_name(db, short_name)
    a = await _public_article(db, journal, article_id)
    if a.status == "WITHDRAWN":
        raise ArticleWithdrawnError(await _tombstone(db, journal, a))
    galley = await db.scalar(
        select(File)
        .join(ArticleGalley, ArticleGalley.file_id == File.id)
        .where(ArticleGalley.article_id == a.id)
        .order_by(ArticleGalley.position, ArticleGalley.linked_at)
        .limit(1)
    )
    if galley is None:
        raise _not_found("PDF")
    issue = await db.get(Issue, a.issue_id)
    name = "-".join(
        _slug(x)
        for x in (
            journal.short_name,
            issue.volume or 0,
            issue.number or 0,
            a.position + 1,
        )
    )
    chunks, length = await open_for_download(db, galley.storage_key)
    return chunks, length, f"{name}.pdf"
