"""
The OJS native XML parser (tasks/ojs-import OI2; SPEC-ojs-import R1, R2,
R7). Pure: no database. Exports come from tests/fixtures/ojs/build.py.
"""

import builtins
import socket
import tracemalloc
import urllib.request
from pathlib import Path

import pytest

from app.ojs_import import parser
from app.ojs_import.parser import OjsParseError, detect_format, parse
from tests.fixtures.ojs.build import BAD_ORCID, LICENSE, write

OJS2 = '<!DOCTYPE issues PUBLIC "-//PKP//OJS Articles and Issues XML//EN" "{}">'
OJS2_URL = "http://pkp.sfu.ca/ojs/dtds/2.4.8/native.dtd"
NS_ROOT = '<issues xmlns="http://pkp.sfu.ca">'


@pytest.fixture
def no_outside_access(monkeypatch):
    """Fail on any network use; record every file opened."""
    opened = []
    real_open = builtins.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    def refuse(*args, **kwargs):
        raise AssertionError("network access")

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    return opened


def _xml(tmp_path, body: str, name="export.xml") -> Path:
    path = tmp_path / name
    path.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + body)
    return path


# ── The fixture, per version ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("version", "found", "en", "id_"),
    [
        ("3.2", "3.2", "en_US", "id_ID"),
        ("3.3", "3.3–3.4", "en_US", "id_ID"),
        ("3.4", "3.3–3.4", "en", "id"),
    ],
)
def test_the_fixture_parses(tmp_path, version, found, en, id_):
    path = write(tmp_path / "export.xml", version)
    with parse(path) as export:
        assert (export.format, export.version) == ("ojs3", found)
        assert len(export.issues) == 5
        articles = [a for i in export.issues for a in i.articles]
        assert len(articles) == 50
        assert {k: v for k, v in export.skipped.items() if v} == {
            "unpublished_submission": 1,
            "older_publication": 1,
            "non_pdf_galley": 1,  # the HTML galley
            "supplementary_file": 1,
            "issue_cover": 5,
        }
        assert [n.kind for n in export.notices] == ["non_pdf_galley"]

        issue = export.issues[0]
        assert (issue.ojs_id, issue.volume, issue.number, issue.year) == (
            "1",
            "1",
            "1",
            "2021",
        )
        assert issue.titles == {en: "Issue 1 & friends", id_: "Terbitan 1"}
        assert issue.date_published == "2021-01-01"

        first = articles[0]  # has an older version: the current one is read
        assert first.titles[en] == "Article 1: soils &amp; &lt;roots&gt; v2"  # HTML
        assert first.titles[id_] == "Artikel 1: tanah dan akar"
        assert first.abstracts[en] == "<p>Abstract of article 1.</p>"
        assert first.keywords == {en: ["soil", "roots"], id_: ["tanah"]}
        assert first.section == {en: "Research Articles", id_: "Artikel Penelitian"}
        assert (first.doi, first.license_url, first.pages) == (
            "10.5555/acn.1",
            LICENSE,
            "11-19",
        )
        assert first.date_published == "2021-02-15"
        assert len(first.citations) == 3 and "&" in first.citations[0]

        a7 = articles[6]
        assert [a.family[en] for a in a7.authors] == ["Lovelace", "Nurhaliza", "Żółć"]
        assert [a.primary_contact for a in a7.authors] == [True, False, False]
        assert a7.authors[1].orcid == f"https://orcid.org/{BAD_ORCID}"
        assert a7.authors[1].affiliation[en] == (
            "Institut Teknologi Bandung; Universitas Gadjah Mada"
        )
        assert all(not hasattr(a, "email") for a in a7.authors)

        for a in articles:
            assert [g.label for g in a.galleys] == ["PDF"]  # HTML one dropped
            g = a.galleys[0]
            assert g.path.read_bytes().startswith(b"%PDF-")
            assert g.size == g.path.stat().st_size == 2048
        tmp = first.galleys[0].path.parent
        assert sorted(tmp.iterdir()) == sorted(a.galleys[0].path for a in articles)
    assert not tmp.exists()  # removed when the block ends


def test_temp_files_go_even_when_the_run_fails(tmp_path):
    path = write(tmp_path / "export.xml", issues=1, per_issue=2, extras=False)
    with pytest.raises(RuntimeError), parse(path) as export:
        tmp = export.issues[0].articles[0].galleys[0].path.parent
        raise RuntimeError("the import failed")
    assert not tmp.exists()


