"""Editing workflow shared by the single-document editor and the bulk editor.

An ``EditingJob`` contains one item (single editor) or many items (bulk). Each
item stores its proposed change list. Changes move through the states
``pending`` -> ``approved`` | ``rejected``. Only approved changes are written when
an item is committed, and committing always creates a *new* document version.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Document, EditingJob, EditingJobItem, User
from app.services import documents as doc_service
from app.services import calculation as calc_service
from app.services import pdf_engine
from app.services.audit import audit
from app.services.rules import propose_changes, rule_applies
from app.services.validation import compare_field_sets, validate_invoice

# --------------------------------------------------------------------------------------
# Preview cache (rendering a preview is cheap, but PDF.js may request it repeatedly)
# --------------------------------------------------------------------------------------

_preview_cache: OrderedDict[str, tuple[bytes, list[dict[str, Any]]]] = OrderedDict()
_cache_lock = threading.Lock()


def _cache_key(version_id: Any, changes: list[dict[str, Any]]) -> str:
    payload = json.dumps([version_id and str(version_id), changes], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


# --------------------------------------------------------------------------------------
# Image assets (logos, signatures) are stored once and referenced from changes
# --------------------------------------------------------------------------------------

_asset_cache: OrderedDict[str, bytes] = OrderedDict()


def save_image_asset(data: bytes) -> str:
    from app.services.storage import get_storage

    key = f"assets/{hashlib.sha256(data).hexdigest()}.img"
    get_storage().save(key, data)
    return key


def _asset_bytes(key: str) -> bytes:
    from app.services.storage import get_storage

    with _cache_lock:
        if key in _asset_cache:
            return _asset_cache[key]
    data = get_storage().read(key)
    with _cache_lock:
        _asset_cache[key] = data
        while len(_asset_cache) > 32:
            _asset_cache.popitem(last=False)
    return data


def with_assets(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach image bytes to image changes (in memory only, never stored in the change)."""
    out = []
    for c in changes:
        if c.get("kind") == "image" and c.get("asset_key"):
            try:
                c = {**c, "image_bytes": _asset_bytes(c["asset_key"])}
            except Exception:  # noqa: BLE001 - reported by the engine as a missing image
                pass
        out.append(c)
    return out


def render_preview(item: EditingJobItem, include_pending: bool = True) -> tuple[bytes, list[dict[str, Any]]]:
    doc = item.document
    version = next((v for v in doc.versions if v.id == item.base_version_id), None) or doc.current_version
    allowed = {"approved", "pending"} if include_pending else {"approved"}
    changes = [c for c in item.changes or [] if c.get("status") in allowed]
    key = _cache_key(version.id, changes)
    with _cache_lock:
        if key in _preview_cache:
            _preview_cache.move_to_end(key)
            return _preview_cache[key]
    data = doc_service.read_version(version)
    out, results = pdf_engine.apply_changes(data, with_assets(changes), min_font_scale=get_settings().min_font_scale)
    value = (out, [r.to_dict() for r in results])
    with _cache_lock:
        _preview_cache[key] = value
        while len(_preview_cache) > 64:
            _preview_cache.popitem(last=False)
    return value


# --------------------------------------------------------------------------------------
# Building changes
# --------------------------------------------------------------------------------------


def base_bytes(item: EditingJobItem) -> bytes:
    doc = item.document
    version = next((v for v in doc.versions if v.id == item.base_version_id), None) or doc.current_version
    return doc_service.read_version(version)


def change_for_field(field_match: dict[str, Any], new_value: str, field_type: str) -> dict[str, Any]:
    known = {f.name for f in dataclasses.fields(pdf_engine.Match)}
    match = pdf_engine.Match(**{k: v for k, v in field_match.items() if k in known})
    change = pdf_engine.change_from_match(match, new_value, source="field", field_type=field_type)
    if field_type in ("subtotal", "vat_amount", "total", "line_item_amount", "line_item_unit_price",
                      "line_item_quantity", "vat_percentage"):
        change["warnings"].append("Financial value: the figures that follow from it are recalculated automatically. Check them in the Changes tab.")
        change["needs_review"] = True
    return change


