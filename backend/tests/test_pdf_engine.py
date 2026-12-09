"""Unit tests for the PDF editing engine."""

import pymupdf
import pytest

from app.services import pdf_engine as E
from app.services.samples import make_invoice, make_scanned


@pytest.fixture
def invoice():
    return make_invoice()


def page_text(data: bytes, page: int = 0) -> str:
    return E.open_pdf(data)[page].get_text()


def test_analyse_native_pdf(invoice):
    a = E.analyse_pdf(invoice)
    assert a.page_count == 1
    assert not a.is_scanned and not a.needs_ocr
    assert not a.is_encrypted and not a.has_javascript


def test_analyse_detects_scanned_pdf(invoice):
    a = E.analyse_pdf(make_scanned(invoice))
    assert a.is_scanned and a.needs_ocr
    assert any("OCR" in w for w in a.warnings)


def test_analyse_rejects_non_pdf():
    with pytest.raises(E.PDFValidationError):
        E.analyse_pdf(b"this is not a pdf")


def test_find_matches_across_words(invoice):
    doc = E.open_pdf(invoice)
    matches = E.find_matches(doc, "ABC Company B.V.")
    assert len(matches) == 2  # header + footer
    assert all(m.text == "ABC Company B.V." for m in matches)


def test_find_case_sensitivity_and_whole_word(invoice):
    doc = E.open_pdf(invoice)
    assert len(E.find_matches(doc, "abc company b.v.", case_sensitive=True)) == 0
    assert len(E.find_matches(doc, "abc company b.v.", case_sensitive=False)) == 2
    # "Company" appears inside "abc-company.nl" only as part of a larger token when not whole-word
    partial = E.find_matches(doc, "compan", whole_word=False)
    assert partial and all(m.is_partial_word for m in partial)
    assert E.find_matches(doc, "compan", whole_word=True) == []


def test_native_replacement_preserves_unrelated_text(invoice):
    doc = E.open_pdf(invoice)
    m = E.find_matches(doc, "INV-2026-001")[0]
    change = E.change_from_match(m, "INV-2026-099", source="test")
    out, results = E.apply_changes(invoice, [change])
    text = page_text(out)
    assert "INV-2026-099" in text and "INV-2026-001" not in text
    for keep in ("Jansen Retail B.V.", "€ 605.00", "15-01-2026", "NL91ABNA0417164300", "Consulting services"):
        assert keep in text
    r = results[0]
    assert r.applied and r.mode_used == "native" and r.verified and not r.requires_review


def test_original_bytes_not_modified(invoice):
    before = bytes(invoice)
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "PO-7781")[0], "PO-1234", source="test")
    E.apply_changes(invoice, [change])
    assert invoice == before


def test_layout_preserved(invoice):
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "Jansen Retail B.V.")[0], "De Vries Retail B.V.", source="t")
    out, _ = E.apply_changes(invoice, [change])
    a, b = E.open_pdf(invoice), E.open_pdf(out)
    assert a.page_count == b.page_count
    assert a[0].rect == b[0].rect and a[0].rotation == b[0].rotation
    # vector drawings (logo rectangle, table lines) are kept
    assert len(a[0].get_drawings()) == len(b[0].get_drawings())


def test_right_aligned_amount_stays_aligned(invoice):
    doc = E.open_pdf(invoice)
    m = E.find_matches(doc, "€ 300.00")[0]
    assert m.numeric and m.at_segment_end
    change = E.change_from_match(m, "€ 1,300.00", source="t")
    out, results = E.apply_changes(invoice, [change])
    assert abs(results[0].inserted_rect[2] - m.rect[2]) < 0.5  # right edges line up
    assert "€ 1,300.00" in page_text(out)


def test_rejected_changes_are_ignored(invoice):
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "PO-7781")[0], "PO-0000", source="t")
    change["status"] = "rejected"
    out, results = E.apply_changes(invoice, [change])
    assert results == [] and "PO-7781" in page_text(out)


def test_overlay_mode(invoice):
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "PO-7781")[0], "PO-5555", source="t")
    change["mode"] = "overlay"
    out, results = E.apply_changes(invoice, [change])
    assert results[0].mode_used == "overlay"
    assert "PO-5555" in page_text(out)


def test_overflow_is_flagged(invoice):
    doc = E.open_pdf(invoice)
    m = E.find_matches(doc, "ABC Company B.V.")[1]  # footer, followed by '|'
    change = E.change_from_match(m, "A Much Much Longer Company Name International B.V.", source="t")
    _, results = E.apply_changes(invoice, [change])
    assert results[0].overflow and results[0].requires_review


