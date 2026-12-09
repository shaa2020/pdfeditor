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
