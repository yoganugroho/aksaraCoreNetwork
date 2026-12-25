"""
The R1 transition table and `transition()` (SPEC-editorial-workflow R1, task
W1; success criterion 1). The table is compared with the one in the spec, and
every pair of states is tried by every kind of actor through the real
function. Real database (create_all).
"""

import re
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.editorial_workflow import state as state_module
from app.editorial_workflow.transitions import (
    BEFORE_ACCEPTANCE,
    FINAL_STATES,
    ROWS,
    TABLE,
    Role,
)
from app.events import Actor
from app.events.registry import INT, UUID, get_event_type
from app.models import DomainEvent
from app.models.contributor import Contributor
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState as State
from app.models.manuscript import Manuscript
from app.models.user import User
from app.submissions.state import transition

DOCS = Path(__file__).resolve().parents[3] / "docs" / "specs"


# --- The table against the spec ------------------------------------------------


def _md_table(path: Path, heading: str) -> list[list[str]]:
    """The rows of the first table after `heading`, as stripped cells."""
    lines = path.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(heading))
    rows, seen = [], False
    for line in lines[start + 1 :]:
        if line.startswith("|"):
            seen = True
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif seen:
            break
    return rows[2:]  # header and separator


def _ticks(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


_REQUESTERS = {
    "`submissions`": "submissions",
    "this module": "editorial_workflow",
    "`peer-review`": "peer_review",
    "`decisions`": "decisions",
    "`production`": "production",
    "`publishing`": "publishing",
}
_ROLES = {
    "submitter": Role.SUBMITTER,
    "handling editor": Role.HANDLING_EDITOR,
    "EIC": Role.EIC,
    "editor-in-chief": Role.EIC,
    "manager": Role.MANAGER,
    "corresponding author": Role.CORRESPONDING_AUTHOR,
}


def _roles(cell: str) -> frozenset[Role]:
    return frozenset(_ROLES[r.strip()] for r in cell.split(","))


def _decision_roles() -> dict[State, frozenset[Role]]:
    """Who may move to each decision state, from decisions R1 (union per state)."""
    out: dict[State, frozenset[Role]] = {}
    for _type, moves_to, who in _md_table(DOCS / "decisions.md", "### R1"):
        to = State(_ticks(moves_to)[0])
        out[to] = out.get(to, frozenset()) | _roles(who)
    return out


def _spec_rows() -> set[tuple]:
    """R1's table plus the M2 delta's (delta 3: withdrawal only before ACCEPTED)."""
    decision_roles = _decision_roles()
    spec = DOCS / "editorial-workflow.md"
    rows = set()
    for frm, to, requested_by, who, event in [
        *_md_table(spec, "### R1"),
        *_md_table(spec, "## M2 deltas"),
    ]:
        froms = (
            sorted(BEFORE_ACCEPTANCE)
            if frm == "any non-final"
            else [State(_ticks(frm)[0])]
        )
        requester = next(
            v for k, v in _REQUESTERS.items() if requested_by.startswith(k)
        )
        for f in froms:
            for t in (State(x) for x in _ticks(to)):
                roles = decision_roles[t] if who == "see decisions R1" else _roles(who)
                rows.add((f, t, requester, roles, _ticks(event)[0]))
    return rows


@pytest.mark.skipif(not DOCS.exists(), reason="docs/specs isn't in the public repo")
def test_table_matches_the_spec():
    ours = {(r.from_state, r.to_state, r.requested_by, r.roles, r.event) for r in TABLE}
    assert ours == _spec_rows()


def test_final_states_have_no_way_out():
    assert {
        State.DESK_REJECTED,
        State.REJECTED,
        State.WITHDRAWN,
        State.PUBLISHED,
    } == FINAL_STATES
    assert not [r for r in TABLE if r.from_state in FINAL_STATES]


AFTER_ACCEPTANCE = {
    State.ACCEPTED,
    State.IN_COPYEDIT,
    State.IN_PRODUCTION,
    State.SCHEDULED,
    State.PUBLISHED,
}


def test_withdrawal_only_before_acceptance():
    """M2 delta 3: an accepted paper is never withdrawn here."""
    froms = {r.from_state for r in TABLE if r.to_state == State.WITHDRAWN}
    assert froms == BEFORE_ACCEPTANCE
    assert not froms & AFTER_ACCEPTANCE
    assert set(State) - FINAL_STATES - AFTER_ACCEPTANCE == BEFORE_ACCEPTANCE


def test_only_decision_production_and_publishing_rows_leave_the_event_to_their_module():
    assert {r.requested_by for r in TABLE if not r.emits} == {
        "decisions",
        "production",
        "publishing",
    }


def test_every_emitted_event_is_registered():
    for row in TABLE:
        if row.emits:
            get_event_type(row.event)


# --- Every pair of states × every kind of actor -------------------------------


class World:
    pass


@pytest.fixture
async def world(db_session, monkeypatch):
    w = World()

    def user(name):
        return User(
            email=f"{name}@example.org",
            hashed_password="x",
            full_name=name.title(),
            is_verified=True,
        )

    names = [
        "submitter",
        "eic",
        "manager",
        "handler",
        "ae",
        "outsider",
        "eic_author",
        "corresponding",
        "coauthor",
    ]
    w.users = {n: user(n) for n in names}
    w.journal = Journal(name="J", short_name="jwf", primary_language="en")
    db_session.add_all([*w.users.values(), w.journal])
    await db_session.flush()

    for name, role in [
        ("eic", RoleEnum.EDITOR_IN_CHIEF),
        ("manager", RoleEnum.JOURNAL_MANAGER),
        ("handler", RoleEnum.ASSOCIATE_EDITOR),
        ("ae", RoleEnum.ASSOCIATE_EDITOR),
        ("eic_author", RoleEnum.EDITOR_IN_CHIEF),
        ("submitter", RoleEnum.AUTHOR),
    ]:
        db_session.add(
            JournalMembership(
                user_id=w.users[name].id, journal_id=w.journal.id, role=role
            )
        )

    w.m = Manuscript(
        owner_id=w.users["submitter"].id,
        journal_id=w.journal.id,
        editorial_state=State.DRAFT.value,
        file_path="x",
        original_filename="x.pdf",
    )
    db_session.add(w.m)
    await db_session.flush()
    # The EIC is also a linked co-author of this manuscript (domain-model path 9).
    db_session.add(
        Contributor(
            manuscript_id=w.m.id,
            position=1,
            display_name="Eic Author",
            user_id=w.users["eic_author"].id,
        )
    )
    # The corresponding author, and a co-author who isn't (M2 delta 1).
    db_session.add_all(
        [
            Contributor(
                manuscript_id=w.m.id,
                position=2,
                display_name="Corresponding",
                user_id=w.users["corresponding"].id,
                is_corresponding=True,
            ),
            Contributor(
                manuscript_id=w.m.id,
                position=3,
                display_name="Coauthor",
                user_id=w.users["coauthor"].id,
            ),
        ]
    )
    await db_session.flush()

    # Handling editors come from W2's assignments; stand in for one here.
    handler_id = w.users["handler"].id

    async def handling(db, m, user_id):
        return user_id == handler_id

    monkeypatch.setattr(state_module, "is_handling_editor", handling)
    return w


# What each actor is on this manuscript; nobody else may move it.
ACTORS: dict[str, frozenset[Role]] = {
    "submitter": frozenset({Role.SUBMITTER}),
    "eic": frozenset({Role.EIC}),
    "manager": frozenset({Role.MANAGER}),
    "handler": frozenset({Role.HANDLING_EDITOR}),
    "ae": frozenset(),
    "outsider": frozenset(),
    "eic_author": frozenset(),
    "corresponding": frozenset({Role.CORRESPONDING_AUTHOR}),
    "coauthor": frozenset(),
    "system": frozenset(),
}


def _payload(event: str) -> dict:
    kinds = {UUID: uuid.uuid4, INT: lambda: 1}
    return {k: kinds[kind]() for k, kind in get_event_type(event).payload.items()}


async def _events(db) -> dict:
    found = await db.execute(select(DomainEvent))
    return {e.id: e for e in found.scalars()}


@pytest.mark.parametrize("frm", list(State), ids=lambda s: s.value)
async def test_every_move_from(frm, world, db_session):
    tried = allowed = 0
    for to in State:
        row = ROWS.get((frm, to))
        for name, roles in ACTORS.items():
            actor = (
                Actor.system() if name == "system" else Actor.user(world.users[name].id)
            )
            world.m.editorial_state = frm.value
            before = await _events(db_session)
            ok = row is not None and bool(roles & row.roles)
            payload = _payload(row.event) if row and row.emits else {}
            where = f"{frm.value} -> {to.value} by {name}"
            tried += 1

            if ok:
                allowed += 1
                await transition(db_session, world.m, to, actor, payload)
                assert world.m.editorial_state == to.value, where
                new = [
                    e for i, e in (await _events(db_session)).items() if i not in before
                ]
                if row.emits:
                    [ev] = new
                    assert ev.type == row.event, where
                    assert ev.manuscript_id == world.m.id, where
                    assert ev.actor_id == world.users[name].id, where
                else:
                    assert new == [], where
            else:
                with pytest.raises(HTTPException) as exc:
                    await transition(db_session, world.m, to, actor, payload)
                assert exc.value.status_code == 409, where
                assert exc.value.detail["type"].endswith("/invalid-transition"), where
                assert frm.value in exc.value.detail["detail"], where
                assert world.m.editorial_state == frm.value, where
                assert (await _events(db_session)).keys() == before.keys(), where

    assert tried == len(State) * len(ACTORS)
    # Every row out of this state succeeded for at least one actor.
    rows_out = [r for r in TABLE if r.from_state == frm]
    assert allowed >= len(rows_out)


async def test_staff_author_is_refused_even_as_handling_editor(
    world, db_session, monkeypatch
):
    async def everyone(db, m, user_id):
        return True

    monkeypatch.setattr(state_module, "is_handling_editor", everyone)
    world.m.editorial_state = State.DESK_REVIEW.value
    with pytest.raises(HTTPException) as exc:
        await transition(
            db_session,
            world.m,
            State.DESK_REJECTED,
            Actor.user(world.users["eic_author"].id),
            {},
        )
    assert exc.value.status_code == 409
    assert world.m.editorial_state == State.DESK_REVIEW.value


async def test_eic_of_another_journal_is_refused(world, db_session):
    other = Journal(name="K", short_name="kwf", primary_language="en")
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        JournalMembership(
            user_id=world.users["outsider"].id,
            journal_id=other.id,
            role=RoleEnum.EDITOR_IN_CHIEF,
        )
    )
    world.m.editorial_state = State.SUBMITTED.value
    with pytest.raises(HTTPException):
        await transition(
            db_session,
            world.m,
            State.DESK_REVIEW,
            Actor.user(world.users["outsider"].id),
            {},
        )
    assert world.m.editorial_state == State.SUBMITTED.value


