"""
Past issues from a CSV or XLSX sheet (sheet_import), and an imported
article's PDF added afterwards. Real database (create_all); storage is
faked. Builds on PB2's fixtures.
"""

import csv
import io
import uuid
from datetime import UTC, datetime

from openpyxl import Workbook
from sqlalchemy import func, select

from app.models import Article, ArticleContributor, ArticleGalley, ArticleText, Issue
from app.models.deposit_attempt import DepositAttempt
from app.sheet_import.parser import COLUMNS, parse, read_rows, template_csv

from . import test_publishing_articles as _pb2

world, client, ready, stored = _pb2.world, _pb2.client, _pb2.ready, _pb2.stored
_pdf, _issue, _manual = _pb2._pdf, _pb2._issue, _pb2._manual

ROWS = [
    {
        "volume": "3",
        "number": "1",
        "year": "2021",
        "issue_title": "Spring",
        "issue_date": "2021-03-15",
        "title": "First paper",
        "keywords": "soil; carbon",
        "authors": "Ana Lima; John Smith",
        "author_orcids": "0000-0002-1825-0097;",
        "author_affiliations": "USP; Leeds",
        "doi": "10.5555/sheet.1",
        "first_page": "1",
        "last_page": "9",
    },
    {"volume": "3", "number": "1", "year": "2021", "title": "Second paper"},
    {
        "volume": "3",
        "number": "2",
        "year": "2021",
        "title": "Third paper",
        "language": "id",
        "article_number": "e7",
        "published_date": "2021-09-01",
    },
]


