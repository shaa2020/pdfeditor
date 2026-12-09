"""Find the line of a table to copy when adding a line, from the page layout.

Works with the detected invoice fields when there are any, and otherwise on any table whose rows end in an
amount (or on a row the user points at). Returns the row as cells, each with its role (description, quantity,
unit price, amount) where it can be told, its position and its text style.
"""

from __future__ import annotations

import re
from typing import Any

from app.services import pdf_engine
from app.services.fields import _cells, _num

Line = pdf_engine.Line

ROLE_OF_FIELD = {"line_item_description": "description", "line_item_quantity": "quantity",
                 "line_item_unit_price": "unit_price", "line_item_amount": "amount"}
ROLE_LABEL = {"description": "Description", "quantity": "Quantity", "unit_price": "Price", "amount": "Amount"}

_STATEMENT = re.compile(
    r"\b(rekeningafschrift|bankafschrift|bank\s*statement|account\s*statement|statement\s+of\s+account|"
    r"kontoauszug|transactieoverzicht|beginsaldo|eindsaldo|opening\s+balance|closing\s+balance|"
    r"saldo\s+(?:oud|nieuw|vorig|begin|eind))\b", re.I)
_TOTALS = re.compile(r"\b(sub\s*total|subtotaal|totaal|total|btw\b|vat\b|tax\b|saldo|te\s+betalen|amount\s+due)", re.I)
_LETTERS = re.compile(r"[A-Za-zÀ-ÿ]{2,}")


def is_bank_statement(lines: list[Line]) -> bool:
    return bool(_STATEMENT.search(" ".join(ln.text for ln in lines[:400])))


def _is_number(text: str) -> bool:
    """A figure, maybe with a currency or a short unit ("€23,50 /kg", "0,750 kg", "12 st")."""
    t = text.strip()
    if _num(t) is None or not re.search(r"\d", t):
        return False
    letters = sum(ch.isalpha() for ch in t.replace("EUR", "").replace("USD", ""))
    return letters <= 3


def _row_cells(line: Line) -> list[tuple[int, int]]:
    out = []
    for c in _cells(line):
        a, b = c.start, c.end
        while a < b and line.text[a].isspace():
            a += 1
        while b > a and line.text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
    return out


def _rect(line: Line, a: int, b: int) -> tuple[float, float, float, float]:
    boxes = [c.bbox for c in line.chars[a:b] if not c.c.isspace()]
    return (min(x[0] for x in boxes), min(x[1] for x in boxes), max(x[2] for x in boxes), max(x[3] for x in boxes))


_MONEY = re.compile(r"(€|EUR|\$|£|\d[.,]\d{2}\b)")


def _amount_index(line: Line, cells: list[tuple[int, int]]) -> int | None:
    """The cell holding the line amount: the last money figure on the row (else the last number)."""
    texts = [line.text[a:b] for a, b in cells]
    money = [i for i, t in enumerate(texts) if i > 0 and _is_number(t) and _MONEY.search(t)]
    if money:
        return money[-1]
    nums = [i for i, t in enumerate(texts) if i > 0 and _is_number(t)]
    return nums[-1] if nums else None


def _candidate(line: Line) -> bool:
    """A table row: two or more cells, a figure after some words, and not a totals line."""
    cells = _row_cells(line)
    if len(cells) < 2 or _TOTALS.search(line.text):
        return False
    ai = _amount_index(line, cells)
    return ai is not None and any(_LETTERS.search(line.text[a:b]) and not _is_number(line.text[a:b])
                                  for a, b in cells[:ai])


def _amount_right(line: Line) -> float:
    cells = _row_cells(line)
    return _rect(line, *cells[_amount_index(line, cells)])[2]


def _layout_rows(page_lines: list[Line]) -> list[Line]:
    """The longest run of rows that line up on the right (same last column), top to bottom."""
    cands = sorted((ln for ln in page_lines if _candidate(ln)), key=lambda ln: ln.bbox[1])
    best: list[Line] = []
    for i, first in enumerate(cands):
        right = _amount_right(first)
        run = [first]
        for ln in cands[i + 1:]:
            r = _amount_right(ln)
            h = max(run[-1].bbox[3] - run[-1].bbox[1], 6)
            if abs(r - right) <= 6 and ln.bbox[1] - run[-1].bbox[3] <= max(4 * h, 40):
                run.append(ln)
        if len(run) > len(best) or (len(run) == len(best) and run and best and
                                    len(_row_cells(run[-1])) > len(_row_cells(best[-1]))):
            best = run
    if len(best) == 1 and len(_row_cells(best[0])) < 3:
        return []  # one loose "label   12,50" line is not a table
    return best


