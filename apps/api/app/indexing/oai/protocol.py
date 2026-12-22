"""
OAI-PMH 2.0 (tasks X6, X7). One endpoint per instance (m2-domain-model
decision 8): `repositoryIdentifier` is the host of PUBLIC_WEB_URL,
identifiers are `oai:{host}:article/{article_id}`, each journal is a set
`journal:{short_name}`.

Errors are answered with HTTP 200 and an <error> element, as the protocol
requires. Datestamps are the article's `updated_at`, which `publishing`
bumps on every change we show. Withdrawn articles are deleted records
(`deletedRecord=persistent`). Lists are paged by (updated_at, id) with a
signed, stateless resumption token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.indexing import jats
from app.indexing.oai import oai_dc
from app.models.journal import Journal
from app.models.publishing import Article
from app.publishing import public
from app.publishing.public import PUBLIC_STATUSES

OAI_NS = "http://www.openarchives.org/OAI/2.0/"
_XSI = "http://www.w3.org/2001/XMLSchema-instance"
_ID_NS = "http://www.openarchives.org/OAI/2.0/oai-identifier"
_DATESTAMP = "%Y-%m-%dT%H:%M:%SZ"

OAI_DC = {
    "metadataPrefix": "oai_dc",
    "schema": "http://www.openarchives.org/OAI/2.0/oai_dc.xsd",
    "metadataNamespace": "http://www.openarchives.org/OAI/2.0/oai_dc/",
}
JATS = {
    "metadataPrefix": "jats",
    "schema": jats.SCHEMA,
    "metadataNamespace": jats.NAMESPACE,
}


def formats() -> dict[str, dict[str, str]]:
    """`jats` only with feature_jats_export (task X15)."""
    found = {"oai_dc": OAI_DC}
    if settings.feature_jats_export:
        found["jats"] = JATS
    return found


PAGE_SIZE = 100
TOKEN_LIFETIME = timedelta(hours=24)

# verb -> (required, optional, exclusive) arguments
_LIST = ({"metadataPrefix"}, {"from", "until", "set"}, "resumptionToken")
VERBS: dict[str, tuple[set[str], set[str], str | None]] = {
    "Identify": (set(), set(), None),
    "ListMetadataFormats": (set(), {"identifier"}, None),
    "ListSets": (set(), set(), "resumptionToken"),
    "GetRecord": ({"identifier", "metadataPrefix"}, set(), None),
    "ListIdentifiers": _LIST,
    "ListRecords": _LIST,
}

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SECOND = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
# The oai-identifier schema's repositoryIdentifier: a domain name with a dot
_REPOSITORY_ID = re.compile(r"^[a-zA-Z][a-zA-Z0-9\-]*(\.[a-zA-Z][a-zA-Z0-9\-]*)+$")


class OaiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message


@dataclass
class OaiRequest:
    verb: str
    args: dict[str, str]


def repository_host() -> str:
    return urlparse(settings.public_web_url).hostname or "localhost"


def oai_identifier(article_id: uuid.UUID) -> str:
    return f"oai:{repository_host()}:article/{article_id}"


def article_id_from(identifier: str) -> uuid.UUID | None:
    prefix = f"oai:{repository_host()}:article/"
    if not identifier.startswith(prefix):
        return None
    try:
        return uuid.UUID(identifier[len(prefix) :])
    except ValueError:
        return None


def _check_dates(args: dict[str, str]) -> None:
    kinds = []
    for name in ("from", "until"):
        if name not in args:
            continue
        value = args[name]
        kind = "day" if _DAY.match(value) else "second" if _SECOND.match(value) else ""
        try:
            datetime.strptime(value, "%Y-%m-%d" if kind == "day" else _DATESTAMP)
        except ValueError:
            raise OaiError("badArgument", f"'{name}' is not a valid UTC datestamp")
        kinds.append(kind)
    if len(set(kinds)) > 1:
        raise OaiError(
            "badArgument", "'from' and 'until' must have the same granularity"
        )
    if len(kinds) == 2 and args["from"] > args["until"]:
        raise OaiError("badArgument", "'from' is later than 'until'")


def parse(pairs: list[tuple[str, str]]) -> OaiRequest:
    """Check verb and arguments against the protocol's table (section 3.1)."""
    verbs = [v for k, v in pairs if k == "verb"]
    if len(verbs) != 1:
        raise OaiError("badVerb", "Exactly one 'verb' argument is required")
    verb = verbs[0]
    if verb not in VERBS:
        raise OaiError("badVerb", f"'{verb}' is not an OAI-PMH verb")
    required, optional, exclusive = VERBS[verb]

    args: dict[str, str] = {}
    for key, value in pairs:
        if key == "verb":
            continue
        if key in args:
            raise OaiError("badArgument", f"'{key}' is repeated")
        args[key] = value

    if exclusive and exclusive in args:
        if len(args) > 1:
            raise OaiError("badArgument", f"'{exclusive}' must be the only argument")
        return OaiRequest(verb, args)
    unknown = set(args) - required - optional
    if unknown:
        raise OaiError("badArgument", f"Illegal argument '{sorted(unknown)[0]}'")
    missing = required - set(args)
    if missing:
        raise OaiError("badArgument", f"Missing argument '{sorted(missing)[0]}'")
    _check_dates(args)
    return OaiRequest(verb, args)


