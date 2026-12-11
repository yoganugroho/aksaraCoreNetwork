"""
The OJS 2.4 reader (tasks/ojs-import OI11; SPEC-ojs-import R1, R2, R7).
Pure: no database. Exports come from tests/fixtures/ojs/build.py, version
2.4, which is written from memory of OJS 2.4's DTD until the pilot's real
export arrives.
"""

import uuid
from pathlib import Path

import pytest

from app.ojs_import.mapping import map_article, not_imported
from app.ojs_import.parser import OjsParseError, parse
from app.schemas.publishing import ArticleIn
from tests.fixtures.ojs.build import LICENSE, OJS2_DOCTYPE, UNLICENSED_UP_TO, write

from . import test_ojs_import_mapping as _oi3
from . import test_ojs_import_parser as _oi2

no_outside_access = _oi2.no_outside_access

# The OI3 mapping tests that hold for every version, run on the 2.4 fixture
test_issue_fields = _oi3.test_issue_fields
test_every_fixture_article_maps_to_an_article_in = (
    _oi3.test_every_fixture_article_maps_to_an_article_in
)

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n' + OJS2_DOCTYPE.format(root="issues")


@pytest.fixture(scope="module")
def export(tmp_path_factory):
    path = write(tmp_path_factory.mktemp("ojs2") / "export.xml", "2.4")
    with parse(path) as export:
        yield export


def _articles(export):
    return [a for i in export.issues for a in i.articles]


def _xml(tmp_path, body: str) -> Path:
    path = tmp_path / "export.xml"
    path.write_text(HEAD + body)
    return path


def _one(tmp_path, article: str, issue_attrs: str = 'published="true"') -> Path:
    return _xml(
        tmp_path,
        f"<issues><issue {issue_attrs}><volume>3</volume><number>2</number>"
        "<year>2015</year><section><title locale='en_US'>Articles</title>"
        f"{article}</section></issue></issues>",
    )


# ── The fixture ───────────────────────────────────────────────────────────


def test_the_fixture_parses(export):
    assert (export.format, export.version) == ("ojs2", "2.4.8")
    assert len(export.issues) == 5
    assert len(_articles(export)) == 50
    assert {k: v for k, v in export.skipped.items() if v} == {
        "unpublished_issue": 1,
        "unpublished_submission": 1,
        "non_pdf_galley": 1,  # the HTML galley
        "supplementary_file": 1,
        "issue_cover": 6,
    }
    assert [n.kind for n in export.notices] == ["non_pdf_galley"]
    assert list(not_imported(export).values())[:2] == [1, 1]


def test_issue_fields_are_read(export):
    issue = export.issues[0]
    assert (issue.volume, issue.number, issue.year) == ("1", "1", "2021")
    assert issue.titles == {"en_US": "Issue 1 & friends", "id_ID": "Terbitan 1"}
    assert issue.date_published == "2021-01-01"
    # no ids in an OJS 2 export: the key is the issue's identification
    assert issue.ojs_id == "v1-n1-2021"
    assert issue.url_path is None


def test_article_fields_are_read(export):
    a = _articles(export)[0]
    # one version per article; no id in the export, so the DOI is the key
    assert a.ojs_id == a.publication_id == "10.5555/acn.1"
    assert a.doi == "10.5555/acn.1"
    assert a.url_path is None
    assert a.locale == "en_US"
    assert a.titles == {
        "en_US": "Article 1: soils &amp; &lt;roots&gt;",  # HTML, as in OJS
        "id_ID": "Artikel 1: tanah dan akar",
    }
    assert a.abstracts["id_ID"] == "<p>Abstrak artikel 1.</p>"
    assert a.keywords == {"en_US": ["soil", "roots"], "id_ID": ["tanah"]}
    assert a.section == {"en_US": "Research Articles", "id_ID": "Artikel Penelitian"}
    assert (a.pages, a.date_published) == ("11-19", "2021-02-15")
    assert (a.prefixes, a.subtitles, a.citations) == ({}, {}, [])


