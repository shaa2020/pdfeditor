"""Filling in forms.

Two kinds of forms are handled:

* Fillable PDF forms (AcroForm): the PDF has real fields. They are listed with ``list_fields`` and filled with
  ``form_fill`` changes, which set the field's value. A ``form_flatten`` change turns the filled fields into
  ordinary page content so the values can no longer be changed in a PDF reader.
* Flat forms (printed or scanned forms without fields): ``detect_blanks`` finds the places meant to be written
  on: underscore and dot leaders, empty lines and table cells, empty boxes, tick boxes and rows of letter boxes.
  The editor writes text there with ordinary inserted text, ticks boxes with ``mark`` changes and fills letter
  boxes with ``comb`` changes (one character per box).

``match_profile`` matches field labels (Dutch and English) to the user's saved details so a form can be filled in
one go; the proposed values are added as ordinary changes the user reviews.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any

import pymupdf

from app.services import pdf_engine

WIDGET_TYPES = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text",
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "combobox",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "listbox",
    pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
}
OFF = "Off"
MARKS = ("check", "cross", "dot", "circle", "strike")
MAX_PAGES = 60


# ------------------------------------------------------------------ words for labels


def _words(lines: list[pdf_engine.Line]) -> dict[int, list[tuple[str, pymupdf.Rect]]]:
    """Words per page (text layer or OCR), as (text, box)."""
    out: dict[int, list[tuple[str, pymupdf.Rect]]] = {}
    for ln in lines:
        cur: list[Any] = []

        def flush() -> None:
            if cur:
                box = pymupdf.Rect(cur[0].bbox)
                for c in cur[1:]:
                    box |= pymupdf.Rect(c.bbox)
                out.setdefault(ln.page, []).append(("".join(c.c for c in cur), box))
                cur.clear()

        for ch in ln.chars:
            if ch.c.isspace():
                flush()
            else:
                cur.append(ch)
        flush()
    return out


_FILLER = re.compile(r"^[_.…\-:]+$")


def _clean_label(text: str) -> str:
    text = re.sub(r"[_.…]{2,}", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" :*.\t-–(")
    return text[:80]


def _label_for(rect: pymupdf.Rect, words: list[tuple[str, pymupdf.Rect]], *, right: bool = False) -> str:
    """The words that name a blank: on its left (or right, for tick boxes), else below, else above."""
    cy = (rect.y0 + rect.y1) / 2
    row = [(t, b) for t, b in words if b.y0 - 3 <= cy <= b.y1 + 3 and not _FILLER.match(t)]
    picked: list[tuple[str, pymupdf.Rect]] = []
    if right:
        edge = rect.x1
        for t, b in sorted((w for w in row if w[1].x0 >= rect.x1 - 1), key=lambda w: w[1].x0):
            if b.x0 - edge > (14 if not picked else 8) or len(picked) >= 8:
                break
            picked.append((t, b))
            edge = b.x1
    if not picked:
        edge = rect.x0
        for t, b in sorted((w for w in row if w[1].x1 <= rect.x0 + 2), key=lambda w: -w[1].x1):
            if edge - b.x1 > (40 if not picked else 12) or len(picked) >= 8:
                break
            picked.insert(0, (t, b))
            edge = b.x0
    if not picked:  # a signature line usually has its label underneath
        picked = sorted([(t, b) for t, b in words if rect.y1 - 1 <= b.y0 <= rect.y1 + 14
                         and b.x0 < rect.x1 and b.x1 > rect.x0], key=lambda w: w[1].x0)[:8]
    if not picked:
        picked = sorted([(t, b) for t, b in words if rect.y0 - 14 <= b.y1 <= rect.y0 + 1
                         and b.x0 < rect.x1 and b.x1 > rect.x0], key=lambda w: w[1].x0)[:8]
    return _clean_label(" ".join(t for t, _ in picked))


def _pretty_name(name: str) -> str:
    name = re.sub(r"\[\d+\]", "", name.rsplit(".", 1)[-1])
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    return _clean_label(name.replace("_", " "))


# ------------------------------------------------------------------ fillable forms


def _has_xfa(doc: pymupdf.Document) -> bool:
    try:
        cat = doc.pdf_catalog()
        kind, _ = doc.xref_get_key(cat, "AcroForm/XFA")
        return kind not in ("null", "")
    except Exception:  # noqa: BLE001
        return False


def _on_state(w: pymupdf.Widget) -> str:
    """The name of a tick box's or option button's "on" state."""
    try:
        s = w.on_state()
    except Exception:  # noqa: BLE001
        s = None
    if isinstance(s, str) and s and s != OFF:
        return s
    states = (w.button_states() or {}).get("normal") or []
    return next((str(x) for x in states if x and x != OFF), "Yes")


def _field_value(w: pymupdf.Widget, kind: str) -> str:
    v = w.field_value
    if kind in ("checkbox", "radio"):
        if v in (True, "Yes") or (isinstance(v, str) and v not in ("", OFF, "False", "false")):
            return _on_state(w) if kind == "radio" else "Yes"
        return OFF
    if v is None or v is False:
        return ""
    return str(v)


def list_fields(data: bytes, lines: list[pdf_engine.Line] | None = None) -> dict[str, Any]:
    """The fillable fields of a PDF form, in reading order."""
    doc = pdf_engine.open_pdf(data)
    try:
        words = _words(lines or [])
        fields: list[dict[str, Any]] = []
        signed = False
        for page in doc:
            if page.number >= MAX_PAGES:
                break
            for w in page.widgets() or []:
                kind = WIDGET_TYPES.get(w.field_type, "unknown")
                if kind in ("button", "unknown"):
                    continue
                if kind == "signature" and w.is_signed:
                    signed = True
                flags = w.field_flags or 0
                rect = pymupdf.Rect(w.rect)
                label = (w.field_label or "").strip() or _label_for(rect, words.get(page.number, []),
                                                                    right=kind in ("checkbox", "radio"))
                options: list[str] = []
                if kind in ("combobox", "listbox"):
                    for opt in w.choice_values or []:
                        options.append(opt[1] if isinstance(opt, (list, tuple)) else str(opt))
                fields.append({
                    "id": str(w.xref), "xref": w.xref, "name": w.field_name or f"field{w.xref}",
                    "label": _clean_label(label) or _pretty_name(w.field_name or ""), "type": kind,
                    "page": page.number, "rect": [round(v, 2) for v in rect],
                    "value": _field_value(w, kind),
                    "on_state": _on_state(w) if kind in ("checkbox", "radio") else None,
                    "options": options,
                    "required": bool(flags & pymupdf.PDF_FIELD_IS_REQUIRED),
                    "readonly": bool(flags & pymupdf.PDF_FIELD_IS_READ_ONLY),
                    "multiline": kind == "text" and bool(flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE),
                    "comb": kind == "text" and bool(flags & pymupdf.PDF_TX_FIELD_IS_COMB),
                    "editable_choice": kind == "combobox" and bool(flags & pymupdf.PDF_CH_FIELD_IS_EDIT),
                    "maxlen": w.text_maxlen or None if kind == "text" else None,
                    "font_size": w.text_fontsize or None,
                })
        fields.sort(key=lambda f: (f["page"], round(f["rect"][1] / 4), f["rect"][0]))
        return {"fields": fields, "xfa": _has_xfa(doc), "signed": signed, "pages": doc.page_count}
    finally:
        doc.close()


def _is_on(value: str) -> bool:
    return value not in ("", OFF, "false", "False", "0", "no")


def apply_form_changes(doc: pymupdf.Document, changes: list[dict[str, Any]], result_cls: Any = None
                       ) -> dict[str, Any]:
    """Set form field values (``form_fill``) and flatten the form (``form_flatten``)."""
    result_cls = result_cls or pdf_engine.ChangeResult
    results: dict[str, Any] = {}
    by_name: dict[str, list[tuple[int, int]]] = {}
    for page in doc:
        for w in page.widgets() or []:
            by_name.setdefault(w.field_name or f"field{w.xref}", []).append((page.number, w.xref))
    for ch in changes:
        if ch.get("kind") != "form_fill":
            continue
        res = result_cls(id=ch["id"], applied=False, mode_used="form")
        results[ch["id"]] = res
        spots = by_name.get(ch.get("field_name") or "")
        if not spots:
            res.error = "This form field was not found in the PDF."
            res.requires_review = True
            continue
        value = ch.get("new_text") or ""
        try:
            widgets = [doc[p].load_widget(x) for p, x in spots]
            kind = WIDGET_TYPES.get(widgets[0].field_type, "unknown")
            if kind == "radio":
                # switch the others off first, then the chosen option on
                for w in sorted(widgets, key=lambda w: _on_state(w) == value):
                    w.field_value = _on_state(w) == value
                    w.update()
            elif kind == "checkbox":
                for w in widgets:
                    w.field_value = _is_on(value)
                    w.update()
            elif kind in ("text", "combobox", "listbox"):
                for w in widgets:
                    v = value
                    if kind == "text" and w.text_maxlen and len(v) > w.text_maxlen:
                        v = v[: w.text_maxlen]
                        res.warnings.append(f"This field takes at most {w.text_maxlen} characters; the rest was cut.")
                    w.field_value = v
                    w.update()
            else:
                res.error = "This kind of field can't be filled in here. Use a signature or text instead."
                continue
            res.applied = True
            box = pymupdf.Rect(widgets[0].rect)
            res.inserted_rect = [round(v, 2) for v in box]
        except Exception as exc:  # noqa: BLE001 - reported to the user
            res.error = f"Could not fill in this field: {exc}"
        res.requires_review = not res.applied
    for ch in changes:
        if ch.get("kind") != "form_flatten":
            continue
        res = result_cls(id=ch["id"], applied=False, mode_used="form")
        results[ch["id"]] = res
        try:
            doc.bake(annots=False, widgets=True)
            res.applied = True
        except Exception as exc:  # noqa: BLE001
            res.error = f"Could not flatten the form: {exc}"
            res.requires_review = True
    return results


# ------------------------------------------------------------------ flat forms


def _segments(page: pymupdf.Page) -> tuple[list[pymupdf.Rect], list[pymupdf.Rect], list[pymupdf.Rect]]:
    """Horizontal lines, vertical lines and rectangles drawn on the page (vector graphics)."""
    hs: list[pymupdf.Rect] = []
    vs: list[pymupdf.Rect] = []
    boxes: list[pymupdf.Rect] = []
    try:
        drawings = page.get_drawings()
    except Exception:  # noqa: BLE001
        return hs, vs, boxes
    for d in drawings[:6000]:
        for item in d.get("items") or []:
            op = item[0]
            if op == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) < 0.8 and abs(p1.x - p2.x) >= 6:
                    hs.append(pymupdf.Rect(min(p1.x, p2.x), p1.y, max(p1.x, p2.x), p1.y))
                elif abs(p1.x - p2.x) < 0.8 and abs(p1.y - p2.y) >= 4:
                    vs.append(pymupdf.Rect(p1.x, min(p1.y, p2.y), p1.x, max(p1.y, p2.y)))
            elif op in ("re", "qu"):
                r = pymupdf.Rect(item[1]) if op == "re" else item[1].rect
                if r.height <= 1.6 and r.width >= 6:
                    hs.append(pymupdf.Rect(r.x0, (r.y0 + r.y1) / 2, r.x1, (r.y0 + r.y1) / 2))
                elif r.width <= 1.6 and r.height >= 4:
                    vs.append(pymupdf.Rect((r.x0 + r.x1) / 2, r.y0, (r.x0 + r.x1) / 2, r.y1))
                elif r.width > 1.6 and r.height > 1.6:
                    boxes.append(r)
    return hs, vs, boxes


def _has_words(rect: pymupdf.Rect, words: list[tuple[str, pymupdf.Rect]], pad: float = 0.5) -> bool:
    inner = rect + (pad, pad, -pad, -pad)
    return any((b & inner).get_area() > b.get_area() * 0.3 for _t, b in words if not _FILLER.match(_t))


def _leader_runs(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str, float]]:
    """Runs of underscores or dots (``Name: ________``) with the text before them on the line."""
    out: list[tuple[pymupdf.Rect, str, float]] = []
    try:
        raw = page.get_text("rawdict", flags=0)
    except Exception:  # noqa: BLE001
        return out
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            chars = [{**c, "size": span.get("size", 10)} for span in line.get("spans", []) for c in span.get("chars", [])]
            text = "".join(c["c"] for c in chars)
            for m in re.finditer(r"_{3,}|\.{5,}|…{2,}|(?:\. ){4,}", text):
                box = pymupdf.Rect(chars[m.start()]["bbox"])
                for c in chars[m.start() + 1:m.end()]:
                    box |= pymupdf.Rect(c["bbox"])
                base = chars[m.start()].get("origin", (0, box.y1))[1]
                if box.y0 < base <= box.y1:
                    box.y1 = base - 0.5  # write just above the underscores, not on them
                before = text[:m.start()]
                before = re.split(r"_{3,}|\.{5,}|…{2,}", before)[-1]
                out.append((box, _clean_label(before), float(chars[m.start()]["size"])))
    return out


def _raster_segments(page: pymupdf.Page) -> tuple[list[pymupdf.Rect], list[pymupdf.Rect], Any]:
    """Long horizontal lines and tick boxes on a scanned page, found in the image, and a function that tells
    how much ink there is in an area."""
    zoom = 1.5
    try:
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    except Exception:  # noqa: BLE001
        return [], [], lambda _r: 0.0
    w, h, stride = pix.width, pix.height, pix.stride
    samples = pix.samples
    table = bytes(49 if v < 140 else 48 for v in range(256))  # dark -> b"1"
    rows = [samples[y * stride:y * stride + w].translate(table) for y in range(h)]
    min_line = int(28 * zoom)
    runs: list[tuple[int, int, int]] = []  # (y, x0, x1)
    short: list[tuple[int, int, int]] = []
    for y, row in enumerate(rows):
        for m in re.finditer(rb"1{%d,}" % int(6 * zoom), row):
            (runs if m.end() - m.start() >= min_line else short).append((y, m.start(), m.end()))

    def group(items: list[tuple[int, int, int]]) -> list[list[int]]:
        out: list[list[int]] = []  # [y0, y1, x0, x1]
        for y, x0, x1 in items:
            for g in out:
                if y - g[1] <= 1 and abs(g[2] - x0) <= 3 and abs(g[3] - x1) <= 3:
                    g[1] = y
                    break
            else:
                out.append([y, y, x0, x1])
        return out

    lines = []
    for y0, y1, x0, x1 in group(runs):
        if y1 - y0 <= 4 * zoom:  # thin: a line, not a filled bar or a picture
            lines.append(pymupdf.Rect(x0 / zoom, (y0 + y1) / 2 / zoom, x1 / zoom, (y0 + y1) / 2 / zoom))
    boxes = []
    edges = [g for g in group(short) if g[1] - g[0] <= 3 and (g[3] - g[2]) <= 24 * zoom]
    edges.sort(key=lambda g: (g[2], g[0]))
    for i, top in enumerate(edges):
        size = top[3] - top[2]
        for bot in edges[i + 1:]:
            if bot[2] - top[2] > 3:
                break
            gap = bot[0] - top[1]
            if abs(bot[3] - top[3]) <= 3 and size * 0.7 <= gap + 2 <= size * 1.3:
                col = bytes(rows[y][top[2]] if top[2] < w else 48 for y in range(top[1], bot[0]))
                if col.count(49) >= gap * 0.7:
                    boxes.append(pymupdf.Rect(top[2] / zoom, top[0] / zoom, top[3] / zoom, bot[1] / zoom))
                break
    def ink(rect: pymupdf.Rect) -> float:
        x0, x1 = max(0, int(rect.x0 * zoom)), min(w, int(rect.x1 * zoom))
        y0, y1 = max(0, int(rect.y0 * zoom)), min(h, int(rect.y1 * zoom))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        dark = sum(rows[y][x0:x1].count(49) for y in range(y0, y1))
        return dark / ((x1 - x0) * (y1 - y0))

    return lines[:300], boxes[:300], ink


def _split_at(h: pymupdf.Rect, vs: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Cut a horizontal line where vertical lines (table columns) cross it."""
    cuts = sorted({v.x0 for v in vs if h.x0 + 4 < v.x0 < h.x1 - 4 and v.y0 - 2 <= h.y0 <= v.y1 + 2})
    xs = [h.x0, *cuts, h.x1]
    return [pymupdf.Rect(a, h.y0, b, h.y0) for a, b in zip(xs, xs[1:]) if b - a >= 6]


