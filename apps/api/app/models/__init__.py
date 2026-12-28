"""Models package — import all models here so Alembic autogenerate can find them."""

from app.models.action_token import ActionToken
from app.models.ai_job import AIJob, AIJobStatus, AIJobType
from app.models.ai_provider_config import AIProviderConfig
from app.models.ai_run import AIRun, AIRunStatus, Audience, Disposition, KeySource
from app.models.base import Base
from app.models.contributor import Confirmation, Contributor, ContributorAffiliation
from app.models.decision import Decision
from app.models.deposit_attempt import DepositAttempt
from app.models.desk_message import DeskMessage
from app.models.domain_event import ActorType, DomainEvent, EventOutbox, OutboxStatus
from app.models.domain_framework import DomainCriterion, DomainFramework
from app.models.editor_assignment import EditorAssignment
from app.models.file import AnonStatus, File, FileComponent, FileStage
from app.models.journal import Journal
from app.models.journal_apc_settings import JournalApcSettings
from app.models.journal_indexing_settings import JournalIndexingSettings
from app.models.journal_membership import JournalMembership, RoleEnum
from app.models.journal_site import (
    AssetKind,
    JournalAsset,
    JournalBoardMember,
    JournalIndexer,
)
from app.models.language_pack import LanguagePack
from app.models.mail_settings import MailSettings
from app.models.manuscript import EditorialState, Manuscript, ManuscriptStatus
from app.models.manuscript_section import ManuscriptSection
from app.models.manuscript_text import ManuscriptText
from app.models.manuscript_version import ManuscriptVersion
from app.models.notification import EmailStatus, Notification
from app.models.ojs_import import ImportItem, ImportRun
from app.models.pool import (
    ConnectionStatus,
    JournalPoolConnection,
    PoolEventSeen,
    PoolJob,
    PoolJobStatus,
    PoolSettings,
)
from app.models.production import CopyeditRound, CopyeditSkip, Proof
from app.models.publisher import HomePage, PublisherProfile
from app.models.publishing import (
    Article,
    ArticleContributor,
    ArticleContributorAffiliation,
    ArticleGalley,
    ArticleReference,
    ArticleText,
    Issue,
)
from app.models.queued_task import QueuedTask
from app.models.review import Review
from app.models.review_assignment import AssignmentStatus, ReviewAssignment
from app.models.review_comment import ReviewComment
from app.models.review_round import ReviewerAlias, ReviewRound
from app.models.reviewer_action import ReviewerAction
from app.models.reviewer_knowledge_base import (
    ReviewerKB,
    ReviewerKBChunk,
    ReviewerKnowledgeBase,
    ReviewerKnowledgeBaseChunk,
)
from app.models.reviewer_memory import ReviewerMemory
from app.models.reviewer_suggestion import ReviewerSuggestion, SuggestionKind
from app.models.submission_check_review import SubmissionCheckReview
from app.models.submission_counter import SubmissionCounter
from app.models.user import User

__all__ = [
    "Base",
    "Journal",
    "JournalIndexingSettings",
    "JournalApcSettings",
    "User",
    "JournalMembership",
    "JournalAsset",
    "JournalBoardMember",
    "JournalIndexer",
    "AssetKind",
    "RoleEnum",
    "Manuscript",
    "ManuscriptStatus",
    "EditorialState",
    "ManuscriptText",
    "Contributor",
    "ContributorAffiliation",
    "Confirmation",
    "ReviewerSuggestion",
    "SuggestionKind",
    "SubmissionCounter",
    "EditorAssignment",
    "DeskMessage",
    "Decision",
    "DepositAttempt",
    "ImportRun",
    "ImportItem",
    "LanguagePack",
    "MailSettings",
    "SubmissionCheckReview",
    "AIJob",
    "AIJobType",
    "AIJobStatus",
    "AIProviderConfig",
    "ManuscriptSection",
    "ReviewComment",
    "ReviewRound",
    "ReviewerAlias",
    "ReviewAssignment",
    "AssignmentStatus",
    "Review",
    "ReviewerAction",
    "ReviewerKnowledgeBase",
    "ReviewerKnowledgeBaseChunk",
    "ReviewerKB",
    "ReviewerKBChunk",
    "DomainFramework",
    "DomainCriterion",
    "ReviewerMemory",
    "Notification",
    "CopyeditRound",
    "CopyeditSkip",
    "Proof",
    "Article",
    "ArticleContributor",
    "ArticleContributorAffiliation",
    "ArticleGalley",
    "ArticleReference",
    "ArticleText",
    "Issue",
    "EmailStatus",
    "ActionToken",
    "DomainEvent",
    "EventOutbox",
    "ActorType",
    "OutboxStatus",
    "File",
    "FileStage",
    "FileComponent",
    "AnonStatus",
    "ManuscriptVersion",
    "AIRun",
    "AIRunStatus",
    "Audience",
    "Disposition",
    "KeySource",
    "PoolSettings",
    "PublisherProfile",
    "QueuedTask",
    "HomePage",
    "JournalPoolConnection",
    "ConnectionStatus",
    "PoolJob",
    "PoolJobStatus",
    "PoolEventSeen",
]
