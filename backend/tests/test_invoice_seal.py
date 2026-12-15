"""Sealing invoices: permanent lock, signed PDF with a stored SHA-256, database guard, verification."""

import hashlib
import io

import pymupdf
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.database import engine
from app.services import invoice_seal as seal
from app.services.invoice_themes import THEMES
from app.services.storage import get_storage
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue


def _seal(client, inv, **body):
    return client.post(f"/api/invoices/{inv['id']}/seal", json={"confirm": True, **body})


def _pdf(client, inv) -> bytes:
    r = client.get(f"/api/invoices/{inv['id']}/pdf")
    assert r.status_code == 200, r.text
    return r.content


def _stamp_rect(pdf: bytes) -> tuple[pymupdf.Rect, list[pymupdf.Rect]]:
    """The stamp's rectangle on the last page and every other text block on that page."""
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        page = doc[-1]
        blocks = [(pymupdf.Rect(b[:4]), b[4]) for b in page.get_text("blocks")]
        stamp = [r for r, t in blocks if "SEALED" in t]
        assert stamp, "no stamp on the last page"
        box = next(pymupdf.Rect(d["rect"]) for d in page.get_drawings()
                   if d.get("color") and tuple(round(c, 3) for c in d["color"]) == tuple(round(c, 3) for c in seal.GREEN)
                   and pymupdf.Rect(d["rect"]).contains(stamp[0]))
        others = [r for r, t in blocks if not box.contains(r)]
        return box, others


def test_sealing_a_draft_issues_signs_and_stores_it(client):
    company = _company(client, "Seal BV")
    customer = _customer(client, company)
    draft = _invoice(client, company, customer)
    # Sealing needs an explicit confirmation.
    assert client.post(f"/api/invoices/{draft['id']}/seal", json={}).status_code == 422
    assert client.get(f"/api/invoices/{draft['id']}").json()["status"] == "draft"

    r = _seal(client, draft)
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["status"] == "issued" and inv["invoice_number"]
    assert inv["seal"]["sealed_at"] and len(inv["seal"]["sha256"]) == 64
    # The PDF served from now on is exactly the stored, sealed file.
    pdf = _pdf(client, inv)
    assert hashlib.sha256(pdf).hexdigest() == inv["seal"]["sha256"]
    assert _pdf(client, inv) == pdf
    assert client.get(f"/api/invoices/{inv['id']}/pdf?template=modern").content == pdf
    # Visible stamp in a free spot at the bottom right.
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        words = " ".join(doc[-1].get_text().split())
        assert "SEALED" in words and "V E R I F I E D" in words
        page = doc[-1].rect
    box, others = _stamp_rect(pdf)
    assert box.x0 > page.width * 0.45 and box.y0 > page.height * 0.35
    assert not any(box.intersects(o) for o in others)
    # A real signature with the business's key, covering the whole file.
    check = client.get(f"/api/invoices/{inv['id']}/seal").json()
    assert check["ok"] and check["hash_matches"] and check["signature"]["whole_file"]
    assert check["signature"]["signer"] == "Seal BV"
    # Sealing again is refused: the seal is permanent and can't be switched off.
    assert _seal(client, inv).status_code == 409


def test_a_sealed_invoice_is_locked_everywhere(client):
    company = _company(client, "Locked BV")
    customer = _customer(client, company)
    inv = _seal(client, _issue(client, _invoice(client, company, customer))).json()
    body = {"company_id": company["id"], "customer_id": customer["id"], "invoice_date": inv["invoice_date"],
            "due_date": inv["due_date"], "currency": "EUR",
            "lines": [{"description": "Other", "quantity": "1", "unit_price": "1", "vat_code": "21"}]}
    assert client.put(f"/api/invoices/{inv['id']}", json=body).status_code == 409
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 409
    assert client.post(f"/api/invoices/{inv['id']}/void").status_code == 409
    assert client.put(f"/api/invoices/{inv['id']}/bank-details").status_code == 409
    # Payments are still recorded: they don't change the invoice document.
    r = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "242", "method": "bank_transfer"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "paid"
    # Corrections go on new, linked documents; the original stays as sealed.
    note = client.post(f"/api/invoices/{inv['id']}/credit-note")
    assert note.status_code == 201 and note.json()["related_invoice"]["id"] == inv["id"]
    copy = client.post(f"/api/invoices/{inv['id']}/duplicate", json={})
    assert copy.status_code == 201 and copy.json()["seal"] is None
    after = client.get(f"/api/invoices/{inv['id']}").json()
    assert after["seal"] == inv["seal"] and after["total"] == inv["total"]
    assert client.get(f"/api/invoices/{inv['id']}/seal").json()["ok"]


