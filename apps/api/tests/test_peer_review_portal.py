"""
The reviewer portal and the review (SPEC-peer-review R4, R5; task P4;
criteria 5 and 6): what a reviewer sees and may download, the draft and its
checks, submitting (frozen, editors told, "enough reviews"), and the
editor's view with names and confidential comments. Real database
(create_all); storage and the file jobs are faked.
"""

import uuid
from datetime import UTC, datetime

import fitz
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.main import create_app
from app.models import DomainEvent, Notification
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.file import File, FileComponent, FileStage
from app.models.journal import BlindMode, Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import Manuscript
from app.models.manuscript_version import ManuscriptVersion
from app.models.review import Review
from app.models.review_assignment import ReviewAssignment
from app.models.user import User
from app.peer_review import invitations, reviews
from app.services.storage_service import StorageService

from .crossing import crossing

NOW = datetime.now(UTC)
PORTAL_FIELDS = {
    "id",
    "alias",
    "journal_name",
    "title",
    "status",
    "due_at",
    "round_open",
    "abstract",
    "keywords",
    "review_guidelines",
    "review_copy",
    "attachments",
    "review",
    "questions",
    "recommendations",
    "assistant_offered",
    # The editor's reason for a pool review's one revision (pool-connector
    # PC7), editor-written like the invitation's message
    "revision_reason",
}
CANARY = "Ada Canary"


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "My review")
    return doc.tobytes()


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", lambda self, key, f, ct: key)


@pytest.fixture
def tokens(monkeypatch):
    issued = {}
    original = invitations.issue_action_token

    def capture(db, **kw):
        issued[kw["email"]] = original(db, **kw)
        return issued[kw["email"]]

    monkeypatch.setattr(invitations, "issue_action_token", capture)
    return issued


class World:
    pass


@pytest.fixture
async def world(db_session):
    w = World()

    def user(name):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    w.author, w.editor, w.reviewer, w.other_reviewer = (
        user("author"),
        user("editor"),
        user("reviewer"),
        user("other"),
    )
    w.journal = Journal(
        name="Journal of Ecology",
        short_name="eco",
        primary_language="en",
        open_for_submissions=True,
        blind_mode=BlindMode.SINGLE_BLIND,
        review_days=21,
        reviewers_per_paper=1,
        review_guidelines="Be kind and specific.",
    )
    db_session.add_all([w.author, w.editor, w.reviewer, w.other_reviewer, w.journal])
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=w.editor.id, journal_id=w.journal.id, role=RoleEnum.ASSOCIATE_EDITOR
        )
    )
    w.m = Manuscript(
        owner_id=w.author.id,
        journal_id=w.journal.id,
        editorial_state="DESK_REVIEW",
        number=7,
        file_path="",
        original_filename="",
    )
    db_session.add(w.m)
    await db_session.flush()
    w.version = ManuscriptVersion(
        manuscript_id=w.m.id,
        number=1,
        submitted_at=NOW,
        snapshot={
            "texts": [
                {
                    "language": "en",
                    "title": "On Engines",
                    "abstract": "We study engines.",
                    "keywords": ["engines"],
                }
            ],
            "contributors": [
                {
                    "position": 1, "given_name": "Ada", "family_name": "Canary", "display_name": CANARY,
                    "email": "canary@example.org", "orcid_id": None, "orcid_verified": False,
                    "credit_roles": [], "is_corresponding": True, "user_id": None,
                    "affiliations": [{"name": "Canary Institute", "ror_id": None}],
                }
            ],
            "declarations": {"funding": [{"funder": "Canary Fund", "grant": "1"}]},
            "cover_letter": "Dear editor, from Ada Canary",
        },
    )
    db_session.add(w.version)
    await db_session.flush()
    w.manuscript_file = File(
        manuscript_id=w.m.id,
        version_id=w.version.id,
        stage=FileStage.SUBMISSION,
        component=FileComponent.MANUSCRIPT,
        storage_key="k",
        original_filename="Ada Canary - paper.pdf",
        media_type="application/pdf",
        size_bytes=10,
    )
    db_session.add_all(
        [
            w.manuscript_file,
            Contributor(
                manuscript_id=w.m.id,
                position=1,
                display_name=CANARY,
                email="canary@example.org",
            ),
            EditorAssignment(
                manuscript_id=w.m.id, user_id=w.editor.id, is_lead=True, assigned_at=NOW
            ),
        ]
    )
    await db_session.commit()
    w.current = w.editor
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


