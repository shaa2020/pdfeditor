"""End-to-end API tests: companies, uploads, single editing, bulk editing, history, downloads, security."""

import io
import zipfile

import pymupdf

from app.services.samples import make_invoice, make_scanned


def upload(client, files, company_id=None, job_id=None, category="auto"):
    data = {"category": category}
    if company_id:
        data["company_id"] = company_id
    if job_id:
        data["job_id"] = job_id
    r = client.post("/api/documents/upload", data=data,
                    files=[("files", (name, content, "application/pdf")) for name, content in files])
    assert r.status_code == 200, r.text
    return r.json()


def make_company(client, name, **extra):
    r = client.post("/api/companies", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_auth_required(client):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as anon:
        assert anon.get("/api/companies").status_code == 401
        assert anon.get("/api/auth/status").json()["has_users"] is True
        # registration is closed after the first (admin) user
        r = anon.post("/api/auth/register", json={"email": "x@example.com", "password": "Another1pass"})
        assert r.status_code == 403
        assert anon.post("/api/auth/login", json={"email": "admin@example.com", "password": "wrong"}).status_code == 401


def test_me(client):
    me = client.get("/api/auth/me").json()
    assert me["role"] == "admin" and me["email"] == "admin@example.com"


def test_company_crud_and_validation(client):
    c = make_company(client, "Crud Co B.V.", kvk_number="12345678", iban="NL91 ABNA 0417 1643 00", city="Utrecht")
    assert c["iban"] == "NL91ABNA0417164300"
    assert client.post("/api/companies", json={"name": "Bad", "iban": "NL00XXXX"}).status_code == 422
    assert client.post("/api/companies", json={"name": "Bad", "kvk_number": "12"}).status_code == 422
    assert client.post("/api/companies", json={"name": "crud co b.v."}).status_code == 409
    r = client.put(f"/api/companies/{c['id']}", json={"name": "Crud Company B.V.", "city": "Amsterdam"})
    assert r.status_code == 200 and r.json()["city"] == "Amsterdam"
    assert any(x["id"] == c["id"] for x in client.get("/api/companies", params={"q": "crud"}).json())
    assert client.delete(f"/api/companies/{c['id']}", params={"confirm_name": "wrong"}).status_code == 400
    assert client.delete(f"/api/companies/{c['id']}", params={"confirm_name": "Crud Company B.V."}).status_code == 200
    assert client.get(f"/api/companies/{c['id']}").status_code == 404


def test_upload_validation(client):
    res = upload(client, [("notes.pdf", b"hello world"), ("image.png", b"\x89PNG....")])
    assert not res[0]["ok"] and "PDF" in res[0]["error"]
    assert not res[1]["ok"]
    # PDF with JavaScript is rejected
    doc = pymupdf.open()
    doc.new_page()
    doc.set_xml_metadata("")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<< /Type /Action /S /JavaScript /JS (app.alert(1)) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{xref} 0 R")
    js = doc.tobytes()
    res = upload(client, [("js.pdf", js)])
    assert not res[0]["ok"] and "JavaScript" in res[0]["error"]


def test_upload_and_detect(client):
    company = make_company(client, "ABC Company B.V.", vat_number="NL123456789B01")
    res = upload(client, [("invoice1.pdf", make_invoice())], company_id=company["id"])
    assert res[0]["ok"], res
    doc = res[0]["document"]
    assert doc["company_id"] == company["id"]
    assert doc["invoice_number"] == "INV-2026-001"
    assert doc["category"] == "sales_invoice"
    assert (doc["folder_year"], doc["folder_month"]) == (2026, 1)  # filed under invoice date
    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert detail["field_summary"]["total"] == "€ 605.00"
    assert not [v for v in detail["validation"] if v["severity"] == "error"]
    r = client.get(f"/api/documents/{doc['id']}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    tree = client.get(f"/api/companies/{company['id']}/tree").json()
    assert tree[0]["year"] == 2026 and tree[0]["months"][0]["month"] == 1
    listed = client.get("/api/documents", params={"q": "INV-2026-001"}).json()
    assert listed["total"] >= 1


def test_single_editor_flow(client):
    company = make_company(client, "Single Co B.V.")
    doc = upload(client, [("single.pdf", make_invoice(company="Single Co B.V."))], company["id"])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    item = job["items"][0]
    base = f"/api/jobs/{job['id']}/items/{item['id']}"

    fields = client.get(f"{base}/fields").json()
    inv = next(f for f in fields if f["field_type"] == "invoice_number")
    r = client.post(f"{base}/changes/field", json={"field_id": inv["id"], "new_value": "INV-2026-777"})
    assert r.status_code == 200
    r = client.post(f"{base}/changes/find-replace", json={"find": "Jansen Retail B.V.", "replace": "Bakker B.V."})
    assert r.status_code == 200
    changes = r.json()["changes"]
    assert len(changes) == 2 and all(c["status"] == "pending" for c in changes)
    assert client.post(f"{base}/changes/find-replace", json={"find": "does not exist"}).status_code == 404

    # preview contains both pending changes
    prev = client.get(f"{base}/preview")
    assert prev.status_code == 200
    text = pymupdf.open(stream=prev.content, filetype="pdf")[0].get_text()
    assert "INV-2026-777" in text and "Bakker B.V." in text

    # cannot commit while changes are pending
    assert client.post(f"{base}/commit").status_code == 400
    # approve the first, reject the second
    client.patch(f"{base}/changes/{changes[0]['id']}", json={"status": "approved"})
    client.patch(f"{base}/changes/{changes[1]['id']}", json={"status": "rejected"})
    r = client.post(f"{base}/commit")
    assert r.status_code == 200, r.text

    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert detail["is_edited"] and len(detail["versions"]) == 2
    edited = client.get(f"/api/documents/{doc['id']}/file").content
    etext = pymupdf.open(stream=edited, filetype="pdf")[0].get_text()
    assert "INV-2026-777" in etext and "Jansen Retail B.V." in etext and "Bakker" not in etext
    original = client.get(f"/api/documents/{doc['id']}/file", params={"which": "original"}).content
    assert "INV-2026-001" in pymupdf.open(stream=original, filetype="pdf")[0].get_text()

    # compare + restore
    v1, v2 = detail["versions"][0]["id"], detail["versions"][1]["id"]
    cmp = client.get(f"/api/documents/{doc['id']}/compare", params={"a": v1, "b": v2}).json()
    assert any("INV-2026-777" in "".join(p["added"]) for p in cmp["pages"])
    r = client.post(f"/api/documents/{doc['id']}/versions/{v1}/restore")
    assert r.status_code == 200 and len(r.json()["versions"]) == 3
    restored = client.get(f"/api/documents/{doc['id']}/file").content
    assert "INV-2026-001" in pymupdf.open(stream=restored, filetype="pdf")[0].get_text()


def test_region_change(client):
    doc = upload(client, [("region.pdf", make_invoice())])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    text = client.get(f"/api/documents/{doc['id']}/text").json()
    line = next(l for l in text["lines"] if l["text"] == "PO-7781")
    b = line["bbox"]
    r = client.post(f"{base}/changes/region", json={"page": 0, "rect": [b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1],
                                                    "new_text": "PO-9999"})
    assert r.status_code == 200
    change = r.json()["changes"][0]
    assert change["original_text"] == "PO-7781"
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    assert client.post(f"{base}/commit").status_code == 200


def test_bulk_flow_and_zip(client):
    company = make_company(client, "Bulk Old B.V.")
    other = make_company(client, "Other Co B.V.")
    job = client.post("/api/jobs", json={"kind": "bulk", "name": "Rename supplier",
                                         "company_id": company["id"]}).json()
    files = [(f"bulk_{i}.pdf", make_invoice(company="Bulk Old B.V.", invoice_number=f"INV-2026-{i:03d}"))
             for i in range(1, 6)]
    files.append(("broken.pdf", b"%PDF-1.4 broken"))
    res = upload(client, files, company_id=company["id"], job_id=job["id"])
    assert sum(r["ok"] for r in res) == 5 and not res[-1]["ok"]

    # documents of another company cannot be added to this batch
    other_doc = upload(client, [("other.pdf", make_invoice())], company_id=other["id"])[0]["document"]
    assert client.post(f"/api/jobs/{job['id']}/documents", json={"ids": [other_doc["id"]]}).status_code == 400

    rules = [
        {"find": "Bulk Old B.V.", "replace": "Bulk New B.V.", "whole_word": True},
        {"find": "€ 605.00", "replace": "€ 999.00"},  # financial -> requires review
        {"find": "never matches", "replace": "x", "enabled": False},
    ]
    r = client.put(f"/api/jobs/{job['id']}/rules", json=rules)
    assert r.status_code == 200 and len(r.json()["rules"]) == 3
    detail = client.post(f"/api/jobs/{job['id']}/preview").json()
    assert all(i["status"] == "requires_review" for i in detail["items"])
    item0 = detail["items"][0]
    flagged = [c for c in item0["changes"] if c["status"] == "pending"]
    assert flagged and all("financial" in " ".join(c["review_reasons"]).lower() for c in flagged)

    # reject flagged financial changes everywhere except approve them nowhere -> process
    for it in detail["items"]:
        client.post(f"/api/jobs/{job['id']}/items/{it['id']}/changes/decide",
                    json={"status": "rejected", "change_ids": [c["id"] for c in it["changes"]
                                                                if c["status"] == "pending"]})
    # deselect one document: it must not be processed
    client.patch(f"/api/jobs/{job['id']}/items/{detail['items'][4]['id']}", json={"selected": False})
    r = client.post(f"/api/jobs/{job['id']}/process", json={})
    assert r.status_code == 200, r.text
    status = client.get(f"/api/jobs/{job['id']}/status").json()
    assert status["status"] == "completed", status
    assert status["counts"]["completed"] == 4 and status["counts"]["total"] == 4

    z = client.get(f"/api/jobs/{job['id']}/download")
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert len(names) == 4 and all(n.startswith("BulkOldBV/") for n in names)
    pdf = zipfile.ZipFile(io.BytesIO(z.content)).read(names[0])
    text = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "Bulk New B.V." in text and "€ 605.00" in text

    # company download contains originals and edited versions in separate folders
    cz = client.get(f"/api/companies/{company['id']}/download", params={"versions": "both"})
    cnames = zipfile.ZipFile(io.BytesIO(cz.content)).namelist()
    assert any("/Original PDFs/" in n for n in cnames) and any("/Edited PDFs/" in n for n in cnames)
    assert len(set(cnames)) == len(cnames)
    hist = client.get("/api/jobs", params={"kind": "bulk"}).json()
    assert hist["total"] >= 1


def test_bulk_failure_isolated_and_retry(client):
    from app.core.database import SessionLocal
    from app.models import Document

    job = client.post("/api/jobs", json={"kind": "bulk", "name": "Failure test"}).json()
    res = upload(client, [("f1.pdf", make_invoice()), ("f2.pdf", make_invoice())], job_id=job["id"])
    client.put(f"/api/jobs/{job['id']}/rules", json=[{"find": "Jansen Retail B.V.", "replace": "Visser B.V."}])
    detail = client.post(f"/api/jobs/{job['id']}/preview").json()
    # simulate a missing file for the first document
    db = SessionLocal()
    d = db.get(Document, __import__("uuid").UUID(res[0]["document"]["id"]))
    real_key = d.current_version.storage_key
    d.current_version.storage_key = "missing/file.pdf"
    db.commit()
    client.post(f"/api/jobs/{job['id']}/process")
    status = client.get(f"/api/jobs/{job['id']}/status").json()
    assert status["counts"]["failed"] == 1 and status["counts"]["completed"] == 1
    assert status["status"] == "completed_with_errors"
    failed = next(i for i in status["items"] if i["status"] == "failed")
    assert "could not be found" in failed["error"]
    d.current_version.storage_key = real_key
    db.commit()
    db.close()
    r = client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 200
    assert client.get(f"/api/jobs/{job['id']}/status").json()["counts"]["completed"] == 2


def test_move_and_company_separation(client):
    a = make_company(client, "Sep A B.V.")
    b = make_company(client, "Sep B B.V.")
    doc = upload(client, [("sep.pdf", make_invoice())], company_id=a["id"])[0]["document"]
    assert client.get("/api/documents", params={"company_id": b["id"]}).json()["total"] == 0
    r = client.post(f"/api/documents/{doc['id']}/move", json={"company_id": b["id"]})
    assert r.status_code == 200 and r.json()["company_id"] == b["id"]
    assert client.get("/api/documents", params={"company_id": a["id"]}).json()["total"] == 0
    assert client.get("/api/documents", params={"company_id": b["id"]}).json()["total"] == 1
    assert client.get(f"/api/documents/{doc['id']}/file").status_code == 200
    # rename + delete with confirmation
    r = client.patch(f"/api/documents/{doc['id']}", json={"filename": "renamed"})
    assert r.json()["filename"] == "renamed.pdf"
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 400
    assert client.delete(f"/api/documents/{doc['id']}", params={"confirm": True}).status_code == 200


def test_scanned_upload_runs_ocr(client):
    res = upload(client, [("scan.pdf", make_scanned(make_invoice()))])
    doc = client.get(f"/api/documents/{res[0]['document']['id']}").json()
    assert doc["is_scanned"]
    from app.services.ocr import ocr_available

    if ocr_available():
        assert doc["ocr_done"] and doc["ocr_summary"]["words"] > 20
        assert doc["field_summary"].get("invoice_number") == "INV-2026-001"


def test_templates_and_dashboard_and_audit(client):
    r = client.post("/api/rule-templates", json={"name": "IBAN switch", "rules": [
        {"find": "NL91ABNA0417164300", "replace": "NL20INGB0001234567"}]})
    assert r.status_code == 201
    job = client.post("/api/jobs", json={"kind": "bulk"}).json()
    r = client.post(f"/api/jobs/{job['id']}/rules/from-template/{r.json()['id']}")
    assert len(r.json()["rules"]) == 1
    dash = client.get("/api/dashboard").json()
    assert dash["stats"]["documents"] > 0 and dash["stats"]["companies"] > 0
    assert client.get("/api/audit").json()["total"] > 0


def test_viewer_cannot_edit(client):
    from fastapi.testclient import TestClient

    from app.main import app

    client.post("/api/auth/users", json={"email": "viewer@example.com", "password": "Viewer12345",
                                         "role": "viewer"})
    with TestClient(app) as v:
        assert v.post("/api/auth/login", json={"email": "viewer@example.com",
                                               "password": "Viewer12345"}).status_code == 200
        assert v.get("/api/companies").status_code == 200
        assert v.post("/api/companies", json={"name": "Nope"}).status_code == 403
        v.post("/api/auth/logout")
        assert v.get("/api/companies").status_code == 401


def test_disabling_user_revokes_sessions(client):
    from fastapi.testclient import TestClient

    from app.main import app

    r = client.post("/api/auth/users", json={"email": "temp@example.com", "password": "Temporary123",
                                             "role": "editor"})
    assert r.status_code in (200, 201), r.text
    uid = r.json()["id"]
    with TestClient(app) as u:
        assert u.post("/api/auth/login", json={"email": "temp@example.com",
                                               "password": "Temporary123"}).status_code == 200
        assert u.get("/api/auth/me").status_code == 200
        assert client.patch(f"/api/auth/users/{uid}", json={"is_active": False}).status_code == 200
        assert u.get("/api/auth/me").status_code == 401


def test_production_requires_real_secret():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="change-me-in-production")
    assert Settings(environment="production", secret_key="x" * 40).secret_key == "x" * 40


def test_ocr_cannot_run_twice_but_stale_run_can_be_retried(client):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from app.core.database import SessionLocal
    from app.models import Document
    from app.services.ocr import ocr_available

    if not ocr_available():
        return
    res = upload(client, [("scan2.pdf", make_scanned(make_invoice(invoice_number="INV-2026-031")))])
    doc_id = res[0]["document"]["id"]
    with SessionLocal() as db:  # simulate a run in progress
        db.execute(update(Document).where(Document.id == doc_id).values(status="analysing",
                                                                         updated_at=datetime.now(timezone.utc)))
        db.commit()
    assert client.post(f"/api/documents/{doc_id}/ocr").status_code == 409
    with SessionLocal() as db:  # simulate an interrupted run (instance killed)
        db.execute(update(Document).where(Document.id == doc_id).values(
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=30)))
        db.commit()
    r = client.post(f"/api/documents/{doc_id}/ocr")
    assert r.status_code == 200, r.text
    assert client.get(f"/api/documents/{doc_id}").json()["status"] in ("ready", "requires_review")


