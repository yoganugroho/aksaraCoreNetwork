"""A sheet of past articles (CSV or XLSX), one row per article, read into
issues and articles in `import_issue` / `import_article`'s shape. Pure:
nothing here reads the database.

Rows with the same volume, number and year make one issue, in row order.
Lists in a cell (keywords, authors and their ORCID iDs and affiliations)
are separated by `;`; the author lists go in the same order.
"""

import csv
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import islice
from typing import Any

from pydantic import ValidationError

from app.schemas.publishing import ArticleIn, IssueIn

COLUMNS = (
    "volume",
    "number",
    "year",
    "issue_title",
    "issue_date",
    "title",
    "abstract",
    "keywords",
    "language",
    "authors",
    "author_orcids",
    "author_affiliations",
    "doi",
    "first_page",
    "last_page",
    "article_number",
    "article_type",
    "license_url",
    "published_date",
)

EXAMPLE = {
    "volume": "3",
    "number": "1",
    "year": "2021",
    "issue_title": "Spring issue",
    "issue_date": "2021-03-15",
    "title": "Soil carbon under tropical agroforestry",
    "abstract": "We measured soil organic carbon in ...",
    "keywords": "soil carbon; agroforestry",
    "language": "en",
    "authors": "Ana Lima; John Smith",
    "author_orcids": "0000-0002-1825-0097;",
    "author_affiliations": "Universidade de São Paulo; University of Leeds",
    "doi": "10.1234/example.2021.001",
    "first_page": "1",
    "last_page": "12",
    "article_number": "",
    "article_type": "Research article",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "published_date": "2021-03-15",
}

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2000
# An XLSX is a zip: 5 MB of it can unpack to gigabytes of XML
MAX_UNZIPPED = 50 * 1024 * 1024

_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_ISSUE_COLUMNS = ("issue_title", "issue_date")


class SheetUnreadableError(ValueError):
    """The file isn't a CSV or XLSX sheet this reader can use."""


@dataclass
class SheetError:
    row: int  # as the spreadsheet numbers it: the header is row 1
    column: str | None
    message: str


@dataclass
class SheetArticle:
    row: int
    fields: dict[str, Any]  # ArticleIn without issue_id
    published_on: date | None


@dataclass
class SheetIssue:
    row: int  # its first row
    fields: dict[str, Any]  # IssueIn
    published_on: date | None
    articles: list[SheetArticle] = field(default_factory=list)


@dataclass
class Sheet:
    issues: list[SheetIssue]
    errors: list[SheetError]


def template_csv() -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerow(EXAMPLE)
    return out.getvalue()


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _xlsx_rows(data: bytes) -> list[dict[str, str]]:
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            unzipped = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile as exc:
        raise SheetUnreadableError("This isn't an XLSX file Excel can open") from exc
    if unzipped > MAX_UNZIPPED:
        raise SheetUnreadableError("The XLSX file is too large once unpacked")
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many kinds for a bad file
        raise SheetUnreadableError("This isn't an XLSX file Excel can open") from exc
    try:
        rows = book.worksheets[0].iter_rows(values_only=True)
        header = [_cell(h).lower() for h in next(rows, ())]
        # One past the limit, so parse() can say there are too many
        return [
            dict(zip(header, (_cell(v) for v in r), strict=False))
            for r in islice(rows, MAX_ROWS + 1)
        ]
    finally:
        book.close()


