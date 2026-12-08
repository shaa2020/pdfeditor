"""Tests for the rule engine, field detection and invoice validation."""

from decimal import Decimal

from app.services import fields as F
from app.services import pdf_engine as E
from app.services.rules import propose_changes, rule_applies
from app.services.samples import make_invoice
from app.services.validation import compare_field_sets, parse_amount, parse_date, validate_invoice


def _fields(data, names=None):
    doc = E.open_pdf(data)
    lines = E.extract_lines(doc)
    return F.detect_fields(lines, {p.number: p.rect.width for p in doc}, names or [])


def test_rule_auto_approves_unambiguous_text():
    data = make_invoice()
    doc = E.open_pdf(data)
    changes = propose_changes(doc, E.extract_lines(doc), [{"id": "r1", "find": "Jansen Retail B.V.",
                                                           "replace": "De Vries B.V."}])
    assert len(changes) == 1 and changes[0]["status"] == "approved"


def test_rule_flags_financial_values_for_review():
    data = make_invoice()
    doc = E.open_pdf(data)
    changes = propose_changes(doc, E.extract_lines(doc), [{"id": "r1", "find": "€ 300.00", "replace": "€ 310.00"}])
    assert changes and all(c["status"] == "pending" and c["needs_review"] for c in changes)


def test_rule_flags_partial_words():
    data = make_invoice()
    doc = E.open_pdf(data)
    changes = propose_changes(doc, E.extract_lines(doc), [{"id": "r1", "find": "Retail", "replace": "Shop"},
                                                          {"id": "r2", "find": "Consult", "replace": "Advice"}])
    consult = [c for c in changes if c["rule_id"] == "r2"]
    assert consult and consult[0]["status"] == "pending"
    retail = [c for c in changes if c["rule_id"] == "r1"]
    assert retail and retail[0]["status"] == "approved"


def test_overlapping_rules_conflict():
    data = make_invoice()
    doc = E.open_pdf(data)
    rules = [{"id": "a", "find": "ABC Company B.V.", "replace": "X"}, {"id": "b", "find": "Company", "replace": "Y"}]
    changes = propose_changes(doc, E.extract_lines(doc), rules)
    b = [c for c in changes if c["rule_id"] == "b"]
    assert sum(1 for c in b if c["status"] == "rejected") == 2  # the two overlapping "ABC Company B.V." matches
    assert not any(c["status"] == "approved" for c in b)  # the remaining one is part of "abc-company.nl"


def test_too_many_matches_flagged():
    data = make_invoice()
    doc = E.open_pdf(data)
    changes = propose_changes(doc, E.extract_lines(doc), [{"id": "a", "find": "e", "replace": "E"}],
                              review_threshold=3)
    assert all(c["status"] in ("pending", "rejected") for c in changes)


def test_rule_scope():
    assert rule_applies({"find": "x", "scope": "all"}, "d1", None)
    assert not rule_applies({"find": "x", "enabled": False}, "d1", None)
    assert rule_applies({"find": "x", "scope": "selected", "document_ids": ["d1"]}, "d1", None)
    assert not rule_applies({"find": "x", "scope": "selected", "document_ids": ["d2"]}, "d1", None)
    assert rule_applies({"find": "x", "scope": "company", "company_id": "c1"}, "d1", "c1")
    assert not rule_applies({"find": "x", "scope": "company", "company_id": "c1"}, "d1", "c2")
    assert not rule_applies({"find": "x", "scope": "company", "company_id": "c1"}, "d1", None)


def test_detect_invoice_fields():
    summary = F.summarise_fields(_fields(make_invoice(), ["ABC Company B.V."]))
    assert summary["invoice_number"] == "INV-2026-001"
    assert summary["invoice_date"] == "15-01-2026"
    assert summary["due_date"] == "14-02-2026"
    assert summary["iban"] == "NL91ABNA0417164300"
    assert summary["vat_number"] == "NL123456789B01"
    assert summary["kvk_number"] == "12345678"
    assert summary["total"] == "€ 605.00"
    assert summary["subtotal"] == "€ 500.00"
    assert summary["vat_amount"] == "€ 105.00"
    assert summary["customer_name"] == "Jansen Retail B.V."
    assert summary["company_name"] == "ABC Company B.V."


def test_detect_line_items():
    fs = _fields(make_invoice())
    rows = {}
    for f in fs:
        if f.group:
            rows.setdefault(f.group, {})[f.field_type] = f.value
    assert rows["line_1"]["line_item_description"] == "Consulting services"
    assert rows["line_1"]["line_item_quantity"] == "4"
    assert rows["line_2"]["line_item_amount"] == "€ 200.00"


def test_valid_invoice_has_no_errors():
    issues = validate_invoice(_fields(make_invoice()))
    assert not [i for i in issues if i["severity"] == "error"], issues


def test_total_mismatch_detected():
    issues = validate_invoice(_fields(make_invoice(total_override="€ 999.00")))
    assert any(i["code"] == "total_mismatch" for i in issues)


def test_vat_mismatch_detected():
    data = make_invoice()
    doc = E.open_pdf(data)
    change = E.change_from_match(E.find_matches(doc, "€ 105.00")[0], "€ 95.00", source="t")
    out, _ = E.apply_changes(data, [change])
    codes = {i["code"] for i in validate_invoice(_fields(out))}
    assert "vat_mismatch" in codes and "total_mismatch" in codes


def test_invalid_iban_not_detected_as_iban_but_missing_reported():
    issues = validate_invoice(_fields(make_invoice(iban="NL00ABNA0417164300")))
    assert any(i["code"] == "missing_iban" for i in issues)


def test_field_disappearance():
    original = _fields(make_invoice())
    data = make_invoice()
    doc = E.open_pdf(data)
    change = E.change_from_match(E.find_matches(doc, "INV-2026-001")[0], "", source="t")
    out, _ = E.apply_changes(data, [change])
    issues = compare_field_sets(original, _fields(out))
    assert any(i["field"] == "invoice_number" for i in issues)


def test_parse_amount_formats():
    assert parse_amount("€ 1.234,56") == Decimal("1234.56")
    assert parse_amount("€ 1,234.56") == Decimal("1234.56")
    assert parse_amount("121,00") == Decimal("121.00")
    assert parse_amount("1.000") == Decimal("1000")
    assert parse_amount("-12,50") == Decimal("-12.50")
    assert parse_amount("abc") is None


def test_parse_dates():
    assert parse_date("15-01-2026").isoformat() == "2026-01-15"
    assert parse_date("2026-01-15").isoformat() == "2026-01-15"
    assert parse_date("15 januari 2026").isoformat() == "2026-01-15"
    assert parse_date("January 15, 2026").isoformat() == "2026-01-15"
    assert parse_date("32-01-2026") is None


def test_normalize_database_url():
    from app.core.config import normalize_database_url as n

    assert n("postgres://u:p@h:6543/postgres?sslmode=require&supa=base-pooler.x") == \
        "postgresql+psycopg://u:p@h:6543/postgres?sslmode=require"
    assert n("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert n("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
