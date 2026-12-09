"""Heuristic invoice field detection.

Works on the "visual lines" produced by :mod:`pdf_engine` (native text or OCR),
so every detected value carries its exact page position and can be turned into
a change specification for the editor. Labels in English and Dutch are
supported. Every field carries a confidence score; low-confidence fields are
presented to the user for review rather than trusted blindly.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from app.services.pdf_engine import Line, Match, _match_from_span

DATE_VALUE = (
    r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,10}\.?\s+\d{4}"
    r"|[A-Za-z]{3,10}\.?\s+\d{1,2},?\s+\d{4})"
)
AMOUNT_VALUE = r"([-−]?\s*(?:€|EUR|\$|£)?\s*[-−]?\d{1,3}(?:[.,\s]\d{3})*(?:[.,]\d{2})(?:\s*(?:€|EUR))?)"
IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}\s?(?:[A-Z0-9]{4}\s?){2,7}[A-Z0-9]{1,4})\b")
VAT_RE = re.compile(r"\b((?:NL)\s?\d{9}\s?B\s?\d{2}|(?:BE)\s?0?\d{9,10}|(?:DE)\s?\d{9}|(?:GB)\s?\d{9,12}"
                    r"|ATU\s?\d{8}|FR\s?[A-HJ-NP-Z0-9]{2}\s?\d{9}|LU\s?\d{8}|IT\s?\d{11}|ES\s?[A-Z0-9]\d{7}[A-Z0-9]"
                    r"|DK\s?\d{8})\b")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
POSTAL_RE = re.compile(r"\b(\d{4}\s?[A-Z]{2})\s+([A-Z][A-Za-z'\- ]{1,40})\b")
PHONE_RE = re.compile(r"(\+?\d[\d\s\-()]{8,16}\d)")

# field_type -> (label regex, value regex, display label)
LABELLED_FIELDS: dict[str, tuple[str, str, str]] = {
    "invoice_number": (
        r"(invoice\s*(?:number|no\.?|nr\.?|#)|factuur\s*(?:nummer|nr\.?|no\.?)|factuurnummer|factuurnr\.?)",
        r"((?=[A-Z0-9\-/._]*\d)[A-Z0-9][A-Z0-9\-/._]{1,30})",
        "Invoice number",
    ),
    "invoice_date": (
        r"(invoice\s*date|factuur\s*datum|factuurdatum|date|datum)",
        DATE_VALUE,
        "Invoice date",
    ),
    "due_date": (
        r"(due\s*date|payment\s*due|vervaldatum|verval\s*datum|te\s*betalen\s*voor)",
        DATE_VALUE,
        "Due date",
    ),
    "reference": (
        r"(reference|ref\.?|your\s*reference|referentie|kenmerk|po\s*number|order\s*number)",
        r"((?=[A-Za-z0-9\-/._]*\d)[A-Za-z0-9][A-Za-z0-9\-/._]{1,30})",
        "Reference",
    ),
    "subtotal": (r"(sub\s*total|subtotaal|totaal\s*excl\.?(?:\s*btw)?|total\s*excl\.?(?:\s*vat)?)", AMOUNT_VALUE,
                 "Subtotal"),
    "vat_amount": (
        r"((?:vat|btw|tax)\s*(?:\(?\s*\d{1,2}(?:[.,]\d+)?\s*%\s*\)?)?(?:\s*amount)?)",
        AMOUNT_VALUE,
        "VAT amount",
    ),
    "total": (
        r"((?:grand\s*)?total(?:\s*(?:amount|due|incl\.?(?:\s*vat)?))?|totaal(?:\s*(?:bedrag|incl\.?(?:\s*btw)?))?|"
        r"amount\s*due|te\s*betalen)",
        AMOUNT_VALUE,
        "Total",
    ),
    "kvk_number": (r"(kvk(?:[\s-]*(?:nummer|nr\.?|number))?|chamber\s*of\s*commerce|coc)", r"(\d{8})",
                   "KVK number"),
    "payment_terms": (r"(payment\s*terms?|betalings\s*termijn|betalingstermijn|betalingsvoorwaarden)",
                      r"(.{2,60})", "Payment terms"),
    "bic": (r"(bic|swift)", r"([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)", "BIC / SWIFT"),
}

CUSTOMER_LABEL = re.compile(r"^(bill\s*to|invoice\s*to|billed\s*to|customer|klant|factuur\s*aan|aan)\s*:?\s*$",
                            re.IGNORECASE)

TABLE_HEADERS = {
    "description": re.compile(r"^(description|omschrijving|item|items|product|producten|artikel|artikelen|service|"
                              r"dienst|diensten|goods|article|specificatie|specification|naam|name)$", re.I),
    "quantity": re.compile(r"^(qty|quantity|aantal|hoeveelheid|units?|stuks|pcs|pieces|amount\s*of|"
                           r"weight|gewicht|netto\s*gewicht|net\s*weight|kg|kgs|kilo|kilos|kilogram|kilograms|"
                           r"gram|grams|gr|g|ton|tonnes?|liter|liters|litre|litres|l|ltr|m|m2|m3|meter|meters|"
                           r"hours?|hrs|uren|uur|days?|dagen|dag|volume|qty\s*kg|aantal\s*kg|kg\s*netto|"
                           r"(weight|gewicht|quantity|hoeveelheid|aantal)\s*(in\s*)?(kg|g|gram|ton|l|liter|m|uren|"
                           r"hours|stuks)|(netto|net|bruto|gross)\s*(kg|kilo|gewicht|weight|g|ton|l|liter))$", re.I),
    "unit_price": re.compile(r"^(unit\s*price|price|prijs|stukprijs|tarief|rate|prijs\s*per\s*stuk|eenheidsprijs|"
                             r"kiloprijs|kilo\s*prijs|kg\s*prijs|kg\s*price|literprijs|uurtarief|uurprijs|"
                             r"hourly\s*rate|day\s*rate|dagtarief|per\s*(kg|kilo|stuk|unit|uur|hour|l|liter|ton|m|"
                             r"m2|m3|g|gram)|(unit\s*)?(price|prijs|tarief|rate)\s*(/|per|p\.?)\s*(kg|kilo|stuk|"
                             r"st|unit|uur|hour|hr|l|ltr|liter|litre|ton|m|m2|m3|g|gram|pc|piece|item)|"
                             r"(€|eur|euro)\s*(/|per|p\.?)\s*(kg|kilo|stuk|st|unit|uur|hour|l|liter|ton|m|m2|m3|g)|"
                             r"(kg|kilo|stuk|uur|hour|liter|ton)\s*(price|prijs|tarief|rate))$", re.I),
    "amount": re.compile(r"^(amount|total|bedrag|totaal|line\s*total|line\s*amount|subtotal|subtotaal|"
                         r"regeltotaal|totaalbedrag|totaal\s*excl\.?(\s*btw)?|amount\s*excl\.?(\s*vat)?|"
                         r"net\s*amount|netto(\s*bedrag)?|value|waarde|bedrag\s*excl\.?(\s*btw)?|(regel)?bedrag\s*netto)$", re.I),
    "vat_rate": re.compile(r"^(vat|btw|vat\s*%|btw\s*%|tax|vat\s*rate|btw\s*tarief|tarief\s*btw)$", re.I),
}
# a header such as "Price (€)", "Weight (kg):" or "Bedrag EUR" counts as its plain name
_HEADER_NOISE = re.compile(r"\((?:€|eur|euro|excl\.?|incl\.?|ex\.?\s*vat|excl\.?\s*btw)\)|[€:*]|\b(?:eur|euro)\b",
                           re.I)
_HEADER_UNIT = re.compile(r"^(.*?)\s*\(\s*(kg|kgs|g|gram|ton|l|ltr|liter|litre|m|m2|m3|uren|hours|hrs|stuks|pcs)"
                          r"\s*\)$", re.I)


def normalise_header(text: str) -> str:
    t = " ".join(_HEADER_NOISE.sub(" ", text).split()).strip(" .")
    m = _HEADER_UNIT.match(t)
    if m:  # "Weight (kg)" -> "weight kg", "Price (/kg)" handled by the regex itself
        t = f"{m.group(1)} {m.group(2)}".strip()
    return t.lower()


def header_role(text: str, custom: dict[str, str] | None = None) -> str | None:
    """Which line-item column a table header names (custom names set for the company win)."""
    norm = normalise_header(text)
    if not norm:
        return None
    if custom:
        for name, role in custom.items():
            if normalise_header(name) == norm:
                return role if role in TABLE_HEADERS else None
    for key, rx in TABLE_HEADERS.items():
        if rx.match(norm) or rx.match(text.strip()):
            return key
    return None


def unit_of(header: str) -> str | None:
    """'Price per kg' / 'Weight (kg)' / '€/uur' -> 'kg' / 'uur'."""
    m = re.search(r"(?:/|\bper\b|\bp\.?\s|\(|\b(?:netto|net|bruto|gross)\s)\s*(kg|kilo|stuk|st|unit|uur|hour|hr|l|ltr|liter|litre|ton|m2|m3|m|g|"
                  r"gram|pc|piece)\b", header, re.I) or re.match(
        r"^\s*(kg|kgs|kilo|gram|g|ton|liter|litre|l|uren|hours|hrs|m2|m3|m)\b", header.strip(), re.I) or re.search(
        r"\b(kilo|kg|liter|uur)(?:prijs|tarief)\b", header, re.I)
    if not m:
        if re.search(r"\b(gewicht|weight)\b", header, re.I):
            return "kg"
        if re.search(r"\b(stuks|pcs|pieces|stukprijs)\b", header, re.I):
            return "stuk"
        return None
    u = m.group(1).lower()
    return {"kilo": "kg", "kgs": "kg", "kilogram": "kg", "hour": "uur", "hr": "uur", "hrs": "uur", "hours": "uur",
            "uren": "uur", "ltr": "l", "liter": "l", "litre": "l", "gram": "g", "piece": "stuk", "pc": "stuk",
            "st": "stuk", "unit": "stuk"}.get(u, u)


FIELD_LABELS = {
    **{k: v[2] for k, v in LABELLED_FIELDS.items()},
    "iban": "IBAN",
    "vat_number": "VAT number",
    "email": "Email",
    "phone": "Phone",
    "postal_code": "Postal code",
    "city": "City",
    "address": "Address",
    "customer_name": "Customer name",
    "company_name": "Company name",
    "vat_percentage": "VAT percentage",
    "line_item_description": "Product description",
    "line_item_quantity": "Quantity",
    "line_item_unit_price": "Unit price",
    "line_item_amount": "Line amount",
}


@dataclass
class DetectedField:
    field_type: str
    label: str
    value: str
    page: int
    rect: list[float]
    confidence: float
    source: str
    match: dict[str, Any]
    group: str | None = None  # e.g. "line_1" for table rows

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _field(ftype: str, line: Line, start: int, end: int, conf: float, page_width: float,
           page_lines: list[Line], group: str | None = None) -> DetectedField:
    # trim whitespace from the span
    text = line.text
    while start < end and text[start].isspace():
        start += 1
    while end > start and (text[end - 1].isspace() or (ftype in ("address", "city") and text[end - 1] in ",;")):
        end -= 1
    m: Match = _match_from_span(line, start, end, page_width, page_lines)
    if line.source == "ocr" and line.confidence is not None:
        conf = min(conf, line.confidence / 100.0)
    return DetectedField(
        field_type=ftype,
        label=FIELD_LABELS.get(ftype, ftype),
        value=m.text.strip(),
        page=line.page,
        rect=m.rect,
        confidence=round(conf, 2),
        source=line.source,
        match=m.to_dict(),
        group=group,
    )


def _same_band(a: Line, b: Line) -> bool:
    ab, bb = a.bbox, b.bbox
    overlap = min(ab[3], bb[3]) - max(ab[1], bb[1])
    return overlap > 0.5 * min(ab[3] - ab[1], bb[3] - bb[1])


def _right_neighbour(line: Line, page_lines: list[Line]) -> Line | None:
    cands = [o for o in page_lines if o is not line and _same_band(line, o) and o.bbox[0] >= line.bbox[2] - 1]
    return min(cands, key=lambda o: o.bbox[0], default=None)


def _below_neighbour(line: Line, page_lines: list[Line], max_gap: float = 20) -> Line | None:
    lb = line.bbox
    cands = [
        o for o in page_lines
        if o is not line and o.bbox[1] >= lb[3] - 1 and o.bbox[1] - lb[3] < max_gap
        and min(o.bbox[2], lb[2]) - max(o.bbox[0], lb[0]) > 0
    ]
    return min(cands, key=lambda o: o.bbox[1], default=None)


def detect_fields(lines: list[Line], page_widths: dict[int, float], company_names: list[str] | None = None,
                  custom_headers: dict[str, str] | None = None) -> list[DetectedField]:
    """custom_headers: column names set for the company, e.g. {"Netto kg": "quantity"}."""
    fields: list[DetectedField] = []
    by_page: dict[int, list[Line]] = {}
    for ln in lines:
        by_page.setdefault(ln.page, []).append(ln)
    taken: set[tuple[int, int]] = set()  # (id(line), start) to avoid duplicate spans

    def add(f: DetectedField, key: tuple[int, int]) -> None:
        if key in taken:
            return
        taken.add(key)
        fields.append(f)

    for page_no, page_lines in by_page.items():
        width = page_widths.get(page_no, 595)
        for line in page_lines:
            text = line.text
            for ftype, (label_re, value_re, _) in LABELLED_FIELDS.items():
                lm = re.search(rf"(?<![\w]){label_re}\s*[:#.]?\s*", text, re.IGNORECASE)
                if not lm:
                    continue
                # "date" alone is too generic when it is part of e.g. "Due date"
                if ftype == "invoice_date" and re.search(r"(due|verval)\s*$", text[: lm.start()], re.I):
                    continue
                if ftype == "total" and re.search(r"sub\s*$", text[: lm.start()], re.I):
                    continue
                if ftype == "invoice_date" and re.match(r"(due|verval)", text[lm.start():], re.I):
                    continue
                rest = text[lm.end():]
                vm = re.match(rf"\s*{value_re}", rest, re.IGNORECASE if ftype not in ("bic",) else 0)
                if vm and vm.group(1).strip():
                    s = lm.end() + vm.start(1)
                    e = lm.end() + vm.end(1)
                    if ftype == "payment_terms":
                        e = len(text.rstrip())
                    add(_field(ftype, line, s, e, 0.9, width, page_lines), (id(line), s))
                    if ftype == "vat_amount":
                        pm = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*%", text[lm.start():lm.end()])
                        if pm:
                            ps = lm.start() + pm.start(1)
                            pe = lm.start() + pm.end(0)
                            add(_field("vat_percentage", line, ps, pe, 0.85, width, page_lines), (id(line), ps))
                    continue
                if rest.strip():
                    continue
                # value on the right (same band) or directly below the label
                for neighbour, conf in ((_right_neighbour(line, page_lines), 0.85),
                                        (_below_neighbour(line, page_lines), 0.6)):
                    if neighbour is None or neighbour.text.strip().endswith(":"):
                        continue
                    nm = re.match(rf"\s*{value_re}", neighbour.text, re.IGNORECASE if ftype != "bic" else 0)
                    if nm and nm.group(1).strip():
                        e = len(neighbour.text.rstrip()) if ftype == "payment_terms" else nm.end(1)
                        add(_field(ftype, neighbour, nm.start(1), e, conf, width, page_lines),
                            (id(neighbour), nm.start(1)))
                        if ftype == "vat_amount":
                            pm = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*%", text)
                            if pm:
                                add(_field("vat_percentage", line, pm.start(1), pm.end(0), 0.85, width,
                                           page_lines), (id(line), pm.start(1)))
                        break

            # pattern based fields
            for m in IBAN_RE.finditer(text):
                if _iban_valid(m.group(1)):
                    add(_field("iban", line, m.start(1), m.end(1), 0.95, width, page_lines), (id(line), m.start(1)))
            for m in VAT_RE.finditer(text):
                add(_field("vat_number", line, m.start(1), m.end(1), 0.9, width, page_lines), (id(line), m.start(1)))
            for m in EMAIL_RE.finditer(text):
                add(_field("email", line, m.start(), m.end(), 0.9, width, page_lines), (id(line), m.start()))
            for m in POSTAL_RE.finditer(text):
                add(_field("postal_code", line, m.start(1), m.end(1), 0.7, width, page_lines), (id(line), m.start(1)))
                add(_field("city", line, m.start(2), m.end(2), 0.6, width, page_lines), (id(line), m.start(2)))
                # the address is usually the line directly above the postal code
                above = [o for o in page_lines if o.bbox[3] <= line.bbox[1] + 1 and line.bbox[1] - o.bbox[3] < 8
                         and abs(o.bbox[0] - line.bbox[0]) < 3]
                if above:
                    a = max(above, key=lambda o: o.bbox[3])
                    if re.search(r"\d", a.text) and not CUSTOMER_LABEL.match(a.text.strip()):
                        add(_field("address", a, 0, len(a.text), 0.55, width, page_lines), (id(a), 0))
                if m.start(1) > 0 and re.search(r"\d", text[: m.start(1)]):
                    add(_field("address", line, 0, m.start(1) - 1, 0.55, width, page_lines), (id(line), 0))
            if re.search(r"(tel|phone|telefoon|mob)", text, re.I):
                for m in PHONE_RE.finditer(text):
                    add(_field("phone", line, m.start(1), m.end(1), 0.7, width, page_lines), (id(line), m.start(1)))

            # customer: line below a "Bill to" label
            if CUSTOMER_LABEL.match(text.strip()):
                below = _below_neighbour(line, page_lines)
                if below:
                    add(_field("customer_name", below, 0, len(below.text), 0.75, width, page_lines), (id(below), 0))

            for name in company_names or []:
                if not name:
                    continue
                for m in re.finditer(re.escape(name), text, re.IGNORECASE):
                    add(_field("company_name", line, m.start(), m.end(), 0.95, width, page_lines),
                        (id(line), m.start()))

        fields.extend(_detect_line_items(page_lines, width, taken, custom_headers))

    # keep the most confident value first per type
    fields.sort(key=lambda f: (f.page, f.rect[1], f.rect[0]))
    return fields


def _detect_line_items(page_lines: list[Line], width: float, taken: set,
                       custom_headers: dict[str, str] | None = None) -> list[DetectedField]:
    result: list[DetectedField] = []
    bands: list[list[Line]] = []
    for ln in sorted(page_lines, key=lambda x: x.bbox[1]):
        for band in bands:
            if _same_band(band[0], ln):
                band.append(ln)
                break
        else:
            bands.append([ln])
    header_idx = None
    columns: dict[str, Line] = {}
    for i, band in enumerate(bands):
        cols = {}
        for ln in band:
            key = header_role(ln.text, custom_headers)
            if key and key not in cols:
                cols[key] = ln
        if "description" in cols and len(cols) >= 3 and ("amount" in cols or "unit_price" in cols):
            header_idx = i
            columns = cols
            break
    if header_idx is None:
        return result
    centers = {k: (v.bbox[0] + v.bbox[2]) / 2 for k, v in columns.items()}
    row_no = 0
    for band in bands[header_idx + 1:]:
        joined = " ".join(ln.text for ln in band)
        if re.search(r"(sub\s*total|subtotaal|total|totaal|vat|btw)", joined, re.I) and not any(
            "description" == _nearest(ln, centers) for ln in band
        ):
            break
        if len(band) < 2:
            if row_no:
                break
            continue
        row_no += 1
        for ln in band:
            col = _nearest(ln, centers)
            ftype = {
                "description": "line_item_description",
                "quantity": "line_item_quantity",
                "unit_price": "line_item_unit_price",
                "amount": "line_item_amount",
            }.get(col)
            if ftype and (id(ln), 0) not in taken:
                taken.add((id(ln), 0))
                f = _field(ftype, ln, 0, len(ln.text), 0.7, width, page_lines, group=f"line_{row_no}")
                if col in ("quantity", "unit_price"):
                    unit = unit_of(columns[col].text) or unit_of(" ".join(
                        columns[k].text for k in ("quantity", "unit_price") if k in columns)) or _value_unit(ln.text)
                    if unit:
                        f.match["unit"] = unit
                    f.match["header"] = columns[col].text.strip()
                result.append(f)
        if row_no > 200:
            break
    return result


def _value_unit(text: str) -> str | None:
    m = re.search(r"\d\s*(kg|kgs|g|gr|gram|ton|l|ltr|liter|m2|m3|m|uur|uren|hrs?|st|stuks|pcs)\b", text, re.I)
    return unit_of(f"per {m.group(1)}") or m.group(1).lower() if m else None


def _nearest(ln: Line, centers: dict[str, float]) -> str:
    c = (ln.bbox[0] + ln.bbox[2]) / 2
    # right-aligned numeric columns: compare right edges as well
    return min(centers, key=lambda k: min(abs(centers[k] - c), abs(centers[k] - ln.bbox[2]) + 5))


def _iban_valid(value: str) -> bool:
    iban = re.sub(r"\s", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban):
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def summarise_fields(fields: list[DetectedField]) -> dict[str, str]:
    """Best value per field type (highest confidence, first occurrence)."""
    best: dict[str, DetectedField] = {}
    for f in fields:
        if f.group:
            continue
        if f.field_type not in best or f.confidence > best[f.field_type].confidence:
            best[f.field_type] = f
    return {k: v.value for k, v in best.items()}
