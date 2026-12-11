"""
SPEC-submissions catalog and validators (task S2). Pure: no database.
Every submit check in the catalog has at least one test that makes it fail.
"""

import dataclasses

import pytest

from app.files.types import DOCX, PDF
from app.models.file import FileComponent
from app.models.journal import BlindMode
from app.submissions.catalog import (
    CREDIT_ROLES,
    DECLARATIONS,
    REQUIRED_COMPONENTS,
    SUBMIT_CHECKS,
    JournalFacts,
)
from app.submissions.validators import (
    ContributorDraft,
    FileDraft,
    SubmissionDraft,
    TextDraft,
    check_abstract,
    check_credit_roles,
    check_declaration,
    check_keywords,
    check_language,
    check_orcid,
    check_ror,
    check_submission,
    check_title,
)

JOURNAL = JournalFacts(
    open_for_submissions=True,
    primary_language="en",
    other_languages=("id",),
    blind_mode=BlindMode.SINGLE_BLIND,
    author_disclosure_required=True,
    author_consent_required=False,
)
DOUBLE = dataclasses.replace(JOURNAL, blind_mode=BlindMode.DOUBLE_BLIND)

COMPLETE = SubmissionDraft(
    texts={"en": TextDraft("A title", "An abstract")},
    contributors=(
        ContributorDraft(
            "Ada Lovelace",
            email="ada@example.org",
            orcid_id="0000-0002-1825-0097",
            ror_ids=("05dxps055",),
            is_corresponding=True,
        ),
        ContributorDraft("Charles Babbage"),
    ),
    files=(FileDraft(FileComponent.MANUSCRIPT, PDF),),
    declarations={"ai_use": {"used": False}, "conflicts": {"none": True}},
    license_agreed=True,
)


def _checks(draft, journal=JOURNAL):
    return [f.check for f in check_submission(draft, journal)]


# ── Catalog ──────────────────────────────────────────────────────────────


def test_catalog_lists():
    assert len(CREDIT_ROLES) == 14
    assert len({r.id for r in CREDIT_ROLES}) == 14
    assert [d.id for d in DECLARATIONS] == ["ai_use", "conflicts", "funding", "ethics"]
    assert REQUIRED_COMPONENTS[BlindMode.DOUBLE_BLIND] == (
        FileComponent.MANUSCRIPT,
        FileComponent.BLINDED_MANUSCRIPT,
        FileComponent.TITLE_PAGE,
    )
    assert "response-to-reviewers" in [c.id for c in SUBMIT_CHECKS]
    assert FileComponent.RESPONSE_TO_REVIEWERS.value == "RESPONSE_TO_REVIEWERS"


def test_declaration_required_when_follows_the_journal():
    rules = {d.id: d.required_when for d in DECLARATIONS}
    assert rules["ai_use"](JOURNAL)
    assert not rules["ai_use"](
        dataclasses.replace(JOURNAL, author_disclosure_required=False)
    )
    assert rules["conflicts"](JOURNAL)
    assert not rules["funding"](JOURNAL) and not rules["ethics"](JOURNAL)


# ── Identifiers ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        "0000-0002-1825-0097",
        "https://orcid.org/0000-0002-1825-0097",
        " 0000-0002-1825-0097 ",
    ],
)
def test_orcid_accepted_and_stored_bare(value):
    assert check_orcid(value) == "0000-0002-1825-0097"


def test_orcid_x_check_digit_is_uppercased():
    assert check_orcid("0000-0002-1694-233x") == "0000-0002-1694-233X"


@pytest.mark.parametrize("value", ["0000-0002-1825-0098", "0000000218250097", "abc"])
def test_orcid_refused(value):
    with pytest.raises(ValueError):
        check_orcid(value)


@pytest.mark.parametrize(
    "value", ["05dxps055", "https://ror.org/05dxps055", "042NB2S44", "03vek6s52"]
)
def test_ror_accepted_and_stored_bare(value):
    assert check_ror(value) == check_ror(value).lower()
    assert len(check_ror(value)) == 9