# ── Responses ─────────────────────────────────────────────────────────────


def _sub(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    el = ET.SubElement(parent, tag)
    el.text = text
    return el


def _envelope(base_url: str, request: OaiRequest | None) -> ET.Element:
    # Unprefixed children inherit the default namespace set here
    root = ET.Element(
        "OAI-PMH",
        {
            "xmlns": OAI_NS,
            "xmlns:xsi": _XSI,
            "xsi:schemaLocation": f"{OAI_NS} {OAI_NS}OAI-PMH.xsd",
        },
    )
    _sub(root, "responseDate", datetime.now(UTC).strftime(_DATESTAMP))
    # After badVerb or badArgument the request element carries no attributes
    attrs = {"verb": request.verb, **request.args} if request else {}
    _sub(root, "request", base_url).attrib.update(attrs)
    return root


def _serialize(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


async def _identify(db: AsyncSession, parent: ET.Element, base_url: str) -> None:
    earliest = await db.scalar(
        select(func.min(Article.updated_at)).where(Article.status.in_(PUBLIC_STATUSES))
    )
    el = _sub(parent, "Identify")
    _sub(el, "repositoryName", settings.oai_repository_name)
    _sub(el, "baseURL", base_url)
    _sub(el, "protocolVersion", "2.0")
    admin = settings.oai_admin_email or settings.mail_from
    _sub(el, "adminEmail", admin or f"admin@{repository_host()}")
    stamp = earliest or datetime(1970, 1, 1, tzinfo=UTC)
    _sub(el, "earliestDatestamp", stamp.astimezone(UTC).strftime(_DATESTAMP))
    _sub(el, "deletedRecord", "persistent")
    _sub(el, "granularity", "YYYY-MM-DDThh:mm:ssZ")
    host = repository_host()
    if _REPOSITORY_ID.match(host):  # not for "localhost" in development
        desc = ET.Element(
            "oai-identifier",
            {
                "xmlns": _ID_NS,
                "xsi:schemaLocation": f"{_ID_NS} {OAI_NS}oai-identifier.xsd",
            },
        )
        _sub(desc, "scheme", "oai")
        _sub(desc, "repositoryIdentifier", host)
        _sub(desc, "delimiter", ":")
        _sub(desc, "sampleIdentifier", oai_identifier(uuid.UUID(int=0)))
        _sub(el, "description").append(desc)


async def _public_article_exists(db: AsyncSession, identifier: str) -> bool:
    article_id = article_id_from(identifier)
    if article_id is None:
        return False
    found = await db.scalar(
        select(Article.id).where(
            Article.id == article_id, Article.status.in_(PUBLIC_STATUSES)
        )
    )
    return found is not None


async def _list_metadata_formats(
    db: AsyncSession, parent: ET.Element, args: dict[str, str]
) -> None:
    if "identifier" in args and not await _public_article_exists(
        db, args["identifier"]
    ):
        raise OaiError("idDoesNotExist", "No such item")
    el = _sub(parent, "ListMetadataFormats")
    for fmt in formats().values():
        node = _sub(el, "metadataFormat")
        for key, value in fmt.items():
            _sub(node, key, value)


async def _list_sets(db: AsyncSession, parent: ET.Element) -> None:
    """A set per journal that has public articles (published or withdrawn)."""
    with_articles = select(Article.journal_id).where(
        Article.status.in_(PUBLIC_STATUSES)
    )
    journals = (
        await db.scalars(
            select(Journal)
            .where(Journal.id.in_(with_articles))
            .order_by(Journal.short_name)
        )
    ).all()
    if not journals:
        raise OaiError("noSetHierarchy", "No journal has published articles yet")
    el = _sub(parent, "ListSets")
    for journal in journals:
        node = _sub(el, "set")
        _sub(node, "setSpec", f"journal:{journal.short_name}")
        _sub(node, "setName", journal.name)


def _check_prefix(prefix: str) -> None:
    if prefix not in formats():
        raise OaiError("cannotDisseminateFormat", f"'{prefix}' is not supported")


# ── Records ───────────────────────────────────────────────────────────────


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime(_DATESTAMP)


def _bound(value: str, upper: bool) -> datetime:
    """`from` is inclusive; `until` includes the whole day or second it names."""
    if _DAY.match(value):
        start = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
        return start + timedelta(days=1) if upper else start
    start = datetime.strptime(value, _DATESTAMP).replace(tzinfo=UTC)
    return start + timedelta(seconds=1) if upper else start


def _signature(body: str) -> str:
    key = settings.secret_key.encode()
    return hmac.new(key, f"oai-token:{body}".encode(), hashlib.sha256).hexdigest()


def _make_token(state: dict[str, Any]) -> str:
    raw = json.dumps(state, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return f"{body}.{_signature(body)}"


def _read_token(token: str) -> dict[str, Any]:
    bad = OaiError("badResumptionToken", "Unknown or expired resumption token")
    body, _, signature = token.partition(".")
    if not hmac.compare_digest(signature, _signature(body)):
        raise bad
    try:
        state = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if datetime.fromisoformat(state["exp"]) < datetime.now(UTC):
            raise bad
        return state
    except (ValueError, KeyError, TypeError):
        raise bad


def _selection(state: dict[str, Any]) -> Select | None:
    """Public articles matching set/from/until, or None for an unknown set."""
    query = (
        select(Article, Journal.short_name)
        .join(Journal, Journal.id == Article.journal_id)
        .where(Article.status.in_(PUBLIC_STATUSES))
    )
    if state.get("set"):
        kind, _, short_name = state["set"].partition(":")
        if kind != "journal" or not short_name:
            return None
        query = query.where(Journal.short_name == short_name)
    if state.get("from"):
        query = query.where(Article.updated_at >= _bound(state["from"], upper=False))
    if state.get("until"):
        query = query.where(Article.updated_at < _bound(state["until"], upper=True))
    if state.get("prefix") == "jats":  # JATS needs the journal's ISSN
        query = query.where(jats.has_issn(Journal))
    return query


def _header(parent: ET.Element, article: Article, short_name: str) -> None:
    header = _sub(parent, "header")
    if article.status == "WITHDRAWN":
        header.set("status", "deleted")
    _sub(header, "identifier", oai_identifier(article.id))
    _sub(header, "datestamp", _stamp(article.updated_at))
    _sub(header, "setSpec", f"journal:{short_name}")


async def _records(
    db: AsyncSession,
    parent: ET.Element,
    prefix: str,
    rows: Sequence[tuple[Article, str]],
) -> None:
    found = await db.scalars(
        select(Journal).where(Journal.id.in_({a.journal_id for a, _ in rows}))
    )
    journals = {j.id: j for j in found}
    views = await public.article_views(
        db, [(journals[a.journal_id], a) for a, _ in rows if a.status != "WITHDRAWN"]
    )
    for article, short_name in rows:
        record = _sub(parent, "record")
        _header(record, article, short_name)
        if article.id not in views:  # withdrawn: a deleted record has no metadata
            continue
        if prefix == "jats":
            language = journals[article.journal_id].primary_language
            metadata = jats.build(views[article.id], language)
            metadata.set("xmlns", jats.NAMESPACE)
        else:
            metadata = oai_dc.build(views[article.id])
        _sub(record, "metadata").append(metadata)


async def _get_record(
    db: AsyncSession, parent: ET.Element, args: dict[str, str]
) -> None:
    _check_prefix(args["metadataPrefix"])
    article_id = article_id_from(args["identifier"])
    row = None
    if article_id is not None:
        query = _selection({})
        row = (await db.execute(query.where(Article.id == article_id))).first()
    if row is None:
        raise OaiError("idDoesNotExist", "No such item")
    prefix = args["metadataPrefix"]
    if prefix == "jats" and not await db.scalar(
        select(jats.has_issn(Journal)).where(Journal.short_name == row[1])
    ):
        raise OaiError("cannotDisseminateFormat", "JATS needs the journal's ISSN")
    await _records(db, _sub(parent, "GetRecord"), prefix, [row])


async def _list(
    db: AsyncSession, parent: ET.Element, verb: str, args: dict[str, str]
) -> None:
    if "resumptionToken" in args:
        state = _read_token(args["resumptionToken"])
        _check_prefix(state["prefix"])  # e.g. jats turned off since
    else:
        _check_prefix(args["metadataPrefix"])
        state = {
            "prefix": args["metadataPrefix"],
            "set": args.get("set"),
            "from": args.get("from"),
            "until": args.get("until"),
            "cursor": 0,
        }
    query = _selection(state)
    if query is None:
        raise OaiError("noRecordsMatch", "No such set")
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    if "after" in state:
        after = (
            datetime.fromisoformat(state["after"][0]),
            uuid.UUID(state["after"][1]),
        )
        query = query.where(tuple_(Article.updated_at, Article.id) > after)
    rows = (
        await db.execute(
            query.order_by(Article.updated_at, Article.id).limit(PAGE_SIZE + 1)
        )
    ).all()
    if not rows:
        raise OaiError("noRecordsMatch", "No records match the request")

    page, more = rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
    el = _sub(parent, verb)
    if verb == "ListRecords":
        await _records(db, el, state["prefix"], page)
    else:
        for article, short_name in page:
            _header(el, article, short_name)

    cursor = state["cursor"]
    if not more and "after" not in state:
        return  # the whole list fit in one response
    token = _sub(el, "resumptionToken")
    token.attrib.update({"completeListSize": str(total), "cursor": str(cursor)})
    if more:
        last = page[-1][0]
        expires = datetime.now(UTC) + TOKEN_LIFETIME
        token.text = _make_token(
            {
                **state,
                "after": [last.updated_at.isoformat(), str(last.id)],
                "cursor": cursor + len(page),
                "exp": expires.isoformat(),
            }
        )
        token.set("expirationDate", _stamp(expires))


async def respond(
    db: AsyncSession, pairs: list[tuple[str, str]], base_url: str
) -> bytes:
    """The whole OAI-PMH response document for one request."""
    try:
        request = parse(pairs)
    except OaiError as e:
        root = _envelope(base_url, None)
        _sub(root, "error", e.message).set("code", e.code)
        return _serialize(root)

    root = _envelope(base_url, request)
    try:
        if request.verb == "Identify":
            await _identify(db, root, base_url)
        elif request.verb == "ListMetadataFormats":
            await _list_metadata_formats(db, root, request.args)
        elif request.verb == "ListSets":
            if "resumptionToken" in request.args:
                raise OaiError(
                    "badResumptionToken", "Unknown or expired resumption token"
                )
            await _list_sets(db, root)
        elif request.verb == "GetRecord":
            await _get_record(db, root, request.args)
        else:
            await _list(db, root, request.verb, request.args)
    except OaiError as e:
        _sub(root, "error", e.message).set("code", e.code)
    return _serialize(root)
