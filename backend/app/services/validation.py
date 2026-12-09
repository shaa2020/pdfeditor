"""Invoice validation: presence checks, date checks, IBAN checksums and VAT/total arithmetic.

Validation never changes any figure. It only reports issues so the user can
decide what to do.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services import checks
from app.services.fields import DetectedField, _iban_valid

MONTHS = {
    "jan": 1, "january": 1, "januari": 1, "feb": 2, "february": 2, "februari": 2, "mar": 3, "march": 3, "maart": 3,
    "mrt": 3, "apr": 4, "april": 4, "may": 5, "mei": 5, "jun": 6, "june": 6, "juni": 6, "jul": 7, "july": 7,
    "juli": 7, "aug": 8, "august": 8, "augustus": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "okt": 10,
    "october": 10, "oktober": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def decimal_separator(digits: str, hint: str | None = None) -> str | None:
    """Which of ',' / '.' is the decimal separator in a string of digits and separators.

    '1.234,56' -> ','; '2,4500' -> ','; '0,750' -> ','; '1.234' -> None (thousands);
    '12,500' is ambiguous: `hint` (the document's money decimal separator) decides,
    otherwise it is read as thousands.
    """
    if "," in digits and "." in digits:
        return "," if digits.rfind(",") > digits.rfind(".") else "."
    if "," not in digits and "." not in digits:
        return None
    sep = "," if "," in digits else "."
    if digits.count(sep) > 1:
        return None  # 1.234.567
    head, tail = digits.split(sep)
    if len(tail) != 3:
        return sep  # 12,5 / 2,45 / 2,4500
    if head in ("", "0"):
        return sep  # 0,750
    if hint:
        return sep if hint == sep else None
    return None


def parse_amount(text: str | None, decimal_hint: str | None = None) -> Decimal | None:
    """Parse European or US formatted amounts: '€ 1.234,56', '1,234.56', '-12,00', '12,5 kg'."""
    if not text:
        return None
    t = text.replace("−", "-").replace("EUR", "").replace("\u00a0", " ")
    negative = "-" in t or ("(" in t and ")" in t)
    m = re.search(r"\d[\d.,\s]*\d|\d", t)
    if not m:
        return None
    t = re.sub(r"[^\d.,]", "", m.group(0))
    dec = decimal_separator(t, decimal_hint)
    if dec:
        thousands = "." if dec == "," else ","
        t = t.replace(thousands, "").replace(dec, ".")
    else:
        t = t.replace(",", "").replace(".", "")
    try:
        value = Decimal(t)
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_percentage(text: str | None) -> Decimal | None:
    if not text:
        return None
    m = re.search(r"(\d{1,2}(?:[.,]\d+)?)", text)
    return Decimal(m.group(1).replace(",", ".")) if m else None


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    t = text.strip().rstrip(".")
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%m-%y", "%d/%m/%y", "%d.%m.%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", t)
    if m and m.group(2).lower() in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            return None
    m = re.match(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", t)
    if m and m.group(1).lower() in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
        except ValueError:
            return None
    return None


def _issue(code: str, severity: str, message: str, field: str | None = None) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "field": field}


def _best(fields: list[DetectedField], ftype: str) -> DetectedField | None:
    cands = [f for f in fields if f.field_type == ftype and not f.group]
    if not cands:
        return None
    if ftype in ("total",):
        return max(cands, key=lambda f: (f.confidence, f.rect[1]))
    return max(cands, key=lambda f: f.confidence)


def validate_invoice(fields: list[DetectedField], *, is_invoice: bool = True, company: Any = None,
                     today: date | None = None) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    get = lambda t: _best(fields, t)  # noqa: E731

    if is_invoice:
        if not get("invoice_number"):
            issues.append(_issue("missing_invoice_number", "error", "Invoice number was not found.", "invoice_number"))
        inv_date_f = get("invoice_date")
        inv_date = parse_date(inv_date_f.value) if inv_date_f else None
        if not inv_date_f:
            issues.append(_issue("missing_invoice_date", "error", "Invoice date was not found.", "invoice_date"))
        elif not inv_date:
            issues.append(_issue("invalid_invoice_date", "error", f"Invoice date '{inv_date_f.value}' is not a valid "
                                 "date.", "invoice_date"))
        due_f = get("due_date")
        if due_f:
            due = parse_date(due_f.value)
            if not due:
                issues.append(_issue("invalid_due_date", "error", f"Due date '{due_f.value}' is not a valid date.",
                                     "due_date"))
            elif inv_date and due < inv_date:
                issues.append(_issue("due_before_invoice", "error",
                                     f"The due date ({due_f.value}) is before the invoice date ({inv_date_f.value}).",
                                     "due_date"))
            elif inv_date and (due - inv_date).days > 180:
                issues.append(_issue("due_far_away", "info", f"The due date is {(due - inv_date).days} days after "
                                     "the invoice date.", "due_date"))
        else:
            issues.append(_issue("missing_due_date", "info", "No due date was found.", "due_date"))
        if inv_date and inv_date > (today or date.today()) and (inv_date - (today or date.today())).days > 1:
            issues.append(_issue("invoice_date_future", "warning", f"The invoice date ({inv_date_f.value}) is in "
                                 "the future.", "invoice_date"))

        for ftype, label in (("vat_number", "VAT number"), ("kvk_number", "KVK number"), ("iban", "IBAN")):
            if not get(ftype):
                issues.append(_issue(f"missing_{ftype}", "warning", f"{label} of the supplier was not found.", ftype))

    seen: set[tuple[str, str]] = set()
    for f in fields:
        key = (f.field_type, checks.compact(f.value))
        if key in seen:
            continue
        seen.add(key)
        if f.field_type == "iban":
            length = checks.iban_length_problem(f.value)
            if length:
                issues.append(_issue("invalid_iban", "error", f"IBAN '{f.value}' is not valid: {length}.", "iban"))
            elif not _iban_valid(f.value):
                issues.append(_issue("invalid_iban", "error", f"IBAN '{f.value}' is not valid: the check digits "
                                     "don't match, so it probably contains a typo.", "iban"))
        if f.field_type == "vat_number":
            problem = checks.vat_format_problem(f.value)
            if problem:
                issues.append(_issue("invalid_vat_number", "warning", f"VAT number '{f.value}' looks wrong: "
                                     f"{problem}.", "vat_number"))
        if f.field_type == "kvk_number":
            problem = checks.kvk_problem(f.value)
            if problem:
                issues.append(_issue("invalid_kvk_number", "warning", f"KvK number '{f.value}' looks wrong: "
                                     f"{problem}.", "kvk_number"))
        if f.source == "ocr" and f.confidence < 0.7:
            issues.append(_issue("low_ocr_confidence", "warning", f"{f.label} '{f.value}' was recognised with low "
                                 "OCR confidence.", f.field_type))

    subtotal = parse_amount(get("subtotal").value) if get("subtotal") else None
    vat = parse_amount(get("vat_amount").value) if get("vat_amount") else None
    total = parse_amount(get("total").value) if get("total") else None
    rate = parse_percentage(get("vat_percentage").value) if get("vat_percentage") else None
    tol = Decimal("0.02")

    if is_invoice and total is None:
        issues.append(_issue("missing_total", "error", "Total amount was not found.", "total"))
    if subtotal is not None and vat is not None and total is not None:
        if abs(subtotal + vat - total) > tol:
            issues.append(_issue("total_mismatch", "error",
                                 f"Subtotal ({subtotal:.2f}) + VAT ({vat:.2f}) = {subtotal + vat:.2f}, "
                                 f"but the total shows {total:.2f}.", "total"))
    if subtotal is not None and rate is not None and vat is not None:
        expected = (subtotal * rate / 100).quantize(Decimal("0.01"))
        if abs(expected - vat) > tol:
            issues.append(_issue("vat_mismatch", "error",
                                 f"VAT {rate}% of {subtotal:.2f} should be {expected:.2f}, but the VAT amount shows "
                                 f"{vat:.2f}.", "vat_amount"))

    # line items
    rows: dict[str, dict[str, str]] = {}
    for f in fields:
        if f.group:
            rows.setdefault(f.group, {})[f.field_type] = f.value
    line_sum = Decimal("0")
    have_amounts = False
    for group, row in sorted(rows.items()):
        qty = parse_amount(row.get("line_item_quantity"))
        unit = parse_amount(row.get("line_item_unit_price"))
        amount = parse_amount(row.get("line_item_amount"))
        if amount is not None:
            line_sum += amount
            have_amounts = True
        if qty is not None and unit is not None and amount is not None and abs(qty * unit - amount) > tol:
            issues.append(_issue("line_amount_mismatch", "warning",
                                 f"Line {group.split('_')[-1]}: {qty} × {unit:.2f} = {qty * unit:.2f}, but the line "
                                 f"amount shows {amount:.2f}.", "line_item_amount"))
    if have_amounts and subtotal is not None and abs(line_sum - subtotal) > tol:
        issues.append(_issue("subtotal_mismatch", "warning",
                             f"Line amounts add up to {line_sum:.2f}, but the subtotal shows {subtotal:.2f}.",
                             "subtotal"))
    values: dict[str, list[str]] = {}
    for f in fields:
        if f.field_type in ("iban", "vat_number", "kvk_number"):
            values.setdefault(f.field_type, []).append(f.value)
    issues += checks.company_issues(values, company)
    return issues


def compare_field_sets(original: list[DetectedField], edited: list[DetectedField]) -> list[dict[str, Any]]:
    """Warn when important fields disappear after editing."""
    important = ("invoice_number", "invoice_date", "total", "iban", "vat_number", "kvk_number", "subtotal",
                 "vat_amount", "due_date")
    before = {f.field_type for f in original}
    after = {f.field_type for f in edited}
    issues = []
    for ftype in important:
        if ftype in before and ftype not in after:
            issues.append(_issue("field_disappeared", "error",
                                 f"'{ftype.replace('_', ' ').capitalize()}' was present in the original but can no "
                                 "longer be found in the edited document.", ftype))
    return issues
