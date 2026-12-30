"""
journal-setup accessors and the public journal endpoint (SPEC-journal-setup
R4, R6; task J4). Runs against the create_all test database.
"""

import dataclasses
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.journal_setup.service import get_ai_policy, get_journal_settings
from app.main import create_app
from app.models.journal import BlindMode, Journal
from app.models.journal_apc_settings import JournalApcSettings
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.publisher import HomePage, PublisherProfile
from app.models.user import User
from app.schemas.journal_settings import PublicJournal


@pytest.fixture
async def journal(db_session):
    manager = User(
        email="manager@private.example.org", hashed_password="x", full_name="M"
    )
    j = Journal(
        name="Journal of Ecology",
        short_name="eco",
        description="Field ecology.",
        scope="Ecology",
        review_guidelines="Internal: be strict with methods.",
        publisher="Eco Press",
        issn_print="2049-3630",
        contact_email="office@eco.example.org",
        author_guidelines="Use the template.",
        primary_language="en",
        other_languages=["id"],
        default_license="CC-BY-4.0",
        blind_mode=BlindMode.SINGLE_BLIND,
        review_days=30,
        allow_suggested_reviewers=True,
        open_for_submissions=True,
    )
    db_session.add_all([manager, j])
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=manager.id, journal_id=j.id, role=RoleEnum.JOURNAL_MANAGER
        )
    )
    await db_session.commit()
    return j


