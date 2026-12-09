"""Per-unit invoices (price per kg), the calculation record and per-company column names."""

from decimal import Decimal

import pymupdf

from app.services import fields as field_service
from app.services import pdf_engine
from app.services.calculation import build_record, mapped_value, to_csv
from app.services.samples import make_weight_invoice
from app.services.totals import format_like
from app.services.validation import parse_amount
from tests.test_api import make_company, upload


def _detect(pdf: bytes, custom=None):
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    return field_service.detect_fields(pdf_engine.extract_lines(doc), {p.number: p.rect.width for p in doc},
                                       custom_headers=custom)


def test_amounts_with_units_and_long_decimals():
    assert parse_amount("12,5 kg") == Decimal("12.5")
    assert parse_amount("0,750 kg") == Decimal("0.750")
    assert parse_amount("€ 2,4500") == Decimal("2.4500")
    assert parse_amount("1.234") == Decimal("1234")
    assert parse_amount("12,500") == Decimal("12500")
    assert parse_amount("12,500", ",") == Decimal("12.500")  # the invoice writes money as 1.234,56
    assert format_like("€ 2,40/kg", Decimal("2.65")) == "€ 2,65/kg"
    assert format_like("0,750 kg", Decimal("1.2")) == "1,200 kg"


def test_weight_headers_are_recognised():
    for header, role in [("Gewicht (kg)", "quantity"), ("Kg", "quantity"), ("Netto kg", "quantity"),
                         ("Uren", "quantity"), ("Prijs per kg", "unit_price"), ("€/kg", "unit_price"),
                         ("Uurtarief", "unit_price"), ("Bedrag", "amount"), ("Omschrijving", "description")]:
        assert field_service.header_role(header) == role, header
    found = _detect(make_weight_invoice())
    rows = {}
    for f in found:
        if f.group:
            rows.setdefault(f.group, {})[f.field_type] = f
    assert len(rows) == 3
    assert rows["line_3"]["line_item_quantity"].value == "0,750 kg"
    assert rows["line_1"]["line_item_unit_price"].match["unit"] == "kg"
    assert rows["line_1"]["line_item_quantity"].match["header"] == "Gewicht (kg)"


def test_unknown_headers_need_company_columns():
    pdf = make_weight_invoice(headers=("Artikelomschr.", "Netto", "Kilotarief", "Regel"))
    assert not any(f.group for f in _detect(pdf))
    custom = {"Artikelomschr.": "description", "Netto": "quantity", "Kilotarief": "unit_price", "Regel": "amount"}
    assert len({f.group for f in _detect(pdf, custom) if f.group}) == 3


def test_mapped_value_for_page_edit():
    assert mapped_value("€ 2,40", "Tomaten los 125,0 kg € 2,40 € 300,00", "Tomaten los 125,0 kg € 2,65 € 300,00") \
        == "€ 2,65"


def _job(client, pdf, name, company_id=None):
    doc = upload(client, [(name, pdf)], company_id=company_id)[0]["document"]
    job = client.post("/api/jobs", json={"kind": "single", "document_ids": [doc["id"]]}).json()
    return doc, job, f"/api/jobs/{job['id']}/items/{job['items'][0]['id']}"


