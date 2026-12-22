"""
Issues, scheduling and hand entry (SPEC-publishing R1, R2; task PB2).

`create_article` is the only way an article row appears (domain-model ground
rule 4): the editorial path copies the accepted version's snapshot and links
its signed-off galley; hand entry takes the same shape from a form and stores
its own PDF; `ojs-import` calls it through `import_article` (OI5, at the
end). Unscheduling deletes the article,
which was never public (both sources: see the PB1 notes), and an editorial
manuscript goes back to production.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import _platform_and_journal_roles
from app.editorial_workflow.state import transition
from app.events import Actor, emit
from app.files.pdf_anonymize import PdfAnonymizeError, strip_active_content
from app.files.service import FileService, check_upload
from app.identity.orcid import valid_orcid_id
from app.models.file import File, FileStage
from app.models.journal import Journal
from app.models.journal_membership import RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleGalley,
    ArticleReference,
    ArticleText,
    Issue,
)
from app.models.user import User
from app.production.views import progress
from app.publishing import events
from app.publishing.catalog import (
    IMPORT_CHECK,
    IMPORTED_SOURCES,
    PUBLISH_CHECK,
    PUBLISHERS,
)
from app.schemas.publishing import ArticleEdit, ArticleIn, IssueIn
from app.submissions.service import problem


def _not_found(what: str) -> HTTPException:
    return problem(404, "not-found", "Not Found", f"No such {what}")


def _invalid(field: str, message: str) -> HTTPException:
    return problem(422, "validation", "Invalid Request", message, {field: message})


# ── Who ───────────────────────────────────────────────────────────────────


async def require_publisher(
    db: AsyncSession, journal_id: uuid.UUID, user: User
) -> Journal:
    """The journal, for its manager or editor-in-chief (or a super admin);
    404 for no journal, 403 otherwise, like `require_journal_role`."""
    journal = await db.get(Journal, journal_id)
    if journal is None:
        raise _not_found("journal")
    platform, roles = await _platform_and_journal_roles(db, user.id, journal_id)
    if RoleEnum.SUPER_ADMIN not in platform and not roles & PUBLISHERS:
        raise problem(
            403,
            "forbidden",
            "Forbidden",
            "Only the journal manager or the editor-in-chief runs issues",
        )
    return journal


async def _issue(
    db: AsyncSession, issue_id: uuid.UUID, user: User, *, lock: bool = False
) -> Issue:
    query = select(Issue).where(Issue.id == issue_id)
    issue = await db.scalar(query.with_for_update() if lock else query)
    if issue is None:
        raise _not_found("issue")
    await require_publisher(db, issue.journal_id, user)
    return issue


def _draft(issue: Issue) -> None:
    if issue.status != "DRAFT":
        raise problem(
            409,
            "issue-published",
            "Issue Published",
            "Articles are added to an issue before it is published",
        )


# ── Issues (R1) ───────────────────────────────────────────────────────────


async def create_issue(
    db: AsyncSession, journal_id: uuid.UUID, user: User, body: IssueIn
) -> Issue:
    await require_publisher(db, journal_id, user)
    clash = await db.scalar(
        select(Issue.id).where(
            Issue.journal_id == journal_id,
            Issue.volume.is_not_distinct_from(body.volume),
            Issue.number.is_not_distinct_from(body.number),
        )
    )
    if clash is not None:
        raise problem(
            409,
            "issue-exists",
            "Issue Exists",
            "The journal already has an issue with this volume and number",
        )
    issue = Issue(journal_id=journal_id, **body.model_dump())
    db.add(issue)
    await db.commit()
    await db.refresh(issue)
    return issue


async def list_issues(
    db: AsyncSession, journal_id: uuid.UUID, user: User
) -> list[Issue]:
    await require_publisher(db, journal_id, user)
    found = await db.execute(
        select(Issue)
        .where(Issue.journal_id == journal_id)
        .order_by(Issue.created_at.desc(), Issue.id)
    )
    return list(found.scalars())


async def _articles(db: AsyncSession, issue: Issue) -> list[Article]:
    found = await db.execute(
        select(Article)
        .where(Article.issue_id == issue.id)
        .order_by(Article.position, Article.created_at)
    )
    return list(found.scalars())


async def titles_of(
    db: AsyncSession, articles: list[Article], primary: str | None
) -> dict[uuid.UUID, str | None]:
    texts: dict[uuid.UUID, dict[str, str | None]] = {a.id: {} for a in articles}
    found = await db.execute(
        select(ArticleText).where(ArticleText.article_id.in_(list(texts)))
    )
    for t in found.scalars():
        texts[t.article_id][t.language] = t.title
    return {
        article_id: titles.get(primary) or next(iter(titles.values()), None)
        for article_id, titles in texts.items()
    }


async def issue_detail(
    db: AsyncSession, issue_id: uuid.UUID, user: User
) -> tuple[Issue, list[dict[str, Any]]]:
    issue = await _issue(db, issue_id, user)
    journal = await db.get(Journal, issue.journal_id)
    articles = await _articles(db, issue)
    titles = await titles_of(db, articles, journal.primary_language)
    with_galley = set(
        (
            await db.execute(
                select(ArticleGalley.article_id).where(
                    ArticleGalley.article_id.in_([a.id for a in articles])
                )
            )
        ).scalars()
    )
    rows = [
        {
            "id": a.id,
            "title": titles[a.id],
            "source": a.source,
            "status": a.status,
            "position": a.position,
            "manuscript_id": a.manuscript_id,
            "has_galley": a.id in with_galley,
        }
        for a in articles
    ]
    return issue, rows


async def reorder(
    db: AsyncSession, issue_id: uuid.UUID, user: User, article_ids: list[uuid.UUID]
) -> None:
    issue = await _issue(db, issue_id, user, lock=True)
    articles = {a.id: a for a in await _articles(db, issue)}
    if len(article_ids) != len(articles) or set(article_ids) != set(articles):
        raise _invalid("article_ids", "List every article of the issue once")
    for position, article_id in enumerate(article_ids):
        articles[article_id].position = position
        # The issue's table of contents changed (R3)
        _touch(articles[article_id])
    await db.commit()


# ── One way to create an article (R2) ─────────────────────────────────────


_SCALARS = (
    "article_type",
    "license_url",
    "doi",
    "first_page",
    "last_page",
    "article_number",
)


def _typed_contributors(contributors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Contributors from a request: a typed iD arrives as `orcid_ref` (no
    request carries `orcid_id`, SPEC-identity R4) and is never verified."""
    return [
        {
            **{k: v for k, v in c.items() if k != "orcid_ref"},
            "orcid_id": c.get("orcid_ref"),
            "orcid_verified": False,
        }
        for c in contributors
    ]