def _csv_rows(data: bytes) -> list[dict[str, str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SheetUnreadableError("Save the CSV file as UTF-8") from exc
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().lower() for h in next(reader, [])]
    return [
        dict(zip(header, (v.strip() for v in r), strict=False))
        for r in islice(reader, MAX_ROWS + 1)
    ]


def read_rows(data: bytes) -> list[dict[str, str]]:
    """The sheet's rows as {column: text}, header names lowercased. An XLSX
    file is a ZIP; anything else is read as CSV."""
    if len(data) > MAX_BYTES:
        raise SheetUnreadableError("The file is larger than 5 MB")
    rows = _xlsx_rows(data) if data[:2] == b"PK" else _csv_rows(data)
    if not rows:
        raise SheetUnreadableError("The sheet has no rows under its header")
    unknown = sorted(set(rows[0]) - set(COLUMNS) - {""})
    if unknown:
        raise SheetUnreadableError(f"Unknown columns: {', '.join(unknown)}")
    if "title" not in rows[0] or "year" not in rows[0]:
        raise SheetUnreadableError(
            "The sheet needs at least the year and title columns"
        )
    return rows


def _list(text: str) -> list[str]:
    return [p.strip() for p in text.split(";")] if text else []


def _day(text: str) -> date:
    return date.fromisoformat(text)


def _where(loc: tuple) -> str:
    """The column an ArticleIn error is about."""
    if loc and loc[0] == "texts":
        return str(loc[-1]) if len(loc) > 2 else "title"
    if loc and loc[0] == "contributors":
        if "orcid_ref" in loc:
            return "author_orcids"
        return "author_affiliations" if "affiliations" in loc else "authors"
    return str(loc[0]) if loc else "article_number"


def _contributors(r: dict[str, str]) -> list[dict[str, Any]]:
    names = _list(r.get("authors", ""))
    orcids = _list(r.get("author_orcids", ""))
    affiliations = _list(r.get("author_affiliations", ""))
    for column, values in (
        ("author_orcids", orcids),
        ("author_affiliations", affiliations),
    ):
        if values and len(values) != len(names):
            raise _CellError(column, f"{len(values)} entries for {len(names)} authors")
    people = []
    for i, name in enumerate(names):
        if not name:
            raise _CellError("authors", "An author's name is empty")
        orcid = orcids[i] if orcids else ""
        place = affiliations[i] if affiliations else ""
        people.append(
            {
                "display_name": name,
                "orcid_ref": orcid or None,
                "affiliations": [{"name": place}] if place else [],
            }
        )
    return people


class _CellError(Exception):
    def __init__(self, column: str, message: str) -> None:
        self.column = column
        self.message = message


def _int(r: dict[str, str], column: str) -> int | None:
    text = r.get(column, "")
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        raise _CellError(column, "Not a whole number") from None


def _date(r: dict[str, str], column: str) -> date | None:
    text = r.get(column, "")
    if not text:
        return None
    try:
        return _day(text)
    except ValueError:
        raise _CellError(column, "Not a date like 2021-03-15") from None


def _article(r: dict[str, str], language: str) -> dict[str, Any]:
    if not r.get("title"):
        raise _CellError("title", "Every article needs a title")
    doi = r.get("doi") or None
    if doi is not None and not _DOI.match(doi):
        raise _CellError("doi", "A DOI looks like 10.1234/something")
    fields = {
        "texts": [
            {
                "language": r.get("language") or language,
                "title": r["title"],
                "abstract": r.get("abstract") or None,
                "keywords": [k for k in _list(r.get("keywords", "")) if k],
            }
        ],
        "contributors": _contributors(r),
        "license_url": r.get("license_url") or None,
        "article_type": r.get("article_type") or None,
        "doi": doi,
        "first_page": r.get("first_page") or None,
        "last_page": r.get("last_page") or None,
        "article_number": r.get("article_number") or None,
    }
    try:
        ArticleIn(issue_id=uuid.UUID(int=0), **fields)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise _CellError(_where(tuple(first["loc"])), first["msg"]) from None
    return fields


def parse(rows: list[dict[str, str]], language: str) -> Sheet:
    """Issues and articles from `read_rows`, with every row's problems.
    `language`: the texts' language where the row gives none."""
    errors: list[SheetError] = []
    issues: dict[tuple, SheetIssue] = {}
    dois: dict[str, int] = {}
    if len(rows) > MAX_ROWS:
        return Sheet([], [SheetError(MAX_ROWS + 2, None, f"More than {MAX_ROWS} rows")])
    for i, r in enumerate(rows, start=2):
        if not any(r.values()):
            continue
        try:
            volume = _int(r, "volume")
            number = r.get("number") or None
            year = _int(r, "year")
            if year is None:
                raise _CellError("year", "Every row needs the issue's year")
            if volume is None and number is None:
                raise _CellError("volume", "Give the issue's volume, number or both")
            issue_day = _date(r, "issue_date")
            issue_fields = {
                "volume": volume,
                "number": number,
                "year": year,
                "title": r.get("issue_title") or None,
                "cover_date": issue_day,
            }
            try:
                IssueIn(**issue_fields)
            except ValidationError as exc:
                first = exc.errors()[0]
                raise _CellError(str(first["loc"][0]), first["msg"]) from None
            key = (volume, number.lower() if number else None)
            issue = issues.get(key)
            if issue is not None and issue.fields["year"] != year:
                raise _CellError(
                    "year", f"Row {issue.row} gives this issue another year"
                )
            if issue is not None:
                for column, k in (
                    ("issue_title", "title"),
                    ("issue_date", "cover_date"),
                ):
                    if (
                        issue_fields[k]
                        and issue.fields[k]
                        and issue_fields[k] != issue.fields[k]
                    ):
                        raise _CellError(
                            column, f"Row {issue.row} gives this issue another value"
                        )
                    if issue_fields[k] and not issue.fields[k]:
                        issue.fields[k] = issue_fields[k]
                        if k == "cover_date":
                            issue.published_on = issue_fields[k]
            published_on = _date(r, "published_date")
            fields = _article(r, language)
        except _CellError as e:
            errors.append(SheetError(i, e.column, e.message))
            continue
        if fields["doi"]:
            seen = dois.setdefault(fields["doi"].lower(), i)
            if seen != i:
                errors.append(SheetError(i, "doi", f"Row {seen} has the same DOI"))
                continue
        if issue is None:
            issue = issues[key] = SheetIssue(i, issue_fields, issue_day)
        issue.articles.append(SheetArticle(i, fields, published_on))
    return Sheet(list(issues.values()), errors)
