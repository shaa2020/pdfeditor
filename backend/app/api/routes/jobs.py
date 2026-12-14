"""Editing jobs: the single-document editor and the bulk editor share these endpoints."""

import uuid
from decimal import Decimal
from datetime import datetime, timezone

from typing import Literal

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.api.deps import get_company_or_404, get_document_or_404, get_item_or_404, get_job_or_404, pdf_headers, stream_bytes
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import DetectedFieldRecord, EditingJob, EditingJobItem, EditingRule, RuleTemplate, User
from app.schemas import (
    AssignCompanyIn,
    BulkDecisionIn,
    ChangesReplaceIn,
    ChangeUpdateIn,
    ImageIn,
    InsertTextIn,
    GraphicIn,
    StampIn,
    FieldChangeIn,
    FindReplaceIn,
    IdsIn,
    ItemUpdateIn,
    ProcessIn,
    SecondApprovalIn,
    JobCreateIn,
    JobDetail,
    JobItemOut,
    JobOut,
    Page,
    RegionChangeIn,
    RuleIn,
    RuleOut,
)
from app.services import documents as doc_service
from app.services import editing
from app.services import approvals as approval_service
from app.services import calculation as calc_service
from app.services import calculator as calculator_service
from app.services.audit import audit
from app.services.zips import build_zip
from app.workers.tasks import dispatch

router = APIRouter(prefix="/api/jobs", tags=["editing"])


def job_out(job: EditingJob, detail: bool = False):
    base = dict(
        id=job.id, kind=job.kind, name=job.name, company_id=job.company_id,
        company={"id": job.company.id, "name": job.company.name} if job.company else None,
        status=job.status, created_at=job.created_at, updated_at=job.updated_at, finished_at=job.finished_at,
        counts=editing.job_counts(job),
    )
    if not detail:
        return JobOut(**base)
    return JobDetail(**base, items=[JobItemOut.model_validate(i) for i in job.items],
                     rules=[RuleOut.model_validate(r) for r in job.rules])


def _add_documents(db: Session, job: EditingJob, ids: list[uuid.UUID]) -> None:
    existing = {i.document_id for i in job.items}
    pos = (db.scalar(select(func.max(EditingJobItem.position)).where(EditingJobItem.job_id == job.id)) or 0)
    if len(existing) + len(ids) > get_settings().max_batch_files:
        raise HTTPException(400, f"A batch can contain at most {get_settings().max_batch_files} documents.")
    for doc_id in ids:
        if doc_id in existing:
            continue
        doc = get_document_or_404(db, doc_id)
        if job.company_id and doc.company_id and doc.company_id != job.company_id:
            raise HTTPException(400, f"'{doc.filename}' belongs to another company and cannot be added to this batch.")
        pos += 1
        job.items.append(EditingJobItem(document_id=doc.id, document=doc, position=pos,
                                        base_version_id=doc.current_version_id, status="ready", changes=[]))
        existing.add(doc_id)


def _editable(item: EditingJobItem) -> None:
    if item.status in ("processing", "queued"):
        raise HTTPException(409, "This document is being processed. Please wait.")
    if item.status == "awaiting_approval":
        raise HTTPException(409, "These changes are waiting for a second approval. Withdraw them to edit again.")


def _save_changes(item: EditingJobItem, changes: list) -> None:
    approval_service.mark_financial(changes)
    item.changes = changes
    flag_modified(item, "changes")
    pending = [c for c in changes if c["status"] == "pending"]
    if pending:
        item.status = "requires_review" if any(c.get("needs_review") for c in pending) else "pending_approval"
    elif any(c["status"] == "approved" for c in changes):
        item.status = "pending_approval"
    else:
        item.status = "ready"


def _sync_totals(db: Session, item: EditingJobItem, changes: list) -> list:
    """Keep the automatic totals in step with the user's edits, so the live preview always shows
    the recalculated line amounts, subtotal, VAT and total.

    A recalculated figure that keeps its value keeps its status; a new value goes back to pending;
    figures that no longer follow from any edit are removed. A figure inside text the user edited
    on the page is left to the user (two changes on one piece of text would collide).
    """
    if any(c.get("source") == "calculator" and c.get("status") != "rejected" for c in changes):
        return changes  # the calculator's sheet is in charge of the figures now
    fields = _field_dicts(db, item)
    proposals = {p.field_id: p for p in calc_service.suggest(fields, changes)}
    by_id = {f["id"]: f["record"] for f in fields}
    user_regions = [c for c in changes if c.get("status") != "rejected" and not c.get("field_id")
                    and (c.get("kind") or "text") == "text" and c.get("rect")]
    out, kept = [], set()
    for c in changes:
        if c.get("auto") != "totals":
            out.append(c)
            continue
        p = proposals.get(c.get("field_id"))
        if p and p.new == c.get("new_text") and c.get("field_id") not in kept:
            c.update(calc_reason=p.reason, calc_formula=p.formula, warnings=[f"Calculated automatically: {p.reason}."])
            out.append(c)
            kept.add(c["field_id"])
    for fid, p in proposals.items():
        if fid in kept:
            continue
        rec = by_id[fid]
        if any(r.get("page") == rec.page and calc_service.overlaps(rec.rect, r["rect"]) for r in user_regions):
            continue
        change = editing.change_for_field(rec.match, p.new, rec.field_type)
        change.update(field_id=fid, field_label=rec.label, auto="totals", needs_review=False,
                      calc_reason=p.reason, calc_formula=p.formula,
                      warnings=[f"Calculated automatically: {p.reason}."])
        out.append(change)
    return out


def _save_and_sync(db: Session, item: EditingJobItem, changes: list) -> None:
    _save_changes(item, _sync_totals(db, item, changes))


# ------------------------------------------------------------------ jobs


