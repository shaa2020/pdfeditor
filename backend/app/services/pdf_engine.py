"""PDF processing engine built on PyMuPDF.

The engine has a single responsibility: turn a list of *change specifications*
into a new PDF while preserving everything that was not explicitly targeted.

Two editing approaches are implemented:

* ``native``  - the original glyphs are removed with a redaction that touches
  text only (images and vector graphics are kept), then the replacement text
  is inserted at the original baseline with matching size/colour.
* ``overlay`` - the original content is covered by a rectangle filled with the
  sampled background colour and the replacement text is drawn on top. Used for
  scanned pages (OCR) or when native replacement would disturb other content.

After each page is edited the engine verifies that every word *outside* the
edited areas is still present and unchanged. If verification fails for a
native edit the page is restored and re-done in overlay mode; if that also
fails the change is flagged for manual review. Nothing is changed silently.

Single-document editing and bulk editing both go through ``apply_changes``.
"""

from __future__ import annotations

import io
import re
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import pymupdf

# --------------------------------------------------------------------------------------
# Data structures
# --------------------------------------------------------------------------------------


@dataclass
class CharInfo:
    c: str
    bbox: tuple[float, float, float, float]
    origin: tuple[float, float]
    style: int  # index into Line.styles


@dataclass
class TextStyle:
    font: str
    size: float
    color: int
    flags: int
    ascender: float = 0.9
    descender: float = -0.2

    @property
    def bold(self) -> bool:
        return bool(self.flags & 16) or "bold" in self.font.lower() or "black" in self.font.lower()

    @property
    def italic(self) -> bool:
        lower = self.font.lower()
        return bool(self.flags & 2) or "italic" in lower or "oblique" in lower

    @property
    def serif(self) -> bool:
        lower = self.font.lower()
        if any(k in lower for k in ("times", "serif", "georgia", "garamond", "cambria", "roman")):
            return "sans" not in lower
        return bool(self.flags & 4) and "sans" not in lower and "arial" not in lower and "helv" not in lower

    @property
    def mono(self) -> bool:
        lower = self.font.lower()
        return bool(self.flags & 8) or "courier" in lower or "mono" in lower

    def to_dict(self) -> dict[str, Any]:
        return {"font": self.font, "size": round(self.size, 3), "color": self.color, "flags": self.flags}


@dataclass
class Line:
    page: int
    chars: list[CharInfo]
    styles: list[TextStyle]
    source: str = "text"  # "text" | "ocr"
    confidence: float | None = None

    @property
    def text(self) -> str:
        return "".join(ch.c for ch in self.chars)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return _union([c.bbox for c in self.chars if not c.c.isspace()] or [c.bbox for c in self.chars])


@dataclass
class Match:
    page: int
    rect: list[float]
    text: str
    context: str
    style: dict[str, Any]
    origin: list[float]
    min_x: float
    max_x: float
    line_text: str
    line_bbox: list[float]
    is_partial_word: bool = False
    mixed_styles: bool = False
    numeric: bool = False
    at_segment_end: bool = False
    source: str = "text"
    confidence: float | None = None
    align: str = "auto"  # left | right | center, detected from the column the text sits in

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ChangeResult:
    id: str
    applied: bool
    mode_used: str | None = None
    font_used: str | None = None
    font_substituted: bool = False
    final_size: float | None = None
    inserted_rect: list[float] | None = None
    verified: bool = True
    overflow: bool = False
    requires_review: bool = False
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PageAnalysis:
    number: int
    width: float
    height: float
    rotation: int
    char_count: int
    image_coverage: float
    is_scanned: bool


@dataclass
class DocumentAnalysis:
    page_count: int
    pages: list[PageAnalysis]
    is_scanned: bool
    needs_ocr: bool
    is_encrypted: bool
    has_javascript: bool
    fonts: list[str]
    metadata: dict[str, Any]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PDFValidationError(ValueError):
    """Raised when a file is not a valid / acceptable PDF."""


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------

AMOUNT_RE = re.compile(r"^[\s€$£]*[-+]?\(?\d{1,3}([.,\s]?\d{3})*([.,]\d{1,2})?\)?[\s€$£%]*$")


def _union(rects: Iterable[Iterable[float]]) -> tuple[float, float, float, float]:
    rects = list(rects)
    if not rects:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _intersects(a: Iterable[float], b: Iterable[float], pad: float = 0.0) -> bool:
    a = list(a)
    b = list(b)
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def int_to_rgb(color: int) -> tuple[float, float, float]:
    return (((color >> 16) & 255) / 255.0, ((color >> 8) & 255) / 255.0, (color & 255) / 255.0)


def is_numeric_text(text: str) -> bool:
    return bool(text.strip()) and bool(AMOUNT_RE.match(text.strip()))


def open_pdf(data: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # pragma: no cover - depends on MuPDF error types
        raise PDFValidationError(f"The file could not be opened as a PDF: {exc}") from exc
    if not doc.is_pdf:
        raise PDFValidationError("The file is not a PDF document.")
    return doc


# --------------------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------------------


def detect_javascript(doc: pymupdf.Document) -> bool:
    try:
        for xref in range(1, doc.xref_length()):
            obj = doc.xref_object(xref, compressed=False) or ""
            if "/JavaScript" in obj or "/JS " in obj or "/JS(" in obj or "/JS<" in obj or "/Launch" in obj:
                return True
    except Exception:
        return False
    return False


def analyse_pdf(data: bytes) -> DocumentAnalysis:
    """Inspect a PDF: page geometry, text presence, scan detection, fonts, risks."""
    if not data.startswith(b"%PDF-") and b"%PDF-" not in data[:1024]:
        raise PDFValidationError("The file does not have a PDF header.")
    doc = open_pdf(data)
    warnings: list[str] = []
    is_encrypted = bool(doc.needs_pass)
    if is_encrypted:
        doc.close()
        return DocumentAnalysis(0, [], False, False, True, False, [], {}, ["The PDF is password protected."])

    pages: list[PageAnalysis] = []
    fonts: set[str] = set()
    for page in doc:
        text = page.get_text("text") or ""
        char_count = len(re.sub(r"\s", "", text))
        area = abs(page.rect) or 1.0
        covered = 0.0
        try:
            for info in page.get_image_info():
                bbox = pymupdf.Rect(info["bbox"]) & page.rect
                if not bbox.is_empty:
                    covered += abs(bbox)
        except Exception:
            pass
        coverage = min(1.0, covered / area)
        scanned = char_count < 25 and coverage > 0.35
        pages.append(
            PageAnalysis(
                number=page.number,
                width=round(page.rect.width, 2),
                height=round(page.rect.height, 2),
                rotation=page.rotation,
                char_count=char_count,
                image_coverage=round(coverage, 3),
                is_scanned=scanned,
            )
        )
        for f in page.get_fonts():
            fonts.add(f[3])

    scanned_pages = sum(1 for p in pages if p.is_scanned)
    empty_pages = sum(1 for p in pages if p.char_count == 0)
    is_scanned = bool(pages) and scanned_pages >= max(1, len(pages) / 2)
    needs_ocr = scanned_pages > 0 or (bool(pages) and empty_pages == len(pages))
    if is_scanned:
        warnings.append("This document appears to be scanned (images instead of selectable text). OCR is required.")
    elif scanned_pages:
        warnings.append(f"{scanned_pages} page(s) appear to be scanned and need OCR.")
    has_js = detect_javascript(doc)
    if has_js:
        warnings.append("The PDF contains JavaScript or launch actions.")
    meta = {k: v for k, v in (doc.metadata or {}).items() if v}
    doc.close()
    return DocumentAnalysis(
        page_count=len(pages),
        pages=pages,
        is_scanned=is_scanned,
        needs_ocr=needs_ocr,
        is_encrypted=False,
        has_javascript=has_js,
        fonts=sorted(fonts),
        metadata=meta,
        warnings=warnings,
    )


# --------------------------------------------------------------------------------------
# Text extraction into "visual lines"
# --------------------------------------------------------------------------------------


def _raw_lines(page: pymupdf.Page) -> list[Line]:
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES)
    lines: list[Line] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for ln in block.get("lines", []):
            if abs(ln.get("dir", (1, 0))[1]) > 0.01:  # skip rotated / vertical text
                continue
            styles: list[TextStyle] = []
            chars: list[CharInfo] = []
            for span in ln.get("spans", []):
                style = TextStyle(
                    font=span.get("font", ""),
                    size=float(span.get("size", 10)),
                    color=int(span.get("color", 0)),
                    flags=int(span.get("flags", 0)),
                    ascender=float(span.get("ascender", 0.9)),
                    descender=float(span.get("descender", -0.2)),
                )
                styles.append(style)
                idx = len(styles) - 1
                for ch in span.get("chars", []):
                    chars.append(CharInfo(ch["c"], tuple(ch["bbox"]), tuple(ch["origin"]), idx))
            if chars:
                lines.append(Line(page=page.number, chars=chars, styles=styles))
    return lines


