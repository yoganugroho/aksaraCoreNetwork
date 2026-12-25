"""
The AI decision-letter draft (SPEC-decisions AI section; task D6; criterion
7): one gateway call with audience STAFF whose inputs are the type, the
title, the template and the included reviews' comments to the author by
alias. The fake provider keeps the request, so the test reads exactly what a
provider would get. Uses the decision-page world (two rounds; Grace is
Reviewer 1, Alan Reviewer 2).
"""

import uuid

import pytest
from sqlalchemy import select

from app.ai_gateway import gateway
from app.ai_gateway.prompts import get_prompt
from app.ai_gateway.providers.fake import FakeProvider
from app.core.config import settings
from app.decisions import letter_draft as ld
from app.models import Decision
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition
from app.services.ai_provider_service import AIProviderService

from . import test_decisions_context as _page

# The decision-page fixtures
world, client = _page.world, _page.client

# What the model answers: the template's placeholders kept, plus one it
# doesn't know, which stays as written.
ANSWER = (
    "Dear {{ author_name }},\n\n"
    "Thank you for {{ number }}, “{{ title }}”. The reviewers ask for"
    " controls before {{ due_date }}.\n\n"
    "{{ reviews_block }}\n\n"
    "{{ unknown }}\n"
    "{{ editor_name }}"
)
# Reviewer names and emails, and the confidential comments
LEAKS = (
    "Grace",
    "grace@example.org",
    "Alan",
    "alan@example.org",
    "Barbara",
    "Overclaimed.",
    "Secret thing.",
)


@pytest.fixture
def fake(tmp_path):
    (tmp_path / ld.TEMPLATE_ID).mkdir()
    (tmp_path / ld.TEMPLATE_ID / "default.txt").write_text(ANSWER)
    f = FakeProvider(tmp_path)
    with gateway.fake_provider(f):
        yield f


@pytest.fixture
async def ai(world, db_session, monkeypatch):
    """The instance and the journal allow the assistant, with a journal key."""
    monkeypatch.setattr(settings, "feature_ai_reviewer", True)
    world.journal.ai_enabled = True
    world.journal.allowed_assistants = [ld.ASSISTANT]
    world.journal.allowed_providers = ["fake"]
    db_session.add(
        AIProviderConfig(
            provider="fake",
            journal_id=world.journal.id,
            encrypted_api_key=AIProviderService().encrypt_key("journal-key"),
            preferred_model="journal-model",
            is_active=True,
            is_default=True,
        )
    )
    await db_session.commit()


def _url(world, tail=""):
    return f"/manuscripts/{world.m.id}/decisions{tail}"


