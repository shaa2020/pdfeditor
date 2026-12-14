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


LABELS = {
    "nl": {"bill_to": "Factuur aan", "invoice_date": "Factuurdatum", "due_date": "Vervaldatum",
           "supply_date": "Leverdatum", "period": "Periode", "reference": "Referentie", "number": "Nummer",
           "desc": "Omschrijving", "qty": "Aantal", "price": "Prijs", "disc": "Korting", "vat": "Btw",
           "amount": "Bedrag", "subtotal": "Subtotaal excl. btw", "discount": "Waarvan korting",
           "vat_on": "Btw {rate} over {base}", "total": "Totaal incl. btw", "total_ex": "Totaal",
           "paid": "Betaald", "credited": "Gecrediteerd", "balance": "Te betalen", "vat_eur": "Btw in euro",
           "notes": "Opmerkingen", "terms": "Betalingsvoorwaarden", "vat_id": "Btw-id", "kvk": "KVK", "rsin": "RSIN",
           "iban": "IBAN", "customer_vat": "Btw-id afnemer", "corrects": "Correctie op factuur {n} van {d}",
           "deducts": "Aanvulling op factuur {n} van {d}",
           "pay": "Gelieve {amount} vóór {due} over te maken op {iban} t.n.v. {name}, onder vermelding van {number}.",
           "paid_note": "Betaald op {date} ({method}).", "page": "Pagina", "draft": "CONCEPT",
           "methods": {"cash": "contant", "card": "pin", "bank_transfer": "bankoverschrijving", "other": "anders"},
           "exempt": "vrij", "reverse": "verlegd", "none": "—", "rate": "{rate}"},
    "en": {"bill_to": "Bill to", "invoice_date": "Invoice date", "due_date": "Due date",
           "supply_date": "Delivery date", "period": "Period", "reference": "Reference", "number": "Number",
           "desc": "Description", "qty": "Qty", "price": "Unit price", "disc": "Discount", "vat": "VAT",
           "amount": "Amount", "subtotal": "Subtotal excl. VAT", "discount": "Of which discount",
           "vat_on": "VAT {rate} on {base}", "total": "Total incl. VAT", "total_ex": "Total",
           "paid": "Paid", "credited": "Credited", "balance": "Balance due", "vat_eur": "VAT in euro",
           "notes": "Notes", "terms": "Payment terms", "vat_id": "VAT no.", "kvk": "Chamber of Commerce", "rsin": "RSIN",
           "iban": "IBAN", "customer_vat": "Customer VAT no.", "corrects": "Correction of invoice {n} of {d}",
           "deducts": "Addition to invoice {n} of {d}",
           "pay": "Please pay {amount} by {due} to {iban} in the name of {name}, quoting {number}.",
           "paid_note": "Paid on {date} ({method}).", "page": "Page", "draft": "DRAFT",
           "methods": {"cash": "cash", "card": "card", "bank_transfer": "bank transfer", "other": "other"},
           "exempt": "exempt", "reverse": "rev. charge", "none": "—", "rate": "{rate}"},
}
SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}


def _fmt_money(value: Any, currency: str, lang: str) -> str:
    amount = Decimal(str(value or 0))
    places = currency_decimal_places(currency)
    text = f"{abs(amount):,.{places}f}"
    if lang == "nl":
        text = text.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")
    sign = "-" if amount < 0 else ""
    symbol = SYMBOLS.get(currency)
    return f"{sign}{symbol} {text}" if symbol else f"{sign}{text} {currency}"


def _fmt_date(value: Any) -> str:
    if not value:
        return ""
    text = str(value)[:10]
    try:
        y, m, d = text.split("-")
        return f"{d}-{m}-{y}"
    except ValueError:
        return text


def _vat_label(code: str, rate: Any, L: dict) -> str:
    if code in ("21", "9", "0"):
        return f"{code}%"
    if code == "custom":
        return f"{_quantity(rate)}%"
    if code in ("exempt", "kor", "non_eu_services"):
        return L["exempt"] if code == "exempt" else L["none"]
    if code in ("reverse_charge_domestic", "eu_services"):
        return L["reverse"]
    return "0%"  # eu_goods, export, zero_rated