def test_steps_backend_ocr_and_bulk(client, monkeypatch):
    """TASK_BACKEND=steps: nothing runs in the background; the client advances work in short calls."""
    from app.core.config import get_settings
    from app.services.ocr import ocr_available

    monkeypatch.setattr(get_settings(), "task_backend", "steps")
    # bulk processing
    job = client.post("/api/jobs", json={"kind": "bulk", "name": "steps"}).json()
    upload(client, [(f"s{i}.pdf", make_invoice(invoice_number=f"INV-2026-6{i}")) for i in range(3)], job_id=job["id"])
    client.put(f"/api/jobs/{job['id']}/rules", json=[{"find": "ABC Company B.V.", "replace": "XYZ Company B.V."}])
    client.post(f"/api/jobs/{job['id']}/preview")
    r = client.post(f"/api/jobs/{job['id']}/process", json={})
    assert r.json()["status"] == "processing"
    for _ in range(10):
        j = client.post(f"/api/jobs/{job['id']}/step").json()
        if j["status"] != "processing":
            break
    assert j["status"] == "completed" and j["counts"]["completed"] == 3
    # OCR
    if ocr_available():
        res = upload(client, [("steps-scan.pdf", make_scanned(make_invoice(invoice_number="INV-2026-071")))])
        doc_id = res[0]["document"]["id"]
        assert res[0]["document"]["status"] == "analysing"
        for _ in range(10):
            p = client.post(f"/api/documents/{doc_id}/ocr/step").json()
            if p["finished"]:
                break
        assert p["finished"] and p["document"]["ocr_done"]
        assert client.get(f"/api/documents/{doc_id}").json()["field_summary"]["invoice_number"] == "INV-2026-071"


