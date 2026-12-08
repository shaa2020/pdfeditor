"""Apply Alembic migrations at startup (AUTO_MIGRATE=true), safe with many instances."""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core.database import engine

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
LOCK_ID = 0x646F6366  # arbitrary constant for pg_advisory_xact_lock


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    return cfg


def upgrade_if_needed() -> None:
    cfg = _config()
    head = ScriptDirectory.from_config(cfg).get_current_head()
    with engine.connect() as conn:
        if MigrationContext.configure(conn).get_current_revision() == head:
            return
    # One transaction holding an advisory lock: concurrent cold starts wait, then
    # see the schema is current. Transaction-scoped locks also work through
    # transaction-mode connection poolers.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
        if MigrationContext.configure(conn).get_current_revision() == head:
            return
        log.info("Applying database migrations up to %s", head)
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
