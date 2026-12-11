"""
journal-setup catalog and validators (SPEC-journal-setup R1, R2, R4, R5;
task J2). No database: the catalog endpoint test overrides the signed-in user.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.dependencies import get_current_user
from app.journal_setup import catalog
from app.journal_setup.validators import (
    check_assistants,
    check_issn,
    check_language,
    check_license,
    check_providers,
    check_short_name,
)
from app.main import create_app
from app.models.user import User

# ── Catalog ───────────────────────────────────────────────────────────────


def test_catalog_lists():
    assert [lang.tag for lang in catalog.LANGUAGES] == [
        "en", "id", "ms", "es", "pt", "fr", "ar", "zh"
    ]  # fmt: skip
    assert {lic.id: lic.url for lic in catalog.LICENSES} == {
        "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
        "CC-BY-SA-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
        "CC-BY-NC-4.0": "https://creativecommons.org/licenses/by-nc/4.0/",
        "CC-BY-NC-SA-4.0": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
        "CC-BY-NC-ND-4.0": "https://creativecommons.org/licenses/by-nc-nd/4.0/",
    }
    assert [a.id for a in catalog.ASSISTANTS] == [
        "METADATA_EXTRACTION",
        "SUBMISSION_CHECK",
        "REVIEW_ASSISTANT",
        "DECISION_LETTER_DRAFT",
        "ABSTRACT_TRANSLATION",
        "REFERENCE_STRUCTURING",
    ]
    assert catalog.REQUIRED_TO_OPEN == (
        "name",
        "short_name",
        "publisher",
        "contact_email",
        "primary_language",
        "default_license",
    )


def test_catalog_entries_are_frozen():
    with pytest.raises(AttributeError):
        catalog.LICENSES[0].url = "https://example.org"  # type: ignore[misc]


# ── ISSN ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2049-3630", "2049-3630"),
        ("1050-124X", "1050-124X"),
        ("1050-124x", "1050-124X"),  # lowercase x is accepted and stored upper
        (" 2049-3630 ", "2049-3630"),
    ],
)
def test_valid_issns(value, expected):
    assert check_issn(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "2049-3631",  # wrong check digit
        "1050-1240",  # X expected
        "20493630",  # missing hyphen
        "2049–3630",  # en dash
        "2049-363",
        "X049-3630",
        "2049-3630\n2049",
        "٢٠٤٩-٣٦٣٠",  # Arabic-Indic digits
        "",
    ],
)
def test_invalid_issns(value):
    with pytest.raises(ValueError):
        check_issn(value)


# ── Short name ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", ["ab", "j-eco", "journal-2026", "a" * 20, "x1"])
def test_valid_short_names(value):
    assert check_short_name(value) == value


@pytest.mark.parametrize(
    "value", ["a", "a" * 21, "Eco", "eco_j", "eco j", "écologie", "eco.j", "", "ab\n"]
)
def test_invalid_short_names(value):
    with pytest.raises(ValueError):
        check_short_name(value)


# ── Lists ─────────────────────────────────────────────────────────────────


def test_language_license_and_assistant_membership():
    assert check_language("id") == "id"
    assert check_license("CC-BY-4.0") == "CC-BY-4.0"
    assert check_assistants(["REVIEW_ASSISTANT", "SUBMISSION_CHECK"]) == [
        "REVIEW_ASSISTANT",
        "SUBMISSION_CHECK",
    ]
    for check, bad in (
        (check_language, "de"),
        (check_language, "EN"),
        (check_license, "CC0-1.0"),
        (check_license, "cc-by-4.0"),
    ):
        with pytest.raises(ValueError):
            check(bad)
    with pytest.raises(ValueError, match="TRANSLATION"):
        check_assistants(["REVIEW_ASSISTANT", "TRANSLATION"])


def test_check_assistants_drops_duplicates_keeping_order():
    assert check_assistants(["SUBMISSION_CHECK", "SUBMISSION_CHECK"]) == [
        "SUBMISSION_CHECK"
    ]


# ── GET /journal-setup/catalog ────────────────────────────────────────────


@pytest.fixture
async def client():
    app = create_app()
    user = User(email="any@example.org", hashed_password="x", full_name="Any")
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def test_catalog_endpoint_returns_the_lists(client):
    r = await client.get("/journal-setup/catalog")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "languages",
        "licenses",
        "assistants",
        "providers",
        "required_to_open",
    }
    assert "openai" in body["providers"] and "ollama" in body["providers"]
    assert body["languages"][0] == {"tag": "en", "name": "English"}
    assert body["licenses"][0] == {
        "id": "CC-BY-4.0",
        "name": "CC BY 4.0",
        "url": "https://creativecommons.org/licenses/by/4.0/",
    }
    assert [a["id"] for a in body["assistants"]] == [a.id for a in catalog.ASSISTANTS]
    assert body["required_to_open"] == list(catalog.REQUIRED_TO_OPEN)


async def test_catalog_endpoint_needs_sign_in():
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        r = await ac.get("/journal-setup/catalog")
    assert r.status_code == 401


def test_providers_are_the_instance_list():
    assert check_providers(["openai", "ollama", "openai"]) == ["openai", "ollama"]
    with pytest.raises(ValueError, match="acme"):
        check_providers(["acme"])