def test_direct_upload_via_storage(client, monkeypatch):
    """Large files go browser -> storage with a signed URL, then /upload-complete ingests them."""
    from app.core.config import get_settings
    from app.services.storage import LocalStorage, get_storage

    assert client.get("/api/documents/upload-options").json()["direct"] is False
    assert client.post("/api/documents/upload-url", json={"filename": "a.pdf", "size": 10}).status_code == 501
    monkeypatch.setattr(LocalStorage, "create_upload_url", lambda self, key: f"https://storage.test/{key}", raising=False)
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)  # direct uploads are not bound by this limit
    opts = client.get("/api/documents/upload-options").json()
    assert opts["direct"] is True and opts["max_mb"] == get_settings().max_direct_upload_mb
    assert client.post("/api/documents/upload-url", json={"filename": "a.txt", "size": 10}).status_code == 400
    assert client.post("/api/documents/upload-url", json={"filename": "a.pdf", "size": 10**10}).status_code == 400

    data = make_invoice(invoice_number="INV-2026-801")
    data += b"\n%" + b"0" * (1024 * 1024 + 10) + b"\n"  # pad past the 1 MB multipart limit
    up = client.post("/api/documents/upload-url", json={"filename": "big.pdf", "size": len(data)}).json()
    assert up["url"].endswith(up["key"]) and up["key"].startswith("incoming/")
    get_storage().save(up["key"], data)  # what the browser's PUT does
    company = make_company(client, "Direct Upload B.V.")
    res = client.post("/api/documents/upload-complete",
                      json={"key": up["key"], "filename": "big.pdf", "company_id": company["id"]}).json()
    assert res["ok"], res
    assert res["document"]["company_id"] == company["id"]
    assert not get_storage().exists(up["key"])  # staged copy removed
    assert client.get(f"/api/documents/{res['document']['id']}").json()["field_summary"]["invoice_number"] == "INV-2026-801"
    # someone else's staged key is refused; a missing file gives a clear error
    assert client.post("/api/documents/upload-complete",
                       json={"key": "incoming/other-user/x.pdf", "filename": "x.pdf"}).status_code == 403
    assert client.post("/api/documents/upload-complete",
                       json={"key": up["key"], "filename": "big.pdf"}).status_code == 404