def test_a_failed_parse_leaves_no_temp_files(tmp_path, monkeypatch):
    made = []
    real = parser.tempfile.mkdtemp
    monkeypatch.setattr(
        parser.tempfile, "mkdtemp", lambda **kw: made.append(real(**kw)) or made[-1]
    )
    path = write(tmp_path / "export.xml", issues=1, per_issue=2, extras=False)
    path.write_text(path.read_text().replace("</issues>", ""))  # truncated
    with pytest.raises(OjsParseError, match="well-formed"), parse(path):
        pass
    assert made and not Path(made[0]).exists()


def test_one_file_per_issue(tmp_path):
    path = write(tmp_path / "issue.xml", root_issue=True)
    with parse(path) as export:
        assert len(export.issues) == 1
        assert len(export.issues[0].articles) == 10


def test_ojs_3_1_is_refused_with_the_version(tmp_path):
    path = _xml(
        tmp_path,
        NS_ROOT + '<issue published="1"><articles><article status="3">'
        '<id type="internal">1</id><title locale="en_US">Old</title>'
        "</article></articles></issue></issues>",
    )
    with pytest.raises(OjsParseError, match="3.1 or earlier"), parse(path):
        pass


def test_an_unpublished_issue_is_skipped(tmp_path):
    path = write(tmp_path / "export.xml", issues=1, per_issue=3, extras=False)
    path.write_text(
        path.read_text().replace('<issue published="1"', '<issue published="0"')
    )
    with parse(path) as export:
        assert export.issues == []
        assert export.skipped["unpublished_issue"] == 1
        assert export.skipped["unpublished_submission"] == 3


# ── The format, from the prolog ───────────────────────────────────────────


def test_ojs3_is_known_by_its_namespace(tmp_path, no_outside_access):
    assert detect_format(_xml(tmp_path, NS_ROOT + "</issues>")).format == "ojs3"
    path = _xml(tmp_path, "<!-- a comment -->\n<issue xmlns='http://pkp.sfu.ca'/>")
    assert detect_format(path).format == "ojs3"
    with pytest.raises(OjsParseError, match="PKP namespace"):
        detect_format(_xml(tmp_path, "<issues></issues>"))
    with pytest.raises(OjsParseError, match="root element is <articles>"):
        detect_format(_xml(tmp_path, '<articles xmlns="http://pkp.sfu.ca"/>'))
    with pytest.raises(OjsParseError, match="ISO-8859-1"):
        detect_format(
            tmp_path.joinpath("latin.xml").write_text(
                '<?xml version="1.0" encoding="ISO-8859-1"?>' + NS_ROOT
            )
            and tmp_path / "latin.xml"
        )
    with pytest.raises(OjsParseError, match="isn't an XML file"):
        detect_format(_xml(tmp_path, "hello"))


@pytest.mark.parametrize(
    ("doctype", "version"),
    [
        (OJS2.format(OJS2_URL), "2.4.8"),
        (OJS2.format("https://pkp.sfu.ca/ojs/dtds/2.4/native.dtd"), "2.4"),
        (OJS2.format("native.dtd"), None),
        ('<!DOCTYPE issues SYSTEM "native.dtd">', None),
    ],
)
def test_ojs2_doctype_is_recognised_and_never_fetched(
    tmp_path, no_outside_access, doctype, version
):
    path = _xml(tmp_path, doctype + "\n<issues></issues>")
    assert detect_format(path) == parser.Detected("ojs2", version)
    with parse(path) as export:  # read by the OJS 2 reader (OI11)
        assert (export.format, export.version) == ("ojs2", version or "2.4")
        assert export.issues == []
    assert set(no_outside_access) == {str(path)}  # the DTD was never opened


@pytest.mark.parametrize(
    ("doctype", "message"),
    [
        (OJS2.format("http://pkp.sfu.ca/ojs/dtds/2.3.6/native.dtd"), "OJS 2.3.6"),
        (OJS2.format("file:///etc/passwd"), "other than OJS 2"),
        (OJS2.format("http://evil.example/native.dtd"), "other than OJS 2"),
        (
            '<!DOCTYPE issues PUBLIC "-//W3C//DTD XHTML 1.0//EN" "native.dtd">',
            "other than OJS 2",
        ),
        ("<!DOCTYPE html>", "other than OJS 2"),
        (OJS2.format(OJS2_URL)[:-1] + " [ <!ENTITY a 'b'> ]>", "declares its own"),
        (OJS2.format(OJS2_URL) + OJS2.format(OJS2_URL), "two DOCTYPEs"),
    ],
)
def test_other_doctypes_are_refused(tmp_path, no_outside_access, doctype, message):
    path = _xml(tmp_path, doctype + "\n<issues></issues>")
    with pytest.raises(OjsParseError, match=message):
        detect_format(path)
    assert set(no_outside_access) == {str(path)}


