"""
pool-connector event types (SPEC-pool-connector R2, R6). Ids and values
only, staff-only (SPEC-events R1).
"""

from app.events.registry import INT, UUID, enum_of, register_event_type

JOB_POSTED = "pool_connector.job.posted"

register_event_type(
    JOB_POSTED,
    {"pool_job_id": UUID, "round_id": UUID, "fee_cents": INT, "deadline_days": INT},
)

# A reviewer applied on ARN, or accepted an invitation (R3): the round's
# applicant list has someone new
APPLICATION_RECEIVED = "pool_connector.application.received"

register_event_type(
    APPLICATION_RECEIVED,
    {"pool_job_id": UUID, "via": enum_of("application", "invitation")},
)

# One ARN message handled, by webhook or polling (R6)
MESSAGE_HANDLED = "pool_connector.message.handled"

register_event_type(
    MESSAGE_HANDLED,
    {
        "pool_job_id": UUID,
        "type": enum_of(
            "application.received",
            "job.funded",
            "job.expired",
            "job.cancelled",
            "payout.sent",
            "dispute.opened",
        ),
    },
)

# The editor confirmed a pool reviewer; the job awaits funding (R4)
JOB_CONFIRMED = "pool_connector.job.confirmed"
register_event_type(JOB_CONFIRMED, {"pool_job_id": UUID})

# ARN said the job is funded, but peer-review wouldn't invite the reviewer
INVITATION_FAILURE_REASONS = (
    "round-closed",
    "review-copy-not-released",
    "author-cannot-review",
    "already-invited",
    "no-email",
    "refused",
)
INVITATION_FAILED = "pool_connector.invitation.failed"
register_event_type(
    INVITATION_FAILED,
    {"pool_job_id": UUID, "reason": enum_of(*INVITATION_FAILURE_REASONS)},
)