def detect_blanks(data: bytes, lines: list[pdf_engine.Line] | None = None) -> list[dict[str, Any]]:
    """Places on a flat form that are meant to be filled in."""
    doc = pdf_engine.open_pdf(data)
    words_by_page = _words(lines or [])
    out: list[dict[str, Any]] = []
    try:
        for page in doc:
            if page.number >= MAX_PAGES:
                break
            pr = page.rect
            words = words_by_page.get(page.number, [])
            widgets = [pymupdf.Rect(w.rect) for w in page.widgets() or []]
            found: list[dict[str, Any]] = []

            def add(kind: str, rect: pymupdf.Rect, label: str, **extra: Any) -> None:
                rect = rect & pr
                if rect.is_empty or rect.width < 4 or rect.height < 3:
                    return
                if any((rect & w).get_area() > rect.get_area() * 0.3 for w in widgets):
                    return  # the form's own field covers it
                for f in found:
                    other = pymupdf.Rect(f["rect"])
                    if (rect & other).get_area() > min(rect.get_area(), other.get_area()) * 0.5:
                        return
                size = round(max(7.0, min(11.0, extra.pop("size", None) or rect.height * 0.62)), 1)
                found.append({"kind": kind, "page": page.number, "rect": [round(v, 2) for v in rect],
                              "label": label, "font_size": size, **extra})

            # 1. typed leaders: Name: ________
            for box, before, size in _leader_runs(page):
                h = max(box.height, size * 1.2, 10.0)
                label = before or _label_for(box, words)
                add("line", pymupdf.Rect(box.x0, box.y1 - h, box.x1, box.y1), label, size=size)

            hs, vs, rects = _segments(page)
            scanned = not hs and not rects and len(page.get_text("words")) < 5 and bool(page.get_images())
            ink = None
            if scanned:
                hs, rects, ink = _raster_segments(page)
                vs = []

            # 2. boxes: tick boxes, rows of letter boxes, empty boxes to write in
            small = [r for r in rects if 5 <= r.width <= 22 and 5 <= r.height <= 22
                     and 0.6 <= r.width / r.height <= 1.6 and not _has_words(r, words)]
            small.sort(key=lambda r: (round(r.y0), r.x0))
            used: set[int] = set()
            for i, r in enumerate(small):
                if i in used:
                    continue
                run = [i]
                for j in range(i + 1, len(small)):
                    last = small[run[-1]]
                    s = small[j]
                    if abs(s.y0 - last.y0) <= 1.2 and abs(s.width - last.width) <= 1.5 and -1 <= s.x0 - last.x1 <= 4:
                        run.append(j)
                    elif s.y0 - last.y0 > 1.2:
                        break
                if len(run) >= 4:
                    used.update(run)
                    cells = [small[k] for k in run]
                    whole = pymupdf.Rect(cells[0].x0, min(c.y0 for c in cells), cells[-1].x1, max(c.y1 for c in cells))
                    add("comb", whole, _label_for(whole, words), cells=len(cells),
                        cell_rects=[[round(v, 2) for v in c] for c in cells])
            for i, r in enumerate(small):
                if i not in used:
                    add("checkbox", r, _label_for(r, words, right=True))
            for r in rects:
                if r.width >= 24 and 9 <= r.height <= 160 and r.get_area() < pr.get_area() * 0.25 \
                        and not _has_words(r, words):
                    if any(r.contains(s) for s in small):
                        continue
                    add("box", r + (1.5, 1.5, -1.5, -1.5), _label_for(r, words))

            # 3. lines to write on (also the empty cells of a table drawn with lines)
            hs.sort(key=lambda r: (r.y0, r.x0))
            pieces = [p for h in hs for p in _split_at(h, vs) if p.width >= 24]
            for p in pieces:
                above = [q for q in pieces if q.y0 < p.y0 - 3 and q.x0 < p.x1 - 2 and q.x1 > p.x0 + 2]
                ceiling = max((q.y0 for q in above), default=p.y0 - 18)
                height = max(8.0, min(18.0, p.y0 - ceiling - 1))
                area = pymupdf.Rect(p.x0 + 1, p.y0 - height, p.x1 - 1, p.y0 - 0.8)
                if _has_words(area, words, pad=0) or (ink and ink(area + (0, 1, 0, -1.5)) > 0.015):
                    continue
                label = _label_for(area, words)
                if not label and p.width > pr.width * 0.6:
                    continue  # a full-width rule with nothing next to it is a separator, not a blank
                add("line", area, label)
            found.sort(key=lambda f: (round(f["rect"][1] / 4), f["rect"][0]))
            for n, f in enumerate(found):
                f["id"] = f"p{page.number}-{n}"
            out.extend(found[:400])
    finally:
        doc.close()
    return out


