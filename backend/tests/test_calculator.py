"""The invoice calculator: an editable sheet of the invoice's figures, written back into the PDF."""

import pymupdf

from app.services.samples import make_weight_invoice
from tests.test_calculation import _job


def _cell(sheet, row, col):
    if row == "totals":
        return sheet["totals"][col]
    return next(line for line in sheet["lines"] if line["key"] == row)["cells"][col]


def _send(row, col, cell, value, **extra):
    return {"row": row, "col": col, "field_id": cell["field_id"], "page": cell["page"], "rect": cell["rect"],
            "line_text": cell.get("line_text"), "original": cell["original"], "value": value, **extra}


def test_sheet_and_apply(client):
    _doc, _job_, base = _job(client, make_weight_invoice(), "calc1.pdf")
    sheet = client.get(f"{base}/calculator").json()
    assert sheet["decimal"] == ","
    assert [line["key"] for line in sheet["lines"]] == ["line_1", "line_2", "line_3"]
    assert sheet["lines"][0]["unit"] == "kg"
    assert _cell(sheet, "line_1", "unit_price")["value"] == "€ 2,40"
    assert _cell(sheet, "totals", "total")["value"] == "€ 348,53"

    cells = [
        _send("line_1", "unit_price", _cell(sheet, "line_1", "unit_price"), "€ 2,65", label="Line 1 price per kg"),
        _send("line_1", "amount", _cell(sheet, "line_1", "amount"), "€ 331,25", computed=True,
              reason="125,0 kg × € 2,65", label="Line 1 amount"),
        _send("totals", "subtotal", _cell(sheet, "totals", "subtotal"), "€ 351,00", computed=True,
              reason="Sum of 3 lines", label="Subtotal"),
        _send("totals", "vat_amount", _cell(sheet, "totals", "vat_amount"), "€ 31,59", computed=True,
              reason="9% of € 351,00", label="VAT"),
        _send("totals", "total", _cell(sheet, "totals", "total"), "€ 380,00", locked=True, label="Total"),
    ]
    r = client.post(f"{base}/calculator", json={"cells": cells})
    assert r.status_code == 200, r.text
    changes = r.json()["changes"]
    assert len(changes) == 5 and all(c["source"] == "calculator" for c in changes)
    assert not [c for c in changes if c.get("auto") == "totals"]  # the sheet is in charge, nothing overrides it
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    text = pymupdf.open(stream=client.get(f"{base}/preview").content, filetype="pdf")[0].get_text()
    assert "€ 2,65" in text and "€ 331,25" in text and "€ 380,00" in text

    rows = client.get(f"{base}/calculation").json()["rows"]
    assert rows[0]["by"] == "you" and rows[0]["old"] == "€ 2,40"
    assert next(r for r in rows if r["field_type"] == "line_item_amount")["why"] == "125,0 kg × € 2,65"
    assert next(r for r in rows if r["field_type"] == "total")["by"] == "you"  # typed over: the user's figure

    # the sheet reopens with the new values, and the locked total stays locked
    sheet = client.get(f"{base}/calculator").json()
    assert _cell(sheet, "line_1", "unit_price")["value"] == "€ 2,65"
    assert _cell(sheet, "totals", "total")["value"] == "€ 380,00" and _cell(sheet, "totals", "total")["locked"]

    # putting a figure back to its original removes its change
    r = client.post(f"{base}/calculator", json={"cells": [
        _send("totals", "total", _cell(sheet, "totals", "total"), "€ 348,53")]})
    assert not [c for c in r.json()["changes"] if c.get("field_type") == "total"]


def test_figures_linked_from_the_page(client):
    # columns that aren't recognised: no line items detected, the user links numbers by clicking them
    pdf = make_weight_invoice(headers=("Artikelomschr.", "Netto", "Kilotarief", "Regel"))
    _doc, _job_, base = _job(client, pdf, "calc2.pdf")
    sheet = client.get(f"{base}/calculator").json()
    assert sheet["lines"] == []
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    price = list(page.search_for("€ 2,40")[0])
    cell = {"field_id": None, "page": 0, "rect": price, "line_text": "€ 2,40", "original": "€ 2,40"}
    r = client.post(f"{base}/calculator", json={"cells": [
        _send("extra_1", "unit_price", cell, "€ 2,65", label="Line 1 price")]})
    assert r.status_code == 200, r.text
    assert r.json()["changes"][0]["new_text"] == "€ 2,65"
    sheet = client.get(f"{base}/calculator").json()
    assert sheet["lines"][0]["key"] == "extra_1"
    assert sheet["lines"][0]["cells"]["unit_price"]["value"] == "€ 2,65"
    bad = client.post(f"{base}/calculator", json={"cells": [
        _send("extra_1", "amount", {**cell, "original": "€ 9,99"}, "€ 1,00", label="Line 1 amount")]})
    assert bad.status_code == 400


def test_vat_base_follows_the_subtotal(client):
    from app.services.samples import make_pieces_and_kg_invoice
    _doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "calc-base.pdf")
    sheet = client.get(f"{base}/calculator").json()
    assert len(sheet["lines"]) == 4 and _cell(sheet, "line_1", "quantity")["value"] == "27,08"
    r = client.post(f"{base}/calculator", json={"cells": [
        _send("totals", "subtotal", _cell(sheet, "totals", "subtotal"), "€900,00", label="Subtotal")]})
    assert r.status_code == 200, r.text
    base_change = next(c for c in r.json()["changes"] if str((c.get("calc_cell") or ["", ""])[1]).startswith("follow:")
                       and c["field_label"] == "VAT charged on")
    assert base_change["new_text"] == "€900,00" and base_change["original_text"] == "€881,30"
