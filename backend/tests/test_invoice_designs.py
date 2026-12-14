"""Invoice designs: every business picks one, and every design prints the same invoice content."""

import pymupdf
import pytest

from app.services.invoice_themes import THEMES
from tests.test_dutch_invoicing import _company, _customer, _invoice, _issue


def _pdf(client, inv, **params):
    r = client.get(f"/api/invoices/{inv['id']}/pdf", params=params)
    assert r.status_code == 200
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        text = " ".join(" ".join(p.get_text() for p in doc).split())
        fills = {d.get("fill") for p in doc for d in p.get_drawings() if d.get("fill")}
    return r, text, fills


def test_at_least_ten_designs_are_offered(client):
    designs = client.get("/api/invoice-designs").json()
    assert len(designs) >= 10
    assert designs[0]["key"] == "classic"
    assert {d["key"] for d in designs} == set(THEMES)
    assert all(d["name"] and d["description"] and d["accent"].startswith("#") for d in designs)


def test_business_chooses_a_design(client):
    company = _company(client, "Design BV", bic="ABNANL2A")
    assert company["invoice_template"] == "classic"
    r = client.put(f"/api/companies/{company['id']}", json={"name": "Design BV", "invoice_template": "bordeaux"})
    assert r.status_code == 200 and r.json()["invoice_template"] == "bordeaux"
    # Saving other settings without the field keeps the chosen design.
    r = client.put(f"/api/companies/{company['id']}", json={"name": "Design BV", "phone": "020 123"})
    assert r.json()["invoice_template"] == "bordeaux"
    r = client.put(f"/api/companies/{company['id']}", json={"name": "Design BV", "invoice_template": "nope"})
    assert r.status_code == 422


@pytest.mark.parametrize("key", list(THEMES))
def test_every_design_prints_the_same_content(client, key):
    company = _company(client, f"Theme {key} BV", bic="ABNANL2A")
    r = client.put(f"/api/companies/{company['id']}", json={**company, "invoice_template": key})
    assert r.status_code == 200, r.text
    inv = _issue(client, _invoice(client, company, _customer(client, company), supply_date=None))
    _, text, fills = _pdf(client, inv)
    for expected in (inv["invoice_number"], "Betaalgegevens", "Scan om te betalen", "Te betalen",
                     "NL91 ABNA 0417 1643 00", "Pagina 1 van 1"):
        assert expected in text, (key, expected)
    assert (0.0, 0.0, 0.0) in fills  # the QR code's modules


def test_preview_in_another_design_and_inline(client):
    company = _company(client, "Preview BV")
    inv = _invoice(client, company, _customer(client, company), supply_date=None)
    r, _, classic = _pdf(client, inv)
    assert r.headers["content-disposition"].startswith("attachment")
    r, _, bold = _pdf(client, inv, template="bold", inline="true")
    assert r.headers["content-disposition"].startswith("inline")
    assert classic != bold
    # An unknown design falls back to the business's own.
    _, _, fallback = _pdf(client, inv, template="nope")
    assert fallback == classic