def _check_orcids(contributors: list[dict[str, Any]]) -> None:
    for c in contributors:
        if c.get("orcid_id") and not valid_orcid_id(c["orcid_id"]):
            raise _invalid("orcid_id", "Not a valid ORCID iD")


async def _write_texts(
    db: AsyncSession, article: Article, texts: list[dict[str, Any]]
) -> None:
    """Per language, in place: a machine-translated text keeps its flags when
    edited (approval is PB8's); languages left out are removed."""
    current = {
        t.language: t
        for t in (
            await db.execute(
                select(ArticleText).where(ArticleText.article_id == article.id)
            )
        ).scalars()
    }
    wanted = {t["language"] for t in texts}
    for language, row in current.items():
        if language not in wanted:
            await db.delete(row)
    for t in texts:
        row = current.get(t["language"])
        if row is None:
            row = ArticleText(article_id=article.id, language=t["language"])
            db.add(row)
        row.title = t.get("title")
        row.abstract = t.get("abstract")
        row.keywords = list(t.get("keywords") or [])
        if t.get("machine_translated"):
            # From the snapshot: an approved translation stays approved
            # (submissions M2 delta 1). An edit never sends this key.
            row.machine_translated = True
            row.ai_run_id = uuid.UUID(t["ai_run_id"]) if t.get("ai_run_id") else None
            row.approved_at = (
                datetime.fromisoformat(t["approved_at"])
                if t.get("approved_at")
                else None
            )


async def _write_contributors(
    db: AsyncSession, article: Article, contributors: list[dict[str, Any]]
) -> None:
    """Replaces every contributor and affiliation, in the given order."""
    await db.execute(
        delete(ArticleContributor).where(ArticleContributor.article_id == article.id)
    )
    for position, c in enumerate(contributors, start=1):
        contributor = ArticleContributor(
            article_id=article.id,
            position=position,
            given_name=c.get("given_name"),
            family_name=c.get("family_name"),
            display_name=c["display_name"],
            orcid_id=c.get("orcid_id"),
            orcid_verified=bool(c.get("orcid_verified")),
            credit_roles=list(c.get("credit_roles") or []),
            is_corresponding=bool(c.get("is_corresponding")),
        )
        db.add(contributor)
        await db.flush()
        for n, a in enumerate(c.get("affiliations") or [], start=1):
            db.add(
                ArticleContributorAffiliation(
                    contributor_id=contributor.id,
                    position=n,
                    name=a["name"],
                    ror_id=a.get("ror_id"),
                )
            )


