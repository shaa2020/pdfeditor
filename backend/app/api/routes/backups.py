"""Nightly database backup, run by the Vercel schedule "nightly-backup" (see vercel.json).

The route is reachable from the internet, so every call must carry the CRON_SECRET that Vercel
sends with scheduled requests; without that secret configured, the route is switched off. Backups
cover every workspace, so they are never downloadable through the app: they are kept in the private
storage bucket under backups/ (the newest 14) and restored with scripts/restore_backup.py.
"""

import hmac
import logging

from fastapi import APIRouter, Header, HTTPException, status

from app.core.config import get_settings
from app.core.database import engine
from app.services.backup import run_backup
from app.services.storage import get_storage

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/internal/backup", include_in_schema=False)
def nightly_backup(authorization: str | None = Header(default=None)):
    secret = get_settings().cron_secret
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Backups are not configured.")
    if not authorization or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authorised.")
    try:
        with engine.connect() as conn:
            summary = run_backup(conn, get_storage())
    except Exception:
        logger.exception("Nightly backup failed")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Backup failed; see the logs.") from None
    return {"name": summary["name"], "size": summary["size"], "migration": summary["migration"],
            "rows": sum(summary["rows"].values())}
