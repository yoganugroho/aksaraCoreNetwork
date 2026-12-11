"""
Galley, proof and sign-off (SPEC-production R3, R4; task T4; criteria 3, 4
and 5). Real database (create_all); storage is faked. Builds on the copyedit
tests' world, with the manuscript already in production.
"""

import uuid
from datetime import UTC, datetime, timedelta

import fitz
import pytest
from sqlalchemy import select, update

from app.files.pdf_anonymize import check_active_content
from app.models import Proof
from app.models.domain_event import DomainEvent
from app.models.file import File, FileStage
from app.models.review_assignment import ReviewAssignment
from app.models.review_round import ReviewRound
from app.production import events
from app.services.storage_service import StorageService

from . import test_production_copyedit as _copyedit
from .test_pdf_anonymize import GALLEY_AUTHOR, _active_pdf

world, client = _copyedit.world, _copyedit.client
_pdf, _url, _send = _copyedit._pdf, _copyedit._url, _copyedit._send

NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    """Fake storage that keeps what was uploaded, by key."""
    objects: dict[str, bytes] = {}

    def upload(self, key, f, ct):
        objects[key] = f.read()
        return key

    monkeypatch.setattr(StorageService, "__init__", lambda self: None)
    monkeypatch.setattr(StorageService, "upload", upload)
    return objects


@pytest.fixture
async def in_production(world, db_session):
    world.m.editorial_state = "IN_PRODUCTION"
    await db_session.commit()
    return world


def _no_text_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().draw_rect(fitz.Rect(72, 72, 200, 200))
    return doc.tobytes()


async def _galley(client, world, data=None, name="galley.pdf"):
    return await client.post(
        _url(world, "galleys"),
        files={"file": (name, data or _pdf(), "application/pdf")},
    )


async def _request(client, world):
    return await client.post(_url(world, "proofs"))


async def _answer(client, world, proof_id, action, note=None, data=None):
    files = {"file": ("marked.pdf", data, "application/pdf")} if data else None
    return await client.post(
        _url(world, f"proofs/{proof_id}/{action}"),
        data={k: v for k, v in (("note", note),) if v is not None},
        files=files,
    )


async def _sign_off(client, world, proof_id, reason=None):
    return await client.post(
        _url(world, f"proofs/{proof_id}/sign-off"),
        data={"reason": reason} if reason is not None else {},
    )


async def _events(db, type_):
    found = await db.execute(select(DomainEvent).where(DomainEvent.type == type_))
    return list(found.scalars())


def test_event_names():
    for name in (
        events.GALLEY_UPLOADED,
        events.PROOF_REQUESTED,
        events.PROOF_APPROVED,
        events.PROOF_CORRECTIONS_SENT,
        events.PROOF_SIGNED_OFF,
    ):
        assert name.startswith("production.")


# ── Galley (R3) ───────────────────────────────────────────────────────────


async def test_galley_is_cleaned_and_keeps_its_metadata(
    in_production, client, db_session, stored
):
    """Criterion 3: JavaScript and the embedded file are gone; Info stays."""
    r = await _galley(client, in_production, _active_pdf())
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    f = await db_session.get(File, uuid.UUID(r.json()["file_id"]))
    assert (f.stage, f.version_id) == (FileStage.GALLEY, in_production.v2.id)
    data = stored[f.storage_key]
    assert check_active_content(data) == []
    assert fitz.open(stream=data, filetype="pdf").metadata["author"] == GALLEY_AUTHOR
    [ev] = await _events(db_session, events.GALLEY_UPLOADED)
    assert ev.payload == {"file_id": str(f.id)}


async def test_a_galley_without_text_gets_a_warning(in_production, client):
    r = await _galley(client, in_production, _no_text_pdf())
    assert r.status_code == 201
    assert r.json()["warnings"] == ["no-text-layer"]


async def test_galley_refusals(in_production, client, db_session):
    docx = b"PK\x03\x04" + b"\x00" * 64
    assert (await _galley(client, in_production, docx, "g.docx")).status_code == 415
    world = in_production
    world.m.editorial_state = "IN_COPYEDIT"
    await db_session.commit()
    assert (await _galley(client, world)).status_code == 409
    world.current = world.author
    assert (await _galley(client, world)).status_code == 404
    world.current = world.manager
    assert (await _galley(client, world)).status_code == 403


async def test_a_new_galley_supersedes_the_old_one(in_production, client):
    first = (await _galley(client, in_production)).json()["file_id"]
    second = (await _galley(client, in_production)).json()["file_id"]
    r = await _request(client, in_production)
    assert r.status_code == 201
    assert r.json()["galley_file_id"] == second != first


# ── Proof (R4) ────────────────────────────────────────────────────────────