def test_region_text_and_layout_preserving_area_edit(client):
    """The editor shows selected text with its lines/columns, and an area edit keeps every cell in place."""
    doc = upload(client, [("layout.pdf", make_invoice())])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    lines = client.get(f"/api/documents/{doc['id']}/text").json()["lines"]
    labels = [l for l in lines if l["text"] in ("Invoice date:", "Due date:")]
    values = [l for l in lines if l["text"] in ("15-01-2026", "14-02-2026")]
    x0 = min(l["bbox"][0] for l in labels) - 1
    x1 = max(l["bbox"][2] for l in values) + 1
    y0 = min(l["bbox"][1] for l in labels) - 1
    y1 = max(l["bbox"][3] for l in labels) + 1
    rt = client.post(f"{base}/region-text", json={"page": 0, "rect": [x0, y0, x1, y1]}).json()
    assert rt["text"] == "Invoice date:   15-01-2026\nDue date:   14-02-2026" and rt["columns"] == 2
    item = client.post(f"{base}/changes/region", json={"page": 0, "rect": [x0, y0, x1, y1],
                                                        "new_text": "Invoice date: 16-01-2026\nDue date: 15-02-2026"}).json()
    change = item["changes"][0]
    client.patch(f"{base}/changes/{change['id']}", json={"status": "approved"})
    pdf = client.get(f"{base}/preview?k=t&approved_only=true").content
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    words = {w[4]: w[:4] for w in page.get_text("words")}
    original = {l["text"]: l["bbox"] for l in values}
    assert abs(words["16-01-2026"][0] - original["15-01-2026"][0]) < 0.6
    assert abs(words["15-02-2026"][0] - original["14-02-2026"][0]) < 0.6
    assert "Invoice" in words and abs(words["Invoice"][0] - min(l["bbox"][0] for l in labels)) < 0.6


