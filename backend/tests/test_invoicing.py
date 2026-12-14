"""Invoice creation end to end: customers, products, drafts, totals, issuing, numbering, payments, PDF."""

from datetime import date, timedelta
from unittest.mock import patch

import pymupdf

from tests.test_api import make_company as _company

TODAY = date.today()


def _setup(client, name):
    company = _company(client, name, country="Netherlands", address="Canal Road 48", postal_code="1011 AB",
                       city="Amsterdam", iban="NL91ABNA0417164300", email="billing@seller.example",
                       vat_number="NL123456789B01", kvk_number="12345678")
    customer = client.post("/api/invoice-customers", json={
        "company_id": company["id"], "name": "Łódź Café Müller & Søn", "email": "ap@buyer.example",
        "address": "Hauptstraße 5", "postal_code": "10115", "city": "Berlin", "country": "Germany"})
    assert customer.status_code == 201, customer.text
    product = client.post("/api/products", json={
        "company_id": company["id"], "name": "Consulting", "unit": "hour", "unit_price": "95.50",
        "tax_rate": "21", "currency": "EUR"})
    assert product.status_code == 201, product.text
    return company, customer.json(), product.json()


def _draft(client, company, customer, product, **extra):
    body = {"company_id": company["id"], "customer_id": customer["id"], "invoice_date": TODAY.isoformat(),
            "due_date": (TODAY + timedelta(days=14)).isoformat(), "currency": "EUR",
            "lines": [
                {"product_id": product["id"], "description": "Consulting", "quantity": "3", "unit": "hour",
                 "unit_price": "95.50", "tax_rate": "21"},
                {"description": "Travel costs, not taxed", "quantity": "1", "unit_price": "40.005", "tax_rate": "0"},
            ], **extra}
    r = client.post("/api/invoices", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _text(pdf: bytes) -> str:
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def test_invoice_lifecycle(client):
    company, customer, product = _setup(client, "Invoice Seller BV")
    inv = _draft(client, company, customer, product, notes="Thank you for your business.",
                 terms="Pay within 14 days.")
    # 3 × 95.50 = 286.50 + 21% = 60.17 (rounded); 40.005 → 40.01 with no tax.
    assert (inv["status"], inv["subtotal"], inv["tax_total"], inv["total"]) == ("draft", "326.51", "60.17", "386.68")
    assert inv["invoice_number"] is None

    edit = client.put(f"/api/invoices/{inv['id']}", json={
        "customer_id": customer["id"], "invoice_date": TODAY.isoformat(),
        "due_date": (TODAY + timedelta(days=30)).isoformat(), "currency": "EUR",
        "lines": [{"description": "Consulting", "quantity": "2", "unit_price": "100", "tax_rate": "21"}]})
    assert edit.status_code == 200, edit.text
    assert edit.json()["total"] == "242.00"

    issued = client.post(f"/api/invoices/{inv['id']}/issue")
    assert issued.status_code == 200, issued.text
    issued = issued.json()
    assert issued["invoice_number"] == f"INV-{TODAY.year}-0001"
    assert issued["status"] == "issued"
    assert issued["seller"]["name"] == "Invoice Seller BV"

    # Issued invoices are locked.
    assert client.put(f"/api/invoices/{inv['id']}", json={
        "customer_id": customer["id"], "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]}).status_code == 409
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 409
    assert client.post(f"/api/invoices/{inv['id']}/issue").status_code == 409

    # The next one gets the next number.
    second = _draft(client, company, customer, product)
    assert client.post(f"/api/invoices/{second['id']}/issue").json()["invoice_number"] == f"INV-{TODAY.year}-0002"

    # Payments: partial, too much, the rest.
    part = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "100", "reference": "BANK-1"})
    assert part.status_code == 201 and part.json()["status"] == "partially_paid"
    assert part.json()["balance_due"] == "142.00"
    assert client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "142.01"}).status_code == 422
    paid = client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "142"})
    assert paid.json()["status"] == "paid" and paid.json()["balance_due"] == "0.00"
    assert client.post(f"/api/invoices/{inv['id']}/void").status_code == 409

    summary = client.get("/api/invoices/summary", params={"company_id": company["id"]}).json()
    assert summary["paid"] == {"EUR": "242.00"}
    assert summary["outstanding"] == {"EUR": "386.68"}

    listed = client.get("/api/invoices", params={"company_id": company["id"], "status": "paid"}).json()
    assert [x["id"] for x in listed] == [inv["id"]]
    assert client.get("/api/invoices", params={"q": "Łódź"}).status_code == 200


