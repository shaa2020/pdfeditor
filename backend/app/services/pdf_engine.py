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
    # Outline width in points for "fake bold" text (drawn with fill + stroke, or
    # drawn twice slightly offset). 0 for ordinary text.
    stroke: float = 0.0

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
        d = {"font": self.font, "size": round(self.size, 3), "color": self.color, "flags": self.flags}
        if self.stroke > 0:
            d["stroke"] = round(self.stroke, 3)
        return d

    def key(self) -> tuple:
        """What makes two runs of text look different."""
        return (self.font, round(self.size, 1), self.color, self.flags & (16 | 2), round(self.stroke, 2))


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
    # When the matched text mixes styles (e.g. a regular label and a bold value):
    # one entry per run of identical style, see _style_runs().
    runs: list[dict[str, Any]] | None = None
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


# MuPDF character flags (TEXT_COLLECT_STYLES)
_CF_SYNTHETIC_BOLD = 8  # the same text drawn twice, slightly offset
_CF_STROKED = 32  # text outlined (fill + stroke render mode)


def _stroke_widths(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, float]]:
    """Outline widths of stroked text on a page, by position."""
    try:
        return [(pymupdf.Rect(t["bbox"]), float(t.get("linewidth") or 0)) for t in page.get_texttrace()
                if t.get("type") == 1]
    except Exception:  # pragma: no cover
        return []


def _span_stroke(span: dict[str, Any], traces: list[tuple[pymupdf.Rect, float]] | None) -> float:
    cf = int(span.get("char_flags", 0))
    size = float(span.get("size", 10))
    if cf & _CF_STROKED and traces:
        r = pymupdf.Rect(span["bbox"])
        best = max(traces, key=lambda t: (t[0] & r).get_area(), default=None)
        if best and (best[0] & r).get_area() > 0 and best[1] > 0:
            return min(best[1], size * 0.12)
    if cf & _CF_SYNTHETIC_BOLD:
        # The viewer emboldens a bold font it could not load (a bold font that is not embedded).
        # The text is written again with a real bold font, so an outline on top would make it
        # twice as heavy and smudged: only a regular font needs the extra weight.
        if int(span.get("flags", 0)) & 16 or re.search(_WEIGHT_RE, str(span.get("font", ""))):
            return 0.0
        return size * 0.03  # close to the look of an overprinted offset copy
    return 0.0


def _raw_lines(page: pymupdf.Page) -> list[Line]:
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
                        | pymupdf.TEXT_COLLECT_STYLES)
    stroked = any(int(sp.get("char_flags", 0)) & _CF_STROKED for b in raw.get("blocks", [])
                  for ln in b.get("lines", []) for sp in ln.get("spans", []))
    traces = _stroke_widths(page) if stroked else None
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
                    stroke=_span_stroke(span, traces),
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


# --- OCR style estimation -------------------------------------------------
# A scan has no font information, so colour and weight are measured from the
# page image: the ink colour is the median of a word's dark pixels, and the
# stem thickness (as a fraction of the word height) separates bold from regular.

_OCR_STYLE_DPI = 150
_ocr_style_cache: dict[str, list[tuple[int, float]]] = {}


def _word_ink(rgb, x0: int, y0: int, x1: int, y1: int) -> tuple[int, float] | None:
    import numpy as np

    box = rgb[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)]
    if box.size == 0 or box.shape[0] < 3 or box.shape[1] < 2:
        return None
    lum = box.astype(np.float32) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    lo, hi = float(lum.min()), float(np.percentile(lum, 90))
    if hi - lo < 40:  # no clear ink in the box
        return None
    ink = lum < (lo + hi) / 2
    n = int(ink.sum())
    if n < 4:
        return None
    # colour: the darker half of the ink, so anti-aliased edges don't wash it out
    core = lum <= np.percentile(lum[ink], 50)
    r, g, b = (int(np.median(box[..., c][core])) for c in range(3))
    if max(r, g, b) - min(r, g, b) < 40 and max(r, g, b) < 110:
        r = g = b = 0  # dark grey / black ink is printed black
    color = (r << 16) | (g << 8) | b
    # stem: median length of horizontal ink runs, relative to the height of the ink
    padded = np.zeros((ink.shape[0], ink.shape[1] + 2), dtype=np.int8)
    padded[:, 1:-1] = ink
    d = np.diff(padded, axis=1)
    runs = (np.where(d.ravel() == -1)[0] - np.where(d.ravel() == 1)[0])
    runs = runs[runs > 0]
    rows = np.where(ink.any(axis=1))[0]
    ink_h = int(rows[-1] - rows[0] + 1) if rows.size else box.shape[0]
    stem = float(np.median(runs)) / ink_h if runs.size else 0.0
    return color, round(stem, 4)


def estimate_ocr_styles(page: pymupdf.Page, words: list[dict[str, Any]]) -> None:
    """Add "color" (int RGB) and "stem" (ink thickness / height) to OCR words in place."""
    todo = [w for w in words if "stem" not in w]
    if not todo:
        return
    import hashlib

    key = hashlib.sha1(
        repr((page.parent.name, page.number, page.rect, [w["bbox"] for w in todo])).encode()
        + b"".join(page.parent.xref_stream(x) or b"" for x in page.get_contents())
    ).hexdigest()
    found = _ocr_style_cache.get(key)
    if found is None:
        try:
            import numpy as np

            pix = page.get_pixmap(dpi=_OCR_STYLE_DPI, alpha=False, colorspace=pymupdf.csRGB)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        except Exception:  # noqa: BLE001 - styles are a best-effort extra
            return
        m = pymupdf.Matrix(_OCR_STYLE_DPI / 72, _OCR_STYLE_DPI / 72) * page.rotation_matrix
        found = []
        for w in todo:
            r = pymupdf.Rect(w["bbox"]) * m
            ink = _word_ink(rgb, int(r.x0), int(r.y0), int(r.x1 + 0.999), int(r.y1 + 0.999))
            found.append(ink or (0, 0.0))
        if len(_ocr_style_cache) > 256:
            _ocr_style_cache.clear()
        _ocr_style_cache[key] = found
    for w, (color, stem) in zip(todo, found):
        w["color"], w["stem"] = color, stem