def _single(client, name="tools.pdf"):
    doc = upload(client, [(name, make_invoice())])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    return doc, f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"


def test_totals_are_recalculated_after_line_edit(client):
    _doc, base = _single(client, "totals.pdf")
    fields = client.get(f"{base}/fields").json()
    qty = next(f for f in fields if f["field_type"] == "line_item_quantity" and f["value"] == "4")
    assert client.get(f"{base}/totals").json() == []
    item = client.post(f"{base}/changes/field", json={"field_id": qty["id"], "new_value": "6"}).json()
    # 6 x 75 = 450; subtotal 450 + 200 = 650; VAT 21% = 136.50; total 786.50, in the invoice's own format,
    # added straight away so the live preview shows them
    auto = {c["field_type"]: c for c in item["changes"] if c.get("auto") == "totals"}
    assert {k: c["new_text"] for k, c in auto.items()} == {
        "line_item_amount": "€ 450.00", "subtotal": "€ 650.00", "vat_amount": "€ 136.50", "total": "€ 786.50"}
    assert all(c["status"] == "pending" for c in auto.values())
    assert client.get(f"{base}/totals").json() == []  # nothing left to suggest
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    text = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0].get_text()
    assert "€ 786.50" in text and "€ 450.00" in text
    # approving keeps them; editing the quantity again recalculates and asks for review again
    qty_change = next(c for c in client.get(f"{base}/calculation").json()["rows"] if c["by"] == "you")
    item = client.patch(f"{base}/changes/{qty_change['change_id']}", json={"new_text": "5"}).json()
    auto = {c["field_type"]: c for c in item["changes"] if c.get("auto") == "totals"}
    assert auto["total"]["new_text"] == "€ 695.75" and auto["total"]["status"] == "pending"
    # removing the edit removes the figures that followed from it
    item = client.delete(f"{base}/changes/{qty_change['change_id']}").json()
    assert not [c for c in item["changes"] if c.get("auto") == "totals"]


def test_insert_whiteout_stamp_image_and_style(client):
    import base64

    _doc, base = _single(client, "insert.pdf")
    r = client.post(f"{base}/changes/insert-text", json={"page": 0, "x": 60, "y": 600, "text": "Paid with thanks",
                                                         "font": "Times", "size": 12, "color": 0x1133BB, "bold": True})
    assert r.status_code == 200, r.text
    assert client.post(f"{base}/changes/whiteout", json={"page": 0, "rect": [50, 700, 300, 730]}).status_code == 200
    assert client.post(f"{base}/changes/stamp", json={"page": 0, "rect": [380, 600, 520, 650], "text": "paid"}).status_code == 200
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), 0)
    url = "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()
    r = client.post(f"{base}/changes/image", json={"page": 0, "rect": [50, 40, 110, 70], "data_url": url, "cover": True})
    assert r.status_code == 200, r.text
    bad = client.post(f"{base}/changes/image", json={"page": 0, "rect": [0, 0, 50, 50], "data_url": "data:image/png;base64,AAAA"})
    assert bad.status_code == 400
    changes = r.json()["changes"]
    assert [c["kind"] for c in changes] == ["text", "whiteout", "stamp", "image"]
    assert "image_bytes" not in changes[3] and changes[3]["asset_key"]
    # restyle the inserted text
    r = client.patch(f"{base}/changes/{changes[0]['id']}", json={"style_override": {"font": "Times", "bold": True, "italic": True, "color": 0x1133BB}})
    assert r.json()["changes"][0]["style_override"]["italic"] is True
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    res = {x["id"]: x for x in client.get(f"{base}/preview-results").json()}
    assert all(x["applied"] and not x["error"] for x in res.values()), res
    assert "Bold Italic" in res[changes[0]["id"]]["font_used"]
    page = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0]
    text = page.get_text()
    assert "Paid with thanks" in text and "PAID" in text and "Payment terms" not in text
    assert page.get_images()
    assert client.post(f"{base}/commit").status_code == 200