def merge_visual_lines(lines: list[Line]) -> list[Line]:
    """Join fragments that sit on the same baseline and are close together.

    Many PDF generators emit each word (or even glyph run) as a separate line
    object. Merging them lets a search for "ABC Company B.V." succeed while still
    keeping separate table columns apart.
    """
    if not lines:
        return []
    items = sorted(lines, key=lambda ln: (round(ln.chars[0].origin[1], 1), ln.chars[0].bbox[0]))
    groups: list[list[Line]] = []
    for ln in items:
        base = ln.chars[0].origin[1]
        size = ln.styles[0].size if ln.styles else 10
        for grp in groups:
            g_base = grp[0].chars[0].origin[1]
            if abs(g_base - base) <= max(1.0, 0.25 * size):
                grp.append(ln)
                break
        else:
            groups.append([ln])

    merged: list[Line] = []
    for grp in groups:
        grp.sort(key=lambda ln: ln.bbox[0])
        current: Line | None = None
        for ln in grp:
            if current is None:
                current = Line(page=ln.page, chars=list(ln.chars), styles=list(ln.styles), source=ln.source,
                               confidence=ln.confidence)
                continue
            size = max(s.size for s in current.styles) if current.styles else 10
            gap = ln.bbox[0] - current.bbox[2]
            if gap > 2.5 * size:  # different column
                merged.append(current)
                current = Line(page=ln.page, chars=list(ln.chars), styles=list(ln.styles), source=ln.source,
                               confidence=ln.confidence)
                continue
            offset = len(current.styles)
            if gap > 0.15 * size and not current.text.endswith(" ") and not ln.text.startswith(" "):
                last = current.chars[-1]
                current.chars.append(
                    CharInfo(" ", (last.bbox[2], last.bbox[1], ln.bbox[0], last.bbox[3]),
                             (last.bbox[2], last.origin[1]), last.style)
                )
            current.styles.extend(ln.styles)
            current.chars.extend(CharInfo(c.c, c.bbox, c.origin, c.style + offset) for c in ln.chars)
        if current is not None:
            merged.append(current)
    merged.sort(key=lambda ln: (round(ln.bbox[1], 0), ln.bbox[0]))
    return merged


_DESCENDERS = set("gjpqy,;()[]{}|/")
_TALL = set("bdfhklt0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ€$%&#@!?'\"")


def _ocr_font_size(text: str, height: float) -> float:
    """Estimate the font size from an OCR word box using the glyph shapes it contains.

    Tesseract boxes are tight around the ink, so their height depends on the
    letters: x-height only (~0.52 em), capitals/digits/ascenders (~0.73 em),
    plus descenders (~0.93 em).
    """
    has_desc = any(c in _DESCENDERS for c in text)
    has_tall = any(c in _TALL for c in text)
    ratio = 0.93 if (has_desc and has_tall) else 0.75 if has_desc else 0.73 if has_tall else 0.52
    return height / ratio


