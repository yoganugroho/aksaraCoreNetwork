"""
Notification types and email rendering (SPEC-notifications R3/R7).

Every message is a registered NotificationType with three templates in
app/templates/email/: <type>.subject.txt, <type>.txt and <type>.html.
Later modules add their own types here.
"""

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jinja2

from app.core.config import settings

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates" / "email"
LINK_PLACEHOLDER = "[link]"


class NotificationType(str, enum.Enum):
    SYSTEM_TEST_EMAIL = "system.test_email"
    IDENTITY_PASSWORD_RESET = "identity.password_reset"
    IDENTITY_PASSWORD_CHANGED = "identity.password_changed"
    IDENTITY_EMAIL_VERIFICATION = "identity.email_verification"
    SUBMISSIONS_RECEIPT = "submissions.receipt"
    SUBMISSIONS_NEW_SUBMISSION = "submissions.new_submission"
    SUBMISSIONS_COAUTHOR_REQUEST = "submissions.coauthor_request"
    SUBMISSIONS_COAUTHOR_DECLINED = "submissions.coauthor_declined"
    PEER_REVIEW_ROUND_CLOSED = "peer_review.round_closed"
    PEER_REVIEW_ENOUGH_REVIEWS = "peer_review.enough_reviews"
    PEER_REVIEW_INVITATION = "peer_review.invitation"
    PEER_REVIEW_REVIEW_SUBMITTED = "peer_review.review_submitted"
    PEER_REVIEW_INVITATION_REMINDER = "peer_review.invitation_reminder"
    PEER_REVIEW_INVITATION_EXPIRED = "peer_review.invitation_expired"
    PEER_REVIEW_REVIEW_REMINDER = "peer_review.review_reminder"
    PEER_REVIEW_REVIEW_OVERDUE = "peer_review.review_overdue"
    EDITORIAL_WORKFLOW_EDITOR_ASSIGNED = "editorial_workflow.editor_assigned"
    EDITORIAL_WORKFLOW_DESK_REJECTED = "editorial_workflow.desk_rejected"
    EDITORIAL_WORKFLOW_RETURNED = "editorial_workflow.returned"
    DECISIONS_RECOMMENDATION = "decisions.recommendation"
    DECISIONS_DECISION = "decisions.decision"
    DECISIONS_OUTCOME = "decisions.outcome"
    PRODUCTION_COPYEDIT_SENT = "production.copyedit_sent"
    PRODUCTION_COPYEDIT_ANSWERED = "production.copyedit_answered"
    PRODUCTION_PROOF_REQUESTED = "production.proof_requested"
    PRODUCTION_PROOF_ANSWERED = "production.proof_answered"
    PRODUCTION_AUTHOR_REMINDER = "production.author_reminder"


@dataclass(frozen=True)
class TypeSpec:
    # False = in-app only (stored, shown in the bell, never emailed)
    sends_email: bool
    # Renders every template; the registry test uses it.
    example_context: Mapping[str, Any]
    # Context keys holding token URLs. They're replaced by [link] in the
    # copy stored in notifications.body_text, so raw tokens never hit the DB.
    link_keys: frozenset[str] = field(default_factory=frozenset)
    # Sent to invitees or reviewers: listed in app/peer_review/registry.py and
    # checked by the anonymity suite (SPEC-peer-review R6).
    reviewer_facing: bool = False