@router.post("", response_model=JobDetail, status_code=201)
def create_job(body: JobCreateIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_role("editor"))):
    if body.company_id:
        get_company_or_404(db, body.company_id)
    if body.kind == "single" and len(body.document_ids) != 1:
        raise HTTPException(400, "A single-document edit needs exactly one document.")
    if body.kind == "single":
        doc = get_document_or_404(db, body.document_ids[0])
        # resume an open single-document job for this document if one exists
        open_job = db.scalar(
            select(EditingJob).join(EditingJobItem).where(
                EditingJob.kind == "single", EditingJobItem.document_id == doc.id,
                EditingJob.status.in_(["draft", "awaiting_approval"]),
                EditingJobItem.base_version_id == doc.current_version_id)
            .order_by(EditingJob.created_at.desc()))
        if open_job:
            return job_out(open_job, True)
        name = body.name or f"Edit {doc.filename}"
        company_id = doc.company_id
    else:
        name = body.name or f"Bulk edit {datetime.now(timezone.utc):%Y-%m-%d %H:%M}"
        company_id = body.company_id
    job = EditingJob(kind=body.kind, name=name, company_id=company_id, status="draft", created_by_id=user.id)
    db.add(job)
    db.flush()
    _add_documents(db, job, body.document_ids)
    audit(db, user, "job.created", "job", job.id, company_id=company_id, summary=f"Created {body.kind} job '{name}'",
          request=request)
    db.commit()
    db.refresh(job)
    return job_out(job, True)


