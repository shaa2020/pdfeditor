"""Application configuration loaded from environment variables (.env supported)."""

from functools import lru_cache
from pathlib import Path

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_SECRET = "change-me-in-production"

# Query parameters libpq/psycopg understand; providers sometimes append others
# (e.g. Supabase's "supa=base-pooler.x") that the driver would reject.
_PG_PARAMS = {"sslmode", "sslrootcert", "connect_timeout", "application_name", "options", "target_session_attrs"}


def normalize_database_url(url: str) -> str:
    """Accept postgres:// URLs from hosting providers and use the psycopg 3 driver."""
    if not url or url.startswith("sqlite"):
        return url
    parts = urlsplit(url)
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql", "postgresql+psycopg2"):
        scheme = "postgresql+psycopg"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in _PG_PARAMS])
    return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "PDF & Invoice Manager"
    # Sent by Vercel with scheduled requests; the nightly backup route refuses calls without it.
    cron_secret: str | None = None
    environment: str = "development"

    # Database / queue
    # DATABASE_URL, or POSTGRES_URL as provided by the Vercel/Supabase integration.
    database_url: str = Field(default="postgresql+psycopg://pdfapp:pdfapp@localhost:5432/pdfapp",
                              validation_alias=AliasChoices("DATABASE_URL", "POSTGRES_URL"))
    # Run "alembic upgrade head" when the API starts (used on serverless hosts).
    auto_migrate: bool = False
    redis_url: str = "redis://localhost:6379/0"
    # "celery" -> jobs are dispatched to Celery workers; "inline" -> processed in a
    # thread pool inside the API process (handy for local development).
    task_backend: str = "inline"

    # Security
    secret_key: str = Field(default=DEFAULT_SECRET, min_length=16)
    session_ttl_hours: int = 12
    session_cookie_name: str = "pdfapp_session"
    cookie_secure: bool = False
    allow_registration: bool = False  # the very first user can always register (becomes admin)
    cors_origins: list[str] = ["http://localhost:3000"]

    # Transactional email (sent over HTTPS so it also works on Vercel functions).
    resend_api_key: str | None = None
    email_from: str | None = None
    # Public address of the web app, used in password reset links, e.g. https://app.example.com
    app_url: str | None = None
    # Optional RFC 3161 time-stamping service for sealed invoices (e.g. a qualified TSA). Off when empty.
    seal_tsa_url: str | None = None
    password_reset_ttl_minutes: int = 60

    @model_validator(mode="after")
    def _require_real_secret(self):
        self.database_url = normalize_database_url(self.database_url)
        if self.environment == "production" and (
                self.secret_key == DEFAULT_SECRET or len(self.secret_key) < 32):
            raise ValueError("SECRET_KEY must be set to a random value of at least 32 characters in production.")
        return self

    # Storage
    storage_backend: str = "local"
    storage_root: Path = Path("./storage")
    # STORAGE_BACKEND=supabase: private Supabase Storage bucket via the service key.
    supabase_url: str | None = None
    supabase_service_key: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY"))
    supabase_bucket: str = "documents"

    # Upload limits
    max_upload_mb: int = 25
    max_direct_upload_mb: int = 50  # browser -> object storage uploads (Supabase)
    max_batch_files: int = 100
    max_pages_per_document: int = 500
    reject_pdf_javascript: bool = True

    # Editing safety
    review_match_threshold: int = 10  # more matches than this per doc -> flag for review
    min_font_scale: float = 0.75  # replacement text may shrink to 75% before being flagged

    # OCR
    ocr_language: str = "eng+nld"
    ocr_dpi: int = 300

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()



def public_app_url() -> str | None:
    """The app's public address for links in emails and PDFs. Never taken from a request, so a link
    can't be pointed at another site. Falls back to the first CORS origin."""
    s = get_settings()
    url = (s.app_url or (s.cors_origins[0] if s.cors_origins else "") or "").strip().rstrip("/")
    if url.startswith("https://") or url.startswith("http://localhost") or url.startswith("http://127.0.0.1"):
        return url
    return None
