"""journal-setup routes (SPEC-journal-setup R6)."""

from dataclasses import asdict

from fastapi import APIRouter

from app.core.dependencies import CurrentUser
from app.journal_setup import catalog
from app.schemas.journal_setup import Catalog
from app.services.ai_provider_service import SUPPORTED_PROVIDERS

router = APIRouter(prefix="/journal-setup", tags=["journal-setup"])


@router.get("/catalog", response_model=Catalog)
async def get_catalog(_user: CurrentUser) -> Catalog:
    """The lists the settings form chooses from; any signed-in user."""
    return Catalog(
        languages=[asdict(x) for x in catalog.LANGUAGES],
        licenses=[asdict(x) for x in catalog.LICENSES],
        assistants=[asdict(x) for x in catalog.ASSISTANTS],
        # The instance's providers; ai-gateway owns this list from M1-6.
        providers=sorted(SUPPORTED_PROVIDERS),
        required_to_open=list(catalog.REQUIRED_TO_OPEN),
    )