@router.get("", response_model=Page)
def list_jobs(kind: str | None = None, status: str | None = None, company_id: uuid.UUID | None = None,
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
              db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    stmt = select(EditingJob)
    if kind:
        stmt = stmt.where(EditingJob.kind == kind)
    if status:
        stmt = stmt.where(EditingJob.status.in_(status.split(",")))
    if company_id:
        stmt = stmt.where(EditingJob.company_id == company_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    jobs = db.scalars(stmt.order_by(EditingJob.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    return Page(items=[job_out(j) for j in jobs], total=total, page=page, page_size=page_size)


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return job_out(get_job_or_404(db, job_id), True)


@router.patch("/{job_id}", response_model=JobDetail)
def update_job(job_id: uuid.UUID, body: dict, db: Session = Depends(get_db),
               _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    if "name" in body and isinstance(body["name"], str) and body["name"].strip():
        job.name = body["name"].strip()[:255]
    if "company_id" in body and job.kind == "bulk":
        cid = uuid.UUID(body["company_id"]) if body["company_id"] else None
        if cid:
            get_company_or_404(db, cid)
            foreign = [i.document.filename for i in job.items if i.document.company_id not in (None, cid)]
            if foreign:
                raise HTTPException(400, f"{len(foreign)} document(s) in this batch belong to another company.")
        job.company_id = cid
    db.commit()
    return job_out(job, True)


@router.delete("/{job_id}")
def delete_job(job_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    if job.status == "processing":
        raise HTTPException(409, "A job cannot be deleted while it is processing.")
    audit(db, user, "job.deleted", "job", job.id, company_id=job.company_id, summary=f"Deleted job '{job.name}'",
          request=request)
    db.delete(job)
    db.commit()
    return {"ok": True}


@router.post("/{job_id}/documents", response_model=JobDetail)
def add_documents(job_id: uuid.UUID, body: IdsIn, db: Session = Depends(get_db),
                  _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    if job.kind != "bulk":
        raise HTTPException(400, "Documents can only be added to bulk jobs.")
    _add_documents(db, job, body.ids)
    db.commit()
    return job_out(job, True)


@router.post("/{job_id}/assign-company", response_model=JobDetail)
def assign_company(job_id: uuid.UUID, body: AssignCompanyIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    company = get_company_or_404(db, body.company_id) if body.company_id else None
    if job.company_id and company and company.id != job.company_id:
        raise HTTPException(400, "This batch is restricted to another company.")
    for item_id in body.item_ids:
        item = get_item_or_404(db, job, item_id)
        _editable(item)
        doc_service.move_document(db, item.document, company)
        audit(db, user, "document.moved", "document", item.document_id, company_id=company.id if company else None,
              summary=f"Assigned {item.document.filename} to {company.name if company else 'Unassigned'}",
              request=request)
    db.commit()
    return job_out(job, True)


# ------------------------------------------------------------------ items


@router.patch("/{job_id}/items/{item_id}", response_model=JobItemOut)
def update_item(job_id: uuid.UUID, item_id: uuid.UUID, body: ItemUpdateIn, db: Session = Depends(get_db),
                _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    if body.selected is not None:
        item.selected = body.selected
    if body.rule_overrides is not None:
        overrides = body.rule_overrides
        extra = []
        for r in overrides.get("extra_rules", [])[:50]:
            rule = RuleIn.model_validate(r)
            extra.append({**rule.model_dump(mode="json"), "id": rule.id or uuid.uuid4().hex[:8]})
        item.rule_overrides = {"disabled_rule_ids": [str(x) for x in overrides.get("disabled_rule_ids", [])][:200],
                               "extra_rules": extra}
        flag_modified(item, "rule_overrides")
    db.commit()
    return item


@router.delete("/{job_id}/items/{item_id}")
def remove_item(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.get("/{job_id}/items/{item_id}/fields")
def item_fields(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                _: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    records = db.scalars(select(DetectedFieldRecord).where(DetectedFieldRecord.version_id == item.base_version_id)
                         .order_by(DetectedFieldRecord.page)).all()
    return [{"id": r.id, "field_type": r.field_type, "label": r.label, "value": r.value, "page": r.page,
             "rect": r.rect, "confidence": r.confidence, "source": r.source, "group": r.group} for r in records]


_mapped_value = calc_service.mapped_value  # kept for older imports


def _fields_after_edits(db: Session, item: EditingJobItem) -> tuple[list, bool]:
    """The detected fields of the base version with the item's (non-rejected) edits applied to their values."""
    from dataclasses import replace

    records = db.scalars(select(DetectedFieldRecord).where(
        DetectedFieldRecord.version_id == item.base_version_id)).all()
    dicts = [{"id": str(r.id), "value": r.value, "page": r.page, "rect": r.rect} for r in records]
    eff = calc_service.effective_values(dicts, item.changes or [])
    out, edited = [], False
    for r, f in zip(records, doc_service.fields_from_records(records)):
        value = eff.get(str(r.id), {}).get("value")
        if value is None or value == f.value:
            out.append(f)
            continue
        edited = True
        if value.strip():
            out.append(replace(f, value=value))
    return out, edited


@router.get("/{job_id}/items/{item_id}/checks")
def item_checks(job_id: uuid.UUID, item_id: uuid.UUID, vies: bool = False, db: Session = Depends(get_db),
                _: User = Depends(get_current_user)):
    """Invoice checks on the document as it will be after the edits in this item, optionally with VIES."""
    from app.services import checks
    from app.services.validation import validate_invoice

    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    doc = item.document
    fields, edited = _fields_after_edits(db, item)
    issues = validate_invoice(fields, is_invoice=doc.category in doc_service.INVOICE_CATEGORIES,
                              company=doc.company)
    lookups = []
    if vies:
        numbers = list(dict.fromkeys(checks.compact(f.value) for f in fields if f.field_type == "vat_number"
                                     and not checks.vat_format_problem(f.value)))
        for number in numbers[:3]:
            r = checks.vies_lookup(number)
            lookups.append(r)
            if r["status"] == "invalid":
                issues.append({"code": "vies_invalid", "severity": "error", "field": "vat_number",
                               "message": f"VAT number {number} is not registered according to the EU VIES "
                                          "service."})
            elif r["status"] == "valid" and doc.company and r["name"] and len(numbers) == 1 \
                    and not checks.names_match(r["name"], doc.company.legal_name or doc.company.name) \
                    and not checks.names_match(r["name"], doc.company.name):
                issues.append({"code": "vies_name_mismatch", "severity": "info", "field": "vat_number",
                               "message": f"VAT number {number} is registered to {r['name']}, not to "
                                          f"{doc.company.name}. Check that it belongs to the right party."})
    return {"issues": issues, "vies": lookups, "edited": edited}


@router.post("/{job_id}/items/{item_id}/changes/field", response_model=JobItemOut)
def add_field_change(job_id: uuid.UUID, item_id: uuid.UUID, body: FieldChangeIn, db: Session = Depends(get_db),
                     _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    record = db.get(DetectedFieldRecord, body.field_id)
    if not record or record.version_id != item.base_version_id:
        raise HTTPException(404, "Field not found for this document version.")
    new_value = calc_service.in_original_format(record.field_type, record.value, body.new_value)
    if new_value == record.value:
        raise HTTPException(400, "The new value is the same as the current value.")
    changes = [c for c in item.changes or [] if c.get("field_id") != str(record.id)]
    change = editing.change_for_field(record.match, new_value, record.field_type)
    change["field_id"] = str(record.id)
    change["field_label"] = record.label
    changes.append(change)
    _save_and_sync(db, item, changes)
    db.commit()
    return item


@router.post("/{job_id}/items/{item_id}/changes/region", response_model=JobItemOut)
def add_region_change(job_id: uuid.UUID, item_id: uuid.UUID, body: RegionChangeIn, db: Session = Depends(get_db),
                      _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    x0, y0, x1, y1 = body.rect
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise HTTPException(400, "The selected area is too small.")
    try:
        change = editing.change_for_region(item, body.page, [x0, y0, x1, y1], body.new_text, body.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _save_and_sync(db, item, (item.changes or []) + [change])
    db.commit()
    return item


class RegionTextIn(BaseModel):
    page: int
    rect: list[float]


@router.post("/{job_id}/items/{item_id}/region-text")
def get_region_text(job_id: uuid.UUID, item_id: uuid.UUID, body: RegionTextIn, db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    if len(body.rect) != 4:
        raise HTTPException(400, "rect must have four numbers.")
    try:
        return editing.region_text(item, body.page, body.rect)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/{job_id}/items/{item_id}/changes/find-replace", response_model=JobItemOut)
def add_find_replace(job_id: uuid.UUID, item_id: uuid.UUID, body: FindReplaceIn, db: Session = Depends(get_db),
                     _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    rule = {"id": f"fr-{uuid.uuid4().hex[:6]}", **body.model_dump()}
    proposed = editing.find_replace_changes(item, [rule])
    if not proposed:
        raise HTTPException(404, f"'{body.find}' was not found in this document.")
    existing = item.changes or []
    taken = {(c["page"], tuple(c["rect"])) for c in existing if c["status"] != "rejected"}
    new = []
    for c in proposed:
        if (c["page"], tuple(c["rect"])) in taken:
            continue
        c["source"] = "find_replace"
        if c["status"] == "approved":  # single editor: every change is explicitly approved by the user
            c["status"] = "pending"
        new.append(c)
    _save_and_sync(db, item, existing + new)
    db.commit()
    return item


@router.patch("/{job_id}/items/{item_id}/changes/{change_id}", response_model=JobItemOut)
def update_change(job_id: uuid.UUID, item_id: uuid.UUID, change_id: str, body: ChangeUpdateIn,
                  db: Session = Depends(get_db), _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    changes = [dict(c) for c in item.changes or []]
    change = next((c for c in changes if c["id"] == change_id), None)
    if not change:
        raise HTTPException(404, "Change not found.")
    data = body.model_dump(exclude_none=True)
    part = data.pop("cell", None)
    if part is not None:
        change["cells"] = [dict(c) for c in change.get("cells") or []]
        cell = next((c for c in change.get("cells") or [] if c.get("column") == part), None)
        if change.get("kind") != "add_line" or cell is None:
            raise HTTPException(400, "That part of the line was not found.")
        for k in ("dx", "dy"):
            if k in data:
                cell[k] = data.pop(k)
    for field, value in data.items():
        if field == "style_override":  # the full override is sent each time; {} means back to the original
            change[field] = {k: v for k, v in value.items() if v is not None} or None
        else:
            change[field] = value
    if body.font_size == 0:
        change["font_size"] = None
    if body.status:
        change["decided"] = True
    if body.new_text is not None and change.get("auto") == "totals":
        # the user typed over a calculated figure: from now on it is their own edit
        for k in ("auto", "calc_reason", "calc_formula"):
            change.pop(k, None)
        change["warnings"] = []
    if body.new_text is not None or body.status:
        _save_and_sync(db, item, changes)
    else:
        _save_changes(item, changes)
    db.commit()
    return item


@router.delete("/{job_id}/items/{item_id}/changes/{change_id}", response_model=JobItemOut)
def delete_change(job_id: uuid.UUID, item_id: uuid.UUID, change_id: str, db: Session = Depends(get_db),
                  _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    _save_and_sync(db, item, [c for c in item.changes or [] if c["id"] != change_id])
    db.commit()
    return item


@router.post("/{job_id}/items/{item_id}/changes/decide", response_model=JobItemOut)
def decide_changes(job_id: uuid.UUID, item_id: uuid.UUID, body: BulkDecisionIn, db: Session = Depends(get_db),
                   _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    changes = [dict(c) for c in item.changes or []]
    for c in changes:
        if body.change_ids is not None and c["id"] not in body.change_ids:
            continue
        if body.only_unflagged and c.get("needs_review"):
            continue
        c["status"] = body.status
        c["decided"] = True
    _save_and_sync(db, item, changes)
    db.commit()
    return item


def _append(db: Session, item: EditingJobItem, change: dict) -> EditingJobItem:
    _save_changes(item, (item.changes or []) + [change])
    db.commit()
    return item


def _editable_item(db: Session, job_id: uuid.UUID, item_id: uuid.UUID) -> EditingJobItem:
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    _editable(item)
    return item


@router.post("/{job_id}/items/{item_id}/changes/insert-text", response_model=JobItemOut)
def add_insert_text(job_id: uuid.UUID, item_id: uuid.UUID, body: InsertTextIn, db: Session = Depends(get_db),
                    _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    try:
        change = editing.change_insert_text(item, body.page, body.x, body.y, body.text, font=body.font,
                                            size=body.size, color=body.color, bold=body.bold, italic=body.italic)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.post("/{job_id}/items/{item_id}/changes/whiteout", response_model=JobItemOut)
def add_whiteout(job_id: uuid.UUID, item_id: uuid.UUID, body: GraphicIn, db: Session = Depends(get_db),
                 _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    try:
        change = editing.change_graphic(item, "whiteout", body.page, body.rect)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.post("/{job_id}/items/{item_id}/changes/move-area", response_model=JobItemOut)
def add_move_area(job_id: uuid.UUID, item_id: uuid.UUID, body: GraphicIn, db: Session = Depends(get_db),
                  _: User = Depends(require_role("editor"))):
    """Pick up everything inside a box so it can be moved with dx/dy."""
    item = _editable_item(db, job_id, item_id)
    try:
        change = editing.change_graphic(item, "move_area", body.page, body.rect)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.post("/{job_id}/items/{item_id}/changes/stamp", response_model=JobItemOut)
def add_stamp(job_id: uuid.UUID, item_id: uuid.UUID, body: StampIn, db: Session = Depends(get_db),
              _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    try:
        change = editing.change_graphic(item, "stamp", body.page, body.rect, new_text=body.text.strip().upper(),
                                        stamp_color=body.color)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.post("/{job_id}/items/{item_id}/changes/image", response_model=JobItemOut)
def add_image(job_id: uuid.UUID, item_id: uuid.UUID, body: ImageIn, db: Session = Depends(get_db),
              _: User = Depends(require_role("editor"))):
    import base64
    import binascii

    import pymupdf

    item = _editable_item(db, job_id, item_id)
    head, _, b64 = body.data_url.partition(",")
    if not head.startswith("data:image/") or not b64:
        raise HTTPException(400, "Send the image as a PNG or JPEG data URL.")
    try:
        data = base64.b64decode(b64, validate=True)
        pix = pymupdf.Pixmap(data)  # rejects anything that isn't a real image
    except (binascii.Error, ValueError, RuntimeError, Exception):  # noqa: BLE001 - mupdf raises its own types
        raise HTTPException(400, "The file is not a valid image.")
    if pix.width * pix.height > 25_000_000:
        raise HTTPException(400, "The image is too large.")
    try:
        change = editing.change_graphic(item, "image", body.page, body.rect, asset_key=editing.save_image_asset(data),
                                        cover=body.cover, keep_proportion=body.keep_proportion,
                                        label=body.label.strip() or "Image")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.put("/{job_id}/items/{item_id}/changes", response_model=JobItemOut)
def replace_changes(job_id: uuid.UUID, item_id: uuid.UUID, body: ChangesReplaceIn, db: Session = Depends(get_db),
                    _: User = Depends(require_role("editor"))):
    """Restore an earlier change list (undo/redo). Malformed entries are ignored."""
    item = _editable_item(db, job_id, item_id)
    restored, seen = [], set()
    for c in body.changes:
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or not 0 < len(cid) <= 64 or cid in seen:
            continue
        if not isinstance(c.get("page"), int) or not (isinstance(c.get("rect"), list) and len(c["rect"]) == 4):
            continue
        seen.add(cid)
        if c.get("status") not in ("pending", "approved", "rejected"):
            continue
        restored.append({k: v for k, v in c.items() if k != "image_bytes"})
    _save_changes(item, restored)
    db.commit()
    return item


def _field_dicts(db: Session, item: EditingJobItem) -> list[dict]:
    records = db.scalars(select(DetectedFieldRecord).where(DetectedFieldRecord.version_id == item.base_version_id)).all()
    return [{"id": str(r.id), "field_type": r.field_type, "label": r.label, "value": r.value, "group": r.group,
             "confidence": r.confidence, "rect": r.rect, "page": r.page, "match": r.match, "record": r}
            for r in records]


class LineAnchor(BaseModel):
    page: int = Field(ge=0)
    rect: list[float] = Field(min_length=4, max_length=4)


class AddLineIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    anchor: LineAnchor | None = None
    # the fixed columns, for older clients
    description: str = Field(default="", max_length=300)
    quantity: str = Field(default="", max_length=60)
    unit_price: str = Field(default="", max_length=60)
    amount: str = Field(default="", max_length=60)


class LineInfoIn(BaseModel):
    anchor: LineAnchor | None = None


_STATEMENT_REFUSAL = ("This looks like a bank statement. Lines can't be added to bank statements: a statement "
                      "has to match the bank's own records.")


def _line_model(db: Session, item: EditingJobItem, anchor: LineAnchor | None):
    from app.services import line_layout

    pdf, lines = doc_service.lines_for(item.document, editing.base_bytes(item))
    widths = {p.number: p.rect.width for p in pdf}
    pdf.close()
    if line_layout.is_bank_statement(lines):
        raise HTTPException(400, _STATEMENT_REFUSAL)
    fields = _field_dicts(db, item)
    model = calc_service.line_model(lines, widths, fields, anchor.model_dump() if anchor else None)
    return fields, model


def _line_info(db: Session, item: EditingJobItem, anchor: LineAnchor | None) -> dict:
    try:
        _fields, model = _line_model(db, item, anchor)
    except HTTPException as exc:
        return {"available": False, "reason": exc.detail}
    if model is None:
        return {"available": False}
    return {"available": True, "rows": model.get("rows"), "page": model["page"],
            "columns": [{"key": c["key"], "role": c["role"], "label": c["label"], "example": c["example"]}
                        for c in model["cells"]]}


@router.get("/{job_id}/items/{item_id}/lines")
def line_info(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
              _: User = Depends(get_current_user)):
    """Whether a line can be added, and the columns of the line it copies."""
    return _line_info(db, get_item_or_404(db, get_job_or_404(db, job_id), item_id), None)


@router.post("/{job_id}/items/{item_id}/lines/info")
def line_info_at(job_id: uuid.UUID, item_id: uuid.UUID, body: LineInfoIn, db: Session = Depends(get_db),
                 _: User = Depends(get_current_user)):
    """The same, for a row the user pointed at."""
    return _line_info(db, get_item_or_404(db, get_job_or_404(db, job_id), item_id), body.anchor)


@router.post("/{job_id}/items/{item_id}/lines", response_model=JobItemOut)
def add_line(job_id: uuid.UUID, item_id: uuid.UUID, body: AddLineIn, db: Session = Depends(get_db),
             _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    changes = list(item.changes or [])
    fields, model = _line_model(db, item, body.anchor)
    values = {k: v[:300] for k, v in body.values.items()}
    for key in ("description", "quantity", "unit_price", "amount"):
        if getattr(body, key) and key not in values:
            values[key] = getattr(body, key)
    try:
        change = calc_service.add_line_change(fields, changes, model, values)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _save_and_sync(db, item, changes + [change])
    db.commit()
    return item


@router.get("/{job_id}/items/{item_id}/totals")
def suggest_totals(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                   _: User = Depends(get_current_user)):
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    # suggestions already queued with the same value are not offered again
    return calc_service.outdated(_field_dicts(db, item), item.changes or [])


@router.get("/{job_id}/items/{item_id}/calculation")
def item_calculation(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                     _: User = Depends(get_current_user)):
    """The calculation record of the edits so far, and figures that should follow but are not updated yet."""
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    fields = _field_dicts(db, item)
    for f in fields:
        f.pop("record", None)
    changes = item.changes or []
    notes: list[str] = calc_service.unmatched_notes(fields, changes)
    calc_service.suggest(fields, changes, notes)
    return {"rows": calc_service.build_record(fields, changes), "outdated": calc_service.outdated(fields, changes),
            "notes": list(dict.fromkeys(notes))}


@router.get("/{job_id}/items/{item_id}/calculator")
def get_calculator(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                   _: User = Depends(get_current_user)):
    """The invoice's figures as an editable sheet (see services/calculator.py)."""
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    fields = _field_dicts(db, item)
    for f in fields:
        f.pop("record", None)
    return calculator_service.sheet(fields, item.changes or [])


class CalculatorCellIn(BaseModel):
    row: str = Field(max_length=40)
    col: Literal["description", "quantity", "unit_price", "amount", "subtotal", "vat_rate", "vat_amount", "total"]
    field_id: uuid.UUID | None = None
    page: int | None = Field(default=None, ge=0)
    rect: list[float] | None = Field(default=None, min_length=4, max_length=4)
    line_text: str | None = Field(default=None, max_length=1000)
    original: str = Field(max_length=200)
    value: str = Field(max_length=200)
    label: str = Field(default="", max_length=200)
    computed: bool = False
    locked: bool = False
    reason: str | None = Field(default=None, max_length=300)


class CalculatorApplyIn(BaseModel):
    cells: list[CalculatorCellIn] = Field(max_length=500)


@router.post("/{job_id}/items/{item_id}/calculator", response_model=JobItemOut)
def apply_calculator(job_id: uuid.UUID, item_id: uuid.UUID, body: CalculatorApplyIn,
                     db: Session = Depends(get_db), _: User = Depends(require_role("editor"))):
    """Write the calculator's changed cells into the PDF as changes for review."""
    item = _editable_item(db, job_id, item_id)
    records = {str(r.id): r for r in db.scalars(select(DetectedFieldRecord).where(
        DetectedFieldRecord.version_id == item.base_version_id))}
    changes = [dict(c) for c in item.changes or []]
    added = 0
    for cell in body.cells:
        fid = str(cell.field_id) if cell.field_id else None
        rect = [round(v, 1) for v in cell.rect] if cell.rect else None

        def same_spot(c: dict) -> bool:
            if c.get("calc_cell") == [cell.row, cell.col]:
                return True
            if fid and c.get("field_id") == fid:
                return True
            return bool(rect and not c.get("field_id") and c.get("page") == cell.page and c.get("rect")
                        and [round(v, 1) for v in c["rect"]] == rect)
        changes = [c for c in changes if not same_spot(c)]
        if cell.value.strip() == cell.original.strip():
            continue  # back to the original: nothing to write
        if fid:
            rec = records.get(fid)
            if rec is None:
                raise HTTPException(404, f"{cell.label or 'A figure'} is no longer on this document version.")
            change = editing.change_for_field(rec.match, cell.value, rec.field_type)
            change.update(field_id=fid, field_label=cell.label or rec.label)
        elif cell.page is not None and rect and cell.line_text:
            if cell.original not in cell.line_text:
                raise HTTPException(400, f"“{cell.original}” is not in the text you linked for {cell.label}.")
            try:
                change = editing.change_for_region(item, cell.page, cell.rect,
                                                   cell.line_text.replace(cell.original, cell.value, 1))
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            change["field_label"] = cell.label
        else:
            continue  # not on the PDF: nothing to write it into
        change.update(source="calculator", calc_cell=[cell.row, cell.col], calc_old=cell.original,
                      calc_new=cell.value, calc_label=cell.label, calc_type=calculator_service.CELL_TYPES[cell.col],
                      calc_locked=cell.locked)
        if cell.computed:
            change.update(auto="calculator", calc_reason=cell.reason, needs_review=False,
                          warnings=[f"Calculated in the calculator: {cell.reason}."] if cell.reason else [])
        changes.append(change)
        added += 1
    # "BTW 9% over €881,30": the amount the VAT is charged on follows the subtotal set in the calculator
    sub = next((c for c in body.cells if c.col == "subtotal"), None)
    if sub:
        changes = [c for c in changes if (c.get("calc_cell") or [""])[0:1] != ["totals"] or
                   not str(c["calc_cell"][1]).startswith("follow:")]
        hint = calc_service.money_hint([{"field_type": r.field_type, "value": r.value} for r in records.values()])
        old, new = calc_service.parse_amount(sub.original, hint), calc_service.parse_amount(sub.value, hint)
        for rec in records.values():
            follows = rec.field_type == "vat_base" or (rec.field_type == "subtotal" and str(rec.id) != str(sub.field_id))
            base = calc_service.parse_amount(rec.value, hint) if follows else None
            if base is None or old is None or new is None or abs(base - old) > Decimal("0.01") or new == old:
                continue
            value = calc_service.format_like(rec.value, new, hint)
            change = editing.change_for_field(rec.match, value, rec.field_type)
            change.update(field_id=str(rec.id), field_label=rec.label, source="calculator",
                          calc_cell=["totals", f"follow:{rec.id}"], calc_old=rec.value, calc_new=value,
                          calc_label=rec.label, calc_type=rec.field_type, calc_locked=False, auto="calculator",
                          calc_reason=f"Equal to the subtotal {sub.value}", needs_review=False,
                          warnings=[f"Calculated in the calculator: equal to the subtotal {sub.value}."])
            changes = [c for c in changes if c.get("field_id") != str(rec.id)]
            changes.append(change)
    _save_changes(item, changes)
    db.commit()
    return item


@router.post("/{job_id}/items/{item_id}/changes/totals", response_model=JobItemOut)
def apply_totals(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                 _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    fields = _field_dicts(db, item)
    proposals = calc_service.suggest(fields, item.changes or [])
    if not proposals:
        raise HTTPException(404, "All totals are already up to date.")
    by_id = {f["id"]: f["record"] for f in fields}
    target = {p.field_id for p in proposals}
    changes = [c for c in item.changes or [] if not (c.get("auto") == "totals" and c.get("field_id") in target)]
    for p in proposals:
        rec = by_id[p.field_id]
        change = editing.change_for_field(rec.match, p.new, rec.field_type)
        change.update(field_id=p.field_id, field_label=rec.label, auto="totals", needs_review=False,
                      calc_reason=p.reason, calc_formula=p.formula,
                      warnings=[f"Calculated automatically: {p.reason}."])
        changes.append(change)
    _save_changes(item, changes)
    db.commit()
    return item


@router.get("/{job_id}/items/{item_id}/preview")
def preview_item(job_id: uuid.UUID, item_id: uuid.UUID, approved_only: bool = False, db: Session = Depends(get_db),
                 _: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    data, _results = editing.render_preview(item, include_pending=not approved_only)
    return stream_bytes(data, "application/pdf",
                    pdf_headers(f"preview_{item.document.filename}", inline=True))


@router.get("/{job_id}/items/{item_id}/preview-results")
def preview_results(job_id: uuid.UUID, item_id: uuid.UUID, approved_only: bool = False,
                    db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _data, results = editing.render_preview(item, include_pending=not approved_only)
    return results


@router.post("/{job_id}/items/{item_id}/commit", response_model=JobDetail)
def commit_single(job_id: uuid.UUID, item_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    if item.base_version_id != item.document.current_version_id:
        raise HTTPException(409, "The document was changed after this edit started. Start a new edit to continue.")
    pending = [c for c in item.changes or [] if c["status"] == "pending"]
    if pending:
        raise HTTPException(400, f"{len(pending)} change(s) still need to be approved or rejected.")
    if not any(c["status"] == "approved" for c in item.changes or []):
        raise HTTPException(400, "There are no approved changes to save.")
    doc = item.document
    need = approval_service.requirement(db, item, user) if job.kind == "single" else {"required": False}
    if need["required"]:
        fin = approval_service.financial_changes(item)
        history = list((item.approval or {}).get("history") or [])
        history.append({"action": "submitted", "by": approval_service.user_name(user), "at": approval_service.now_iso()})
        item.approval = {"status": "waiting", "financial_ids": need["financial_ids"],
                         "submitted_by_id": str(user.id), "submitted_by_name": approval_service.user_name(user),
                         "submitted_at": approval_service.now_iso(), "history": history}
        item.status = "awaiting_approval"
        job.status = "awaiting_approval"
        audit(db, user, "edit.submitted_for_approval", "document", doc.id, company_id=doc.company_id,
              summary=f"Sent {len(fin)} financial change(s) to {doc.filename} for a second approval",
              details={"job_id": str(job.id), "changes": [approval_service.change_summary(c) for c in fin]},
              request=request)
        db.commit()
        db.refresh(job)
        return job_out(job, True)
    approvals = [{"step": "editor", "user_id": str(user.id), "name": approval_service.user_name(user),
                  "at": approval_service.now_iso()}]
    if need.get("paused_reason"):
        approvals[0]["note"] = "Second approval skipped: no other user can approve edits."
    _commit(db, job, item, user, approvals)
    db.commit()
    db.refresh(job)
    return job_out(job, True)


def _commit(db: Session, job: EditingJob, item: EditingJobItem, user: User, approvals: list[dict]) -> None:
    try:
        editing.commit_item(db, item, user, approvals=approvals)
    except Exception as exc:
        db.rollback()
        raise HTTPException(422, f"The document could not be saved: {exc}")
    if job.kind == "single":
        job.status = "completed"
        job.finished_at = datetime.now(timezone.utc)


@router.get("/{job_id}/items/{item_id}/approval")
def approval_state(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """What saving needs: whether a second approval applies, and who is waiting for whom."""
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    need = approval_service.requirement(db, item, user)
    state = item.approval or {}
    waiting = item.status == "awaiting_approval"
    return {**need, "waiting": waiting, "approval": state or None,
            "can_decide": waiting and state.get("submitted_by_id") != str(user.id) and user.role in ("editor", "admin"),
            "can_withdraw": waiting and (state.get("submitted_by_id") == str(user.id) or user.role == "admin")}


@router.post("/{job_id}/items/{item_id}/approval", response_model=JobDetail)
def second_approval(job_id: uuid.UUID, item_id: uuid.UUID, body: SecondApprovalIn, request: Request,
                    db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    """A second person approves (and saves) or sends back edits waiting for approval."""
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    state = dict(item.approval or {})
    if item.status != "awaiting_approval":
        raise HTTPException(409, "These changes are not waiting for approval.")
    if state.get("submitted_by_id") == str(user.id):
        raise HTTPException(403, "You sent these changes, so someone else has to approve them.")
    doc = item.document
    fin = approval_service.financial_changes(item)
    history = list(state.get("history") or [])
    now = approval_service.now_iso()
    name = approval_service.user_name(user)
    if body.decision == "approve":
        if item.base_version_id != doc.current_version_id:
            raise HTTPException(409, "The document was changed after these edits were made. Send them back so "
                                     "they can be redone on the new version.")
        submitter = db.get(User, uuid.UUID(state["submitted_by_id"])) if state.get("submitted_by_id") else None
        approvals = [
            {"step": "editor", "user_id": state.get("submitted_by_id"), "name": state.get("submitted_by_name"),
             "at": state.get("submitted_at")},
            {"step": "second", "user_id": str(user.id), "name": name, "at": now, "note": body.note or None},
        ]
        history.append({"action": "approved", "by": name, "at": now, "note": body.note or None})
        item.approval = {**state, "status": "approved", "decided_by_id": str(user.id), "decided_by_name": name,
                         "decided_at": now, "note": body.note or None, "history": history}
        item.status = "pending_approval"
        _commit(db, job, item, submitter or user, approvals)
        audit(db, user, "edit.second_approval", "document", doc.id, company_id=doc.company_id,
              summary=f"Approved {len(fin)} financial change(s) to {doc.filename} sent by "
                      f"{state.get('submitted_by_name')}",
              details={"job_id": str(job.id), "note": body.note, "approvals": approvals,
                       "changes": [approval_service.change_summary(c) for c in fin]}, request=request)
    else:
        history.append({"action": "returned", "by": name, "at": now, "note": body.note or None})
        item.approval = {**state, "status": "returned", "decided_by_id": str(user.id), "decided_by_name": name,
                         "decided_at": now, "note": body.note or None, "history": history}
        item.status = "pending_approval"
        _save_changes(item, [dict(c) for c in item.changes or []])
        job.status = "draft"
        audit(db, user, "edit.returned", "document", doc.id, company_id=doc.company_id,
              summary=f"Sent back {len(fin)} financial change(s) to {doc.filename}"
                      + (f": {body.note}" if body.note else ""),
              details={"job_id": str(job.id), "note": body.note}, request=request)
    db.commit()
    db.refresh(job)
    return job_out(job, True)


@router.post("/{job_id}/items/{item_id}/approval/withdraw", response_model=JobDetail)
def withdraw_approval(job_id: uuid.UUID, item_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    state = dict(item.approval or {})
    if item.status != "awaiting_approval":
        raise HTTPException(409, "These changes are not waiting for approval.")
    if state.get("submitted_by_id") != str(user.id) and user.role != "admin":
        raise HTTPException(403, "Only the person who sent these changes can withdraw them.")
    now = approval_service.now_iso()
    history = list(state.get("history") or []) + [
        {"action": "withdrawn", "by": approval_service.user_name(user), "at": now}]
    item.approval = {**state, "status": "withdrawn", "history": history}
    item.status = "pending_approval"
    _save_changes(item, [dict(c) for c in item.changes or []])
    job.status = "draft"
    doc = item.document
    audit(db, user, "edit.withdrawn", "document", doc.id, company_id=doc.company_id,
          summary=f"Withdrew the changes to {doc.filename} from approval", request=request)
    db.commit()
    db.refresh(job)
    return job_out(job, True)


# ------------------------------------------------------------------ bulk rules & processing


def _rule_from_in(r: RuleIn, position: int) -> EditingRule:
    return EditingRule(find=r.find, replace=r.replace, case_sensitive=r.case_sensitive, whole_word=r.whole_word,
                       enabled=r.enabled, scope=r.scope, document_ids=[str(d) for d in r.document_ids],
                       company_id=r.company_id, position=position)


@router.put("/{job_id}/rules", response_model=JobDetail)
def replace_rules(job_id: uuid.UUID, rules: list[RuleIn], db: Session = Depends(get_db),
                  _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    if job.status == "processing":
        raise HTTPException(409, "Rules cannot be changed while the batch is processing.")
    if len(rules) > 100:
        raise HTTPException(400, "At most 100 rules per batch.")
    for r in rules:
        if r.scope == "company" and not r.company_id:
            raise HTTPException(400, f"Rule '{r.find}' is limited to a company but no company was selected.")
        if job.company_id and r.company_id and r.company_id != job.company_id:
            raise HTTPException(400, "Rules cannot target a company outside this batch.")
    job.rules.clear()
    db.flush()
    for i, r in enumerate(rules):
        job.rules.append(_rule_from_in(r, i))
    db.commit()
    db.refresh(job)
    return job_out(job, True)


@router.post("/{job_id}/rules/from-template/{template_id}", response_model=JobDetail)
def rules_from_template(job_id: uuid.UUID, template_id: uuid.UUID, db: Session = Depends(get_db),
                        _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    tpl = db.get(RuleTemplate, template_id)
    if not tpl:
        raise HTTPException(404, "Template not found.")
    start = len(job.rules)
    for i, r in enumerate(tpl.rules):
        job.rules.append(EditingRule(find=r.find, replace=r.replace, case_sensitive=r.case_sensitive,
                                     whole_word=r.whole_word, enabled=r.enabled, scope="all", document_ids=[],
                                     position=start + i))
    db.commit()
    db.refresh(job)
    return job_out(job, True)


@router.post("/{job_id}/preview", response_model=JobDetail)
def preview_job(job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(require_role("editor"))):
    """Find all rule matches in every selected document and flag ambiguous ones for review."""
    job = get_job_or_404(db, job_id)
    if job.status == "processing":
        raise HTTPException(409, "The batch is processing.")
    for item in job.items:
        if not item.selected or item.status in ("completed",):
            continue
        try:
            if item.base_version_id != item.document.current_version_id:
                item.base_version_id = item.document.current_version_id
            editing.preview_item_rules(job, item)
        except Exception as exc:
            item.status = "failed"
            item.error = f"Preview failed: {exc}"
        flag_modified(item, "changes")
    db.commit()
    db.refresh(job)
    return job_out(job, True)


@router.post("/{job_id}/process", response_model=JobDetail)
def process_job(job_id: uuid.UUID, request: Request, body: ProcessIn | None = None,
                db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    item_ids = body.item_ids if body else None
    job = get_job_or_404(db, job_id)
    if job.status == "processing":
        raise HTTPException(409, "The batch is already processing.")
    targets = []
    for item in job.items:
        if not item.selected or (item_ids and item.id not in item_ids):
            continue
        if item.status in ("pending_approval",) or (
                item.status == "requires_review" and not any(c["status"] == "pending" for c in item.changes or [])
                and any(c["status"] == "approved" for c in item.changes or [])):
            item.status = "queued"
            item.error = None
            item.base_version_id = item.base_version_id or item.document.current_version_id
            targets.append(str(item.id))
    if not targets:
        raise HTTPException(400, "No documents are ready to process. Preview the rules and approve the changes first.")
    job.status = "processing"
    audit(db, user, "job.started", "job", job.id, company_id=job.company_id,
          summary=f"Started processing {len(targets)} document(s) in '{job.name}'", request=request)
    db.commit()
    dispatch("process_job", str(job.id), str(user.id), targets)
    db.refresh(job)
    return job_out(job, True)


@router.post("/{job_id}/step", response_model=JobDetail)
def job_step(job_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    """Process the next queued documents (TASK_BACKEND=steps); otherwise just return the job."""
    from app.workers import tasks

    job = get_job_or_404(db, job_id)
    if get_settings().task_backend == "steps" and job.status == "processing":
        tasks.job_step(str(job.id), str(user.id))
        db.expire_all()
        job = get_job_or_404(db, job_id)
    return job_out(job, True)


@router.post("/{job_id}/retry", response_model=JobDetail)
def retry_failed(job_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    if job.status == "processing":
        raise HTTPException(409, "The batch is already processing.")
    targets = []
    for item in job.items:
        if item.selected and item.status == "failed":
            try:
                item.base_version_id = item.document.current_version_id
                editing.preview_item_rules(job, item)
                flag_modified(item, "changes")
            except Exception as exc:
                item.error = f"Preview failed: {exc}"
                continue
            if item.status == "pending_approval":
                item.status = "queued"
                targets.append(str(item.id))
    if targets:
        job.status = "processing"
        audit(db, user, "job.retried", "job", job.id, company_id=job.company_id,
              summary=f"Retried {len(targets)} failed document(s)", request=request)
    db.commit()
    if targets:
        dispatch("process_job", str(job.id), str(user.id), targets)
    db.refresh(job)
    return job_out(job, True)


@router.get("/{job_id}/status")
def job_status(job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    return {
        "status": job.status,
        "counts": editing.job_counts(job),
        "items": [{"id": i.id, "status": i.status, "error": i.error, "result_version_id": i.result_version_id}
                  for i in job.items],
    }


@router.get("/{job_id}/download")
def download_job(job_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    job = get_job_or_404(db, job_id)
    entries = []
    for item in job.items:
        if item.result_version_id and item.status in ("completed", "requires_review"):
            v = next((x for x in item.document.versions if x.id == item.result_version_id), None)
            if v:
                folder = doc_service.slug(item.document.company.name) if item.document.company else "Unassigned"
                entries.append((folder, doc_service.download_name(item.document, None), v))
    if not entries:
        raise HTTPException(404, "There are no completed documents to download yet.")
    data = build_zip(entries)
    audit(db, user, "job.downloaded", "job", job.id, company_id=job.company_id,
          summary=f"Downloaded {len(entries)} completed document(s) from '{job.name}'", request=request, commit=True)
    safe = doc_service.slug(job.name) or "batch"
    return stream_bytes(data, "application/zip", {
        "Content-Disposition": f'attachment; filename="{safe}.zip"', "Cache-Control": "private, no-store"})