async def test_proof_corrections_then_approval_then_sign_off(
    in_production, client, db_session
):
    world = in_production
    assert (await _request(client, world)).status_code == 409  # no galley yet
    await _galley(client, world)
    proof = (await _request(client, world)).json()
    assert proof["status"] == "REQUESTED"
    assert (await _request(client, world)).status_code == 409  # one at a time
    # No new galley while the author is checking this one
    assert (await _galley(client, world)).status_code == 409

    world.current = world.corresponding
    r = await _answer(
        client, world, proof["id"], "corrections", "Fig. 2 blurry", _pdf()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CORRECTIONS_SENT"
    mine = await db_session.get(File, uuid.UUID(r.json()["author_file_id"]))
    # The author's marked-up file is not a galley
    assert (mine.stage, mine.uploaded_by) == (
        FileStage.COPYEDIT,
        world.corresponding.id,
    )

    world.current = world.handler
    await _galley(client, world)
    second = (await _request(client, world)).json()
    world.current = world.author
    r = await _answer(client, world, second["id"], "approve")
    assert (r.status_code, r.json()["status"]) == (200, "AUTHOR_APPROVED")

    world.current = world.handler
    r = await _sign_off(client, world, second["id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SIGNED_OFF"
    assert r.json()["override_reason"] is None
    [ev] = await _events(db_session, events.PROOF_SIGNED_OFF)
    assert ev.payload == {"proof_id": second["id"], "file_id": second["galley_file_id"]}
    assert len(await _events(db_session, events.PROOF_REQUESTED)) == 2
    assert len(await _events(db_session, events.PROOF_CORRECTIONS_SENT)) == 1
    assert len(await _events(db_session, events.PROOF_APPROVED)) == 1
    # The state stays IN_PRODUCTION: publishing schedules it (domain-model decision 1)
    await db_session.refresh(world.m)
    assert world.m.editorial_state == "IN_PRODUCTION"
    # Signed off: no new proof for the same galley
    assert (await _request(client, world)).status_code == 409


async def test_answer_rules(in_production, client):
    world = in_production
    await _galley(client, world)
    proof = (await _request(client, world)).json()
    world.current = world.coauthor
    assert (await _answer(client, world, proof["id"], "approve")).status_code == 403
    world.current = world.author
    assert (await _answer(client, world, proof["id"], "corrections")).status_code == 422
    assert (
        await _answer(client, world, str(uuid.uuid4()), "approve")
    ).status_code == 404
    assert (await _answer(client, world, proof["id"], "approve")).status_code == 200
    assert (await _answer(client, world, proof["id"], "approve")).status_code == 409


async def test_sign_off_without_the_author(in_production, client, db_session):
    """Criterion 4: not before the author answers, except after 14 days with
    a reason."""
    world = in_production
    await _galley(client, world)
    proof = (await _request(client, world)).json()
    r = await _sign_off(client, world, proof["id"], "No answer")
    assert r.status_code == 409
    assert r.json()["detail"]["type"].endswith("/author-not-answered")

    await db_session.execute(
        update(Proof)
        .where(Proof.id == uuid.UUID(proof["id"]))
        .values(requested_at=NOW - timedelta(days=14, minutes=1))
    )
    await db_session.commit()
    assert (await _sign_off(client, world, proof["id"])).status_code == 422
    r = await _sign_off(client, world, proof["id"], "No answer in 14 days")
    assert r.status_code == 200, r.text
    assert r.json()["override_reason"] == "No answer in 14 days"
    assert r.json()["status"] == "SIGNED_OFF"


async def test_sign_off_is_for_production_staff(in_production, client):
    world = in_production
    await _galley(client, world)
    proof = (await _request(client, world)).json()
    world.current = world.author
    await _answer(client, world, proof["id"], "approve")
    for who, code in (("author", 404), ("manager", 403)):
        world.current = getattr(world, who)
        assert (await _sign_off(client, world, proof["id"])).status_code == code


async def test_reviewers_never_reach_production_files(
    in_production, client, db_session
):
    """Criterion 5, for the files (the production view is T5)."""
    world = in_production
    await _send_round_and_galley(client, world, db_session)
    rnd = ReviewRound(
        manuscript_id=world.m.id,
        version_id=world.v2.id,
        number=1,
        blind_mode="DOUBLE_BLIND",
        started_at=NOW,
    )
    db_session.add(rnd)
    await db_session.flush()
    db_session.add(
        ReviewAssignment(
            round_id=rnd.id,
            invited_email=world.outsider.email,
            invited_name="Reviewer",
            user_id=world.outsider.id,
            status="SUBMITTED",
            invited_at=NOW,
        )
    )
    await db_session.commit()
    files = (
        await db_session.execute(
            select(File).where(
                File.manuscript_id == world.m.id,
                File.stage.in_([FileStage.COPYEDIT, FileStage.GALLEY]),
            )
        )
    ).scalars()
    world.current = world.outsider
    found = list(files)
    assert {f.stage for f in found} == {FileStage.COPYEDIT, FileStage.GALLEY}
    for f in found:
        r = await client.get(f"/files/{f.id}/download")
        assert r.status_code == 404, f.stage


async def _send_round_and_galley(client, world, db_session):
    world.m.editorial_state = "ACCEPTED"
    await db_session.commit()
    await _send(client, world)
    world.current = world.author
    await client.post(_url(world, "copyedit-rounds/1/approve"))
    world.current = world.handler
    assert (await _galley(client, world)).status_code == 201