@pytest.mark.parametrize(
    "value",
    [
        "05dxps056",
        "15dxps055",
        "05dxpu055",
        "05dxps05",
        "https://example.org/05dxps055",
    ],
)
def test_ror_refused(value):
    with pytest.raises(ValueError):
        check_ror(value)


# ── Details ──────────────────────────────────────────────────────────────


def test_language_must_be_the_journals():
    assert check_language("id", JOURNAL) == "id"
    with pytest.raises(ValueError):
        check_language("fr", JOURNAL)


def test_title_and_abstract_lengths():
    assert check_title("  T  ") == "T"
    for bad in ("", "   ", "x" * 501):
        with pytest.raises(ValueError):
            check_title(bad)
    assert check_abstract("x" * 5000)
    with pytest.raises(ValueError):
        check_abstract("x" * 5001)


def test_keywords():
    assert check_keywords([" a ", "b"]) == ["a", "b"]
    assert check_keywords([]) == []
    for bad in (["k"] * 11, ["ok", " "], ["x" * 101]):
        with pytest.raises(ValueError):
            check_keywords(bad)


def test_credit_roles_known_and_deduplicated():
    assert check_credit_roles(["software", "methodology", "software"]) == [
        "software",
        "methodology",
    ]
    with pytest.raises(ValueError):
        check_credit_roles(["coffee"])


# ── Declarations ─────────────────────────────────────────────────────────


def test_declaration_shapes():
    assert check_declaration("ai_use", {"used": False, "description": "x"}) == {
        "used": False
    }
    assert check_declaration("ai_use", {"used": True, "description": " polish "}) == {
        "used": True,
        "description": "polish",
    }
    assert check_declaration("conflicts", {"none": True}) == {"none": True}
    assert check_declaration("funding", [{"funder": " NSF ", "grant": "123"}]) == [
        {"funder": "NSF", "grant": "123"}
    ]
    assert check_declaration("ethics", "Approved by board X") == "Approved by board X"


@pytest.mark.parametrize(
    ("declaration", "value"),
    [
        ("ai_use", {}),
        ("ai_use", {"used": True}),
        ("conflicts", {"none": False, "text": ""}),
        ("funding", [{"grant": "1"}]),
        ("funding", [{"funder": "x"}] * 21),
        ("ethics", ""),
        ("unknown", "x"),
    ],
)
def test_declaration_refused(declaration, value):
    with pytest.raises(ValueError):
        check_declaration(declaration, value)


# ── check_submission: one test per check ─────────────────────────────────


def test_a_complete_draft_passes():
    assert check_submission(COMPLETE, JOURNAL) == []


def test_journal_closed():
    closed = dataclasses.replace(JOURNAL, open_for_submissions=False)
    assert _checks(COMPLETE, closed) == ["journal-open"]


def test_double_blind_needs_blinded_manuscript_and_title_page():
    failures = check_submission(COMPLETE, DOUBLE)
    assert [f.field for f in failures] == [
        "files.BLINDED_MANUSCRIPT",
        "files.TITLE_PAGE",
    ]


def test_double_blind_complete():
    draft = dataclasses.replace(
        COMPLETE,
        files=(
            FileDraft(FileComponent.MANUSCRIPT, DOCX),
            FileDraft(FileComponent.BLINDED_MANUSCRIPT, PDF),
            FileDraft(FileComponent.TITLE_PAGE, DOCX),
        ),
    )
    assert check_submission(draft, DOUBLE) == []


def test_docx_manuscript_needs_a_pdf_for_review():
    docx_only = dataclasses.replace(
        COMPLETE, files=(FileDraft(FileComponent.MANUSCRIPT, DOCX),)
    )
    assert _checks(docx_only) == ["files"]
    with_pdf = dataclasses.replace(
        COMPLETE,
        files=(
            FileDraft(FileComponent.MANUSCRIPT, DOCX),
            FileDraft(FileComponent.MANUSCRIPT, PDF),
        ),
    )
    assert _checks(with_pdf) == []


def test_blinded_manuscript_must_be_a_pdf():
    draft = dataclasses.replace(
        COMPLETE,
        files=(
            FileDraft(FileComponent.MANUSCRIPT, PDF),
            FileDraft(FileComponent.BLINDED_MANUSCRIPT, DOCX),
            FileDraft(FileComponent.TITLE_PAGE, PDF),
        ),
    )
    assert [f.field for f in check_submission(draft, DOUBLE)] == [
        "files.BLINDED_MANUSCRIPT"
    ]