async def _write_references(
    db: AsyncSession, article: Article, references: list[str]
) -> None:
    await db.execute(
        delete(ArticleReference).where(ArticleReference.article_id == article.id)
    )
    kept = [r for r in references if r and r.strip()]
    for position, raw in enumerate(kept, start=1):
        db.add(ArticleReference(article_id=article.id, position=position, raw=raw))


def _touch(article: Article) -> None:
    """Every change indexing reads bumps `updated_at`, also when only child
    rows changed (R3: it is the OAI datestamp)."""
    article.updated_at = datetime.now(UTC)


async def _next_position(db: AsyncSession, issue: Issue) -> int:
    last = await db.scalar(
        select(func.max(Article.position)).where(Article.issue_id == issue.id)
    )
    return (last + 1) if last is not None else 0


async def create_article(
    db: AsyncSession,
    *,
    journal_id: uuid.UUID,
    issue: Issue,
    source: str,
    fields: dict[str, Any],
    manuscript_id: uuid.UUID | None = None,
) -> Article:
    """The article and its frozen rows from `fields` (the shape of
    `ArticleIn`, without the issue). Galleys are linked by the caller."""
    _check_orcids(fields.get("contributors", []))
    article = Article(
        journal_id=journal_id,
        issue_id=issue.id,
        manuscript_id=manuscript_id,
        source=source,
        position=await _next_position(db, issue),
        **{k: fields.get(k) for k in _SCALARS},
    )
    db.add(article)
    await db.flush()
    await _write_texts(db, article, fields.get("texts", []))
    await _write_contributors(db, article, fields.get("contributors", []))
    await _write_references(db, article, fields.get("references", []))
    await db.flush()
    return article