def change_for_region(item: EditingJobItem, page: int, rect: list[float], new_text: str,
                      mode: str = "auto") -> dict[str, Any]:
    data = base_bytes(item)
    pdf, lines = doc_service.lines_for(item.document, data)
    if page < 0 or page >= pdf.page_count:
        raise ValueError("Page does not exist.")
    info = pdf_engine.text_in_rect(pdf, page, rect, lines)
    page_width = pdf[page].rect.width
    pdf.close()
    warnings = []
    is_ocr = item.document.is_scanned or (item.document.ocr_done and not info["has_text"])
    if not info["has_text"]:
        warnings.append("No selectable text was found in this area; the replacement will be placed as an overlay.")
    r = info["rect"]
    return {
        "id": pdf_engine.new_change_id(),
        "page": page,
        "rect": r,
        "original_text": info["text"],
        "new_text": new_text,
        "mode": "overlay" if (not info["has_text"] or is_ocr) else mode,
        "align": "left",
        "font_size": None,
        "dx": 0.0,
        "dy": 0.0,
        "style": info["style"],
        "origin": info["origin"],
        "min_x": max(18.0, r[0] - 2),
        "max_x": page_width - 18.0,
        "numeric": pdf_engine.is_numeric_text(info["text"]),
        "at_segment_end": False,
        "context": info["text"],
        "source": "manual",
        "ocr": is_ocr,
        "confidence": None,
        "status": "pending",
        "warnings": warnings,
        "needs_review": bool(warnings),
        "rows": info.get("rows") or None,  # layout of the selection: kept cell by cell when applied
    }


def _base_change(page: int, rect: list[float], **kw: Any) -> dict[str, Any]:
    return {
        "id": pdf_engine.new_change_id(), "kind": "text", "page": page, "rect": [round(v, 2) for v in rect],
        "original_text": "", "new_text": "", "mode": "overlay", "align": "left", "font_size": None,
        "dx": 0.0, "dy": 0.0, "style": None, "origin": None, "source": "manual", "ocr": False,
        "confidence": None, "status": "pending", "warnings": [], "needs_review": False, "context": "", **kw,
    }


def _page_size(item: EditingJobItem, page: int) -> tuple[float, float]:
    pdf = pdf_engine.open_pdf(base_bytes(item))
    try:
        if page < 0 or page >= pdf.page_count:
            raise ValueError("Page does not exist.")
        return pdf[page].rect.width, pdf[page].rect.height
    finally:
        pdf.close()


def change_insert_text(item: EditingJobItem, page: int, x: float, y: float, text: str, *, font: str, size: float,
                       color: int, bold: bool, italic: bool) -> dict[str, Any]:
    """New text where there was none (an empty spot on the page)."""
    w, _h = _page_size(item, page)
    width = pymupdf_text_width(text, size, bold)
    return _base_change(
        page, [x, y - size * 0.8, x + width, y + size * 0.25], source="insert", new_text=text,
        origin=[x, y], insert_only=True, min_x=max(0.0, x - 2), max_x=w - 6,
        style={"font": "Helvetica", "size": size, "color": color, "flags": 0},
        style_override={"font": font, "bold": bold, "italic": italic, "color": color},
    )


def pymupdf_text_width(text: str, size: float, bold: bool = False) -> float:
    import pymupdf

    return pymupdf.Font("hebo" if bold else "helv").text_length(text, fontsize=size)