def _overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * (1 if min(a[3], b[3]) > max(a[1], b[1]) else 0)


def _line_at(page_lines: list[Line], rect: list[float]) -> Line | None:
    """The lowest text line inside (or touching) a rectangle the user drew over a row."""
    hits = [ln for ln in page_lines if ln.text.strip()
            and min(ln.bbox[3], rect[3]) - max(ln.bbox[1], rect[1]) > 0.4 * (ln.bbox[3] - ln.bbox[1])
            and min(ln.bbox[2], rect[2]) > max(ln.bbox[0], rect[0])]
    return max(hits, key=lambda ln: ln.bbox[1]) if hits else None


def _roles(line: Line, cells: list[tuple[int, int]], fields: list[dict[str, Any]]) -> list[str | None]:
    """The role of each cell: from detected fields on that row, otherwise from the numbers."""
    roles: list[str | None] = [None] * len(cells)
    rects = [_rect(line, a, b) for a, b in cells]
    for f in fields:
        role = ROLE_OF_FIELD.get(f.get("field_type", ""))
        if not role or f.get("page") != line.page:
            continue
        best = max(range(len(cells)), key=lambda i: _overlap(rects[i], f["rect"]), default=None)
        if best is not None and _overlap(rects[best], f["rect"]) > 0 and role not in roles:
            roles[best] = role
    if any(roles):
        return roles
    texts = [line.text[a:b] for a, b in cells]
    ai = _amount_index(line, cells)
    if ai is not None:
        roles[ai] = "amount"
        amt = _num(texts[ai])
        before = [i for i, t in enumerate(texts[:ai]) if i > 0 and _is_number(t)]
        pair = next(((i, j) for i in before for j in before if i < j and amt is not None
                     and abs((_num(texts[i]) or 0) * (_num(texts[j]) or 0) - amt) <= max(0.02, abs(amt) * 0.002)), None)
        if pair:
            roles[pair[0]], roles[pair[1]] = "quantity", "unit_price"
        elif len(before) >= 2:
            roles[before[0]], roles[before[-1]] = "quantity", "unit_price"
        elif len(before) == 1:
            roles[before[0]] = "unit_price" if re.search(r"[.,]\d{2}\b", texts[before[0]]) else "quantity"
    desc = next((i for i, t in enumerate(texts) if roles[i] is None and _LETTERS.search(t)
                 and not _is_number(t)), None)
    if desc is not None:
        roles[desc] = "description"
    return roles


