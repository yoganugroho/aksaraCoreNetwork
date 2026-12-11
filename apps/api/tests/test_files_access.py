"""
The R5 access table, one test per cell of the author and staff columns
(SPEC-files R5; criterion 4 for the cells that exist before peer-review).
Allowed viewers get a link; everyone else gets 404.
"""

import uuid

import pytest

from app.files import access
from app.models import FileStage, JournalMembership

from . import _files_world

# Shared fixtures and helpers
R = _files_world.R
world = _files_world.world
client = _files_world.client
fake_storage = _files_world.fake_storage

S = FileStage

# Who is asking -> (journal roles in the manuscript's journal, other journal's roles, platform)
CALLERS = {
    "author": None,  # the manuscript's owner
    "manager": ((R.JOURNAL_MANAGER,), (), False),
    "eic": ((R.EDITOR_IN_CHIEF,), (), False),
    "ae": ((R.ASSOCIATE_EDITOR,), (), False),
    "journal_reviewer": (
        (R.REVIEWER,),
        (),
        False,
    ),  # a REVIEWER membership, no assignment
    "journal_author": ((R.AUTHOR,), (), False),  # an author of other manuscripts here
    "other_journal_manager": ((), (R.JOURNAL_MANAGER,), False),
    "platform_admin": ((), (), True),
    "nobody": ((), (), False),
}

STAFF = {"manager", "eic", "ae"}

# The table as the spec writes it, for the author and staff columns.
EXPECTED = {
    S.SUBMISSION: {"author"} | STAFF,
    S.SUPPLEMENT: {"author"} | STAFF,
    S.REVIEW_COPY: {"author"} | STAFF,
    # Author: only once `decisions` reports the decision was sent (F7 / M1-11).
    S.REVIEW_ATTACHMENT: STAFF,
    S.DECISION_ATTACHMENT: STAFF,
    # files M2 delta 4; the public galley rule belongs to publishing
    S.COPYEDIT: {"author"} | STAFF,
    S.GALLEY: {"author"} | STAFF,
}

CELLS = [(stage, caller) for stage in FileStage for caller in CALLERS]


async def as_caller(world, name):
    if name == "author":
        world.current = world.author
        return
    here, there, platform = CALLERS[name]
    user = await world.user(f"{name}@example.org", *here, platform=platform)
    for role in there:
        world.db.add(
            JournalMembership(user_id=user.id, journal_id=world.other.id, role=role)
        )
    await world.db.commit()
    world.current = user


@pytest.mark.parametrize(
    ("stage", "caller"), CELLS, ids=[f"{s.value}-{c}" for s, c in CELLS]
)
async def test_r5_cell(world, client, stage, caller):
    await as_caller(world, caller)
    resp = await client.get(f"/files/{world.files[stage].id}/download")
    allowed = caller in EXPECTED[stage]
    assert resp.status_code == (200 if allowed else 404), resp.text
    if allowed:
        assert set(resp.json()) == {"url", "filename", "expires_at"}


@pytest.mark.parametrize("stage", list(FileStage))
async def test_staff_who_owns_the_manuscript_gets_the_author_column(
    world, client, stage
):
    """Domain-model path 9: a staff member's own manuscript is seen as its author."""
    world.db.add(
        JournalMembership(
            user_id=world.author.id, journal_id=world.journal.id, role=R.JOURNAL_MANAGER
        )
    )
    await world.db.commit()
    world.current = world.author

    resp = await client.get(f"/files/{world.files[stage].id}/download")
    assert resp.status_code == (200 if "author" in EXPECTED[stage] else 404)


async def test_personal_manuscript_only_its_owner(world, client):
    m, v = await world.manuscript_for(world.author)  # no journal
    f = await world.file(m, v, FileStage.SUBMISSION)
    world.current = world.author
    assert (await client.get(f"/files/{f.id}/download")).status_code == 200
    world.current = await world.user("someone@example.org", R.JOURNAL_MANAGER)
    assert (await client.get(f"/files/{f.id}/download")).status_code == 404


async def test_unknown_file_is_404(world, client):
    world.current = world.author
    assert (await client.get(f"/files/{uuid.uuid4()}/download")).status_code == 404


def test_the_table_is_data_with_reviewer_cells_from_peer_review():
    assert set(access.ACCESS) == set(FileStage)
    # peer-review (task P4) adds exactly these: the round's review copy and
    # the reviewer's own attachments; never submission files or supplements.
    reviewer_stages = {
        stage for stage, rules in access.ACCESS.items() if access.ViewerRole.REVIEWER in rules
    }
    assert reviewer_stages == {FileStage.REVIEW_COPY, FileStage.REVIEW_ATTACHMENT}


async def test_viewer_role(world):
    db = world.db
    assert (
        await access.viewer_role(db, world.author, world.manuscript)
        == access.ViewerRole.AUTHOR
    )
    ae = await world.user("ae@example.org", R.ASSOCIATE_EDITOR)
    assert await access.viewer_role(db, ae, world.manuscript) == access.ViewerRole.STAFF
    rev = await world.user("rev@example.org", R.REVIEWER)
    assert await access.viewer_role(db, rev, world.manuscript) is None
