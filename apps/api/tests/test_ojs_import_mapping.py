"""
The OJS → publishing mapping (tasks/ojs-import OI3; SPEC-ojs-import R2).
Pure: runs on the OI2 fixture, no database.
"""

import uuid

import pytest

from app.ojs_import import mapping
from app.ojs_import.mapping import map_article, map_issue, not_imported, to_language
from app.ojs_import.parser import ParsedArticle, ParsedAuthor, ParsedIssue, parse
from app.schemas.publishing import ArticleIn, IssueIn
from tests.fixtures.ojs.build import LICENSE, write


@pytest.fixture(scope="module", params=["3.2", "3.3", "3.4"])
def export(request, tmp_path_factory):
    path = write(tmp_path_factory.mktemp("ojs") / "export.xml", request.param)
    with parse(path) as export:
        yield export


def _articles(export):
    return [a for i in export.issues for a in i.articles]


def _article(**kw) -> ParsedArticle:
    fields = {
        "ojs_id": "1",
        "publication_id": "2",
        "locale": "en_US",
        "date_published": "2021-02-15",
        "titles": {"en_US": "T"},
        "prefixes": {},
        "subtitles": {},
        "abstracts": {},
        "keywords": {},
        "section": {},
        "authors": [],
        "license_url": None,
        "pages": None,
        "doi": None,
        "citations": [],
        "galleys": [],
        "url_path": None,
    }
    return ParsedArticle(**{**fields, **kw})


def _author(**kw) -> ParsedAuthor:
    fields = {
        "ojs_id": "9",
        "seq": 0,
        "given": {"en_US": "Ada"},
        "family": {"en_US": "Lovelace"},
        "affiliation": {},
        "orcid": None,
        "primary_contact": False,
    }
    return ParsedAuthor(**{**fields, **kw})


# ── The tables are data ───────────────────────────────────────────────────


def test_the_tables_are_data():
    assert mapping.LOCALES["en_US"] == "en"
    assert mapping.LOCALES["id_ID"] == "id"
    assert mapping.LOCALES["pt_BR"] == "pt-BR"
    assert to_language("en") == "en"  # OJS 3.4 writes these already
    assert to_language("sr_RS@latin") == "sr-Latn-RS"
    assert to_language("xx_YY") == "xx-YY"  # not in the map: same shape
    assert [row["here"] for row in mapping.MAPPING][:2] == [
        "issues, status PUBLISHED",
        "articles, source OJS_IMPORT, status PUBLISHED",
    ]
    assert set(mapping.NOT_IMPORTED) >= {
        "unpublished_submission",
        "older_publication",
        "non_pdf_galley",
        "supplementary_file",
        "issue_cover",
    }


# ── Issues ────────────────────────────────────────────────────────────────


def test_issue_fields(export):
    issue = export.issues[0]
    fields = map_issue(issue, primary="en")
    assert fields.fields == {
        "volume": 1,
        "number": "1",
        "year": 2021,
        "title": "Issue 1 & friends",
        "cover_date": None,
    }
    assert str(fields.published_at) == "2021-01-01"
    IssueIn(**fields.fields)  # what the publishing service takes
    assert map_issue(issue, primary="id").fields["title"] == "Terbitan 1"


def test_issue_gaps():
    issue = ParsedIssue(
        ojs_id="4",
        volume="IV",
        number=None,
        year=None,
        titles={},
        date_published="2019-05-01",
        url_path=None,
    )
    mapped = map_issue(issue, primary="en")
    assert mapped.fields["year"] == 2019  # from the publication date
    assert mapped.fields["volume"] is None
    assert [n.kind for n in mapped.notices] == ["volume_not_a_number"]


# ── Articles ──────────────────────────────────────────────────────────────


def test_every_fixture_article_maps_to_an_article_in(export):
    for a in _articles(export):
        mapped = map_article(a, primary="en")
        ArticleIn(issue_id=uuid.uuid4(), **mapped.fields)


