"""OCR support for scanned PDFs (Tesseract via pytesseract).

OCR output is stored per page as a list of words with PDF-space bounding boxes
and a confidence score (0-100) so that the UI can communicate uncertainty.
"""

from __future__ import annotations

import io
import shutil
from typing import Any

import pymupdf

from app.core.config import get_settings


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _languages(requested: str) -> str:
    try:
        import pytesseract

        installed = set(pytesseract.get_languages(config=""))
    except Exception:
        return "eng"
    langs = [lang for lang in requested.split("+") if lang in installed]
    return "+".join(langs) or "eng"


def ocr_document(data: bytes, pages: list[int] | None = None) -> dict[int, list[dict[str, Any]]]:
    """Run OCR on the given pages (default: all) and return words per page."""
    if not ocr_available():
        raise RuntimeError("OCR engine (tesseract) is not installed on the server.")
    import pytesseract
    from PIL import Image

    settings = get_settings()
    lang = _languages(settings.ocr_language)
    dpi = settings.ocr_dpi
    doc = pymupdf.open(stream=data, filetype="pdf")
    result: dict[int, list[dict[str, Any]]] = {}
    try:
        for page in doc:
            if pages is not None and page.number not in pages:
                continue
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            info = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
            scale = 72.0 / dpi
            # pixmap coordinates are in the rotated (displayed) space -> map back to PDF space
            derot = page.derotation_matrix
            words: list[dict[str, Any]] = []
            for i, text in enumerate(info["text"]):
                text = (text or "").strip()
                if not text:
                    continue
                conf = float(info["conf"][i])
                x, y, w, h = info["left"][i], info["top"][i], info["width"][i], info["height"][i]
                r = pymupdf.Rect(x * scale, y * scale, (x + w) * scale, (y + h) * scale) * derot
                words.append(
                    {
                        "text": text,
                        "bbox": [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)],
                        "conf": conf,
                        "line_key": f"{info['block_num'][i]}-{info['par_num'][i]}-{info['line_num'][i]}",
                    }
                )
            result[page.number] = words
    finally:
        doc.close()
    return result


def ocr_summary(ocr: dict[int, list[dict[str, Any]]]) -> dict[str, Any]:
    confs = [w["conf"] for words in ocr.values() for w in words if w["conf"] >= 0]
    avg = sum(confs) / len(confs) if confs else 0.0
    low = sum(1 for c in confs if c < 70)
    return {
        "words": len(confs),
        "average_confidence": round(avg, 1),
        "low_confidence_words": low,
        "quality": "good" if avg >= 85 else "fair" if avg >= 70 else "poor",
    }