def test_authors_are_read(export):
    a7 = _articles(export)[6]
    assert [x.given["en_US"] for x in a7.authors] == ["Ada", "Siti Binti", "Łukasz"]
    assert [x.family["en_US"] for x in a7.authors] == ["Lovelace", "Nurhaliza", "Żółć"]
    assert [x.primary_contact for x in a7.authors] == [True, False, False]
    assert [x.seq for x in a7.authors] == [0, 1, 2]
    assert a7.authors[1].affiliation == {
        "en_US": "Institut Teknologi Bandung; Universitas Gadjah Mada",
        "id_ID": "Institut Teknologi Bandung; Universitas Gadjah Mada",
    }
    assert all(x.orcid is None for x in a7.authors)
    assert all(not hasattr(x, "email") for x in a7.authors)


def test_licenses_some_with_and_some_without(export):
    articles = _articles(export)
    assert {a.license_url for a in articles[:UNLICENSED_UP_TO]} == {None}
    assert {a.license_url for a in articles[UNLICENSED_UP_TO:]} == {LICENSE}


def test_galleys_go_to_temp_files_and_are_removed(tmp_path):
    path = write(tmp_path / "export.xml", "2.4")
    with parse(path) as export:
        articles = _articles(export)
        for a in articles:
            (g,) = a.galleys
            assert (g.label, g.locale) == ("PDF", "en_US")
            assert g.file_name.startswith("article-") and g.file_name.endswith(".pdf")
            assert g.path.read_bytes().startswith(b"%PDF-")
            assert g.size == g.path.stat().st_size == 2048
        tmp = articles[0].galleys[0].path.parent
        # only the imported PDFs stay: no HTML, supplementary or cover bytes
        assert sorted(tmp.iterdir()) == sorted(a.galleys[0].path for a in articles)
    assert not tmp.exists()


def test_one_file_per_issue(tmp_path):
    path = write(tmp_path / "issue.xml", "2.4", root_issue=True)
    with parse(path) as export:
        assert len(export.issues) == 1
        assert len(export.issues[0].articles) == 10


# ── Mapping (OI3) on the 2.4 shapes ───────────────────────────────────────


def test_article_maps_like_ojs3(export):
    a7 = _articles(export)[6]
    mapped = map_article(a7, primary="en")
    f = mapped.fields
    assert [t["language"] for t in f["texts"]] == ["en", "id"]
    assert f["texts"][0] == {
        "language": "en",
        "title": "Article 7: soils & <roots>",
        "abstract": "Abstract of article 7.",
        "keywords": ["soil", "roots"],
    }
    assert f["article_type"] == "Research Articles"
    assert [c["display_name"] for c in f["contributors"]] == [
        "Ada Lovelace",
        "Siti Binti Nurhaliza",
        "Łukasz Żółć",
    ]
    assert f["contributors"][1]["affiliations"] == [
        {"name": "Institut Teknologi Bandung; Universitas Gadjah Mada", "ror_id": None}
    ]
    assert (f["doi"], f["license_url"], f["references"]) == ("10.5555/acn.7", None, [])
    assert mapped.notices == []
    ArticleIn(issue_id=uuid.uuid4(), **f)


# ── Edge cases ────────────────────────────────────────────────────────────


def test_keys_without_a_doi(tmp_path):
    """The key is an id if the export has one, else `public_id`, else the
    DOI, else the article's place in its issue."""
    article = "<article locale='en_US'>{}<title locale='en_US'>T{}</title></article>"
    path = _one(
        tmp_path,
        article.format('<id type="internal">77</id>', 1)
        + article.format("", 2).replace("<article", "<article public_id='old-2'")
        + article.format("", 3),
    )
    with parse(path) as export:
        (issue,) = export.issues
        assert issue.ojs_id == "v3-n2-2015"
        assert [(a.ojs_id, a.url_path) for a in issue.articles] == [
            ("77", None),
            ("old-2", "old-2"),
            ("v3-n2-2015/3", None),
        ]