def test_article_fields(export):
    a = _articles(export)[0]
    mapped = map_article(a, primary="en")
    f = mapped.fields
    assert [t["language"] for t in f["texts"]] == ["en", "id"]
    en, id_ = f["texts"]
    assert en == {
        "language": "en",
        "title": "Article 1: soils & <roots> v2: A subtitle 1",
        "abstract": "Abstract of article 1.",
        "keywords": ["soil", "roots"],
    }
    assert id_["title"] == "Artikel 1: tanah dan akar"
    assert f["article_type"] == "Research Articles"
    assert (f["license_url"], f["doi"]) == (LICENSE, "10.5555/acn.1")
    assert (f["first_page"], f["last_page"], f["article_number"]) == ("11", "19", None)
    assert len(f["references"]) == 3
    assert str(mapped.published_at) == "2021-02-15"


def test_contributors(export):
    a7 = _articles(export)[6]
    mapped = map_article(a7, primary="en")
    c = mapped.fields["contributors"]
    assert [x["display_name"] for x in c] == [
        "Ada Lovelace",
        "Siti Nurhaliza",
        "Łukasz Żółć",
    ]
    assert [x["is_corresponding"] for x in c] == [True, False, False]
    assert c[0]["orcid_ref"] == "0000-0002-1825-0097"  # bare, from the URL
    assert c[1]["orcid_ref"] is None  # bad check digit: dropped …
    (notice,) = mapped.notices
    assert notice.kind == "orcid_dropped"  # … and listed
    assert "0000-0002-1825-0098" in notice.message
    # one string per locale in OJS: one affiliation (a split is a fill, OI12)
    assert c[1]["affiliations"] == [
        {"name": "Institut Teknologi Bandung; Universitas Gadjah Mada", "ror_id": None}
    ]
    assert all("email" not in x for x in c)


def test_html_becomes_text():
    a = _article(
        titles={"en_US": "On <i>Homo</i> &amp; <b>sapiens</b>"},
        abstracts={"en_US": "<p>First &lt;para&gt;.</p>\n<p>Second<br/>line.</p>"},
    )
    (text,) = map_article(a, primary="en").fields["texts"]
    assert text["title"] == "On Homo & sapiens"
    assert text["abstract"] == "First <para>.\n\nSecond\nline."
    # citations are plain text in OJS: a "<" stays
    a = _article(citations=["Smith,  J. <2020>  & co."])
    assert map_article(a, primary="en").fields["references"] == [
        "Smith, J. <2020> & co."
    ]


def test_the_primary_language_comes_first_and_holds_single_values():
    a = _article(
        locale="id_ID",
        titles={"en_US": "English", "id_ID": "Indonesia"},
        section={"en_US": "Articles", "id_ID": "Artikel"},
        authors=[_author(given={"id_ID": "Siti"}, family={"id_ID": "N"})],
    )
    f = map_article(a, primary="en").fields
    assert [t["language"] for t in f["texts"]] == ["en", "id"]
    assert f["article_type"] == "Articles"
    assert f["contributors"][0]["display_name"] == "Siti N"  # the one locale there is
    # a journal language OJS doesn't have: the submission's own locale leads
    f = map_article(a, primary="fr").fields
    assert [t["language"] for t in f["texts"]] == ["id", "en"]
    assert f["article_type"] == "Artikel"


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        ("11-19", ("11", "19", None)),
        ("11–19", ("11", "19", None)),
        ("pp. 3 - 9", ("3", "9", None)),
        ("42", ("42", None, None)),
        ("e1234", (None, None, "e1234")),
        (None, (None, None, None)),
    ],
)
def test_pages(pages, expected):
    f = map_article(_article(pages=pages), primary="en").fields
    assert (f["first_page"], f["last_page"], f["article_number"]) == expected


def test_a_name_without_given_or_family():
    a = _article(authors=[_author(given={}, family={"en_US": "Consortium X"})])
    (c,) = map_article(a, primary="en").fields["contributors"]
    assert (c["given_name"], c["family_name"], c["display_name"]) == (
        None,
        "Consortium X",
        "Consortium X",
    )


# ── What isn't imported ───────────────────────────────────────────────────


def test_not_imported_counts(export):
    counts = not_imported(export)
    assert list(counts) == list(mapping.NOT_IMPORTED)  # every kind, in order
    assert counts["unpublished_submission"] == 1
    assert counts["older_publication"] == 1
    assert counts["non_pdf_galley"] == 1
    assert counts["supplementary_file"] == 1
    assert counts["issue_cover"] == 5
    assert counts["unpublished_issue"] == 0
