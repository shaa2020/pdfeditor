"""Small serverless-friendly invoice PDF renderer using the existing PyMuPDF dependency.

Text is written with embedded Unicode fonts (so names like "Łódź" or "Müller" print correctly),
right-aligned columns are measured, and long text is wrapped onto as many lines as it needs:
PyMuPDF's insert_textbox silently writes nothing when text does not fit, so it is not used.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Any

import pymupdf

from app.services.money import currency_decimal_places

PAGE_W, PAGE_H = 595, 842
LEFT, RIGHT = 44, 551
BOTTOM = 790

INK = (0.1, 0.16, 0.24)
BODY = (0.15, 0.19, 0.25)
MUTED = (0.32, 0.36, 0.42)
FAINT = (0.4, 0.44, 0.5)
ACCENT = (0.1, 0.35, 0.55)


@lru_cache(maxsize=None)
def _font(key: str) -> pymupdf.Font:
    return pymupdf.Font({"regular": "helv", "bold": "hebo", "fallback": "cjk"}[key])


def _pick(text: str, bold: bool) -> tuple[str, pymupdf.Font]:
    font = _font("bold" if bold else "regular")
    if all(font.has_glyph(ord(ch)) or ch in "\n\r\t" for ch in text):
        return ("InvB" if bold else "InvR"), font
    return "InvU", _font("fallback")  # CJK and other scripts Helvetica doesn't cover


def _width(text: str, size: float, bold: bool = False) -> float:
    return _pick(text, bold)[1].text_length(text, fontsize=size)


def _write(page: pymupdf.Page, x: float, y: float, text: str, size: float = 9, color=BODY,
           bold: bool = False, right: bool = False) -> None:
    text = str(text)
    if not text:
        return
    name, font = _pick(text, bold)
    if right:
        x -= font.text_length(text, fontsize=size)
    if name not in {f[4] for f in page.get_fonts()} and name not in _registered(page):
        page.insert_font(fontname=name, fontbuffer=font.buffer)
        _registered(page).add(name)
    page.insert_text((x, y), text, fontname=name, fontsize=size, color=color)


_PAGE_FONTS: dict[tuple[int, int], set[str]] = {}


def _registered(page: pymupdf.Page) -> set[str]:
    return _PAGE_FONTS.setdefault((id(page.parent), page.number), set())


def _wrap(text: str, width: float, size: float, bold: bool = False) -> list[str]:
    """Split text into lines no wider than width; very long words are broken."""
    lines: list[str] = []
    for para in str(text).splitlines() or [""]:
        line = ""
        for word in para.split(" "):
            candidate = f"{line} {word}" if line else word
            if _width(candidate, size, bold) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while _width(word, size, bold) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and _width(word[:cut], size, bold) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def _money(value: Any, currency: str) -> str:
    amount = Decimal(str(value or 0))
    places = currency_decimal_places(currency)
    return f"{amount:,.{places}f} {currency}"


def _quantity(value: Any) -> str:
    try:
        q = Decimal(str(value))
    except Exception:
        return str(value or "")
    text = f"{q:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


class _Pages:
    """Adds continuation pages when the next block would run past the bottom margin."""

    def __init__(self, doc: pymupdf.Document, number: str):
        self.doc, self.number, self.count = doc, number, 1
        self.page = doc.new_page(width=PAGE_W, height=PAGE_H)

    def room(self, y: float, needed: float, table_header=None) -> float:
        if y + needed <= BOTTOM:
            return y
        self.count += 1
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        _write(self.page, LEFT, 38, f"Invoice {self.number}", 9, MUTED)
        _write(self.page, RIGHT, 38, f"Page {self.count}", 9, MUTED, right=True)
        self.page.draw_line((LEFT, 50), (RIGHT, 50), color=(0.83, 0.86, 0.9), width=0.7)
        y = 70
        if table_header:
            y = table_header(self.page, y)
        return y


COLS = {"desc": 52, "desc_end": 318, "qty": 368, "price": 438, "tax": 482, "amount": 543}


def _table_header(page: pymupdf.Page, top: float) -> float:
    page.draw_rect(pymupdf.Rect(LEFT, top, RIGHT, top + 25), color=(0.91, 0.94, 0.97), fill=(0.91, 0.94, 0.97))
    _write(page, COLS["desc"], top + 16, "Description", 8, BODY, bold=True)
    _write(page, COLS["qty"], top + 16, "Qty", 8, BODY, bold=True, right=True)
    _write(page, COLS["price"], top + 16, "Unit price", 8, BODY, bold=True, right=True)
    _write(page, COLS["tax"], top + 16, "Tax", 8, BODY, bold=True, right=True)
    _write(page, COLS["amount"], top + 16, "Amount", 8, BODY, bold=True, right=True)
    return top + 41


def _block(page: pymupdf.Page, x: float, y: float, width: float, lines: list[Any], size: float, color,
           max_lines: int) -> float:
    step = size * 1.4
    out: list[str] = []
    for item in lines:
        if item:
            out.extend(_wrap(str(item), width, size))
    for text in out[:max_lines]:
        _write(page, x, y, text, size, color)
        y += step
    return y


def render_invoice_pdf(payload: dict[str, Any]) -> bytes:
    """Render an issued-invoice snapshot, or current draft data for preview/download."""
    doc = pymupdf.open()
    seller = payload.get("seller_snapshot") or payload.get("seller") or {}
    customer = payload.get("customer_snapshot") or payload.get("customer") or {}
    currency = payload.get("currency", "")
    number = payload.get("invoice_number") or "DRAFT"
    pages = _Pages(doc, number)
    page = pages.page

    title = seller.get("name") or "Business name"
    title_size = 22
    while title_size > 12 and _width(title, title_size, True) > 300:
        title_size -= 1
    _write(page, LEFT, 55, title, title_size, INK, bold=True)
    _write(page, RIGHT, 55, "INVOICE", 21, ACCENT, bold=True, right=True)
    _write(page, RIGHT, 75, number, 10, MUTED, right=True)

    seller_lines = [seller.get("legal_name"), seller.get("address"), seller.get("postal_city"), seller.get("country"),
                    seller.get("email"), seller.get("phone"),
                    f"VAT: {seller['vat_number']}" if seller.get("vat_number") else None,
                    f"Registration: {seller['kvk_number']}" if seller.get("kvk_number") else None,
                    f"IBAN: {seller['iban']}" if seller.get("iban") else None,
                    seller.get("website")]
    end_seller = _block(page, LEFT, 90, 250, seller_lines, 9, MUTED, max_lines=11)

    _write(page, 330, 100, "Bill to", 8, FAINT, bold=True)
    customer_lines = [customer.get("legal_name") or customer.get("name"), customer.get("address"),
                      " ".join(str(x) for x in (customer.get("postal_code"), customer.get("city")) if x),
                      customer.get("country"), customer.get("email"),
                      f"VAT: {customer['tax_number']}" if customer.get("tax_number") else None]
    end_customer = _block(page, 330, 114, RIGHT - 330, customer_lines, 9, BODY, max_lines=9)

    y = max(end_seller, end_customer, 214) + 12
    _write(page, LEFT, y, f"Invoice date: {payload.get('invoice_date', '')}", 9, MUTED)
    _write(page, 200, y, f"Due date: {payload.get('due_date', '')}", 9, MUTED)
    y = _table_header(page, y + 14)

    for line in payload.get("lines", []):
        desc_lines = _wrap(str(line.get("description", "")), COLS["desc_end"] - COLS["desc"], 9)[:12]
        height = len(desc_lines) * 12.5 + 14
        y = pages.room(y, height, _table_header)
        page = pages.page
        for i, text in enumerate(desc_lines):
            _write(page, COLS["desc"], y + i * 12.5, text, 9, INK)
        unit = line.get("unit")
        qty = _quantity(line.get("quantity", ""))
        _write(page, COLS["qty"], y, f"{qty} {unit}" if unit and unit != "unit" else qty, 8, BODY, right=True)
        _write(page, COLS["price"], y, _money(line.get("unit_price"), currency), 8, BODY, right=True)
        _write(page, COLS["tax"], y, f"{_quantity(line.get('tax_rate', 0))}%", 8, BODY, right=True)
        _write(page, COLS["amount"], y, _money(line.get("line_total"), currency), 8, BODY, right=True)
        y += height
        page.draw_line((LEFT, y - 10), (RIGHT, y - 10), color=(0.9, 0.91, 0.93), width=0.4)

    y = pages.room(y, 120)
    page = pages.page
    y += 14
    total = Decimal(str(payload.get("total", 0)))
    paid = Decimal(str(payload.get("paid_total", 0)))
    rows = [("Subtotal", payload.get("subtotal"), False), ("Tax", payload.get("tax_total"), False),
            ("Total", total, True)]
    if paid:
        rows += [("Paid", paid, False), ("Balance due", total - paid, True)]
    for label, amount, bold in rows:
        size, color = (10, INK) if bold else (9, MUTED)
        _write(page, 380, y, label, size, color, bold=bold)
        _write(page, COLS["amount"], y, _money(amount, currency), size, color, bold=bold, right=True)
        y += 20

    for heading, key in (("Notes", "notes"), ("Payment terms", "terms")):
        text = payload.get(key)
        if not text:
            continue
        lines = _wrap(str(text)[:2000], RIGHT - LEFT, 8.5)[:30]
        y = pages.room(y + 10, 16 + len(lines) * 12)
        page = pages.page
        _write(page, LEFT, y, heading, 9, BODY, bold=True)
        y += 14
        for text_line in lines:
            _write(page, LEFT, y, text_line, 8.5, MUTED)
            y += 12

    out = doc.tobytes(garbage=4, deflate=True)
    for key in [k for k in _PAGE_FONTS if k[0] == id(doc)]:
        del _PAGE_FONTS[key]
    doc.close()
    return out