async def _draft(client, world, **body):
    r = await client.post(_url(world), json={"type": "MAJOR_REVISION", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def _runs(db):
    found = await db.execute(
        select(AIRun)
        .where(AIRun.assistant == ld.ASSISTANT)
        .order_by(AIRun.created_at)
        .execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _row(db, draft_id) -> Decision:
    d = await db.get(Decision, uuid.UUID(draft_id))
    await db.refresh(d)
    return d


# ── Pure parts ──────────────────────────────────────────────────────────────


def test_the_prompt_holds_the_type_title_template_and_reviews_by_alias():
    prompt = ld.build_prompt(
        "MAJOR_REVISION",
        "Moss on north faces",
        "Dear {{ author_name }},\n{{ reviews_block }}",
        [(2, "Second."), (1, "First."), (3, None)],
    )
    assert "Major revision" in prompt and "Moss on north faces" in prompt
    assert "Dear {{ author_name }},\n{{ reviews_block }}" in prompt
    assert prompt.index("Reviewer 1:\nFirst.") < prompt.index("Reviewer 2:\nSecond.")
    assert "Reviewer 3:\n(No comments to the author.)" in prompt


def test_fill_replaces_the_known_placeholders_once():
    values = {"author_name": "Dr Moss", "reviews_block": "Reviewer 1:\n{{ title }}"}
    filled = ld.fill("Dear {{author_name}},\n{{ reviews_block }}\n{{ other }}", values)
    # A value is never filled again, and an unknown placeholder stays
    assert filled == "Dear Dr Moss,\nReviewer 1:\n{{ title }}\n{{ other }}"


@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        ("Dear Dr Moss,\n\nPlease revise the controls.", Disposition.KEPT),
        ("Dear Dr Moss,  \nPlease revise the controls.\n", Disposition.KEPT),
        (
            "Dear Dr Moss,\n\nPlease revise the controls and the maps.",
            Disposition.EDITED,
        ),
        (
            "Your paper is accepted as it stands. Congratulations!",
            Disposition.DISCARDED,
        ),
    ],
)
def test_disposition_of_the_sent_letter(sent, expected):
    drafted = "Dear Dr Moss,\n\nPlease revise the controls."
    assert ld.disposition_of(drafted, sent) == expected


# ── Drafting (criterion 7) ──────────────────────────────────────────────────


async def test_the_draft_fills_the_letter_and_writes_one_staff_ledger_row(
    world, client, db_session, ai, fake
):
    draft = await _draft(
        client, world, included_review_ids=[str(world.rev1.id), str(world.rev2.id)]
    )
    r = await client.post(_url(world, f"/{draft['id']}/ai-draft"))
    assert r.status_code == 200, r.text
    letter = r.json()["letter_text"]
    assert letter.startswith("Dear Author,")
    assert "ECO-0007" in letter and "Reviewer 1:\nAdd controls." in letter
    assert "{{ unknown }}" in letter and "{{ author_name }}" not in letter

    [run] = await _runs(db_session)
    assert (run.status, run.audience) == (AIRunStatus.SUCCEEDED, Audience.STAFF)
    assert (run.requester_id, run.manuscript_id, run.journal_id) == (
        world.editor.id,
        world.m.id,
        world.journal.id,
    )
    assert run.input_file_id is None
    assert run.input_review_ids == [str(world.rev1.id), str(world.rev2.id)]
    template = get_prompt(ld.TEMPLATE_ID)
    assert (run.prompt_template_id, run.prompt_template_version) == (
        template.id,
        template.version,
    )
    row = await _row(db_session, draft["id"])
    assert (row.ai_run_id, row.ai_letter_text, row.letter_text) == (
        run.id,
        letter,
        letter,
    )

    # What the provider got: the reviews by alias, no names, nothing confidential
    [request] = fake.received
    sent = request.system_prompt + request.prompt
    assert "Reviewer 1:\nAdd controls." in sent
    assert "{{ reviews_block }}" in sent  # the template, unfilled
    for leak in LEAKS:
        assert leak not in sent, leak


async def test_a_new_ai_draft_discards_the_previous_one(
    world, client, db_session, ai, fake
):
    draft = await _draft(client, world)
    url = _url(world, f"/{draft['id']}/ai-draft")
    assert (await client.post(url)).status_code == 200
    assert (await client.post(url)).status_code == 200
    first, second = await _runs(db_session)
    assert first.disposition == Disposition.DISCARDED
    assert second.disposition == Disposition.PENDING
    assert (await _row(db_session, draft["id"])).ai_run_id == second.id


async def test_only_who_may_edit_the_draft(world, client, db_session, ai, fake):
    draft = await _draft(client, world)
    url = _url(world, f"/{draft['id']}/ai-draft")
    world.current = world.manager
    assert (await client.post(url)).status_code == 403
    for who in ("staff_author", "author"):
        world.current = getattr(world, who)
        assert (await client.post(url)).status_code == 404, who
    world.current = world.eic
    assert (
        await client.post(_url(world, f"/{world.earlier.id}/ai-draft"))
    ).status_code == 409  # sent
    assert fake.received == [] and await _runs(db_session) == []


# ── Policy: refused, and AI off (R2 of the gateway) ─────────────────────────


async def test_refused_when_the_journal_doesnt_allow_the_assistant(
    world, client, db_session, ai, fake
):
    world.journal.allowed_assistants = ["SUBMISSION_CHECK"]
    await db_session.commit()
    draft = await _draft(client, world)
    r = await client.post(_url(world, f"/{draft['id']}/ai-draft"))
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "assistant-not-allowed"
    assert fake.received == []
    [run] = await _runs(db_session)
    assert run.status == AIRunStatus.REFUSED
    row = await _row(db_session, draft["id"])
    assert (row.letter_text, row.ai_run_id) == (draft["letter_text"], None)

    r = await client.get(f"/manuscripts/{world.m.id}/decision-context")
    assert r.json()["ai_draft_offered"] is False


async def test_offered_when_allowed(world, client, ai):
    r = await client.get(f"/manuscripts/{world.m.id}/decision-context")
    assert r.json()["ai_draft_offered"] is True


async def test_with_ai_off_it_isnt_offered_and_templates_still_work(
    world, client, ai, fake, monkeypatch
):
    monkeypatch.setattr(settings, "feature_ai_reviewer", False)
    r = await client.get(f"/manuscripts/{world.m.id}/decision-context")
    assert r.json()["ai_draft_offered"] is False
    draft = await _draft(client, world)
    assert "Reviewer 1:\nNearly there." in draft["letter_text"]
    r = await client.post(_url(world, f"/{draft['id']}/ai-draft"))
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "ai-disabled"
    assert fake.received == []


# ── At send: the disposition (criterion 7) ──────────────────────────────────


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (None, Disposition.KEPT),
        ("edit", Disposition.EDITED),
        ("template", Disposition.DISCARDED),
    ],
)
async def test_the_disposition_is_recorded_at_send(
    world, client, db_session, ai, fake, change, expected
):
    draft = await _draft(client, world)
    url = _url(world, f"/{draft['id']}")
    letter = (await client.post(f"{url}/ai-draft")).json()["letter_text"]
    if change == "edit":
        body = {"letter_text": letter.replace("{{ unknown }}", "With best wishes,")}
        assert (await client.put(url, json=body)).status_code == 200
    elif change == "template":
        assert (await client.put(url, json={"letter_text": None})).status_code == 200

    d = await _row(db_session, draft["id"])
    await ld.record_at_send(db_session, d, world.editor)
    await db_session.commit()
    [run] = await _runs(db_session)
    assert (run.disposition, run.disposition_by) == (expected, world.editor.id)


async def test_no_ai_draft_records_nothing_at_send(world, client, db_session):
    draft = await _draft(client, world)
    d = await _row(db_session, draft["id"])
    await ld.record_at_send(db_session, d, world.editor)
    assert await _runs(db_session) == []


# ── Two runs at once ────────────────────────────────────────────────────────


async def test_the_letter_is_linked_to_its_own_run(
    world, client, db_session, ai, fake, monkeypatch
):
    """The same person's second run finishes before the first is looked up."""
    call = ld._call

    def then_another(fields, prompt):
        answer = call(fields, prompt)
        call(fields, prompt)
        return answer

    monkeypatch.setattr(ld, "_call", then_another)
    draft = await _draft(client, world)
    r = await client.post(_url(world, f"/{draft['id']}/ai-draft"))
    assert r.status_code == 200, r.text
    own, _ = await _runs(db_session)
    assert (await _row(db_session, draft["id"])).ai_run_id == own.id
