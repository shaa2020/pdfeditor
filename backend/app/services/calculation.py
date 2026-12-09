"""The calculation record: which figures an edit changed and how each one followed from it.

For an editing item this works out, from the detected fields of the base version
and the item's change list:

* the value every field will have after the edits (``effective_values``), whether
  the edit targeted the field directly or replaced text that contains it;
* a table of the financial figures that change, in calculation order: first the
  figures the user typed, then the ones calculated from them, each with its old
  and new value, the difference and the formula with the actual numbers.

The table is shown before saving, stored on the saved version, added to the
audit log and offered as CSV.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.services.totals import format_like, money_hint, propose_totals
from app.services.validation import decimal_separator, parse_amount, parse_percentage

FINANCIAL = ("line_item_quantity", "line_item_unit_price", "line_item_amount", "quantity_total", "subtotal",
             "vat_percentage", "vat_base", "vat_amount", "total")
ORDER = {t: i for i, t in enumerate(FINANCIAL)}
NAMES = {"line_item_quantity": "quantity", "line_item_unit_price": "unit price", "line_item_amount": "amount",
         "subtotal": "Subtotal", "vat_percentage": "VAT rate", "vat_amount": "VAT", "total": "Total",
         "vat_base": "VAT charged on", "quantity_total": "Total quantity"}
UNIT_WORDS = {"kg": "kg", "g": "gram", "l": "litre", "uur": "hour", "stuk": "piece", "ton": "ton", "m": "metre",
              "m2": "m²", "m3": "m³"}


def record_dict(r: Any) -> dict[str, Any]:
    """A DetectedFieldRecord as the plain dict the functions here work on."""
    return {"id": str(r.id), "field_type": r.field_type, "label": r.label, "value": r.value, "group": r.group,
            "confidence": r.confidence, "rect": r.rect, "page": r.page, "match": r.match}


def mapped_value(value: str, old: str, new: str) -> str | None:
    """Where `value` sits in `old`, return what replaced it in `new` (None if that can't be told)."""
    start = old.find(value)
    if start < 0 or old.find(value, start + 1) >= 0:
        return None
    prefix, suffix = old[:start], old[start + len(value):]
    if new.startswith(prefix) and new.endswith(suffix) and len(prefix) + len(suffix) <= len(new):
        return new[len(prefix):len(new) - len(suffix)].strip()
    # otherwise line the words up and take the words that replaced the value's words
    a, b = old.split(), new.split()
    va = value.split()
    k = next((n for n in range(len(a) - len(va) + 1) if a[n:n + len(va)] == va), None)
    if k is None:
        return None
    out: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        lo, hi = max(i1, k), min(i2, k + len(va))
        if lo >= hi and not (tag == "insert" and k < i1 < k + len(va)):
            continue
        out += b[j1 + (lo - i1):j1 + (hi - i1)] if tag == "equal" else b[j1:j2]
    return " ".join(out)


def overlaps(rect: list[float], other: list[float]) -> bool:
    return rect[0] < other[2] and rect[2] > other[0] and rect[1] < other[3] and rect[3] > other[1]


def effective_values(fields: list[dict[str, Any]], changes: list[dict[str, Any]], *,
                     include_auto: bool = True) -> dict[str, dict[str, Any]]:
    """{field id: {"value", "change"}} for each field an edit changes (rejected edits are ignored).

    fields: dicts with id, value, page, rect. A change targets a field by ``field_id`` or, for an
    edit made on the page, by overlapping it; then the part of the new text that replaced the
    field's value is taken.
    """
    by_id = {str(f["id"]): f for f in fields}
    out: dict[str, dict[str, Any]] = {}
    for c in changes or []:
        if c.get("status") == "rejected" or c.get("kind") not in (None, "text"):
            continue
        if not include_auto and c.get("auto") == "totals":
            continue
        fid = str(c["field_id"]) if c.get("field_id") else None
        if fid in by_id:
            targets = [fid]
        elif c.get("rect"):
            targets = [i for i, f in by_id.items() if f.get("page") == c.get("page") and f.get("rect")
                       and overlaps(f["rect"], c["rect"])]
        else:
            targets = []
        for t in targets:
            f = by_id[t]
            value = c.get("new_text", "") if t == fid else mapped_value(
                f["value"], c.get("original_text", ""), c.get("new_text", ""))
            if value is None:
                continue
            out[t] = {"value": value, "change": c}
    return out


def unmatched_notes(fields: list[dict[str, Any]], changes: list[dict[str, Any]]) -> list[str]:
    """Explain edits of numbers that don't sit on a recognised figure, so nothing can follow from them."""
    by_id = {str(f["id"]): f for f in fields}
    has_lines = any(f.get("group") for f in fields)
    notes = []
    for c in changes or []:
        if c.get("status") == "rejected" or c.get("auto") == "totals" or c.get("kind") not in (None, "text"):
            continue
        if c.get("source") == "calculator":
            continue  # set in the calculator, which works out what follows from it
        new, old = c.get("new_text") or "", c.get("original_text") or ""
        if not any(ch.isdigit() for ch in new + old):
            continue
        fid = str(c["field_id"]) if c.get("field_id") else None
        if fid in by_id:
            continue
        hit = [f for f in by_id.values() if c.get("rect") and f.get("page") == c.get("page") and f.get("rect")
               and overlaps(f["rect"], c["rect"])]
        if any(mapped_value(f["value"], old, new) not in (None, f["value"]) for f in hit):
            continue
        where = f"“{old.strip()}” → “{new.strip()}” on page {int(c.get('page') or 0) + 1}"
        if not has_lines:
            notes.append(f"Your change {where} isn't on a figure DocuFlow recognised, and no line items were "
                         "recognised on this invoice, so nothing was recalculated. Open the calculator to set the "
                         "figures that follow from it.")
        else:
            notes.append(f"Your change {where} isn't on a recognised figure (quantity, price, line amount, "
                         "subtotal, VAT or total), so nothing was recalculated. Open the calculator to set the "
                         "figures that follow from it.")
    return notes


def manual_values(fields: list[dict[str, Any]], changes: list[dict[str, Any]]) -> dict[str, str]:
    """Values the user typed (direct or on the page), without automatic recalculations."""
    return {fid: v["value"] for fid, v in effective_values(fields, changes, include_auto=False).items()
            if v["change"].get("auto") != "totals"}


def suggest(fields: list[dict[str, Any]], changes: list[dict[str, Any]], notes: list[str] | None = None):
    """Totals proposals based on everything the user changed, page edits included."""
    return propose_totals(fields, changes, manual=manual_values(fields, changes), notes=notes)


def line_label(field: dict[str, Any], groups: dict[str, dict[str, dict[str, Any]]]) -> str:
    """'Line 2 price per kg (Uien geel)', 'Subtotal', 'VAT rate'."""
    ftype = field["field_type"]
    group = field.get("group")
    if not group:
        return NAMES.get(ftype, field.get("label") or ftype)
    number = group.split("_")[-1]
    unit = (field.get("match") or {}).get("unit")
    name = NAMES[ftype]
    if unit and ftype == "line_item_unit_price":
        name = f"price per {UNIT_WORDS.get(unit, unit)}"
    elif unit and ftype == "line_item_quantity":
        name = "weight" if unit in ("kg", "g", "ton") else ("hours" if unit == "uur" else "quantity")
    desc = (groups.get(group, {}).get("line_item_description") or {}).get("value")
    label = f"Line {number} {name}"
    return f"{label} ({desc})" if desc else label


def difference(old: str, new: str, hint: str | None = None) -> str | None:
    a, b = parse_amount(old, hint), parse_amount(new, hint)
    if a is None or b is None:
        return None
    d = b - a
    if d == 0:
        return "0"
    text = format_like(new, abs(d), hint)
    return ("+" if d > 0 else "−") + text


def build_record(fields: list[dict[str, Any]], changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calculation table for an item: one row per financial figure that changes.

    fields: dicts with id, field_type, label, value, group, page, rect, match.
    """
    by_id = {str(f["id"]): f for f in fields}
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    for f in fields:
        if f.get("group"):
            groups.setdefault(f["group"], {})[f["field_type"]] = f
    hint = money_hint(fields)
    rows = []
    for fid, eff in effective_values(fields, changes).items():
        f = by_id[fid]
        if f["field_type"] not in FINANCIAL or eff["value"] == f["value"]:
            continue
        c = eff["change"]
        if c.get("source") == "calculator":
            continue  # recorded below from the calculator's own cell values
        auto = c.get("auto") == "totals"
        if f["field_type"] == "vat_percentage":
            a, b = parse_percentage(f["value"]), parse_percentage(eff["value"])
            diff = None if a is None or b is None else (("+" if b >= a else "−") + f"{abs(b - a).normalize()}%")
        else:
            diff = difference(f["value"], eff["value"], hint)
        rows.append({
            "field_id": fid,
            "field_type": f["field_type"],
            "label": line_label(f, groups),
            "line": int(f["group"].split("_")[-1]) if f.get("group") and f["group"].split("_")[-1].isdigit()
            else None,
            "old": f["value"],
            "new": eff["value"],
            "difference": diff,
            "by": "calculated" if auto else "you",
            "why": (c.get("calc_reason") or c.get("calc_formula") or "Calculated") if auto else "Edited by you",
            "formula": c.get("calc_formula") if auto else None,
            "status": c.get("status", "pending"),
            "change_id": c.get("id"),
        })
    for c in changes or []:
        if c.get("source") != "calculator" or c.get("calc_type") not in ORDER:
            continue
        computed = c.get("auto") == "calculator"
        old, new = c.get("calc_old", ""), c.get("calc_new", "")
        cell = c.get("calc_cell") or ["", ""]
        rows.append({
            "field_id": c.get("field_id") or c.get("id"),
            "field_type": c["calc_type"],
            "label": c.get("calc_label") or c.get("field_label") or "",
            "line": int(cell[0].split("_")[-1]) if cell[0].split("_")[-1].isdigit() else None,
            "old": old, "new": new,
            "difference": difference(old, new, hint) if c["calc_type"] != "vat_percentage" else None,
            "by": "calculated" if computed else "you",
            "why": (c.get("calc_reason") or "Calculated") if computed else "Edited by you",
            "formula": c.get("calc_reason") if computed else None,
            "status": c.get("status", "pending"),
            "change_id": c.get("id"),
        })
    for c in changes or []:
        if c.get("kind") != "add_line" or c.get("status") == "rejected":
            continue
        v = c.get("line_values") or {}
        how = f"{v.get('quantity')} × {v.get('unit_price')}" if v.get("quantity") and v.get("unit_price") else ""
        rows.append({
            "field_id": c.get("id"), "field_type": "line_item_amount",
            "label": f"New line: {v.get('description', '')}".strip(), "line": 10_000,
            "old": "", "new": v.get("amount", ""), "difference": f"+{v.get('amount', '')}", "by": "you",
            "why": f"Line added by you{f' ({how})' if how else ''}", "formula": None,
            "status": c.get("status", "pending"), "change_id": c.get("id"),
        })
    rows.sort(key=lambda r: (r["by"] != "you", ORDER[r["field_type"]] if r["by"] != "you" else 0,
                             r["line"] is None, r["line"] or 0, ORDER[r["field_type"]]))
    return rows


def outdated(fields: list[dict[str, Any]], changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Figures that should follow from the edits but have not been updated yet."""
    queued = {(str(c.get("field_id")), c.get("new_text")) for c in changes or []
              if c.get("auto") == "totals" and c.get("status") != "rejected"}
    return [p.to_dict() for p in suggest(fields, changes) if (p.field_id, p.new) not in queued]


def to_csv(rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Figure", "Old value", "New value", "Difference", "How", "Changed by", "Status"])
    for r in rows:
        w.writerow([r["label"], r["old"], r["new"], r.get("difference") or "", r["why"],
                    "You" if r["by"] == "you" else "Calculated", r.get("status") or ""])
    return "﻿" + buf.getvalue()  # BOM so Excel reads € and accents correctly


_NUMBER_FIELDS = {"line_item_quantity", "line_item_unit_price", "line_item_amount", "subtotal", "vat_amount",
                  "total", "vat_base", "quantity_total"}
_BARE = re.compile(r"^\s*[-−]?\d[\d.,\s ]*\s*$")


def in_original_format(field_type: str, original: str, typed: str) -> str:
    """'25' typed over '€23,50 /kg' becomes '€25,00 /kg': a bare number keeps the figure's own format."""
    if field_type not in _NUMBER_FIELDS or not _BARE.match(typed) or _BARE.match(original):
        return typed
    digits = re.sub(r"[^\d.,]", "", original)
    value = parse_amount(typed, decimal_separator(digits) or ("," if "," in digits else "."))
    return typed if value is None else format_like(original, value)


# ------------------------------------------------------------------ new invoice lines

LINE_COLS = (("description", "line_item_description"), ("quantity", "line_item_quantity"),
             ("unit_price", "line_item_unit_price"), ("amount", "line_item_amount"))


def line_table(fields: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The invoice's line items, for adding a line: its rows and the last row (the model for a new one)."""
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    for f in fields:
        if f.get("group") and f["field_type"] in dict((t, c) for c, t in LINE_COLS):
            groups.setdefault(f["group"], {})[f["field_type"]] = f
    rows = [g for g in groups.values() if "line_item_amount" in g or "line_item_unit_price" in g]
    if not rows:
        return None
    top = lambda g: min(f["rect"][1] for f in g.values())  # noqa: E731
    rows.sort(key=lambda g: (next(iter(g.values()))["page"], top(g)))
    return {"rows": rows, "last": rows[-1], "page": next(iter(rows[-1].values()))["page"]}


def line_model(item_lines: list[Any], widths: dict[int, float], fields: list[dict[str, Any]],
               anchor: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The row a new line copies (see line_layout.find_row), with the line spacing of its table."""
    from app.services import line_layout

    table = None if anchor else line_table(fields)
    model = line_layout.find_row(item_lines, widths, fields, field_row=table["last"] if table else None,
                                 anchor=anchor)
    if model is None:
        return None
    height = model["bottom"] - model["top"]
    pitch = 0.0
    if table and len(table["rows"]) > 1 and not anchor:
        tops = [min(f["rect"][1] for f in g.values()) for g in table["rows"][-2:]]
        pitch = tops[1] - tops[0]
    elif model["prev_top"] is not None:
        pitch = model["top"] - model["prev_top"]
    elif model.get("next_row_top") is not None:
        pitch = model["next_row_top"] - model["top"]
    if not height * 1.05 <= pitch <= height * 3:
        pitch = height * 1.45
    model["pitch"] = round(pitch, 2)
    model["rows"] = len(table["rows"]) if table else model.get("rows")
    return model


def add_line_change(fields: list[dict[str, Any]], changes: list[dict[str, Any]], model: dict[str, Any] | None,
                    values: dict[str, str]) -> dict[str, Any]:
    """A change that adds a line under the model row, written like it (font, size, columns).

    Numbers typed bare take the format of their column ("25" -> "€25,00 /kg"); with quantity and price
    and no amount, the amount is quantity x price.
    """
    from app.services import pdf_engine

    if model is None:
        raise ValueError("No table lines were found on this document. Use Select area to drag over the line "
                         "you want to copy, then choose “Add a line under this one”.")
    hint = money_hint(fields)
    cells = model["cells"]
    vals = {c["key"]: str(values.get(c["key"], "") or "").strip() for c in cells}
    by_role = {c["role"]: c for c in cells if c["role"]}
    for c in cells:
        typed, example = vals[c["key"]], c["example"]
        if not typed or c["role"] == "description":
            continue
        if _BARE.match(typed) and (_BARE.match(example) or parse_amount(example, hint) is not None):
            v = parse_amount(typed, hint)
            if v is not None and re.search(r"\d", example):
                vals[c["key"]] = format_like(example, v, hint)
    q = parse_amount(vals.get("quantity", ""), hint) if "quantity" in by_role else None
    p = parse_amount(vals.get("unit_price", ""), hint) if "unit_price" in by_role else None
    if "amount" in by_role and not vals["amount"] and q is not None and p is not None:
        vals["amount"] = format_like(by_role["amount"]["example"], (q * p).quantize(Decimal("0.01"),
                                                                                   rounding=ROUND_HALF_UP), hint)
    if "amount" in by_role and vals["amount"] and parse_amount(vals["amount"], hint) is None:
        raise ValueError("The amount is not a number.")
    if not any(vals.values()):
        raise ValueError("Fill in the new line.")
    written = [c for c in cells if vals[c["key"]]]
    pitch, height = model["pitch"], model["bottom"] - model["top"]
    cut = model["bottom"] + max(0.5, (pitch - height) / 2)
    if model.get("next_top") is not None:
        cut = min(cut, (model["bottom"] + model["next_top"]) / 2)
    n = sum(1 for c in changes if c.get("kind") == "add_line" and c.get("status") != "rejected"
            and c.get("page") == model["page"] and abs(float(c.get("cut_y", 0)) - cut) < 1)
    dy = pitch * (n + 1)
    out_cells = [{"column": c["key"], "text": vals[c["key"]], "rect": c["rect"], "origin": c["origin"],
                  "style": c["style"], "align": c["align"], "min_x": c["min_x"], "max_x": c["max_x"]}
                 for c in written]
    x0, x1 = min(c["rect"][0] for c in written), max(c["rect"][2] for c in written)
    line_values = {r: vals.get(r, "") for r in ("description", "quantity", "unit_price", "amount")}
    return {
        "id": pdf_engine.new_change_id(), "kind": "add_line", "source": "add_line", "page": model["page"],
        "rect": [round(x0, 2), round(model["top"] + dy, 2), round(x1, 2), round(model["bottom"] + dy, 2)],
        "original_text": "", "new_text": "   ".join(vals[c["key"]] for c in written), "field_label": "New line",
        "cut_y": round(cut, 2), "pitch": round(pitch, 2), "cells": out_cells, "line_values": line_values,
        "values": {c["label"]: vals[c["key"]] for c in written},
        "status": "pending", "needs_review": True, "warnings": [
            "New line: the content under the table moves down to make room. Check the preview."],
    }
