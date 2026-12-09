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


def _near_header(hdr: list[tuple[tuple, str]], r: tuple) -> int | None:
    """The header cell over a column: overlapping it, or with an edge within 15pt."""
    if not hdr:
        return None
    def score(i: int) -> float:
        h = hdr[i][0]
        ov = _overlap((h[0], 0, h[2], 1), (r[0], 0, r[2], 1))
        return ov if ov > 0 else -min(abs(h[0] - r[0]), abs(h[2] - r[2]))
    best = max(range(len(hdr)), key=score)
    return best if score(best) > -15 else None


def _header_line(page_lines: list[Line], row: Line, rects: list[tuple]) -> Line | None:
    """The table's header row: the closest line above it whose words sit over the columns."""
    above = sorted((ln for ln in page_lines if ln.bbox[3] <= row.bbox[1] and len(_row_cells(ln)) >= 2
                    and not _is_number(ln.text) and sum(ch.isdigit() for ch in ln.text) <= 2),
                   key=lambda ln: -ln.bbox[3])
    for ln in above[:12]:
        cells = [(_rect(ln, a, b), ln.text[a:b].strip()) for a, b in _row_cells(ln)]
        hits = sum(1 for r in rects if _near_header(cells, r) is not None)
        if hits >= max(2, len(rects) // 2):
            return ln
    return None


def _headers(hdr: list[tuple[tuple, str]], rects: list[tuple]) -> list[str]:
    names = []
    for r in rects:
        i = _near_header(hdr, r)
        names.append(hdr[i][1] if i is not None else "")
    return names


def _inner_starts(line: Line, cells: list[tuple[int, int]]) -> list[tuple[int, float]]:
    """Words inside a cell that follow a space: (char index, x)."""
    return [(k, line.chars[k].bbox[0]) for a, b in cells for k in range(a + 1, b)
            if line.chars[k - 1].c.isspace() and not line.chars[k].c.isspace()]


def _split_at(line: Line, cells: list[tuple[int, int]], xs: list[float]) -> list[tuple[int, int]]:
    """Split cells where a word starts at one of the column positions `xs` (never before a unit: "/kg")."""
    out = []
    for a, b in cells:
        cuts = {k for k, x in _inner_starts(line, [(a, b)]) if any(abs(x - c) < 3 for c in xs)
                and not (re.search(r"\d\s*$", line.text[a:k]) and re.fullmatch(r"/?[A-Za-z]{1,4}\.?", line.text[k:b].strip()))}
        bounds = [a, *sorted(cuts), b]
        for x, y in zip(bounds, bounds[1:]):
            while x < y and line.text[x].isspace():
                x += 1
            while y > x and line.text[y - 1].isspace():
                y -= 1
            if y > x:
                out.append((x, y))
    return out


def _column_starts(header: Line | None, rows: list[Line]) -> list[float]:
    """Columns printed close together: a word in the header and in a line start at the same x."""
    if header is None:
        return []
    data = [x for ln in rows for _, x in _inner_starts(ln, _row_cells(ln))]
    hx = [x for _, x in _inner_starts(header, _row_cells(header))]
    out = [x for x in hx if any(abs(x - d) < 3 for d in data)]
    # also a header word over the start of a separate cell of a line (the line's cells are apart, the title's not)
    starts = [_rect(ln, a, b)[0] for ln in rows for a, b in _row_cells(ln)]
    out += [x for x in hx if any(abs(x - d) < 3 for d in starts)]
    return out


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
    # the other lines of the table (above, else below), for the spacing, the alignment and empty columns
    ai0 = _amount_index(row, cells)
    right = _rect(row, *cells[ai0])[2] if ai0 is not None else _rect(row, *cells[-1])[2]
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
    table_rows = others + sorted(nxt, key=lambda ln: ln.bbox[1])[:6]
    header = _header_line(page_lines, row, [_rect(row, a, b) for a, b in cells])
    xs = _column_starts(header, [row, *table_rows])
    hdr = [(_rect(header, a, b), header.text[a:b]) for a, b in _split_at(header, _row_cells(header), xs)] \
        if header else []
    cells = _split_at(row, cells, xs + [h[0] for h, _ in hdr])
    roles = _roles(row, cells, fields)
    rects = [_rect(row, a, b) for a, b in cells]
    headers = _headers(hdr, rects)
    out_cells = []
    for i, (a, b) in enumerate(cells):
        m = pdf_engine._match_from_span(row, a, b, width, page_lines).to_dict()
        align = _column_align(rects[i], others) or (
            m.get("align") if m.get("align") in ("left", "right", "center") else ("left" if i == 0 else "right"))
        out_cells.append({"role": roles[i], "header": headers[i], "example": m["text"].strip(),
                          "rect": m["rect"], "origin": m["origin"], "style": m["style"], "align": align,
                          "min_x": m["min_x"], "max_x": m["max_x"]})

    # columns this line leaves empty: from the header and from the other lines of the table
    base_style = out_cells[0]["style"]
    baseline = rects and row.chars[cells[0][0]].origin[1]
    taken = [tuple(c["rect"]) for c in out_cells]
    covered = {_near_header(hdr, r) for r in taken} - {None}

    def free(r: tuple) -> bool:
        return not any(_overlap((t[0], 0, t[2], 1), (r[0], 0, r[2], 1)) > 0 for t in taken)

    templates = []
    for ln in table_rows:
        for a, b in _split_at(ln, _row_cells(ln), xs + [h[0] for h, _ in hdr]):
            templates.append((ln, a, b, _rect(ln, a, b)))
    for hi, (hr, htext) in enumerate(hdr):
        if hi in covered or not free(hr):
            continue
        tpl = next((t for t in templates if _near_header(hdr, t[3]) == hi and free(t[3])), None)
        if tpl:
            ln, a, b, r = tpl
            style = (ln.styles[ln.chars[a].style] if ln.styles else None)
            style = style.to_dict() if style else base_style
            align = _column_align(r, [x for x in table_rows if x is not ln]) or "left"
        else:
            r, style, align = hr, base_style, "left"
        rect = [round(r[0], 3), round(row.bbox[1], 3), round(r[2], 3), round(row.bbox[3], 3)]
        out_cells.append({"role": None, "header": htext, "example": "", "rect": rect,
                          "origin": [rect[0], round(baseline, 3)], "style": style, "align": align,
                          "min_x": None, "max_x": None})
        taken.append(tuple(rect))
        covered.add(hi)
    for ln, a, b, r in templates:  # a column without a header that other lines use
        if free(r) and _near_header(hdr, r) is None:
            style = ln.styles[ln.chars[a].style].to_dict() if ln.styles else base_style
            rect = [round(r[0], 3), round(row.bbox[1], 3), round(r[2], 3), round(row.bbox[3], 3)]
            out_cells.append({"role": None, "header": "", "example": "", "rect": rect,
                              "origin": [rect[0], round(baseline, 3)], "style": style,
                              "align": _column_align(r, [x for x in table_rows if x is not ln]) or "left",
                              "min_x": None, "max_x": None})
            taken.append(tuple(rect))
    out_cells.sort(key=lambda c: c["rect"][0])
    used: dict[str, int] = {}
    for i, c in enumerate(out_cells):
        if c["min_x"] is None:  # room up to the neighbouring columns
            c["min_x"] = round(out_cells[i - 1]["rect"][2] + 3, 2) if i else 18.0
            c["max_x"] = round(out_cells[i + 1]["rect"][0] - 3, 2) if i + 1 < len(out_cells) else round(width - 18, 2)
        key = c["role"] or f"col{i + 1}"
        used[key] = used.get(key, 0) + 1
        c["key"] = key if used[key] == 1 else f"{key}{used[key]}"
        c["label"] = c["header"] or (ROLE_LABEL[c["role"]] if c["role"] else f"Column {i + 1}")
    top, bottom = row.bbox[1], row.bbox[3]
    return {"page": row.page, "top": top, "bottom": bottom, "prev_top": prev_top, "next_top": next_top,
            "next_row_top": next_row_top, "cells": out_cells,
            "rows": len(table) or None}
