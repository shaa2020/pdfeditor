"""The invoice calculator: the invoice's figures as one editable sheet.

The sheet is built from the detected fields of the base version and the item's
changes (so it reopens where the user left it). The user edits it like a small
spreadsheet in the browser; the browser does the arithmetic and sends back the
cells whose value changed. Each cell is written into the PDF:

* a cell on a detected field becomes a field change;
* a cell the user linked by clicking a number on the page becomes a change of
  that piece of text, with the number swapped;
* a cell that is on neither is not on the PDF and can't be written.

The sheet is the source of truth: there are no "does the original add up"
checks here. Changes from the calculator carry ``source="calculator"`` and the
cell's own old/new value, label and formula for the calculation record.
"""

from __future__ import annotations

from typing import Any

from app.services.calculation import effective_values
from app.services.totals import money_hint

LINE_COLUMNS = {"line_item_description": "description", "line_item_quantity": "quantity",
                "line_item_unit_price": "unit_price", "line_item_amount": "amount"}
TOTAL_CELLS = {"subtotal": "subtotal", "vat_percentage": "vat_rate", "vat_amount": "vat_amount", "total": "total"}
CELL_TYPES = {**{v: k for k, v in LINE_COLUMNS.items()}, **{v: k for k, v in TOTAL_CELLS.items()}}


def _best(fields: list[dict[str, Any]], ftype: str) -> dict[str, Any] | None:
    cands = [f for f in fields if f["field_type"] == ftype and not f.get("group")]
    if not cands:
        return None
    if ftype == "total":  # the grand total is usually the lowest "total" on the page
        return max(cands, key=lambda f: (f.get("confidence", 0), f["rect"][1]))
    return max(cands, key=lambda f: f.get("confidence", 0))


def sheet(fields: list[dict[str, Any]], changes: list[dict[str, Any]]) -> dict[str, Any]:
    """{decimal, lines: [{key, unit, cells: {column: cell}}], totals: {name: cell}}.

    cell: {field_id, page, rect, original, value, line_text, locked} — or None when the
    figure wasn't found on the PDF (the user can link it by clicking the number).
    """
    eff = effective_values(fields, changes)
    calc = {}  # cells written by the calculator before, keyed by (row, column)
    for c in changes or []:
        if c.get("source") == "calculator" and c.get("status") != "rejected" and c.get("calc_cell"):
            calc[tuple(c["calc_cell"])] = c

    def cell(f: dict[str, Any] | None, row: str, col: str) -> dict[str, Any] | None:
        prev = calc.get((row, col))
        if f is None:
            if not prev or not prev.get("rect"):
                return None
            return {"field_id": None, "page": prev["page"], "rect": prev["rect"], "original": prev.get("calc_old", ""),
                    "value": prev.get("calc_new", ""), "line_text": prev.get("original_text", ""),
                    "locked": bool(prev.get("calc_locked"))}
        value = eff.get(str(f["id"]), {}).get("value", f["value"])
        return {"field_id": str(f["id"]), "page": f["page"], "rect": f["rect"], "original": f["value"],
                "value": value, "line_text": None, "locked": bool(prev and prev.get("calc_locked"))}

    groups: dict[str, dict[str, dict[str, Any]]] = {}
    for f in fields:
        if f.get("group") and f["field_type"] in LINE_COLUMNS:
            groups.setdefault(f["group"], {})[LINE_COLUMNS[f["field_type"]]] = f
    keys = sorted(groups, key=lambda g: int(g.split("_")[-1]) if g.split("_")[-1].isdigit() else 0)
    # lines the user added in the calculator (linked to numbers on the page)
    extra = sorted({row for row, _ in calc if row.startswith("extra_")}, key=lambda k: int(k.split("_")[1]))
    lines = []
    for key in keys + extra:
        g = groups.get(key, {})
        unit = next(((f.get("match") or {}).get("unit") for f in g.values() if (f.get("match") or {}).get("unit")),
                    None)
        lines.append({"key": key, "unit": unit,
                      "cells": {col: cell(g.get(col), key, col) for col in ("description", "quantity",
                                                                           "unit_price", "amount")}})
    totals = {name: cell(_best(fields, ftype), "totals", name) for ftype, name in TOTAL_CELLS.items()}
    return {"decimal": money_hint(fields) or ",", "lines": lines, "totals": totals}


def label(row: str, col: str, lines_by_key: dict[str, int], description: str | None = None,
          unit: str | None = None) -> str:
    if row == "totals":
        return {"subtotal": "Subtotal", "vat_rate": "VAT rate", "vat_amount": "VAT", "total": "Total"}[col]
    n = lines_by_key.get(row, 0)
    name = {"description": "description", "quantity": "quantity", "unit_price": "unit price",
            "amount": "amount"}[col]
    if unit and col == "unit_price":
        name = f"price per {unit}"
    elif unit and col == "quantity":
        name = "weight" if unit in ("kg", "g", "ton") else ("hours" if unit == "uur" else "quantity")
    text = f"Line {n} {name}"
    return f"{text} ({description})" if description else text