async def _accepted(client, world, tokens, user, email):
    world.current = world.editor
    r = await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/invitations",
        json={"email": email, "name": "R"},
    )
    assert r.status_code == 201, r.text
    world.current = user
    r = await client.post("/review-invitations/accept", json={"token": tokens[email]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
async def assignment(world, client, tokens):
    assert (await client.post(f"/manuscripts/{world.m.id}/rounds")).status_code == 201
    await _accepted(client, world, tokens, world.reviewer, "reviewer@example.org")
    [row] = (await client.get("/reviews/assignments")).json()
    return row


# ── The portal (criterion 5) ──────────────────────────────────────────────


async def test_the_portal_shows_the_reviewer_schema_only(world, client, assignment):
    assert (assignment["alias"], assignment["title"], assignment["round_open"]) == (
        "Reviewer 1",
        "On Engines",
        True,
    )
    body = (await client.get(f"/reviews/assignments/{assignment['id']}")).json()
    assert set(body) == PORTAL_FIELDS
    assert (body["abstract"], body["keywords"], body["review_guidelines"]) == (
        "We study engines.",
        ["engines"],
        "Be kind and specific.",
    )
    assert set(body["review_copy"]) == {"id", "filename", "size_bytes", "media_type"}
    assert body["review_copy"]["filename"].endswith("-v1-review-copy.pdf")  # generated, no author
    assert [q["id"] for q in body["questions"]] == [
        "originality",
        "soundness",
        "clarity",
        "significance",
    ]
    for leak in (CANARY, "canary@example.org", "Canary Fund", "Dear editor"):
        assert leak not in str(body)


async def test_downloads_the_review_copy_and_nothing_else(world, client, assignment):
    body = (await client.get(f"/reviews/assignments/{assignment['id']}")).json()
    r = await client.get(f"/files/{body['review_copy']['id']}/download")
    assert r.status_code == 200
    assert CANARY not in r.json()["filename"]
    assert (
        await client.get(f"/files/{world.manuscript_file.id}/download")
    ).status_code == 404


async def test_another_reviewers_assignment_is_404(world, client, tokens, assignment):
    world.current = world.other_reviewer
    assert (
        await client.get(f"/reviews/assignments/{assignment['id']}")
    ).status_code == 404
    r = await client.put(
        f"/reviews/assignments/{assignment['id']}/review",
        json={"recommendation": "REJECT"},
    )
    assert r.status_code == 404
    assert (await client.get("/reviews/assignments")).json() == []


# ── The review (criterion 6) ──────────────────────────────────────────────


async def test_the_draft_saves_as_it_goes(world, client, assignment):
    url = f"/reviews/assignments/{assignment['id']}/review"
    r = await client.put(url, json={"comments_to_author": "Clear paper."})
    assert r.status_code == 200 and r.json()["recommendation"] is None
    r = await client.put(
        url, json={"recommendation": "MINOR_REVISION", "answers": {"clarity": 4}}
    )
    assert (r.json()["comments_to_author"], r.json()["answers"]) == (
        "Clear paper.",
        {"clarity": 4},
    )


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"recommendation": "MAYBE"}, "recommendation"),
        ({"answers": {"clarity": 6}}, "answers.clarity"),
        ({"answers": {"vibes": 3}}, "answers.vibes"),
    ],
)
async def test_draft_checks(world, client, assignment, body, field):
    r = await client.put(f"/reviews/assignments/{assignment['id']}/review", json=body)
    assert r.status_code == 422
    assert [e["field"] for e in r.json()["detail"]["errors"]] == [field]


