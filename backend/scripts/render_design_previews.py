"""Render a preview image of every invoice design for the design picker.

Run from backend/ after changing a design:  .venv/bin/python scripts/render_design_previews.py
Writes frontend/public/invoice-designs/<key>.webp from made-up sample data.
"""

import sys
from decimal import Decimal
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

from app.services.invoice_pdf import render_invoice_pdf  # noqa: E402
from app.services.invoice_themes import THEMES  # noqa: E402
from app.services.payment_qr import epc_payload  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "invoice-designs"
WIDTH = 480  # pixels; shown at about half that size, so it stays sharp on high-density screens

SELLER = {"name": "Studio Voorbeeld", "legal_name": "Studio Voorbeeld B.V.", "address": "Herengracht 10",
          "postal_code": "1015 BA", "city": "Amsterdam", "country": "Nederland", "email": "hallo@voorbeeld.example",
          "kvk_number": "12345678", "vat_number": "NL123456789B01", "iban": "NL91ABNA0417164300", "bic": "ABNANL2A"}
SAMPLE = {
    "seller": SELLER, "language": "nl", "status": "issued", "currency": "EUR", "document_kind": "invoice",
    "title": {"nl": "Factuur"}, "invoice_number": "2026-0042", "invoice_date": "2026-12-01",
    "due_date": "2026-12-15", "reference": "Project Lente",
    "customer": {"name": "Voorbeeld Klant B.V.", "address": "Stationsplein 1", "postal_code": "3511 ED",
                 "city": "Utrecht", "country": "Nederland"},
    "lines": [
        {"description": "Ontwerp huisstijl", "quantity": "1", "unit": "unit", "unit_price": "1250",
         "vat_code": "21", "tax_rate": "21", "line_subtotal": "1250.00"},
        {"description": "Fotografie, halve dag", "quantity": "4", "unit": "uur", "unit_price": "85",
         "vat_code": "21", "tax_rate": "21", "line_subtotal": "340.00"},
        {"description": "Drukwerk visitekaartjes", "quantity": "500", "unit": "unit", "unit_price": "0.12",
         "vat_code": "21", "tax_rate": "21", "line_subtotal": "60.00"},
    ],
    "subtotal": "1650.00", "tax_total": "346.50", "total": "1996.50", "balance_due": "1996.50",
    "vat_breakdown": [{"code": "21", "rate": "21", "base": "1650.00", "vat": "346.50"}],
    "wording": {"nl": []}, "notes": "Bedankt voor de prettige samenwerking.",
    "payment_qr": {"payload": epc_payload(name=SELLER["legal_name"], iban=SELLER["iban"], bic=SELLER["bic"],
                                          amount=Decimal("1996.50"), reference="2026-0042"), "pending": False},
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for key in THEMES:
        with pymupdf.open(stream=render_invoice_pdf(dict(SAMPLE, template=key)), filetype="pdf") as doc:
            png = doc[0].get_pixmap(matrix=pymupdf.Matrix(WIDTH / doc[0].rect.width, WIDTH / doc[0].rect.width)).tobytes("png")
        Image.open(BytesIO(png)).convert("RGB").save(OUT / f"{key}.webp", quality=80, method=6)
        print(OUT / f"{key}.webp")


if __name__ == "__main__":
    main()
