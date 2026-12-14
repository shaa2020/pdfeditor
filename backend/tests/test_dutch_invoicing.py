"""Dutch invoicing: invoice types, VAT treatments, the compliance check, credit notes, pro formas, PDFs."""

from datetime import date, timedelta
from decimal import Decimal

import pymupdf

from tests.test_api import make_company

TODAY = date.today()
SELLER = dict(country="Netherlands", address="Keizersgracht 1", postal_code="1015 AA", city="Amsterdam",
              iban="NL91ABNA0417164300", vat_number="NL123456789B01", kvk_number="12345678", legal_form="bv",
              rsin="123456789")


def _company(client, name, **extra):
    return make_company(client, name, **{**SELLER, **extra})


def _customer(client, company, **extra):
    body = {"company_id": company["id"], "name": "Klant BV", "address": "Stationsplein 2", "postal_code": "3511 AA",
            "city": "Utrecht", "country": "Netherlands", "tax_number": "NL987654321B01", "email": "ap@klant.example",
            **extra}
    r = client.post("/api/invoice-customers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _invoice(client, company, customer, lines=None, **extra):
    body = {"company_id": company["id"], "customer_id": customer["id"], "invoice_date": TODAY.isoformat(),
            "due_date": (TODAY + timedelta(days=14)).isoformat(), "currency": "EUR",
            "lines": lines or [{"description": "Advies", "quantity": "2", "unit_price": "100", "vat_code": "21"}],
            **extra}
    r = client.post("/api/invoices", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _issue(client, inv, ok=True):
    r = client.post(f"/api/invoices/{inv['id']}/issue")
    if ok:
        assert r.status_code == 200, r.text
        return r.json()
    assert r.status_code == 422, r.text
    return {e["code"] for e in r.json()["detail"]["errors"]}


def _pdf_text(client, inv):
    r = client.get(f"/api/invoices/{inv['id']}/pdf")
    assert r.status_code == 200
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        return "\n".join(p.get_text() for p in doc)


def test_catalog_has_every_type_and_says_which_are_planned(client):
    cat = client.get("/api/invoice-types").json()
    assert len(cat["types"]) == 49
    planned = {t["key"] for t in cat["types"] if not t["available"]}
    assert planned == {"purchase", "self_billing", "reminder", "demand", "interest_notice", "import", "foreign_vat",
                       "oss", "commercial"}
    assert all(t["planned_reason"] for t in cat["types"] if not t["available"])
    company = _company(client, "Catalog BV")
    customer = _customer(client, company)
    r = client.post("/api/invoices", json={
        "company_id": company["id"], "customer_id": customer["id"], "invoice_type": "reminder",
        "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(), "currency": "EUR",
        "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]})
    assert r.status_code == 422 and "not available" in r.json()["detail"]


def test_multiple_rates_discounts_and_vat_per_rate(client):
    company = _company(client, "Rates BV")
    customer = _customer(client, company)
    inv = _invoice(client, company, customer, lines=[
        {"description": "Software", "quantity": "3", "unit_price": "95.50", "vat_code": "21", "discount_percent": "10"},
        {"description": "Boek", "quantity": "2", "unit_price": "4.95", "vat_code": "9"},
        {"description": "Cursus", "quantity": "1", "unit_price": "40", "vat_code": "exempt"},
    ], supply_date=TODAY.isoformat())
    assert (inv["subtotal"], inv["discount_total"], inv["tax_total"], inv["total"]) == \
        ("307.75", "28.65", "55.04", "362.79")
    assert [(b["code"], b["base"], b["vat"]) for b in inv["vat_breakdown"]] == \
        [("21", "257.85", "54.15"), ("9", "9.90", "0.89"), ("exempt", "40.00", "0.00")]
    issued = _issue(client, inv)
    assert issued["invoice_number"].startswith(f"INV-{TODAY.year}-")
    text = _pdf_text(client, issued)
    for expected in ("FACTUUR", "Btw 21% over € 257,85", "€ 54,15", "Btw 9% over € 9,90", "Totaal incl. btw",
                     "€ 362,79", "KVK: 12345678", "Btw-id: NL123456789B01", "RSIN: 123456789", "10%", "vrij",
                     "Te betalen", "Betaalgegevens"):
        assert expected in text, expected


def test_compliance_blocks_missing_legal_details(client):
    company = make_company(client, "Incomplete BV", country="Netherlands")
    customer = client.post("/api/invoice-customers", json={"company_id": company["id"], "name": "Iemand"}).json()
    inv = _invoice(client, company, customer)
    report = client.get(f"/api/invoices/{inv['id']}/compliance").json()
    assert not report["ok"]
    codes = {e["code"] for e in report["errors"]}
    assert {"seller_address", "seller_vat", "seller_kvk", "customer_address"} <= codes
    assert any(w["code"] == "no_iban" for w in report["warnings"])
    assert _issue(client, inv, ok=False) >= {"seller_vat", "seller_kvk"}
    assert client.get(f"/api/invoices/{inv['id']}").json()["invoice_number"] is None


def test_eu_reverse_charge_and_intra_community_supply(client):
    company = _company(client, "Export BV")
    de = _customer(client, company, name="Kunde GmbH", country="Germany", tax_number="DE123456789",
                   address="Hauptstr. 1", postal_code="10115", city="Berlin")
    services = _invoice(client, company, de, invoice_type="eu_services", supply_date=TODAY.isoformat())
    assert services["vat_treatment"] == "eu_services" and services["tax_total"] == "0.00"
    assert services["lines"][0]["vat_code"] == "eu_services"
    issued = _issue(client, services)
    assert "Btw verlegd" in issued["wording"]["nl"]
    text = _pdf_text(client, issued)
    assert "Btw verlegd" in text and "Btw-id afnemer: DE123456789" in text and "verlegd" in text

    goods = _invoice(client, company, de, invoice_type="eu_goods", supply_date=TODAY.isoformat())
    assert "art. 138 lid 1" in _issue(client, goods)["wording"]["nl"][0]

    nl_customer = _customer(client, company, name="Binnenland BV")
    wrong = _invoice(client, company, nl_customer, invoice_type="eu_goods", supply_date=TODAY.isoformat())
    assert "customer_country_eu" in _issue(client, wrong, ok=False)
    no_vat = _customer(client, company, name="Zonder Btw GmbH", country="DE", tax_number=None,
                       address="a", city="Köln")
    missing = _invoice(client, company, no_vat, invoice_type="eu_services", supply_date=TODAY.isoformat())
    assert "customer_vat" in _issue(client, missing, ok=False)
    consumer = _customer(client, company, name="Herr Müller", country="DE", is_business=False)
    b2c = _invoice(client, company, consumer, invoice_type="eu_services", supply_date=TODAY.isoformat())
    assert "customer_not_business" in _issue(client, b2c, ok=False)


def test_domestic_reverse_charge_construction(client):
    company = _company(client, "Bouw BV")
    customer = _customer(client, company, name="Hoofdaannemer BV")
    inv = _invoice(client, company, customer, invoice_type="construction", vat_treatment="reverse_charge_domestic",
                   reference="Project Kade 12", supply_date=TODAY.isoformat())
    assert inv["tax_total"] == "0.00"
    assert _issue(client, inv)["wording"]["nl"] == ["Btw verlegd"]
    bad = client.post("/api/invoices", json={
        "company_id": company["id"], "customer_id": customer["id"], "invoice_type": "construction",
        "vat_treatment": "eu_goods", "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]})
    assert bad.status_code == 422  # a treatment this type doesn't allow


def test_export_needs_customer_outside_eu(client):
    company = _company(client, "Wereld BV")
    us = _customer(client, company, name="Acme Inc", country="United States", tax_number=None, address="1 Main St",
                   city="Boston")
    inv = _issue(client, _invoice(client, company, us, invoice_type="export", supply_date=TODAY.isoformat()))
    assert inv["tax_total"] == "0.00" and inv["wording"]["nl"][0].startswith("Export")
    report = client.get(f"/api/invoices/{inv['id']}/compliance").json()
    assert any(w["code"] == "export_proof" for w in report["warnings"])
    be = _customer(client, company, name="Belg BV", country="Belgium", tax_number="BE0123456789")
    assert "customer_country_non_eu" in _issue(client, _invoice(client, company, be, invoice_type="export",
                                                                supply_date=TODAY.isoformat()), ok=False)


def test_kor_exempt_and_zero_rate_need_their_basis(client):
    company = _company(client, "Klein", legal_form="zzp", rsin=None)
    customer = _customer(client, company)
    kor = _invoice(client, company, customer, invoice_type="kor")
    assert "kor_not_registered" in _issue(client, kor, ok=False)
    r = client.put(f"/api/companies/{company['id']}", json={**SELLER, "name": "Klein", "legal_form": "zzp",
                                                           "rsin": None, "kor_enabled": True})
    assert r.status_code == 200 and r.json()["kor_enabled"] is True
    issued = _issue(client, kor)
    assert issued["tax_total"] == "0.00"
    assert issued["wording"]["nl"] == ["Factuur vrijgesteld van OB o.g.v. artikel 25 Wet OB"]
    assert "Factuur vrijgesteld van OB" in _pdf_text(client, issued)

    exempt = _invoice(client, company, customer, invoice_type="exempt")
    assert "exempt_basis" in _issue(client, exempt, ok=False)
    exempt = _invoice(client, company, customer, invoice_type="exempt", vat_basis="education")
    assert _issue(client, exempt)["wording"]["nl"] == ["Vrijgesteld van btw (art. 11 Wet OB 1968)", "Onderwijs"]

    zero = _invoice(client, company, customer, invoice_type="zero_rate")
    assert "zero_basis" in _issue(client, zero, ok=False)


def test_simplified_invoice_limit(client):
    company = _company(client, "Kassa BV")
    walk_in = client.post("/api/invoice-customers", json={"company_id": company["id"], "name": "Contante klant",
                                                         "is_business": False}).json()
    small = _invoice(client, company, walk_in, invoice_type="simplified",
                     lines=[{"description": "Lunch", "quantity": "2", "unit_price": "12.50", "vat_code": "9"}])
    assert _issue(client, small)["total"] == "27.25"
    big = _invoice(client, company, walk_in, invoice_type="simplified",
                   lines=[{"description": "Diner", "quantity": "10", "unit_price": "12.50", "vat_code": "9"}])
    assert "simplified_limit" in _issue(client, big, ok=False)
    assert client.post("/api/invoices", json={
        "company_id": company["id"], "customer_id": walk_in["id"], "invoice_type": "simplified",
        "vat_treatment": "eu_goods", "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]}).status_code == 422


def test_cash_and_card_invoices_are_paid_when_issued(client):
    company = _company(client, "Winkel BV")
    customer = _customer(client, company)
    for type_, method in (("cash", "cash"), ("card", "card"), ("cash_register", "cash")):
        inv = _issue(client, _invoice(client, company, customer, invoice_type=type_))
        assert inv["status"] == "paid" and inv["balance_due"] == "0.00"
        assert inv["payments"][0]["method"] == method
        assert "Betaald op" in _pdf_text(client, inv)


def test_credit_note_flow(client):
    company = _company(client, "Credit BV")
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer, supply_date=TODAY.isoformat()))
    assert inv["total"] == "242.00"
    assert client.post(f"/api/invoices/{inv['id']}/payments", json={"amount": "42"}).status_code == 201

    r = client.post(f"/api/invoices/{inv['id']}/credit-note")
    assert r.status_code == 201, r.text
    note = r.json()
    assert note["document_kind"] == "credit_note" and note["total"] == "-242.00"
    assert note["related_invoice"]["invoice_number"] == inv["invoice_number"]
    # Partial credit: one of the two items.
    lines = [{"description": "Advies (creditering)", "quantity": "1", "unit_price": "-100", "vat_code": "21"}]
    r = client.put(f"/api/invoices/{note['id']}", json={
        "customer_id": customer["id"], "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "invoice_type": "credit_note", "lines": lines})
    assert r.status_code == 200 and r.json()["total"] == "-121.00"
    issued = _issue(client, r.json())
    assert issued["invoice_number"].startswith(f"CN-{TODAY.year}-")
    assert client.post(f"/api/invoices/{issued['id']}/payments", json={"amount": "1"}).status_code == 409
    text = _pdf_text(client, issued)
    assert "CREDITFACTUUR" in text and f"Correctie op factuur {inv['invoice_number']}" in text and "-€ 121,00" in text

    original = client.get(f"/api/invoices/{inv['id']}").json()
    assert original["credited_total"] == "121.00" and original["balance_due"] == "79.00"

    second = client.post(f"/api/invoices/{inv['id']}/credit-note").json()
    lines = [{"description": "Te veel", "quantity": "1", "unit_price": "-200", "vat_code": "21"}]
    client.put(f"/api/invoices/{second['id']}", json={
        "customer_id": customer["id"], "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "invoice_type": "credit_note", "lines": lines})
    assert "credit_too_much" in _issue(client, second, ok=False)

    other = _customer(client, company, name="Ander BV")
    assert client.put(f"/api/invoices/{second['id']}", json={
        "customer_id": other["id"], "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(),
        "currency": "EUR", "invoice_type": "credit_note", "lines": lines}).status_code == 422
    draft = _invoice(client, company, customer)
    assert client.post(f"/api/invoices/{draft['id']}/credit-note").status_code == 409


def test_proforma_is_not_an_invoice(client):
    company = _company(client, "Offerte BV")
    customer = _customer(client, company)
    pro = _issue(client, _invoice(client, company, customer, invoice_type="proforma"))
    assert pro["invoice_number"].startswith(f"PRO-{TODAY.year}-") and pro["balance_due"] == "0.00"
    assert "Dit is geen factuur" in _pdf_text(client, pro)
    assert client.post(f"/api/invoices/{pro['id']}/payments", json={"amount": "1"}).status_code == 409
    inv = client.post(f"/api/invoices/{pro['id']}/duplicate", json={"invoice_type": "sales"}).json()
    assert inv["document_kind"] == "invoice" and inv["status"] == "draft" and inv["total"] == pro["total"]
    assert client.get(f"/api/invoices/{pro['id']}").json()["status"] == "converted"
    summary = client.get("/api/invoices/summary", params={"company_id": company["id"]}).json()
    assert summary["counts"]["proforma"] == 1 and summary["counts"]["total"] == 1


def test_number_series_per_kind_and_business(client):
    a = _company(client, "Reeks A BV")
    b = _company(client, "Reeks B BV")
    ca, cb = _customer(client, a), _customer(client, b)
    n1 = _issue(client, _invoice(client, a, ca))["invoice_number"]
    n2 = _issue(client, _invoice(client, a, ca))["invoice_number"]
    nb = _issue(client, _invoice(client, b, cb))["invoice_number"]
    assert n1.endswith("0001") and n2.endswith("0002") and nb.endswith("0001")


def test_final_invoice_deducts_advances(client):
    company = _company(client, "Project BV")
    customer = _customer(client, company)
    advance = _issue(client, _invoice(client, company, customer, invoice_type="advance", reference="Verbouwing",
                                      lines=[{"description": "Voorschot 30%", "quantity": "1", "unit_price": "3000",
                                              "vat_code": "21"}]))
    final = _invoice(client, company, customer, invoice_type="final", reference="Verbouwing",
                     supply_date=TODAY.isoformat(), deduct_invoice_ids=[advance["id"]],
                     lines=[{"description": "Verbouwing totaal", "quantity": "1", "unit_price": "10000",
                             "vat_code": "21"}])
    assert final["subtotal"] == "7000.00" and final["tax_total"] == "1470.00" and final["total"] == "8470.00"
    assert final["lines"][1]["description"].startswith(f"Af: voorschotfactuur {advance['invoice_number']}")
    plain = _issue(client, _invoice(client, company, customer))
    r = client.post("/api/invoices", json={
        "company_id": company["id"], "customer_id": customer["id"], "invoice_type": "final", "reference": "x",
        "invoice_date": TODAY.isoformat(), "due_date": TODAY.isoformat(), "currency": "EUR",
        "deduct_invoice_ids": [plain["id"]], "lines": [{"description": "x", "quantity": "1", "unit_price": "1"}]})
    assert r.status_code == 422


def test_required_fields_per_type(client):
    company = _company(client, "Velden BV")
    customer = _customer(client, company)
    assert "period" in _issue(client, _invoice(client, company, customer, invoice_type="subscription"), ok=False)
    ok = _invoice(client, company, customer, invoice_type="subscription", period_start=TODAY.isoformat(),
                  period_end=(TODAY + timedelta(days=30)).isoformat())
    _issue(client, ok)
    assert "reference" in _issue(client, _invoice(client, company, customer, invoice_type="project"), ok=False)
    combined = _invoice(client, company, customer, invoice_type="consolidated", lines=[
        {"description": "Levering 1", "quantity": "1", "unit_price": "10", "supply_date": TODAY.isoformat()},
        {"description": "Levering 2", "quantity": "1", "unit_price": "10"}])
    assert "line_date" in _issue(client, combined, ok=False)
    hourly = _issue(client, _invoice(client, company, customer, invoice_type="hourly", supply_date=TODAY.isoformat(),
                                     lines=[{"description": "Ontwikkeling", "quantity": "7.5", "unit": "uur",
                                             "unit_price": "85", "vat_code": "21"}]))
    text = _pdf_text(client, hourly)
    assert "Uren" in text and "Uurtarief" in text and "URENFACTUUR" in text


def test_foreign_currency_shows_vat_in_euro_and_english(client):
    company = _company(client, "Dollar BV")
    customer = _customer(client, company)
    body = dict(currency="USD", language="en", supply_date=TODAY.isoformat())
    inv = _invoice(client, company, customer, **body)
    assert "eur_rate" in _issue(client, inv, ok=False)
    inv = _invoice(client, company, customer, eur_rate="0.92", **body)
    issued = _issue(client, inv)
    assert issued["tax_total"] == "42.00" and issued["tax_total_eur"] == "38.64"
    text = _pdf_text(client, issued)
    assert "INVOICE" in text and "VAT in euro" in text and "€ 38.64" in text and "$ 242.00" in text


def test_legacy_rates_are_kept_and_flagged(client):
    company = _company(client, "Oud BV")
    customer = _customer(client, company)
    inv = _invoice(client, company, customer, lines=[{"description": "Oud tarief", "quantity": "1",
                                                     "unit_price": "100", "tax_rate": "19"}])
    assert inv["lines"][0]["vat_code"] == "custom" and inv["tax_total"] == "19.00"
    assert "line_rate" in _issue(client, inv, ok=False)
    assert Decimal(inv["total"]) == Decimal("119.00")


def test_quote_is_numbered_separately_and_converts_to_an_invoice(client):
    company = _company(client, "Offerte Nummering BV")
    customer = _customer(client, company)
    quote = _invoice(client, company, customer, invoice_type="quote")
    assert quote["document_kind"] == "quote"
    issued = _issue(client, quote)
    assert issued["invoice_number"].startswith("OFF-") and issued["status"] == "issued"
    assert "geldig tot" in _pdf_text(client, issued)
    r = client.post(f"/api/invoices/{issued['id']}/payments", json={"amount": "1", "paid_at": "2026-01-01T00:00:00"})
    assert r.status_code == 409  # no payments on a quote
    r = client.post(f"/api/invoices/{issued['id']}/quote-decision", json={"decision": "accepted"})
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    r = client.post(f"/api/invoices/{issued['id']}/duplicate", json={"invoice_type": "sales"})
    assert r.status_code == 201 and r.json()["document_kind"] == "invoice" and r.json()["status"] == "draft"
    assert client.get(f"/api/invoices/{issued['id']}").json()["status"] == "converted"
    summary = client.get("/api/invoices/summary", params={"company_id": company["id"]}).json()
    assert summary["counts"]["quotes_open"] == 0


def test_bank_details_can_be_added_from_the_invoice(client):
    company = _company(client, "Zonder Bank BV", iban=None, bic=None)
    customer = _customer(client, company)
    inv = _issue(client, _invoice(client, company, customer))
    assert inv["bank"]["iban"] is None and inv["bank"]["outdated"] is False
    assert "NL91" not in _pdf_text(client, inv)

    r = client.put(f"/api/invoices/{inv['id']}/bank-details", json={"iban": "NL00 FAKE 0000 0000 00",
                                                                     "account_holder": "J. de Vries"})
    assert r.status_code == 422
    r = client.put(f"/api/invoices/{inv['id']}/bank-details", json={"iban": "NL91ABNA0417164300"})
    assert r.status_code == 422  # the account holder is required
    r = client.put(f"/api/invoices/{inv['id']}/bank-details", json={"iban": "nl91 abna 0417 1643 00", "bic": "abnanl2a",
                                                                     "account_holder": "  J. de  Vries "})
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["bank"]["iban"] == "NL91ABNA0417164300" and after["bank"]["outdated"] is False
    text = _pdf_text(client, after)
    assert "NL91 ABNA 0417 1643 00" in text and "ABNANL2A" in text and "J. de Vries" in text
    assert after["bank"]["payee"] == "J. de Vries"
    assert client.get(f"/api/companies/{company['id']}").json()["iban"] == "NL91ABNA0417164300"

    # an older issued invoice shows it is behind, and catches up without a body
    other = _issue(client, _invoice(client, company, customer))
    client.put(f"/api/companies/{company['id']}", json={**client.get(f"/api/companies/{company['id']}").json(),
                                                        "iban": "DE89370400440532013000", "bic": None})
    stale = client.get(f"/api/invoices/{other['id']}").json()
    assert stale["bank"]["outdated"] is True and stale["bank"]["company_iban"] == "DE89370400440532013000"
    fresh = client.put(f"/api/invoices/{other['id']}/bank-details").json()
    assert fresh["bank"]["iban"] == "DE89370400440532013000" and fresh["bank"]["outdated"] is False
