"""Editing jobs: the single-document editor and the bulk editor share these endpoints."""

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel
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
from app.services import totals as totals_service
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


def _save_changes(item: EditingJobItem, changes: list) -> None:
    item.changes = changes
    flag_modified(item, "changes")
    pending = [c for c in changes if c["status"] == "pending"]
    if pending:
        item.status = "requires_review" if any(c.get("needs_review") for c in pending) else "pending_approval"
    elif any(c["status"] == "approved" for c in changes):
        item.status = "pending_approval"
    else:
        item.status = "ready"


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
                EditingJob.status.in_(["draft"]), EditingJobItem.base_version_id == doc.current_version_id)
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


@router.post("/{job_id}/items/{item_id}/changes/field", response_model=JobItemOut)
def add_field_change(job_id: uuid.UUID, item_id: uuid.UUID, body: FieldChangeIn, db: Session = Depends(get_db),
                     _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    record = db.get(DetectedFieldRecord, body.field_id)
    if not record or record.version_id != item.base_version_id:
        raise HTTPException(404, "Field not found for this document version.")
    if body.new_value == record.value:
        raise HTTPException(400, "The new value is the same as the current value.")
    changes = [c for c in item.changes or [] if c.get("field_id") != str(record.id)]
    change = editing.change_for_field(record.match, body.new_value, record.field_type)
    change["field_id"] = str(record.id)
    change["field_label"] = record.label
    changes.append(change)
    _save_changes(item, changes)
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
    _save_changes(item, (item.changes or []) + [change])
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
    _save_changes(item, existing + new)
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
    for field, value in body.model_dump(exclude_none=True).items():
        if field == "style_override":
            merged = {**(change.get("style_override") or {}), **value}
            change[field] = {k: v for k, v in merged.items() if v is not None} or None
        else:
            change[field] = value
    if body.style_override is not None and not body.style_override.model_dump(exclude_none=True):
        change["style_override"] = None  # an empty override resets the style to the original
    if body.font_size == 0:
        change["font_size"] = None
    if body.status:
        change["decided"] = True
    _save_changes(item, changes)
    db.commit()
    return item


@router.delete("/{job_id}/items/{item_id}/changes/{change_id}", response_model=JobItemOut)
def delete_change(job_id: uuid.UUID, item_id: uuid.UUID, change_id: str, db: Session = Depends(get_db),
                  _: User = Depends(require_role("editor"))):
    job = get_job_or_404(db, job_id)
    item = get_item_or_404(db, job, item_id)
    _editable(item)
    _save_changes(item, [c for c in item.changes or [] if c["id"] != change_id])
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
    _save_changes(item, changes)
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
             "confidence": r.confidence, "rect": r.rect, "record": r} for r in records]


@router.get("/{job_id}/items/{item_id}/totals")
def suggest_totals(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                   _: User = Depends(get_current_user)):
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    proposals = totals_service.propose_totals(_field_dicts(db, item), item.changes or [])
    # suggestions already queued with the same value are not offered again
    queued = {(c.get("field_id"), c.get("new_text")) for c in item.changes or [] if c.get("auto") == "totals"
              and c.get("status") != "rejected"}
    return [p.to_dict() for p in proposals if (p.field_id, p.new) not in queued]


@router.post("/{job_id}/items/{item_id}/changes/totals", response_model=JobItemOut)
def apply_totals(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
                 _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    fields = _field_dicts(db, item)
    proposals = totals_service.propose_totals(fields, item.changes or [])
    if not proposals:
        raise HTTPException(404, "All totals are already up to date.")
    by_id = {f["id"]: f["record"] for f in fields}
    target = {p.field_id for p in proposals}
    changes = [c for c in item.changes or [] if not (c.get("auto") == "totals" and c.get("field_id") in target)]
    for p in proposals:
        rec = by_id[p.field_id]
        change = editing.change_for_field(rec.match, p.new, rec.field_type)
        change.update(field_id=p.field_id, field_label=rec.label, auto="totals", needs_review=False,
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
    try:
        editing.commit_item(db, item, user)
    except Exception as exc:
        db.rollback()
        raise HTTPException(422, f"The document could not be saved: {exc}")
    if job.kind == "single":
        job.status = "completed"
        job.finished_at = datetime.now(timezone.utc)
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
