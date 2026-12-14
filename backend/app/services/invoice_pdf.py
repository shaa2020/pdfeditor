"""Small serverless-friendly invoice PDF renderer using the existing PyMuPDF dependency.

Text is written with embedded Unicode fonts (so names like "Łódź" or "Müller" print correctly),
right-aligned columns are measured, and long text is wrapped onto as many lines as it needs:
PyMuPDF's insert_textbox silently writes nothing when text does not fit, so it is not used.
"""

from __future__ import annotations

from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache
from typing import Any

import pymupdf

from app.services.invoice_themes import Theme, get_theme
from app.services.payment_qr import qr_matrix

from app.services.money import currency_decimal_places

PAGE_W, PAGE_H = 595, 842
LEFT, RIGHT = 44, 551
BOTTOM = 772
FOOTER_Y = 796

INK = (0.1, 0.16, 0.24)
BODY = (0.15, 0.19, 0.25)
MUTED = (0.32, 0.36, 0.42)
FAINT = (0.4, 0.44, 0.5)
ACCENT = (0.1, 0.35, 0.55)


# The design being drawn; set for the length of one render_invoice_pdf call.
_THEME: ContextVar[Theme] = ContextVar("invoice_theme", default=get_theme(None))

FONTS = {"sans": ("helv", "hebo"), "serif": ("tiro", "tibo")}


@lru_cache(maxsize=None)
def _font(key: str) -> pymupdf.Font:
    return pymupdf.Font(key)


def _pick(text: str, bold: bool, head: bool = False) -> tuple[str, pymupdf.Font]:
    theme = _THEME.get()
    face = theme.heading_font if head else theme.body_font
    key = FONTS.get(face, FONTS["sans"])[1 if bold else 0]
    font = _font(key)
    if all(font.has_glyph(ord(ch)) or ch in "\n\r\t" for ch in text):
        return f"Inv{key}", font
    return "InvU", _font("cjk")  # CJK and other scripts the base fonts don't cover


def _width(text: str, size: float, bold: bool = False, head: bool = False) -> float:
    return _pick(text, bold, head)[1].text_length(text, fontsize=size)


def _write(page: pymupdf.Page, x: float, y: float, text: str, size: float = 9, color=BODY,
           bold: bool = False, right: bool = False, head: bool = False, center: bool = False) -> None:
    text = str(text)
    if not text:
        return
    name, font = _pick(text, bold, head)
    if center:
        x -= font.text_length(text, fontsize=size) / 2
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

    def __init__(self, doc: pymupdf.Document, heading: str):
        self.doc, self.heading = doc, heading
        self.page = doc.new_page(width=PAGE_W, height=PAGE_H)

    def room(self, y: float, needed: float, table_header=None) -> float:
        if y + needed <= BOTTOM:
            return y
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        _write(self.page, LEFT, 44, self.heading, 9, MUTED, bold=True)
        y = 70
        if table_header:
            y = table_header(self.page, y)
        return y


