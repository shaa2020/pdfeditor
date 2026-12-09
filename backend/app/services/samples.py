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


def _nl(value: float, decimals: int = 2) -> str:
    """1234.5 -> '1.234,50' (Dutch number format)."""
    us = f"{value:,.{decimals}f}"
    return us.replace(",", "_").replace(".", ",").replace("_", ".")


def make_weight_invoice(
    *,
    company: str = "Groente Groothandel B.V.",
    lines: list[tuple[str, float, float, int]] | None = None,
    vat_rate: float = 9.0,
    headers: tuple[str, str, str, str] = ("Omschrijving", "Gewicht (kg)", "Prijs per kg", "Bedrag"),
    discount: float = 0.0,
) -> bytes:
    """A Dutch invoice priced by weight: description | kg | price per kg | amount.

    lines: (description, kg, price per kg, decimals shown for the weight).
    """
    lines = lines or [("Tomaten los", 125.0, 2.40, 1), ("Uien geel", 12.5, 1.10, 1), ("Saffraan", 0.75, 8.00, 3)]
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    def t(x, y, text, size=10, font="helv"):
        _write(page, x, y, text, size, font)

    t(40, 62, company, 16, "hebo")
    t(40, 78, "Marktweg 12, 2671 AB Naaldwijk", 9)
    t(400, 62, "FACTUUR", 20, "hebo")
    t(40, 130, "Factuur aan:", 9, "hebo")
    t(40, 144, "Restaurant De Haven", 10)
    t(360, 130, "Factuurnummer:", 9, "hebo")
    t(450, 130, "F-2026-0042", 10)
    t(360, 144, "Factuurdatum:", 9, "hebo")
    t(450, 144, "15-01-2026", 10)
    t(360, 158, "Vervaldatum:", 9, "hebo")
    t(450, 158, "14-02-2026", 10)

    y = 220
    page.draw_line((40, y + 4), (555, y + 4), color=(0.6, 0.6, 0.6))
    t(40, y, headers[0], 9, "hebo")
    t(300, y, headers[1], 9, "hebo")
    t(390, y, headers[2], 9, "hebo")
    t(510, y, headers[3], 9, "hebo")
    subtotal = 0.0
    y += 20
    for desc, kg, price, dec in lines:
        amount = round(kg * price, 2)
        subtotal += amount
        t(40, y, desc, 10)
        _right(page, 350, y, f"{_nl(kg, dec)} kg")
        _right(page, 455, y, f"€ {_nl(price)}")
        _right(page, 555, y, f"€ {_nl(amount)}")
        y += 16
    page.draw_line((40, y), (555, y), color=(0.6, 0.6, 0.6))
    subtotal -= discount  # a discount taken off without its own line item
    vat = round(subtotal * vat_rate / 100, 2)
    y += 18
    t(390, y, "Subtotaal", 10)
    _right(page, 555, y, f"€ {_nl(subtotal)}")
    y += 16
    t(390, y, f"BTW {vat_rate:g}%", 10)
    _right(page, 555, y, f"€ {_nl(vat)}")
    y += 16
    t(390, y, "Totaal", 10, "hebo")
    _right(page, 555, y, f"€ {_nl(subtotal + vat)}", font="hebo")
    t(40, 734, "Gelieve te betalen op IBAN NL91ABNA0417164300 o.v.v. het factuurnummer.", 9)
    t(40, 790, f"{company}  |  KvK: 12345678  |  BTW: NL123456789B01", 8)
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


