"""Open sign-up creates a separate workspace; password reset links work once and only for a while."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.main import app
from app.models import PasswordResetToken, User, Workspace


def _fresh():
    return TestClient(app)


def test_signup_creates_own_workspace(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_registration", True)
    with _fresh() as c:
        r = c.post("/api/auth/register", json={"email": "Founder@Shop.example", "password": "Shop12345678",
                                                "full_name": "Founder", "workspace_name": "Corner Shop BV"})
        assert r.status_code == 200, r.text
        assert r.json()["role"] == "admin"
        assert c.get("/api/auth/me").json()["email"] == "founder@shop.example"
        r = c.post("/api/auth/register", json={"email": "founder@shop.example", "password": "Shop12345678"})
        assert r.status_code == 409
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == "founder@shop.example").one()
        admin = db.query(User).filter(User.email == "admin@example.com").one()
        assert user.workspace_id != admin.workspace_id
        assert db.get(Workspace, user.workspace_id).name == "Corner Shop BV"


def test_signup_closed_by_default(client):
    assert get_settings().allow_registration is False
    with _fresh() as c:
        assert c.get("/api/auth/status").json()["registration_open"] is False
        r = c.post("/api/auth/register", json={"email": "late@example.com", "password": "Late12345678"})
        assert r.status_code == 403


def _make_user(email, password="Old12345678"):
    from app.core.security import hash_password
    with SessionLocal() as db:
        if not db.query(User).filter(User.email == email).first():
            ws = Workspace(name=f"{email} ws")
            db.add(ws)
            db.flush()
            db.add(User(email=email, full_name="R", password_hash=hash_password(password), role="admin",
                        workspace_id=ws.id))
            db.commit()


def _request_link(c, email, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_url", "https://app.example.test")
    sent = {}
    with patch("app.api.routes.auth.send_password_reset_email", side_effect=lambda **kw: sent.update(kw)):
        r = c.post("/api/auth/password/forgot", json={"email": email})
    assert r.status_code == 200, r.text
    return r, sent


def test_password_reset_flow(client, monkeypatch):
    _make_user("reset@example.com")
    with _fresh() as c:
        login = c.post("/api/auth/login", json={"email": "reset@example.com", "password": "Old12345678"})
        assert login.status_code == 200
        r, sent = _request_link(c, "RESET@example.com", monkeypatch)
        assert sent["recipient"] == "reset@example.com"
        assert sent["link"].startswith("https://app.example.test/reset-password?token=")
        token = sent["link"].split("token=")[1]
        with SessionLocal() as db:  # only a hash is stored
            assert not db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == token).first()

        weak = c.post("/api/auth/password/reset", json={"token": token, "password": "short"})
        assert weak.status_code == 422
        ok = c.post("/api/auth/password/reset", json={"token": token, "password": "New12345678"})
        assert ok.status_code == 200, ok.text
        # Signed out everywhere, old password gone, new one works.
        assert c.get("/api/auth/me").status_code == 401
        assert c.post("/api/auth/login", json={"email": "reset@example.com",
                                               "password": "Old12345678"}).status_code == 401
        assert c.post("/api/auth/login", json={"email": "reset@example.com",
                                               "password": "New12345678"}).status_code == 200
        again = c.post("/api/auth/password/reset", json={"token": token, "password": "Other12345678"})
        assert again.status_code == 400


def test_reset_reply_does_not_reveal_accounts(client, monkeypatch):
    _make_user("known@example.com")
    with _fresh() as c:
        known, sent_known = _request_link(c, "known@example.com", monkeypatch)
        unknown, sent_unknown = _request_link(c, "nobody@example.com", monkeypatch)
        assert known.json() == unknown.json()
        assert sent_known and not sent_unknown


def test_only_newest_link_works_and_links_expire(client, monkeypatch):
    _make_user("twice@example.com")
    with _fresh() as c:
        _, first = _request_link(c, "twice@example.com", monkeypatch)
        _, second = _request_link(c, "twice@example.com", monkeypatch)
        t1, t2 = first["link"].split("token=")[1], second["link"].split("token=")[1]
        assert c.post("/api/auth/password/reset", json={"token": t1, "password": "New12345678"}).status_code == 400
        with SessionLocal() as db:
            for row in db.query(PasswordResetToken).filter(PasswordResetToken.used_at.is_(None)):
                row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        assert c.post("/api/auth/password/reset", json={"token": t2, "password": "New12345678"}).status_code == 400


def test_reset_link_never_uses_request_host(client, monkeypatch):
    _make_user("host@example.com")
    monkeypatch.setattr(get_settings(), "app_url", None)
    monkeypatch.setattr(get_settings(), "cors_origins", ["http://evil.example"])
    sent = {}
    with _fresh() as c, patch("app.api.routes.auth.send_password_reset_email",
                              side_effect=lambda **kw: sent.update(kw)):
        r = c.post("/api/auth/password/forgot", json={"email": "host@example.com"},
                   headers={"Origin": "https://evil.example", "Host": "evil.example"})
        assert r.status_code == 200
    assert not sent  # no safe address configured, so no link at all