LABELS = {
    "nl": {"bill_to": "Factuur aan", "from": "Van", "pay_heading": "Betaalgegevens", "page_of": "Pagina {i} van {n}", "invoice_date": "Factuurdatum", "due_date": "Vervaldatum",
           "supply_date": "Leverdatum", "period": "Periode", "reference": "Referentie", "number": "Nummer",
           "desc": "Omschrijving", "qty": "Aantal", "price": "Prijs", "disc": "Korting", "vat": "Btw",
           "amount": "Bedrag", "subtotal": "Subtotaal excl. btw", "discount": "Waarvan korting",
           "vat_on": "Btw {rate} over {base}", "total": "Totaal incl. btw", "total_ex": "Totaal",
           "paid": "Betaald", "credited": "Gecrediteerd", "balance": "Te betalen", "vat_eur": "Btw in euro",
           "notes": "Opmerkingen", "terms": "Betalingsvoorwaarden", "vat_id": "Btw-id", "kvk": "KVK", "rsin": "RSIN",
           "iban": "IBAN", "customer_vat": "Btw-id afnemer", "corrects": "Correctie op factuur {n} van {d}",
           "deducts": "Aanvulling op factuur {n} van {d}",
           "paid_note": "Betaald op {date} ({method}).", "page": "Pagina", "draft": "CONCEPT",
           "qr_scan": "Scan om te betalen|met uw bankapp",
           "qr_scan_link": "Scan om te betalen|met uw telefooncamera",
           "pay_online": "Betaal direct online met iDEAL", "pay_rows": ("Te betalen", "Uiterlijk", "IBAN", "BIC", "Ten name van", "Kenmerk"),
           "qr_pending": "Hier komt een QR-code om te betalen zodra de factuur is uitgegeven.",
           "methods": {"cash": "contant", "card": "pin", "bank_transfer": "bankoverschrijving", "other": "anders"},
           "exempt": "vrij", "reverse": "verlegd", "none": "—", "rate": "{rate}"},
    "en": {"bill_to": "Bill to", "from": "From", "pay_heading": "Payment details", "page_of": "Page {i} of {n}", "invoice_date": "Invoice date", "due_date": "Due date",
           "supply_date": "Delivery date", "period": "Period", "reference": "Reference", "number": "Number",
           "desc": "Description", "qty": "Qty", "price": "Unit price", "disc": "Discount", "vat": "VAT",
           "amount": "Amount", "subtotal": "Subtotal excl. VAT", "discount": "Of which discount",
           "vat_on": "VAT {rate} on {base}", "total": "Total incl. VAT", "total_ex": "Total",
           "paid": "Paid", "credited": "Credited", "balance": "Balance due", "vat_eur": "VAT in euro",
           "notes": "Notes", "terms": "Payment terms", "vat_id": "VAT no.", "kvk": "Chamber of Commerce", "rsin": "RSIN",
           "iban": "IBAN", "customer_vat": "Customer VAT no.", "corrects": "Correction of invoice {n} of {d}",
           "deducts": "Addition to invoice {n} of {d}",
           "paid_note": "Paid on {date} ({method}).", "page": "Page", "draft": "DRAFT",
           "qr_scan": "Scan to pay|with your banking app",
           "qr_scan_link": "Scan to pay|with your phone camera",
           "pay_online": "Pay online now with iDEAL", "pay_rows": ("Amount due", "Pay by", "IBAN", "BIC", "Account name", "Reference"),
           "qr_pending": "A QR code to pay with appears here once the invoice is issued.",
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


QR_SIZE = 84  # points: about 3 cm, comfortably scannable from paper and screen
RULE = (0.86, 0.88, 0.91)
TINT = (0.955, 0.965, 0.98)
WHITE = (1, 1, 1)


def _draw_qr(page: pymupdf.Page, x: float, y: float, payload: str | None) -> None:
    """The QR code with its top-left corner at (x, y); a dashed placeholder when there is no payload yet."""
    rect = pymupdf.Rect(x, y, x + QR_SIZE, y + QR_SIZE)
    page.draw_rect(rect, color=None, fill=WHITE, width=0)
    if not payload:
        page.draw_rect(rect, color=(0.7, 0.73, 0.78), width=0.8, dashes="[3 3] 0")
        _write(page, x + QR_SIZE / 2 - _width("QR", 11, True) / 2, y + QR_SIZE / 2 + 4, "QR", 11, FAINT, bold=True)
        return
    matrix = qr_matrix(payload)
    # A quiet zone of 3 modules inside the white box, so the code also scans on a tinted panel.
    cell = QR_SIZE / (len(matrix) + 6)
    shape = page.new_shape()
    for r, row in enumerate(matrix):
        c = 0
        while c < len(row):
            if not row[c]:
                c += 1
                continue
            start = c
            while c < len(row) and row[c]:
                c += 1
            left, top = x + (start + 3) * cell, y + (r + 3) * cell
            # A hair of overlap avoids white seams between modules in some PDF viewers.
            shape.draw_rect(pymupdf.Rect(left, top, x + (c + 3) * cell + 0.05, top + cell + 0.05))
    shape.finish(color=None, fill=(0, 0, 0), width=0)
    shape.commit()


def _group_iban(iban: str) -> str:
    iban = iban.replace(" ", "")
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def _payment_panel(pages: _Pages, y: float, details: list[tuple[str, str]], qr: dict, L: dict, T: Theme) -> float:
    """A boxed payment section: what to pay, where and with which reference; the SEPA QR code beside it."""
    show_qr = bool(qr.get("payload") or qr.get("pending"))
    pad = 16
    if show_qr:
        caption = L["qr_scan_link" if qr.get("kind") == "link" else "qr_scan"].split("|") if qr.get("payload") else _wrap(L["qr_pending"], QR_SIZE + 40, 7.5)[:3]
    else:
        caption = []
    value_x = LEFT + pad + max(_width(label, 8.5) for label, _ in details) + 18
    value_w = RIGHT - pad - (QR_SIZE + 24 if show_qr else 0) - value_x
    rows = [(label, _wrap(value, value_w, 9, bold=i == 0)[:2]) for i, (label, value) in enumerate(details)]
    text_h = 22 + sum(len(v) * 12 + 5 for _, v in rows)
    qr_h = QR_SIZE + 6 + len(caption) * 10 if show_qr else 0
    height = max(text_h, qr_h) + pad * 2 - 6
    y = pages.room(y + 18, height + 4)
    page = pages.page
    box = pymupdf.Rect(LEFT, y, RIGHT, y + height)
    if T.panel == "outline":
        page.draw_rect(box, color=RULE, fill=WHITE, width=0.8, radius=0.04)
        page.draw_line((LEFT + pad, y), (LEFT + pad + 60, y), color=T.accent, width=2)
    else:
        page.draw_rect(box, color=RULE, fill=T.tint, width=0.6, radius=0.04)
    ty = y + pad + 8
    _write(page, LEFT + pad, ty, L["pay_heading"], 10.5, T.ink, bold=True, head=True)
    ty += 21
    for i, (label, values) in enumerate(rows):
        _write(page, LEFT + pad, ty, label, 8.5, MUTED)
        for j, v in enumerate(values):
            _write(page, value_x, ty + j * 12, v, 9.5 if i == 0 else 9, T.ink, bold=i == 0)
        ty += len(values) * 12 + 5
    if show_qr:
        qx = RIGHT - pad - QR_SIZE
        qy = y + pad - 4
        _draw_qr(page, qx, qy, qr.get("payload"))
        cy = qy + QR_SIZE + 11
        for k, c in enumerate(caption):
            bold = bool(qr.get("payload")) and k == 0
            _write(page, qx + QR_SIZE / 2, cy, c, 7.5, T.ink if qr.get("payload") else FAINT, bold=bold,
                   center=True)
            cy += 10
    return y + height


def _pay_online_button(pages: _Pages, y: float, url: str, L: dict, T: Theme) -> float:
    """A tappable "pay online" button under the payment details, linking to the invoice's pay page."""
    label = L["pay_online"]
    w = _width(label, 9.5, bold=True) + 36
    y = pages.room(y + 10, 40)
    page = pages.page
    rect = pymupdf.Rect(LEFT, y, LEFT + w, y + 26)
    page.draw_rect(rect, color=T.accent, fill=T.accent, width=0, radius=0.3)
    _write(page, LEFT + w / 2, y + 17, label, 9.5, WHITE, bold=True, center=True)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": url})
    short = url.split("://", 1)[-1]
    _write(page, LEFT + w + 12, y + 17, short if len(short) <= 60 else short[:57] + "...", 7.5, MUTED)
    return y + 26


def _mix(color, amount: float):
    """color blended into white: amount 0 is white, 1 is the colour itself."""
    return tuple(1 - (1 - c) * amount for c in color)


def _logo_rect(data: bytes, x: float, y: float, max_w: float, max_h: float) -> pymupdf.Rect | None:
    try:
        pix = pymupdf.Pixmap(data)
    except Exception:  # noqa: BLE001 - an unreadable logo is left out, never a failed invoice
        return None
    if not pix.width or not pix.height:
        return None
    scale = min(max_w / pix.width, max_h / pix.height)
    return pymupdf.Rect(x, y, x + pix.width * scale, y + pix.height * scale)


def _footer_lines(seller: dict, L: dict, width: float) -> list[str]:
    """Registration details on the first line, bank details on the second."""
    sep = "   ·   "
    company = [seller.get("legal_name") or seller.get("name"),
               f"{L['kvk']}: {seller['kvk_number']}" if seller.get("kvk_number") else None,
               f"{L['vat_id']}: {seller['vat_number']}" if seller.get("vat_number") else None,
               f"{L['rsin']}: {seller['rsin']}" if seller.get("rsin") else None]
    bank = [f"{L['iban']}: {_group_iban(seller['iban'])}" if seller.get("iban") else None,
            f"BIC: {seller['bic']}" if seller.get("bic") else None,
            seller.get("website")]
    lines = [sep.join(p for p in group if p) for group in (company, bank)]
    return [_wrap(t, width, 7.5)[0] if _width(t, 7.5) > width else t for t in lines if t]


def render_invoice_pdf(payload: dict[str, Any]) -> bytes:
    """Render an issued-invoice snapshot, or current draft data for preview/download.

    payload["template"] picks the design (see app/services/invoice_themes.py).
    """
    T = get_theme(payload.get("template"))
    token = _THEME.set(T)
    try:
        return _render(payload, T)
    finally:
        _THEME.reset(token)


def _render(payload: dict[str, Any], T: Theme) -> bytes:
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
    shown_title = title.upper() if T.title_upper else title
    pages = _Pages(doc, f"{title} {number}")
    page = pages.page
    lines_in = payload.get("lines", [])
    has_discount = any(Decimal(str(x.get("discount_percent") or 0)) for x in lines_in)
    cols = _columns(has_discount)
    qty_label, price_label = L["qty"], L["price"]
    type_cols = (payload.get("type") or {}).get("columns")
    if type_cols:
        qty_label = type_cols[0].split("|")[0 if lang == "nl" else 1]
        price_label = type_cols[1].split("|")[0 if lang == "nl" else 1]
    draft_red = (0.7, 0.2, 0.15)

    def header(pg: pymupdf.Page, top: float) -> float:
        label_color = WHITE
        if T.table in ("solid", "accent"):
            pg.draw_rect(pymupdf.Rect(LEFT, top, RIGHT, top + 24), color=None,
                         fill=T.ink if T.table == "solid" else T.accent, width=0)
        elif T.table == "tint":
            pg.draw_rect(pymupdf.Rect(LEFT, top, RIGHT, top + 24), color=None, fill=_mix(T.accent, 0.12), width=0)
            label_color = T.ink
        else:  # line: labels over a rule in the accent colour
            pg.draw_line((LEFT, top + 24), (RIGHT, top + 24), color=T.accent, width=1.3)
            label_color = T.ink
        for key, label, right in (("desc", L["desc"], False), ("qty", qty_label, True), ("price", price_label, True),
                                  ("disc", L["disc"], True), ("tax", L["vat"], True), ("amount", L["amount"], True)):
            if cols.get(key):
                _write(pg, cols[key], top + 15.5, label, 8, label_color, bold=True, right=right)
        return top + 41

    def fit(text: str, size: float, max_w: float, bold: bool = True) -> float:
        while size > 11 and _width(text, size, bold, head=True) > max_w:
            size -= 1
        return size

    # ---- heading: logo or business name; document title and number
    logo = payload.get("logo")
    name = seller.get("name") or "Business name"
    if T.header == "band":
        band_h = 112
        band_color = T.ink if T.band == "ink" else T.accent
        page.draw_rect(pymupdf.Rect(0, 0, PAGE_W, band_h), color=None, fill=band_color, width=0)
        rect = _logo_rect(logo, LEFT + 10, 34, 150, 44) if logo else None
        if rect:  # a white card keeps any logo readable on the coloured band
            page.draw_rect(pymupdf.Rect(LEFT, rect.y0 - 10, rect.x1 + 10, rect.y1 + 10), color=None, fill=WHITE,
                           width=0, radius=0.12)
            page.insert_image(rect, stream=logo)
        else:
            _write(page, LEFT, 64, name, fit(name, 22, 300), WHITE, bold=True, head=True)
        _write(page, RIGHT, 62, shown_title, fit(shown_title, 22, 240), WHITE, bold=True, right=True, head=True)
        _write(page, RIGHT, 81, number, 10, WHITE if not draft else (1, 0.85, 0.8), bold=draft, right=True)
        head_bottom = band_h - 14
    elif T.header == "centered":
        mid = PAGE_W / 2
        rect = _logo_rect(logo, 0, 34, 170, 50) if logo else None
        if rect:
            rect = pymupdf.Rect(mid - rect.width / 2, rect.y0, mid + rect.width / 2, rect.y1)
            page.insert_image(rect, stream=logo)
            ty = rect.y1 + 30
        else:
            _write(page, mid, 62, name, fit(name, 24, 420), T.ink, bold=True, head=True, center=True)
            ty = 92
        tsize = fit(shown_title, 15, 300)
        tw = _width(shown_title, tsize, True, head=True)
        _write(page, mid, ty, shown_title, tsize, T.accent, bold=True, head=True, center=True)
        page.draw_line((LEFT, ty - 4), (mid - tw / 2 - 14, ty - 4), color=T.accent, width=0.7)
        page.draw_line((mid + tw / 2 + 14, ty - 4), (RIGHT, ty - 4), color=T.accent, width=0.7)
        _write(page, mid, ty + 16, number, 9.5, draft_red if draft else MUTED, bold=draft, center=True)
        head_bottom = ty + 22
    else:
        rect = _logo_rect(logo, LEFT, 36, 170, 52) if logo else None
        if rect:
            page.insert_image(rect, stream=logo)
            head_bottom = rect.y1
        else:
            _write(page, LEFT, 62, name, fit(name, 22, 300), T.ink, bold=True, head=True)
            head_bottom = 66
        _write(page, RIGHT, 62, shown_title, fit(shown_title, 22, 240), T.accent, bold=True, right=True, head=True)
        _write(page, RIGHT, 80, number, 10, draft_red if draft else MUTED, bold=draft, right=True)

    # ---- parties
    top = max(head_bottom, 84) + 30
    _write(page, LEFT, top, L["from"], 7.5, FAINT, bold=True)
    _write(page, LEFT, top + 15, seller.get("legal_name") or seller.get("name") or "", 9.5, T.ink, bold=True)
    seller_lines = [seller.get("address"), seller.get("postal_city")
                    or " ".join(x for x in (seller.get("postal_code"), seller.get("city")) if x),
                    seller.get("country"), seller.get("email"), seller.get("phone"), seller.get("website")]
    end_seller = _block(page, LEFT, top + 29, 250, seller_lines, 9, MUTED, max_lines=9)
    cx = 320
    _write(page, cx, top, L["bill_to"], 7.5, FAINT, bold=True)
    _write(page, cx, top + 15, customer.get("legal_name") or customer.get("name") or "", 9.5, T.ink, bold=True)
    customer_lines = [customer.get("address"),
                      " ".join(str(x) for x in (customer.get("postal_code"), customer.get("city")) if x),
                      customer.get("country"), customer.get("email"),
                      f"{L['customer_vat']}: {customer['tax_number']}" if customer.get("tax_number") else None]
    end_customer = _block(page, cx, top + 29, RIGHT - cx, customer_lines, 9, BODY, max_lines=9)

    # ---- details strip: number, dates and references
    meta = [(L["number"], number), (L["invoice_date"], _fmt_date(payload.get("invoice_date")))]
    if payload.get("document_kind") not in ("credit_note",) and not payload.get("payment_method") in ("cash", "card"):
        meta.append((L["due_date"], _fmt_date(payload.get("due_date"))))
    if payload.get("supply_date"):
        meta.append((L["supply_date"], _fmt_date(payload["supply_date"])))
    if payload.get("period_start") and payload.get("period_end"):
        meta.append((L["period"], f"{_fmt_date(payload['period_start'])} – {_fmt_date(payload['period_end'])}"))
    if payload.get("reference"):
        meta.append((L["reference"], str(payload["reference"])[:60]))
    inset = 0 if T.details == "plain" else 14
    rows_meta: list[list[tuple[str, str, float]]] = [[]]
    x = LEFT + inset
    for label, value in meta:
        width = max(_width(label, 7.5, True), _width(value, 9.5, True)) + 30
        if x + width > RIGHT - 10 and rows_meta[-1]:
            rows_meta.append([])
            x = LEFT + inset
        rows_meta[-1].append((label, value, x))
        x += width
    y = max(end_seller, end_customer) + 12
    strip_h = 16 + 30 * len(rows_meta)
    strip = pymupdf.Rect(LEFT, y, RIGHT, y + strip_h)
    if T.details == "strip":
        page.draw_rect(strip, color=None, fill=T.tint, width=0)
        page.draw_line((LEFT, y), (LEFT, y + strip_h), color=T.accent, width=2.5)
    elif T.details == "outline":
        page.draw_rect(strip, color=RULE, width=0.8, radius=0.06)
    else:
        page.draw_line((LEFT, y), (RIGHT, y), color=RULE, width=0.7)
        page.draw_line((LEFT, y + strip_h), (RIGHT, y + strip_h), color=RULE, width=0.7)
    ry = y + 20
    for row in rows_meta:
        for label, value, mx in row:
            _write(page, mx, ry, label, 7.5, FAINT, bold=True)
            _write(page, mx, ry + 13, value, 9.5, T.ink, bold=True)
        ry += 30
    y += strip_h + 8
    related = payload.get("related_invoice")
    if related:
        key = "corrects" if payload.get("document_kind") == "credit_note" else "deducts"
        y += 12
        _write(page, LEFT, y, L[key].format(n=related.get("invoice_number"), d=_fmt_date(related.get("invoice_date"))),
               9, T.ink, bold=True)
    y = header(page, y + 14)

    # ---- lines
    zebra = _mix(T.accent, 0.035)
    for index, line in enumerate(lines_in):
        desc_lines = _wrap(str(line.get("description", "")), cols["desc_end"] - cols["desc"], 9)[:12]
        extra = 1 if line.get("supply_date") else 0
        height = (len(desc_lines) + extra) * 12.5 + 14
        before = pages.page
        y = pages.room(y, height, header)
        page = pages.page
        if page is not before:
            index = 0  # stripes restart under the repeated table heading
        if T.rows == "zebra" and index % 2 == 1:
            page.draw_rect(pymupdf.Rect(LEFT, y - 15, RIGHT, y + height - 12), color=None, fill=zebra, width=0)
        for i, text in enumerate(desc_lines):
            _write(page, cols["desc"], y + i * 12.5, text, 9, T.ink)
        if extra:
            _write(page, cols["desc"], y + len(desc_lines) * 12.5, f"{L['supply_date']}: "
                   f"{_fmt_date(line['supply_date'])}", 7.5, MUTED)
        unit = line.get("unit")
        qty = _quantity(line.get("quantity", ""))
        _write(page, cols["qty"], y, f"{qty} {unit}" if unit and unit not in ("unit", "uur") or (unit == "uur" and
               not type_cols) else qty, 8.5, BODY, right=True)
        _write(page, cols["price"], y, money(line.get("unit_price")), 8.5, BODY, right=True)
        if cols["disc"] and Decimal(str(line.get("discount_percent") or 0)):
            _write(page, cols["disc"], y, f"{_quantity(line['discount_percent'])}%", 8.5, BODY, right=True)
        _write(page, cols["tax"], y, _vat_label(line.get("vat_code") or "21", line.get("tax_rate"), L), 8.5, BODY,
               right=True)
        _write(page, cols["amount"], y, money(line.get("line_subtotal", line.get("line_total"))), 8.5, T.ink,
               right=True)
        y += height
        if T.rows == "rules":
            page.draw_line((LEFT, y - 10), (RIGHT, y - 10), color=RULE, width=0.5)
    if T.rows != "rules":
        page.draw_line((LEFT, y - 10), (RIGHT, y - 10), color=RULE, width=0.6)

    # ---- totals with VAT per rate; the amount to pay stands out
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
    y = pages.room(y, 30 + 22 * len(rows))
    page = pages.page
    y += 8
    tx = 320
    for label, amount, bold in rows:
        value = (_fmt_money(payload["tax_total_eur"], "EUR", lang) if label == L["vat_eur"] else money(amount))
        if bold:
            y += 4
            band = pymupdf.Rect(tx - 10, y - 15, RIGHT, y + 9)
            if T.total == "band":
                page.draw_rect(band, color=None, fill=T.accent, width=0)
                color = WHITE
            elif T.total == "tint":
                page.draw_rect(band, color=None, fill=_mix(T.accent, 0.1), width=0)
                color = T.ink
            else:
                page.draw_line((band.x0, band.y0), (RIGHT, band.y0), color=T.accent, width=1.2)
                page.draw_line((band.x0, band.y1), (RIGHT, band.y1), color=T.accent, width=1.2)
                color = T.accent
            _write(page, tx, y, label, 10.5, color, bold=True, head=True)
            _write(page, cols["amount"], y, value, 11, color, bold=True, right=True, head=True)
            y += 26
        else:
            _write(page, tx, y, label, 9, MUTED)
            _write(page, cols["amount"], y, value, 9, BODY, right=True)
            y += 19

    # ---- legal wording, payment, notes
    wording = (payload.get("wording") or {}).get(lang) or []
    if wording:
        text_lines = [t for para in wording for t in _wrap(para, RIGHT - LEFT - 12, 8.5, bold=True)][:12]
        y = pages.room(y + 10, len(text_lines) * 12 + 6)
        page = pages.page
        page.draw_line((LEFT, y - 9), (LEFT, y - 9 + len(text_lines) * 12), color=T.accent, width=2)
        for t in text_lines:
            _write(page, LEFT + 10, y, t, 8.5, T.ink, bold=True)
            y += 12
    kind = payload.get("document_kind") or "invoice"
    balance = Decimal(str(payload.get("balance_due") or 0))
    if kind in ("invoice", "debit_note") and payload.get("payments") and payload.get("payment_method") in ("cash", "card"):
        p0 = payload["payments"][0]
        y = pages.room(y + 12, 14)
        _write(pages.page, LEFT, y, L["paid_note"].format(date=_fmt_date(p0.get("paid_at")),
                                                          method=L["methods"].get(p0.get("method"), p0.get("method"))),
               9, T.ink, bold=True)
        y += 6
    elif kind in ("invoice", "debit_note") and balance > 0 and seller.get("iban"):
        r = L["pay_rows"]
        details = [(r[0], money(balance)), (r[1], _fmt_date(payload.get("due_date"))),
                   (r[2], _group_iban(seller["iban"]))]
        if seller.get("bic"):
            details.append((r[3], seller["bic"]))
        payee = seller.get("account_holder") or seller.get("legal_name") or seller.get("name") or ""
        details += [(r[4], payee), (r[5], number)]
        y = _payment_panel(pages, y, details, payload.get("payment_qr") or {}, L, T)
        if payload.get("pay_url"):
            y = _pay_online_button(pages, y, payload["pay_url"], L, T)
    for heading, body in ((L["notes"], payload.get("notes")), (L["terms"], payload.get("terms"))):
        if not body:
            continue
        text_lines = _wrap(str(body)[:2000], RIGHT - LEFT, 8.5)[:30]
        y = pages.room(y + 16, 16 + len(text_lines) * 12)
        page = pages.page
        _write(page, LEFT, y, heading, 9, T.ink, bold=True, head=True)
        y += 14
        for t in text_lines:
            _write(page, LEFT, y, t, 8.5, MUTED)
            y += 12

    # ---- on every page: the design's edge bars, registration details and page numbers
    footer = _footer_lines(seller, L, RIGHT - LEFT - 70)
    total = len(doc)
    for i, pg in enumerate(doc):
        if T.top_bar:
            pg.draw_rect(pymupdf.Rect(0, 0, PAGE_W, 7), color=None, fill=T.accent, width=0)
        if T.side_bar:
            pg.draw_rect(pymupdf.Rect(0, 0, 9, PAGE_H), color=None, fill=T.accent, width=0)
        pg.draw_line((LEFT, FOOTER_Y), (RIGHT, FOOTER_Y), color=RULE, width=0.6)
        for j, t in enumerate(footer):
            _write(pg, LEFT, FOOTER_Y + 13 + j * 10, t, 7.5, MUTED)
        _write(pg, RIGHT, FOOTER_Y + 13, L["page_of"].format(i=i + 1, n=total), 7.5, MUTED, right=True)

    out = doc.tobytes(garbage=4, deflate=True)
    for key in [k for k in _PAGE_FONTS if k[0] == id(doc)]:
        del _PAGE_FONTS[key]
    doc.close()
    return out