def text_spot(target: dict[str, Any], size: float) -> tuple[float, float]:
    """Where text written into a blank starts: (x, baseline)."""
    x0, y0, x1, y1 = target["rect"]
    if target.get("kind") == "box" and y1 - y0 > size * 2.2:
        return x0 + 3, y0 + size + 3  # a big box: start at the top, like handwriting
    if target.get("kind") == "box":
        return x0 + 3, (y0 + y1) / 2 + size * 0.35
    return x0 + 2, y1 - max(1.5, (y1 - y0) * 0.12)


# ------------------------------------------------------------------ drawing


def draw_mark(page: pymupdf.Page, rect: pymupdf.Rect, mark: str, rgb: tuple[float, float, float]) -> list[float]:
    s = min(rect.width, rect.height)
    width = max(0.8, s * 0.11)
    shape = page.new_shape()
    if mark == "cross":
        inset = s * 0.18
        shape.draw_line((rect.x0 + inset, rect.y0 + inset), (rect.x1 - inset, rect.y1 - inset))
        shape.draw_line((rect.x0 + inset, rect.y1 - inset), (rect.x1 - inset, rect.y0 + inset))
        shape.finish(color=rgb, width=width, lineCap=1)
    elif mark == "dot":
        c = pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        shape.draw_circle(c, s * 0.28)
        shape.finish(color=rgb, fill=rgb, width=0)
    elif mark == "circle":
        shape.draw_oval(rect + (width, width, -width, -width))
        shape.finish(color=rgb, width=max(0.9, min(1.6, width * 0.6)))
    elif mark == "strike":
        y = (rect.y0 + rect.y1) / 2
        shape.draw_line((rect.x0, y), (rect.x1, y))
        shape.finish(color=rgb, width=max(0.8, min(1.4, rect.height * 0.08)))
    else:  # check
        pts = [(0.14, 0.55), (0.40, 0.80), (0.88, 0.18)]
        shape.draw_polyline([pymupdf.Point(rect.x0 + rect.width * a, rect.y0 + rect.height * b) for a, b in pts])
        shape.finish(color=rgb, width=width, closePath=False, lineCap=1, lineJoin=1)
    shape.commit(overlay=True)
    return [round(v, 2) for v in rect]