def _from_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The accepted version's snapshot in `create_article`'s shape (R2).
    Emails and user ids are left behind: this is the public record."""
    license_ = snapshot.get("license") or {}
    return {
        "texts": snapshot.get("texts", []),
        "contributors": [
            {
                k: c.get(k)
                for k in (
                    "given_name",
                    "family_name",
                    "display_name",
                    "orcid_id",
                    "orcid_verified",
                    "credit_roles",
                    "is_corresponding",
                    "affiliations",
                )
            }
            for c in sorted(
                snapshot.get("contributors", []), key=lambda c: c.get("position", 0)
            )
        ],
        "references": snapshot.get("references", []),
        "license_url": license_.get("url"),
    }


async def schedule(
    db: AsyncSession, issue_id: uuid.UUID, user: User, manuscript_id: uuid.UUID
) -> Article:
    """An editorial article from a manuscript with a signed-off galley."""
    issue = await _issue(db, issue_id, user, lock=True)
    _draft(issue)
    m = await db.scalar(
        select(Manuscript).where(Manuscript.id == manuscript_id).with_for_update()
    )
    if m is None or m.journal_id != issue.journal_id:
        raise _not_found("manuscript")
    if m.editorial_state != EditorialState.IN_PRODUCTION.value:
        raise problem(
            409,
            "invalid-transition",
            "Invalid Transition",
            f"A manuscript in {m.editorial_state} can't be scheduled",
        )
    p = await progress(db, m)
    galley = p.current_galley
    if galley is None or not p.signed_off(galley):
        raise problem(
            409,
            "no-signed-off-galley",
            "No Signed-Off Galley",
            "Its current galley has to be signed off in production first",
        )
    version = await db.scalar(
        select(ManuscriptVersion)
        .where(ManuscriptVersion.manuscript_id == m.id)
        .order_by(ManuscriptVersion.number.desc())
        .limit(1)
    )
    actor = Actor.user(user.id)
    # Checks the roles again, and that an author never acts as staff (path 9)
    await transition(db, m, EditorialState.SCHEDULED, actor, {})
    article = await create_article(
        db,
        journal_id=m.journal_id,
        issue=issue,
        source="EDITORIAL",
        fields=_from_snapshot(version.snapshot or {}),
        manuscript_id=m.id,
    )
    db.add(ArticleGalley(article_id=article.id, file_id=galley.id))
    emit(
        db,
        events.ARTICLE_SCHEDULED,
        actor=actor,
        journal_id=m.journal_id,
        manuscript_id=m.id,
        payload={"article_id": article.id},
    )
    await db.commit()
    await db.refresh(article)
    return article


async def enter_by_hand(
    db: AsyncSession,
    journal_id: uuid.UUID,
    user: User,
    body: ArticleIn,
    *,
    data: bytes,
    filename: str,
) -> Article:
    """A back-catalogue article with its PDF (R2 `MANUAL`). The file is
    checked and cleaned before anything is written."""
    await require_publisher(db, journal_id, user)
    issue = await _issue(db, body.issue_id, user, lock=True)
    if issue.journal_id != journal_id:
        raise _not_found("issue")
    _draft(issue)
    check_upload(FileStage.GALLEY, data)
    try:
        clean = strip_active_content(data)
    except PdfAnonymizeError as exc:
        raise _invalid("file", str(exc)) from exc

    article = await create_article(
        db,
        journal_id=journal_id,
        issue=issue,
        source="MANUAL",
        fields={
            **body.model_dump(exclude={"issue_id", "contributors"}),
            "contributors": _typed_contributors(
                body.model_dump(include={"contributors"})["contributors"]
            ),
        },
    )
    f = await FileService(db).add_article_galley(
        journal_id=journal_id,
        article_id=article.id,
        data=clean,
        original_filename=filename,
        uploaded_by=user.id,
    )
    db.add(ArticleGalley(article_id=article.id, file_id=f.id))
    emit(
        db,
        events.ARTICLE_SCHEDULED,
        actor=Actor.user(user.id),
        journal_id=journal_id,
        payload={"article_id": article.id},
    )
    await db.commit()
    await db.refresh(article)
    return article


async def get_article(db: AsyncSession, article_id: uuid.UUID, user: User) -> Article:
    article = await db.get(Article, article_id)
    if article is None:
        raise _not_found("article")
    await require_publisher(db, article.journal_id, user)
    return article


async def unschedule(db: AsyncSession, article_id: uuid.UUID, user: User) -> None:
    article = await db.scalar(
        select(Article).where(Article.id == article_id).with_for_update()
    )
    if article is None:
        raise _not_found("article")
    await require_publisher(db, article.journal_id, user)
    if article.status != "SCHEDULED":
        raise problem(
            409,
            "article-published",
            "Article Published",
            "A published article is withdrawn, not unscheduled",
        )
    actor = Actor.user(user.id)
    if article.manuscript_id is not None:
        m = await db.get(Manuscript, article.manuscript_id)
        await transition(db, m, EditorialState.IN_PRODUCTION, actor, {})
    emit(
        db,
        events.ARTICLE_UNSCHEDULED,
        actor=actor,
        journal_id=article.journal_id,
        manuscript_id=article.manuscript_id,
        payload={"article_id": article.id},
    )
    # Never public, so it goes (with its rows, and a manual article's own
    # galley file); an editorial galley stays with its manuscript.
    await db.delete(article)
    await db.commit()


# ── Editing (R3) ──────────────────────────────────────────────────────────


def _emit_updated(
    db: AsyncSession, article: Article, user: User, fields: list[str]
) -> None:
    """After publishing every save is an update indexing re-deposits (R3)."""
    if article.status == "PUBLISHED" and fields:
        emit(
            db,
            events.ARTICLE_UPDATED,
            actor=Actor.user(user.id),
            journal_id=article.journal_id,
            manuscript_id=article.manuscript_id,
            payload={"article_id": article.id, "fields": sorted(fields)},
        )


async def edit_article(
    db: AsyncSession, article_id: uuid.UUID, user: User, body: ArticleEdit
) -> Article:
    """Only the fields sent change. The manuscript is never touched (ground
    rule 1); the issue of a published article never changes."""
    article = await db.scalar(
        select(Article).where(Article.id == article_id).with_for_update()
    )
    if article is None:
        raise _not_found("article")
    await require_publisher(db, article.journal_id, user)
    sent = body.model_fields_set
    given = body.model_dump(include=sent)
    if "texts" in sent and not given["texts"]:
        raise _invalid("texts", "An article needs at least one title")
    for k in ("contributors", "references"):
        if k in sent and given[k] is None:
            given[k] = []
    if "contributors" in sent:
        given["contributors"] = _typed_contributors(given["contributors"])
        # An iD verified by sign-in (copied from the manuscript) stays verified
        # when the same iD is sent again; a newly typed one never is.
        verified = set(
            (
                await db.execute(
                    select(ArticleContributor.orcid_id).where(
                        ArticleContributor.article_id == article.id,
                        ArticleContributor.orcid_verified.is_(True),
                    )
                )
            ).scalars()
        )
        for c in given["contributors"]:
            c["orcid_verified"] = c["orcid_id"] in verified

    pages = {
        k: given.get(k, getattr(article, k))
        for k in ("first_page", "last_page", "article_number")
    }
    if pages["article_number"] and (pages["first_page"] or pages["last_page"]):
        raise _invalid("article_number", "Give pages or an article number, not both")
    if "contributors" in sent:
        _check_orcids(given["contributors"])

    if "issue_id" in sent and body.issue_id != article.issue_id:
        if article.status != "SCHEDULED":
            raise problem(
                409,
                "issue-fixed",
                "Issue Fixed",
                "A published article stays in its issue",
            )
        target = await _issue(db, body.issue_id, user, lock=True)
        if target.journal_id != article.journal_id:
            raise _not_found("issue")
        _draft(target)
        article.issue_id = target.id
        article.position = await _next_position(db, target)

    for k in _SCALARS:
        if k in sent and k != "doi":
            setattr(article, k, given[k])
    if "texts" in sent:
        await _write_texts(db, article, given["texts"])
    if "contributors" in sent:
        await _write_contributors(db, article, given["contributors"])
    if "references" in sent:
        await _write_references(db, article, given["references"])
    _touch(article)
    _emit_updated(db, article, user, list(sent))
    await db.commit()
    await db.refresh(article)
    return article


# ── The DOI (R3) ──────────────────────────────────────────────────────────

_DOI = re.compile(r"^10\.\d{4,9}/\S+$")


async def apply_doi(db: AsyncSession, article: Article, doi: str | None) -> None:
    """The only way a DOI is written (R3); `indexing` calls it too. Unique
    ignoring case; refused once a deposit was accepted. No commit."""
    if article.doi_registered_at is not None:
        raise problem(
            409,
            "doi-registered",
            "DOI Registered",
            "This DOI is registered with Crossref and can't change",
        )
    doi = (doi or "").strip() or None
    if doi is not None:
        if not _DOI.match(doi):
            raise _invalid("doi", "A DOI looks like 10.1234/something")
        taken = await db.scalar(
            select(Article.id).where(
                func.lower(Article.doi) == doi.lower(), Article.id != article.id
            )
        )
        if taken is not None:
            raise problem(409, "doi-taken", "DOI Taken", "Another article has this DOI")
    article.doi = doi
    _touch(article)


async def set_doi(
    db: AsyncSession, article_id: uuid.UUID, user: User, doi: str | None
) -> Article:
    article = await db.scalar(
        select(Article).where(Article.id == article_id).with_for_update()
    )
    if article is None:
        raise _not_found("article")
    await require_publisher(db, article.journal_id, user)
    await apply_doi(db, article, doi)
    _emit_updated(db, article, user, ["doi"])
    await db.commit()
    await db.refresh(article)
    return article


# ── The publish check and publishing (R4) ─────────────────────────────────

_PDF = "application/pdf"


async def missing_for(
    db: AsyncSession, article: Article, primary_language: str | None
) -> list[str]:
    """The ids of the check items this article doesn't meet, in check order."""
    texts = list(
        (
            await db.execute(
                select(ArticleText).where(ArticleText.article_id == article.id)
            )
        ).scalars()
    )
    titled = {t.language for t in texts if t.title and t.title.strip()}
    passes = {
        "title": (primary_language in titled) if primary_language else bool(titled),
        "contributor": bool(
            await db.scalar(
                select(func.count(ArticleContributor.id)).where(
                    ArticleContributor.article_id == article.id
                )
            )
        ),
        "license": bool(article.license_url and article.license_url.strip()),
        "galley": bool(
            await db.scalar(
                select(func.count(ArticleGalley.id))
                .join(File, File.id == ArticleGalley.file_id)
                .where(ArticleGalley.article_id == article.id, File.media_type == _PDF)
            )
        ),
        "issue": article.issue_id is not None,
        "translation_approved": not any(
            t.machine_translated and t.approved_at is None for t in texts
        ),
    }
    items = (
        IMPORT_CHECK
        if article.source in IMPORTED_SOURCES
        else [c.id for c in PUBLISH_CHECK]
    )
    return [i for i in items if not passes[i]]


