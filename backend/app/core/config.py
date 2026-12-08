"""Application configuration loaded from environment variables (.env supported)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_SECRET = "change-me-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "PDF & Invoice Manager"
    environment: str = "development"

    # Database / queue
    database_url: str = "postgresql+psycopg://pdfapp:pdfapp@localhost:5432/pdfapp"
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

    @model_validator(mode="after")
    def _require_real_secret(self):
        if self.environment == "production" and (
                self.secret_key == DEFAULT_SECRET or len(self.secret_key) < 32):
            raise ValueError("SECRET_KEY must be set to a random value of at least 32 characters in production.")
        return self

    # Storage
    storage_backend: str = "local"
    storage_root: Path = Path("./storage")

    # Upload limits
    max_upload_mb: int = 25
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