async def test_submit_freezes_and_tells_the_editor(
    world, client, assignment, db_session
):
    url = f"/reviews/assignments/{assignment['id']}"
    r = await client.post(f"{url}/submit")
    assert r.status_code == 422 and r.json()["detail"]["type"].endswith(
        "/recommendation-required"
    )

    await client.put(
        f"{url}/review",
        json={
            "recommendation": "MAJOR_REVISION",
            "comments_to_author": "Please add controls.",
            "confidential_comments": "Possibly overclaimed.",
        },
    )
    r = await client.post(f"{url}/submit")
    assert r.status_code == 200 and r.json()["submitted_at"]

    assert (
        await client.put(f"{url}/review", json={"recommendation": "ACCEPT"})
    ).status_code == 409
    assert (await client.post(f"{url}/submit")).status_code == 409
    status = (
        await db_session.execute(
            select(ReviewAssignment.status).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert status == "SUBMITTED"

    events = (
        (
            await db_session.execute(
                select(DomainEvent.payload).where(
                    DomainEvent.type == "peer_review.review.submitted"
                )
            )
        )
        .scalars()
        .all()
    )
    assert events == [{"assignment_id": assignment["id"]}]
    notes = sorted(
        (
            await db_session.execute(
                select(Notification.type, Notification.recipient_email).where(
                    Notification.type.in_(
                        ["peer_review.review_submitted", "peer_review.enough_reviews"]
                    )
                )
            )
        ).all()
    )
    # reviewers_per_paper is 1, so this one review is enough
    assert notes == [
        ("peer_review.enough_reviews", "editor@example.org"),
        ("peer_review.review_submitted", "editor@example.org"),
    ]


async def test_the_editor_sees_names_and_confidential_comments(
    world, client, assignment
):
    url = f"/reviews/assignments/{assignment['id']}"
    await client.put(
        f"{url}/review",
        json={"recommendation": "REJECT", "confidential_comments": "Between us."},
    )
    await client.post(f"{url}/submit")

    world.current = world.editor
    [view] = (await client.get(f"/manuscripts/{world.m.id}/reviews")).json()
    assert (view["alias"], view["reviewer_name"], view["confidential_comments"]) == (
        "Reviewer 1",
        "Reviewer",
        "Between us.",
    )
    world.current = world.reviewer
    assert (await client.get(f"/manuscripts/{world.m.id}/reviews")).status_code == 404
    world.current = world.author
    assert (await client.get(f"/manuscripts/{world.m.id}/reviews")).status_code == 404


async def test_a_pdf_attachment(world, client, assignment):
    r = await client.post(
        f"/reviews/assignments/{assignment['id']}/attachments",
        files={"file": ("my notes.pdf", _pdf(), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"id", "filename", "size_bytes", "media_type"}
    body = (await client.get(f"/reviews/assignments/{assignment['id']}")).json()
    assert [a["id"] for a in body["attachments"]] == [r.json()["id"]]
    assert (await client.get(f"/files/{r.json()['id']}/download")).status_code == 200


async def test_a_closed_round_takes_no_more_review(world, client, assignment):
    world.current = world.editor
    await client.post(
        f"/manuscripts/{world.m.id}/rounds/1/close", json={"reason": "Enough"}
    )
    world.current = world.reviewer
    r = await client.put(
        f"/reviews/assignments/{assignment['id']}/review",
        json={"recommendation": "ACCEPT"},
    )
    assert r.status_code == 409
    assert (await client.get("/reviews/assignments")).json()[0]["round_open"] is False


# ── The editor and the reviewer at the same moment ──────────────────────────


@pytest.mark.parametrize(
    "first,second,refused,ends",
    [
        ("submit", "cancel", "not-cancellable", "SUBMITTED"),
        ("cancel", "submit", "not-found", "CANCELLED"),
        ("cancel", "cancel", "not-cancellable", "CANCELLED"),
        ("submit", "save", "review-submitted", "SUBMITTED"),
    ],
)
async def test_the_second_of_two_at_once_is_refused(
    first, second, refused, ends, world, assignment, db_session
):
    aid = uuid.UUID(assignment["id"])
    editor, reviewer = world.editor.id, world.reviewer.id

    async def save(db, text="Late change"):
        values = {"recommendation": "ACCEPT", "comments_to_author": text}
        await reviews.save_draft(db, aid, await db.get(User, reviewer), values)

    async def submit(db):
        await reviews.submit(db, aid, await db.get(User, reviewer))

    async def cancel(db):
        await invitations.cancel(db, aid, await db.get(User, editor))

    await save(db_session, "Good work.")
    acts = {"save": save, "submit": submit, "cancel": cancel}
    done, other = await crossing(db_session, acts[first], acts[second])
    assert done is None
    assert other.detail["type"].endswith(f"/{refused}")

    a = await db_session.get(ReviewAssignment, aid, populate_existing=True)
    assert a.status == ends
    review = await db_session.scalar(select(Review).where(Review.assignment_id == aid))
    await db_session.refresh(review)
    assert review.comments_to_author == "Good work."
