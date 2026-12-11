"""
production event types (SPEC-production R5). Ids only; notes stay in the
production tables. The editorial-workflow rows for production don't emit, so
these are the events of each action.

Imported by `app.events` while editorial-workflow is still loading, so the
names are spelled out here (the same as the constants in
`editorial_workflow.transitions`, which a test checks).
"""

from app.events.registry import UUID, register_event_type

COPYEDIT_SENT = "production.copyedit.sent"
COPYEDIT_SKIPPED = "production.copyedit.skipped"
COPYEDIT_APPROVED = "production.copyedit.approved"
COPYEDIT_CHANGES_REQUESTED = "production.copyedit.changes_requested"

GALLEY_UPLOADED = "production.galley.uploaded"
PROOF_REQUESTED = "production.proof.requested"
PROOF_APPROVED = "production.proof.approved"
PROOF_CORRECTIONS_SENT = "production.proof.corrections_sent"
# What `publishing` waits for: the galley in `file_id` is ready (R4)
PROOF_SIGNED_OFF = "production.proof.signed_off"

for _name in (COPYEDIT_SENT, COPYEDIT_APPROVED, COPYEDIT_CHANGES_REQUESTED):
    register_event_type(_name, {"round_id": UUID}, author_visible=True)
register_event_type(COPYEDIT_SKIPPED, {}, author_visible=True)
register_event_type(GALLEY_UPLOADED, {"file_id": UUID}, author_visible=True)
for _name in (PROOF_REQUESTED, PROOF_APPROVED, PROOF_CORRECTIONS_SENT):
    register_event_type(_name, {"proof_id": UUID}, author_visible=True)
register_event_type(
    PROOF_SIGNED_OFF, {"proof_id": UUID, "file_id": UUID}, author_visible=True
)
