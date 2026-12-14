"""Receipts and purchase invoices: reading the key values off a file, and the quarterly VAT return overview.

Reading is a suggestion only. Every expense starts as a draft and counts in the VAT overview once the user
has checked the values and confirmed it.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

import pymupdf

CATEGORIES = {
    "goods": "Goods and stock", "office": "Office and software", "travel": "Travel and transport",
    "car": "Car", "phone_internet": "Phone and internet", "rent": "Rent and housing", "marketing": "Marketing",
    "meals": "Meals and entertainment", "services": "Services bought", "equipment": "Equipment", "other": "Other",
}

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


# ---------------------------------------------------------------- reading a receipt

def file_text(data: bytes, content_type: str) -> str:
    """Text on the receipt: the PDF's own text, or OCR when the server has it."""
    if content_type == "application/pdf":
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            text = "\n".join(page.get_text() for page in list(doc)[:3])
        if text.strip():
            return text
        pdf = data
    else:
        try:
            with pymupdf.open(stream=data, filetype=IMAGE_TYPES.get(content_type, "png")) as img:
                pdf = img.convert_to_pdf()
        except Exception:
            return ""
    from app.services.ocr import ocr_available, ocr_document

    if not ocr_available():
        return ""
    try:
        pages = ocr_document(pdf, [0])
    except Exception:
        return ""
    lines: dict[tuple, list] = {}
    for word in pages.get(0, []):
        bbox = word.get("bbox") or [0, 0, 0, 0]
        lines.setdefault(round(bbox[1] / 6), []).append(word)
    return "\n".join(" ".join(w.get("text", "") for w in sorted(ws, key=lambda w: (w.get("bbox") or [0])[0]))
                     for _, ws in sorted(lines.items()))


