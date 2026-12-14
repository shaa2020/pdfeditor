"""Adding a line to an invoice: written like the last line, the content below moves down, the totals follow."""

import pymupdf

from app.services.samples import make_cash_and_carry_invoice, make_pieces_and_kg_invoice
from tests.test_calculation import _job


def _words(pdf: bytes, text: str):
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    return [w for w in page.get_text("words") if w[4] == text]


def _preview(client, base) -> bytes:
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    return client.get(f"{base}/preview").content


def test_add_line_to_kg_invoice(client):
    doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "addline-kg.pdf")
    info = client.get(f"{base}/lines").json()
    assert info["available"] and info["rows"] == 4
    original = client.get(f"{base}/preview").content

    r = client.post(f"{base}/lines", json={"description": "Extra kip", "quantity": "10", "unit_price": "5"})
    assert r.status_code == 200, r.text
    changes = r.json()["changes"]
    line = next(c for c in changes if c["kind"] == "add_line")
    assert line["line_values"]["amount"].endswith("50,00")
    labels = {c["field_label"]: c["new_text"] for c in changes if c.get("auto") == "totals"}
    assert labels.get("Subtotal") == "€931,30"  # 881,30 + 50,00

    pdf = _preview(client, base)
    text = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "Extra kip" in text and "€931,30" in text and "10,00" in text
    # the subtotal row moved down, below the new line
    before = _words(original, "Totaalbedrag")
    after = _words(pdf, "Totaalbedrag")
    assert before and after and after[0][1] > before[0][1] + 5
    new_line_y = _words(pdf, "Extra")[0][1]
    assert new_line_y < after[0][1]

    rows = client.get(f"{base}/calculation").json()["rows"]
    assert any(r["label"].startswith("New line") for r in rows)


def test_add_line_to_cash_and_carry_invoice(client):
    _doc, _job_, base = _job(client, make_cash_and_carry_invoice(), "addline-cc.pdf")
    r = client.post(f"{base}/lines", json={"description": "Water 6x1,5L", "quantity": "2", "unit_price": "3.50"})
    assert r.status_code == 200, r.text
    pdf = _preview(client, base)
    text = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "Water" in text and "7.00" in text and "2.00" in text


def test_add_line_needs_a_line_table(client):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Just a letter, no invoice lines.")
    _doc, _job_, base = _job(client, pdf.tobytes(), "addline-none.pdf")
    assert client.get(f"{base}/lines").json() == {"available": False}
    r = client.post(f"{base}/lines", json={"description": "x", "amount": "5"})
    assert r.status_code == 400


def test_moved_totals_are_shown_where_they_are_now(client):
    _doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "addline-moved.pdf")
    changes = client.post(f"{base}/lines", json={"description": "Extra", "quantity": "1", "unit_price": "5"}).json()["changes"]
    total = next(c for c in changes if c.get("auto") == "totals" and c["field_label"] == "Total")
    results = {r["id"]: r for r in client.get(f"{base}/preview-results").json()}
    assert results[total["id"]]["inserted_rect"][1] > total["rect"][1] + 5


def _table_pdf(rows, title="Pakbon", total=None, extra=None) -> bytes:
    """A plain table without invoice words: description, quantity, price, amount."""
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((50, 60), title, fontsize=14)
    y = 120
    for x, h in ((50, "Omschrijving"), (300, "Aantal"), (380, "Prijs"), (480, "Bedrag")):
        page.insert_text((x, y), h, fontsize=10, fontname="hebo")
    for desc, qty, price, amt in rows:
        y += 16
        page.insert_text((50, y), desc, fontsize=10)
        for right, text in ((330, qty), (420, price), (530, amt)):
            w = pymupdf.get_text_length(text, fontsize=10)
            page.insert_text((right - w, y), text, fontsize=10)
    if total:
        w = pymupdf.get_text_length(total, fontsize=10)
        page.insert_text((380, y + 40), "Totaal", fontsize=10)
        page.insert_text((530 - w, y + 40), total, fontsize=10)
    if extra:
        page.insert_text((50, 800), extra, fontsize=8)
    return pdf.tobytes()


def test_table_found_from_the_layout(client):
    data = _table_pdf([("Schroeven 4x40", "10", "0.25", "2.50"), ("Pluggen 6mm", "20", "0.10", "2.00")],
                      total="4.50", extra="Bedankt voor uw bestelling")
    _doc, _job_, base = _job(client, data, "addline-layout.pdf")
    info = client.get(f"{base}/lines").json()
    assert info["available"], info
    roles = {c["role"]: c for c in info["columns"]}
    assert roles["amount"]["label"] == "Bedrag" and roles["quantity"]["example"] == "20"
    r = client.post(f"{base}/lines", json={"values": {"description": "Ringen", "quantity": "5", "unit_price": "0.2"}})
    assert r.status_code == 200, r.text
    line = next(c for c in r.json()["changes"] if c["kind"] == "add_line")
    assert line["line_values"]["amount"] == "1.00" and line["line_values"]["unit_price"] == "0.20"
    pdf = _preview(client, base)
    ringen, totaal = _words(pdf, "Ringen")[0], _words(pdf, "Totaal")[0]
    assert ringen[3] < totaal[1] and abs(ringen[3] - _words(pdf, "Pluggen")[0][3] - 16) < 2
    assert _words(pdf, "Bedankt")[0][1] > 790  # the footer stays where it was


