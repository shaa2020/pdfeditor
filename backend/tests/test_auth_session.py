from fastapi.testclient import TestClient

from app.main import app


def test_session_returns_user_when_signed_in(client):
    r = client.get("/api/auth/session")
    assert r.status_code == 200
    assert r.json()["user"]["email"] == "admin@example.com"


def test_session_is_200_when_signed_out(client):
    with TestClient(app) as anon:
        r = anon.get("/api/auth/session")
    assert r.status_code == 200
    assert r.json() == {"user": None}
