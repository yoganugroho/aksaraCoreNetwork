import logging
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../../.env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    debug: bool = False
    app_name: str = "Aksara Core Network API"
    api_version: str = "1.1.0"

    # Database
    database_url: str
    database_url_sync: str = ""  # Used by Alembic

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Object Storage
    storage_endpoint: str = "http://localhost:9000"
    # Where the API and worker themselves read and write files. Empty = the
    # endpoint above, which must be the address browsers can open.
    storage_internal_endpoint: str = ""
    storage_access_key: str = "acnetwork-dev-key"
    storage_secret_key: str = "acnetwork-dev-secret-change-me"
    storage_bucket: str = "manuscripts"
    storage_use_ssl: bool = False

    # Authentication
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    # Session cookies carry the Secure flag (sent over HTTPS only). Kept apart
    # from DEBUG so turning DEBUG on never weakens sessions. Set false only for
    # dev over plain HTTP on a non-localhost address.
    cookie_secure: bool = True

    # Encryption (for AI API keys at rest)
    encryption_key: str = ""

    # AI provider base_url hosts ("host" or "host:port") exempt from the
    # https and public-address checks, e.g. an internal Ollama container.
    ai_base_url_allowlist: list[str] = []

    # Email (SMTP). Empty smtp_host = email disabled; in-app notifications
    # still work.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    # Hosts allowed to use smtp_security="none" when debug is off, e.g. a
    # mail relay on the internal Docker network.
    smtp_insecure_allowlist: list[str] = []
    mail_from: str = ""
    mail_from_name: str = "Aksara Core Network"
    # Base for every link in an email
    public_web_url: str = "http://localhost:3001"

    # CORS
    cors_origins: list[str] = ["http://localhost:3001"]

    # Feature Flags
    feature_ai_reviewer: bool = True
    feature_byok: bool = True
    feature_local_llm: bool = False
    feature_orcid_auth: bool = False
    feature_jats_export: bool = False
    feature_doi_registration: bool = False
    feature_oai_pmh: bool = True
    # OAI-PMH Identify (tasks/indexing X6). The admin email falls back to
    # mail_from, then to admin@ the PUBLIC_WEB_URL host.
    oai_repository_name: str = "Aksara Core Network"
    oai_admin_email: str = ""
    # Crossref deposits (tasks/indexing X11). The test system by default;
    # https://doi.crossref.org registers real DOIs.
    crossref_base_url: str = "https://test.crossref.org"
    # DOAJ article push (X12). DOAJ has no test system; the toggle is per
    # journal and off by default.
    doaj_base_url: str = "https://doaj.org"
    feature_ojs_importer: bool = False
    feature_analytics: bool = False
    feature_white_label: bool = False
    # The ARN reviewer pool connection (SPEC-pool-connector). Off: every pool
    # route, the webhook included, is 404.
    feature_reviewer_pool: bool = False
    # Public demo instances only (docs/design/demo-mode.md); NEVER on a real
    # deployment. demo_auto_reset adds a nightly wipe and reseed.
    feature_demo_mode: bool = False
    demo_auto_reset: bool = False
    # The demo's reviewer pool (with feature_reviewer_pool): the seed connects
    # the sample journal with these, and visitors can't change the connection.
    demo_arn_base_url: str = ""
    demo_arn_key: str = ""
    demo_arn_webhook_secret: str = ""

    # ORCID linking (SPEC-identity R4; used only with feature_orcid_auth).
    # The secret is only sent server to server, in the code exchange.
    orcid_client_id: str = ""
    orcid_client_secret: str = ""
    # The API's /auth/orcid/callback, exactly as registered with ORCID
    orcid_redirect_uri: str = "http://localhost:8000/auth/orcid/callback"
    # https://orcid.org in production
    orcid_base_url: str = "https://sandbox.orcid.org"

    # ROR organisation lookup (SPEC-submissions decision 3). Fixed here, never
    # taken from a request; only the typed query is sent.
    ror_api_url: str = "https://api.ror.org/v2/organizations"

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)

    @model_validator(mode="after")
    def _check_keys(self) -> "Settings":
        """Outside debug, refuse keys an attacker could know or that can't work:
        the placeholders from .env.example (public with the repo), a short
        SECRET_KEY (JWTs signed with it could be forged), and an
        ENCRYPTION_KEY that isn't a Fernet key (stored secrets would fail)."""
        if self.debug:
            return self
        if len(self.secret_key) < 32 or self.secret_key.startswith("CHANGE_ME"):
            raise ValueError(
                "SECRET_KEY must be at least 32 characters and not the "
                "placeholder from .env.example: openssl rand -hex 32"
            )
        from cryptography.fernet import Fernet

        try:
            Fernet(self.encryption_key.encode())
        except ValueError as exc:
            raise ValueError(
                "ENCRYPTION_KEY must be a Fernet key: python -c "
                '"from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"'
            ) from exc
        return self

    @model_validator(mode="after")
    def _check_email(self) -> "Settings":
        if not self.smtp_host:
            logger.warning("SMTP_HOST is not set: email is disabled.")
            return self
        if not self.mail_from:
            raise ValueError("MAIL_FROM is required when SMTP_HOST is set.")
        if (
            self.smtp_security == "none"
            and not self.debug
            and self.smtp_host not in self.smtp_insecure_allowlist
        ):
            raise ValueError(
                "SMTP_SECURITY=none sends credentials and mail unencrypted. "
                "Use starttls or ssl, or add the host to SMTP_INSECURE_ALLOWLIST."
            )
        return self

    @model_validator(mode="after")
    def _check_demo(self) -> "Settings":
        """A public demo must never reach the outside world: no real DOIs and
        no ORCID (it would need the demo's redirect URI). The reviewer pool is
        allowed: its ARN connection comes from DEMO_ARN_* and is locked."""
        if not self.feature_demo_mode:
            return self
        clashes = [
            name
            for name, on in (
                (
                    "CROSSREF_BASE_URL=https://doi.crossref.org",
                    self.crossref_base_url.rstrip("/") == "https://doi.crossref.org",
                ),
                ("FEATURE_DOI_REGISTRATION", self.feature_doi_registration),
                ("FEATURE_ORCID_AUTH", self.feature_orcid_auth),
            )
            if on
        ]
        if clashes:
            raise ValueError(
                "FEATURE_DEMO_MODE can't be combined with " + ", ".join(clashes)
            )
        logger.warning(
            "FEATURE_DEMO_MODE is on: anyone can sign in as a demo admin. "
            "Public demo instances only."
        )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings: Settings = get_settings()