def test_invoice_validation(client):
    company, customer, product = _setup(client, "Validation Seller BV")
    base = {"company_id": company["id"], "customer_id": customer["id"], "invoice_date": TODAY.isoformat(),
            "due_date": TODAY.isoformat(), "currency": "EUR",
            "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]}
    assert client.post("/api/invoices", json={**base, "lines": []}).status_code == 422
    assert client.post("/api/invoices", json={**base, "due_date": (TODAY - timedelta(days=1)).isoformat()}
                       ).status_code == 422
    assert client.post("/api/invoices", json={**base, "currency": "eur"}).status_code == 422
    for bad in ({"quantity": "0"}, {"tax_rate": "101"}, {"description": ""}, {"discount_percent": "101"},
                {"vat_code": "19"}):
        line = {**base["lines"][0], **bad}
        assert client.post("/api/invoices", json={**base, "lines": [line]}).status_code == 422, bad
    negative = client.post("/api/invoices", json={**base, "lines": [{**base["lines"][0], "unit_price": "-1"}]})
    assert negative.status_code == 201  # a draft may hold it...
    r = client.post(f"/api/invoices/{negative.json()['id']}/issue")
    assert r.status_code == 422 and any(e["code"] == "negative_total" for e in r.json()["detail"]["errors"])
    other_company, other_customer, other_product = _setup(client, "Other Seller BV")
    assert client.post("/api/invoices", json={**base, "customer_id": other_customer["id"]}).status_code == 404
    line = {**base["lines"][0], "product_id": other_product["id"]}
    assert client.post("/api/invoices", json={**base, "lines": [line]}).status_code == 404
    assert client.post("/api/products", json={"company_id": company["id"], "name": "consulting",
                                              "unit_price": "1", "currency": "EUR"}).status_code == 409


def test_issue_needs_business_country(client):
    company = _company(client, "No Country BV")
    customer = client.post("/api/invoice-customers", json={"company_id": company["id"], "name": "Buyer"}).json()
    inv = client.post("/api/invoices", json={
        "company_id": company["id"], "customer_id": customer["id"], "invoice_date": TODAY.isoformat(),
        "due_date": TODAY.isoformat(), "currency": "EUR",
        "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]}).json()
    r = client.post(f"/api/invoices/{inv['id']}/issue")
    assert r.status_code == 422 and "country" in r.json()["detail"]


def test_invoice_pdf_shows_everything(client):
    company, customer, product = _setup(client, "PDF Seller BV")
    long_desc = ("Monthly bookkeeping, VAT return preparation, payroll for twelve employees and a review "
                 "of the annual accounts with the owner, including travel to the office in Utrecht")
    inv = _draft(client, company, customer, product, notes="Thank you for your business.",
                 terms="Pay within 14 days to the IBAN above.")
    client.put(f"/api/invoices/{inv['id']}", json={
        "customer_id": customer["id"], "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "notes": "Thank you for your business.", "terms": "Pay within 14 days to the IBAN above.",
        "lines": [{"description": long_desc, "quantity": "1", "unit_price": "1234.5", "tax_rate": "21"}]
        + [{"description": f"Line {i}", "quantity": "2", "unit_price": "10", "tax_rate": "9"} for i in range(25)]})
    client.post(f"/api/invoices/{inv['id']}/issue")
    r = client.get(f"/api/invoices/{inv['id']}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    open("/tmp/claude-0/s/069241546965/scratchpad/inv/invoice.pdf", "wb").write(r.content)
    text = _text(r.content)
    for expected in ("PDF Seller BV", "Łódź Café Müller & Søn", "Hauptstraße 5", "Line 24", "travel to the office",
                     "€ 1.234,50", "Thank you for your business.", "Pay within 14 days", "NL91 ABNA 0417 1643 00",
                     f"INV-{TODAY.year}-"):
        assert expected in text, expected
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        for page in doc:  # nothing runs off the right edge of the page
            for x0, y0, x1, y1, word, *_ in page.get_text("words"):
                assert x1 <= page.rect.width - 20, (word, x1)


def test_send_invoice_by_email(client):
    company, customer, product = _setup(client, "Email Seller BV")
    inv = _draft(client, company, customer, product)
    assert client.post(f"/api/invoices/{inv['id']}/send").status_code == 409  # draft
    client.post(f"/api/invoices/{inv['id']}/issue")
    r = client.post(f"/api/invoices/{inv['id']}/send")
    assert r.status_code == 503  # email not configured: clear message, nothing marked sent
    assert client.get(f"/api/invoices/{inv['id']}").json()["sent_at"] is None
    with patch("app.api.routes.invoicing.send_email", return_value="em_1") as send:
        r = client.post(f"/api/invoices/{inv['id']}/send")
    assert r.status_code == 200 and r.json()["status"] == "sent"
    kwargs = send.call_args.kwargs
    assert kwargs["recipient"] == "ap@buyer.example" and kwargs["attachments"][0][1].startswith(b"%PDF")
    assert inv["invoice_number"] is None and "Email Seller BV" in kwargs["subject"]


def test_business_with_issued_invoices_cannot_be_deleted(client):
    company, customer, product = _setup(client, "Keep Records BV")
    draft = _draft(client, company, customer, product)
    issued = _draft(client, company, customer, product)
    client.post(f"/api/invoices/{issued['id']}/issue")
    r = client.delete(f"/api/companies/{company['id']}", params={"confirm_name": "Keep Records BV"})
    assert r.status_code == 409 and "issued invoice" in r.json()["detail"]
    assert client.get(f"/api/invoices/{issued['id']}").status_code == 200

    only_drafts, c2, p2 = _setup(client, "Drafts Only BV")
    d2 = _draft(client, only_drafts, c2, p2)
    r = client.delete(f"/api/companies/{only_drafts['id']}", params={"confirm_name": "Drafts Only BV"})
    assert r.status_code == 200
    assert client.get(f"/api/invoices/{d2['id']}").status_code == 404
    assert draft  # the first business keeps its draft too
