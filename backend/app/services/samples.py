"""Generate realistic sample invoices (used by tests and the demo seed script)."""

from __future__ import annotations

import io

import pymupdf


def make_invoice(
    *,
    company: str = "ABC Company B.V.",
    customer: str = "Jansen Retail B.V.",
    invoice_number: str = "INV-2026-001",
    invoice_date: str = "15-01-2026",
    due_date: str = "14-02-2026",
    iban: str = "NL91ABNA0417164300",
    vat_number: str = "NL123456789B01",
    kvk: str = "12345678",
    lines: list[tuple[str, int, float]] | None = None,
    vat_rate: float = 21.0,
    total_override: str | None = None,
    pages: int = 1,
) -> bytes:
    lines = lines or [("Consulting services", 4, 75.00), ("Software licence", 1, 200.00)]
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    def t(x, y, text, size=10, font="helv", color=(0, 0, 0)):
        _write(page, x, y, text, size, font, color)

    page.draw_rect(pymupdf.Rect(40, 40, 120, 80), color=(0.1, 0.3, 0.7), fill=(0.1, 0.3, 0.7))  # "logo"
    t(140, 62, company, 16, "hebo", (0.1, 0.2, 0.4))
    t(140, 78, "Keizersgracht 100, 1015 AA Amsterdam", 9)
    t(380, 62, "INVOICE", 20, "hebo")

    t(40, 130, "Bill to:", 9, "hebo")
    t(40, 144, customer, 10)
    t(40, 157, "Stationsplein 5", 10)
    t(40, 170, "3511 ED Utrecht", 10)

    t(360, 130, "Invoice number:", 9, "hebo")
    t(450, 130, invoice_number, 10)
    t(360, 144, "Invoice date:", 9, "hebo")
    t(450, 144, invoice_date, 10)
    t(360, 158, "Due date:", 9, "hebo")
    t(450, 158, due_date, 10)
    t(360, 172, "Reference:", 9, "hebo")
    t(450, 172, "PO-7781", 10)

    # table
    y = 220
    page.draw_line((40, y + 4), (555, y + 4), color=(0.6, 0.6, 0.6))
    t(40, y, "Description", 9, "hebo")
    t(330, y, "Qty", 9, "hebo")
    t(400, y, "Unit price", 9, "hebo")
    t(500, y, "Amount", 9, "hebo")
    subtotal = 0.0
    y += 20
    for desc, qty, price in lines:
        amount = qty * price
        subtotal += amount
        t(40, y, desc, 10)
        t(330, y, str(qty), 10)
        _right(page, 455, y, f"€ {price:,.2f}")
        _right(page, 555, y, f"€ {amount:,.2f}")
        y += 16
    page.draw_line((40, y), (555, y), color=(0.6, 0.6, 0.6))
    vat = round(subtotal * vat_rate / 100, 2)
    total = subtotal + vat
    y += 18
    t(400, y, "Subtotal", 10)
    _right(page, 555, y, f"€ {subtotal:,.2f}")
    y += 16
    t(400, y, f"VAT {vat_rate:g}%", 10)
    _right(page, 555, y, f"€ {vat:,.2f}")
    y += 16
    t(400, y, "Total", 10, "hebo")
    _right(page, 555, y, total_override or f"€ {total:,.2f}", font="hebo")

    t(40, 720, "Payment terms: 30 days", 9)
    t(40, 734, f"Please transfer the amount to IBAN {iban} stating the invoice number.", 9)
    t(40, 790, f"{company}  |  KvK: {kvk}  |  VAT: {vat_number}  |  info@abc-company.nl", 8,
      color=(0.4, 0.4, 0.4))
    for i in range(1, pages):
        p = doc.new_page(width=595, height=842)
        p.insert_text((40, 60), f"Terms and conditions - page {i + 1}", fontsize=12, fontname="hebo")
        p.insert_text((40, 90), f"Supplier: {company}", fontsize=10)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


_FONTS: dict[str, pymupdf.Font] = {}


def _font(code: str) -> pymupdf.Font:
    if code not in _FONTS:
        _FONTS[code] = pymupdf.Font(code)
    return _FONTS[code]


def _write(page, x, y, text, size=10.0, font="helv", color=(0, 0, 0)) -> None:
    tw = pymupdf.TextWriter(page.rect)
    tw.append((x, y), text, font=_font(font), fontsize=size)
    tw.write_text(page, color=color)


def _right(page: pymupdf.Page, x_right: float, y: float, text: str, font: str = "helv", size: float = 10) -> None:
    w = _font(font).text_length(text, fontsize=size)
    _write(page, x_right - w, y, text, size, font)


def make_scanned(pdf_bytes: bytes, dpi: int = 150) -> bytes:
    """Rasterise a PDF so it behaves like a scanned document (image only)."""
    src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi)
        np = out.new_page(width=page.rect.width, height=page.rect.height)
        np.insert_image(np.rect, stream=pix.tobytes("png"))
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()