def ocr_words_to_lines(page_no: int, words: list[dict[str, Any]]) -> list[Line]:
    """Convert OCR words ({text, bbox, conf, line_key}) into Line objects."""
    by_line: dict[Any, list[dict[str, Any]]] = {}
    for w in words:
        by_line.setdefault(w["line_key"], []).append(w)
    # split tesseract lines at large horizontal gaps (separate columns)
    segments: list[list[dict[str, Any]]] = []
    for _, ws in by_line.items():
        ws.sort(key=lambda w: w["bbox"][0])
        seg = [ws[0]]
        for prev, cur in zip(ws, ws[1:]):
            h = max(prev["bbox"][3] - prev["bbox"][1], 4)
            if cur["bbox"][0] - prev["bbox"][2] > 2.5 * h:
                segments.append(seg)
                seg = []
            seg.append(cur)
        segments.append(seg)
    lines: list[Line] = []
    for ws in segments:
        sizes = sorted(_ocr_font_size(w["text"], w["bbox"][3] - w["bbox"][1]) for w in ws)
        size = max(6.0, sizes[len(sizes) // 2])
        style = TextStyle(font="Helvetica", size=size, color=0, flags=0)
        chars: list[CharInfo] = []
        for i, w in enumerate(ws):
            x0, y0, x1, y1 = w["bbox"]
            txt = w["text"]
            baseline = y1 - (y1 - y0) * (0.18 if any(c in _DESCENDERS for c in txt) else 0.0)
            # Spread the word box over its characters by real glyph widths, so a
            # match that ends before a narrow "," or "." still covers whole glyphs.
            widths = [max(pymupdf.get_text_length(c, fontname="helv", fontsize=10), 1.0) for c in txt]
            scale = (x1 - x0) / sum(widths)
            cx = x0
            for c, cw in zip(txt, widths):
                cb = (cx, y0, cx + cw * scale, y1)
                chars.append(CharInfo(c, cb, (cb[0], baseline), 0))
                cx += cw * scale
            if i < len(ws) - 1:
                nx0 = ws[i + 1]["bbox"][0]
                chars.append(CharInfo(" ", (x1, y0, nx0, y1), (x1, baseline), 0))
        confs = [w["conf"] for w in ws if w.get("conf") is not None and w["conf"] >= 0]
        lines.append(
            Line(page=page_no, chars=chars, styles=[style], source="ocr",
                 confidence=round(sum(confs) / len(confs), 1) if confs else None)
        )
    lines.sort(key=lambda ln: (round(ln.bbox[1], 0), ln.bbox[0]))
    return lines


def extract_lines(doc: pymupdf.Document, ocr: dict[int, list[dict[str, Any]]] | None = None) -> list[Line]:
    """Return visual lines for every page. OCR words are used for pages without text."""
    result: list[Line] = []
    for page in doc:
        lines = merge_visual_lines(_raw_lines(page))
        if not lines and ocr and page.number in ocr:
            lines = ocr_words_to_lines(page.number, ocr[page.number])
        result.extend(lines)
    return result


def lines_as_dicts(lines: list[Line]) -> list[dict[str, Any]]:
    out = []
    for i, ln in enumerate(lines):
        style = ln.styles[ln.chars[0].style] if ln.chars and ln.styles else None
        out.append(
            {
                "index": i,
                "page": ln.page,
                "text": ln.text.strip(),
                "bbox": [round(v, 2) for v in ln.bbox],
                "style": style.to_dict() if style else None,
                "source": ln.source,
                "confidence": ln.confidence,
            }
        )
    return out


# --------------------------------------------------------------------------------------
# Searching
# --------------------------------------------------------------------------------------


def build_pattern(find: str, case_sensitive: bool = False, whole_word: bool = False) -> re.Pattern[str]:
    parts = [re.escape(p) for p in find.strip().split()]
    body = r"\s+".join(parts) if parts else re.escape(find)
    if whole_word:
        body = rf"(?<![\w]){body}(?![\w])"
    return re.compile(body, 0 if case_sensitive else re.IGNORECASE)


def line_segments(line: Line) -> list[tuple[int, int]]:
    """Split a visual line into runs separated by wide gaps (table columns).

    Returns (start, end) character ranges; ordinary word spaces do not split.
    """
    size = max((s.size for s in line.styles), default=10.0)
    gap_limit = 0.9 * size
    segments: list[tuple[int, int]] = []
    start = None
    last_visible = None
    for i, ch in enumerate(line.chars):
        if ch.c.isspace():
            continue
        if start is None:
            start = i
        elif last_visible is not None and ch.bbox[0] - line.chars[last_visible].bbox[2] > gap_limit:
            segments.append((start, last_visible + 1))
            start = i
        last_visible = i
    if start is not None and last_visible is not None:
        segments.append((start, last_visible + 1))
    return segments


def _segment_rects(lines: list[Line]) -> list[tuple[float, float, float, float]]:
    rects = []
    for ln in lines:
        for a, b in line_segments(ln):
            vis = [c.bbox for c in ln.chars[a:b] if not c.c.isspace()]
            if vis:
                rects.append(_union(vis))
    return rects


def detect_alignment(rect: Iterable[float], page_lines: list[Line] | None, tol: float = 1.0) -> str:
    """Guess how text in ``rect`` is aligned by looking for other rows in the same column.

    A value whose right edge lines up with values on other rows (but whose left
    edge does not) sits in a right-aligned column, and so on. Returns "auto"
    when nothing lines up.
    """
    r = list(rect)
    votes = {"left": 0, "right": 0, "center": 0}
    for o in _segment_rects(page_lines or []):
        if abs(o[1] - r[1]) < 1.0 and abs(o[3] - r[3]) < 1.0:
            continue  # same row
        same_l, same_r = abs(o[0] - r[0]) < tol, abs(o[2] - r[2]) < tol
        same_c = abs((o[0] + o[2]) / 2 - (r[0] + r[2]) / 2) < tol
        if same_l and same_r:
            continue  # identical width: tells nothing
        if same_r:
            votes["right"] += 1
        elif same_l:
            votes["left"] += 1
        elif same_c:
            votes["center"] += 1
    best = max(votes, key=lambda k: votes[k])
    return best if votes[best] else "auto"


def _match_from_span(line: Line, start: int, end: int, page_width: float,
                     page_lines: list[Line] | None = None) -> Match:
    chars = line.chars[start:end]
    visible = [c for c in chars if not c.c.isspace()] or chars
    rect = _union(c.bbox for c in visible)
    first = visible[0]
    style = line.styles[first.style] if line.styles else TextStyle("Helvetica", 10, 0, 0)
    style_ids = {c.style for c in visible}
    mixed = len({(line.styles[i].font, round(line.styles[i].size, 1)) for i in style_ids}) > 1 if line.styles else False

    prev_char = line.chars[start - 1].c if start > 0 else ""
    next_char = line.chars[end].c if end < len(line.chars) else ""
    partial = (prev_char.isalnum() and visible[0].c.isalnum()) or (next_char.isalnum() and visible[-1].c.isalnum())

    # horizontal room available for replacement text
    left_neighbors = [c for c in line.chars[:start] if not c.c.isspace()]
    right_neighbors = [c for c in line.chars[end:] if not c.c.isspace()]
    min_x = left_neighbors[-1].bbox[2] + 1 if left_neighbors else 18.0
    max_x = right_neighbors[0].bbox[0] - 1 if right_neighbors else page_width - 18.0
    # other text in the same vertical band (e.g. a separate column) also limits the room
    for other in page_lines or []:
        if other is line:
            continue
        ob = other.bbox
        if ob[3] <= rect[1] + 0.5 or ob[1] >= rect[3] - 0.5:
            continue
        if ob[0] >= rect[2] - 0.5:
            max_x = min(max_x, ob[0] - 2)
        elif ob[2] <= rect[0] + 0.5:
            min_x = max(min_x, ob[2] + 2)
    text = "".join(c.c for c in chars)
    ctx_start = max(0, start - 30)
    ctx_end = min(len(line.chars), end + 30)
    context = line.text[ctx_start:start] + "[[" + text + "]]" + line.text[end:ctx_end]
    return Match(
        page=line.page,
        rect=[round(v, 3) for v in rect],
        text=text,
        context=context.strip(),
        style=style.to_dict(),
        origin=[round(first.origin[0], 3), round(first.origin[1], 3)],
        min_x=round(min_x, 2),
        max_x=round(max_x, 2),
        line_text=line.text.strip(),
        line_bbox=[round(v, 2) for v in line.bbox],
        is_partial_word=partial,
        mixed_styles=mixed,
        numeric=is_numeric_text(text),
        at_segment_end=not right_neighbors,
        source=line.source,
        confidence=line.confidence,
        align=_match_align(line, start, end, rect, page_lines),
    )


def _match_align(line: Line, start: int, end: int, rect, page_lines: list[Line] | None) -> str:
    """Alignment of the column a match sits in, judged on the whole cell it belongs to."""
    for a, b in line_segments(line):
        if a <= start < b or a < end <= b:
            vis = [c.bbox for c in line.chars[a:b] if not c.c.isspace()]
            covers = a >= start and b <= end  # the match is the whole cell
            align = detect_alignment(_union(vis), page_lines) if vis else "auto"
            if align == "right" and not covers and end < b:
                return "auto"  # text after the match keeps its place only if we anchor left
            if align == "left" and not covers and start > a:
                return "auto"
            return align
    return "auto"


def find_matches(
    doc: pymupdf.Document,
    find: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    lines: list[Line] | None = None,
) -> list[Match]:
    if not find or not find.strip():
        return []
    pattern = build_pattern(find, case_sensitive, whole_word)
    lines = lines if lines is not None else extract_lines(doc)
    widths = {p.number: p.rect.width for p in doc}
    by_page: dict[int, list[Line]] = {}
    for line in lines:
        by_page.setdefault(line.page, []).append(line)
    matches: list[Match] = []
    for line in lines:
        for m in pattern.finditer(line.text):
            if m.end() <= m.start():
                continue
            matches.append(_match_from_span(line, m.start(), m.end(), widths.get(line.page, 595),
                                            by_page.get(line.page)))
    return matches


COLUMN_SEP = "   "  # how columns of a selection are shown/edited as text
_COLUMN_SPLIT = re.compile(r"\t+| {2,}")


def selection_parts(doc: pymupdf.Document, page_no: int, rect: list[float],
                    lines: list[Line] | None = None) -> list[list[dict[str, Any]]]:
    """Text inside a selected rectangle as rows of cells, each with its own position and style.

    Rows are visual lines; cells are runs separated by wide gaps (table columns).
    Only characters whose centre lies in the rectangle are included.
    """
    r = pymupdf.Rect(rect)
    lines = lines if lines is not None else extract_lines(doc)
    page_lines = [ln for ln in lines if ln.page == page_no]
    cells: list[dict[str, Any]] = []
    for ln in page_lines:
        for a, b in line_segments(ln):
            inside = [i for i in range(a, b) if r.contains(pymupdf.Point(
                (ln.chars[i].bbox[0] + ln.chars[i].bbox[2]) / 2, (ln.chars[i].bbox[1] + ln.chars[i].bbox[3]) / 2))]
            if not inside:
                continue
            i0, i1 = inside[0], inside[-1] + 1
            chars = ln.chars[i0:i1]
            vis = [c for c in chars if not c.c.isspace()]
            if not vis:
                continue
            style = ln.styles[vis[0].style] if ln.styles else TextStyle("Helvetica", 10, 0, 0)
            cell_rect = _union(c.bbox for c in vis)
            whole = i0 == a and i1 == b
            cells.append({
                "text": "".join(c.c for c in chars).strip(),
                "rect": [round(v, 3) for v in cell_rect],
                "origin": [round(vis[0].origin[0], 3), round(vis[0].origin[1], 3)],
                "style": style.to_dict(),
                "align": detect_alignment(cell_rect, page_lines) if whole else "left",
                "numeric": is_numeric_text("".join(c.c for c in chars)),
                "source": ln.source,
            })
    # group cells into rows by baseline
    rows: list[list[dict[str, Any]]] = []
    for cell in sorted(cells, key=lambda c: (c["origin"][1], c["rect"][0])):
        size = cell["style"]["size"]
        for row in rows:
            if abs(row[0]["origin"][1] - cell["origin"][1]) <= max(1.0, 0.25 * size):
                row.append(cell)
                break
        else:
            rows.append([cell])
    for row in rows:
        row.sort(key=lambda c: c["rect"][0])
    rows.sort(key=lambda row: row[0]["origin"][1])
    return rows


def selection_text(rows: list[list[dict[str, Any]]]) -> str:
    return "\n".join(COLUMN_SEP.join(c["text"] for c in row) for row in rows)


def text_in_rect(doc: pymupdf.Document, page_no: int, rect: list[float],
                 lines: list[Line] | None = None) -> dict[str, Any]:
    """Return text and style information found inside a manually selected rectangle."""
    page = doc[page_no]
    r = pymupdf.Rect(rect)
    lines = lines if lines is not None else extract_lines(doc)
    selected: list[CharInfo] = []
    style: TextStyle | None = None
    for ln in lines:
        if ln.page != page_no:
            continue
        for ch in ln.chars:
            cx = (ch.bbox[0] + ch.bbox[2]) / 2
            cy = (ch.bbox[1] + ch.bbox[3]) / 2
            if r.contains(pymupdf.Point(cx, cy)):
                selected.append(ch)
                if style is None and not ch.c.isspace() and ln.styles:
                    style = ln.styles[ch.style]
    text = "".join(c.c for c in selected).strip()
    if not text:
        text = page.get_textbox(r).strip()
    visible = [c for c in selected if not c.c.isspace()]
    tight = list(_union(c.bbox for c in visible)) if visible else list(r)
    origin = [visible[0].origin[0], visible[0].origin[1]] if visible else [r.x0, r.y1 - r.height * 0.2]
    if style is None:
        style = TextStyle("Helvetica", max(6.0, min(14.0, r.height * 0.75)), 0, 0)
    rows = selection_parts(doc, page_no, rect, lines) if visible else []
    return {
        "text": selection_text(rows) if rows else text,
        "rect": [round(v, 3) for v in tight],
        "origin": [round(v, 3) for v in origin],
        "style": style.to_dict(),
        "has_text": bool(visible),
        "rows": rows,
    }


# --------------------------------------------------------------------------------------
# Change helpers
# --------------------------------------------------------------------------------------


def new_change_id() -> str:
    return uuid.uuid4().hex[:12]


def change_from_match(match: Match, new_text: str, *, source: str, **extra: Any) -> dict[str, Any]:
    warnings: list[str] = []
    if match.is_partial_word:
        warnings.append("Match is part of a larger word.")
    if match.mixed_styles:
        warnings.append("Match spans text with different fonts or sizes.")
    if match.source == "ocr":
        conf = f" (confidence {match.confidence:.0f}%)" if match.confidence is not None else ""
        warnings.append(f"Text was recognised with OCR{conf}; please verify.")
    change = {
        "id": new_change_id(),
        "page": match.page,
        "rect": match.rect,
        "original_text": match.text,
        "new_text": new_text,
        "mode": "overlay" if match.source == "ocr" else "auto",
        "align": match.align or "auto",
        "font_size": None,
        "dx": 0.0,
        "dy": 0.0,
        "style": match.style,
        "origin": match.origin,
        "min_x": match.min_x,
        "max_x": match.max_x,
        "numeric": match.numeric,
        "at_segment_end": match.at_segment_end,
        "context": match.context,
        "source": source,
        "ocr": match.source == "ocr",
        "confidence": match.confidence,
        "status": "pending",
        "warnings": warnings,
        "needs_review": bool(warnings),
    }
    change.update(extra)
    return change


# --------------------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------------------

_BASE14 = {
    # (serif, mono, bold, italic) -> base14 code
    (False, False, False, False): "helv",
    (False, False, True, False): "hebo",
    (False, False, False, True): "heit",
    (False, False, True, True): "hebi",
    (True, False, False, False): "tiro",
    (True, False, True, False): "tibo",
    (True, False, False, True): "tiit",
    (True, False, True, True): "tibi",
    (False, True, False, False): "cour",
    (False, True, True, False): "cobo",
    (False, True, False, True): "coit",
    (False, True, True, True): "cobi",
}


def _style_from_dict(d: dict[str, Any] | None) -> TextStyle:
    d = d or {}
    return TextStyle(font=d.get("font", "Helvetica"), size=float(d.get("size", 10)),
                     color=int(d.get("color", 0)), flags=int(d.get("flags", 0)))


def _base14_for(style: TextStyle) -> str:
    return _BASE14[(style.serif and not style.mono, style.mono, style.bold, style.italic)]


_FAMILIES = {
    "helv": ("helvetica", "arial", "nimbussans", "liberationsans", "arimo", "swiss"),
    "tiro": ("times", "nimbusroman", "liberationserif", "tinos"),
    "cour": ("courier", "nimbusmono", "liberationmono", "cousine"),
}


def _same_family(original: str, base14: str) -> bool:
    name = re.sub(r"[^a-z]", "", original.split("+", 1)[-1].lower())
    family = {"he": "helv", "ti": "tiro", "co": "cour"}[base14[:2]]
    return any(name.startswith(k) for k in _FAMILIES[family])


def _supports_latin(text: str) -> bool:
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


# Full fonts installed on the server, used when an embedded (subset) font lacks a
# character the user typed. Metric-compatible open fonts stand in for common
# commercial ones (same character widths, so nothing shifts).
FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts"]
_FONT_ALIASES = {
    "arial": "liberationsans", "arialmt": "liberationsans", "helvetica": "liberationsans",
    "helveticaneue": "liberationsans", "arimo": "liberationsans", "nimbussans": "liberationsans",
    "timesnewroman": "liberationserif", "timesnewromanpsmt": "liberationserif", "times": "liberationserif",
    "timesroman": "liberationserif", "timesnewromanps": "liberationserif",
    "tinos": "liberationserif", "couriernew": "liberationmono", "couriernewpsmt": "liberationmono",
    "courier": "liberationmono", "cousine": "liberationmono", "calibri": "carlito", "cambria": "caladea",
    "verdana": "dejavusans", "tahoma": "dejavusans", "segoeui": "opensans", "georgia": "dejavuserif",
}
_METRIC_COMPATIBLE = {"liberationsans", "liberationserif", "liberationmono", "carlito", "caladea"}
_STYLE_WORDS = {"regular": "", "book": "", "roman": "", "normal": "", "bold": "b", "italic": "i",
                "oblique": "i", "bolditalic": "bi", "boldoblique": "bi"}
_font_index: dict[tuple[str, str], str] | None = None


def _norm_font_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.split("+", 1)[-1].lower())


def _system_fonts() -> dict[tuple[str, str], str]:
    """{(family, style): path} for installed .ttf/.otf files, keyed by normalised file name."""
    global _font_index
    if _font_index is None:
        import os

        index: dict[tuple[str, str], str] = {}
        for root_dir in FONT_DIRS:
            for root, _, files in os.walk(root_dir):
                for fn in files:
                    if not fn.lower().endswith((".ttf", ".otf")):
                        continue
                    stem = fn.rsplit(".", 1)[0]
                    family, _, style = stem.partition("-")
                    style_key = _STYLE_WORDS.get(_norm_font_name(style or "regular"))
                    if style_key is None:
                        continue
                    index.setdefault((_norm_font_name(family), style_key), os.path.join(root, fn))
        _font_index = index
    return _font_index


def _split_style(name: str) -> tuple[str, str]:
    """('ArialMT-BoldItalic') -> ('arialmt', 'bi'); style words inside the name are stripped."""
    n = _norm_font_name(name)
    style = ""
    changed = True
    while changed:
        changed = False
        for word, key in (("psmt", ""), ("mt", ""), ("bolditalic", "bi"), ("boldoblique", "bi"), ("bold", "b"),
                          ("italic", "i"), ("oblique", "i"), ("regular", "")):
            if n.endswith(word) and len(n) > len(word) + 2:
                n = n[: -len(word)]
                style = style or key
                changed = True
                break
    return n, style


class FontResolver:
    """Find the best font for replacement text on a page.

    Preference order: the original embedded font (only if every glyph needed is
    present) -> the full version of that font installed on the server (or a
    metric-compatible equivalent) -> a matching standard (Base14) font -> a
    Unicode fallback font.
    """

    def __init__(self, doc: pymupdf.Document):
        self.doc = doc
        self._embedded: dict[int, dict[str, Any]] = {}

    def _embedded_fonts(self, page: pymupdf.Page) -> dict[str, Any]:
        if page.number in self._embedded:
            return self._embedded[page.number]
        found: dict[str, Any] = {}
        for xref, ext, _type, basefont, _name, _enc, *_ in page.get_fonts(full=True):
            if ext in ("n/a", "") or not basefont:
                continue
            try:
                _, _, _, buf = self.doc.extract_font(xref)
                if not buf:
                    continue
                font = pymupdf.Font(fontbuffer=buf)
                found[basefont] = {"font": font, "buffer": buf}
                found[basefont.split("+", 1)[-1]] = found[basefont]
            except Exception:
                continue
        self._embedded[page.number] = found
        return found

    def _system_font(self, style: TextStyle, text: str) -> dict[str, Any] | None:
        fonts = _system_fonts()
        family, name_style = _split_style(style.font)
        wanted = name_style or ("b" if style.bold else "") + ("i" if style.italic else "")
        for fam in (family, _FONT_ALIASES.get(family)):
            if not fam:
                continue
            path = fonts.get((fam, wanted)) or fonts.get((fam, ""))
            if not path:
                continue
            try:
                font = pymupdf.Font(fontfile=path)
                if not all(c.isspace() or font.has_glyph(ord(c)) for c in text):
                    continue
            except Exception:
                continue
            exact = fam == family or fam in _METRIC_COMPATIBLE
            note = None if exact else (f"Original font '{style.font.split('+', 1)[-1]}' lacks some characters; "
                                       f"used the similar font '{font.name}'.")
            return {"fontname": "S" + re.sub(r"[^A-Za-z0-9]", "", font.name)[:20], "font": font,
                    "buffer": None, "substituted": not exact, "note": note}
        return None

    def resolve(self, page: pymupdf.Page, style: TextStyle, text: str) -> dict[str, Any]:
        """Return {fontname, font(Font), buffer|None, substituted(bool), note}"""
        emb = self._embedded_fonts(page)
        key = style.font if style.font in emb else style.font.split("+", 1)[-1]
        if key in emb:
            font: pymupdf.Font = emb[key]["font"]
            try:
                if all(c.isspace() or font.has_glyph(ord(c)) for c in text):
                    safe = re.sub(r"[^A-Za-z0-9]", "", key)[:20] or "F"
                    return {"fontname": f"R{safe}", "font": font, "buffer": emb[key]["buffer"],
                            "substituted": False, "note": None}
            except Exception:
                pass
        system = self._system_font(style, text)
        if system:
            return system
        code = _base14_for(style)
        base = pymupdf.Font(code)
        if all(c.isspace() or base.has_glyph(ord(c)) for c in text):
            same = _same_family(style.font, code)
            note = None if same else (
                f"Original font '{style.font.split('+', 1)[-1]}' is not available; "
                f"substituted the similar standard font '{base.name}'.")
            return {"fontname": code, "font": base, "buffer": None, "substituted": not same, "note": note}
        # Unicode fallback (e.g. characters outside Windows-1252)
        font = pymupdf.Font("cjk")
        return {"fontname": "fallbackU", "font": font, "buffer": font.buffer, "substituted": True,
                "note": "Replacement contains characters outside the standard font set; a Unicode fallback font was used."}


# --------------------------------------------------------------------------------------
# Applying changes
# --------------------------------------------------------------------------------------


def _sample_background(page: pymupdf.Page, rect: pymupdf.Rect) -> tuple[float, float, float]:
    """Return the dominant colour in a ring just outside ``rect``."""
    try:
        clip = pymupdf.Rect(rect.x0 - 3, rect.y0 - 3, rect.x1 + 3, rect.y1 + 3) & page.rect
        pix = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(2, 2), alpha=False, annots=False)
        # Group similar colours (scans are noisy), then average the dominant group.
        buckets: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
        w, h, n = pix.width, pix.height, pix.n
        samples = pix.samples
        ring = 3
        for y in range(h):
            for x in range(w):
                if ring <= x < w - ring and ring <= y < h - ring:
                    continue
                i = (y * w + x) * n
                px = (samples[i], samples[i + 1], samples[i + 2])
                buckets.setdefault((px[0] // 24, px[1] // 24, px[2] // 24), []).append(px)
        if buckets:
            group = max(buckets.values(), key=len)
            k = len(group)
            return tuple(sum(p[c] for p in group) / k / 255 for c in range(3))  # type: ignore[return-value]
    except Exception:
        pass
    return (1.0, 1.0, 1.0)


def _page_words(page: pymupdf.Page) -> list[tuple[str, tuple[float, float, float, float]]]:
    return [(w[4], (w[0], w[1], w[2], w[3])) for w in page.get_text("words")]


def _verify_page(before: list, after: list, protected: list[list[float]]) -> tuple[list[str], list[str]]:
    """Compare words outside the edited areas. Returns (missing, unexpected)."""

    def outside(words):
        res = Counter()
        for text, bbox in words:
            if any(_intersects(bbox, p, pad=0.5) for p in protected):
                continue
            res[(text, round(bbox[0]), round(bbox[1]))] += 1
        return res

    b = outside(before)
    a = outside(after)
    missing = [k[0] for k in (b - a).elements()]
    unexpected = [k[0] for k in (a - b).elements()]
    return missing, unexpected


def _plan_text(change: dict[str, Any], resolver: FontResolver, page: pymupdf.Page,
               min_font_scale: float) -> dict[str, Any]:
    style = _style_from_dict(change.get("style"))
    rect = pymupdf.Rect(change["rect"])
    new_text = change.get("new_text", "")
    font_info = resolver.resolve(page, style, new_text)
    size = float(change.get("font_size") or style.size or 10)
    font: pymupdf.Font = font_info["font"]
    warnings: list[str] = []
    if font_info["note"]:
        warnings.append(font_info["note"])

    align = change.get("align") or "auto"
    if align == "auto":
        align = "right" if change.get("numeric") and change.get("at_segment_end") else "left"

    # A stand-in font has different glyph widths: stretch/squeeze it horizontally so the
    # original text would have had its original width, keeping the look and the spacing.
    hscale = 1.0
    original = (change.get("original_text") or "").strip()
    if font_info["substituted"] and original and not change.get("ocr") and rect.width > 2:
        natural = font.text_length(original, fontsize=size)
        if natural > 0:
            hscale = min(1.2, max(0.8, rect.width / natural))
            if abs(hscale - 1) < 0.02:
                hscale = 1.0
    width = font.text_length(new_text, fontsize=size) * hscale
    min_x = float(change.get("min_x", rect.x0 - 50))
    max_x = float(change.get("max_x", page.rect.width - 18))
    if align == "right":
        available = rect.x1 - max(min_x, 18.0)
    elif align == "center":
        half = min(rect.x0 + rect.width / 2 - min_x, max_x - (rect.x0 + rect.width / 2))
        available = 2 * half
    else:
        available = max_x - rect.x0
    available = max(available, rect.width)

    overflow = False
    if width > available and not change.get("font_size"):
        scale = available / width
        if scale >= min_font_scale:
            size = size * scale
            width = font.text_length(new_text, fontsize=size) * hscale
            warnings.append(f"Font size reduced to {size:.1f}pt so the replacement fits the available space.")
        else:
            size = size * min_font_scale
            width = font.text_length(new_text, fontsize=size) * hscale
            warnings.append("Replacement text is longer than the available space and may overlap nearby content.")
            overflow = True
    if align == "right":
        x = rect.x1 - width
    elif align == "center":
        x = rect.x0 + (rect.width - width) / 2
    else:
        x = rect.x0
    origin = change.get("origin") or [rect.x0, rect.y1 - rect.height * 0.2]
    x += float(change.get("dx") or 0)
    y = float(origin[1]) + float(change.get("dy") or 0)
    color = change.get("color")
    rgb = tuple(color) if isinstance(color, (list, tuple)) else int_to_rgb(style.color)
    asc = font.ascender if font.ascender else 0.9
    desc = font.descender if font.descender else -0.2
    inserted = [x, y - asc * size, x + width, y - desc * size]
    return {
        "font_info": font_info,
        "size": size,
        "x": x,
        "y": y,
        "rgb": rgb,
        "hscale": hscale,
        "inserted": inserted,
        "warnings": warnings,
        "overflow": overflow,
    }


def _textwriter_offset(doc: pymupdf.Document, page_no: int) -> pymupdf.Point:
    """Shift to add to TextWriter positions so text lands exactly where requested.

    PyMuPDF's TextWriter misplaces text on pages whose CropBox is offset
    asymmetrically within the MediaBox (common in print exports and some
    accounting/scanner software), with the error depending on page rotation;
    replacement text then appears on a different line than the original. The
    offset is measured: a probe glyph is written on a throwaway copy of the
    page and compared with where it was asked to go. Ordinary pages return
    (0, 0) without measuring.
    """
    page = doc[page_no]
    if not page.rotation and abs(page.cropbox.y0 + page.cropbox.y1 - page.mediabox.height) < 1e-3:
        return pymupdf.Point(0, 0)
    try:
        tmp = pymupdf.open()
        tmp.insert_pdf(doc, from_page=page_no, to_page=page_no)
        tp = tmp[0]
        if tp.rect != page.rect or tp.rotation != page.rotation:
            return pymupdf.Point(0, 0)

        def chars() -> set[tuple[float, float]]:
            return {(round(c["origin"][0], 2), round(c["origin"][1], 2))
                    for b in tp.get_text("rawdict")["blocks"] for ln in b.get("lines", [])
                    for sp in ln["spans"] for c in sp["chars"] if c["c"] == "H"}

        before = chars()
        target = pymupdf.Point(tp.rect.width / 2, tp.rect.height / 2)
        writer = pymupdf.TextWriter(tp.rect)
        writer.append(target, "H", font=pymupdf.Font("helv"), fontsize=10)
        writer.write_text(tp)
        new = list(chars() - before)
        if len(new) != 1:
            return pymupdf.Point(0, 0)
        return pymupdf.Point(target.x - new[0][0], target.y - new[0][1])
    except Exception:  # pragma: no cover - never block an edit on the measurement
        return pymupdf.Point(0, 0)


def _apply_page(
    doc: pymupdf.Document,
    page_no: int,
    changes: list[dict[str, Any]],
    resolver: FontResolver,
    force_overlay: bool,
    min_font_scale: float,
) -> dict[str, ChangeResult]:
    page = doc[page_no]
    results: dict[str, ChangeResult] = {}
    plans: dict[str, dict[str, Any]] = {}
    native: list[dict[str, Any]] = []
    overlay: list[dict[str, Any]] = []

    for ch in changes:
        mode = ch.get("mode") or "auto"
        if force_overlay or mode == "overlay" or ch.get("ocr"):
            overlay.append(ch)
        else:
            native.append(ch)

    # backgrounds must be sampled before anything is changed
    backgrounds = {ch["id"]: _sample_background(page, pymupdf.Rect(ch["rect"])) for ch in overlay
                   if not ch.get("insert_only")}

    if any(not ch.get("insert_only") for ch in native):
        for ch in native:
            if ch.get("insert_only"):
                continue
            r = pymupdf.Rect(ch["rect"])
            # inset vertically to avoid touching glyphs on adjacent lines
            inset = min(r.height * 0.2, 2.0)
            page.add_redact_annot(pymupdf.Rect(r.x0 + 0.2, r.y0 + inset, r.x1 - 0.2, r.y1 - inset), fill=False,
                                  cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)

    for ch in overlay:
        if ch.get("insert_only"):
            continue
        r = pymupdf.Rect(ch["rect"])
        # Scanned text has blurred edges: cover OCR boxes more generously.
        pad_x, pad_y = (max(1.2, r.height * 0.15), max(0.8, r.height * 0.12)) if ch.get("ocr") else (0.8, 0.5)
        cover = pymupdf.Rect(r.x0 - pad_x, r.y0 - pad_y, r.x1 + pad_x, r.y1 + pad_y)
        page.draw_rect(cover, color=None, fill=backgrounds[ch["id"]], overlay=True)

    off: pymupdf.Point | None = None  # TextWriter correction, measured once per page when needed
    for ch in native + overlay:
        res = ChangeResult(id=ch["id"], applied=False)
        try:
            plan = _plan_text(ch, resolver, page, min_font_scale)
            plans[ch["id"]] = plan
            fi = plan["font_info"]
            if ch.get("new_text"):
                writer = pymupdf.TextWriter(page.rect)
                if off is None:
                    off = _textwriter_offset(doc, page_no)
                at = pymupdf.Point(plan["x"] + off.x, plan["y"] + off.y)
                writer.append(at, ch["new_text"], font=fi["font"], fontsize=plan["size"])
                morph = (at, pymupdf.Matrix(plan["hscale"], 1)) if plan["hscale"] != 1.0 else None
                writer.write_text(page, color=plan["rgb"], morph=morph)
            res.applied = True
            res.mode_used = "overlay" if ch in overlay else "native"
            res.font_used = fi["font"].name
            res.font_substituted = fi["substituted"]
            res.final_size = round(plan["size"], 2)
            res.inserted_rect = [round(v, 2) for v in plan["inserted"]]
            res.warnings.extend(plan["warnings"])
            res.overflow = plan["overflow"]
        except Exception as exc:
            res.error = str(exc)
            res.warnings.append(f"Could not apply change: {exc}")
        results[ch["id"]] = res
    return results


def _expand_rows(ch: dict[str, Any], doc: pymupdf.Document, resolver: "FontResolver"
                 ) -> tuple[list[dict[str, Any]], list[str]]:
    """Turn an area change into one change per edited cell, so the layout is kept.

    * Same number of lines and columns as the original: each cell that changed
      is replaced at its own position and alignment; unchanged cells are left
      untouched.
    * A paragraph (one cell per line): the new text is wrapped to the original
      paragraph width and written on the original baselines.
    * Otherwise each line is rewritten in place, left-anchored where it started.
    Lines are never merged into one.
    """
    rows: list[list[dict[str, Any]]] = ch["rows"]
    page = doc[int(ch["page"])]
    page_w = page.rect.width
    new = (ch.get("new_text") or "").replace("\r", "").strip("\n")
    new_rows = new.split("\n")
    keep = {k: v for k, v in ch.items() if k not in (
        "rows", "id", "rect", "origin", "style", "new_text", "original_text", "align", "min_x", "max_x",
        "numeric", "at_segment_end")}

    def sub(i: int, cell: dict[str, Any], text: str, **kw: Any) -> dict[str, Any]:
        d = dict(keep, id=f"{ch['id']}~{i}", rect=cell["rect"], origin=cell["origin"], style=cell["style"],
                 original_text=cell["text"], new_text=text, numeric=cell.get("numeric", False), at_segment_end=True)
        align = cell.get("align") or "auto"
        d["align"] = align if align != "auto" else ("right" if cell.get("numeric") else "left")
        d.update(kw)
        return d

    def cells_of(row: list[dict[str, Any]], text: str) -> list[str] | None:
        """Split one edited line into the row's cells: by column spacing, else by word count."""
        text = text.strip()
        if len(row) == 1:
            return [text]
        cols = [t.strip() for t in _COLUMN_SPLIT.split(text)] if text else []
        if len(cols) == len(row):
            return cols
        words = text.split()
        counts = [len(c["text"].split()) for c in row]
        if len(words) == sum(counts):
            out, i = [], 0
            for n in counts:
                out.append(" ".join(words[i:i + n]))
                i += n
            return out
        return None

    def row_cell(row: list[dict[str, Any]]) -> dict[str, Any]:
        """A whole row treated as one cell (left-anchored at its first cell)."""
        return {"text": " ".join(c["text"] for c in row), "rect": list(_union(c["rect"] for c in row)),
                "origin": row[0]["origin"], "style": row[0]["style"], "align": "left", "numeric": False}

    # 1) same lines: cell by cell, or a whole line where its cells cannot be matched
    if len(new_rows) == len(rows):
        subs, warnings = [], []
        for ri, (row, text) in enumerate(zip(rows, new_rows)):
            cells = cells_of(row, text)
            if cells is None:
                rc = row_cell(row)
                if text.strip() != rc["text"]:
                    subs.append(sub(ri * 1000, rc, text.strip(), align="left", min_x=rc["rect"][0],
                                    max_x=page_w - 18.0))
                if not warnings:
                    warnings.append("A line's columns did not match the original, so that line was written from its "
                                    "first column. Keep the same words, or at least two spaces between columns, to "
                                    "keep every value in place.")
                continue
            for ci, (cell, ctext) in enumerate(zip(row, cells)):
                if ctext == cell["text"]:
                    continue
                min_x = row[ci - 1]["rect"][2] + 2 if ci > 0 else 18.0
                max_x = row[ci + 1]["rect"][0] - 2 if ci + 1 < len(row) else page_w - 18.0
                subs.append(sub(ri * 1000 + ci, cell, ctext, min_x=min_x, max_x=max_x))
        return subs, warnings

    # 2) different number of lines: re-wrap the text over the original lines (paragraphs)
    cells = [row[0] if len(row) == 1 else row_cell(row) for row in rows]
    style = _style_from_dict(cells[0]["style"])
    size = style.size
    font = resolver.resolve(page, style, new.replace("\n", " "))["font"]
    x0 = min(c["rect"][0] for c in cells)
    width = max(c["rect"][2] for c in cells) - x0
    if len(cells) == 1:  # a single line may use the room up to the margin
        width = max(width, min(float(ch.get("max_x", page_w - 18.0)), page_w - 18.0) - x0)
    baselines = [c["origin"][1] for c in cells]
    steps = sorted(b - a for a, b in zip(baselines, baselines[1:]) if b > a)
    step = steps[len(steps) // 2] if steps else size * 1.2
    wrapped: list[str] = []
    for para in new.split("\n"):
        words = para.split()
        if not words:
            wrapped.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            if font.text_length(f"{cur} {w}", fontsize=size) <= width + 0.5:
                cur = f"{cur} {w}"
            else:
                wrapped.append(cur)
                cur = w
        wrapped.append(cur)
    subs, warnings = [], []
    if any(len(row) > 1 for row in rows):
        warnings.append("The number of lines changed, so the text was re-wrapped over the original lines "
                        "instead of being kept in its columns.")
    for i in range(max(len(wrapped), len(cells))):
        text = wrapped[i] if i < len(wrapped) else ""
        if i < len(cells):
            if text == cells[i]["text"]:
                continue
            subs.append(sub(i, cells[i], text, align="left", min_x=x0, max_x=x0 + width, font_size=size))
        else:
            y = baselines[-1] + step * (i - len(cells) + 1)
            extra = {"rect": [x0, y - size * 0.8, x0 + font.text_length(text, fontsize=size), y + size * 0.2],
                     "origin": [x0, y], "style": cells[0]["style"], "text": ""}
            subs.append(sub(i, extra, text, align="left", min_x=x0, max_x=x0 + width, font_size=size,
                            insert_only=True))
            if not any("more lines" in w for w in warnings):
                warnings.append("The new text needs more lines than the original; check that the extra "
                                "lines do not overlap the content below.")
    return subs, warnings


def _merge_results(cid: str, results: list[ChangeResult]) -> ChangeResult:
    if not results:
        return ChangeResult(id=cid, applied=True, warnings=["No text was changed."])
    merged = ChangeResult(id=cid, applied=all(r.applied for r in results))
    merged.mode_used = results[0].mode_used
    merged.font_used = results[0].font_used
    merged.font_substituted = any(r.font_substituted for r in results)
    merged.final_size = results[0].final_size
    rects = [r.inserted_rect for r in results if r.inserted_rect]
    merged.inserted_rect = [round(v, 2) for v in _union(rects)] if rects else None
    merged.verified = all(r.verified for r in results)
    merged.overflow = any(r.overflow for r in results)
    merged.requires_review = any(r.requires_review for r in results)
    merged.warnings = list(dict.fromkeys(w for r in results for w in r.warnings))
    errors = [r.error for r in results if r.error]
    merged.error = errors[0] if errors else None
    return merged


def apply_changes(
    data: bytes,
    changes: list[dict[str, Any]],
    *,
    min_font_scale: float = 0.75,
) -> tuple[bytes, list[ChangeResult]]:
    """Apply change specifications to a PDF and return (new_pdf_bytes, results).

    The input bytes are never modified. Rejected changes are ignored.
    """
    active = [c for c in changes if c.get("status") != "rejected"]
    pristine = open_pdf(data)
    work = open_pdf(data)
    resolver = FontResolver(work)
    all_results: dict[str, ChangeResult] = {}

    # Area changes carry their layout (rows/cells): expand them into one change per edited cell.
    expanded: list[dict[str, Any]] = []
    parts_of: dict[str, list[str]] = {}
    layout_warnings: dict[str, list[str]] = {}
    for ch in active:
        if ch.get("rows") and 0 <= int(ch["page"]) < work.page_count:
            subs, warns = _expand_rows(ch, work, resolver)
            layout_warnings[ch["id"]] = warns
            if subs is not None:
                parts_of[ch["id"]] = [s["id"] for s in subs]
                expanded.extend(subs)
                continue
            ch = {k: v for k, v in ch.items() if k != "rows"}
        expanded.append(ch)

    by_page: dict[int, list[dict[str, Any]]] = {}
    for ch in expanded:
        by_page.setdefault(int(ch["page"]), []).append(ch)

    for page_no, page_changes in sorted(by_page.items()):
        if page_no < 0 or page_no >= work.page_count:
            for ch in page_changes:
                all_results[ch["id"]] = ChangeResult(id=ch["id"], applied=False, error="Page does not exist.")
            continue
        protected = [list(c["rect"]) for c in page_changes]
        before = _page_words(pristine[page_no])
        results = _apply_page(work, page_no, page_changes, resolver, False, min_font_scale)
        protected += [r.inserted_rect for r in results.values() if r.inserted_rect]
        missing, unexpected = _verify_page(before, _page_words(work[page_no]), protected)

        has_native = any(r.mode_used == "native" for r in results.values())
        if missing and has_native:
            # Restore the page and fall back to overlay editing for this page.
            work.delete_page(page_no)
            work.insert_pdf(pristine, from_page=page_no, to_page=page_no, start_at=page_no)
            resolver._embedded.pop(page_no, None)
            results = _apply_page(work, page_no, page_changes, resolver, True, min_font_scale)
            protected = [list(c["rect"]) for c in page_changes] + [
                r.inserted_rect for r in results.values() if r.inserted_rect
            ]
            missing, unexpected = _verify_page(before, _page_words(work[page_no]), protected)
            for r in results.values():
                r.warnings.append("Native replacement affected nearby text, so overlay editing was used instead.")

        if missing or unexpected:
            detail = ", ".join(sorted(set(missing + unexpected))[:8])
            for r in results.values():
                r.verified = False
                r.warnings.append(f"Unrelated text on page {page_no + 1} may have changed ({detail}). Review manually.")

        # Confirm the replacement text is readable where it was inserted (native mode).
        for ch in page_changes:
            r = results.get(ch["id"])
            if not r or not r.applied or not ch.get("new_text") or r.mode_used != "native":
                continue
            area = pymupdf.Rect(r.inserted_rect) + (-1, -1, 1, 1)
            found = work[page_no].get_textbox(area)
            if re.sub(r"\s", "", ch["new_text"]) not in re.sub(r"\s", "", found):
                r.verified = False
                r.warnings.append("The replacement text could not be read back from the PDF. Review manually.")
        for r in results.values():
            r.requires_review = bool(r.error or not r.verified or r.overflow)
        all_results.update(results)

    out = io.BytesIO()
    work.save(out, garbage=3, deflate=True)
    pristine.close()
    work.close()
    ordered = []
    for c in active:
        if c["id"] in parts_of:
            res = _merge_results(c["id"], [all_results[i] for i in parts_of[c["id"]] if i in all_results])
        else:
            res = all_results.get(c["id"], ChangeResult(id=c["id"], applied=False, error="Not processed"))
        res.warnings = layout_warnings.get(c["id"], []) + res.warnings
        ordered.append(res)
    return out.getvalue(), ordered


# --------------------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------------------


def page_texts(data: bytes) -> list[str]:
    doc = open_pdf(data)
    texts = [p.get_text("text") for p in doc]
    doc.close()
    return texts


def compare_documents(a: bytes, b: bytes) -> list[dict[str, Any]]:
    """Line-level text diff per page between two PDF versions."""
    import difflib

    ta, tb = page_texts(a), page_texts(b)
    result = []
    for i in range(max(len(ta), len(tb))):
        la = (ta[i] if i < len(ta) else "").splitlines()
        lb = (tb[i] if i < len(tb) else "").splitlines()
        removed, added = [], []
        for line in difflib.ndiff(la, lb):
            if line.startswith("- "):
                removed.append(line[2:])
            elif line.startswith("+ "):
                added.append(line[2:])
        if removed or added:
            result.append({"page": i, "removed": removed, "added": added})
    return result