def test_undo_restores_change_list(client):
    _doc, base = _single(client, "undo.pdf")
    fields = client.get(f"{base}/fields").json()
    inv = next(f for f in fields if f["field_type"] == "invoice_number")
    before = client.post(f"{base}/changes/field", json={"field_id": inv["id"], "new_value": "X-1"}).json()["changes"]
    after = client.delete(f"{base}/changes/{before[0]['id']}").json()["changes"]
    assert after == []
    r = client.put(f"{base}/changes", json={"changes": before + [{"id": "bad"}, "junk"]})
    assert r.status_code == 200 and [c["id"] for c in r.json()["changes"]] == [before[0]["id"]]


def test_font_list(client):
    names = [f["name"] for f in client.get("/api/fonts").json()]
    assert names[:3] == ["Helvetica", "Times", "Courier"]


def _login_as(email, password):
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    c.__enter__()
    assert c.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200
    return c


def _ensure_checker(client):
    r = client.post("/api/auth/users", json={"email": "checker@example.com", "password": "Checker12345",
                                             "full_name": "Chris Checker", "role": "editor"})
    assert r.status_code in (200, 201, 400, 409), r.text
    return _login_as("checker@example.com", "Checker12345")


def test_financial_edits_need_a_second_person(client):
    checker = _ensure_checker(client)
    doc, base = _single(client, "four-eyes.pdf")
    job_id = base.split("/")[3]
    fields = client.get(f"{base}/fields").json()
    total = next(f for f in fields if f["field_type"] == "total")
    item = client.post(f"{base}/changes/field", json={"field_id": total["id"], "new_value": "€ 999.00"}).json()
    assert item["changes"][0]["financial"] is True
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    state = client.get(f"{base}/approval").json()
    assert state["required"] is True and state["financial_ids"] == [item["changes"][0]["id"]]

    job = client.post(f"{base}/commit").json()
    assert job["status"] == "awaiting_approval"
    assert job["items"][0]["approval"]["submitted_by_name"] == "Admin"
    assert len(client.get(f"/api/documents/{doc['id']}").json()["versions"]) == 1  # nothing saved yet
    # locked while waiting, and the editor cannot approve their own edit
    assert client.post(f"{base}/changes/field", json={"field_id": total["id"], "new_value": "1"}).status_code == 409
    assert client.post(f"{base}/approval", json={"decision": "approve"}).status_code == 403

    waiting = checker.get("/api/approvals").json()
    mine = next(w for w in waiting if w["document"]["id"] == doc["id"])
    assert mine["mine"] is False and mine["financial"][0]["to"] == "€ 999.00"
    assert checker.get(f"{base}/approval").json()["can_decide"] is True
    # the reviewer opening the editor resumes the same job
    assert checker.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()["id"] == job_id

    # sent back with a note, then resubmitted and approved
    job = checker.post(f"{base}/approval", json={"decision": "return", "note": "Check the VAT too"}).json()
    assert job["status"] == "draft" and job["items"][0]["approval"]["status"] == "returned"
    assert client.post(f"{base}/commit").json()["status"] == "awaiting_approval"
    job = checker.post(f"{base}/approval", json={"decision": "approve", "note": "OK"}).json()
    assert job["status"] == "completed"
    versions = client.get(f"/api/documents/{doc['id']}").json()["versions"]
    assert len(versions) == 2
    steps = [(a["step"], a["name"]) for a in versions[1]["approvals"]]
    assert steps == [("editor", "Admin"), ("second", "Chris Checker")]
    assert versions[1]["created_by_name"] == "Admin"
    actions = [a["action"] for a in client.get("/api/audit", params={"entity_id": doc["id"]}).json()["items"]]
    assert {"edit.submitted_for_approval", "edit.returned", "edit.second_approval"} <= set(actions)
    history = [h["action"] for h in job["items"][0]["approval"]["history"]]
    assert history == ["submitted", "returned", "submitted", "approved"]
    checker.__exit__(None, None, None)