async def _check_issue(
    db: AsyncSession, issue: Issue
) -> list[tuple[Article, list[str]]]:
    journal = await db.get(Journal, issue.journal_id)
    return [
        (a, await missing_for(db, a, journal.primary_language))
        for a in await _articles(db, issue)
    ]


async def publish_check(
    db: AsyncSession, issue_id: uuid.UUID, user: User
) -> dict[str, Any]:
    issue = await _issue(db, issue_id, user)
    results = await _check_issue(db, issue)
    return {
        "ready": bool(results) and not any(missing for _, missing in results),
        "articles": [{"article_id": a.id, "missing": m} for a, m in results],
    }


async def publish_issue(db: AsyncSession, issue_id: uuid.UUID, user: User) -> Issue:
    """All or nothing: every scheduled article passes the check, then the
    issue and its articles are published in one transaction (R4)."""
    issue = await _issue(db, issue_id, user, lock=True)
    if issue.status != "DRAFT":
        raise problem(
            409, "issue-published", "Issue Published", "This issue is published"
        )
    results = await _check_issue(db, issue)
    if not results:
        raise problem(
            422, "issue-empty", "Issue Empty", "Schedule at least one article first"
        )
    labels = {c.id: c.label for c in PUBLISH_CHECK}
    failing = {
        f"articles.{a.id}": "Missing: " + "; ".join(labels[i] for i in missing)
        for a, missing in results
        if missing
    }
    if failing:
        raise problem(
            422,
            "publish-check",
            "Not Ready",
            "Some articles are missing what publishing needs",
            failing,
        )
    now = datetime.now(UTC)
    actor = Actor.user(user.id)
    issue.status, issue.published_at = "PUBLISHED", now
    for article, _ in results:
        article.status, article.published_at = "PUBLISHED", now
        _touch(article)
        if article.manuscript_id is not None:
            m = await db.get(Manuscript, article.manuscript_id, with_for_update=True)
            await transition(db, m, EditorialState.PUBLISHED, actor, {})
        emit(
            db,
            events.ARTICLE_PUBLISHED,
            actor=actor,
            journal_id=article.journal_id,
            manuscript_id=article.manuscript_id,
            payload={"article_id": article.id},
        )
    emit(
        db,
        events.ISSUE_PUBLISHED,
        actor=actor,
        journal_id=issue.journal_id,
        payload={"issue_id": issue.id},
    )
    await db.commit()
    await db.refresh(issue)
    return issue