def _csv(rows, columns=COLUMNS) -> bytes:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=columns)
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def _xlsx(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(list(COLUMNS))
    for r in rows:
        cells = [r.get(c, "") for c in COLUMNS]
        # Excel keeps numbers and dates as such
        cells[COLUMNS.index("year")] = int(r["year"])
        if r.get("issue_date"):
            cells[COLUMNS.index("issue_date")] = datetime.fromisoformat(r["issue_date"])
        sheet.append(cells)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _file(data: bytes, name="past.csv"):
    return {"file": (name, data, "application/octet-stream")}


# ── Reading the sheet (no database) ───────────────────────────────────────


def test_csv_and_xlsx_read_the_same():
    a = parse(read_rows(_csv(ROWS)), "en")
    b = parse(read_rows(_xlsx(ROWS)), "en")
    assert a == b
    assert a.errors == []
    assert [(i.fields["number"], len(i.articles)) for i in a.issues] == [
        ("1", 2),
        ("2", 1),
    ]
    first = a.issues[0].articles[0].fields
    assert first["texts"][0]["keywords"] == ["soil", "carbon"]
    assert [c["display_name"] for c in first["contributors"]] == [
        "Ana Lima",
        "John Smith",
    ]
    assert [c["orcid_ref"] for c in first["contributors"]] == [
        "0000-0002-1825-0097",
        None,
    ]
    assert first["contributors"][1]["affiliations"] == [{"name": "Leeds"}]


def test_defaults():
    sheet = parse(read_rows(_csv(ROWS)), "pt")
    spring, second = sheet.issues
    assert spring.articles[1].fields["texts"][0]["language"] == "pt"
    assert second.articles[0].fields["texts"][0]["language"] == "id"
    assert str(spring.published_on) == "2021-03-15"
    assert second.published_on is None  # the year's first day, in import_issue


def test_template_reads_cleanly():
    sheet = parse(read_rows(template_csv().encode()), "en")
    assert sheet.errors == [] and len(sheet.issues) == 1


def test_row_errors():
    bad = [
        {"volume": "1", "year": "2020", "title": "Fine"},
        {"volume": "1", "year": "2020", "title": ""},
        {"volume": "x", "year": "2020", "title": "T"},
        {"year": "2020", "title": "T"},
        {"volume": "1", "year": "2020", "title": "T", "issue_date": "15/03/2020"},
        {"volume": "1", "year": "2020", "title": "T", "doi": "doi:10.1/x"},
        {
            "volume": "1",
            "year": "2020",
            "title": "T",
            "authors": "A; B",
            "author_orcids": "x",
        },
        {
            "volume": "1",
            "year": "2020",
            "title": "T",
            "authors": "A",
            "author_orcids": "0000-0002-1825-0098",
        },
        {
            "volume": "1",
            "year": "2020",
            "title": "T",
            "first_page": "1",
            "article_number": "e1",
        },
        {"volume": "1", "year": "2021", "title": "T"},
        {"volume": "2", "year": "2020", "title": "T", "doi": "10.5555/a"},
        {"volume": "2", "year": "2020", "title": "U", "doi": "10.5555/A"},
    ]
    sheet = parse(read_rows(_csv(bad)), "en")
    assert [(e.row, e.column) for e in sheet.errors] == [
        (3, "title"),
        (4, "volume"),
        (5, "volume"),
        (6, "issue_date"),
        (7, "doi"),
        (8, "author_orcids"),
        (9, "author_orcids"),
        (10, "article_number"),
        (11, "year"),
        (13, "doi"),
    ]


def test_unreadable_sheets():
    import pytest

    from app.sheet_import.parser import SheetUnreadableError

    for data in (
        b"",
        _csv([], ["year", "title"]),
        _csv([{"title": "T", "colour": "red"}], ["title", "colour"]),
        "year,title\n2020,Caf\xe9\n".encode("latin-1"),
        b"PK\x03\x04 not really",
    ):
        with pytest.raises(SheetUnreadableError):
            read_rows(data)


def test_xlsx_that_unpacks_too_large_is_refused():
    """A few MB of zip can unpack to gigabytes; refused before it's parsed."""
    import zipfile

    import pytest

    from app.sheet_import.parser import MAX_UNZIPPED, SheetUnreadableError

    out = io.BytesIO(_xlsx(ROWS))
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/padding.bin", b"\0" * (MAX_UNZIPPED + 1))
    data = out.getvalue()
    assert len(data) < 1024 * 1024  # small on the wire
    with pytest.raises(SheetUnreadableError, match="unpacked"):
        read_rows(data)


def test_rows_past_the_limit_are_not_read():
    from app.sheet_import.parser import MAX_ROWS

    rows = [{"year": "2020", "title": f"T{i}"} for i in range(MAX_ROWS * 3)]
    for data in (_csv(rows, ["year", "title"]), _xlsx(rows)):
        read = read_rows(data)
        assert len(read) == MAX_ROWS + 1
        assert parse(read, "en").errors[0].message == f"More than {MAX_ROWS} rows"


# ── Preview and import ────────────────────────────────────────────────────


async def test_preview_writes_nothing(ready, client, db_session):
    w = ready
    r = await client.post(
        f"/journals/{w.journal.id}/sheet-import/preview", files=_file(_csv(ROWS))
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["errors"] == []
    assert [(i["number"], i["articles"], i["issue_id"]) for i in body["issues"]] == [
        ("1", 2, None),
        ("2", 1, None),
    ]
    assert await db_session.scalar(select(func.count(Issue.id))) == 0


async def test_import(ready, client, db_session):
    w = ready
    r = await client.post(
        f"/journals/{w.journal.id}/sheet-import", files=_file(_xlsx(ROWS), "past.xlsx")
    )
    assert r.status_code == 201, r.text
    spring_id, autumn_id = (uuid.UUID(i) for i in r.json()["issue_ids"])
    spring = await db_session.get(Issue, spring_id)
    autumn = await db_session.get(Issue, autumn_id)
    assert (spring.status, spring.title, str(spring.cover_date)) == (
        "PUBLISHED",
        "Spring",
        "2021-03-15",
    )
    assert spring.published_at == datetime(2021, 3, 15, tzinfo=UTC)
    assert autumn.published_at == datetime(2021, 1, 1, tzinfo=UTC)
    articles = (
        (
            await db_session.execute(
                select(Article).order_by(Article.issue_id, Article.position)
            )
        )
        .scalars()
        .all()
    )
    assert {a.source for a in articles} == {"SHEET_IMPORT"}
    assert {a.status for a in articles} == {"PUBLISHED"}
    by_issue = [a for a in articles if a.issue_id == spring_id]
    assert [a.position for a in by_issue] == [0, 1]
    assert by_issue[0].doi == "10.5555/sheet.1"
    assert by_issue[0].published_at == datetime(2021, 3, 15, tzinfo=UTC)
    [third] = [a for a in articles if a.issue_id == autumn_id]
    assert (third.article_number, third.published_at) == (
        "e7",
        datetime(2021, 9, 1, tzinfo=UTC),
    )
    assert await db_session.scalar(select(func.count(ArticleContributor.id))) == 2
    titles = set((await db_session.execute(select(ArticleText.title))).scalars())
    assert titles == {"First paper", "Second paper", "Third paper"}
    # Past articles keep their DOIs as given: nothing is deposited
    assert await db_session.scalar(select(func.count(DepositAttempt.id))) == 0
    # The issue page shows which still need a PDF
    detail = (await client.get(f"/issues/{spring_id}")).json()
    assert [a["has_galley"] for a in detail["articles"]] == [False, False]


async def test_errors_stop_the_whole_import(ready, client, db_session):
    w = ready
    rows = [*ROWS, {"volume": "4", "year": "2022", "title": ""}]
    r = await client.post(
        f"/journals/{w.journal.id}/sheet-import", files=_file(_csv(rows))
    )
    assert r.status_code == 422
    assert r.json()["detail"]["rows"] == [
        {"row": 5, "column": "title", "message": "Every article needs a title"}
    ]
    assert await db_session.scalar(select(func.count(Issue.id))) == 0


async def test_unreadable_file(ready, client):
    w = ready
    r = await client.post(
        f"/journals/{w.journal.id}/sheet-import/preview", files=_file(b"PK\x03\x04junk")
    )
    assert r.status_code == 422
    assert "XLSX" in r.json()["detail"]["detail"]


async def test_a_doi_the_platform_has_is_refused(ready, client):
    w = ready
    assert (
        await client.post(
            f"/journals/{w.journal.id}/sheet-import", files=_file(_csv(ROWS))
        )
    ).status_code == 201
    again = [{**ROWS[0], "volume": "9", "title": "Other"}]
    body = (
        await client.post(
            f"/journals/{w.journal.id}/sheet-import/preview", files=_file(_csv(again))
        )
    ).json()
    assert body["errors"] == [
        {"row": 2, "column": "doi", "message": "Another article already has this DOI"}
    ]


async def test_adding_to_an_issue_a_sheet_made(ready, client, db_session):
    w = ready
    url = f"/journals/{w.journal.id}/sheet-import"
    first = (await client.post(url, files=_file(_csv(ROWS[:1])))).json()["issue_ids"]
    more = [{"volume": "3", "number": "1", "year": "2021", "title": "A late paper"}]
    body = (await client.post(f"{url}/preview", files=_file(_csv(more)))).json()
    assert body["issues"][0]["issue_id"] == first[0]
    assert body["errors"] == []
    assert (await client.post(url, files=_file(_csv(more)))).json()[
        "issue_ids"
    ] == first
    assert await db_session.scalar(select(func.count(Article.id))) == 2
    # The same article again is caught
    body = (await client.post(f"{url}/preview", files=_file(_csv(more)))).json()
    assert [e["message"] for e in body["errors"]] == [
        "This issue already has this article"
    ]


async def test_not_into_a_hand_made_issue(ready, client, db_session):
    w = ready
    await _issue(client, w, volume=3, number="1", year=2021)
    body = (
        await client.post(
            f"/journals/{w.journal.id}/sheet-import/preview",
            files=_file(_csv(ROWS[:1])),
        )
    ).json()
    assert [(e["row"], e["column"]) for e in body["errors"]] == [(2, "volume")]


async def test_only_publishers_import(ready, client):
    w = ready
    w.current = w.handler
    for path in ("sheet-import/preview", "sheet-import"):
        r = await client.post(
            f"/journals/{w.journal.id}/{path}", files=_file(_csv(ROWS))
        )
        assert r.status_code == 403


async def test_template(client, ready):
    r = await client.get("/sheet-import/template.csv")
    assert r.status_code == 200
    assert r.text.splitlines()[0] == ",".join(COLUMNS)


# ── The PDF afterwards ────────────────────────────────────────────────────


async def test_pdf_on_an_imported_article(ready, client, db_session, stored):
    w = ready
    [issue_id] = (
        await client.post(
            f"/journals/{w.journal.id}/sheet-import", files=_file(_csv(ROWS[:1]))
        )
    ).json()["issue_ids"]
    article_id = (await client.get(f"/issues/{issue_id}")).json()["articles"][0]["id"]
    pdf = {"file": ("paper.pdf", _pdf(), "application/pdf")}
    for _ in range(2):  # a second upload replaces the first
        r = await client.put(f"/articles/{article_id}/galley", files=pdf)
        assert r.status_code == 200, r.text
    links = (await db_session.execute(select(ArticleGalley))).scalars().all()
    assert len(links) == 1
    detail = (await client.get(f"/issues/{issue_id}")).json()
    assert detail["articles"][0]["has_galley"] is True
    docx = {"file": ("x.docx", b"PK\x03\x04" + b"\x00" * 64, "application/pdf")}
    assert (
        await client.put(f"/articles/{article_id}/galley", files=docx)
    ).status_code == 415
    w.current = w.handler
    assert (
        await client.put(f"/articles/{article_id}/galley", files=pdf)
    ).status_code == 403


async def test_no_pdf_this_way_for_other_articles(ready, client):
    w = ready
    issue = (await _issue(client, w)).json()
    pdf = {"file": ("old.pdf", _pdf(), "application/pdf")}
    manual = await client.post(
        f"/journals/{w.journal.id}/articles", data=_manual(issue["id"]), files=pdf
    )
    r = await client.put(f"/articles/{manual.json()['id']}/galley", files=pdf)
    assert r.status_code == 409
