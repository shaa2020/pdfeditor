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