async def mark_doi_registered(db: AsyncSession, article_id: uuid.UUID) -> None:
    """`indexing` calls this once Crossref accepted a deposit; from then on
    the DOI can't change (R3). Not an indexed change, so no `updated_at`
    bump. No commit."""
    article = await db.get(Article, article_id)
    if article is not None and article.doi_registered_at is None:
        article.doi_registered_at = datetime.now(UTC)


# ── Withdrawal (R5) ───────────────────────────────────────────────────────


async def withdraw(
    db: AsyncSession, article_id: uuid.UUID, user: User, reason: str | None
) -> Article:
    """Never deleted (ground rule 3): the page becomes a tombstone and the
    PDF is no longer served. The manuscript stays PUBLISHED."""
    article = await db.scalar(
        select(Article).where(Article.id == article_id).with_for_update()
    )
    if article is None:
        raise _not_found("article")
    await require_publisher(db, article.journal_id, user)
    if article.status != "PUBLISHED":
        raise problem(
            409,
            "not-published",
            "Not Published",
            "Only a published article is withdrawn; a scheduled one is unscheduled",
        )
    text = (reason or "").strip()
    if not text:
        raise _invalid("reason", "Say why the article is withdrawn")
    article.status = "WITHDRAWN"
    article.withdrawn_at, article.withdrawn_reason = datetime.now(UTC), text
    _touch(article)
    emit(
        db,
        events.ARTICLE_WITHDRAWN,
        actor=Actor.user(user.id),
        journal_id=article.journal_id,
        manuscript_id=article.manuscript_id,
        payload={"article_id": article.id},
    )
    await db.commit()
    await db.refresh(article)
    return article


# ── The staff view of one article (PB6's editor) ──────────────────────────


async def article_detail(
    db: AsyncSession, article_id: uuid.UUID, user: User
) -> tuple[Article, dict[str, Any]]:
    """The article and its rows, for the editor form. Staff only; nothing
    here is public."""
    article = await get_article(db, article_id, user)
    return article, await _rows(db, article)


async def _rows(db: AsyncSession, article: Article) -> dict[str, Any]:
    texts = (
        await db.execute(
            select(ArticleText)
            .where(ArticleText.article_id == article.id)
            .order_by(ArticleText.language)
        )
    ).scalars()
    people = []
    for c in (
        await db.execute(
            select(ArticleContributor)
            .where(ArticleContributor.article_id == article.id)
            .order_by(ArticleContributor.position)
        )
    ).scalars():
        affiliations = (
            await db.execute(
                select(ArticleContributorAffiliation)
                .where(ArticleContributorAffiliation.contributor_id == c.id)
                .order_by(ArticleContributorAffiliation.position)
            )
        ).scalars()
        people.append(
            {
                "given_name": c.given_name,
                "family_name": c.family_name,
                "display_name": c.display_name,
                "orcid_id": c.orcid_id,
                "orcid_verified": c.orcid_verified,
                "credit_roles": list(c.credit_roles),
                "is_corresponding": c.is_corresponding,
                "affiliations": [
                    {"name": a.name, "ror_id": a.ror_id} for a in affiliations
                ],
            }
        )
    references = (
        await db.execute(
            select(ArticleReference.raw)
            .where(ArticleReference.article_id == article.id)
            .order_by(ArticleReference.position)
        )
    ).scalars()
    galleys = (
        await db.execute(
            select(File)
            .join(ArticleGalley, ArticleGalley.file_id == File.id)
            .where(ArticleGalley.article_id == article.id)
            .order_by(ArticleGalley.position)
        )
    ).scalars()
    return {
        "texts": [
            {
                "language": t.language,
                "title": t.title,
                "abstract": t.abstract,
                "keywords": list(t.keywords),
                "machine_translated": t.machine_translated,
                "approved_at": t.approved_at,
            }
            for t in texts
        ],
        "contributors": people,
        "references": list(references),
        "galleys": [
            {"file_id": f.id, "original_filename": f.original_filename} for f in galleys
        ],
        "doi_registered": article.doi_registered_at is not None,
    }