def make_pieces_and_kg_invoice() -> bytes:
    """A meat-wholesale style invoice: a pieces column ("Aantal") next to a kg column ("Hoeveelheid"),
    price and amount in one run of text ("€23,50 /kg   €636,38"), headings inside the table, a credit
    line, an unlabelled sum row and a VAT line "BTW Laag (9,0%) over €881,30"."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    def t(x, y, text, size=9.0, right=False):
        if right:
            _right(page, x, y, text, size=size)
        else:
            _write(page, x, y, text, size)

    t(30, 92, "Voorbeeld Klant B.V.")
    t(30, 192, "Factuurdatum :  03-08-2025")
    t(30, 204, "Factuurnr :")
    t(120, 204, "253000")
    page.draw_rect(pymupdf.Rect(30, 252, 566, 266), color=None, fill=(0.5, 0.5, 0.5))
    t(30, 262, "Aantal")
    t(69, 262, "Artikel")
    t(396, 262, "Hoeveelheid", right=True)
    t(451, 262, "Prijs")
    t(490, 262, "Bedrag")
    t(549, 262, "BTW")
    t(30, 278, "Leverdatum 2-8-2025")
    t(30, 290, "Pakbon 47000")
    rows = [(325, "2,0", "100 Staartstuk graangevoerd", "27,08", "€23,50 /kg", "€636,38"),
            (342, "0,0", "100 Staartstuk graangevoerd", "-27,08", "€23,50 /kg", "€-636,38"),
            (382, "0,0", "200 Dunne lende heel", "25,07", "€23,50 /kg", "€589,15"),
            (399, "0,0", "300 Lamsrack", "9,82", "€29,75 /kg", "€292,15")]
    for y, pcs, desc, kg, price, amount in rows:
        t(30, y, pcs)
        t(69, y, desc)
        t(396, y, kg, right=True)
        t(423, y, price)
        t(521, y, amount, right=True)
        t(549, y, "Laag", size=7)
    t(30, 367, "Factuurregels")
    t(396, 422, "52,1500", right=True)
    t(521, 422, "€881,30", right=True)
    t(273, 462, "BTW Laag (9,0%) over €881,30")
    t(521, 462, "€79,32", right=True)
    t(336, 492, "Totaalbedrag")
    t(521, 492, "€960,62", right=True)
    out = doc.tobytes()
    doc.close()
    return out


def make_cash_and_carry_invoice() -> bytes:
    """Dot decimals ("€ 10.79"), an "Inhoud" (pack size) column next to "Aantal", blank text lines, the
    subtotal printed twice ("Totaal ex." under the lines and "Totaalbedrag excl. BTW") and a VAT line
    labelled only "9%"."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _write(page, 26, 137, " ")  # lines of only spaces, as some generators write them
    _write(page, 26, 137, "Voorbeeld Klant B.V.", 10)
    _write(page, 413, 137, "Factuur Nr", 10)
    _write(page, 507, 137, "2500001", 10)
    y = 202
    for x, h in ((26, "Artikel"), (298, "Aantal"), (343, "Inhoud"), (422, "Prijs"), (466, "BTW (%)")):
        _write(page, x, y, h, 9, "hebo")
    _right(page, 570, y, "Totaal", "hebo", 9)
    _write(page, 23, 212, "  ")
    _write(page, 26, 223, "Besteldatum", 8)
    _write(page, 126, 223, "22-01-2025", 8, "hebo")
    for y, desc, qty, pack, price, amount in ((237, "Burger broodjes", "1.00", "8 x 6 stuks", "€ 10.79", "€ 10.79"),
                                              (248, "Kipburger krokant", "5.00", "1 kilo", "€ 6.49", "€ 32.45")):
        _write(page, 26, y, desc, 8)
        _write(page, 298, y, qty, 8)
        _write(page, 343, y, pack, 8)
        _right(page, 444, y, price, size=8)
        _write(page, 482, y, "9", 8)
        _right(page, 569, y, amount, size=8)
    _write(page, 470, 259, "Totaal ex.", 8)
    _right(page, 569, 259, "€ 43.24", size=8)
    _right(page, 457, 270, "Totaalbedrag excl. BTW", size=9)
    _right(page, 571, 270, "€ 43.24", size=9)
    _right(page, 457, 282, "9%", size=9)
    _right(page, 571, 282, "€ 3.89", size=9)
    _right(page, 457, 295, "Totaalbedrag incl. BTW", size=9)
    _right(page, 572, 297, "€ 47.13", "hebo", 12)
    out = doc.tobytes()
    doc.close()
    return out