def test_add_a_line_under_a_row_the_user_points_at(client):
    data = _table_pdf([("Schroeven", "10", "0.25", "2.50"), ("Pluggen", "20", "0.10", "2.00")])
    _doc, _job_, base = _job(client, data, "addline-anchor.pdf")
    anchor = {"page": 0, "rect": [40, 126, 560, 140]}  # over the first row
    info = client.post(f"{base}/lines/info", json={"anchor": anchor}).json()
    assert info["available"] and next(c for c in info["columns"] if c["role"] == "description")["example"] == "Schroeven"
    r = client.post(f"{base}/lines", json={"anchor": anchor, "values": {"description": "Ringen", "amount": "1"}})
    assert r.status_code == 200, r.text
    pdf = _preview(client, base)
    assert _words(pdf, "Schroeven")[0][1] < _words(pdf, "Ringen")[0][1] < _words(pdf, "Pluggen")[0][1]


def test_other_columns_are_copied_as_typed(client):
    _doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "addline-btw.pdf")
    info = client.get(f"{base}/lines").json()
    btw = next(c for c in info["columns"] if c["label"] == "BTW")
    r = client.post(f"{base}/lines", json={"values": {"description": "Extra", "quantity": "1", "unit_price": "5",
                                                       btw["key"]: "Laag"}})
    assert r.status_code == 200, r.text
    pdf = _preview(client, base)
    assert len(_words(pdf, "Laag")) == 6  # 4 lines + the VAT line + the new line


def test_no_lines_on_bank_statements(client):
    data = _table_pdf([("Betaling Albert Heijn", "1", "12.50", "12.50")], title="Rekeningafschrift",
                      extra="Beginsaldo 100,00")
    _doc, _job_, base = _job(client, data, "addline-statement.pdf")
    info = client.get(f"{base}/lines").json()
    assert not info["available"] and "bank statement" in info["reason"]
    r = client.post(f"{base}/lines", json={"values": {"description": "x", "amount": "1"}})
    assert r.status_code == 400


def _typed_table(last_type: str, gap_type: float) -> bytes:
    pdf = pymupdf.open()
    page = pdf.new_page()
    heads = ((50, "Code"), (50 + gap_type, "Type"), (200, "Omschrijving"), (420, "Aantal"), (480, "Bedrag"))
    for x, h in heads:
        page.insert_text((x, 120), h, fontsize=10, fontname="hebo")
    rows = [("A1", "Dienst", "Montage", "2", "80.00"), ("B7", last_type, "Materiaal", "1", "25.00")]
    y = 120
    for code, typ, desc, qty, amt in rows:
        y += 16
        page.insert_text((50, y), code, fontsize=10)
        if typ:
            page.insert_text((50 + gap_type, y), typ, fontsize=10)
        page.insert_text((200, y), desc, fontsize=10)
        for right, text in ((450, qty), (530, amt)):
            page.insert_text((right - pymupdf.get_text_length(text, fontsize=10), y), text, fontsize=10)
    return pdf.tobytes()


def test_a_column_empty_on_the_last_line_is_offered(client):
    _doc, _job_, base = _job(client, _typed_table("", 100), "addline-type.pdf")
    info = client.get(f"{base}/lines").json()
    labels = [c["label"] for c in info["columns"]]
    assert labels == ["Code", "Type", "Omschrijving", "Aantal", "Bedrag"], labels
    typ = next(c for c in info["columns"] if c["label"] == "Type")
    r = client.post(f"{base}/lines", json={"values": {typ["key"]: "Product", "description": "Schroeven", "amount": "5"}})
    assert r.status_code == 200, r.text
    pdf = _preview(client, base)
    product, dienst = _words(pdf, "Product")[0], _words(pdf, "Dienst")[0]
    assert abs(product[0] - dienst[0]) < 1.5  # written in the Type column


def test_columns_printed_close_together_are_split(client):
    _doc, _job_, base = _job(client, _typed_table("Product", 32), "addline-close.pdf")
    info = client.get(f"{base}/lines").json()
    labels = [c["label"] for c in info["columns"]]
    assert "Code" in labels and "Type" in labels, labels
    assert next(c for c in info["columns"] if c["label"] == "Type")["example"] == "Product"


