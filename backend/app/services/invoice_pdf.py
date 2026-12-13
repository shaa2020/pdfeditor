"""Small serverless-friendly invoice PDF renderer using the existing PyMuPDF dependency."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pymupdf
from app.services.money import currency_decimal_places


def _money(value: Any, currency: str) -> str:
    amount = Decimal(str(value or 0))
    places = currency_decimal_places(currency)
    return f"{amount:,.{places}f} {currency}"


def _page(doc: pymupdf.Document, page_number: int, title: str) -> pymupdf.Page:
    page = doc.new_page(width=595, height=842)
    page.insert_text((44, 38), title, fontsize=9, color=(0.35, 0.39, 0.45))
    page.insert_text((530, 38), str(page_number), fontsize=9, color=(0.35, 0.39, 0.45), align=2)
    page.draw_line((44, 50), (551, 50), color=(0.83, 0.86, 0.9), width=0.7)
    return page


def render_invoice_pdf(payload: dict[str, Any]) -> bytes:
    """Render an issued-invoice snapshot, or current draft data for preview/download."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    seller = payload.get("seller_snapshot") or payload.get("seller") or {}
    customer = payload.get("customer_snapshot") or payload.get("customer") or {}
    currency = payload.get("currency", "")
    number = payload.get("invoice_number") or "DRAFT"

    page.insert_text((44, 55), seller.get("name") or "Business name", fontsize=22, color=(0.1, 0.16, 0.24))
    page.insert_text((551, 55), "INVOICE", fontsize=21, color=(0.1, 0.35, 0.55), align=2)
    page.insert_text((551, 79), f"{number}", fontsize=10, color=(0.25, 0.3, 0.38), align=2)

    seller_lines = [seller.get("legal_name"), seller.get("address"), seller.get("postal_city"), seller.get("country"),
                    seller.get("email"), seller.get("phone"),
                    f"VAT: {seller['vat_number']}" if seller.get("vat_number") else None,
                    f"Registration: {seller['kvk_number']}" if seller.get("kvk_number") else None,
                    f"IBAN: {seller['iban']}" if seller.get("iban") else None,
                    seller.get("website")]
    page.insert_textbox(pymupdf.Rect(44, 82, 280, 214), "\n".join(str(x) for x in seller_lines if x),
                        fontsize=9, lineheight=1.35, color=(0.25, 0.3, 0.38))
    page.insert_text((330, 100), "BILL TO", fontsize=8, color=(0.4, 0.44, 0.5))
    customer_lines = [customer.get("legal_name") or customer.get("name"), customer.get("address"),
                      " ".join(str(x) for x in (customer.get("postal_code"), customer.get("city")) if x),
                      customer.get("country"), customer.get("email")]
    page.insert_textbox(pymupdf.Rect(330, 108, 551, 190), "\n".join(str(x) for x in customer_lines if x),
                        fontsize=9, lineheight=1.35, color=(0.15, 0.19, 0.25))

    date_line = f"Invoice date: {payload.get('invoice_date', '')}     Due date: {payload.get('due_date', '')}"
    page.insert_text((44, 226), date_line, fontsize=9, color=(0.25, 0.3, 0.38))
    top = 250
    page.draw_rect(pymupdf.Rect(44, top, 551, top + 25), color=(0.91, 0.94, 0.97), fill=(0.91, 0.94, 0.97))
    page.insert_text((52, top + 16), "Description", fontsize=8, color=(0.15, 0.2, 0.28))
    page.insert_text((372, top + 16), "Qty", fontsize=8, color=(0.15, 0.2, 0.28), align=2)
    page.insert_text((432, top + 16), "Unit price", fontsize=8, color=(0.15, 0.2, 0.28), align=2)
    page.insert_text((486, top + 16), "Tax", fontsize=8, color=(0.15, 0.2, 0.28), align=2)
    page.insert_text((543, top + 16), "Amount", fontsize=8, color=(0.15, 0.2, 0.28), align=2)
    y = top + 43
    page_number = 1
    for line in payload.get("lines", []):
        if y > 720:
            page_number += 1
            page = _page(doc, page_number, f"Invoice {number}")
            y = 82
        desc = str(line.get("description", ""))[:220]
        page.insert_textbox(pymupdf.Rect(52, y - 10, 328, y + 22), desc, fontsize=9, color=(0.12, 0.16, 0.22))
        page.insert_text((372, y + 2), str(line.get("quantity", "")), fontsize=8, align=2)
        page.insert_text((432, y + 2), _money(line.get("unit_price"), currency), fontsize=8, align=2)
        page.insert_text((486, y + 2), f"{line.get('tax_rate', 0)}%", fontsize=8, align=2)
        page.insert_text((543, y + 2), _money(line.get("line_total"), currency), fontsize=8, align=2)
        y += 38
        page.draw_line((44, y - 12), (551, y - 12), color=(0.9, 0.91, 0.93), width=0.4)

    if y > 700:
        page_number += 1
        page = _page(doc, page_number, f"Invoice {number}")
        y = 82
    y += 22
    for label, amount, bold in (
        ("Subtotal", payload.get("subtotal"), False),
        ("Tax", payload.get("tax_total"), False),
        ("Total", payload.get("total"), True),
        ("Paid", payload.get("paid_total", 0), False),
        ("Balance due", Decimal(str(payload.get("total", 0))) - Decimal(str(payload.get("paid_total", 0))), True),
    ):
        page.insert_text((410, y), label, fontsize=10 if bold else 9,
                         color=(0.1, 0.16, 0.24) if bold else (0.32, 0.36, 0.42))
        page.insert_text((543, y), _money(amount, currency), fontsize=10 if bold else 9,
                         color=(0.1, 0.16, 0.24) if bold else (0.32, 0.36, 0.42), align=2)
        y += 20
    if payload.get("notes"):
        y += 22
        page.insert_text((44, y), "Notes", fontsize=9, color=(0.15, 0.2, 0.28))
        page.insert_textbox(pymupdf.Rect(44, y + 8, 551, min(y + 75, 800)), str(payload["notes"])[:1200],
                            fontsize=8, color=(0.32, 0.36, 0.42))
        y += 80
    if payload.get("terms") and y < 790:
        page.insert_text((44, y + 10), "Payment terms", fontsize=9, color=(0.15, 0.2, 0.28))
        page.insert_textbox(pymupdf.Rect(44, y + 18, 551, min(y + 90, 810)), str(payload["terms"])[:1200],
                            fontsize=8, color=(0.32, 0.36, 0.42))
    out = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out
