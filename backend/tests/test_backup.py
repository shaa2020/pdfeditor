"""Database backups: export, the nightly route, rotation, and restore into an empty database."""

import gzip
import json

import pytest
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.database import engine
from app.services import backup
from app.services.storage import LocalStorage
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue


@pytest.fixture(autouse=True)
def alembic_version():
    """The test database is built with create_all; a migrated one also has alembic_version."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    with engine.begin() as conn:
        conn.execute(text("create table if not exists alembic_version (version_num varchar(32) primary key)"))
        conn.execute(text("delete from alembic_version"))
        conn.execute(text("insert into alembic_version values (:v)"), {"v": head})
    yield
    with engine.begin() as conn:
        conn.execute(text("drop table if exists alembic_version"))


def test_export_holds_every_table_except_login_tokens(client):
    company = _company(client, "Backup BV")
    _issue(client, _invoice(client, company, _customer(client, company), supply_date=None))
    with engine.connect() as conn:
        body, summary = backup.export_database(conn)
    data = backup.load_backup(body)
    assert data["format"] == "docuflow-backup" and data["migration"] == summary["migration"]
    assert {"users", "companies", "invoices", "invoice_line_items"} <= set(data["tables"])
    assert not {"user_sessions", "password_reset_tokens", "alembic_version"} & set(data["tables"])
    assert summary["rows"]["invoices"] == len(data["tables"]["invoices"]) >= 1
    # Amounts keep their exact decimal text, never passing through a float.
    assert json.loads(gzip.decompress(body))["tables"]["invoices"]
    assert all(isinstance(r["total"], str) for r in data["tables"]["invoices"])


def test_nightly_route_needs_the_cron_secret(client, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "cron_secret", None)
    assert client.get("/api/internal/backup").status_code == 503
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-value-for-tests")
    assert client.get("/api/internal/backup").status_code == 401
    assert client.get("/api/internal/backup", headers={"Authorization": "Bearer wrong"}).status_code == 401
    storage = LocalStorage(tmp_path)
    monkeypatch.setattr("app.api.routes.backups.get_storage", lambda: storage)
    r = client.get("/api/internal/backup", headers={"Authorization": "Bearer s3cret-value-for-tests"})
    assert r.status_code == 200, r.text
    assert storage.exists("backups/" + r.json()["name"])
    assert backup.list_backups(storage)[-1]["name"] == r.json()["name"]


def test_only_the_newest_backups_are_kept(monkeypatch, tmp_path):
    storage = LocalStorage(tmp_path)
    monkeypatch.setattr(backup, "KEEP", 3)
    names = []
    for i in range(5):
        summary = {"name": f"docuflow-backup-2026010{i}T000000Z.json.gz", "created_at": f"2026-01-0{i}T00:00:00",
                   "migration": "x", "size": 1, "rows": {}}
        monkeypatch.setattr(backup, "export_database", lambda conn, s=summary: (b"x", s))
        names.append(backup.run_backup(None, storage)["name"])
    kept = [b["name"] for b in backup.list_backups(storage)]
    assert kept == names[-3:]
    assert not storage.exists("backups/" + names[0]) and storage.exists("backups/" + names[-1])


def test_restore_into_an_empty_database_and_refuse_a_used_one(client):
    company = _company(client, "Restore BV")
    inv = _issue(client, _invoice(client, company, _customer(client, company), supply_date=None))
    with engine.connect() as conn:
        data = backup.load_backup(backup.export_database(conn)[0])
        # Into the same (used) database: refused, nothing changed.
        with pytest.raises(ValueError, match="already has rows"):
            backup.restore_database(conn, data)
        conn.rollback()
        # Into a fresh schema at the same version: every row comes back.
        conn.execute(text("drop schema if exists restore_test cascade; create schema restore_test"))
        conn.commit()
    fresh = create_engine(engine.url, connect_args={"options": "-csearch_path=restore_test"})
    from app.models.models import Base
    Base.metadata.create_all(fresh)
    with fresh.begin() as conn:
        conn.execute(text("create table alembic_version (version_num varchar(32) primary key)"))
        conn.execute(text("insert into alembic_version values (:v)"), {"v": data["migration"]})
        counts = backup.restore_database(conn, data)
    with fresh.connect() as conn:
        assert counts["invoices"] == conn.execute(text("select count(*) from invoices")).scalar() >= 1
        total = conn.execute(text("select total from invoices where invoice_number = :n"),
                             {"n": inv["invoice_number"]}).scalar()
        assert str(total.normalize()) == str(__import__("decimal").Decimal(inv["total"]).normalize())
    fresh.dispose()
    with engine.begin() as conn:
        conn.execute(text("drop schema restore_test cascade"))
