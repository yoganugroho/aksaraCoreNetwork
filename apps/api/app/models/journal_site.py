"""
Public site content of a journal (SPEC-journal-setup R8, R9): branding images
and the editorial board. Separate from manuscript files: these are public by
design and follow none of the SPEC-files access rules.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Enum, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AssetKind(str, enum.Enum):
    LOGO = "LOGO"
    COVER = "COVER"
    BOARD_PHOTO = "BOARD_PHOTO"
    INDEXER_LOGO = "INDEXER_LOGO"


class JournalAsset(Base):
    """An image uploaded by the journal manager, stored re-encoded as WebP."""

    __tablename__ = "journal_assets"
    __table_args__ = (
        # One current logo and one cover per journal; board photos are many.
        Index(
            "uq_journal_assets_single_kind",
            "journal_id",
            "kind",
            unique=True,
            postgresql_where=text("kind IN ('LOGO', 'COVER')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[AssetKind] = mapped_column(
        Enum(AssetKind, native_enum=False, length=20), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(50), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class JournalBoardMember(Base):
    """
    One entry of the public editorial board. Typed by the manager: boards
    list people who may have no account, so this is not a membership.
    """

    __tablename__ = "journal_board_members"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    affiliation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    orcid_ref: Mapped[str | None] = mapped_column(String(19), nullable=True)
    photo_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class JournalIndexer(Base):
    """
    One "Indexed in" badge of the public site: a service that indexes the
    journal (DOAJ, Scopus, SINTA...), typed by the manager, linking to the
    journal's profile there.
    """

    __tablename__ = "journal_indexers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    logo_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Live badge image hotlinked from an allowlisted provider (SCImago, openJR)
    badge_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