def test_price_per_kg_flows_into_totals_and_record(client):
    doc, job, base = _job(client, make_weight_invoice(), "kg.pdf")
    fields = client.get(f"{base}/fields").json()
    price = next(f for f in fields if f["field_type"] == "line_item_unit_price" and f["group"] == "line_1")
    assert price["value"] == "€ 2,40"
    client.post(f"{base}/changes/field", json={"field_id": price["id"], "new_value": "€ 2,65"})
    sug = {s["field_type"]: s for s in client.get(f"{base}/totals").json()}
    # 125 kg x 2,65 = 331,25; subtotal 331,25 + 13,75 + 6,00 = 351,00; 9% VAT = 31,59; total 382,59
    assert sug["line_item_amount"]["new"] == "€ 331,25"
    assert sug["line_item_amount"]["reason"] == "125,0 kg × € 2,65"
    assert sug["subtotal"]["new"] == "€ 351,00"
    assert sug["vat_amount"]["new"] == "€ 31,59" and sug["vat_amount"]["reason"] == "9% of € 351,00"
    assert sug["total"]["new"] == "€ 382,59" and sug["total"]["reason"] == "€ 351,00 + € 31,59"

    calc = client.get(f"{base}/calculation").json()
    assert [r["label"] for r in calc["rows"]] == ["Line 1 price per kg (Tomaten los)"]
    assert len(calc["outdated"]) == 4

    client.post(f"{base}/changes/totals")
    calc = client.get(f"{base}/calculation").json()
    assert calc["outdated"] == []
    rows = calc["rows"]
    assert [r["field_type"] for r in rows] == ["line_item_unit_price", "line_item_amount", "subtotal",
                                                "vat_amount", "total"]
    assert rows[0] == {**rows[0], "old": "€ 2,40", "new": "€ 2,65", "difference": "+€ 0,25", "by": "you",
                       "why": "Edited by you"}
    assert rows[1]["why"] == "125,0 kg × € 2,65" and rows[1]["difference"] == "+€ 31,25"
    assert rows[4]["old"] == "€ 348,53" and rows[4]["new"] == "€ 382,59"

    client.post(f"{base}/changes/decide", json={"status": "approved"})
    before = client.get("/api/approvals/settings").json()["enabled"]
    client.put("/api/approvals/settings", json={"enabled": False})  # another test may have added a 2nd user
    try:
        r = client.post(f"{base}/commit")
    finally:
        client.put("/api/approvals/settings", json={"enabled": before})
    assert r.status_code == 200 and r.json()["status"] == "completed", r.text
    versions = client.get(f"/api/documents/{doc['id']}/versions").json()
    saved = max(versions, key=lambda v: v["version_number"])
    assert len(saved["calculation"]) == 5 and saved["calculation"][4]["new"] == "€ 382,59"
    csv = client.get(f"/api/documents/{doc['id']}/versions/{saved['id']}/calculation.csv")
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    text = csv.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Figure;Old value;New value;Difference")
    assert "Line 1 price per kg (Tomaten los);€ 2,40;€ 2,65;+€ 0,25;Edited by you" in text
    logs = client.get("/api/audit", params={"entity_id": doc["id"]}).json()
    items = logs["items"] if isinstance(logs, dict) else logs
    edited = next(e for e in items if e["action"] == "document.edited")
    assert len(edited["details"]["calculation"]) == 5


def test_page_edit_of_a_quantity_counts(client):
    _doc, _job_, base = _job(client, make_weight_invoice(), "kg2.pdf")
    fields = client.get(f"{base}/fields").json()
    qty = next(f for f in fields if f["field_type"] == "line_item_quantity" and f["group"] == "line_2")
    r = client.post(f"{base}/changes/region", json={"page": qty["page"], "rect": qty["rect"], "new_text": "20,0 kg"})
    assert r.status_code == 200, r.text
    sug = {s["field_type"]: s["new"] for s in client.get(f"{base}/totals").json()}
    assert sug["line_item_amount"] == "€ 22,00"  # 20 kg x 1,10


def test_company_columns_are_remembered(client):
    company = make_company(client, "Kilo Leverancier B.V.")
    pdf = make_weight_invoice(headers=("Artikelomschr.", "Netto", "Kilotarief", "Regel"))
    doc, _job_, base = _job(client, pdf, "custom.pdf", company_id=company["id"])
    assert not any(f["group"] for f in client.get(f"{base}/fields").json())
    cells = client.post(f"/api/documents/{doc['id']}/table-columns/cells",
                        json={"page": 0, "rect": [30, 205, 570, 228]}).json()["cells"]
    assert [c["text"] for c in cells] == ["Artikelomschr.", "Netto", "Kilotarief", "Regel"]
    bad = client.put(f"/api/documents/{doc['id']}/table-columns", json={"columns": {"Netto": "quantity"}})
    assert bad.status_code == 422
    r = client.put(f"/api/documents/{doc['id']}/table-columns", json={"columns": {
        "Artikelomschr.": "description", "Netto": "quantity", "Kilotarief": "unit_price", "Regel": "amount"}})
    assert r.status_code == 200, r.text
    assert len([f for f in r.json()["fields"] if f["field_type"] == "line_item_amount"]) == 3
    # the open edit sees the new line items, and the next invoice from this company is read right away
    assert len({f["group"] for f in client.get(f"{base}/fields").json() if f["group"]}) == 3
    doc2 = upload(client, [("custom2.pdf", pdf)], company_id=company["id"])[0]["document"]
    detail = client.get(f"/api/documents/{doc2['id']}").json()
    assert len([f for f in detail["fields"] if f["field_type"] == "line_item_amount"]) == 3


def test_record_and_csv_units():
    fields = [
        {"id": "q", "field_type": "line_item_quantity", "label": "Quantity", "value": "12,5 kg", "group": "line_1",
         "page": 0, "rect": [0, 0, 1, 1], "match": {"unit": "kg"}},
        {"id": "d", "field_type": "line_item_description", "label": "", "value": "Uien", "group": "line_1",
         "page": 0, "rect": [0, 0, 1, 1], "match": {}},
    ]
    rows = build_record(fields, [{"id": "c", "field_id": "q", "new_text": "13,0 kg", "status": "approved"}])
    assert rows[0]["label"] == "Line 1 weight (Uien)" and rows[0]["difference"] == "+0,5 kg"
    assert "Line 1 weight (Uien);12,5 kg;13,0 kg;+0,5 kg" in to_csv(rows)