def test_the_database_refuses_changes_to_a_sealed_invoice(client):
    company = _company(client, "Guard BV")
    customer = _customer(client, company)
    inv = _seal(client, _invoice(client, company, customer)).json()
    blocked = [
        "UPDATE invoices SET total = 1 WHERE id = :id",
        "UPDATE invoices SET notes = 'changed' WHERE id = :id",
        "UPDATE invoices SET sealed_at = NULL WHERE id = :id",
        "UPDATE invoices SET seal_sha256 = repeat('0', 64) WHERE id = :id",
        "UPDATE invoices SET status = 'void' WHERE id = :id",
        "DELETE FROM invoices WHERE id = :id",
        "UPDATE invoice_line_items SET unit_price = 1 WHERE invoice_id = :id",
        "DELETE FROM invoice_line_items WHERE invoice_id = :id",
        "INSERT INTO invoice_line_items (id, workspace_id, invoice_id, position, description, quantity, unit, "
        "unit_price, tax_rate, vat_code, discount_percent, line_discount, line_subtotal, line_tax, line_total) "
        "SELECT gen_random_uuid(), workspace_id, id, 99, 'x', 1, 'unit', 1, 0, '0', 0, 0, 1, 0, 1 "
        "FROM invoices WHERE id = :id",
    ]
    for sql in blocked:
        with pytest.raises(DBAPIError, match="sealed invoice"):
            with engine.begin() as conn:
                conn.execute(text(sql), {"id": inv["id"]})
    # Payment tracking may still change.
    with engine.begin() as conn:
        conn.execute(text("UPDATE invoices SET paid_total = 10, status = 'partially_paid', reminders_sent = 1 "
                          "WHERE id = :id"), {"id": inv["id"]})
    assert client.get(f"/api/invoices/{inv['id']}/seal").json()["ok"]


def test_a_changed_stored_file_is_detected(client):
    company = _company(client, "Tamper BV")
    customer = _customer(client, company)
    inv = _seal(client, _invoice(client, company, customer)).json()
    with engine.begin() as conn:
        key = conn.execute(text("SELECT seal_file_key FROM invoices WHERE id = :id"), {"id": inv["id"]}).scalar()
    original = get_storage().read(key)
    path = get_storage()._path(key)  # the app's storage never overwrites; change the file behind its back
    with pymupdf.open(stream=original, filetype="pdf") as doc:
        doc[0].insert_text((72, 72), "Total 1,00")
        path.write_bytes(doc.tobytes())
    check = client.get(f"/api/invoices/{inv['id']}/seal").json()
    assert check["file_found"] and not check["hash_matches"] and not check["ok"]
    path.write_bytes(original)
    assert client.get(f"/api/invoices/{inv['id']}/seal").json()["ok"]