_AMOUNT = r"(?:€|eur|euro)?\s*(-?\d{1,3}(?:[.\s]\d{3})*(?:[.,]\d{2})|-?\d+[.,]\d{2})"
_DATES = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b"), ("d", "m", "y")),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})\b"), ("d", "m", "yy")),
]
_MONTHS = {"jan": 1, "feb": 2, "mrt": 3, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7, "aug": 8,
           "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12}


def parse_amount(text: str) -> Decimal | None:
    text = text.replace(" ", "")
    if re.search(r",\d{2}$", text):
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _find_date(text: str) -> date | None:
    for pattern, order in _DATES:
        for m in pattern.finditer(text):
            parts = dict(zip(order, m.groups()))
            year = int(parts["y"]) if "y" in parts else 2000 + int(parts["yy"])
            try:
                found = date(year, int(parts["m"]), int(parts["d"]))
            except ValueError:
                continue
            if 2000 <= found.year <= date.today().year + 1:
                return found
    m = re.search(r"\b(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})\b", text.lower())
    if m and m.group(2) in _MONTHS:
        try:
            return date(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
        except ValueError:
            pass
    return None


def _amount_after(text: str, words: str) -> Decimal | None:
    found = None
    for m in re.finditer(rf"(?:{words})[^\n\d€-]{{0,40}}(?:\n\s*)?{_AMOUNT}", text, re.IGNORECASE):
        value = parse_amount(m.group(1))
        if value is not None:
            found = value  # the last match is usually the grand total
    return found


def read_receipt(text: str) -> dict:
    """Best guesses for supplier, date, total and VAT from the text on a receipt."""
    out: dict = {"supplier": None, "expense_date": None, "total": None, "vat_amount": None, "vat_rate": None}
    if not text.strip():
        return out
    for line in text.splitlines():
        clean = line.strip()
        if len(clean) >= 3 and re.search(r"[A-Za-z]{3}", clean) and not re.search(
                r"factuur|invoice|bon|receipt|kassabon|datum|date|tel|www|@", clean, re.IGNORECASE):
            out["supplier"] = clean[:120]
            break
    found = _find_date(text)
    out["expense_date"] = found.isoformat() if found else None
    total = _amount_after(text, r"totaal\s*(?:incl\.?|inclusief)?(?:\s*btw)?|total(?:\s*incl\.?)?|te betalen|"
                                r"amount due|grand total|bedrag|pin|betaald")
    if total is None:
        amounts = [a for a in (parse_amount(x) for x in re.findall(_AMOUNT, text)) if a is not None]
        total = max(amounts) if amounts else None
    vat = _amount_after(text, r"btw|vat|b\.t\.w\.?")
    rate = None
    m = re.search(r"(21|9|6)\s*%", text)
    if m:
        rate = Decimal(m.group(1))
    if total is not None and total > 0:
        out["total"] = str(total)
        if vat is not None and 0 <= vat < total:
            out["vat_amount"] = str(vat)
        elif rate is not None:
            out["vat_amount"] = str((total * rate / (100 + rate)).quantize(Decimal("0.01")))
        if rate is None and out["vat_amount"]:
            net = total - Decimal(out["vat_amount"])
            if net > 0:
                guess = Decimal(out["vat_amount"]) / net * 100
                rate = min((Decimal(21), Decimal(9)), key=lambda r: abs(r - guess)) if abs(guess - 21) < 2 or abs(
                    guess - 9) < 1.5 else None
    out["vat_rate"] = str(rate) if rate is not None else None
    return out


# ---------------------------------------------------------------- the VAT return overview

# Where a sale lands in the Dutch VAT return (omzetbelastingaangifte), by how the invoice treats VAT.
BOX_LABELS = {
    "1a": "Sales taxed at 21%", "1b": "Sales taxed at 9%", "1c": "Sales taxed at another rate",
    "1e": "Sales at 0% or not taxed with you (reverse charge, services abroad)",
    "3a": "Exports outside the EU", "3b": "Supplies and services to EU businesses",
    "5a": "VAT you charged", "5b": "VAT you paid on purchases (input VAT)", "5c": "Balance",
}


def quarter_bounds(year: int, quarter: int) -> tuple[date, date]:
    start = date(year, 3 * (quarter - 1) + 1, 1)
    end = date(year + (quarter == 4), (3 * quarter) % 12 + 1, 1)
    return start, end


def _box_for(treatment: str, code: str) -> str | None:
    if treatment in ("eu_goods", "eu_services"):
        return "3b"
    if treatment == "export":
        return "3a"
    if treatment in ("reverse_charge_domestic", "non_eu_services", "zero_rated"):
        return "1e"
    if treatment in ("exempt", "kor"):
        return None  # exempt supplies are not entered in the return
    return {"21": "1a", "9": "1b", "0": "1e", "exempt": None}.get(code, "1c")


def vat_overview(invoices, expenses) -> dict:
    """Totals per box, in euros. `invoices` are issued sales documents (credit notes count negative)."""
    boxes = {k: {"base": Decimal(0), "vat": Decimal(0)} for k in ("1a", "1b", "1c", "1e", "3a", "3b")}
    skipped: list[str] = []
    not_reported = Decimal(0)
    for inv in invoices:
        rate = Decimal(1) if inv.currency == "EUR" else (Decimal(inv.eur_rate) if inv.eur_rate else None)
        if rate is None:
            skipped.append(inv.invoice_number or str(inv.id))
            continue
        for b in inv.vat_breakdown or []:
            box = _box_for(inv.vat_treatment, b["code"])
            base = Decimal(b["base"]) * rate
            if box is None:
                not_reported += base
                continue
            boxes[box]["base"] += base
            boxes[box]["vat"] += Decimal(b["vat"]) * rate if box in ("1a", "1b", "1c") else Decimal(0)
    input_vat = Decimal(0)
    expense_total = Decimal(0)
    foreign = 0
    for e in expenses:
        if e.currency != "EUR":
            foreign += 1
            continue
        input_vat += Decimal(e.vat_amount)
        expense_total += Decimal(e.total)
    output_vat = sum((boxes[k]["vat"] for k in ("1a", "1b", "1c")), Decimal(0))

    def r(v: Decimal, whole: bool = False) -> str:
        return str(v.quantize(Decimal("1") if whole else Decimal("0.01")))

    rows = [{"box": k, "label": BOX_LABELS[k], "base": r(v["base"]), "vat": r(v["vat"]),
             # the return itself asks for whole euros, rounded down in your favour for VAT you owe
             "base_return": r(v["base"].to_integral_value(rounding="ROUND_DOWN"), True),
             "vat_return": r(v["vat"].to_integral_value(rounding="ROUND_DOWN"), True)}
            for k, v in boxes.items()]
    balance = output_vat - input_vat
    return {
        "boxes": rows,
        "output_vat": r(output_vat), "input_vat": r(input_vat), "balance": r(balance),
        "to_pay": balance >= 0, "expense_total": r(expense_total), "expense_count": len(expenses) - foreign,
        "not_reported_base": r(not_reported), "skipped_invoices": skipped, "foreign_expenses": foreign,
    }