def draw_comb(page: pymupdf.Page, rect: pymupdf.Rect, text: str, cells: int, rgb: tuple[float, float, float],
              size: float | None = None) -> list[float]:
    """One character centred in each of ``cells`` equal boxes."""
    cells = max(1, cells)
    cw = rect.width / cells
    size = float(size or max(6.0, min(rect.height * 0.62, cw * 0.95)))
    font = pymupdf.Font("helv")
    writer = pymupdf.TextWriter(page.rect, color=rgb)
    y = rect.y0 + rect.height / 2 + size * 0.35
    for i, ch in enumerate(text[:cells]):
        if ch.isspace():
            continue
        x = rect.x0 + cw * i + (cw - font.text_length(ch, fontsize=size)) / 2
        writer.append(pymupdf.Point(x, y), ch, font=font, fontsize=size)
    writer.write_text(page)
    return [round(v, 2) for v in rect]


# ------------------------------------------------------------------ "my details"

PROFILE_KEYS = (
    "full_name", "first_name", "last_name", "initials", "date_of_birth", "place_of_birth", "nationality",
    "street", "house_number", "address", "postcode", "city", "country", "email", "phone",
    "iban", "bic", "company_name", "kvk", "vat_number", "job_title", "website",
)

# longest phrase wins, so "company name" beats "name"
SYNONYMS: dict[str, tuple[str, ...]] = {
    "full_name": ("naam", "name", "full name", "volledige naam", "uw naam", "your name", "naam aanvrager",
                  "applicant name", "naam en voorletters", "ondergetekende", "contactpersoon", "contact person",
                  "namens", "signed by", "naam ondertekenaar", "name of applicant"),
    "first_name": ("voornaam", "voornamen", "first name", "given name", "given names", "forename", "roepnaam"),
    "last_name": ("achternaam", "last name", "surname", "family name", "geslachtsnaam", "familienaam"),
    "initials": ("voorletters", "initials", "paraaf"),
    "date_of_birth": ("geboortedatum", "date of birth", "birth date", "dob", "geb datum", "geboren op", "born on"),
    "place_of_birth": ("geboorteplaats", "place of birth", "birthplace", "geboren te"),
    "nationality": ("nationaliteit", "nationality"),
    "street": ("straat", "straatnaam", "street", "street name"),
    "house_number": ("huisnummer", "house number", "nr", "no", "huisnr"),
    "address": ("adres", "address", "woonadres", "home address", "street and number", "straat en huisnummer",
                "postal address", "postadres", "residential address", "vestigingsadres", "bezoekadres"),
    "postcode": ("postcode", "postal code", "zip", "zip code", "post code"),
    "city": ("woonplaats", "plaats", "city", "town", "place", "vestigingsplaats", "stad", "place of residence"),
    "country": ("land", "country", "country of residence"),
    "email": ("email", "e-mail", "e mail", "emailadres", "e-mailadres", "email address", "e-mail address"),
    "phone": ("telefoon", "telefoonnummer", "phone", "telephone", "phone number", "mobiel", "mobile",
              "tel", "telnr", "mobile number", "mobiel nummer", "gsm"),
    "iban": ("iban", "rekeningnummer", "bankrekening", "bank account", "account number", "iban nummer",
             "bankrekeningnummer"),
    "bic": ("bic", "swift", "bic code", "swift code"),
    "company_name": ("bedrijfsnaam", "company", "company name", "organisatie", "organisation", "organization",
                     "handelsnaam", "trade name", "naam bedrijf", "naam organisatie", "firma", "employer",
                     "werkgever", "statutaire naam"),
    "kvk": ("kvk", "kvk nummer", "kvk-nummer", "kamer van koophandel", "chamber of commerce",
            "coc number", "kvknummer", "registration number"),
    "vat_number": ("btw", "btw nummer", "btw-nummer", "btw-id", "btw id", "vat", "vat number", "vat id",
                   "omzetbelastingnummer", "btw-identificatienummer", "tax number"),
    "job_title": ("functie", "job title", "position", "title", "beroep", "occupation"),
    "website": ("website", "web site", "url", "internetadres"),
}
DATE_WORDS = ("datum", "date", "dagtekening", "datum ondertekening", "date signed", "date of signature")
NOT_TODAY = ("geboorte", "birth", "geboren", "vervaldatum", "expiry", "einddatum", "start", "ingangs", "begin")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def profile_value(profile: dict[str, Any], key: str) -> str:
    p = {k: str(v).strip() for k, v in (profile or {}).items() if isinstance(v, (str, int, float)) and str(v).strip()}
    if key in p:
        return p[key]
    if key == "full_name" and (p.get("first_name") or p.get("last_name")):
        return " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)
    if key == "address" and p.get("street"):
        return " ".join(x for x in (p.get("street"), p.get("house_number")) if x)
    if key == "initials" and p.get("first_name"):
        return "".join(f"{n[0].upper()}." for n in p["first_name"].split() if n)
    return ""