def test_primary_language_texts():
    other_language_only = dataclasses.replace(
        COMPLETE, texts={"id": TextDraft("Judul", "Abstrak")}
    )
    failures = check_submission(other_language_only, JOURNAL)
    assert [f.field for f in failures] == ["texts.en.title", "texts.en.abstract"]


def test_no_contributors():
    assert _checks(dataclasses.replace(COMPLETE, contributors=())) == [
        "contributors",
        "corresponding-author",
    ]


def test_bad_orcid_and_ror_on_a_contributor():
    bad = dataclasses.replace(
        COMPLETE,
        contributors=(
            ContributorDraft(
                "A",
                email="a@example.org",
                orcid_id="0000-0002-1825-0098",
                ror_ids=("05dxps056",),
                is_corresponding=True,
            ),
        ),
    )
    assert [f.field for f in check_submission(bad, JOURNAL)] == [
        "contributors.0.orcid_id",
        "contributors.0.affiliations",
    ]


@pytest.mark.parametrize(
    "contributors",
    [
        (ContributorDraft("A", email="a@example.org"),),
        (
            ContributorDraft("A", email="a@example.org", is_corresponding=True),
            ContributorDraft("B", email="b@example.org", is_corresponding=True),
        ),
        (ContributorDraft("A", is_corresponding=True),),
    ],
    ids=["none", "two", "no-email"],
)
def test_corresponding_author(contributors):
    assert _checks(dataclasses.replace(COMPLETE, contributors=contributors)) == [
        "corresponding-author"
    ]


def test_required_declarations():
    assert [
        f.field
        for f in check_submission(
            dataclasses.replace(COMPLETE, declarations={}), JOURNAL
        )
    ] == [
        "declarations.ai_use",
        "declarations.conflicts",
    ]
    no_disclosure = dataclasses.replace(JOURNAL, author_disclosure_required=False)
    only_conflicts = dataclasses.replace(
        COMPLETE, declarations={"conflicts": {"none": True}}
    )
    assert check_submission(only_conflicts, no_disclosure) == []


def test_malformed_optional_declaration_fails():
    draft = dataclasses.replace(
        COMPLETE, declarations={**COMPLETE.declarations, "funding": [{"grant": "1"}]}
    )
    assert [f.field for f in check_submission(draft, JOURNAL)] == [
        "declarations.funding"
    ]


def test_license_agreement():
    assert _checks(dataclasses.replace(COMPLETE, license_agreed=False)) == ["license"]


def test_consent_only_when_required():
    requires = dataclasses.replace(JOURNAL, author_consent_required=True)
    assert _checks(COMPLETE, requires) == ["consent"]
    assert _checks(dataclasses.replace(COMPLETE, consent_given=True), requires) == []


def test_response_to_reviewers_only_for_revisions():
    revision = dataclasses.replace(COMPLETE, version_number=2, revision_requested=True)
    assert _checks(revision) == ["response-to-reviewers"]
    # A desk return also opens version 2, with no reviewers to answer.
    assert _checks(dataclasses.replace(COMPLETE, version_number=2)) == []
    assert (
        _checks(dataclasses.replace(revision, response_to_reviewers="Thanks; fixed."))
        == []
    )
    with_file = dataclasses.replace(
        revision,
        files=(*COMPLETE.files, FileDraft(FileComponent.RESPONSE_TO_REVIEWERS, PDF)),
    )
    assert _checks(with_file) == []


def test_every_failure_is_reported_at_once_in_catalog_order():
    # Empty, except for one machine translation nobody approved (PB8)
    empty = SubmissionDraft(
        version_number=2,
        revision_requested=True,
        texts={"id": TextDraft(None, None, unapproved_translation=True)},
    )
    closed = dataclasses.replace(
        JOURNAL, open_for_submissions=False, author_consent_required=True
    )
    order = [c.id for c in SUBMIT_CHECKS]
    got = list(dict.fromkeys(_checks(empty, closed)))
    assert got == order
