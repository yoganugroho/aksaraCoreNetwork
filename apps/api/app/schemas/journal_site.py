"""Public site branding, editorial board and indexing badges (SPEC-journal-setup R8, R9)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.journal import SiteFont, SiteTemplate
from app.models.journal_site import AssetKind


class PublicImage(BaseModel):
    """`url` is a path on the API; the web app prefixes the API's address."""

    url: str
    width: int
    height: int


class PublicSite(BaseModel):
    template: SiteTemplate
    font: SiteFont
    accent: str | None
    logo: PublicImage | None
    cover: PublicImage | None


class PublicBoardMember(BaseModel):
    name: str
    title: str | None
    affiliation: str | None
    orcid_ref: str | None
    photo: PublicImage | None


class PublicIndexer(BaseModel):
    """An "Indexed in" badge: the logo links to the journal's profile there."""

    name: str
    url: str
    logo: PublicImage | None
    badge_url: str | None = None


class AssetRead(PublicImage):
    id: UUID
    kind: AssetKind


class BoardMemberRead(PublicBoardMember):
    id: UUID
    photo_asset_id: UUID | None
    position: int


class BoardMemberWrite(BaseModel):
    """Create or replace one board entry. Checked by the site service."""

    name: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=120)
    affiliation: str | None = Field(default=None, max_length=255)
    orcid_ref: str | None = None
    photo_asset_id: UUID | None = None

    model_config = ConfigDict(extra="forbid")


class IndexerRead(PublicIndexer):
    id: UUID
    logo_asset_id: UUID | None
    position: int


class IndexerWrite(BaseModel):
    """Create or replace one indexing badge. Checked by the site service."""

    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=500)
    logo_asset_id: UUID | None = None
    badge_url: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")


class BoardOrder(BaseModel):
    """Every board entry id, in the new order."""

    ids: list[UUID]


class SiteRead(BaseModel):
    """What the dashboard's Public site page shows besides the settings fields."""

    logo: AssetRead | None
    cover: AssetRead | None
    board: list[BoardMemberRead]
    indexers: list[IndexerRead]