# ── Hostile inputs (criterion 4) ──────────────────────────────────────────

XXE = (
    '<!DOCTYPE issues [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>'
    + NS_ROOT
    + "<issue><description>&xxe;</description></issue></issues>"
)
LAUGHS = (
    "<!DOCTYPE issues [ <!ENTITY a 'ha'>"
    + "".join(
        f" <!ENTITY {chr(98 + i)} '{('&' + chr(97 + i) + ';') * 10}'>" for i in range(9)
    )
    + " ]>"
    + NS_ROOT
    + "<issue><description>&j;</description></issue></issues>"
)


@pytest.mark.parametrize("body", [XXE, LAUGHS], ids=["xxe", "billion-laughs"])
def test_entities_are_refused_without_being_read(tmp_path, no_outside_access, body):
    path = _xml(tmp_path, body)
    with pytest.raises(OjsParseError, match="declares its own"), parse(path):
        pass
    assert set(no_outside_access) == {str(path)}
    # and the XML reader refuses them too, should one get past the prolog
    with pytest.raises(OjsParseError, match="aren't allowed"):
        parser._stream(path, tmp_path, lambda el, stack: None)
    assert "/etc/passwd" not in no_outside_access


def test_a_too_deep_tree_is_refused(tmp_path):
    deep = "<x>" * (parser.MAX_DEPTH + 1) + "</x>" * (parser.MAX_DEPTH + 1)
    path = _xml(tmp_path, NS_ROOT + deep + "</issues>")
    too_deep = f"more than {parser.MAX_DEPTH} deep"
    with pytest.raises(OjsParseError, match=too_deep), parse(path):
        pass


def test_too_many_elements_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(parser, "MAX_ELEMENTS", 100)
    path = write(tmp_path / "export.xml", issues=1, per_issue=5, extras=False)
    with pytest.raises(OjsParseError, match="more than 100 elements"), parse(path):
        pass


def test_a_non_pdf_named_pdf_is_flagged_and_not_kept(tmp_path):
    path = write(
        tmp_path / "export.xml", issues=1, per_issue=5, extras=False, fake_pdf=3
    )
    with parse(path) as export:
        a3 = export.issues[0].articles[2]
        assert a3.galleys == []
        (notice,) = export.notices
        assert (notice.kind, notice.ojs_id) == ("non_pdf_galley", "103")
        assert "named .pdf but is text/html" in notice.message
        kept = list(export.issues[0].articles[0].galleys[0].path.parent.iterdir())
        assert len(kept) == 4  # the other four PDFs only


def test_bad_base64_is_flagged(tmp_path):
    path = write(tmp_path / "export.xml", issues=1, per_issue=2, extras=False)
    text = path.read_text()
    start = text.index('<embed encoding="base64">', text.index("<submission_file"))
    start += len('<embed encoding="base64">')
    path.write_text(text[:start] + "!!!" + text[start:])
    with parse(path) as export:
        assert export.issues[0].articles[0].galleys == []
        assert export.notices[0].kind == "bad_galley"


# ── Memory stays flat ─────────────────────────────────────────────────────


def _peak(path: Path) -> int:
    tracemalloc.start()
    try:
        with parse(path) as export:
            assert export.issues
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_memory_stays_flat(tmp_path):
    """Galleys go to disk in chunks: four times the data, about the same peak."""
    galley = 400 * 1024
    small = write(tmp_path / "s.xml", issues=1, per_issue=5, galley_bytes=galley)
    large = write(tmp_path / "l.xml", issues=2, per_issue=10, galley_bytes=galley)
    assert large.stat().st_size > 10 * 1024 * 1024
    small_peak, large_peak = _peak(small), _peak(large)
    assert large_peak < 4 * 1024 * 1024
    assert large_peak < small_peak + 1024 * 1024, (small_peak, large_peak)
