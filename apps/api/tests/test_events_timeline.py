"""
read_timeline() views (SPEC-events R6; criterion 7). The types are registered
here; real ones arrive with editorial-workflow and peer-review.
"""

import uuid

import pytest

from app.events import UUID, Actor, emit, register_event_type
from app.events import registry as registry_module
from app.events.read import AuthorView, ReviewerView, StaffView, read_timeline
from app.models import User

SUBMITTED = "test_module.review.submitted"  # author-visible, per assignment
INVITED = "test_module.reviewer.invited"  # staff and the reviewer only
NOTE = "test_module.manuscript.noted"  # staff only
DECIDED = "test_module.decision.sent"  # author-visible


@pytest.fixture(autouse=True)
def types(monkeypatch):
    monkeypatch.setattr(registry_module, "_REGISTRY", dict(registry_module._REGISTRY))
    register_event_type(
        SUBMITTED,
        {"assignment_id": UUID},
        author_visible=True,
        assignment_key="assignment_id",
    )
    register_event_type(
        INVITED, {"assignment_id": UUID}, assignment_key="assignment_id"
    )
    register_event_type(NOTE, {})
    register_event_type(DECIDED, {}, author_visible=True)


class Case:
    """One manuscript: an editor, an author, two reviewers and their events."""

    async def build(self, db):
        self.db = db
        self.editor = await self._user("Edna Editor")
        self.author = await self._user("Ada Author")
        self.rev1 = await self._user("Rita Reviewer")
        self.rev2 = await self._user("Rolf Reviewer")
        self.ms = uuid.uuid4()
        self.a1, self.a2 = uuid.uuid4(), uuid.uuid4()

        await self._emit(NOTE, Actor.user(self.author.id))  # e.g. author's note
        await self._emit(INVITED, Actor.user(self.editor.id), assignment_id=self.a1)
        await self._emit(INVITED, Actor.user(self.editor.id), assignment_id=self.a2)
        await self._emit(SUBMITTED, Actor.user(self.rev1.id), assignment_id=self.a1)
        await self._emit(SUBMITTED, Actor.user(self.rev2.id), assignment_id=self.a2)
        await self._emit(NOTE, Actor.system())
        await self._emit(DECIDED, Actor.user(self.editor.id))
        # Another manuscript's event never shows.
        await self._emit(
            DECIDED, Actor.user(self.editor.id), manuscript_id=uuid.uuid4()
        )
        return self

    async def _user(self, name):
        user = User(
            email=f"{uuid.uuid4().hex}@example.org", hashed_password="x", full_name=name
        )
        self.db.add(user)
        await self.db.commit()
        return user

    async def _emit(self, type, actor, manuscript_id=None, **payload):
        emit(
            self.db,
            type,
            manuscript_id=manuscript_id or self.ms,
            actor=actor,
            payload=payload,
        )
        await self.db.commit()

    def author_view(self):
        return AuthorView(
            staff_ids=frozenset({self.editor.id}),
            author_ids=frozenset({self.author.id}),
            reviewer_aliases={self.rev1.id: "Reviewer 1", self.rev2.id: "Reviewer 2"},
        )

    def reviewer_view(self, double_blind):
        return ReviewerView(
            reviewer_id=self.rev1.id,
            assignment_ids=frozenset({self.a1}),
            staff_ids=frozenset({self.editor.id}),
            author_ids=frozenset({self.author.id}),
            double_blind=double_blind,
        )


@pytest.fixture
async def case(db_session):
    return await Case().build(db_session)


def _dump(items):
    return " ".join(item.model_dump_json() for item in items)


async def test_staff_view_sees_every_event_of_the_manuscript_by_name(case):
    items = await read_timeline(case.db, case.ms, StaffView())
    assert [i.type for i in items] == [
        NOTE,
        INVITED,
        INVITED,
        SUBMITTED,
        SUBMITTED,
        NOTE,
        DECIDED,
    ]
    assert [i.actor.name for i in items] == [
        "Ada Author",
        "Edna Editor",
        "Edna Editor",
        "Rita Reviewer",
        "Rolf Reviewer",
        None,
        "Edna Editor",
    ]
    assert items[3].payload == {"assignment_id": str(case.a1)}


async def test_author_view_shows_author_visible_types_and_reviewer_aliases_only(case):
    items = await read_timeline(case.db, case.ms, case.author_view())
    assert [(i.type, i.actor_name) for i in items] == [
        (SUBMITTED, "Reviewer 1"),
        (SUBMITTED, "Reviewer 2"),
        (DECIDED, "Edna Editor"),  # authors see staff names (decision 2)
    ]
    dumped = _dump(items)
    for reviewer in (case.rev1, case.rev2):
        assert str(reviewer.id) not in dumped
        assert reviewer.full_name not in dumped
    for assignment in (case.a1, case.a2):
        assert str(assignment) not in dumped
    assert set(type(items[0]).model_fields) == {"type", "occurred_at", "actor_name"}


async def test_author_view_hides_a_reviewer_missing_from_the_aliases(case):
    """Fail closed: an actor who is neither staff, author nor aliased has no name."""
    view = AuthorView(
        staff_ids=frozenset({case.editor.id}),
        author_ids=frozenset({case.author.id}),
        reviewer_aliases={case.rev1.id: "Reviewer 1"},
    )
    items = await read_timeline(case.db, case.ms, view)
    assert [i.actor_name for i in items] == ["Reviewer 1", None, "Edna Editor"]
    assert case.rev2.full_name not in _dump(items)


async def test_reviewer_view_shows_only_their_assignment_events(case):
    items = await read_timeline(
        case.db, case.ms, case.reviewer_view(double_blind=False)
    )
    assert [(i.type, i.actor_name) for i in items] == [
        (INVITED, "Edna Editor"),
        (SUBMITTED, "Rita Reviewer"),
    ]
    dumped = _dump(items)
    assert case.rev2.full_name not in dumped and str(case.a2) not in dumped
    assert set(type(items[0]).model_fields) == {"type", "occurred_at", "actor_name"}


async def test_reviewer_view_shows_authors_as_author_in_double_blind(case, db_session):
    # An author-acted event on the reviewer's assignment.
    emit(
        db_session,
        SUBMITTED,
        manuscript_id=case.ms,
        actor=Actor.user(case.author.id),
        payload={"assignment_id": case.a1},
    )
    await db_session.commit()

    blind = await read_timeline(case.db, case.ms, case.reviewer_view(double_blind=True))
    assert blind[-1].actor_name == "Author"
    assert case.author.full_name not in _dump(blind) and str(
        case.author.id
    ) not in _dump(blind)

    single = await read_timeline(
        case.db, case.ms, case.reviewer_view(double_blind=False)
    )
    assert single[-1].actor_name == "Ada Author"
