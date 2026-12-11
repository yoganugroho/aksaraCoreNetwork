"""
Synthetic OJS native XML exports (tasks/ojs-import OI2 for 3.x, OI11 for
2.4), written from memory of the formats, not from real exports: correct
this file when real ones are available (OJS 2.4: see `_Writer2`).

    python -m tests.fixtures.ojs.build 3.3 /tmp/ojs33.xml
    python -m tests.fixtures.ojs.build 2.4 /tmp/ojs24.xml

Differences by version, as far as known:
- 3.2 embeds a galley's bytes in `<submission_file><revision>`; 3.3 and 3.4
  in `<submission_file><file>`, and 3.2 refers to it with a `revision`.
- 3.4 writes locales as `en` and `id`; 3.2 and 3.3 as `en_US` and `id_ID`.

Titles and abstracts are HTML, as in OJS. Each export has `issues * per_issue` published articles (50 by default) in
two locales, two or three authors each (ORCID iDs, one combined two-
affiliation string), DOIs, citations and a PDF galley. With `extras`, the
first issue also has what must be skipped: an unpublished submission, an
older publication version, an HTML galley, a supplementary file; every
issue has a cover. Article 7's second author has an ORCID iD with a bad
check digit.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import fitz

VERSIONS = ("3.2", "3.3", "3.4")
ROOT = (
    '<issues xmlns="http://pkp.sfu.ca"'
    ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
    ' xsi:schemaLocation="http://pkp.sfu.ca native.xsd">'
)
ORCIDS = ("0000-0002-1825-0097", "0000-0001-5109-3700", "0000-0002-9079-593X")
BAD_ORCID = "0000-0002-1825-0098"
AFFILIATIONS = (
    "Universitas Indonesia",
    "Institut Teknologi Bandung; Universitas Gadjah Mada",  # two in one string
    "Universiti Malaya",
)
NAMES = (("Ada", "Lovelace"), ("Siti", "Nurhaliza"), ("Łukasz", "Żółć"))
LICENSE = "https://creativecommons.org/licenses/by/4.0/"


def pdf_bytes(size: int = 2048, marker: str = "") -> bytes:
    """A one-page PDF, padded after %%EOF to about `size` bytes."""
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), f"Galley {marker}")
    data = doc.tobytes()
    return data + b"\n%" + b"x" * max(0, size - len(data) - 2)


def _b64(data: bytes) -> str:
    text = base64.b64encode(data).decode()
    return "\n".join(text[i : i + 76] for i in range(0, len(text), 76))


def _t(tag: str, text: str, **attrs: str) -> str:
    attr = "".join(f" {k}={quoteattr(v)}" for k, v in attrs.items())
    return f"<{tag}{attr}>{escape(text)}</{tag}>"


class _Writer:
    def __init__(self, version: str, galley_bytes: int, licenses: bool = True):
        self.licenses = licenses
        if version not in VERSIONS:
            raise ValueError(f"unknown version {version}")
        self.version = version
        self.galley_bytes = galley_bytes
        short = version == "3.4"
        self.en, self.id = ("en", "id") if short else ("en_US", "id_ID")
        self.next_id = 1000

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id

    def submission_file(self, fid: int, name: str, data: bytes, genre: str) -> str:
        loc = self.en
        if self.version == "3.2":
            ext = name.rsplit(".", 1)[-1]
            return (
                f'<submission_file stage="proof" id="{fid}">'
                f'<revision number="1" genre={quoteattr(genre)} filename={quoteattr(name)}'
                f' viewable="false" date_uploaded="2021-01-05" date_modified="2021-01-05"'
                f' filesize="{len(data)}" filetype="application/{ext}" uploader="admin">'
                f"{_t('name', name, locale=loc)}"
                f'<embed encoding="base64">{_b64(data)}</embed>'
                "</revision></submission_file>"
            )
        return (
            f'<submission_file id="{fid}" file_id="{fid + 5000}" stage="proof"'
            f' genre={quoteattr(genre)} uploader="admin" viewable="false"'
            f' created_at="2021-01-05" updated_at="2021-01-05">'
            f"{_t('name', name, locale=loc)}"
            f'<file id="{fid + 5000}" filesize="{len(data)}"'
            f' extension={quoteattr(name.rsplit(".", 1)[-1])}>'
            f'<embed encoding="base64">{_b64(data)}</embed></file>'
            "</submission_file>"
        )

    def galley(self, file_id: int, label: str) -> str:
        rev = ' revision="1"' if self.version == "3.2" else ""
        return (
            f'<article_galley approved="false" locale="{self.en}">'
            f'<id type="internal" advice="ignore">{self.new_id()}</id>'
            f"{_t('name', label, locale=self.en)}<seq>0</seq>"
            f'<submission_file_ref id="{file_id}"{rev}/></article_galley>'
        )

    def authors(self, n: int) -> tuple[str, int]:
        out, first = [], None
        for i in range(2 + n % 2):
            aid = self.new_id()
            first = first or aid
            given, family = NAMES[i]
            orcid = BAD_ORCID if (n == 7 and i == 1) else ORCIDS[i]
            out.append(
                f'<author include_in_browse="true" user_group_ref="Author"'
                f' seq="{i}" id="{aid}">'
                f"{_t('givenname', given, locale=self.en)}"
                f"{_t('familyname', family, locale=self.en)}"
                f"{_t('affiliation', AFFILIATIONS[i], locale=self.en)}"
                f"{_t('affiliation', AFFILIATIONS[i], locale=self.id)}"
                f"<country>ID</country>"
                f"<email>author{n}.{i}@example.org</email>"
                f"<orcid>https://orcid.org/{orcid}</orcid></author>"
            )
        return "<authors>" + "".join(out) + "</authors>", first

    def publication(
        self, n: int, pub_id: int, version: int, galleys: str, status: str = "3"
    ) -> str:
        authors, primary = self.authors(n)
        en, id_ = self.en, self.id
        return (
            f'<publication version="{version}" status="{status}"'
            f' primary_contact_id="{primary}" url_path="" seq="0"'
            f' date_published="2021-0{1 + n % 9}-15" section_ref="ART"'
            f' access_status="0" locale="{en}">'
            f'<id type="internal" advice="ignore">{pub_id}</id>'
            f'<id type="doi" advice="update">10.5555/acn.{n}</id>'
            f"{_t('title', f'Article {n}: soils &amp; &lt;roots&gt; v{version}', locale=en)}"
            f"{_t('title', f'Artikel {n}: tanah dan akar', locale=id_)}"
            f"{_t('subtitle', f'A subtitle {n}', locale=en)}"
            f"{_t('abstract', f'<p>Abstract of article {n}.</p>', locale=en)}"
            f"{_t('abstract', f'<p>Abstrak artikel {n}.</p>', locale=id_)}"
            + (f"<licenseUrl>{LICENSE}</licenseUrl>" if self.licenses else "")
            + f"{_t('copyrightHolder', 'The authors', locale=en)}"
            "<copyrightYear>2021</copyrightYear>"
            f'<keywords locale="{en}"><keyword>soil</keyword><keyword>roots</keyword></keywords>'
            f'<keywords locale="{id_}"><keyword>tanah</keyword></keywords>'
            f"{authors}{galleys}"
            "<citations>"
            + "".join(
                _t("citation", f"Doe, J. ({2000 + k}). Paper {k} & more. J. Soil, {k}.")
                for k in range(3)
            )
            + f"</citations><pages>{n * 10 + 1}-{n * 10 + 9}</pages>"
            "</publication>"
        )

    def article(self, n: int, extra: str | None = None) -> str:
        sub_id = 100 + n
        files, galleys = [], []
        pdf = self.new_id()
        files.append(
            self.submission_file(
                pdf,
                f"article-{n}.pdf",
                pdf_bytes(self.galley_bytes, str(n)),
                "Article Text",
            )
        )
        galleys.append(self.galley(pdf, "PDF"))
        status, pubs = "3", []
        if extra == "fake_pdf":  # an HTML page named .pdf
            files[0] = self.submission_file(
                pdf,
                f"article-{n}.pdf",
                b"<html><body>Not a PDF</body></html>",
                "Article Text",
            )
        if extra == "html_galley":
            html = self.new_id()
            files.append(
                self.submission_file(
                    html,
                    f"article-{n}.html",
                    b"<html><body>Hi</body></html>",
                    "Article Text",
                )
            )
            galleys.append(self.galley(html, "HTML"))
        if extra == "supplementary":
            files.append(
                self.submission_file(
                    self.new_id(), "data.csv", b"a,b\n1,2\n", "Data Set"
                )
            )
        current = self.new_id()
        if extra == "older_version":
            pubs.append(self.publication(n, self.new_id(), 1, ""))
        if extra == "unpublished":
            status = "1"
        pubs.append(
            self.publication(
                n,
                current,
                2 if extra == "older_version" else 1,
                "".join(galleys),
                status="1" if extra == "unpublished" else "3",
            )
        )
        return (
            f'<article date_submitted="2020-11-01" status="{status}"'
            f' submission_progress="0" current_publication_id="{current}"'
            f' stage="production" locale="{self.en}">'
            f'<id type="internal" advice="ignore">{sub_id}</id>'
            + "".join(files)
            + "".join(pubs)
            + "</article>"
        )

    def issue(self, number: int, articles: list[str]) -> str:
        en, id_ = self.en, self.id
        cover = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 64).decode()
        return (
            f'<issue published="1" current="0" access_status="1" url_path="">'
            f'<id type="internal" advice="ignore">{number}</id>'
            f"<issue_identification><volume>{1 + number // 4}</volume>"
            f"<number>{number}</number><year>2021</year>"
            f"{_t('title', f'Issue {number} & friends', locale=en)}"
            f"{_t('title', f'Terbitan {number}', locale=id_)}"
            "</issue_identification>"
            f"<date_published>2021-0{number}-01</date_published>"
            "<last_modified>2021-06-01</last_modified>"
            '<sections><section ref="ART" seq="1">'
            '<id type="internal" advice="ignore">1</id>'
            f"{_t('abbrev', 'ART', locale=en)}"
            f"{_t('title', 'Research Articles', locale=en)}"
            f"{_t('title', 'Artikel Penelitian', locale=id_)}"
            "</section></sections>"
            f'<covers><cover locale="{en}"><cover_image>cover.png</cover_image>'
            f'<cover_image_alt_text></cover_image_alt_text>'
            f'<embed encoding="base64">{cover}</embed></cover></covers>'
            "<issue_galleys></issue_galleys>"
            "<articles>" + "".join(articles) + "</articles></issue>"
        )


OJS2_DOCTYPE = (
    '<!DOCTYPE {root} PUBLIC "-//PKP//OJS Articles and Issues XML//EN"'
    ' "http://pkp.sfu.ca/ojs/dtds/2.4.8/native.dtd">'
)
UNLICENSED_UP_TO = 20  # OJS 2.4: articles 1–20 (issues 1 and 2) have no license


class _Writer2:
    """OJS 2.4's native export, from memory of its DTD (no real file seen yet):
    no internal ids (an article's key is its DOI), names not localised
    (`firstname`, `middlename`, `lastname`), one affiliation string per
    locale, keywords as one `;`-separated `<subject>` per locale, the DOI in
    `<id type="doi">`, the license in `<permissions>`, galley bytes in
    `<galley><file><embed>`. No ORCID iDs and no citations: OJS 2.4's native
    export has neither, as far as known."""

    def __init__(self, galley_bytes: int, licenses: bool):
        self.galley_bytes, self.licenses = galley_bytes, licenses
        self.en, self.id = "en_US", "id_ID"

    @staticmethod
    def file(name: str, data: bytes, mime: str) -> str:
        return (
            f'<file><embed filename={quoteattr(name)} encoding="base64"'
            f" mime_type={quoteattr(mime)}>{_b64(data)}</embed></file>"
        )

    def authors(self, n: int) -> str:
        out = []
        for i in range(2 + n % 2):
            given, family = NAMES[i]
            out.append(
                f'<author primary_contact="{"true" if i == 0 else "false"}">'
                f"{_t('firstname', given)}"
                + (_t("middlename", "Binti") if i == 1 else "")
                + f"{_t('lastname', family)}"
                f"{_t('affiliation', AFFILIATIONS[i], locale=self.en)}"
                f"{_t('affiliation', AFFILIATIONS[i], locale=self.id)}"
                "<country>ID</country>"
                f"<email>author{n}.{i}@example.org</email>"
                f"{_t('biography', 'A biography.', locale=self.en)}"
                "</author>"
            )
        return "".join(out)

    def article(self, n: int, extra: str | None = None) -> str:
        en, id_ = self.en, self.id
        pdf = pdf_bytes(self.galley_bytes, str(n))
        if extra == "fake_pdf":
            pdf = b"<html><body>Not a PDF</body></html>"
        galleys = (
            f'<galley locale="{en}"><label>PDF</label>'
            f"{self.file(f'article-{n}.pdf', pdf, 'application/pdf')}</galley>"
        )
        if extra == "html_galley":
            galleys += (
                f'<htmlgalley locale="{en}"><label>HTML</label>'
                f"{self.file(f'article-{n}.html', b'<html>Hi</html>', 'text/html')}"
                "</htmlgalley>"
            )
        if extra == "supplementary":
            galleys += (
                '<supplemental_file type="dataset" language="en">'
                f"{_t('title', 'Data', locale=en)}"
                f"{self.file('data.csv', b'a,b', 'text/csv')}</supplemental_file>"
            )
        license = ""
        if self.licenses and n > UNLICENSED_UP_TO:
            license = f"<license_url>{LICENSE}</license_url>"
        return (
            f'<article locale="{en}" language="en">'
            f'<id type="doi">10.5555/acn.{n}</id>'
            f"{_t('title', f'Article {n}: soils &amp; &lt;roots&gt;', locale=en)}"
            f"{_t('title', f'Artikel {n}: tanah dan akar', locale=id_)}"
            f"{_t('abstract', f'<p>Abstract of article {n}.</p>', locale=en)}"
            f"{_t('abstract', f'<p>Abstrak artikel {n}.</p>', locale=id_)}"
            "<indexing>"
            f"{_t('subject', 'soil; roots', locale=en)}"
            f"{_t('subject', 'tanah', locale=id_)}"
            "</indexing>"
            f"{self.authors(n)}"
            f"<pages>{n * 10 + 1}-{n * 10 + 9}</pages>"
            f"<date_published>2021-0{1 + n % 9}-15</date_published>"
            "<permissions>"
            f"{_t('copyright_holder', 'The authors', locale=en)}"
            f"<copyright_year>2021</copyright_year>{license}"
            "</permissions>"
            f"{galleys}</article>"
        )

    def issue(self, number: int, articles: list[str], published: bool = True) -> str:
        en, id_ = self.en, self.id
        cover = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 64).decode()
        return (
            f'<issue identification="num_vol_year"'
            f' published="{"true" if published else "false"}" current="false">'
            f"{_t('title', f'Issue {number} & friends', locale=en)}"
            f"{_t('title', f'Terbitan {number}', locale=id_)}"
            f"<volume>{1 + number // 4}</volume><number>{number}</number>"
            "<year>2021</year>"
            f'<cover locale="{en}"><caption locale="{en}"></caption>'
            f'<image><embed filename="cover.png" encoding="base64"'
            f' mime_type="image/png">{cover}</embed></image></cover>'
            f"<date_published>2021-0{number}-01</date_published>"
            "<open_access/>"
            "<section>"
            f"{_t('title', 'Research Articles', locale=en)}"
            f"{_t('title', 'Artikel Penelitian', locale=id_)}"
            f"{_t('abbrev', 'ART', locale=en)}"
            + "".join(articles)
            + "</section></issue>"
        )


def _write_ojs2(
    path: Path,
    *,
    issues: int,
    per_issue: int,
    galley_bytes: int,
    extras: bool,
    root_issue: bool,
    fake_pdf: int | None,
    licenses: bool,
) -> Path:
    w = _Writer2(galley_bytes, licenses)
    with path.open("w", encoding="utf-8") as out:
        out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        out.write(OJS2_DOCTYPE.format(root="issue" if root_issue else "issues"))
        out.write("\n" if root_issue else "\n<issues>")
        n = 0
        for number in range(1, (1 if root_issue else issues) + 1):
            articles = []
            for _ in range(per_issue):
                n += 1
                articles.append(w.article(n, "fake_pdf" if n == fake_pdf else None))
            if extras and number == 1:
                for k, extra in enumerate(("html_galley", "supplementary")):
                    articles[k] = w.article(k + 1, extra)
            out.write(w.issue(number, articles))
        if extras and not root_issue:
            # an issue not yet published: its article isn't imported
            out.write(w.issue(issues + 1, [w.article(900)], published=False))
        if not root_issue:
            out.write("</issues>")
        out.write("\n")
    return path


def write(
    path: Path,
    version: str = "3.3",
    *,
    issues: int = 5,
    per_issue: int = 10,
    galley_bytes: int = 2048,
    extras: bool = True,
    root_issue: bool = False,
    fake_pdf: int | None = None,
    licenses: bool = True,
) -> Path:
    """Write an `issues` export to `path`, one issue at a time. `root_issue`
    writes a one-issue export with `<issue>` as the root (OJS's per-issue
    export); `fake_pdf` makes that article's galley an HTML page named .pdf.
    Version `2.4` writes OJS 2.4's format (`_Writer2`)."""
    path = Path(path)
    if version == "2.4":
        return _write_ojs2(
            path,
            issues=issues,
            per_issue=per_issue,
            galley_bytes=galley_bytes,
            extras=extras,
            root_issue=root_issue,
            fake_pdf=fake_pdf,
            licenses=licenses,
        )
    w = _Writer(version, galley_bytes, licenses)
    with path.open("w", encoding="utf-8") as out:
        out.write('<?xml version="1.0" encoding="utf-8"?>\n')
        if not root_issue:
            out.write(ROOT)
        n = 0
        for number in range(1, (1 if root_issue else issues) + 1):
            articles = []
            for _ in range(per_issue):
                n += 1
                articles.append(w.article(n, "fake_pdf" if n == fake_pdf else None))
            if root_issue:
                xml = w.issue(number, articles)
                out.write(
                    ROOT[: ROOT.index(">")].replace("<issues", "<issue") + xml[6:]
                )
                return path
            if extras and number == 1:
                articles.append(w.article(900, "unpublished"))
                # these three are published articles too, so take three slots
                for k, extra in enumerate(
                    ("older_version", "html_galley", "supplementary")
                ):
                    articles[k] = w.article(k + 1, extra)
            out.write(w.issue(number, articles))
        out.write("</issues>\n")
    return path


if __name__ == "__main__":
    write(Path(sys.argv[2]), sys.argv[1])