# ── The import write path (SPEC-ojs-import R2-R4; ojs-import OI5) ─────────
#
# Called by ojs-import's runner, which commits (one transaction per item, so
# it can record its import item alongside). Imported issues and articles are
# created already published, with OJS's dates; only the title is checked
# (IMPORT_CHECK). Nothing here deposits a DOI: indexing's handlers skip
# OJS_IMPORT articles.


def _published_at(day: date | None, fallback: datetime | None) -> datetime:
    if day is not None:
        return datetime(day.year, day.month, day.day, tzinfo=UTC)
    return fallback or datetime.now(UTC)


def _validated(issue_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    """`fields` (ArticleIn without the issue) checked as hand entry checks
    them, in `create_article`'s shape."""
    try:
        body = ArticleIn(issue_id=issue_id, **fields)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "article"
        raise _invalid(where, first["msg"]) from exc
    return {
        **body.model_dump(exclude={"issue_id", "contributors"}),
        "contributors": _typed_contributors(
            body.model_dump(include={"contributors"})["contributors"]
        ),
    }


async def import_issue(
    db: AsyncSession,
    journal_id: uuid.UUID,
    user: User,
    fields: dict[str, Any],
    published_on: date | None,
) -> Issue:
    """A published issue from an export (`fields`: IssueIn). No commit."""
    await require_publisher(db, journal_id, user)
    body = IssueIn(**fields)
    clash = await db.scalar(
        select(Issue.id).where(
            Issue.journal_id == journal_id,
            Issue.volume.is_not_distinct_from(body.volume),
            Issue.number.is_not_distinct_from(body.number),
        )
    )
    if clash is not None:
        raise problem(
            409,
            "issue-exists",
            "Issue Exists",
            "The journal already has an issue with this volume and number",
        )
    issue = Issue(
        journal_id=journal_id,
        **body.model_dump(),
        status="PUBLISHED",
        published_at=_published_at(published_on, datetime(body.year, 1, 1, tzinfo=UTC)),
    )
    db.add(issue)
    await db.flush()
    emit(
        db,
        events.ISSUE_PUBLISHED,
        actor=Actor.user(user.id),
        journal_id=journal_id,
        payload={"issue_id": issue.id},
    )
    return issue


def _clean_galley(data: bytes) -> bytes:
    """A PDF checked and with its active content removed, or a 4xx problem."""
    check_upload(FileStage.GALLEY, data)
    try:
        return strip_active_content(data)
    except PdfAnonymizeError as exc:
        raise _invalid("file", str(exc)) from exc


async def _store_galley(
    db: AsyncSession, article: Article, user: User, clean: bytes, filename: str
) -> None:
    f = await FileService(db).add_article_galley(
        journal_id=article.journal_id,
        article_id=article.id,
        data=clean,
        original_filename=filename,
        uploaded_by=user.id,
    )
    db.add(ArticleGalley(article_id=article.id, file_id=f.id))


async def attach_imported_galley(
    db: AsyncSession, article_id: uuid.UUID, user: User, *, data: bytes, filename: str
) -> Article:
    """The PDF of an imported article, added after the import (a sheet has
    no files). It replaces the article's galley; the old file is kept."""
    article = await get_article(db, article_id, user)
    if article.source not in IMPORTED_SOURCES:
        raise problem(
            409,
            "not-imported",
            "Not Imported",
            "Only an imported article gets its PDF this way",
        )
    clean = _clean_galley(data)
    await db.execute(
        delete(ArticleGalley).where(ArticleGalley.article_id == article.id)
    )
    await _store_galley(db, article, user, clean, filename)
    _touch(article)
    _emit_updated(db, article, user, ["galley"])
    await db.commit()
    await db.refresh(article)
    return article


async def _imported_issue(db: AsyncSession, issue: Issue) -> None:
    """An import adds only to an issue an import made: published, and with
    no article of another source (a hand-made published issue has one)."""
    other = await db.scalar(
        select(Article.id)
        .where(Article.issue_id == issue.id, Article.source.not_in(IMPORTED_SOURCES))
        .limit(1)
    )
    if issue.status != "PUBLISHED" or other is not None:
        raise problem(
            409,
            "not-an-imported-issue",
            "Not an Imported Issue",
            "Imported articles go into the issues an import created",
        )


async def import_article(
    db: AsyncSession,
    issue: Issue,
    user: User,
    fields: dict[str, Any],
    published_on: date | None,
    *,
    galley: tuple[bytes, str] | None = None,
    source: str = "OJS_IMPORT",
) -> Article:
    """A published imported article (`source`: one of IMPORTED_SOURCES) in
    an imported issue, with its PDF (data, file name) when it has one. No
    commit."""
    await require_publisher(db, issue.journal_id, user)
    await _imported_issue(db, issue)
    given = _validated(issue.id, fields)
    doi = given.pop("doi", None)
    clean = _clean_galley(galley[0]) if galley is not None else None

    article = await create_article(
        db, journal_id=issue.journal_id, issue=issue, source=source, fields=given
    )
    await apply_doi(db, article, doi)
    if await missing_for(db, article, None):  # IMPORT_CHECK: a title, any language
        raise _invalid("texts", "An imported article needs a title")
    if clean is not None:
        await _store_galley(db, article, user, clean, galley[1])
    article.status = "PUBLISHED"
    article.published_at = _published_at(published_on, issue.published_at)
    _touch(article)
    emit(
        db,
        events.ARTICLE_PUBLISHED,
        actor=Actor.user(user.id),
        journal_id=issue.journal_id,
        payload={"article_id": article.id},
    )
    await db.flush()
    return article


def _comparable(rows: dict[str, Any]) -> dict[str, Any]:
    return {
        "texts": sorted(
            (t["language"], t["title"], t["abstract"], list(t["keywords"]))
            for t in rows["texts"]
        ),
        "contributors": [
            {
                **{k: c.get(k) for k in ("given_name", "family_name", "display_name")},
                "orcid_id": c.get("orcid_id"),
                "credit_roles": list(c.get("credit_roles") or []),
                "is_corresponding": bool(c.get("is_corresponding")),
                "affiliations": [
                    {"name": a["name"], "ror_id": a.get("ror_id")}
                    for a in c.get("affiliations") or []
                ],
            }
            for c in rows["contributors"]
        ],
        "references": [r for r in rows["references"] if r and r.strip()],
    }


async def _changed(
    db: AsyncSession, article: Article, given: dict[str, Any]
) -> list[str]:
    now = _comparable(await _rows(db, article))
    new = _comparable(given)
    changed = [k for k in _SCALARS if k != "doi" and getattr(article, k) != given[k]]
    if (article.doi or None) != (given["doi"] or None):
        changed.append("doi")
    changed += [k for k in ("texts", "contributors", "references") if now[k] != new[k]]
    return changed


async def imported_changes(
    db: AsyncSession, article: Article, fields: dict[str, Any]
) -> list[str]:
    """What `update_imported_article` would change, without writing (the
    dry run, ojs-import OI4). `fields` must pass `ArticleIn` already."""
    return sorted(await _changed(db, article, _validated(article.issue_id, fields)))


async def update_imported_article(
    db: AsyncSession, article: Article, user: User, fields: dict[str, Any]
) -> list[str]:
    """Rewrites an imported article from new export data with the same row
    writers as `edit_article`. Returns the fields that changed; when none
    did, nothing is written or emitted. No commit."""
    await require_publisher(db, article.journal_id, user)
    if article.source not in IMPORTED_SOURCES:
        raise problem(
            409,
            "not-imported",
            "Not Imported",
            "Only an imported article is updated from an export",
        )
    given = _validated(article.issue_id, fields)
    changed = await _changed(db, article, given)
    if not changed:
        return []
    for k in changed:
        if k == "doi":
            await apply_doi(db, article, given["doi"])
        elif k in _SCALARS:
            setattr(article, k, given[k])
    if "texts" in changed:
        await _write_texts(db, article, given["texts"])
    if "contributors" in changed:
        await _write_contributors(db, article, given["contributors"])
    if "references" in changed:
        await _write_references(db, article, given["references"])
    _touch(article)
    _emit_updated(db, article, user, changed)
    await db.flush()
    return sorted(changed)
