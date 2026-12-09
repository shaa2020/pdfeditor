"""Stronger invoice checks: formats, VIES and company consistency."""

from datetime import date
from types import SimpleNamespace

import httpx

from app.api.routes.jobs import _mapped_value
from app.services import approvals, checks
from app.services.fields import DetectedField
from app.services.validation import validate_invoice


def f(ftype, value):
    return DetectedField(field_type=ftype, label=ftype, value=value, page=0, rect=[0, 0, 1, 1], confidence=0.9,
                         source="text", match={})


def test_vat_formats():
    assert checks.vat_format_problem("NL123456789B01") is None
    assert checks.vat_format_problem("NL 1234.56.789.B01") is None
    assert checks.vat_format_problem("BE0123456789") is None
    assert checks.vat_format_problem("ATU12345678") is None
    assert checks.vat_format_problem("GR123456789") is None  # Greece uses EL in VIES
    assert "NL format" in checks.vat_format_problem("NL12345678B01")
    assert "not an EU country" in checks.vat_format_problem("ZZ123456789")


def test_iban_and_kvk():
    assert checks.iban_length_problem("NL91 ABNA 0417 1643 00") is None
    assert "18 characters" in checks.iban_length_problem("NL91ABNA041716430")
    assert checks.kvk_problem("1234 5678") is None
    assert "8 digits" in checks.kvk_problem("1234567")


def test_validation_uses_the_new_checks():
    company = SimpleNamespace(name="ABC Company B.V.", iban="NL20INGB0001234567", vat_number="NL123456789B01",
                              kvk_number="12345678")
    issues = validate_invoice([
        f("invoice_number", "1"), f("invoice_date", "15-01-2026"), f("due_date", "10-01-2026"),
        f("iban", "NL91ABNA0417164300"), f("vat_number", "NL123456789B01"), f("kvk_number", "1234567"),
        f("total", "10,00"),
    ], company=company, today=date(2026, 2, 1))
    codes = {i["code"]: i for i in issues}
    assert codes["due_before_invoice"]["severity"] == "error"
    assert "invalid_kvk_number" in codes
    assert "iban_differs_from_company" in codes and "vat_number_differs_from_company" not in codes
    future = validate_invoice([f("invoice_date", "15-06-2026")], today=date(2026, 2, 1))
    assert any(i["code"] == "invoice_date_future" for i in future)


def test_vies_lookup_parses_and_caches():
    calls = []

    def handler(request: httpx.Request):
        calls.append(str(request.url))
        if "999999999B99" in str(request.url):
            return httpx.Response(200, json={"isValid": False, "userError": "INVALID", "name": "---"})
        if "DE" in str(request.url):
            return httpx.Response(200, json={"isValid": False, "userError": "MS_UNAVAILABLE"})
        return httpx.Response(200, json={"isValid": True, "userError": "VALID", "name": "ABC  COMPANY B.V.",
                                         "address": "\nKEIZERSGRACHT 100\n1015AA AMSTERDAM\n"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    checks._vies_cache.clear()
    ok = checks.vies_lookup("NL 123456789 B01", client=client)
    assert ok["status"] == "valid" and ok["name"] == "ABC COMPANY B.V." and ok["address"].startswith("KEIZERSGRACHT")
    assert checks.vies_lookup("NL123456789B01", client=client) is ok and len(calls) == 1  # cached
    assert checks.vies_lookup("NL999999999B99", client=client)["status"] == "invalid"
    down = checks.vies_lookup("DE123456789", client=client)
    assert down["status"] == "unavailable" and "DE" in down["message"]
    assert checks.names_match("ABC COMPANY B.V.", "ABC Company") and not checks.names_match("Other BV", "ABC")


def test_what_counts_as_financial():
    assert approvals.is_financial({"field_type": "total", "original_text": "1", "new_text": "2"})
    assert approvals.is_financial({"original_text": "Total € 786,50", "new_text": "Total € 800,00"})
    assert approvals.is_financial({"original_text": "IBAN NL91ABNA0417164300", "new_text": "IBAN NL20INGB0001234567"})
    assert not approvals.is_financial({"original_text": "Jansen Retail B.V.", "new_text": "Smith B.V."})
    assert not approvals.is_financial({"original_text": "€ 10,00 Jansen", "new_text": "€ 10,00 Smith"})
    assert not approvals.is_financial({"kind": "stamp", "original_text": "", "new_text": "PAID"})
    assert approvals.is_financial({"original_text": "", "new_text": "Pay € 50,00", "insert_only": True})


def test_mapped_value_follows_a_region_edit():
    assert _mapped_value("NL91ABNA0417164300", "IBAN NL91ABNA0417164300 please", "IBAN NL20INGB0001234567 please") \
        == "NL20INGB0001234567"
    assert _mapped_value("12-01-2026", "Date: 12-01-2026", "Date: 14-01-2026") == "14-01-2026"
    assert _mapped_value("x", "x x", "y y") is None