def test_saving_a_document_with_an_added_line(client):
    from tests.test_api import _ensure_checker

    checker = _ensure_checker(client)
    doc, job, base = _job(client, make_pieces_and_kg_invoice(), "addline-save.pdf")
    r = client.post(f"{base}/lines", json={"values": {"description": "Extra kip", "quantity": "10", "unit_price": "5"}})
    assert r.status_code == 200, r.text
    client.post(f"{base}/changes/decide", json={"status": "approved"})
    # a new line with an amount is a financial change: a second person approves it
    assert client.post(f"{base}/commit").json()["status"] == "awaiting_approval"
    job_id = base.split("/")[3]
    item_id = base.split("/")[5]
    r = checker.post(f"/api/jobs/{job_id}/items/{item_id}/approval", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    detail = client.get(f"/api/documents/{doc['id']}").json()
    current = detail["current_version_id"]
    saved = client.get(f"/api/documents/{doc['id']}/file", params={"version_id": current}).content
    text = pymupdf.open(stream=saved, filetype="pdf")[0].get_text()
    assert "Extra kip" in text and "€931,30" in text and "€881,30" not in text
    assert _words(saved, "Extra")[0][1] < _words(saved, "Totaalbedrag")[0][1]
    checker.__exit__(None, None, None)


def test_no_room_for_a_line_is_not_saved_silently(client):
    pdf = pymupdf.open()
    page = pdf.new_page()
    y = 790  # the table ends at the bottom of the page
    for x, h in ((50, "Omschrijving"), (480, "Bedrag")):
        page.insert_text((x, y), h, fontsize=10)
    for desc, amt in (("Montage", "80.00"), ("Materiaal", "25.00")):
        y += 16
        page.insert_text((50, y), desc, fontsize=10)
        page.insert_text((530 - pymupdf.get_text_length(amt, fontsize=10), y), amt, fontsize=10)
    _doc, _job_, base = _job(client, pdf.tobytes(), "addline-noroom.pdf")
    client.put("/api/approvals/settings", json={"enabled": False})
    try:
        r = client.post(f"{base}/lines", json={"values": {"description": "Extra", "amount": "5"}})
        assert r.status_code == 200, r.text
        line = next(c for c in r.json()["changes"] if c["kind"] == "add_line")
        res = next(x for x in client.get(f"{base}/preview-results").json() if x["id"] == line["id"])
        assert "no room" in res["error"]
        client.post(f"{base}/changes/decide", json={"status": "approved"})
        r = client.post(f"{base}/commit")
        assert r.status_code == 422 and "new line could not be added" in r.text
    finally:
        client.put("/api/approvals/settings", json={"enabled": True})


def test_added_line_can_be_moved(client):
    _doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "addline-move.pdf")
    r = client.post(f"{base}/lines", json={"description": "Extra kip", "quantity": "10", "unit_price": "5"})
    line = next(c for c in r.json()["changes"] if c["kind"] == "add_line")
    pdf = _preview(client, base)
    before = _words(pdf, "Extra")[0]

    r = client.patch(f"{base}/changes/{line['id']}", json={"dx": 12, "dy": -3})
    assert r.status_code == 200, r.text
    moved = next(c for c in r.json()["changes"] if c["id"] == line["id"])
    assert moved["dx"] == 12 and moved["dy"] == -3
    after = _words(client.get(f"{base}/preview").content, "Extra")[0]
    assert abs(after[0] - before[0] - 12) < 1.5
    assert abs(after[1] - before[1] + 3) < 1.5


def test_one_part_of_an_added_line_can_be_moved(client):
    _doc, _job_, base = _job(client, make_pieces_and_kg_invoice(), "addline-part.pdf")
    r = client.post(f"{base}/lines", json={"description": "Extra kip", "quantity": "10", "unit_price": "5"})
    line = next(c for c in r.json()["changes"] if c["kind"] == "add_line")
    desc = next(c for c in line["cells"] if c["text"] == "Extra kip")
    assert desc["label"]
    pdf = _preview(client, base)
    extra0, amount0 = _words(pdf, "Extra")[0], _words(pdf, "€50,00")[0]

    r = client.patch(f"{base}/changes/{line['id']}", json={"cell": desc["column"], "dx": 30, "dy": 2})
    assert r.status_code == 200, r.text
    moved = next(c for c in r.json()["changes"] if c["id"] == line["id"])
    assert next(c for c in moved["cells"] if c["column"] == desc["column"])["dx"] == 30
    assert not moved.get("dx")  # the line itself stayed put
    pdf = client.get(f"{base}/preview").content
    extra1, amount1 = _words(pdf, "Extra")[0], _words(pdf, "€50,00")[0]
    assert abs(extra1[0] - extra0[0] - 30) < 1.5 and abs(extra1[1] - extra0[1] - 2) < 1.5
    assert abs(amount1[0] - amount0[0]) < 0.5 and abs(amount1[1] - amount0[1]) < 0.5

    bad = client.patch(f"{base}/changes/{line['id']}", json={"cell": "nope", "dx": 1})
    assert bad.status_code == 400
