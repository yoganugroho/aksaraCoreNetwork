"""
Journal settings API (SPEC-journal-setup R1–R7; task J3): who may read and
change settings, field and cross-field rules, the short-name lock, the events
each save writes, and the old PUT /journals/{id} going through the same
service. Runs against the create_all test database.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.journal_setup.service import has_public_content
from app.main import create_app
from app.models import ActorType, DomainEvent
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.user import User

R = RoleEnum

READY = {
    "publisher": "Ecology Press",
    "contact_email": "office@eco.example.org",
    "primary_language": "en",
    "default_license": "CC-BY-4.0",
}


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name):
        return User(
            email=f"{name}@example.org", hashed_password="x", full_name=name.title()
        )

    w.manager, w.editor, w.associate, w.reviewer = (
        user("manager"),
        user("editor"),
        user("associate"),
        user("reviewer"),
    )
    w.other_manager, w.admin, w.stranger = (
        user("othermanager"),
        user("admin"),
        user("stranger"),
    )
    w.journal = Journal(name="Journal of Ecology", short_name="eco")
    w.other = Journal(name="Other Journal", short_name="other")
    db_session.add_all(
        [
            w.manager,
            w.editor,
            w.associate,
            w.reviewer,
            w.other_manager,
            w.admin,
            w.stranger,
            w.journal,
            w.other,
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            JournalMembership(
                user_id=w.manager.id, journal_id=w.journal.id, role=R.JOURNAL_MANAGER
            ),
            JournalMembership(
                user_id=w.editor.id, journal_id=w.journal.id, role=R.EDITOR_IN_CHIEF
            ),
            JournalMembership(
                user_id=w.associate.id,
                journal_id=w.journal.id,
                role=R.ASSOCIATE_EDITOR,
            ),
            JournalMembership(
                user_id=w.reviewer.id, journal_id=w.journal.id, role=R.REVIEWER
            ),
            JournalMembership(
                user_id=w.other_manager.id,
                journal_id=w.other.id,
                role=R.JOURNAL_MANAGER,
            ),
            JournalMembership(user_id=w.admin.id, journal_id=None, role=R.SUPER_ADMIN),
        ]
    )
    await db_session.commit()
    w.current = w.manager
    return w


@pytest.fixture
async def client(world, db_session):
    app = create_app()

    async def _db():
        yield db_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: world.current
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def _url(journal):
    return f"/journals/{journal.id}/settings"


async def _events(db_session):
    rows = await db_session.execute(
        select(DomainEvent)
        .where(DomainEvent.type.like("journal_setup.%"))
        .order_by(DomainEvent.seq)
        .execution_options(populate_existing=True)
    )
    return rows.scalars().all()


def _errors(r):
    return {e["field"] for e in r.json()["detail"]["errors"]}


# ── Who may read and change (criterion 1) ─────────────────────────────────


@pytest.mark.parametrize("who", ["manager", "editor", "associate", "admin"])
async def test_staff_and_admin_can_read(world, client, who):
    world.current = getattr(world, who)
    r = await client.get(_url(world.journal))
    assert r.status_code == 200
    body = r.json()
    assert body["short_name"] == "eco"
    assert body["blind_mode"] == "DOUBLE_BLIND"
    assert body["reviewers_per_paper"] == 2 and body["review_days"] == 21
    assert body["open_for_submissions"] is False


@pytest.mark.parametrize("who", ["other_manager", "reviewer", "stranger"])
async def test_others_cannot_read(world, client, who):
    world.current = getattr(world, who)
    assert (await client.get(_url(world.journal))).status_code == 403


async def test_unknown_journal_is_404(world, client):
    r = await client.get(f"/journals/{uuid.uuid4()}/settings")
    assert r.status_code == 404


@pytest.mark.parametrize("who", ["manager", "admin"])
async def test_manager_and_admin_can_change(world, client, who):
    world.current = getattr(world, who)
    r = await client.patch(_url(world.journal), json={"review_days": 30})
    assert r.status_code == 200
    assert r.json()["review_days"] == 30


@pytest.mark.parametrize("who", ["editor", "associate", "other_manager", "reviewer"])
async def test_others_cannot_change(world, client, who, db_session):
    world.current = getattr(world, who)
    r = await client.patch(_url(world.journal), json={"review_days": 30})
    assert r.status_code == 403
    await db_session.refresh(world.journal)
    assert world.journal.review_days == 21


async def test_only_the_fields_sent_change(world, client, db_session):
    await client.patch(
        _url(world.journal), json={"publisher": "Eco Press", "scope": "Ecology"}
    )
    r = await client.patch(_url(world.journal), json={"review_days": 45})
    body = r.json()
    assert (body["publisher"], body["scope"], body["review_days"]) == (
        "Eco Press",
        "Ecology",
        45,
    )
    assert body["name"] == "Journal of Ecology"


async def test_a_manager_fills_every_section_and_opens(world, client):
    r = await client.patch(
        _url(world.journal),
        json={
            "description": "Field ecology.",
            "issn_print": "2049-3630",
            "issn_online": "1050-124x",
            "author_guidelines": "Use the template.",
            **READY,
            "other_languages": ["id", "id", "fr"],
            "blind_mode": "SINGLE_BLIND",
            "reviewers_per_paper": 3,
            "allow_suggested_reviewers": True,
            "ai_enabled": True,
            "allowed_assistants": ["REVIEW_ASSISTANT"],
            "ai_local_only": True,
            "open_for_submissions": True,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["issn_online"] == "1050-124X"
    assert body["other_languages"] == ["id", "fr"]
    assert body["open_for_submissions"] is True and body["ai_enabled"] is True


async def test_unknown_fields_are_refused(world, client):
    r = await client.patch(_url(world.journal), json={"logo": "x.png"})
    assert r.status_code == 422


# ── Field rules (criterion 2) ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "field, value",
    [
        ("issn_print", "2049-3631"),
        ("issn_online", "20493630"),
        ("primary_language", "de"),
        ("other_languages", ["en", "xx"]),
        ("default_license", "CC0-1.0"),
        ("short_name", "Bad Name"),
        ("contact_email", "not-an-email"),
        ("blind_mode", "TRIPLE_BLIND"),
        ("reviewers_per_paper", 6),
        ("review_days", 6),
        ("allowed_assistants", ["TRANSLATION"]),
        ("allowed_providers", ["acme"]),
        ("ai_enabled", None),
        ("name", "   "),
        ("publisher", "x" * 256),
    ],
)
async def test_a_bad_value_is_a_problem_naming_the_field(world, client, field, value):
    r = await client.patch(_url(world.journal), json={field: value})
    assert r.status_code == 422, r.text
    problem = r.json()["detail"]
    assert problem["status"] == 422
    assert _errors(r) == {field}


async def test_several_bad_fields_are_listed_together(world, client):
    r = await client.patch(
        _url(world.journal),
        json={"issn_print": "1", "primary_language": "de", "review_days": 1},
    )
    assert _errors(r) == {"issn_print", "primary_language", "review_days"}


async def test_a_taken_short_name_names_the_field(world, client, db_session):
    r = await client.patch(_url(world.journal), json={"short_name": "other"})
    assert r.status_code == 422
    assert _errors(r) == {"short_name"}
    assert await _events(db_session) == []


async def test_nullable_fields_can_be_cleared(world, client):
    await client.patch(_url(world.journal), json={"issn_print": "2049-3630"})
    r = await client.patch(_url(world.journal), json={"issn_print": None})
    assert r.status_code == 200 and r.json()["issn_print"] is None


# ── Cross-field rules (criteria 3, 4) ─────────────────────────────────────


async def test_opening_without_required_fields_lists_them(world, client):
    r = await client.patch(_url(world.journal), json={"open_for_submissions": True})
    assert r.status_code == 422
    assert _errors(r) == {
        "publisher",
        "contact_email",
        "primary_language",
        "default_license",
    }


async def test_opening_without_a_license_lists_default_license(world, client):
    ready = {k: v for k, v in READY.items() if k != "default_license"}
    r = await client.patch(
        _url(world.journal), json={**ready, "open_for_submissions": True}
    )
    assert _errors(r) == {"default_license"}


async def test_an_open_journal_cannot_lose_a_required_field(world, client):
    await client.patch(
        _url(world.journal), json={**READY, "open_for_submissions": True}
    )
    r = await client.patch(_url(world.journal), json={"publisher": None})
    assert r.status_code == 422 and _errors(r) == {"publisher"}


@pytest.mark.parametrize(
    "policy, missing",
    [
        ({}, {"allowed_assistants", "allowed_providers"}),
        ({"allowed_assistants": ["REVIEW_ASSISTANT"]}, {"allowed_providers"}),
        ({"allowed_providers": ["openai"]}, {"allowed_assistants"}),
        ({"ai_local_only": True}, {"allowed_assistants"}),
    ],
)
async def test_ai_cannot_be_enabled_without_assistant_and_provider(
    world, client, policy, missing
):
    r = await client.patch(_url(world.journal), json={"ai_enabled": True, **policy})
    assert r.status_code == 422
    assert _errors(r) == missing


@pytest.mark.parametrize(
    "policy",
    [
        {"allowed_assistants": ["REVIEW_ASSISTANT"], "allowed_providers": ["openai"]},
        {"allowed_assistants": ["SUBMISSION_CHECK"], "ai_local_only": True},
    ],
)
async def test_ai_can_be_enabled_with_assistant_and_provider_or_local(
    world, client, policy
):
    r = await client.patch(_url(world.journal), json={"ai_enabled": True, **policy})
    assert r.status_code == 200


async def test_enabled_ai_cannot_lose_its_last_assistant(world, client):
    await client.patch(
        _url(world.journal),
        json={
            "ai_enabled": True,
            "allowed_assistants": ["REVIEW_ASSISTANT"],
            "ai_local_only": True,
        },
    )
    r = await client.patch(_url(world.journal), json={"allowed_assistants": []})
    assert r.status_code == 422 and _errors(r) == {"allowed_assistants"}


# ── Short-name lock ───────────────────────────────────────────────────────


async def _add_manuscript(db_session, world):
    db_session.add(
        Manuscript(
            owner_id=world.manager.id,
            journal_id=world.journal.id,
            editorial_state="SUBMITTED",
            file_path="k",
            original_filename="p.pdf",
        )
    )
    await db_session.commit()


async def test_has_public_content(world, db_session):
    assert not await has_public_content(db_session, world.journal.id)
    await _add_manuscript(db_session, world)
    assert await has_public_content(db_session, world.journal.id)
    assert not await has_public_content(db_session, world.other.id)


async def test_short_name_is_locked_once_a_manuscript_exists(world, client, db_session):
    assert (
        await client.patch(_url(world.journal), json={"short_name": "eco-2"})
    ).status_code == 200
    await _add_manuscript(db_session, world)
    r = await client.patch(_url(world.journal), json={"short_name": "eco-3"})
    assert r.status_code == 409
    assert _errors(r) == {"short_name"}
    # Sending the same short name again is not a change.
    r = await client.patch(
        _url(world.journal), json={"short_name": "eco-2", "review_days": 30}
    )
    assert r.status_code == 200


# ── Events (criterion 6) ──────────────────────────────────────────────────


async def test_a_save_writes_one_event_with_fields_and_values(
    world, client, db_session
):
    await client.patch(
        _url(world.journal),
        json={
            "description": "New text",
            "review_days": 30,
            "blind_mode": "SINGLE_BLIND",
            "other_languages": ["id"],
        },
    )
    (ev,) = await _events(db_session)
    assert ev.type == "journal_setup.settings.changed"
    assert ev.journal_id == world.journal.id
    assert (ev.actor_type, ev.actor_id) == (ActorType.USER, world.manager.id)
    assert ev.payload == {
        "fields": ["blind_mode", "description", "other_languages", "review_days"],
        "changes": {
            "blind_mode": {"old": "DOUBLE_BLIND", "new": "SINGLE_BLIND"},
            "other_languages": {"old": [], "new": ["id"]},
            "review_days": {"old": 21, "new": 30},
        },
    }


async def test_an_ai_policy_change_is_its_own_event_type(world, client, db_session):
    await client.patch(
        _url(world.journal),
        json={"author_consent_required": True, "allowed_providers": ["openai"]},
    )
    (ev,) = await _events(db_session)
    assert ev.type == "journal_setup.ai_policy.changed"
    assert ev.payload == {
        "fields": ["allowed_providers", "author_consent_required"],
        "changes": {
            "allowed_providers": {"old": [], "new": ["openai"]},
            "author_consent_required": {"old": False, "new": True},
        },
    }


async def test_a_save_changing_both_kinds_writes_both_events(world, client, db_session):
    await client.patch(
        _url(world.journal), json={"review_days": 30, "ai_local_only": True}
    )
    assert [(e.type, e.payload["fields"]) for e in await _events(db_session)] == [
        ("journal_setup.settings.changed", ["review_days"]),
        ("journal_setup.ai_policy.changed", ["ai_local_only"]),
    ]


async def test_a_save_that_changes_nothing_writes_nothing(world, client, db_session):
    r = await client.patch(
        _url(world.journal),
        json={
            "name": "Journal of Ecology",
            "review_days": 21,
            "blind_mode": "DOUBLE_BLIND",
        },
    )
    assert r.status_code == 200
    assert (await client.patch(_url(world.journal), json={})).status_code == 200
    assert await _events(db_session) == []


async def test_a_refused_save_writes_nothing(world, client, db_session):
    r = await client.patch(
        _url(world.journal), json={"review_days": 30, "primary_language": "de"}
    )
    assert r.status_code == 422
    await db_session.refresh(world.journal)
    assert world.journal.review_days == 21
    assert await _events(db_session) == []


async def test_free_text_changes_are_named_without_values(world, client, db_session):
    await client.patch(
        _url(world.journal),
        json={"name": "Ecology Letters", "contact_email": "a@b.example.org"},
    )
    (ev,) = await _events(db_session)
    assert ev.payload == {"fields": ["contact_email", "name"], "changes": {}}


# ── The old PUT /journals/{id} ────────────────────────────────────────────


async def test_old_put_saves_through_the_service(world, client, db_session):
    r = await client.put(f"/journals/{world.journal.id}", json={"name": "Renamed"})
    assert r.status_code == 200
    assert r.json() == {
        "id": str(world.journal.id),
        "name": "Renamed",
        "scope": None,
        "review_guidelines": None,
    }
    (ev,) = await _events(db_session)
    assert ev.type == "journal_setup.settings.changed"
    assert ev.payload == {"fields": ["name"], "changes": {}}


async def test_old_put_ignores_nulls_as_before(world, client, db_session):
    await client.patch(_url(world.journal), json={"scope": "Ecology"})
    r = await client.put(
        f"/journals/{world.journal.id}", json={"name": "Renamed", "scope": None}
    )
    assert r.json()["scope"] == "Ecology"


async def test_old_put_by_an_editor_is_still_403(world, client):
    world.current = world.editor
    r = await client.put(f"/journals/{world.journal.id}", json={"name": "x"})
    assert r.status_code == 403
