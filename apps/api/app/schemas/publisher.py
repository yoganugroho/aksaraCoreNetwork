"""The publisher portal: what the public sees and what a super admin sets."""

from pydantic import BaseModel

from app.models.publisher import HomePage
from app.schemas.journal_site import PublicImage


class PortalJournal(BaseModel):
    name: str
    short_name: str
    description: str | None
    open_for_submissions: bool
    custom_domain: str | None
    logo: PublicImage | None


class JournalPublisher(BaseModel):
    """The install's publisher, as the footer of a journal's pages shows it."""

    name: str
    home_page: HomePage  # where the portal is: `/` or `/journals`
    logo: PublicImage | None


class PublisherRead(BaseModel):
    """GET/PATCH /admin/publisher; defaults when nothing was saved yet."""

    name: str | None
    about: str | None
    contact_email: str | None
    website_url: str | None
    address: str | None
    whatsapp: str | None  # digits with the country code, for wa.me
    accent: str | None
    home_page: HomePage
    logo: PublicImage | None
    cover: PublicImage | None


class PublicPublisher(PublisherRead):
    """GET /public/publisher: the portal, with every journal on the install."""

    journals: list[PortalJournal]


class PublisherUpdate(BaseModel):
    """Only the fields sent change; null clears one (home_page can't be null)."""

    name: str | None = None
    about: str | None = None
    contact_email: str | None = None
    website_url: str | None = None
    address: str | None = None
    whatsapp: str | None = None
    accent: str | None = None
    home_page: HomePage | None = None
