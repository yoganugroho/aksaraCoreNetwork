"""
The revision loop end to end (SPEC-decisions R5; task D5; criterion 5),
over HTTP. It continues the anonymity suite's double-blind flow, which ends
with the editor sending a minor revision: the decision opened version 2;
resubmitting without a response to reviewers is refused; with one, the
manuscript is back in desk review with the same editor; a second round keeps
the earlier reviewer's alias, and a new reviewer gets the next number.
"""

from sqlalchemy import select

from app.models.manuscript_version import ManuscriptVersion
from app.models.user import User

from .anonymity import test_double_blind as _flow

# The anonymity suite's world and flow, with the fakes they need
store, queue, sent, tokens = _flow.store, _flow.queue, _flow.sent, _flow.tokens
assistant = _flow.assistant
world, client, flow = _flow.world, _flow.client, _flow.flow
REVIEWER_EMAIL, _as, _pdf, _run_jobs = (
    _flow.REVIEWER_EMAIL,
    _flow._as,
    _flow._pdf,
    _flow._run_jobs,
)


async def _upload(client, mid, component):
    r = await client.post(
        f"/manuscripts/{mid}/files",
        data={"stage": "SUBMISSION", "component": component},
        files={"file": (f"{component}.pdf", _pdf("Revised."), "application/pdf")},
    )
    assert r.status_code == 201, r.text


async def test_a_revision_goes_round_again(world, client, flow, queue, tokens):
    m = world.m
    db = world.db

    # The decision opened version 2 as the author's draft
    await _as(world, world.author)
    draft = (await client.get(f"/manuscripts/{m.id}/draft")).json()
    assert draft["version_number"] == 2
    assert draft["files"] == []
    for component in ("MANUSCRIPT", "BLINDED_MANUSCRIPT", "TITLE_PAGE"):
        await _upload(client, m.id, component)
    # The canary world wrote version 1 directly; answer what a submission needs
    r = await client.put(
        f"/manuscripts/{m.id}/declarations",
        json={"declarations": {"ai_use": {"used": False}, "conflicts": {"none": True}}},
    )
    assert r.status_code == 200, r.text

    # No response to reviewers: refused
    r = await client.post(f"/manuscripts/{m.id}/submit", json={"license_agreed": True})
    assert r.status_code == 422, r.text
    errors = r.json()["detail"]["errors"]
    assert {e["check"] for e in errors} == {"response-to-reviewers"}, errors

    r = await client.put(
        f"/manuscripts/{m.id}/response-to-reviewers",
        json={"response_to_reviewers": "We added the methods detail."},
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"/manuscripts/{m.id}/submit", json={"license_agreed": True})
    assert r.status_code == 200, r.text
    assert (r.json()["version_number"], r.json()["editorial_state"]) == (
        2,
        "DESK_REVIEW",
    )
    v2 = (
        await db.execute(
            select(ManuscriptVersion).where(
                ManuscriptVersion.manuscript_id == m.id, ManuscriptVersion.number == 2
            )
        )
    ).scalar_one()
    assert v2.snapshot["response_to_reviewers"] == "We added the methods detail."

    # The same editor starts round 2 on version 2
    await _as(world, world.editor)
    r = await client.post(f"/manuscripts/{m.id}/rounds")
    assert r.status_code == 201, r.text
    assert r.json()["number"] == 2
    await _run_jobs(world, queue)
    r = await client.post(
        f"/files/{r.json()['review_copy_file_id']}/confirm-review-copy", json={}
    )
    assert r.status_code == 200, r.text

    newcomer = User(
        email="newcomer@example.org",
        hashed_password="x",
        full_name="Nia Newcomer",
        is_verified=True,
    )
    db.add(newcomer)
    await db.commit()
    reviewer = flow.reviewer
    for user in (reviewer, newcomer):
        await _as(world, world.editor)
        r = await client.post(
            f"/manuscripts/{m.id}/rounds/2/invitations",
            json={"email": user.email, "name": user.full_name, "message": "Again?"},
        )
        assert r.status_code == 201, r.text
        await _as(world, user)
        r = await client.post(
            "/review-invitations/accept", json={"token": tokens[user.email]}
        )
        assert r.status_code == 200, r.text

    # Reviewer 1 stays Reviewer 1; round 1's second reviewer was Reviewer 2
    await _as(world, world.editor)
    r = await client.get(f"/manuscripts/{m.id}/rounds/2/invitations")
    assert r.status_code == 200, r.text
    aliases = {i["invited_email"]: i["alias"] for i in r.json()}
    assert aliases == {REVIEWER_EMAIL: "Reviewer 1", newcomer.email: "Reviewer 3"}