def test_non_financial_edits_and_setting_off_save_directly(client):
    checker = _ensure_checker(client)
    _doc, base = _single(client, "plain.pdf")
    fields = client.get(f"{base}/fields").json()
    customer = next(f for f in fields if f["field_type"] == "customer_name")
    client.post(f"{base}/changes/field", json={"field_id": customer["id"], "new_value": "Smith Retail B.V."})
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    assert client.post(f"{base}/commit").json()["status"] == "completed"

    assert checker.put("/api/approvals/settings", json={"enabled": False}).status_code == 403
    assert client.put("/api/approvals/settings", json={"enabled": False}).json()["enabled"] is False
    try:
        _doc, base = _single(client, "off.pdf")
        total = next(f for f in client.get(f"{base}/fields").json() if f["field_type"] == "total")
        client.post(f"{base}/changes/field", json={"field_id": total["id"], "new_value": "€ 1.00"})
        client.post(f"{base}/changes/decide", json={"status": "approved"})
        assert client.post(f"{base}/commit").json()["status"] == "completed"
    finally:
        client.put("/api/approvals/settings", json={"enabled": True})
    checker.__exit__(None, None, None)


def test_live_checks_follow_the_edits(client):
    _doc, base = _single(client, "checks.pdf")
    first = client.get(f"{base}/checks").json()
    assert first["edited"] is False
    assert not [i for i in first["issues"] if i["code"] in ("invalid_iban", "due_before_invoice")]
    fields = client.get(f"{base}/fields").json()
    iban = next(f for f in fields if f["field_type"] == "iban")
    due = next(f for f in fields if f["field_type"] == "due_date")
    client.post(f"{base}/changes/field", json={"field_id": iban["id"], "new_value": "NL91ABNA0417164301"})
    client.post(f"{base}/changes/field", json={"field_id": due["id"], "new_value": "01-01-2026"})
    after = client.get(f"{base}/checks").json()
    codes = {i["code"] for i in after["issues"]}
    assert after["edited"] and {"invalid_iban", "due_before_invoice"} <= codes


def test_compare_reports_line_positions(client):
    doc = upload(client, [("cmp.pdf", make_invoice())])[0]["document"]
    v1 = doc["current_version_id"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    customer = next(f for f in client.get(f"{base}/fields").json() if f["field_type"] == "customer_name")
    client.post(f"{base}/changes/field", json={"field_id": customer["id"], "new_value": "Smith Retail B.V."})
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    client.post(f"{base}/commit")
    v2 = client.get(f"/api/documents/{doc['id']}").json()["current_version_id"]
    pages = client.get(f"/api/documents/{doc['id']}/compare", params={"a": v1, "b": v2}).json()["pages"]
    added = pages[0]["added_lines"]
    assert any("Smith Retail" in a["text"] for a in added) and len(added[0]["rect"]) == 4
    assert any("Jansen Retail" in r["text"] for r in pages[0]["removed_lines"])


def test_every_kind_of_change_can_be_moved(client):
    _doc, base = _single(client, "move-all.pdf")
    text = client.post(f"{base}/changes/insert-text", json={"page": 0, "x": 60, "y": 600, "text": "Movedtext"}).json()["changes"][-1]
    white = client.post(f"{base}/changes/whiteout", json={"page": 0, "rect": [50, 700, 300, 730]}).json()["changes"][-1]
    stamp = client.post(f"{base}/changes/stamp", json={"page": 0, "rect": [380, 600, 520, 650], "text": "paid"}).json()["changes"][-1]
    client.post(f"{base}/changes/decide", json={"status": "approved"})

    def where(word):
        page = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0]
        return [w for w in page.get_text("words") if w[4] == word], page.get_text()

    (t0,), _ = where("Movedtext")
    (s0,), text0 = where("PAID")
    assert "Payment terms" not in text0
    for ch in (text, white, stamp):
        r = client.patch(f"{base}/changes/{ch['id']}", json={"dx": 20, "dy": -150})
        assert r.status_code == 200, r.text
    (t1,), _ = where("Movedtext")
    (s1,), text1 = where("PAID")
    assert abs(t1[0] - t0[0] - 20) < 1.5 and abs(t1[1] - t0[1] + 150) < 1.5
    assert abs(s1[0] - s0[0] - 20) < 1.5 and abs(s1[1] - s0[1] + 150) < 1.5
    assert "Payment terms" in text1  # the white-out box moved away and now blanks its new place


def test_a_selected_area_can_be_moved(client):
    _doc, base = _single(client, "move-area.pdf")
    page = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0]
    word = next(w for w in page.get_text("words") if w[4] == "Payment")
    box = [word[0] - 2, word[1] - 2, word[2] + 60, word[3] + 2]
    r = client.post(f"{base}/changes/move-area", json={"page": 0, "rect": box})
    assert r.status_code == 200, r.text
    ch = r.json()["changes"][-1]
    assert ch["kind"] == "move_area"
    client.patch(f"{base}/changes/{ch['id']}", json={"dx": 40, "dy": -100})
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    res = {x["id"]: x for x in client.get(f"{base}/preview-results").json()}
    assert res[ch["id"]]["applied"] and not res[ch["id"]]["error"]
    page = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0]
    moved = [w for w in page.get_text("words") if w[4] == "Payment"]
    assert len(moved) == 1  # gone from the old place, drawn once at the new one
    assert abs(moved[0][0] - word[0] - 40) < 1.5 and abs(moved[0][1] - word[1] + 100) < 1.5
    assert client.post(f"{base}/commit").status_code == 200


