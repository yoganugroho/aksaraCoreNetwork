"""
`act_on`: who may act on a manuscript, and what everyone else is told. The
modules' own actions are tested with the modules.
"""

import pytest
from fastapi import HTTPException

from app.editorial_workflow.actions import EDITORS, ManuscriptAction, act_on
from app.editorial_workflow.transitions import Role
from app.models.contributor import Contributor
from app.models.editor_assignment import EditorAssignment
from app.models.journal import Journal
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.manuscript import EditorialState, Manuscript
from app.models.user import User

STAFF = {
    "eic": RoleEnum.EDITOR_IN_CHIEF,
    "manager": RoleEnum.JOURNAL_MANAGER,
    "handler": RoleEnum.ASSOCIATE_EDITOR,
    "unassigned": RoleEnum.ASSOCIATE_EDITOR,
    "eic_author": RoleEnum.EDITOR_IN_CHIEF,
}
AUTHORS = ["corresponding", "coauthor", "eic_author"]

EDIT = ManuscriptAction(EDITORS, "Editors only")
HANDLE = ManuscriptAction(frozenset({Role.HANDLING_EDITOR}), "Handling editor only")
ANSWER = ManuscriptAction(
    frozenset({Role.SUBMITTER, Role.CORRESPONDING_AUTHOR}), "Authors only"
)
OWN = ManuscriptAction(frozenset({Role.SUBMITTER}), None)

# What each person gets: their role, or the status. Nobody else is let in.
EXPECTED = [
    (EDIT, {"eic": Role.EIC, "handler": Role.HANDLING_EDITOR, "manager": 403}),
    (HANDLE, {"handler": Role.HANDLING_EDITOR, "eic": 403, "manager": 403}),
    (
        ANSWER,
        {
            "submitter": Role.SUBMITTER,
            "corresponding": Role.CORRESPONDING_AUTHOR,
            "coauthor": 403,
            "eic_author": 403,
            "eic": 403,
            "manager": 403,
            "handler": 403,
        },
    ),
    (OWN, {"submitter": Role.SUBMITTER}),
]


@pytest.fixture
async def world(db_session):
    names = {*STAFF, *AUTHORS, "submitter", "outsider"}
    users = {
        n: User(email=f"{n}@example.org", hashed_password="x", full_name=n)
        for n in names
    }
    journal = Journal(name="J", short_name="act", primary_language="en")
    db_session.add_all([*users.values(), journal])
    await db_session.flush()
    m = Manuscript(
        owner_id=users["submitter"].id,
        journal_id=journal.id,
        number=1,
        editorial_state=EditorialState.UNDER_REVIEW.value,
        file_path="",
        original_filename="",
    )
    db_session.add(m)
    await db_session.flush()
    db_session.add_all(
        [
            *(
                JournalMembership(user_id=users[n].id, journal_id=journal.id, role=role)
                for n, role in STAFF.items()
            ),
            *(
                Contributor(
                    manuscript_id=m.id,
                    position=i,
                    display_name=n,
                    user_id=users[n].id,
                    is_corresponding=n == "corresponding",
                )
                for i, n in enumerate(AUTHORS, 1)
            ),
            EditorAssignment(
                manuscript_id=m.id, user_id=users["handler"].id, is_lead=True
            ),
        ]
    )
    await db_session.commit()
    return m, users


@pytest.mark.parametrize("lock", [True, False])
async def test_who_may_act_and_what_others_are_told(world, db_session, lock):
    m, users = world
    for action, expected in EXPECTED:
        for name, user in users.items():
            try:
                found, roles = await act_on(db_session, m.id, user, action, lock=lock)
                got = roles
                assert found.id == m.id
            except HTTPException as exc:
                got = exc.status_code
                if got == 403:
                    assert exc.detail["detail"] == action.refusal
            want = expected.get(name, 404)
            want = want if isinstance(want, int) else {want}
            assert got == want, (action.refusal, name)


async def test_the_state_is_checked_after_the_role(world, db_session):
    m, users = world
    action = ManuscriptAction(
        EDITORS,
        "Editors only",
        states=frozenset({EditorialState.ACCEPTED}),
        wrong_state="Not in {state}",
    )
    for name, status, detail in [
        ("manager", 403, "Editors only"),
        ("eic", 409, "Not in UNDER_REVIEW"),
    ]:
        with pytest.raises(HTTPException) as exc:
            await act_on(db_session, m.id, users[name], action)
        assert (exc.value.status_code, exc.value.detail["detail"]) == (status, detail)
    m.editorial_state = EditorialState.ACCEPTED.value
    await db_session.commit()
    await act_on(db_session, m.id, users["eic"], action)