def _ocr_bold_flags(words: list[dict[str, Any]]) -> dict[int, bool]:
    stems = sorted(w.get("stem") or 0 for w in words if (w.get("stem") or 0) > 0 and len(w["text"]) >= 2)
    median = stems[len(stems) // 2] if stems else 0.0
    out = {}
    for i, w in enumerate(words):
        st = w.get("stem") or 0.0
        out[i] = st >= 0.17 or (median > 0 and st >= 0.14 and st >= 1.35 * median)
    return out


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
    bold_of = {id(w): b for w, b in zip(words, _ocr_bold_flags(words).values())}
    lines: list[Line] = []
    for ws in segments:
        sizes = sorted(_ocr_font_size(w["text"], w["bbox"][3] - w["bbox"][1]) for w in ws)
        size = max(6.0, sizes[len(sizes) // 2])
        styles: list[TextStyle] = []
        style_index: dict[tuple, int] = {}

        def style_of(w: dict[str, Any]) -> int:
            bold = bold_of.get(id(w), False)
            k = (int(w.get("color") or 0), bold)
            if k not in style_index:
                style_index[k] = len(styles)
                styles.append(TextStyle(font="Helvetica-Bold" if bold else "Helvetica", size=size,
                                        color=k[0], flags=16 if bold else 0))
            return style_index[k]

        chars: list[CharInfo] = []
        for i, w in enumerate(ws):
            si = style_of(w)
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
                chars.append(CharInfo(c, cb, (cb[0], baseline), si))
                cx += cw * scale
            if i < len(ws) - 1:
                nx0 = ws[i + 1]["bbox"][0]
                chars.append(CharInfo(" ", (x1, y0, nx0, y1), (x1, baseline), si))
        confs = [w["conf"] for w in ws if w.get("conf") is not None and w["conf"] >= 0]
        lines.append(
            Line(page=page_no, chars=chars, styles=styles, source="ocr",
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
            words = ocr[page.number]
            estimate_ocr_styles(page, words)  # no-op for words that already carry styles
            lines = ocr_words_to_lines(page.number, words)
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


def _style_runs(line: Line, start: int, end: int) -> list[dict[str, Any]] | None:
    """Split line.chars[start:end] (trimmed) into runs of identical style.

    Returns None when the text has a single style. Each run carries its text,
    the offsets of that text in the trimmed string, its visible rectangle,
    baseline origin and style. Spaces never start a run of their own.
    """
    if not line.styles:
        return None
    chars = line.chars[start:end]
    while chars and chars[0].c.isspace():
        chars = chars[1:]
    while chars and chars[-1].c.isspace():
        chars = chars[:-1]
    runs: list[dict[str, Any]] = []
    cur_key = None
    for i, ch in enumerate(chars):
        style = line.styles[ch.style]
        if not ch.c.isspace() and style.key() != cur_key:
            cur_key = style.key()
            runs.append({"chars": [], "style": style, "start": i})
        if runs:
            runs[-1]["chars"].append(ch)
    if len(runs) < 2:
        return None
    out = []
    for run in runs:
        vis = [c for c in run["chars"] if not c.c.isspace()]
        text = "".join(c.c for c in run["chars"])
        out.append({
            "text": text,
            "start": run["start"],
            "end": run["start"] + len(text),
            "rect": [round(v, 3) for v in _union(c.bbox for c in vis)],
            "origin": [round(vis[0].origin[0], 3), round(vis[0].origin[1], 3)],
            "style": run["style"].to_dict(),
        })
    return out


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
        runs=_style_runs(line, start, end) if mixed or len({line.styles[i].key() for i in style_ids}) > 1 else None,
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
            runs = _style_runs(ln, i0, i1)
            cells.append({
                **({"runs": runs} if runs else {}),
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
    if match.mixed_styles and not match.runs:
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
    if match.runs:
        change["runs"] = match.runs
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
                     color=int(d.get("color", 0)), flags=int(d.get("flags", 0)),
                     stroke=float(d.get("stroke", 0) or 0))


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
FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts",
             # bundled with the app, for hosts without system fonts (a plain Python function)
             str(__import__("pathlib").Path(__file__).resolve().parents[2] / "fonts")]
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
# Weights, lightest to heaviest. Font names spell them in many ways.
_WEIGHTS = ["thin", "extralight", "light", "", "medium", "semibold", "b", "extrabold", "black"]
_WEIGHT_WORDS = [  # longest first, so "semibold" is not read as "bold"
    ("extralight", "extralight"), ("ultralight", "extralight"), ("hairline", "thin"),
    ("extrabold", "extrabold"), ("ultrabold", "extrabold"), ("semibold", "semibold"), ("demibold", "semibold"),
    ("semibd", "semibold"), ("medium", "medium"), ("regular", ""), ("normal", ""), ("book", ""),
    ("black", "black"), ("heavy", "black"), ("light", "light"), ("thin", "thin"), ("bold", "b"), ("bd", "b"),
]
_ITALIC_WORDS = ("italic", "oblique", "it")
_font_index: dict[tuple[str, str], str] | None = None


def _norm_font_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.split("+", 1)[-1].lower())


def _style_key(weight: str, italic: bool) -> str:
    return weight + ("i" if italic else "")


def _split_style(name: str) -> tuple[str, str]:
    """('ArialMT-BoldItalic') -> ('arial', 'bi'); ('JetBrains Mono SemiBold') -> ('jetbrainsmono', 'semibold').

    The style key is the weight ('' regular, 'b' bold, 'semibold', 'light', ...) plus 'i' for italic.
    """
    n = _norm_font_name(name)
    weight: str | None = None
    italic = False
    changed = True
    while changed:
        changed = False
        for word in ("psmt", "mt"):
            if n.endswith(word) and len(n) > len(word) + 3:
                n, changed = n[: -len(word)], True
        for word in _ITALIC_WORDS:
            # "it" only as a suffix after a weight word (e.g. "BoldIt"), never inside a family name
            if word == "it" and not any(n.endswith(w + "it") for w, _ in _WEIGHT_WORDS):
                continue
            if n.endswith(word) and len(n) > len(word) + 2:
                n, italic, changed = n[: -len(word)], True, True
        for word, key in _WEIGHT_WORDS:
            if word in ("bd", "semibd") and not name.lower().rstrip().endswith(word):
                continue
            if n.endswith(word) and len(n) > len(word) + 2:
                n, changed = n[: -len(word)], True
                if weight is None:
                    weight = key
                break
    return n, _style_key(weight or "", italic)


def _system_fonts() -> dict[tuple[str, str], str]:
    """{(family, style key): path} for installed .ttf/.otf files, keyed by normalised file name."""
    global _font_index
    if _font_index is None:
        import os

        index: dict[tuple[str, str], str] = {}
        for root_dir in FONT_DIRS:
            for root, _, files in os.walk(root_dir):
                for fn in sorted(files):
                    if not fn.lower().endswith((".ttf", ".otf")):
                        continue
                    family, key = _split_style(fn.rsplit(".", 1)[0])
                    index.setdefault((family, key), os.path.join(root, fn))
        _font_index = index
    return _font_index


def _nearest_styles(key: str) -> list[str]:
    """Style keys to try for a wanted key, closest weight first, same slant before the other."""
    italic = key.endswith("i") and key[:-1] in _WEIGHTS
    weight = key[:-1] if italic else key
    if weight not in _WEIGHTS:
        weight = ""
    w = _WEIGHTS.index(weight)
    order = sorted(range(len(_WEIGHTS)), key=lambda i: (abs(i - w), i < w))  # ties: prefer heavier
    keys = [_style_key(_WEIGHTS[i], italic) for i in order]
    return keys + [_style_key(_WEIGHTS[i], not italic) for i in order]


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
        wanted = name_style or _style_key("b" if style.bold else "", style.italic)
        if name_style and not name_style.endswith("i") and style.italic:
            wanted += "i"
        for fam in (family, _FONT_ALIASES.get(family)):
            if not fam:
                continue
            for key in _nearest_styles(wanted)[:6]:  # close weights only; never swap the slant here
                path = fonts.get((fam, key))
                if not path:
                    continue
                try:
                    font = pymupdf.Font(fontfile=path)
                    if not all(c.isspace() or font.has_glyph(ord(c)) for c in text):
                        continue
                except Exception:
                    continue
                exact = (fam == family or fam in _METRIC_COMPATIBLE) and key == wanted
                note = None if exact else (
                    f"Original font '{style.font.split('+', 1)[-1]}' lacks some characters; "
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
    hscale = float(change["hscale"]) if change.get("hscale") else 1.0
    original = (change.get("original_text") or "").strip()
    if "hscale" not in change and font_info["substituted"] and original and not change.get("ocr") and rect.width > 2:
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
    if change.get("at_x") is not None:  # placed by the caller (styled runs)
        x = float(change["at_x"])
    elif align == "right":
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


_PDF_TOKEN = re.compile(rb"\((?:\\.|[^\\)])*\)|<<|>>|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>{}%]+|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+")
_SHOW_OPS = {b"Tj", b"TJ", b"'", b'"'}
_STROKE_MODES = {1, 2, 5, 6}


def _redact(page: pymupdf.Page, **kw: Any) -> None:
    """page.apply_redactions, keeping the outline width of outlined ("fake bold") text.

    Redaction rewrites the page's content and drops the line width that such text relies on,
    so it falls back to 1pt and turns into a smudge. The widths are written back after.
    """
    def stroked() -> list[tuple[pymupdf.Rect, float]]:
        try:
            return [(pymupdf.Rect(t["bbox"]), float(t.get("linewidth") or 0)) for t in page.get_texttrace()
                    if t.get("type") == 1]
        except Exception:  # pragma: no cover
            return []

    before = stroked()
    page.apply_redactions(**kw)
    if not before:
        return
    after = stroked()
    if not after:
        return
    common = max({w for _, w in before}, key=lambda w: sum(1 for _, x in before if x == w))
    widths = []
    for r, _w in after:
        best = max(before, key=lambda t: (t[0] & r).get_area())
        widths.append(best[1] if (best[0] & r).get_area() > 0 else common)
    doc = page.parent
    for xref in page.get_contents():
        stream = doc.xref_stream(xref)
        out, last, operands_at, mode, n, shows = [], 0, 0, 0, 0, []
        for m in _PDF_TOKEN.finditer(stream):
            tok = m.group()
            if not tok[:1].isalpha() and tok[:1] not in (b"'", b'"'):
                continue
            if tok in (b"BI", b"ID"):  # inline image data cannot be scanned safely
                shows = []
                break
            if tok == b"Tr":
                try:
                    mode = int(float(stream[operands_at:m.start()].split()[-1]))
                except (ValueError, IndexError):
                    mode = 0
            elif tok in _SHOW_OPS and mode in _STROKE_MODES:
                shows.append(operands_at)
            operands_at = m.end()
        if not shows:
            continue
        for pos in shows:
            w = widths[n] if len(shows) == len(widths) and n < len(widths) else common
            out.append(stream[last:pos])
            out.append(f" {w:.3f} w ".encode())
            last = pos
            n += 1
        out.append(stream[last:])
        doc.update_stream(xref, b"".join(out))


def _write_stroked(doc: pymupdf.Document, page: pymupdf.Page, writer: pymupdf.TextWriter,
                   rgb: tuple[float, float, float], morph: Any, width: float) -> None:
    """Write text filled and outlined (render mode 2) with the given outline width."""
    before = set(page.get_contents())
    writer.write_text(page, color=rgb, morph=morph, render_mode=2)
    for xref in page.get_contents():
        if xref in before:
            continue
        stream = doc.xref_stream(xref)
        patched = re.sub(rb"\n[0-9.]+ w\n", f"\n{width:.3f} w\n".encode(), stream, count=1)
        if patched != stream:
            doc.update_stream(xref, patched)


_families_cache: list[dict[str, str]] | None = None


def font_families() -> list[dict[str, str]]:
    """Families a user can pick: the standard PDF fonts first, then installed fonts with a regular face."""
    global _families_cache
    if _families_cache is None:
        out = [{"name": "Helvetica", "label": "Helvetica (sans)"}, {"name": "Times", "label": "Times (serif)"},
               {"name": "Courier", "label": "Courier (mono)"}]
        names = []
        for (family, key), path in _system_fonts().items():
            if key != "" or family in ("helvetica", "times", "courier"):
                continue
            try:
                name = pymupdf.Font(fontfile=path).name
            except Exception:  # noqa: BLE001 - unreadable font file
                continue
            name = re.sub(r"(?i)[ -](regular|book|roman|normal)$", "", name).strip()
            if name and _split_style(name)[0] == family and not name.lower().startswith("unifont"):
                names.append(name)
        out += [{"name": n, "label": n} for n in sorted(set(names), key=str.lower)]
        _families_cache = out
    return _families_cache


GRAPHIC_KINDS = ("whiteout", "image", "stamp", "mark", "comb")
# form changes act on the PDF's own form fields, not on the page content
FORM_KINDS = ("form_fill", "form_flatten")

STAMP_COLORS = {"red": (0.80, 0.11, 0.11), "green": (0.05, 0.50, 0.25), "blue": (0.10, 0.25, 0.70),
                "black": (0.1, 0.1, 0.1)}

_WEIGHT_RE = r"(?i)[-, ]?(semibold|demibold|extrabold|bold|black|heavy)"
_SLANT_RE = r"(?i)[-, ]?(italic|oblique)"


def _apply_style_override(ch: dict[str, Any]) -> dict[str, Any]:
    """Merge a user-chosen font/bold/italic/colour into a text change's style.

    An override replaces the per-style runs (the user picked one style for the
    whole replacement) and turns off the width matching meant for stand-in fonts.
    """
    ov = ch.get("style_override") or {}
    if not ov or ch.get("kind", "text") != "text":
        return ch
    style = dict(ch.get("style") or {})
    style.setdefault("size", 10)
    style.setdefault("font", "Helvetica")
    flags = int(style.get("flags") or 0)
    if ov.get("font"):
        family = str(ov["font"])
        bold_now, italic_now = bool(flags & 16) or re.search(_WEIGHT_RE, style["font"]), bool(flags & 2)
        style["font"] = family
        style["stroke"] = 0.0
        flags &= ~(4 | 8)
        low = family.lower()
        if any(k in low for k in ("times", "serif", "georgia", "garamond", "roman")) and "sans" not in low:
            flags |= 4
        if any(k in low for k in ("courier", "mono")):
            flags |= 8
        if bold_now:
            flags |= 16
        if italic_now:
            flags |= 2
    if ov.get("bold") is not None:
        flags = (flags | 16) if ov["bold"] else (flags & ~16)
        if not ov["bold"]:
            style["stroke"] = 0.0
            style["font"] = re.sub(_WEIGHT_RE, "", style["font"]) or "Helvetica"
    if ov.get("italic") is not None:
        flags = (flags | 2) if ov["italic"] else (flags & ~2)
        if not ov["italic"]:
            style["font"] = re.sub(_SLANT_RE, "", style["font"]) or "Helvetica"
    # the font name carries the weight/slant for system fonts ("Arial Bold Italic")
    base = re.sub(_SLANT_RE, "", re.sub(_WEIGHT_RE, "", style["font"])) or "Helvetica"
    if ov.get("font") or ov.get("bold") is not None or ov.get("italic") is not None:
        style["font"] = base + (" Bold" if flags & 16 else "") + (" Italic" if flags & 2 else "")
    style["flags"] = flags
    if ov.get("color") is not None:
        style["color"] = int(ov["color"])
    out = {k: v for k, v in ch.items() if k not in ("runs", "color")}
    out["style"] = style
    if ov.get("size"):
        out["font_size"] = float(ov["size"])
    if ov.get("font") or ov.get("bold") is not None or ov.get("italic") is not None:
        out["hscale"] = 1.0
    return out


def _draw_stamp(page: pymupdf.Page, rect: pymupdf.Rect, text: str, color_name: str) -> list[float]:
    rgb = STAMP_COLORS.get(color_name, STAMP_COLORS["red"])
    text = (text or "STAMP").upper()
    font = pymupdf.Font("hebo")
    border = max(1.2, min(rect.height, rect.width) * 0.06)
    inner = rect + (border * 2, border * 2, -border * 2, -border * 2)
    size = max(4.0, min(inner.height * 0.62, inner.width / max(font.text_length(text, fontsize=1), 0.1)))
    shape = page.new_shape()
    shape.draw_rect(rect + (border / 2, border / 2, -border / 2, -border / 2), radius=0.12)
    shape.finish(color=rgb, width=border, fill=None, stroke_opacity=0.9)
    shape.commit(overlay=True)
    w = font.text_length(text, fontsize=size)
    x = rect.x0 + (rect.width - w) / 2
    y = rect.y0 + rect.height / 2 + size * 0.35
    writer = pymupdf.TextWriter(page.rect, color=rgb, opacity=0.9)
    writer.append(pymupdf.Point(x, y), text, font=font, fontsize=size)
    writer.write_text(page)
    return [rect.x0, rect.y0, rect.x1, rect.y1]


def _place_graphic(page: pymupdf.Page, ch: dict[str, Any]) -> ChangeResult:
    res = ChangeResult(id=ch["id"], applied=False, mode_used="overlay")
    dx, dy = float(ch.get("dx") or 0), float(ch.get("dy") or 0)
    rect = pymupdf.Rect(ch["rect"]) + (dx, dy, dx, dy)
    try:
        kind = ch["kind"]
        if kind == "image":
            data = ch.get("image_bytes")
            if not data:
                raise ValueError("The image for this change is missing.")
            xref = page.insert_image(rect, stream=data, keep_proportion=bool(ch.get("keep_proportion", True)),
                                     overlay=True)
            placed = next(iter(page.get_image_rects(xref)), rect)
            res.inserted_rect = [round(v, 2) for v in placed]
        elif kind == "stamp":
            res.inserted_rect = [round(v, 2) for v in
                                 _draw_stamp(page, rect, ch.get("new_text") or "", ch.get("stamp_color") or "red")]
        elif kind == "mark":
            from app.services import forms

            res.inserted_rect = forms.draw_mark(page, rect, ch.get("mark") or "check",
                                                STAMP_COLORS.get(ch.get("stamp_color") or "black", STAMP_COLORS["black"]))
        elif kind == "comb":
            from app.services import forms

            res.inserted_rect = forms.draw_comb(page, rect, ch.get("new_text") or "", int(ch.get("comb_cells") or 1),
                                                STAMP_COLORS.get(ch.get("stamp_color") or "black", STAMP_COLORS["black"]),
                                                ch.get("font_size"))
        res.applied = True
    except Exception as exc:
        res.error = str(exc)
        res.warnings.append(f"Could not apply change: {exc}")
    return res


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

    graphics = [ch for ch in changes if ch.get("kind", "text") in GRAPHIC_KINDS]
    covers = [ch for ch in graphics if ch["kind"] == "whiteout" or (ch["kind"] == "image" and ch.get("cover"))]
    changes = [ch for ch in changes if ch.get("kind", "text") not in GRAPHIC_KINDS]
    for ch in changes:
        mode = ch.get("mode") or "auto"
        if force_overlay or mode == "overlay" or ch.get("ocr"):
            overlay.append(ch)
        else:
            native.append(ch)

    # backgrounds must be sampled before anything is changed
    backgrounds = {ch["id"]: _sample_background(page, pymupdf.Rect(ch["rect"])) for ch in overlay + covers
                   if not ch.get("insert_only")}

    if any(not ch.get("insert_only") for ch in native) or covers:
        for ch in covers:  # white-out removes the text underneath too, so it can't be copied out
            page.add_redact_annot(pymupdf.Rect(ch["rect"]), fill=False, cross_out=False)
        for ch in native:
            if ch.get("insert_only"):
                continue
            r = pymupdf.Rect(ch["rect"])
            # inset vertically to avoid touching glyphs on adjacent lines
            inset = min(r.height * 0.2, 2.0)
            page.add_redact_annot(pymupdf.Rect(r.x0 + 0.2, r.y0 + inset, r.x1 - 0.2, r.y1 - inset), fill=False,
                                  cross_out=False)
        _redact(page, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)

    for ch in covers:
        fill = ch.get("fill")
        rgb = tuple(fill) if isinstance(fill, (list, tuple)) and len(fill) == 3 else backgrounds[ch["id"]]
        page.draw_rect(pymupdf.Rect(ch["rect"]), color=None, fill=rgb, overlay=True)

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
                stroke = _style_from_dict(ch.get("style")).stroke
                face = fi["font"]
                if getattr(face, "is_bold", False) or re.search(_WEIGHT_RE, face.name or ""):
                    stroke = 0.0  # a bold face is already heavy: an outline on top only smudges it
                else:  # a regular face made bold by an outline: keep it, but never thicker than a clean bold
                    stroke = min(stroke, float((ch.get("style") or {}).get("size") or plan["size"]) * 0.035)
                if stroke > 0:  # fake bold: outline the glyphs as the original did
                    style_size = float((ch.get("style") or {}).get("size") or plan["size"]) or plan["size"]
                    _write_stroked(doc, page, writer, plan["rgb"], morph, stroke * plan["size"] / style_size)
                else:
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
    for ch in graphics:  # images and stamps go on top of everything else
        if ch["kind"] == "whiteout":
            results[ch["id"]] = ChangeResult(id=ch["id"], applied=True, mode_used="overlay")
        else:
            results[ch["id"]] = _place_graphic(page, ch)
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
        if cell.get("runs"):
            d["runs"] = cell["runs"]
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


def _new_text_styles(old: str, new: str, run_of: list[int]) -> list[int]:
    """Give every character of ``new`` the run (style) it most likely belongs to.

    Unchanged text at the start and end keeps its own style; the edited middle
    takes the style of the text it replaces (for a pure insertion: the text it
    is typed after, or before when it follows a space).
    """
    lo, ln = len(old), len(new)
    p = 0
    while p < min(lo, ln) and old[p] == new[p]:
        p += 1
    q = 0
    while q < min(lo, ln) - p and old[lo - 1 - q] == new[ln - 1 - q]:
        q += 1
    if lo - q > p:  # replaced text: style of its first visible character
        idx = next((i for i in range(p, lo - q) if not old[i].isspace()), p)
        middle = run_of[idx]
    elif p > 0 and not old[p - 1].isspace():
        middle = run_of[p - 1]
    else:
        middle = run_of[min(p, lo - 1)]
    out = []
    for j in range(ln):
        if j < p:
            out.append(run_of[j])
        elif j >= ln - q:
            out.append(run_of[j - ln + lo])
        else:
            out.append(middle)
    return out


def _expand_runs(ch: dict[str, Any], doc: pymupdf.Document, resolver: "FontResolver", min_font_scale: float
                 ) -> tuple[list[dict[str, Any]] | None, list[str]]:
    """Write a change whose original text mixes styles as one piece per style.

    Text before the first edited run is left untouched; from there the new
    text is laid out piece by piece, each in the font, size, colour and
    weight of the run it belongs to, keeping the original spacing between runs.
    """
    runs: list[dict[str, Any]] = ch.get("runs") or []
    old = "".join(r["text"] for r in runs)
    new = (ch.get("new_text") or "").strip()
    if len(runs) < 2 or old != (ch.get("original_text") or "").strip() or "\n" in new or new == old:
        return None, []
    page = doc[int(ch["page"])]
    run_of: list[int] = []
    for k, r in enumerate(runs):
        run_of += [k] * (r["end"] - r["start"])
    if len(run_of) != len(old):
        return None, []
    styles = _new_text_styles(old, new, run_of)
    lo, ln = len(old), len(new)
    p = 0
    while p < min(lo, ln) and old[p] == new[p]:
        p += 1
    k0 = run_of[min(p, lo - 1)]
    s0 = runs[k0]["start"]  # new[:s0] == old[:s0]: untouched

    # group the rewritten text into pieces of one style; spaces stay with the piece they follow
    pieces: list[dict[str, Any]] = []
    for j in range(s0, ln):
        k = styles[j]
        if pieces and (new[j].isspace() or pieces[-1]["run"] == k):
            pieces[-1]["text"] += new[j]
        else:
            pieces.append({"run": k, "text": new[j]})

    def measure(piece: dict[str, Any], scale: float) -> None:
        run = runs[piece["run"]]
        style = _style_from_dict(run["style"])
        text = piece["text"].strip()
        info = resolver.resolve(page, style, text or run["text"].strip() or " ")
        font = info["font"]
        piece["size"] = style.size * scale
        hscale = 1.0
        ref = run["text"].strip()
        width_ref = run["rect"][2] - run["rect"][0]
        if info["substituted"] and ref and width_ref > 2:
            natural = font.text_length(ref, fontsize=style.size)
            if natural > 0:
                hscale = min(1.2, max(0.8, width_ref / natural))
        piece["hscale"] = hscale
        piece["width"] = font.text_length(text, fontsize=piece["size"]) * hscale
        trailing = len(piece["text"]) - len(piece["text"].rstrip())
        piece["space"] = font.text_length(" " * trailing, fontsize=piece["size"]) * hscale

    def gap_after(i: int, scale: float) -> float:
        a, b = pieces[i], pieces[i + 1]
        if b["run"] == a["run"] + 1:  # same boundary as in the original: keep its spacing
            return (runs[b["run"]]["rect"][0] - runs[a["run"]]["rect"][2]) * scale
        return a["space"]

    def layout(scale: float) -> float:
        for piece in pieces:
            measure(piece, scale)
        return sum(pc["width"] for pc in pieces) + sum(gap_after(i, scale) for i in range(len(pieces) - 1))

    warnings: list[str] = []
    rest = runs[k0:]
    union = list(_union(r["rect"] for r in rest))
    x_start = runs[k0]["rect"][0]
    align = ch.get("align") or "auto"
    if align == "auto":
        align = "right" if ch.get("numeric") and ch.get("at_segment_end") else "left"
    scale = 1.0
    total = layout(scale) if pieces else 0.0
    page_w = page.rect.width
    if align == "right":
        available = union[2] - max(float(ch.get("min_x", 18.0)), 18.0)
    else:
        available = float(ch.get("max_x", page_w - 18.0)) - x_start
    if pieces and total > available > 0 and not ch.get("font_size"):
        scale = max(min_font_scale, available / total)
        total = layout(scale)
        warnings.append(f"Font size reduced to {scale * 100:.0f}% so the replacement fits the available space."
                        if total <= available + 0.5 else
                        "Replacement text is longer than the available space and may overlap nearby content.")
    if align == "right":
        x_start = union[2] - total
    elif align == "center":
        x_start = (union[0] + union[2]) / 2 - total / 2

    keep = {k: v for k, v in ch.items() if k not in (
        "runs", "rows", "id", "rect", "origin", "style", "new_text", "original_text", "align", "min_x", "max_x",
        "font_size", "hscale", "at_x", "insert_only")}
    subs: list[dict[str, Any]] = []
    if not pieces:  # everything from the first edited run was deleted
        subs.append(dict(keep, id=f"{ch['id']}^0", rect=union, origin=runs[k0]["origin"], style=runs[k0]["style"],
                         original_text=old[s0:], new_text="", align="left"))
        return subs, warnings
    x = x_start
    for i, pc in enumerate(pieces):
        run = runs[pc["run"]]
        d = dict(keep, id=f"{ch['id']}^{i}", style=run["style"], new_text=pc["text"].strip(),
                 original_text=run["text"], origin=[x, run["origin"][1]], align="left", at_x=x,
                 font_size=pc["size"], hscale=pc["hscale"], min_x=x, max_x=x + pc["width"] + 1)
        if i == 0:
            d["rect"] = union  # removes all the original text from the first edited run on
        else:
            d["rect"] = [x, union[1], x + max(pc["width"], 1.0), union[3]]
            d["insert_only"] = True
        subs.append(d)
        x += pc["width"] + (gap_after(i, scale) if i + 1 < len(pieces) else 0)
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
    added_lines = [c for c in active if c.get("kind") == "add_line"]
    moved_areas = [c for c in active if c.get("kind") == "move_area"]
    form_changes = [c for c in active if c.get("kind") in FORM_KINDS]
    active_edits = [c for c in active if c.get("kind") not in ("add_line", "move_area") + FORM_KINDS]
    pristine = open_pdf(data)
    work = open_pdf(data)
    resolver = FontResolver(work)
    all_results: dict[str, ChangeResult] = {}

    # Area changes carry their layout (rows/cells): expand them into one change per edited cell.
    expanded: list[dict[str, Any]] = []
    parts_of: dict[str, list[str]] = {}
    layout_warnings: dict[str, list[str]] = {}
    def styled(c: dict[str, Any]) -> list[dict[str, Any]]:
        """Split a change over mixed-style text into one change per style (see _expand_runs)."""
        if not c.get("runs") or not (0 <= int(c["page"]) < work.page_count):
            return [c]
        try:
            pieces, warns = _expand_runs(c, work, resolver, min_font_scale)
        except Exception:  # pragma: no cover - fall back to a single style
            pieces, warns = None, []
        if pieces is None:
            return [c]
        layout_warnings.setdefault(c["id"], []).extend(warns)
        return pieces

    for ch in active_edits:
        if ch.get("kind", "text") in GRAPHIC_KINDS:
            expanded.append(ch)
            continue
        if ch.get("style_override"):
            ch = _apply_style_override(ch)
        if ch.get("rows") and 0 <= int(ch["page"]) < work.page_count:
            subs, warns = _expand_rows(ch, work, resolver)
            layout_warnings[ch["id"]] = list(warns)
            if subs is not None:
                leaves: list[dict[str, Any]] = []
                for s in subs:
                    if s.get("style_override"):  # cells inherit the override from their area change
                        s = _apply_style_override(s)
                    pieces = styled(s)
                    for w in layout_warnings.pop(s["id"], []):
                        if w not in layout_warnings[ch["id"]]:
                            layout_warnings[ch["id"]].append(w)
                    leaves.extend(pieces)
                parts_of[ch["id"]] = [s["id"] for s in leaves]
                expanded.extend(leaves)
                continue
            ch = {k: v for k, v in ch.items() if k != "rows"}
        pieces = styled(ch)
        if len(pieces) != 1 or pieces[0] is not ch:
            parts_of[ch["id"]] = [s["id"] for s in pieces]
        expanded.extend(pieces)

    by_page: dict[int, list[dict[str, Any]]] = {}
    for ch in expanded:
        if ch.get("kind") in GRAPHIC_KINDS and (ch.get("dx") or ch.get("dy")):
            # a moved box covers (and blanks) its new place, not the old one
            ox, oy = float(ch.get("dx") or 0), float(ch.get("dy") or 0)
            r = ch["rect"]
            ch = {**ch, "rect": [r[0] + ox, r[1] + oy, r[2] + ox, r[3] + oy], "dx": 0.0, "dy": 0.0}
        by_page.setdefault(int(ch["page"]), []).append(ch)

    for page_no, page_changes in sorted(by_page.items()):
        if page_no < 0 or page_no >= work.page_count:
            for ch in page_changes:
                all_results[ch["id"]] = ChangeResult(id=ch["id"], applied=False, error="Page does not exist.")
            continue
        before = _page_words(pristine[page_no])
        protected = [list(c["rect"]) for c in page_changes]
        for c in page_changes:
            if c.get("kind") in ("whiteout", "image") and (c.get("kind") == "whiteout" or c.get("cover")):
                # cutting through a line re-splits its words: the whole line counts as edited
                r = c["rect"]
                protected += [list(bb) for _t, bb in before if bb[1] < r[3] and bb[3] > r[1]]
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
            protected = protected + [r.inserted_rect for r in results.values() if r.inserted_rect]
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
            if not r or not r.applied or not ch.get("new_text") or r.mode_used != "native" \
                    or ch.get("kind", "text") != "text":
                continue
            area = pymupdf.Rect(r.inserted_rect) + (-1, -1, 1, 1)
            found = work[page_no].get_textbox(area)
            if re.sub(r"\s", "", ch["new_text"]) not in re.sub(r"\s", "", found):
                r.verified = False
                r.warnings.append("The replacement text could not be read back from the PDF. Review manually.")
        for r in results.values():
            r.requires_review = bool(r.error or not r.verified or r.overflow)
        all_results.update(results)

    # new invoice lines go in last: the content under the table moves down to make room
    if added_lines:
        moved: list[tuple[int, float, float, float]] = []
        page_of = {c["id"]: int(c.get("page", 0)) for c in active_edits}
        page_of.update({e["id"]: int(e.get("page", 0)) for e in expanded})
        added = _apply_added_lines(work, added_lines, resolver, min_font_scale, moved)
        # edits written inside the strip that moved are shown where they are now
        for page_no, y0, y1, shift in moved:
            for rid, res in all_results.items():
                r = res.inserted_rect
                if r and page_of.get(rid) == page_no and r[1] >= y0 - 0.5 and r[3] <= y1 + 0.5:
                    res.inserted_rect = [r[0], r[1] + shift, r[2], r[3] + shift]
        all_results.update(added)

    # moved areas go last: whatever is in the box now (edits included) moves with it
    if moved_areas:
        all_results.update(_apply_moved_areas(work, moved_areas))

    # form fields are filled last; flattening turns them into ordinary page content
    if form_changes:
        from app.services import forms

        all_results.update(forms.apply_form_changes(work, form_changes, ChangeResult))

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


def _apply_moved_areas(doc: pymupdf.Document, areas: list[dict[str, Any]]) -> dict[str, ChangeResult]:
    """Cut out everything inside each selected box and draw it again, unchanged, at the box's new place."""
    results: dict[str, ChangeResult] = {}
    for ch in areas:
        res = ChangeResult(id=ch["id"], applied=False, mode_used="overlay")
        results[ch["id"]] = res
        page_no = int(ch.get("page", 0))
        if not 0 <= page_no < doc.page_count:
            res.error = "Page does not exist."
            continue
        page = doc[page_no]
        box = pymupdf.Rect(ch["rect"]) & page.rect
        dx, dy = float(ch.get("dx") or 0), float(ch.get("dy") or 0)
        if box.is_empty or box.width < 1 or box.height < 1:
            res.error = "The area is empty."
            continue
        if not dx and not dy:  # not moved yet: nothing to do
            res.applied = True
            res.inserted_rect = [round(v, 2) for v in box]
            continue
        try:
            src = pymupdf.open()
            src.insert_pdf(doc, from_page=page_no, to_page=page_no)
            sp = src[0]
            w, h = sp.rect.width, sp.rect.height
            for r in (pymupdf.Rect(0, 0, w, box.y0), pymupdf.Rect(0, box.y1, w, h),
                      pymupdf.Rect(0, box.y0, box.x0, box.y1), pymupdf.Rect(box.x1, box.y0, w, box.y1)):
                if r.width > 0 and r.height > 0:
                    sp.add_redact_annot(r, fill=False, cross_out=False)
            _redact(sp, images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            page.add_redact_annot(box, fill=False, cross_out=False)
            _redact(page, images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            target = box + (dx, dy, dx, dy)
            page.show_pdf_page(target, src, 0, clip=box)
            src.close()
            res.applied = True
            res.inserted_rect = [round(v, 2) for v in target]
            if not (target & page.rect) == target:
                res.warnings.append("Part of the moved area is now outside the page.")
        except Exception as exc:  # pragma: no cover - reported to the user
            res.error = str(exc)
            res.warnings.append(f"Could not move the area: {exc}")
        res.requires_review = not res.applied
    return results


def _content_rows(page: pymupdf.Page) -> list[tuple[float, float]]:
    """Vertical extents of everything drawn on the page: words and vector shapes (rules, boxes)."""
    rows = [(w[1], w[3]) for w in page.get_text("words")]
    for d in page.get_drawings():
        r = d.get("rect")
        if r is not None and r.height < page.rect.height * 0.5:  # not a page background
            rows.append((r.y0, r.y1))
    return sorted(rows)


def _apply_added_lines(doc: pymupdf.Document, lines: list[dict[str, Any]], resolver: "FontResolver",
                       min_font_scale: float, moved: list[tuple[int, float, float, float]] | None = None,
                       ) -> dict[str, ChangeResult]:
    """Insert new invoice lines under the last line of their table.

    Everything from the end of the table down to the next large gap (the totals block) moves down by one
    row per new line, drawn exactly as before (as a form XObject of that strip); the footer stays put.
    Each new line copies the font, size, colour and column alignment of the line above it.
    """
    results: dict[str, ChangeResult] = {}
    groups: dict[tuple[int, float], list[dict[str, Any]]] = {}
    for ch in lines:
        groups.setdefault((int(ch["page"]), round(float(ch["cut_y"]), 1)), []).append(ch)
    for (page_no, cut), group in sorted(groups.items(), key=lambda kv: (kv[0][0], -kv[0][1])):
        if not 0 <= page_no < doc.page_count:
            for ch in group:
                results[ch["id"]] = ChangeResult(id=ch["id"], applied=False, error="Page does not exist.")
            continue
        page = doc[page_no]
        pitch = float(group[0]["pitch"])
        shift = pitch * len(group)
        height = page.rect.height
        # the strip that moves: from the cut down to the first gap of more than three rows
        below = [r for r in _content_rows(page) if r[0] >= cut - 0.5]
        end = cut
        for y0, y1 in below:
            if y0 > end + max(3 * pitch, 30):
                break
            end = max(end, y1)
        nxt = min((y0 for y0, _ in below if y0 > end + 0.5), default=height)
        if end + shift > min(nxt - 2, height - 8):
            for ch in group:
                results[ch["id"]] = ChangeResult(
                    id=ch["id"], applied=False,
                    error="There is no room on the page to add a line: the content under the table would run "
                          "into the text below it.", requires_review=True)
            continue
        strip = pymupdf.Rect(0, cut, page.rect.width, end + 1)
        if end > cut:
            src = pymupdf.open()
            src.insert_pdf(doc, from_page=page_no, to_page=page_no)
            sp = src[0]
            for r in (pymupdf.Rect(0, 0, sp.rect.width, strip.y0), pymupdf.Rect(0, strip.y1, sp.rect.width, height)):
                if r.height > 0:
                    sp.add_redact_annot(r, fill=False, cross_out=False)
            _redact(sp, images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            page.add_redact_annot(strip, fill=False, cross_out=False)
            _redact(page, images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            page.show_pdf_page(strip + (0, shift, 0, shift), src, 0, clip=strip)
            src.close()
            if moved is not None:
                moved.append((page_no, strip.y0, strip.y1, shift))
        for idx, ch in enumerate(group):
            dy = pitch * (idx + 1)
            # the user can nudge an added line: dx moves it right, dy moves it down (in points)
            ox = float(ch.get("dx") or 0)
            dy += float(ch.get("dy") or 0)
            inserts = []
            for n, cell in enumerate(ch.get("cells") or []):
                if not str(cell.get("text", "")).strip():
                    continue
                r = cell["rect"]
                cx = ox + float(cell.get("dx") or 0)  # a part of the line can be moved on its own
                cy = dy + float(cell.get("dy") or 0)
                inserts.append({
                    "id": f"{ch['id']}-{n}", "kind": "text", "page": page_no, "insert_only": True,
                    "rect": [r[0] + cx, r[1] + cy, r[2] + cx, r[3] + cy], "new_text": cell["text"], "original_text": "",
                    "origin": [cell["origin"][0] + cx, cell["origin"][1] + cy], "style": cell["style"],
                    "align": cell.get("align") or "left", "min_x": cell.get("min_x", r[0] - 50) + cx,
                    "max_x": cell.get("max_x", r[2] + 50) + cx, "hscale": 1.0,
                })
            sub = _apply_page(doc, page_no, inserts, resolver, False, min_font_scale) if inserts else {}
            failed = [r for r in sub.values() if not r.applied]
            rects = [r.inserted_rect for r in sub.values() if r.inserted_rect]
            res = ChangeResult(id=ch["id"], applied=not failed, mode_used="insert",
                               inserted_rect=list(_union(rects)) if rects else None,
                               error=failed[0].error if failed else None)
            for r in sub.values():
                res.warnings += [w for w in r.warnings if w not in res.warnings]
                res.font_used = res.font_used or r.font_used
                res.font_substituted = res.font_substituted or r.font_substituted
            if end > cut:
                res.warnings.append(f"The content under the table moved down {shift:.0f}pt to make room.")
            res.requires_review = not res.applied
            results[ch["id"]] = res
    return results


# --------------------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------------------


def page_texts(data: bytes) -> list[str]:
    doc = open_pdf(data)
    texts = [p.get_text("text") for p in doc]
    doc.close()
    return texts


def compare_documents(a: bytes, b: bytes) -> list[dict[str, Any]]:
    """Line-level text diff per page between two PDF versions, with where each line sits.

    removed/added keep the plain text lines; removed_lines/added_lines add their
    rectangles (on the page of version a and b respectively) for highlighting.
    """
    import difflib

    da, db_ = open_pdf(a), open_pdf(b)
    try:
        la, lb = extract_lines(da), extract_lines(db_)
        pages = max(da.page_count, db_.page_count)
    finally:
        da.close()
        db_.close()
    result = []
    for i in range(pages):
        pa = [ln for ln in la if ln.page == i and ln.text.strip()]
        pb = [ln for ln in lb if ln.page == i and ln.text.strip()]
        ta = [" ".join(ln.text.split()) for ln in pa]
        tb = [" ".join(ln.text.split()) for ln in pb]
        removed, added = [], []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
            if tag in ("replace", "delete"):
                removed += [{"text": ta[k], "rect": [round(v, 2) for v in pa[k].bbox]} for k in range(i1, i2)]
            if tag in ("replace", "insert"):
                added += [{"text": tb[k], "rect": [round(v, 2) for v in pb[k].bbox]} for k in range(j1, j2)]
        if removed or added:
            result.append({"page": i, "removed": [r["text"] for r in removed], "added": [r["text"] for r in added],
                           "removed_lines": removed, "added_lines": added})
    return result