@pytest.fixture
async def client(db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db  # no signed-in user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def _set(db_session, journal, **values):
    for k, v in values.items():
        setattr(journal, k, v)
    await db_session.commit()


# ── Accessors ─────────────────────────────────────────────────────────────


async def test_get_journal_settings(db_session, journal):
    s = await get_journal_settings(db_session, journal.id)
    assert (s.journal_id, s.short_name, s.blind_mode, s.review_days) == (
        journal.id,
        "eco",
        BlindMode.SINGLE_BLIND,
        30,
    )
    assert s.other_languages == ("id",)
    assert s.ai_policy == await get_ai_policy(db_session, journal.id)


async def test_get_ai_policy(db_session, journal):
    await _set(
        db_session,
        journal,
        ai_enabled=True,
        allowed_assistants=["REVIEW_ASSISTANT"],
        allowed_providers=["openai"],
    )
    p = await get_ai_policy(db_session, journal.id)
    assert p.ai_enabled and not p.local_only
    assert p.allowed_assistants == ("REVIEW_ASSISTANT",)
    assert p.allowed_providers == ("openai",)
    assert p.author_disclosure_required and not p.author_consent_required


async def test_accessors_return_frozen_objects(db_session, journal):
    s = await get_journal_settings(db_session, journal.id)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.review_days = 7  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.ai_policy.ai_enabled = True  # type: ignore[misc]
    with pytest.raises(AttributeError):
        s.ai_policy.allowed_assistants.append("X")  # type: ignore[attr-defined]


async def test_accessors_for_an_unknown_journal(db_session):
    assert await get_journal_settings(db_session, uuid.uuid4()) is None
    assert await get_ai_policy(db_session, uuid.uuid4()) is None


# ── GET /public/journals/{short_name} ─────────────────────────────────────

PUBLIC_FIELDS = {
    "has_issues",
    "name",
    "short_name",
    "description",
    "scope",
    "publisher",
    "issn_print",
    "issn_online",
    "contact_email",
    "author_guidelines",
    "primary_language",
    "other_languages",
    "license",
    "blind_mode",
    "review_days",
    "ai_policy",
    "open_for_submissions",
    "site",  # branding presets and image paths (R8)
    "board",  # editorial board entries typed by the manager (R9)
    "indexers",  # "Indexed in" badges typed by the manager
    "custom_domain",  # the journal's own host, already public by nature (R10)
    "published_by",  # the install's publisher, public on its portal
    "apc",  # APC prices and how to pay, typed by the manager; None when unset
}
AI_SUMMARY_FIELDS = {
    "ai_enabled",
    "assistants",
    "local_only",
    "providers",
    "author_disclosure_required",
    "author_consent_required",
    "summary",
}


def test_public_schema_field_list():
    """Criterion 5: no ids, members, keys, internal toggles or guidelines."""
    assert set(PublicJournal.model_fields) == PUBLIC_FIELDS
    ai = PublicJournal.model_fields["ai_policy"].annotation
    assert set(ai.model_fields) == AI_SUMMARY_FIELDS


async def test_public_page_without_sign_in(client, journal):
    r = await client.get("/public/journals/eco")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == PUBLIC_FIELDS
    assert body["license"] == {
        "id": "CC-BY-4.0",
        "name": "CC BY 4.0",
        "url": "https://creativecommons.org/licenses/by/4.0/",
    }
    assert (body["blind_mode"], body["review_days"]) == ("SINGLE_BLIND", 30)
    assert body["open_for_submissions"] is True
    assert body["has_issues"] is False
    assert body["other_languages"] == ["id"]
    # A journal that never set branding looks as before.
    assert body["site"] == {
        "template": "CLASSIC",
        "font": "NEWSREADER_INTER",
        "accent": None,
        "logo": None,
        "cover": None,
    }
    assert body["board"] == []


async def test_published_by_never_credits_another_publisher(
    client, journal, db_session
):
    async def published_by():
        return (await client.get("/public/journals/eco")).json()["published_by"]

    assert await published_by() is None  # no publisher profile yet
    db_session.add(PublisherProfile(id=1, name="Eco Press", home_page=HomePage.PORTAL))
    await db_session.commit()
    shown = {"name": "Eco Press", "home_page": "PORTAL", "logo": None}
    assert await published_by() == shown
    await _set(db_session, journal, publisher=" eco press ")
    assert await published_by() == shown
    await _set(db_session, journal, publisher=None)
    assert await published_by() == shown
    await _set(db_session, journal, publisher="Other Press")
    assert await published_by() is None


async def test_public_page_leaks_nothing_private(client, journal):
    text = (await client.get("/public/journals/eco")).text
    for private in (
        str(journal.id),
        "manager@private.example.org",
        "Internal: be strict",
        "allow_suggested_reviewers",
        "require_coauthor_confirmation",
    ):
        assert private not in text
    assert "office@eco.example.org" in text


async def test_ai_off_shows_no_assistants_or_providers(client, journal, db_session):
    # Lists left over from when AI was on aren't shown while it is off.
    await _set(
        db_session,
        journal,
        allowed_assistants=["REVIEW_ASSISTANT"],
        allowed_providers=["openai"],
    )
    ai = (await client.get("/public/journals/eco")).json()["ai_policy"]
    assert ai == {
        "ai_enabled": False,
        "assistants": [],
        "local_only": False,
        "providers": [],
        "author_disclosure_required": True,
        "author_consent_required": False,
        "summary": [
            "This journal does not use AI on submitted manuscripts.",
            "Authors must declare their own use of AI when they submit.",
        ],
    }


async def test_ai_on_with_providers(client, journal, db_session):
    await _set(
        db_session,
        journal,
        ai_enabled=True,
        allowed_assistants=["SUBMISSION_CHECK", "REVIEW_ASSISTANT"],
        allowed_providers=["openai", "anthropic"],
        author_consent_required=True,
        author_disclosure_required=False,
    )
    ai = (await client.get("/public/journals/eco")).json()["ai_policy"]
    assert ai["assistants"] == [
        {"id": "SUBMISSION_CHECK", "name": "Submission check"},
        {"id": "REVIEW_ASSISTANT", "name": "Review assistant"},
    ]
    assert ai["providers"] == ["openai", "anthropic"]
    assert ai["summary"] == [
        "AI is used for: Submission check, Review assistant.",
        "Manuscripts may be sent to these AI providers: openai, anthropic.",
        "AI is used on a manuscript only if its author agrees at submission.",
    ]


async def test_ai_on_local_only_lists_no_providers(client, journal, db_session):
    await _set(
        db_session,
        journal,
        ai_enabled=True,
        allowed_assistants=["REVIEW_ASSISTANT"],
        allowed_providers=["openai"],
        ai_local_only=True,
    )
    ai = (await client.get("/public/journals/eco")).json()["ai_policy"]
    assert ai["local_only"] is True and ai["providers"] == []
    assert (
        "AI runs only on this site's own servers; manuscripts are not sent to "
        "outside AI providers." in ai["summary"]
    )


async def test_a_journal_without_a_license_shows_none(client, journal, db_session):
    await _set(db_session, journal, default_license=None, open_for_submissions=False)
    body = (await client.get("/public/journals/eco")).json()
    assert body["license"] is None and body["open_for_submissions"] is False


async def test_unknown_short_name_is_404(client, journal):
    assert (await client.get("/public/journals/nope")).status_code == 404
    assert (await client.get("/public/journals/ECO")).status_code == 404


async def test_list_shows_only_open_journals(client, journal, db_session):
    db_session.add(Journal(name="Closed Quarterly", short_name="closed"))
    await db_session.commit()
    assert (await client.get("/public/journals")).json() == [
        {
            "name": "Journal of Ecology",
            "short_name": "eco",
            "description": "Field ecology.",
            "publisher": "Eco Press",
        }
    ]


async def test_apc_is_shown_only_when_the_manager_set_it(client, journal, db_session):
    assert (await client.get("/public/journals/eco")).json()["apc"] is None
    row = JournalApcSettings(
        journal_id=journal.id, intl_currency="USD", bank_accounts=[]
    )
    db_session.add(row)
    await db_session.commit()
    # A row holding only the default currency shows nothing
    assert (await client.get("/public/journals/eco")).json()["apc"] is None
    row.intl_amount = 150
    row.bank_accounts = [
        {
            "label": None,
            "bank_name": "BNI",
            "account_holder": "Eco Press",
            "account_number": "0123",
            "currency": "USD",
            "swift_bic": "BNINIDJA",
        }
    ]
    await db_session.commit()
    apc = (await client.get("/public/journals/eco")).json()["apc"]
    assert (apc["intl_amount"], apc["intl_currency"]) == (150, "USD")
    assert apc["bank_accounts"][0]["swift_bic"] == "BNINIDJA"