def _columns(has_discount: bool) -> dict:
    if has_discount:
        return {"desc": 52, "desc_end": 268, "qty": 318, "price": 385, "disc": 428, "tax": 474, "amount": 543}
    return {"desc": 52, "desc_end": 300, "qty": 352, "price": 425, "disc": None, "tax": 474, "amount": 543}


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
    lang = payload.get("language") if payload.get("language") in LABELS else "nl"
    L = LABELS[lang]
    doc = pymupdf.open()
    seller = payload.get("seller_snapshot") or payload.get("seller") or {}
    customer = payload.get("customer_snapshot") or payload.get("customer") or {}
    currency = payload.get("currency", "EUR")
    money = lambda v: _fmt_money(v, currency, lang)  # noqa: E731
    draft = payload.get("status") == "draft"
    number = payload.get("invoice_number") or L["draft"]
    title = (payload.get("title") or {}).get(lang) or ("Factuur" if lang == "nl" else "Invoice")
    pages = _Pages(doc, number)
    page = pages.page
    lines_in = payload.get("lines", [])
    has_discount = any(Decimal(str(x.get("discount_percent") or 0)) for x in lines_in)
    cols = _columns(has_discount)
    qty_label, price_label = L["qty"], L["price"]
    type_cols = (payload.get("type") or {}).get("columns")
    if type_cols:
        qty_label = type_cols[0].split("|")[0 if lang == "nl" else 1]
        price_label = type_cols[1].split("|")[0 if lang == "nl" else 1]

    def header(pg: pymupdf.Page, top: float) -> float:
        pg.draw_rect(pymupdf.Rect(LEFT, top, RIGHT, top + 25), color=(0.91, 0.94, 0.97), fill=(0.91, 0.94, 0.97))
        _write(pg, cols["desc"], top + 16, L["desc"], 8, BODY, bold=True)
        _write(pg, cols["qty"], top + 16, qty_label, 8, BODY, bold=True, right=True)
        _write(pg, cols["price"], top + 16, price_label, 8, BODY, bold=True, right=True)
        if cols["disc"]:
            _write(pg, cols["disc"], top + 16, L["disc"], 8, BODY, bold=True, right=True)
        _write(pg, cols["tax"], top + 16, L["vat"], 8, BODY, bold=True, right=True)
        _write(pg, cols["amount"], top + 16, L["amount"], 8, BODY, bold=True, right=True)
        return top + 41

    # ---- heading: business name, document title and number
    name = seller.get("name") or "Business name"
    size = 22
    while size > 12 and _width(name, size, True) > 300:
        size -= 1
    _write(page, LEFT, 55, name, size, INK, bold=True)
    tsize = 21
    while tsize > 11 and _width(title.upper(), tsize, True) > 230:
        tsize -= 1
    _write(page, RIGHT, 55, title.upper(), tsize, ACCENT, bold=True, right=True)
    _write(page, RIGHT, 75, number, 10, (0.7, 0.2, 0.15) if draft else MUTED, bold=draft, right=True)

    seller_lines = [seller.get("legal_name"), seller.get("address"), seller.get("postal_city")
                    or " ".join(x for x in (seller.get("postal_code"), seller.get("city")) if x),
                    seller.get("country"), seller.get("email"), seller.get("phone"),
                    f"{L['kvk']}: {seller['kvk_number']}" if seller.get("kvk_number") else None,
                    f"{L['vat_id']}: {seller['vat_number']}" if seller.get("vat_number") else None,
                    f"{L['rsin']}: {seller['rsin']}" if seller.get("rsin") else None,
                    f"{L['iban']}: {seller['iban']}" if seller.get("iban") else None,
                    seller.get("website")]
    end_seller = _block(page, LEFT, 90, 250, seller_lines, 9, MUTED, max_lines=12)

    _write(page, 330, 100, L["bill_to"], 8, FAINT, bold=True)
    customer_lines = [customer.get("legal_name") or customer.get("name"), customer.get("address"),
                      " ".join(str(x) for x in (customer.get("postal_code"), customer.get("city")) if x),
                      customer.get("country"), customer.get("email"),
                      f"{L['customer_vat']}: {customer['tax_number']}" if customer.get("tax_number") else None]
    end_customer = _block(page, 330, 114, RIGHT - 330, customer_lines, 9, BODY, max_lines=9)

    # ---- dates and references
    meta = [(L["invoice_date"], _fmt_date(payload.get("invoice_date")))]
    if payload.get("document_kind") not in ("credit_note",) and not payload.get("payment_method") in ("cash", "card"):
        meta.append((L["due_date"], _fmt_date(payload.get("due_date"))))
    if payload.get("supply_date"):
        meta.append((L["supply_date"], _fmt_date(payload["supply_date"])))
    if payload.get("period_start") and payload.get("period_end"):
        meta.append((L["period"], f"{_fmt_date(payload['period_start'])} – {_fmt_date(payload['period_end'])}"))
    if payload.get("reference"):
        meta.append((L["reference"], str(payload["reference"])))
    y = max(end_seller, end_customer, 214) + 10
    x = LEFT
    for label, value in meta:
        width = max(_width(label, 8, True), _width(value, 9)) + 24
        if x + width > RIGHT:
            x = LEFT
            y += 28
        _write(page, x, y, label, 8, FAINT, bold=True)
        _write(page, x, y + 12, value, 9, BODY)
        x += width
    y += 22
    related = payload.get("related_invoice")
    if related:
        key = "corrects" if payload.get("document_kind") == "credit_note" else "deducts"
        y += 6
        _write(page, LEFT, y, L[key].format(n=related.get("invoice_number"), d=_fmt_date(related.get("invoice_date"))),
               9, INK, bold=True)
        y += 6
    y = header(page, y + 10)

    # ---- lines
    for line in lines_in:
        desc_lines = _wrap(str(line.get("description", "")), cols["desc_end"] - cols["desc"], 9)[:12]
        extra = 1 if line.get("supply_date") else 0
        height = (len(desc_lines) + extra) * 12.5 + 14
        y = pages.room(y, height, header)
        page = pages.page
        for i, text in enumerate(desc_lines):
            _write(page, cols["desc"], y + i * 12.5, text, 9, INK)
        if extra:
            _write(page, cols["desc"], y + len(desc_lines) * 12.5, f"{L['supply_date']}: "
                   f"{_fmt_date(line['supply_date'])}", 7.5, MUTED)
        unit = line.get("unit")
        qty = _quantity(line.get("quantity", ""))
        _write(page, cols["qty"], y, f"{qty} {unit}" if unit and unit not in ("unit", "uur") or (unit == "uur" and
               not type_cols) else qty, 8, BODY, right=True)
        _write(page, cols["price"], y, money(line.get("unit_price")), 8, BODY, right=True)
        if cols["disc"] and Decimal(str(line.get("discount_percent") or 0)):
            _write(page, cols["disc"], y, f"{_quantity(line['discount_percent'])}%", 8, BODY, right=True)
        _write(page, cols["tax"], y, _vat_label(line.get("vat_code") or "21", line.get("tax_rate"), L), 8, BODY,
               right=True)
        _write(page, cols["amount"], y, money(line.get("line_subtotal", line.get("line_total"))), 8, BODY, right=True)
        y += height
        page.draw_line((LEFT, y - 10), (RIGHT, y - 10), color=(0.9, 0.91, 0.93), width=0.4)

    # ---- totals with VAT per rate
    breakdown = payload.get("vat_breakdown") or []
    rows: list[tuple[str, Any, bool]] = [(L["subtotal"], payload.get("subtotal"), False)]
    if Decimal(str(payload.get("discount_total") or 0)):
        rows.append((L["discount"], payload.get("discount_total"), False))
    charges_vat = any(b["code"] in ("21", "9", "0", "exempt", "custom") for b in breakdown) or not breakdown
    if charges_vat:
        for b in breakdown:
            if b["code"] == "exempt":
                continue
            rate = f"{_quantity(b['rate'])}%"
            rows.append((L["vat_on"].format(rate=rate, base=money(b["base"])), b["vat"], False))
        rows.append((L["total"], payload.get("total"), True))
    else:
        rows.append((L["total_ex"], payload.get("total"), True))
    if payload.get("tax_total_eur"):
        rows.append((L["vat_eur"], None, False))
    paid = Decimal(str(payload.get("paid_total") or 0))
    credited = Decimal(str(payload.get("credited_total") or 0))
    if paid:
        rows.append((L["paid"], -paid, False))
    if credited:
        rows.append((L["credited"], -credited, False))
    if (paid or credited) and payload.get("document_kind") in ("invoice", "debit_note"):
        rows.append((L["balance"], payload.get("balance_due"), True))
    y = pages.room(y, 30 + 20 * len(rows))
    page = pages.page
    y += 12
    for label, amount, bold in rows:
        size, color = (10, INK) if bold else (9, MUTED)
        _write(page, 330, y, label, size, color, bold=bold)
        value = (_fmt_money(payload["tax_total_eur"], "EUR", lang) if label == L["vat_eur"] else money(amount))
        _write(page, cols["amount"], y, value, size, color, bold=bold, right=True)
        y += 19

    # ---- legal wording, payment instructions, notes
    blocks: list[tuple[str | None, list[str], bool]] = []
    wording = (payload.get("wording") or {}).get(lang) or []
    if wording:
        blocks.append((None, wording, True))
    kind = payload.get("document_kind") or "invoice"
    balance = Decimal(str(payload.get("balance_due") or 0))
    if kind in ("invoice", "debit_note") and payload.get("payments") and payload.get("payment_method") in ("cash", "card"):
        p0 = payload["payments"][0]
        blocks.append((None, [L["paid_note"].format(date=_fmt_date(p0.get("paid_at")),
                                                    method=L["methods"].get(p0.get("method"), p0.get("method")))],
                       False))
    elif kind in ("invoice", "debit_note") and balance > 0 and seller.get("iban"):
        blocks.append((None, [L["pay"].format(amount=money(balance), due=_fmt_date(payload.get("due_date")),
                                              iban=seller["iban"], name=seller.get("legal_name") or seller.get("name"),
                                              number=number)], False))
    if payload.get("notes"):
        blocks.append((L["notes"], [str(payload["notes"])[:2000]], False))
    if payload.get("terms"):
        blocks.append((L["terms"], [str(payload["terms"])[:2000]], False))
    for heading, paragraphs, strong in blocks:
        text_lines = [t for para in paragraphs for t in _wrap(para, RIGHT - LEFT, 8.5)][:30]
        y = pages.room(y + 10, (16 if heading else 4) + len(text_lines) * 12)
        page = pages.page
        if heading:
            _write(page, LEFT, y, heading, 9, BODY, bold=True)
            y += 14
        for text_line in text_lines:
            _write(page, LEFT, y, text_line, 8.5, INK if strong else MUTED, bold=strong)
            y += 12

    out = doc.tobytes(garbage=4, deflate=True)
    for key in [k for k in _PAGE_FONTS if k[0] == id(doc)]:
        del _PAGE_FONTS[key]
    doc.close()
    return out