# --- Two people at once ----------------------------------------------------------


async def test_a_move_checks_the_state_as_it_is_now(db_session):
    """An editor reopening the round loaded the paper just before the
    editor-in-chief accepted it: the reopening is refused, not saved over it."""
    author, eic = (
        User(email=f"{n}@example.org", hashed_password="x", full_name=n)
        for n in ("author", "eic")
    )
    journal = Journal(name="Journal of Ecology", short_name="eco")
    db_session.add_all([author, eic, journal])
    await db_session.flush()
    m = Manuscript(
        owner_id=author.id,
        journal_id=journal.id,
        editorial_state=State.AWAITING_DECISION.value,
        file_path="",
        original_filename="",
    )
    db_session.add_all(
        [
            m,
            JournalMembership(
                user_id=eic.id, journal_id=journal.id, role=RoleEnum.EDITOR_IN_CHIEF
            ),
        ]
    )
    await db_session.commit()

    make = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with make() as accepting, make() as reopening:
        seen = await reopening.get(Manuscript, m.id)
        await transition(
            accepting,
            await accepting.get(Manuscript, m.id),
            State.ACCEPTED,
            Actor.user(eic.id),
            {
                "decision_id": uuid.uuid4(),
                "version_id": uuid.uuid4(),
                "type": "ACCEPT",
            },
        )
        await accepting.commit()
        with pytest.raises(HTTPException) as refused:
            await transition(
                reopening, seen, State.UNDER_REVIEW, Actor.user(eic.id), {}
            )
    assert refused.value.status_code == 409
    await db_session.refresh(m)
    assert m.editorial_state == State.ACCEPTED.value