def test_anyone_can_check_a_pdf_they_received(client):
    company = _company(client, "Verify BV")
    customer = _customer(client, company)
    inv = _seal(client, _invoice(client, company, customer)).json()
    pdf = _pdf(client, inv)

    def verify(data: bytes):
        r = client.post("/api/seal/verify", files={"file": ("x.pdf", data, "application/pdf")})
        assert r.status_code == 200, r.text
        return r.json()

    ok = verify(pdf)
    assert ok["result"] == "authentic" and ok["invoice"]["number"] == inv["invoice_number"]
    assert ok["invoice"]["seller"] == "Verify BV"
    # Edited and saved again: the signature breaks.
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        doc[0].insert_text((72, 72), "Total 1,00")
        edited = doc.tobytes()
    assert verify(edited)["result"] == "modified"
    # Something added after signing (an incremental update) is caught too.
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    writer = IncrementalPdfFileWriter(io.BytesIO(pdf))
    writer.root["/Extra"] = generic.TextStringObject("added later")
    writer.update_root()
    appended = io.BytesIO()
    writer.write(appended)
    added = verify(appended.getvalue())
    assert added["result"] == "modified" and "added" in added["message"]
    # An unsealed PDF, a look-alike signed with another key, and a non-PDF.
    plain = pymupdf.open()
    plain.new_page().insert_text((72, 72), "SEALED VERIFIED")
    assert verify(plain.tobytes())["result"] == "not_sealed"

    class _Company:
        id = None
        legal_name = name = "Verify BV"
        country = "NL"
    impostor_key = seal._new_key(_Company())
    from app.core.crypto import decrypt
    fake = seal.sign(seal.add_stamp(plain.tobytes(), inv_sealed_at(inv)), impostor_key,
                     decrypt(impostor_key.private_key_enc), signer_name="Verify BV", reason="fake")
    assert verify(fake)["result"] == "not_sealed"
    assert verify(b"hello")["result"] == "not_pdf"


def inv_sealed_at(inv):
    from datetime import datetime
    return datetime.fromisoformat(inv["seal"]["sealed_at"].replace("Z", "+00:00"))


def test_a_draft_that_fails_the_checks_is_not_sealed(client):
    company = _company(client, "Checks BV", country=None)
    customer = _customer(client, company)
    draft = _invoice(client, company, customer)
    r = _seal(client, draft)
    assert r.status_code == 422 and "country" in r.text
    after = client.get(f"/api/invoices/{draft['id']}").json()
    assert after["status"] == "draft" and after["seal"] is None and after["invoice_number"] is None


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_the_stamp_never_covers_the_invoice_in_any_design(client, theme):
    company = _company(client, f"Design {theme} BV")
    r = client.put(f"/api/companies/{company['id']}", json={**company, "invoice_template": theme})
    assert r.status_code == 200, r.text
    customer = _customer(client, company)
    many = [{"description": f"Line {i}", "quantity": "1", "unit_price": "10", "vat_code": "21"} for i in range(9)]
    inv = _seal(client, _invoice(client, company, customer, lines=many)).json()
    pdf = _pdf(client, inv)
    box, others = _stamp_rect(pdf)
    assert not any(box.intersects(o) for o in others), theme


def _stamp_alpha(pdf: bytes) -> set[float]:
    """The opacities of the green stamp's shapes on the last page."""
    green = tuple(round(c, 3) for c in seal.GREEN)
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return {round(d.get("stroke_opacity") or 1.0, 2) for d in doc[-1].get_drawings()
                if d.get("color") and tuple(round(c, 3) for c in d["color"]) == green}


def test_stamp_visibility_can_be_chosen(client):
    company = _company(client, "Faint BV")
    customer = _customer(client, company)
    assert _seal(client, _invoice(client, company, customer), visibility=5).status_code == 422
    faint = _seal(client, _invoice(client, company, customer), visibility=30).json()
    solid = _seal(client, _invoice(client, company, customer), visibility=100).json()
    default = _seal(client, _invoice(client, company, customer)).json()
    assert _stamp_alpha(_pdf(client, faint)) == {0.3}
    assert _stamp_alpha(_pdf(client, default)) == {0.6}
    assert _stamp_alpha(_pdf(client, solid)) == {1.0}
    for inv in (faint, solid, default):
        assert client.get(f"/api/invoices/{inv['id']}/seal").json()["ok"]
    assert client.get("/api/health").json()["seal_available"] is True
