"""Database backups: a gzipped JSON copy of every table, and a restore into an empty database.

Supabase's Free plan keeps no backups, so the app makes its own (see the scheduled route in
app/api/routes/backups.py). A backup holds every table's rows as Postgres renders them in JSON,
plus the migration version; restore inserts them back with json_populate_recordset, so Postgres
itself converts every value to its column type. Login sessions and password-reset links are
short-lived security tokens and are left out. Uploaded PDF files live in object storage, not in
the database, and are not part of these backups.

Restore with scripts/restore_backup.py into an empty database migrated to the same version.
"""

from __future__ import annotations

import gzip
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.models.models import Base

logger = logging.getLogger(__name__)

FORMAT = "docuflow-backup"
FORMAT_VERSION = 1
SKIP_TABLES = {"user_sessions", "password_reset_tokens", "alembic_version"}
PREFIX = "backups/"
INDEX_KEY = PREFIX + "index.json"
KEEP = 14


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def export_database(conn: Connection) -> tuple[bytes, dict[str, Any]]:
    """Every table's rows as gzipped JSON, and a summary (name, migration, row counts)."""
    tables = [r[0] for r in conn.execute(text(
        "select table_name from information_schema.tables "
        "where table_schema = current_schema() and table_type = 'BASE TABLE' order by 1"))]
    created = datetime.now(timezone.utc)
    migration = conn.execute(text("select version_num from alembic_version")).scalar()
    head = {"format": FORMAT, "format_version": FORMAT_VERSION, "created_at": created.isoformat(),
            "migration": migration}
    # Each table's JSON is copied as Postgres writes it, never re-parsed: numbers keep every digit.
    parts, counts = [], {}
    for table in tables:
        if table in SKIP_TABLES:
            continue
        rows_json = conn.execute(text(f"select coalesce(json_agg(t), '[]'::json)::text from {_quote(table)} t")).scalar()
        counts[table] = conn.execute(text(f"select count(*) from {_quote(table)}")).scalar()
        parts.append(f"{json.dumps(table)}: {rows_json}")
    document = json.dumps(head, ensure_ascii=False)[:-1] + ', "tables": {' + ", ".join(parts) + "}}"
    body = gzip.compress(document.encode(), compresslevel=9)
    summary = {"name": f"docuflow-backup-{created:%Y%m%dT%H%M%SZ}.json.gz", "created_at": head["created_at"],
               "migration": migration, "size": len(body), "rows": counts}
    return body, summary


def load_backup(body: bytes) -> dict[str, Any]:
    # Decimals stay text ("2560.0000"), so no amount passes through a float; Postgres casts them on restore.
    data = json.loads(gzip.decompress(body), parse_float=str)
    if data.get("format") != FORMAT or data.get("format_version") != FORMAT_VERSION:
        raise ValueError("Not a DocuFlow backup file, or a newer format than this version can read.")
    return data


def restore_database(conn: Connection, data: dict[str, Any]) -> dict[str, int]:
    """Insert a backup's rows into an empty database at the same migration; returns rows per table."""
    current = conn.execute(text("select version_num from alembic_version")).scalar()
    if current != data["migration"]:
        raise ValueError(f"The database is at migration {current} but the backup is from {data['migration']}. "
                         f"Run 'alembic upgrade {data['migration']}' on an empty database first.")
    known = {t.name for t in Base.metadata.sorted_tables}
    unknown = set(data["tables"]) - known
    if unknown:
        raise ValueError(f"The backup has tables this version doesn't know: {', '.join(sorted(unknown))}.")
    for table in ("users", "companies", "documents", "invoices"):
        if conn.execute(text(f"select exists(select 1 from {_quote(table)})")).scalar():
            raise ValueError(f"Table {table} already has rows: restore only into a new, empty database.")
    # The migrations seed a few rows (the default workspace); the backup's own rows replace them.
    for table in reversed(Base.metadata.sorted_tables):  # children before parents
        if table.name in data["tables"]:
            conn.execute(text(f"delete from {_quote(table.name)}"))
    order = {t.name: i for i, t in enumerate(Base.metadata.sorted_tables)}
    # Links that point at a table restored later (workspaces.created_by_id -> users, while users
    # belong to a workspace) are inserted empty and filled in once every row exists.
    later = {t.name: [c.name for c in t.columns for fk in c.foreign_keys
                      if order.get(fk.column.table.name, -1) >= order[t.name] and c.nullable]
             for t in Base.metadata.sorted_tables}
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        rows = data["tables"].get(table.name)
        if not rows:
            continue
        name = _quote(table.name)
        cols = [c.name for c in table.columns]
        values = ", ".join("null" if c in later[table.name] else f"r.{_quote(c)}" for c in cols)
        conn.execute(text(f"insert into {name} ({', '.join(map(_quote, cols))}) select {values} "
                          f"from json_populate_recordset(null::{name}, cast(:rows as json)) r"),
                     {"rows": json.dumps(rows)})
        counts[table.name] = len(rows)
    for table in Base.metadata.sorted_tables:
        rows = data["tables"].get(table.name)
        if not rows or not later[table.name]:
            continue
        name = _quote(table.name)
        keys = [c.name for c in table.primary_key.columns]
        sets = ", ".join(f"{_quote(c)} = r.{_quote(c)}" for c in later[table.name])
        match = " and ".join(f"t.{_quote(k)} = r.{_quote(k)}" for k in keys)
        conn.execute(text(f"update {name} t set {sets} "
                          f"from json_populate_recordset(null::{name}, cast(:rows as json)) r where {match}"),
                     {"rows": json.dumps(rows)})
    return counts  # every key is a UUID, so there are no sequences to move past the restored rows


def run_backup(conn: Connection, storage) -> dict[str, Any]:
    """Make a backup, store it, and keep only the newest KEEP; returns the new backup's summary."""
    body, summary = export_database(conn)
    storage.save(PREFIX + summary["name"], body)
    index = list_backups(storage)
    index = [b for b in index if b["name"] != summary["name"]] + [summary]
    index.sort(key=lambda b: b["created_at"])
    for old in index[:-KEEP]:
        try:
            storage.delete(PREFIX + old["name"])
        except Exception:  # noqa: BLE001 - a file that is already gone is fine
            logger.warning("Could not delete old backup %s", old["name"])
    index = index[-KEEP:]
    # Storage never overwrites, so the index is replaced: if that fails, older backups are only
    # not rotated away, never lost.
    if storage.exists(INDEX_KEY):
        storage.delete(INDEX_KEY)
    storage.save(INDEX_KEY, json.dumps(index).encode())
    logger.info("Backup %s stored (%d bytes)", summary["name"], summary["size"])
    return summary


def list_backups(storage) -> list[dict[str, Any]]:
    try:
        return json.loads(storage.read(INDEX_KEY)) if storage.exists(INDEX_KEY) else []
    except Exception:  # noqa: BLE001 - an unreadable index starts afresh rather than blocking backups
        logger.warning("Backup index unreadable; starting a new one")
        return []