REGISTRY: dict[NotificationType, TypeSpec] = {
    NotificationType.SYSTEM_TEST_EMAIL: TypeSpec(
        sends_email=True,
        example_context={"name": "Ada Lovelace"},
    ),
    NotificationType.IDENTITY_PASSWORD_RESET: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "reset_url": "https://example.org/reset-password?token=abc",
        },
        link_keys=frozenset({"reset_url"}),
    ),
    NotificationType.IDENTITY_PASSWORD_CHANGED: TypeSpec(
        sends_email=True,
        example_context={"name": "Ada Lovelace"},
    ),
    NotificationType.IDENTITY_EMAIL_VERIFICATION: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "verify_url": "https://example.org/verify-email?token=abc",
        },
        link_keys=frozenset({"verify_url"}),
    ),
    # SPEC-submissions R7: to the submitter and linked co-authors, and to
    # the journal's editors-in-chief and managers.
    NotificationType.SUBMISSIONS_RECEIPT: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "version_number": 1,
        },
    ),
    NotificationType.SUBMISSIONS_NEW_SUBMISSION: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Grace Hopper",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "version_number": 1,
        },
    ),
    # SPEC-submissions R5: a co-author is asked to confirm; the submitter is
    # told when one declines or a link expires.
    NotificationType.SUBMISSIONS_COAUTHOR_REQUEST: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Charles Babbage",
            "submitter_name": "Ada Lovelace",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "confirm_url": "https://example.org/confirm-authorship?token=abc",
        },
        link_keys=frozenset({"confirm_url"}),
    ),
    NotificationType.SUBMISSIONS_COAUTHOR_DECLINED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "coauthor_name": "Charles Babbage",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "reason": "I did not work on this paper.",
        },
    ),
    # SPEC-peer-review R1. Reviewer-facing: no author or title fields (leak path 5).
    NotificationType.PEER_REVIEW_ROUND_CLOSED: TypeSpec(
        sends_email=True,
        reviewer_facing=True,
        example_context={"name": "Grace Hopper", "journal_name": "Journal of Ecology"},
    ),
    # SPEC-peer-review R2. Invitee fields only (leak path 5): no authors.
    NotificationType.PEER_REVIEW_INVITATION: TypeSpec(
        sends_email=True,
        reviewer_facing=True,
        example_context={
            "name": "Grace Hopper",
            "journal_name": "Journal of Ecology",
            "title": "On the Analytical Engine",
            "review_days": 21,
            "editor_message": "Your work on compilers makes you the ideal reviewer.",
            "respond_url": "https://example.org/review-invitation?token=abc",
        },
        link_keys=frozenset({"respond_url"}),
    ),
    NotificationType.PEER_REVIEW_REVIEW_SUBMITTED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
        },
    ),
    # SPEC-peer-review R3. The reviewer-facing ones carry no title or authors.
    NotificationType.PEER_REVIEW_INVITATION_REMINDER: TypeSpec(
        sends_email=True,
        reviewer_facing=True,
        example_context={
            "name": "Grace Hopper",
            "journal_name": "Journal of Ecology",
            "respond_by": "2026-11-23",
            "respond_url": "https://example.org/review-invitation?token=abc",
        },
        link_keys=frozenset({"respond_url"}),
    ),
    NotificationType.PEER_REVIEW_INVITATION_EXPIRED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "number": "ECO-0042",
            "reviewer_name": "Grace Hopper",
        },
    ),
    NotificationType.PEER_REVIEW_REVIEW_REMINDER: TypeSpec(
        sends_email=True,
        reviewer_facing=True,
        example_context={
            "name": "Grace Hopper",
            "journal_name": "Journal of Ecology",
            "due_date": "2026-12-07",
            "overdue": False,
        },
    ),
    NotificationType.PEER_REVIEW_REVIEW_OVERDUE: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "number": "ECO-0042",
            "reviewer_name": "Grace Hopper",
            "due_date": "2026-12-07",
        },
    ),
    NotificationType.PEER_REVIEW_ENOUGH_REVIEWS: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "reviews": 2,
        },
    ),
    # SPEC-editorial-workflow R2: to the editor just assigned.
    NotificationType.EDITORIAL_WORKFLOW_EDITOR_ASSIGNED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Grace Hopper",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "is_lead": True,
        },
    ),
    # SPEC-editorial-workflow R4: the editor's message as sent, to the
    # submitter and the corresponding author.
    NotificationType.EDITORIAL_WORKFLOW_DESK_REJECTED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "body": "Dear Ada Lovelace,\n\nThank you for submitting <ECO-0042>.",
        },
    ),
    NotificationType.EDITORIAL_WORKFLOW_RETURNED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "body": "Dear Ada Lovelace,\n\nThank you for submitting <ECO-0042>.",
        },
    ),
    # SPEC-decisions R1: a handling editor's recommendation, to the EIC.
    NotificationType.DECISIONS_RECOMMENDATION: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "editor_name": "Grace Hopper",
            "recommendation": "Accept",
        },
    ),
    # SPEC-decisions R4: the letter as sent, to the submitter and the
    # corresponding author.
    NotificationType.DECISIONS_DECISION: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "title": "On the Analytical Engine",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0042",
            "decision": "Major revision",
            "body": "Dear Ada Lovelace,\n\nReviewer 1:\n<Add controls.>",
            "attachments": 2,
        },
    ),
    # SPEC-decisions R4: the outcome only, to those who reviewed in the
    # deciding round. Reviewer-facing: no author and no review text.
    NotificationType.DECISIONS_OUTCOME: TypeSpec(
        sends_email=True,
        reviewer_facing=True,
        example_context={
            "name": "Grace Hopper",
            "journal_name": "Journal of Ecology",
            "title": "On the Analytical Engine",
            "decision": "Major revision",
        },
    ),
    # Production (SPEC-production R5): authors and editors only, never reviewers
    NotificationType.PRODUCTION_COPYEDIT_SENT: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0007",
            "title": "On the Analytical Engine",
        },
    ),
    NotificationType.PRODUCTION_COPYEDIT_ANSWERED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0007",
            "title": "On the Analytical Engine",
            "answer": "asked for changes",
        },
    ),
    NotificationType.PRODUCTION_PROOF_REQUESTED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0007",
            "title": "On the Analytical Engine",
        },
    ),
    NotificationType.PRODUCTION_PROOF_ANSWERED: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0007",
            "title": "On the Analytical Engine",
            "answer": "approved the proof",
        },
    ),
    NotificationType.PRODUCTION_AUTHOR_REMINDER: TypeSpec(
        sends_email=True,
        example_context={
            "name": "Ada Lovelace",
            "journal_name": "Journal of Ecology",
            "number": "ECO-0007",
            "title": "On the Analytical Engine",
            "what": "copyedited file",
        },
    ),
}


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


def _env(autoescape: bool) -> jinja2.Environment:
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATE_DIR),
        autoescape=autoescape,
        # A missing context value fails notify() rather than sending a blank.
        undefined=jinja2.StrictUndefined,
        keep_trailing_newline=True,
    )


_TEXT_ENV = _env(autoescape=False)
_HTML_ENV = _env(autoescape=True)


def render(
    ntype: NotificationType,
    context: Mapping[str, Any],
    *,
    redact_links: bool = False,
) -> RenderedEmail:
    """Render subject, text and HTML. redact_links=True gives the stored copy."""
    ctx = {
        "site_name": settings.mail_from_name,
        "public_web_url": settings.public_web_url,
    }
    ctx.update(context)
    if redact_links:
        ctx.update(dict.fromkeys(REGISTRY[ntype].link_keys, LINK_PLACEHOLDER))

    name = ntype.value
    subject = _TEXT_ENV.get_template(f"{name}.subject.txt").render(ctx)
    return RenderedEmail(
        subject=" ".join(subject.split()),
        text=_TEXT_ENV.get_template(f"{name}.txt").render(ctx),
        html=_HTML_ENV.get_template(f"{name}.html").render(ctx),
    )
