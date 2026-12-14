"""Expenses, reading receipts, and the quarterly VAT return overview."""

from datetime import date

import pymupdf

from app.services.expenses import quarter_bounds, read_receipt
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue

TODAY = date.today()
Q = (TODAY.month - 1) // 3 + 1


def _receipt_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), text, fontsize=11)
    return doc.tobytes()


def test_reading_a_receipt():
    got = read_receipt("Bouwmarkt Jansen\nKassabon\nDatum 03-02-2026\nSchroeven 12,10\n"
                       "BTW 21% 2,10\nTotaal 12,10\nPin 12,10")
    assert got["supplier"] == "Bouwmarkt Jansen" and got["expense_date"] == "2026-02-03"
    assert got["total"] == "12.10" and got["vat_amount"] == "2.10" and got["vat_rate"] == "21"
    got = read_receipt("Coffee Corner\n2026-03-01\nTotal 9.81\n9% included")
    assert got["total"] == "9.81" and got["vat_amount"] == "0.81" and got["vat_rate"] == "9"
    assert read_receipt("")["total"] is None
    assert quarter_bounds(2026, 4) == (date(2026, 10, 1), date(2027, 1, 1))


def test_upload_confirm_and_vat_return(client):
    company = _company(client, "Btw Aangifte BV")
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer))  # 200 + 42 VAT at 21%
    _issue(client, _invoice(client, company, customer, lines=[
        {"description": "Boek", "quantity": "1", "unit_price": "100", "vat_code": "9"}]))
    _invoice(client, company, customer)  # a draft doesn't count

    pdf = _receipt_pdf(f"Kantoor Shop\nDatum {TODAY:%d-%m-%Y}\nBTW 21% 21,00\nTotaal 121,00")
    r = client.post("/api/expenses/upload", data={"company_id": company["id"]},
                    files={"file": ("bon.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["status"] == "draft" and e["supplier"] == "Kantoor Shop" and e["total"] == "121.00"
    assert e["vat_amount"] == "21.00" and e["has_file"]
    assert client.get(f"/api/expenses/{e['id']}/file").content[:5] == b"%PDF-"
    assert client.post("/api/expenses/upload", data={"company_id": company["id"]},
                       files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 415

    # a draft does not count yet
    vat = client.get("/api/vat-return", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q}).json()
    assert vat["input_vat"] == "0.00" and vat["draft_expenses"] == 1
    boxes = {b["box"]: b for b in vat["boxes"]}
    assert boxes["1a"]["base"] == "200.00" and boxes["1a"]["vat"] == "42.00"
    assert boxes["1b"]["base"] == "100.00" and boxes["1b"]["vat"] == "9.00"
    assert vat["output_vat"] == "51.00" and vat["invoice_count"] == 2

    assert client.patch(f"/api/expenses/{e['id']}", json={"vat_amount": "500"}).status_code == 422
    assert client.patch(f"/api/expenses/{e['id']}", json={"status": "confirmed", "category": "office"}).status_code == 200
    r = client.post("/api/expenses", json={"company_id": company["id"], "supplier": "NS", "expense_date": TODAY.isoformat(),
                                           "total": "10.90", "vat_amount": "0.90", "vat_rate": "9", "category": "travel"})
    assert r.status_code == 201, r.text

    vat = client.get("/api/vat-return", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q}).json()
    assert vat["input_vat"] == "21.90" and vat["balance"] == "29.10" and vat["to_pay"] is True

    # a credit note lowers the sales
    note = client.post(f"/api/invoices/{inv['id']}/credit-note").json()
    _issue(client, note)
    vat = client.get("/api/vat-return", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q}).json()
    assert {b["box"]: b for b in vat["boxes"]}["1a"]["vat"] == "0.00"

    csv = client.get("/api/vat-return", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q,
                                                "format": "csv"})
    assert csv.status_code == 200 and "1a;Sales taxed at 21%" in csv.text

    listed = client.get("/api/expenses", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q}).json()
    assert len(listed) == 2
    assert client.delete(f"/api/expenses/{e['id']}").status_code == 200
    assert client.get(f"/api/expenses/{e['id']}/file").status_code == 404


def test_ubl_and_accountant_export(client):
    import io
    import xml.etree.ElementTree as ET
    import zipfile

    company = _company(client, "Peppol BV")
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer, lines=[
        {"description": "Advies", "quantity": "2", "unit_price": "100", "vat_code": "21", "discount_percent": "10"},
        {"description": "Boek", "quantity": "1", "unit_price": "50", "vat_code": "9"}]))
    assert client.get(f"/api/invoices/{_invoice(client, company, customer)['id']}/ubl").status_code == 409
    r = client.get(f"/api/invoices/{inv['id']}/ubl")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    ns = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
    root = ET.fromstring(r.content)
    assert root.tag.endswith("}Invoice")
    assert root.find("cbc:ID", ns).text == inv["invoice_number"]
    assert root.find("cbc:InvoiceTypeCode", ns).text == "380"
    totals = root.find("cac:LegalMonetaryTotal", ns)
    assert totals.find("cbc:TaxExclusiveAmount", ns).text == "230.00"  # 180 + 50
    assert totals.find("cbc:PayableAmount", ns).text == inv["total"].replace(",", "")
    subtotals = root.findall("cac:TaxTotal/cac:TaxSubtotal", ns)
    assert {s.find("cac:TaxCategory/cbc:Percent", ns).text for s in subtotals} == {"21", "9"}
    line_sum = sum(float(x.text) for x in root.findall("cac:InvoiceLine/cbc:LineExtensionAmount", ns))
    assert round(line_sum, 2) == 230.00
    assert root.find("cac:PaymentMeans/cbc:PaymentMeansCode", ns).text == "58"

    note = client.post(f"/api/invoices/{inv['id']}/credit-note").json()
    note = _issue(client, note)
    cn = ET.fromstring(client.get(f"/api/invoices/{note['id']}/ubl").content)
    assert cn.tag.endswith("}CreditNote")
    assert cn.find("cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID", ns).text == inv["invoice_number"]
    assert float(cn.find("cac:LegalMonetaryTotal/cbc:PayableAmount", ns).text) > 0

    client.post("/api/expenses", json={"company_id": company["id"], "supplier": "NS", "expense_date": TODAY.isoformat(),
                                       "total": "10.90", "vat_amount": "0.90"})
    r = client.get("/api/exports/accountant", params={"company_id": company["id"], "year": TODAY.year, "quarter": Q})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    stem = inv["invoice_number"]
    assert {f"sales/pdf/{stem}.pdf", f"sales/ubl/{stem}.xml", "sales/invoices.csv", "purchases/expenses.csv",
            "vat-return.csv", "README.txt"} <= names
    assert "NS" in z.read("purchases/expenses.csv").decode("utf-8-sig")