def test_an_issue_public_id_is_its_key(tmp_path):
    path = _one(tmp_path, "", issue_attrs='published="true" public_id="spring15"')
    with parse(path) as export:
        assert (export.issues[0].ojs_id, export.issues[0].url_path) == (
            "spring15",
            "spring15",
        )


def test_a_remote_galley_is_skipped(tmp_path):
    path = _one(
        tmp_path,
        "<article locale='en_US'><title locale='en_US'>T</title>"
        "<galley locale='en_US'><label>PDF</label>"
        "<file><href src='http://old.example/x.pdf' mime_type='application/pdf'/>"
        "</file></galley></article>",
    )
    with parse(path) as export:
        assert export.issues[0].articles[0].galleys == []
        assert export.skipped["remote_galley"] == 1


def test_a_non_pdf_named_pdf_is_flagged(tmp_path):
    path = write(
        tmp_path / "export.xml", "2.4", issues=1, per_issue=2, fake_pdf=2, extras=False
    )
    with parse(path) as export:
        assert export.issues[0].articles[1].galleys == []
        (notice,) = (n for n in export.notices if n.ojs_id == "10.5555/acn.2")
        assert notice.kind == "non_pdf_galley"
        assert "named .pdf" in notice.message


def test_bad_base64_is_a_notice(tmp_path):
    path = _one(
        tmp_path,
        "<article locale='en_US'><title locale='en_US'>T</title>"
        "<galley locale='en_US'><label>PDF</label><file>"
        "<embed filename='a.pdf' encoding='base64'>@@not base64@@</embed>"
        "</file></galley></article>",
    )
    with parse(path) as export:
        assert export.issues[0].articles[0].galleys == []
        assert [n.kind for n in export.notices] == ["bad_galley"]


def test_unpublished_issue_articles_are_skipped_and_their_files_removed(tmp_path):
    path = write(tmp_path / "export.xml", "2.4", issues=1, per_issue=3, extras=False)
    path.write_text(path.read_text().replace('published="true"', 'published="false"'))
    with parse(path) as export:
        assert export.issues == []
        assert export.skipped["unpublished_issue"] == 1
        assert export.skipped["unpublished_submission"] == 3
        assert export.notices == []


def test_parsing_touches_nothing_outside(tmp_path, no_outside_access):
    """The DTD named in the DOCTYPE is never fetched or opened."""
    path = write(tmp_path / "export.xml", "2.4", issues=1, per_issue=2)
    no_outside_access.clear()
    with parse(path) as export:
        tmp = str(export.issues[0].articles[0].galleys[0].path.parent)
    assert {p for p in no_outside_access if not p.startswith(tmp)} == {str(path)}


def test_an_entity_reference_is_not_expanded(tmp_path, no_outside_access):
    path = _one(tmp_path, "<article><title locale='en_US'>&xxe;</title></article>")
    with pytest.raises(OjsParseError, match="well-formed"), parse(path):
        pass


def test_a_declared_entity_is_refused(tmp_path):
    path = tmp_path / "export.xml"
    path.write_text(
        HEAD[:-1] + " [<!ENTITY a 'b'>]><issues/>"  # an internal subset
    )
    with pytest.raises(OjsParseError, match="declares its own"), parse(path):
        pass


def test_the_limits_apply(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ojs_import.parser.MAX_DEPTH", 5)
    path = _one(
        tmp_path,
        "<article><indexing><subject><b><i>x</i></b></subject>" "</indexing></article>",
    )
    with pytest.raises(OjsParseError, match="more than 5 deep"), parse(path):
        pass


def test_memory_stays_flat(tmp_path):
    galley = 400 * 1024
    small = write(tmp_path / "s.xml", "2.4", issues=1, per_issue=5, galley_bytes=galley)
    large = write(
        tmp_path / "l.xml", "2.4", issues=2, per_issue=10, galley_bytes=galley
    )
    assert large.stat().st_size > 10 * 1024 * 1024
    small_peak, large_peak = _oi2._peak(small), _oi2._peak(large)
    assert large_peak < 4 * 1024 * 1024
    assert large_peak < small_peak + 1024 * 1024, (small_peak, large_peak)