def change_graphic(item: EditingJobItem, kind: str, page: int, rect: list[float], **kw: Any) -> dict[str, Any]:
    w, h = _page_size(item, page)
    x0, y0, x1, y1 = rect
    x0, x1 = sorted((max(0.0, x0), min(w, x1)))
    y0, y1 = sorted((max(0.0, y0), min(h, y1)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise ValueError("The area is too small.")
    marks = {"check": "Tick", "cross": "Cross", "dot": "Dot", "circle": "Circle", "strike": "Strike-through"}
    labels = {"move_area": "Moved area", "whiteout": "White-out", "stamp": f"Stamp: {kw.get('new_text', '')}",
              "image": kw.pop("label", "Image"), "mark": marks.get(kw.get("mark") or "check", "Mark"),
              "comb": f"Letter boxes: {kw.get('new_text', '')}"}
    return _base_change(page, [x0, y0, x1, y1], kind=kind, source=kind, field_label=labels[kind], **kw)


def region_text(item: EditingJobItem, page: int, rect: list[float]) -> dict[str, Any]:
    """Text in a selected area as it will be edited: lines on separate rows, columns spaced apart."""
    data = base_bytes(item)
    pdf, lines = doc_service.lines_for(item.document, data)
    if page < 0 or page >= pdf.page_count:
        raise ValueError("Page does not exist.")
    info = pdf_engine.text_in_rect(pdf, page, rect, lines)
    pdf.close()
    rows = info.get("rows") or []
    return {"text": info["text"] if info["has_text"] else "", "has_text": info["has_text"],
            "rows": len(rows), "columns": max((len(r) for r in rows), default=0)}


def find_replace_changes(item: EditingJobItem, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    data = base_bytes(item)
    pdf, lines = doc_service.lines_for(item.document, data)
    changes = propose_changes(pdf, lines, rules, review_threshold=get_settings().review_match_threshold)
    pdf.close()
    return changes


def rules_for_item(job: EditingJob, item: EditingJobItem) -> list[dict[str, Any]]:
    overrides = item.rule_overrides or {}
    disabled = {str(x) for x in overrides.get("disabled_rule_ids", [])}
    result = []
    for r in job.rules:
        rd = {
            "id": str(r.id), "find": r.find, "replace": r.replace, "case_sensitive": r.case_sensitive,
            "whole_word": r.whole_word, "enabled": r.enabled, "scope": r.scope,
            "document_ids": [str(d) for d in (r.document_ids or [])],
            "company_id": str(r.company_id) if r.company_id else None,
        }
        if rd["id"] in disabled:
            continue
        if rule_applies(rd, str(item.document_id), str(item.document.company_id) if item.document.company_id else None):
            result.append(rd)
    for i, extra in enumerate(overrides.get("extra_rules", [])):
        if extra.get("enabled", True) and (extra.get("find") or "").strip():
            result.append({**extra, "id": extra.get("id") or f"doc-{i}", "scope": "all"})
    return result


def preview_item_rules(job: EditingJob, item: EditingJobItem) -> None:
    """(Re)compute rule-based changes for one bulk item, keeping manual decisions where possible."""
    rules = rules_for_item(job, item)
    previous = {(c.get("rule_id"), c["page"], tuple(c["rect"])): c for c in item.changes or []
                if c.get("source") == "rule"}
    manual = [c for c in item.changes or [] if c.get("source") != "rule"]
    proposed = find_replace_changes(item, rules) if rules else []
    for c in proposed:
        prev = previous.get((c.get("rule_id"), c["page"], tuple(c["rect"])))
        if prev and prev.get("decided") and prev.get("new_text") == c["new_text"]:
            c["status"] = prev["status"]
            c["decided"] = True
    item.changes = manual + proposed
    item.error = None
    pending = [c for c in item.changes if c["status"] == "pending"]
    approved = [c for c in item.changes if c["status"] == "approved"]
    if pending:
        item.status = "requires_review"
    elif approved:
        item.status = "pending_approval"
    else:
        item.status = "no_changes"


# --------------------------------------------------------------------------------------
# Committing
# --------------------------------------------------------------------------------------


def commit_item(db: Session, item: EditingJobItem, user: User | None, *, rules: list[dict[str, Any]] | None = None,
                approvals: list[dict[str, Any]] | None = None) -> None:
    """Apply approved changes and store the result as a new document version."""
    doc: Document = item.document
    approved = [c for c in item.changes or [] if c.get("status") == "approved"]
    item.attempts = (item.attempts or 0) + 1
    item.started_at = datetime.now(timezone.utc)
    if not approved:
        item.status = "no_changes"
        item.finished_at = datetime.now(timezone.utc)
        return
    data = base_bytes(item)
    out, results = pdf_engine.apply_changes(data, with_assets(approved), min_font_scale=get_settings().min_font_scale)
    result_dicts = [r.to_dict() for r in results]
    failed = [r for r in results if not r.applied]
    lines = {c["id"] for c in approved if c.get("kind") == "add_line"}
    line_failed = next((r for r in failed if r.id in lines), None)
    if line_failed:  # the totals already count the new line: saving without it would be wrong
        raise RuntimeError("A new line could not be added: " + (line_failed.error or "unknown error")
                           + " Reject or delete that line to save the other changes.")
    if failed and len(failed) == len(results):
        raise RuntimeError("None of the approved changes could be applied: " + (failed[0].error or "unknown error"))

    base_records = list(_fields_for_version(db, doc, item.base_version_id or doc.current_version_id))
    original_fields = doc_service.fields_from_records(base_records)
    applied_ids = {r.id for r in results if r.applied}
    calculation = calc_service.build_record(
        [calc_service.record_dict(r) for r in base_records],
        [c for c in approved if c.get("id") in applied_ids or not applied_ids])
    version = doc_service.create_version(
        db, doc, out, kind="edited", user=user, changes=approved, results=result_dicts, rules=rules,
        note=f"{len(approved)} change(s) applied", job_id=item.job_id, based_on=item.base_version_id,
        approvals=approvals, calculation=calculation or None,
    )
    edited_fields = doc_service.detect_and_store_fields(db, doc, version, out)
    validation = validate_invoice(edited_fields, is_invoice=doc.category in doc_service.INVOICE_CATEGORIES,
                                  company=doc.company)
    validation += compare_field_sets(original_fields, edited_fields)
    doc.validation = validation
    summary = doc.field_summary or {}
    doc.invoice_number = summary.get("invoice_number") or doc.invoice_number
    item.results = result_dicts
    item.validation = validation
    item.result_version_id = version.id
    item.finished_at = datetime.now(timezone.utc)
    review = any(r.requires_review for r in results) or any(v["code"] == "field_disappeared" for v in validation)
    item.status = "requires_review" if review else "completed"
    doc.status = "requires_review" if review else "completed"
    audit(db, user, "document.edited", "document", doc.id, company_id=doc.company_id,
          summary=f"{len(approved)} change(s) applied to {doc.filename} (version {version.version_number})",
          details={"version": version.version_number, "job_id": str(item.job_id),
                   "changes": [{"from": c["original_text"], "to": c["new_text"], "page": c["page"] + 1}
                               for c in approved],
                   "approvals": approvals,
                   **({"calculation": calculation} if calculation else {})})


def _fields_for_version(db: Session, doc: Document, version_id):
    from sqlalchemy import select

    from app.models import DetectedFieldRecord

    return db.scalars(select(DetectedFieldRecord).where(DetectedFieldRecord.version_id == version_id)).all()


def refresh_job_status(job: EditingJob) -> None:
    items = [i for i in job.items if i.selected]
    statuses = [i.status for i in items]
    if any(s in ("queued", "processing") for s in statuses):
        job.status = "processing"
    elif job.status == "processing":
        job.finished_at = datetime.now(timezone.utc)
        job.status = "completed_with_errors" if any(s == "failed" for s in statuses) else "completed"


def job_counts(job: EditingJob) -> dict[str, int]:
    items = [i for i in job.items if i.selected]
    count = lambda *s: sum(1 for i in items if i.status in s)  # noqa: E731
    total = len(items)
    done = count("completed", "no_changes", "failed", "requires_review")
    return {
        "total": total,
        "completed": count("completed"),
        "failed": count("failed"),
        "awaiting_approval": count("pending_approval", "requires_review"),
        "no_changes": count("no_changes"),
        "processing": count("processing", "queued"),
        "progress": round(100 * done / total) if total and job.status in ("processing", "completed",
                                                                          "completed_with_errors") else 0,
    }