def _headers(page_lines: list[Line], row: Line, rects: list[tuple]) -> list[str]:
    """Column titles from the closest line above the table whose words sit over the columns."""
    above = sorted((ln for ln in page_lines if ln.bbox[3] <= row.bbox[1] and len(_row_cells(ln)) >= 2
                    and not _is_number(ln.text) and sum(ch.isdigit() for ch in ln.text) <= 2),
                   key=lambda ln: -ln.bbox[3])
    for ln in above[:12]:
        cells = [(_rect(ln, a, b), ln.text[a:b].strip()) for a, b in _row_cells(ln)]
        names = []
        for r in rects:
            best = max(cells, key=lambda c: _overlap((c[0][0], 0, c[0][2], 1), (r[0], 0, r[2], 1)) or
                       -min(abs(c[0][0] - r[0]), abs(c[0][2] - r[2])))
            near = _overlap((best[0][0], 0, best[0][2], 1), (r[0], 0, r[2], 1)) > 0 or \
                min(abs(best[0][0] - r[0]), abs(best[0][2] - r[2])) < 15
            names.append(best[1] if near else "")
        if sum(1 for n in names if n) >= max(2, len(rects) // 2):
            return names
    return [""] * len(rects)


def _bands(page_lines: list[Line]) -> list[Line]:
    """Pieces of text on the same baseline joined into one row (cells written separately are one row)."""
    out: list[Line] = []
    for ln in sorted((ln for ln in page_lines if ln.text.strip()), key=lambda ln: (ln.bbox[1], ln.bbox[0])):
        b = ln.bbox
        h = b[3] - b[1]
        for i, row in enumerate(out):
            r = row.bbox
            if min(r[3], b[3]) - max(r[1], b[1]) > 0.5 * min(h, r[3] - r[1]) and \
                    not any(_overlap(r, b) > 0 for _ in [0]):
                styles = list(row.styles)
                chars = list(row.chars)
                for ch in ln.chars:
                    st = ln.styles[ch.style] if ln.styles else None
                    if st is not None and st not in styles:
                        styles.append(st)
                    chars.append(pdf_engine.CharInfo(ch.c, ch.bbox, ch.origin, styles.index(st) if st else 0))
                chars.sort(key=lambda c: c.bbox[0])
                out[i] = pdf_engine.Line(page=row.page, chars=chars, styles=styles, source=row.source,
                                         confidence=row.confidence)
                break
        else:
            out.append(ln)
    return out


def _column_align(r: tuple, others: list[Line]) -> str | None:
    """Left, right or centred: how the same column lines up on the rows above."""
    votes = {"left": 0, "right": 0, "center": 0}
    for ln in others:
        for a, b in _row_cells(ln):
            o = _rect(ln, a, b)
            if min(o[2], r[2]) <= max(o[0], r[0]):
                continue
            if abs(o[2] - r[2]) < 1.2 and abs(o[0] - r[0]) >= 1.2:
                votes["right"] += 1
            elif abs(o[0] - r[0]) < 1.2 and abs(o[2] - r[2]) >= 1.2:
                votes["left"] += 1
            elif abs((o[0] + o[2]) / 2 - (r[0] + r[2]) / 2) < 1.2 and abs(o[0] - r[0]) >= 1.2:
                votes["center"] += 1
            break
    best = max(votes, key=votes.get)
    return best if votes[best] else None


def find_row(lines: list[Line], widths: dict[int, float], fields: list[dict[str, Any]],
             field_row: dict[str, Any] | None = None, anchor: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The row to copy, as cells. `anchor` ({page, rect}) is a row the user pointed at; `field_row` the last row
    of the detected invoice lines. Without either, the table is found from the layout."""
    by_page: dict[int, list[Line]] = {}
    for ln in lines:
        by_page.setdefault(ln.page, []).append(ln)
    by_page = {p: _bands(ls) for p, ls in by_page.items()}
    row: Line | None = None
    table: list[Line] = []
    if anchor:
        row = _line_at(by_page.get(int(anchor["page"]), []), anchor["rect"])
    elif field_row:
        f = field_row.get("line_item_amount") or next(iter(field_row.values()))
        row = _line_at(by_page.get(f["page"], []), f["rect"])
    else:
        for page in sorted(by_page, reverse=True):  # the last table of the document
            table = _layout_rows(by_page[page])
            if table:
                row = table[-1]
                break
    if row is None:
        return None
    page_lines = by_page[row.page]
    cells = _row_cells(row)
    if not cells:
        return None
    width = widths.get(row.page, 595.0)
    roles = _roles(row, cells, fields)
    rects = [_rect(row, a, b) for a, b in cells]
    headers = _headers(page_lines, row, rects)
    # the row above it in the same table, for the line spacing
    ai = roles.index("amount") if "amount" in roles else len(cells) - 1
    right = rects[ai][2]
    prev = [ln for ln in page_lines if ln.bbox[3] <= row.bbox[1] + 0.5 and ln is not row and _candidate(ln)
            and abs(_amount_right(ln) - right) <= 8]
    prev_top = max((ln.bbox[1] for ln in prev), default=None)
    others = sorted(prev, key=lambda ln: -ln.bbox[1])[:6]
    after = [ln for ln in page_lines if ln.bbox[1] >= row.bbox[3] - 0.5 and ln is not row]
    next_top = min((ln.bbox[1] for ln in after), default=None)
    nxt = [ln for ln in after if _candidate(ln) and abs(_amount_right(ln) - right) <= 8]
    next_row_top = min((ln.bbox[1] for ln in nxt), default=None)
    if not others:
        others = sorted(nxt, key=lambda ln: ln.bbox[1])[:6]
    out_cells = []
    used: dict[str, int] = {}
    for i, (a, b) in enumerate(cells):
        m = pdf_engine._match_from_span(row, a, b, width, page_lines).to_dict()
        role = roles[i]
        label = headers[i] or (ROLE_LABEL[role] if role else f"Column {i + 1}")
        key = role or f"col{i + 1}"
        used[key] = used.get(key, 0) + 1
        if used[key] > 1:
            key = f"{key}{used[key]}"
        align = _column_align(rects[i], others) or (
            m.get("align") if m.get("align") in ("left", "right", "center") else ("left" if i == 0 else "right"))
        out_cells.append({"key": key, "role": role, "label": label, "header": headers[i], "example": m["text"].strip(),
                          "rect": m["rect"], "origin": m["origin"], "style": m["style"], "align": align,
                          "min_x": m["min_x"], "max_x": m["max_x"]})
    top, bottom = row.bbox[1], row.bbox[3]
    return {"page": row.page, "top": top, "bottom": bottom, "prev_top": prev_top, "next_top": next_top,
            "next_row_top": next_row_top, "cells": out_cells,
            "rows": len(table) or None}