def match_label(label: str) -> str | None:
    """The profile key a field label asks for, or "today" for a date field, or None."""
    n = _norm(label)
    if not n or len(n) > 60:
        return None
    best: tuple[int, str] | None = None
    for key, words in SYNONYMS.items():
        for w in {_norm(x) for x in words}:
            if n == w or re.search(rf"(^| ){re.escape(w)}( |$)", n):
                score = len(w) * (2 if n == w else 1)
                if best is None or score > best[0]:
                    best = (score, key)
    if any(n == w or n.startswith(w + " ") or n.endswith(" " + w) for w in DATE_WORDS) \
            and not any(x in n for x in NOT_TODAY):
        if best is None or best[0] < len("datum") * 2:
            return "today"
    return best[1] if best else None


def value_for(label: str, profile: dict[str, Any], date_format: str = "%d-%m-%Y") -> tuple[str | None, str]:
    """(profile key, value) for a label; the value is empty when the profile doesn't have it."""
    key = match_label(label)
    if key is None:
        extra = {_norm(str(e.get("label", ""))): str(e.get("value", "")) for e in (profile or {}).get("extra") or []
                 if isinstance(e, dict)}
        n = _norm(label)
        if n and n in extra and extra[n].strip():
            return "extra", extra[n].strip()
        return None, ""
    if key == "today":
        return key, date.today().strftime(date_format)
    return key, profile_value(profile, key)
