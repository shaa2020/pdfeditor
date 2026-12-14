"""One customer's workspace never shows another's documents, edits or new lines."""

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import User, Workspace
from app.services.samples import make_pieces_and_kg_invoice
from tests.test_api import _login_as
from tests.test_calculation import _job


def _other_workspace_user():
    with SessionLocal() as db:
        if not db.query(User).filter(User.email == "other@example.com").first():
            ws = Workspace(name="Other business")
            db.add(ws)
            db.flush()
            db.add(User(email="other@example.com", full_name="Other", password_hash=hash_password("Other12345!"),
                        role="admin", workspace_id=ws.id))
            db.commit()
    return _login_as("other@example.com", "Other12345!")


def test_other_workspace_cannot_reach_documents_or_edits(client):
    doc, job, base = _job(client, make_pieces_and_kg_invoice(), "isolated.pdf")
    other = _other_workspace_user()
    try:
        for url in (f"/api/documents/{doc['id']}", f"/api/documents/{doc['id']}/file", f"/api/jobs/{job['id']}",
                    f"{base}/fields", f"{base}/lines", f"{base}/preview", f"{base}/calculation", f"{base}/calculator"):
            r = other.get(url)
            assert r.status_code == 404, (url, r.status_code)
        r = other.post(f"{base}/lines", json={"values": {"description": "x", "amount": "1"}})
        assert r.status_code == 404, r.text
        r = other.post(f"{base}/lines/info", json={"anchor": {"page": 0, "rect": [0, 0, 600, 800]}})
        assert r.status_code == 404, r.text
        listed = other.get("/api/documents").json()
        items = listed.get("items", listed) if isinstance(listed, dict) else listed
        assert all(d["id"] != doc["id"] for d in items)
    finally:
        other.__exit__(None, None, None)