def test_multi_page_document():
    data = make_invoice(pages=3)
    doc = E.open_pdf(data)
    matches = E.find_matches(doc, "ABC Company B.V.")
    assert {m.page for m in matches} == {0, 1, 2}
    changes = [E.change_from_match(m, "XYZ B.V.", source="t") for m in matches]
    out, results = E.apply_changes(data, changes)
    assert all(r.applied for r in results)
    o = E.open_pdf(out)
    assert all("ABC Company B.V." not in p.get_text() for p in o)
    assert "Terms and conditions - page 3" in o[2].get_text()


def test_text_in_rect(invoice):
    doc = E.open_pdf(invoice)
    m = E.find_matches(doc, "PO-7781")[0]
    r = m.rect
    info = E.text_in_rect(doc, 0, [r[0] - 1, r[1] - 1, r[2] + 1, r[3] + 1])
    assert info["text"] == "PO-7781" and info["has_text"]


def test_unicode_replacement(invoice):
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "Stationsplein 5")[0], "Ĳsselstraße 7", source="t")
    out, results = E.apply_changes(invoice, [change])
    assert results[0].applied
    assert "sselstra" in page_text(out)


def test_compare_documents(invoice):
    doc = E.open_pdf(invoice)
    change = E.change_from_match(E.find_matches(doc, "PO-7781")[0], "PO-1111", source="t")
    out, _ = E.apply_changes(invoice, [change])
    diff = E.compare_documents(invoice, out)
    assert diff and "PO-7781" in diff[0]["removed"] and "PO-1111" in diff[0]["added"]


def test_invalid_page_reported(invoice):
    change = {"id": "x", "page": 5, "rect": [0, 0, 10, 10], "new_text": "a", "original_text": "b"}
    _, results = E.apply_changes(invoice, [change])
    assert not results[0].applied and results[0].error


def test_replacement_stays_on_its_line_with_offset_cropbox_and_rotation():
    """Pages with an asymmetric CropBox (print exports, some accounting/scanner software), with or
    without rotation, used to get the replacement text drawn on a different line."""
    import pymupdf
    from app.services import pdf_engine as pe
    from app.services.samples import make_invoice

    base = pymupdf.open(stream=make_invoice(invoice_number="INV-2026-555"))
    for rotation in (0, 90, 180, 270):
        doc = pymupdf.open()
        doc.insert_pdf(base)
        page = doc[0]
        mb = page.mediabox
        page.set_cropbox(pymupdf.Rect(20, 30, mb.width - 10, mb.height - 20))
        page.set_rotation(rotation)
        data = doc.tobytes()
        m = pe.find_matches(pe.open_pdf(data), "INV-2026-555")[0]
        change = pe.change_from_match(m, "INV-2026-999", source="test")
        change["status"] = "approved"
        out, results = pe.apply_changes(data, [change])
        assert results[0].applied
        new = pe.find_matches(pe.open_pdf(out), "INV-2026-999")
        assert len(new) == 1, rotation
        assert abs(new[0].origin[0] - m.origin[0]) < 0.6 and abs(new[0].origin[1] - m.origin[1]) < 0.6, (
            rotation, m.origin, new[0].origin)
        assert not pe.find_matches(pe.open_pdf(out), "INV-2026-555"), rotation