def test_editing_bold_text_does_not_add_an_outline(client):
    """A bold font the viewer has to embolden is rewritten with a real bold font, without a smudging outline."""
    pdf = pymupdf.open()
    pdf.new_page().insert_text((60, 80), "Wind Solutions B.V.", fontname="hebo", fontsize=16)
    doc = upload(client, [("bold.pdf", pdf.tobytes())])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    r = client.post(f"{base}/changes/region", json={"page": 0, "rect": [58, 64, 240, 84], "new_text": "Wind Solutions BV"})
    change = r.json()["changes"][-1]
    assert not change["style"].get("stroke")
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    page = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0]
    assert "Wind Solutions BV" in page.get_text()
    assert not [t for t in page.get_texttrace() if t.get("type") in (1, 2)]  # filled only, never outlined


def test_a_saved_edit_can_be_saved_again(client):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((60, 80), "Wind Solutions B.V.", fontname="hebo", fontsize=16)
    doc = upload(client, [("redo.pdf", pdf.tobytes())])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    client.post(f"{base}/changes/region", json={"page": 0, "rect": [58, 64, 240, 84], "new_text": "Wind Solutions BV"})
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    assert client.post(f"{base}/commit").status_code == 200
    versions = client.get(f"/api/documents/{doc['id']}/versions").json()
    edited = max(versions, key=lambda v: v["version_number"])
    assert client.post(f"/api/documents/{doc['id']}/versions/{versions[-1]['id'] if versions[-1]['kind'] == 'original' else versions[0]['id']}/redo").status_code == 400
    r = client.post(f"/api/documents/{doc['id']}/versions/{edited['id']}/redo")
    assert r.status_code == 200, r.text
    versions = client.get(f"/api/documents/{doc['id']}/versions").json()
    newest = max(versions, key=lambda v: v["version_number"])
    assert newest["version_number"] == edited["version_number"] + 1 and newest["kind"] == "edited"
    data = client.get(f"/api/documents/{doc['id']}/file").content
    page = pymupdf.open(stream=data, filetype="pdf")[0]
    assert "Wind Solutions BV" in page.get_text()
    assert not [t for t in page.get_texttrace() if t.get("type") in (1, 2)]


def test_old_edits_with_an_outline_are_drawn_clean(client):
    """Edits saved before the fix carry an outline width; a bold face is never outlined on top."""
    from app.services import pdf_engine

    pdf = pymupdf.open()
    pdf.new_page().insert_text((60, 80), "Wind Solutions B.V.", fontname="hebo", fontsize=16)
    data = pdf.tobytes()
    doc = upload(client, [("old.pdf", data)])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    ch = client.post(f"{base}/changes/region", json={"page": 0, "rect": [58, 64, 240, 84], "new_text": "Wind Solutions BV"}).json()["changes"][-1]
    ch = {**ch, "status": "approved", "mode": "overlay", "style": {**ch["style"], "stroke": 1.5}}
    ch.pop("runs", None)
    ch.pop("rows", None)
    out, res = pdf_engine.apply_changes(data, [ch])
    assert res[0].applied
    page = pymupdf.open(stream=out, filetype="pdf")[0]
    assert not [t for t in page.get_texttrace() if t.get("type") in (1, 2)]


def _fake_bold_page() -> bytes:
    """A heading made bold the way Word does it: outlined text with a thin line width set before the text."""
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((60, 100), "P.J. Oudweg 4", fontname="helv", fontsize=12)
    name, xref = p.get_fonts()[0][4], p.get_contents()[0]
    d.update_stream(xref, d.xref_stream(xref) + (
        f"\nq 0 g 0 G 0.45 w BT /{name} 16 Tf 2 Tr 60 {p.rect.height - 80} Td (Wind Solutions B.V.) Tj ET Q\n").encode())
    return d.tobytes()


def _heading_widths(pdf: bytes) -> list[float]:
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    return [round(t["linewidth"], 2) for t in page.get_texttrace() if t.get("type") == 1]


def test_fake_bold_text_keeps_its_weight_when_the_page_is_edited(client):
    from app.services import pdf_engine

    data = _fake_bold_page()
    assert _heading_widths(data) == [0.45]
    # moving an area with the heading in it
    moved, res = pdf_engine.apply_changes(data, [{"id": "m", "kind": "move_area", "page": 0, "rect": [55, 62, 240, 104],
                                                  "dx": 0, "dy": 25, "status": "approved"}])
    assert res[0].applied and _heading_widths(moved) == [0.45]
    # editing another line on the same page
    doc = upload(client, [("fake-bold.pdf", data)])[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    base = f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"
    r = client.post(f"{base}/changes/region", json={"page": 0, "rect": [58, 88, 200, 104], "new_text": "P.J. Oudweg 6"})
    assert r.status_code == 200, r.text
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    edited = client.get(f"{base}/preview").content
    assert "Oudweg 6" in pymupdf.open(stream=edited, filetype="pdf")[0].get_text()
    assert _heading_widths(edited) == [0.45]
