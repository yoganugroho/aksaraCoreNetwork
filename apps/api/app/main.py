import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.ai_gateway.policy import AIPolicyRefused
from app.core.config import settings
from app.core.dependencies import limiter
from app.events import load_modules
from app.routers import (
    ai_providers,
    ai_runs,
    apc_settings,
    auth,
    decisions,
    demo,
    deposits,
    domain_frameworks,
    editorial_workflow,
    events,
    files,
    indexing_settings,
    jats,
    jobs_stream,
    journal_ai_providers,
    journal_members,
    journal_settings,
    journal_setup,
    journal_site,
    journals,
    knowledge_base,
    language_packs,
    mail_settings,
    manuscripts,
    notifications,
    oai_pmh,
    ojs_import,
    orcid,
    peer_review,
    pool_connector,
    production,
    public_articles,
    public_journals,
    publisher,
    publishing,
    review_actions,
    reviewer_portal,
    sheet_import,
    submission_check,
    submission_drafts,
    submissions,
)


def create_app() -> FastAPI:
    load_modules()  # every module's event types and handlers
    app = FastAPI(
        title="Aksara Core Network API",
        description="AI-Native Journal Management System — Aksara Core Network",
        version="1.1.0",
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Security Headers Middleware
    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        return response

    # Rate Limiting
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # A refused AI call (SPEC-ai-gateway R2) is a 403 problem with the reason
    @app.exception_handler(AIPolicyRefused)
    async def ai_policy_refused_handler(request: Request, exc: AIPolicyRefused):
        return JSONResponse(
            status_code=403,
            content={
                "detail": {
                    "type": "https://aksara.science/errors/ai-policy-refused",
                    "title": "AI Call Refused",
                    "status": 403,
                    "detail": str(exc),
                    "reason": exc.reason,
                }
            },
        )

    # Global Exception Handler to obscure 500s
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logging.error(f"Unhandled exception: {exc}", exc_info=True)
        return JSONResponse(
            status_code=500, content={"detail": "Internal Server Error"}
        )

    # Routers
    app.include_router(auth.router, prefix="/auth", tags=["auth"])
    app.include_router(manuscripts.router, prefix="/manuscripts", tags=["manuscripts"])
    app.include_router(
        ai_providers.router, prefix="/ai-providers", tags=["ai-providers"]
    )
    app.include_router(journals.router)
    app.include_router(journal_members.router)
    app.include_router(notifications.router)
    app.include_router(notifications.admin_router)
    app.include_router(mail_settings.router)
    app.include_router(events.router)
    app.include_router(events.admin_router)
    app.include_router(files.router)
    app.include_router(journal_setup.router)
    app.include_router(journal_settings.router)
    app.include_router(journal_site.router)
    app.include_router(public_journals.router)
    app.include_router(public_journals.domains_router)
    app.include_router(publisher.router)
    app.include_router(journal_ai_providers.router)
    app.include_router(orcid.router)
    app.include_router(demo.router)
    app.include_router(pool_connector.router)
    app.include_router(submissions.ror_router)
    app.include_router(submissions.router)
    app.include_router(peer_review.router)
    app.include_router(decisions.router)
    app.include_router(production.router)
    app.include_router(production.queue_router)
    app.include_router(publishing.router)
    app.include_router(public_articles.router)
    app.include_router(indexing_settings.router)
    app.include_router(apc_settings.router)
    app.include_router(ojs_import.router)
    app.include_router(sheet_import.router)
    app.include_router(language_packs.admin_router)
    app.include_router(language_packs.public_router)
    app.include_router(deposits.router)
    app.include_router(oai_pmh.router)
    app.include_router(jats.router)
    app.include_router(reviewer_portal.router)
    app.include_router(submission_drafts.router)
    app.include_router(editorial_workflow.router)
    app.include_router(submission_check.router)
    app.include_router(ai_runs.journal_router)
    app.include_router(ai_runs.manuscript_router)
    app.include_router(ai_runs.mine_router)

    # ReviewerIntel routers
    app.include_router(jobs_stream.router, prefix="/jobs", tags=["review-jobs"])
    app.include_router(knowledge_base.router, prefix="/kb", tags=["knowledge-base"])
    app.include_router(
        review_actions.router, prefix="/review-actions", tags=["review-actions"]
    )
    app.include_router(
        domain_frameworks.router,
        prefix="/domain-frameworks",
        tags=["domain-frameworks"],
    )

    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "version": "1.1.0"}

    return app


app = create_app()