def _table_pdf() -> bytes:
    """Two right-aligned columns (price, amount), a note column and a paragraph above."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    font = pymupdf.Font("helv")
    writer = pymupdf.TextWriter(page.rect)
    para = ["Wij danken u hartelijk voor uw bestelling. De goederen worden",
            "geleverd volgens onze algemene voorwaarden, die op aanvraag",
            "kosteloos worden toegezonden en ook op onze website te vinden zijn."]
    for i, line in enumerate(para):
        writer.append((40, 60 + i * 13.5), line, font=font, fontsize=10)
    rows = [("€29,75 /kg", "€265,37"), ("€31,50 /kg", "€770,49"), ("€8,25 /kg", "€16,50")]
    for i, (price, amount) in enumerate(rows):
        y = 140 + i * 13
        for text, right in ((price, 260), (amount, 340)):
            writer.append((right - font.text_length(text, fontsize=10), y), text, font=font, fontsize=10)
        writer.append((380, y), "Laag", font=font, fontsize=8)
    writer.write_text(page)
    return doc.tobytes()


def _spans(data: bytes) -> list[tuple]:
    page = pymupdf.open(stream=data)[0]
    return [(round(s["bbox"][0], 1), round(s["bbox"][2], 1), round(s["origin"][1], 1), s["text"])
            for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]]


def _area_change(data: bytes, rect, new_text_fn):
    doc = E.open_pdf(data)
    info = E.text_in_rect(doc, 0, rect)
    return info, {"id": "a1", "page": 0, "rect": info["rect"], "original_text": info["text"],
                  "new_text": new_text_fn(info["text"]), "mode": "auto", "align": "left", "style": info["style"],
                  "origin": info["origin"], "rows": info["rows"], "status": "approved"}


def _span_box(spans, text):
    return next(s[:3] for s in spans if s[3].strip() == text)


def test_area_edit_keeps_table_cells_in_place():
    data = _table_pdf()
    info, ch = _area_change(data, [150, 128, 350, 158], lambda t: t)
    assert info["text"] == "€29,75 /kg   €265,37\n€31,50 /kg   €770,49"
    before = _spans(data)
    for typed in ("€37.75 /kg   €336.73\n€37.50 /kg   €917.25",   # columns spaced apart
                  "€37.75 /kg €336.73\n€37.50 /kg €917.25"):     # single spaces: matched by word count
        ch["new_text"] = typed
        out, res = E.apply_changes(data, [ch])
        assert res[0].applied and not res[0].warnings, res[0].warnings
        after = _spans(out)
        for old, new in (("€29,75 /kg", "€37.75 /kg"), ("€265,37", "€336.73"), ("€31,50 /kg", "€37.50 /kg"),
                         ("€770,49", "€917.25")):
            o, n = _span_box(before, old), _span_box(after, new)
            # right-aligned columns keep their right edge and baseline
            assert abs(o[1] - n[1]) < 0.6 and abs(o[2] - n[2]) < 0.1, (old, o, n)
        assert _span_box(after, "€16,50") == _span_box(before, "€16,50")
        assert sum(1 for s in after if s[3] == "Laag") == 3


def test_area_edit_only_rewrites_changed_cells():
    data = _table_pdf()
    _, ch = _area_change(data, [150, 128, 350, 158], lambda t: t.replace("€770,49", "€999,99"))
    out, res = E.apply_changes(data, [ch])
    gone = set(_spans(data)) - set(_spans(out))
    assert [g[3] for g in gone] == ["€770,49"]


def test_area_edit_rewraps_paragraph_on_original_lines():
    data = _table_pdf()
    longer = ("Wij danken u voor uw bestelling. Alle goederen worden zorgvuldig verpakt en binnen twee werkdagen "
              "geleverd volgens onze algemene leveringsvoorwaarden, die u op aanvraag kosteloos ontvangt.")
    _, ch = _area_change(data, [30, 45, 420, 95], lambda t: longer)
    out, res = E.apply_changes(data, [ch])
    assert res[0].applied
    lines = [s for s in _spans(out) if s[2] < 120]
    assert len(lines) >= 3
    assert {s[0] for s in lines} == {40.0}                      # same left margin
    assert [s[2] for s in lines[:3]] == [60.0, 73.5, 87.0]     # original baselines
    right_edge = max(s[1] for s in _spans(data) if s[2] < 120)
    assert all(s[1] <= right_edge + 1 for s in lines)           # wrapped within the original width
    assert " ".join(s[3] for s in lines) == longer


def test_area_edit_never_merges_rows():
    data = _table_pdf()
    _, ch = _area_change(data, [150, 128, 350, 158], lambda t: "€37.75 €336.73\n€37.50 /kg   €917.25")
    out, res = E.apply_changes(data, [ch])
    after = _spans(out)
    assert any("columns did not match" in w for w in res[0].warnings)
    row1 = _span_box(after, "€37.75 €336.73")
    assert abs(row1[2] - 140) < 0.1
    assert abs(_span_box(after, "€917.25")[1] - _span_box(_spans(data), "€770,49")[1]) < 0.6


def test_find_replace_detects_right_aligned_column():
    data = _table_pdf()
    doc = E.open_pdf(data)
    m = E.find_matches(doc, "€265,37")[0]
    assert m.align == "right"
    ch = E.change_from_match(m, "€1.265,37", source="test")
    ch["status"] = "approved"
    out, _ = E.apply_changes(data, [ch])
    assert abs(_span_box(_spans(out), "€1.265,37")[1] - _span_box(_spans(data), "€265,37")[1]) < 0.6


def test_substitute_font_is_scaled_to_original_width(monkeypatch):
    """When the stand-in font is wider/narrower, the replacement is scaled so the original text width is kept."""
    data = _table_pdf()
    doc = E.open_pdf(data)
    m = E.find_matches(doc, "€265,37")[0]
    ch = E.change_from_match(m, "€265,38", source="test")
    ch["status"] = "approved"
    ch["style"] = dict(ch["style"], font="Georgia")  # unavailable: a Times stand-in is narrower
    monkeypatch.setattr(E, "FONT_DIRS", [])
    monkeypatch.setattr(E, "_font_index", None)
    out, res = E.apply_changes(data, [ch])
    assert res[0].font_substituted and "Times" in res[0].font_used
    o, n = _span_box(_spans(data), "€265,37"), _span_box(_spans(out), "€265,38")
    assert abs((n[1] - n[0]) - (o[1] - o[0])) < 1.0, (o, n)


# --- styles: bold, colour, weight, fake bold, mixed styles, scans -------------


def _edit(data: bytes, find: str, new: str) -> pymupdf.Document:
    doc = E.open_pdf(data)
    m = E.find_matches(doc, find, lines=E.extract_lines(doc))[0]
    out, _ = E.apply_changes(data, [E.change_from_match(m, new, source="test") | {"status": "approved"}])
    return E.open_pdf(out)


def _span(doc: pymupdf.Document, text: str) -> dict:
    flags = pymupdf.TEXTFLAGS_DICT | pymupdf.TEXT_COLLECT_STYLES
    for b in doc[0].get_text("rawdict", flags=flags)["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                if text in "".join(c["c"] for c in s["chars"]):
                    return s
    raise AssertionError(f"{text!r} not found")


def test_edit_keeps_bold_and_colour():
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "Amount Due", fontname="hebo", fontsize=14, color=(0.8, 0.1, 0.1))
    s = _span(_edit(d.tobytes(), "Amount Due", "Balance Due"), "Balance Due")
    assert "Bold" in s["font"] and s["color"] == 0xCC1A1A


def test_fake_bold_outline_is_kept():
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "Fake bold", fontname="helv", fontsize=13,
                             render_mode=2, border_width=0.04)
    out = _edit(d.tobytes(), "Fake bold", "Still bold")
    strokes = [t for t in out[0].get_texttrace() if t["type"] == 1]
    assert strokes and "Still bold" == "".join(chr(c[0]) for c in strokes[0]["chars"])


def test_font_name_weight_parsing():
    assert E._split_style("ArialMT-BoldItalic") == ("arial", "bi")
    assert E._split_style("JetBrains Mono SemiBold") == ("jetbrainsmono", "semibold")
    assert E._split_style("Montserrat-ExtraBoldItalic") == ("montserrat", "extraboldi")


def test_mixed_style_line_keeps_each_style():
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((72, 100), "Customer:", fontname="helv", fontsize=12)
    p.insert_text((140, 100), "John Smith", fontname="hebo", fontsize=12, color=(0.1, 0.2, 0.7))
    out = _edit(d.tobytes(), "Customer: John Smith", "Customer: Jane Public")
    label, value = _span(out, "Customer:"), _span(out, "Jane Public")
    assert "Bold" not in label["font"] and label["color"] == 0
    assert "Bold" in value["font"] and value["color"] == 0x1A33B3


def test_scanned_words_get_colour_and_weight():
    src = pymupdf.open()
    p = src.new_page(width=400, height=200)
    p.insert_text((40, 60), "Regular words", fontname="helv", fontsize=16)
    p.insert_text((40, 110), "Bold red words", fontname="hebo", fontsize=16, color=(0.8, 0.07, 0.07))
    pix = p.get_pixmap(dpi=200)
    scan = pymupdf.open()
    sp = scan.new_page(width=400, height=200)
    sp.insert_image(sp.rect, pixmap=pix)
    doc = E.open_pdf(scan.tobytes())
    # word boxes as tesseract would report them, taken from the vector original
    words = [{"text": w[4], "bbox": list(w[:4]), "conf": 95, "line_key": f"{w[5]}-{w[6]}"}
             for w in p.get_text("words")]
    lines = E.extract_lines(doc, {0: words})
    by_text = {ln.text.strip(): ln.styles for ln in lines}
    assert not by_text["Regular words"][0].bold and by_text["Regular words"][0].color == 0
    red = by_text["Bold red words"][0]
    assert red.bold and red.color >> 16 > 0xA0 and red.color & 0xFFFF < 0x3030
