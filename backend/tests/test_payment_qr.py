"""SEPA payment QR code (EPC QR) on invoices."""

from decimal import Decimal

import pymupdf

from app.services.payment_qr import epc_payload, qr_matrix
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue


def _black_squares(client, inv) -> int:
    r = client.get(f"/api/invoices/{inv['id']}/pdf")
    assert r.status_code == 200
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        return sum(len(d["items"]) for d in doc[0].get_drawings() if d.get("fill") == (0.0, 0.0, 0.0))


def _pdf_text(client, inv) -> str:
    r = client.get(f"/api/invoices/{inv['id']}/pdf")
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        return " ".join(" ".join(p.get_text() for p in doc).split())


def test_epc_payload_follows_the_standard():
    payload = epc_payload(name="Bakkerij De Molen B.V.", iban="NL91 ABNA 0417 1643 00", bic="abnanl2a",
                          amount=Decimal("1234.5"), reference="INV-2026-0007")
    assert payload.split("\n") == ["BCD", "002", "1", "SCT", "ABNANL2A", "Bakkerij De Molen B.V.",
                                   "NL91ABNA0417164300", "EUR1234.50", "", "", "INV-2026-0007"]
    # BIC is optional (version 002); a malformed one is left out rather than printed.
    assert epc_payload(name="X", iban="NL91ABNA0417164300", bic="bad", amount=Decimal("1"),
                       reference="r").split("\n")[4] == ""
    # Long names are cut to the 70 characters the standard allows.
    assert len(epc_payload(name="N" * 90, iban="NL91ABNA0417164300", amount=Decimal("1"),
                           reference="r").split("\n")[5]) == 70
    # Nothing to pay, or more than the standard can hold: no code.
    assert epc_payload(name="X", iban="NL91ABNA0417164300", amount=Decimal("0"), reference="r") is None
    assert epc_payload(name="X", iban="NL91ABNA0417164300", amount=Decimal("1000000000"), reference="r") is None
    assert len(qr_matrix(payload)) >= 25


def test_issued_invoice_carries_a_qr_for_the_balance(client):
    company = _company(client, "QR BV", bic="ABNANL2A", payment_qr_kind="bank")
    assert company["payment_qr"] is True and company["bic"] == "ABNANL2A"
    customer = _customer(client, company)
    draft = _invoice(client, company, customer, supply_date=None)
    assert draft["payment_qr"] == {"payload": None, "pending": True}
    assert "appears here once the invoice is issued" in _pdf_text(client, draft) or \
        "zodra de factuur is uitgegeven" in _pdf_text(client, draft)
    inv = _issue(client, draft)
    lines = inv["payment_qr"]["payload"].split("\n")
    assert lines[4:8] == ["ABNANL2A", "QR BV", "NL91ABNA0417164300", "EUR242.00"]
    assert lines[10] == inv["invoice_number"]
    assert "Scan om te betalen met uw bankapp" in _pdf_text(client, inv)
    assert _black_squares(client, inv) > 50
    # A part payment lowers the amount in the code to what is still open.
    r = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "42", "method": "bank_transfer"})
    assert r.status_code == 201, r.text
    after = client.get(f"/api/invoices/{inv['id']}").json()
    assert after["payment_qr"]["payload"].split("\n")[7] == "EUR200.00"
    # Paid in full: no code.
    client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "200", "method": "bank_transfer"})
    paid = client.get(f"/api/invoices/{inv['id']}").json()
    assert paid["payment_qr"]["payload"] is None and _black_squares(client, paid) == 0


def test_no_qr_where_it_does_not_apply(client):
    company = _company(client, "No QR BV", payment_qr_kind="bank")
    customer = _customer(client, company)
    usd = _issue(client, _invoice(client, company, customer, currency="USD", eur_rate="0.92"))
    assert usd["payment_qr"]["payload"] is None
    cash = _issue(client, _invoice(client, company, customer, invoice_type="cash"))
    assert cash["payment_qr"]["payload"] is None
    inv = _issue(client, _invoice(client, company, customer))
    note = client.post(f"/api/invoices/{inv['id']}/credit-note").json()
    assert note["payment_qr"] == {"payload": None, "pending": False}
    # The business can switch it off for invoices it issues from then on.
    r = client.put(f"/api/companies/{company['id']}", json={**company, "payment_qr": False})
    assert r.status_code == 200, r.text
    later = _issue(client, _invoice(client, company, customer))
    assert later["payment_qr"]["payload"] is None
    assert _black_squares(client, later) == 0
    assert "Betaalgegevens" in _pdf_text(client, later)  # the payment details stay, without the code


def test_bic_is_checked(client):
    r = client.post("/api/companies", json={"name": "Bad BIC BV", "bic": "ABN"})
    assert r.status_code == 422


def test_pay_link_qr_opens_the_pay_page_with_bank_details(client):
    """The default code is a link: any phone camera opens it, also without online payments."""
    company = _company(client, "Link QR BV", bic="ABNANL2A")
    assert company["payment_qr_kind"] == "link"
    inv = _issue(client, _invoice(client, company, _customer(client, company)))
    qr = inv["payment_qr"]
    assert qr["kind"] == "link" and qr["payload"].endswith("/pay/" + qr["payload"].rsplit("/", 1)[1])
    assert "Scan om te betalen met uw telefooncamera" in _pdf_text(client, inv) or \
        "Scan to pay with your phone camera" in _pdf_text(client, inv)
    assert _black_squares(client, inv) > 50
    token = qr["payload"].rsplit("/", 1)[1]
    page = client.get(f"/api/pay/{token}").json()
    assert page["state"] == "open" and page["online"] is False
    assert page["bank"] == {"name": "Link QR BV", "iban": "NL91 ABNA 0417 1643 00", "bic": "ABNANL2A",
                            "reference": inv["invoice_number"]}
    assert page["amount"] == "242.00"
    # Switching to the bank-app code puts the EPC payload back.
    r = client.put(f"/api/companies/{company['id']}", json={**company, "payment_qr_kind": "bank"})
    assert r.status_code == 200, r.text
    again = client.get(f"/api/invoices/{inv['id']}").json()
    assert again["payment_qr"]["kind"] == "bank" and again["payment_qr"]["payload"].startswith("BCD\n")
