import uuid
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_company_or_404, get_document_or_404, get_job_or_404, pdf_headers, stream_bytes
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import Company, DetectedFieldRecord, Document, EditingJobItem, User
from app.schemas import (
    DocumentDetail,
    DocumentOut,
    DocumentUpdateIn,
    FieldOut,
    FindReplaceIn,
    IdsIn,
    MoveIn,
    Page,
    UploadResult,
    VersionOut,
)
from app.services import documents as doc_service
from app.services import editing
from app.services import ocr as ocr_service
from app.services import pdf_engine
from app.services.audit import audit
from app.services.zips import build_zip
from app.workers.tasks import dispatch

router = APIRouter(prefix="/api/documents", tags=["documents"])


def version_out(v) -> VersionOut:
    out = VersionOut.model_validate(v)
    out.created_by_name = (v.created_by.full_name or v.created_by.email) if v.created_by else None
    return out


def detail(db: Session, doc: Document) -> DocumentDetail:
    fields = db.scalars(select(DetectedFieldRecord).where(DetectedFieldRecord.version_id == doc.current_version_id)
                        .order_by(DetectedFieldRecord.page)).all()
    base = DocumentOut.model_validate(doc).model_dump()
    return DocumentDetail(
        **base,
        versions=[version_out(v) for v in doc.versions],
        fields=[FieldOut.model_validate(f) for f in fields],
        validation=doc.validation,
        field_summary=doc.field_summary,
        ocr_summary=doc.ocr_summary,
        analysis=doc.analysis,
    )


@router.post("/upload", response_model=list[UploadResult])
async def upload(
    request: Request,
    files: list[UploadFile] = File(...),
    company_id: uuid.UUID | None = Form(None),
    category: str = Form("auto"),
    job_id: uuid.UUID | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_role("editor")),
):
    settings = get_settings()
    if len(files) > settings.max_batch_files:
        raise HTTPException(400, f"At most {settings.max_batch_files} files can be uploaded at once.")
    company = get_company_or_404(db, company_id) if company_id else None
    job = get_job_or_404(db, job_id) if job_id else None
    if job and job.company_id and company and job.company_id != company.id:
        raise HTTPException(400, "These documents belong to a different company than the batch.")
    if job and len(job.items) + len(files) > settings.max_batch_files:
        raise HTTPException(400, f"A batch can contain at most {settings.max_batch_files} documents.")
    results: list[UploadResult] = []
    for f in files:
        name = doc_service.sanitize_filename(f.filename or "document.pdf")
        try:
            data = await f.read(settings.max_upload_bytes + 1)
        except Exception as exc:
            results.append(UploadResult(filename=name, ok=False, error=f"Upload failed: {exc}"))
            continue
        results.append(_ingest_upload(db, request, user, f.filename or "", data, f.content_type,
                                      company, job, category, settings.max_upload_bytes))
    return results


def _ingest_upload(db: Session, request: Request, user: User, filename: str, data: bytes, content_type: str | None,
                   company: Company | None, job, category: str, max_bytes: int) -> UploadResult:
    """Validate, store and analyse one uploaded PDF; never raises (errors become a failed result)."""
    import hashlib

    name = doc_service.sanitize_filename(filename or "document.pdf")
    try:
        analysis = doc_service.validate_upload(filename, data, content_type, max_bytes=max_bytes)
        digest = hashlib.sha256(data).hexdigest()
        dup_q = select(Document.id).where(Document.sha256 == digest)
        dup_q = dup_q.where(Document.company_id == company.id) if company else dup_q.where(
            Document.company_id.is_(None))
        duplicate = db.scalar(dup_q.limit(1))
        doc = doc_service.ingest_document(db, user=user, filename=name, data=data, company=company,
                                          category=category, analysis=analysis)
        if job:
            pos = (db.scalar(select(func.max(EditingJobItem.position)).where(EditingJobItem.job_id == job.id))
                   or 0) + 1
            db.add(EditingJobItem(job_id=job.id, document_id=doc.id, position=pos,
                                  base_version_id=doc.current_version_id, status="ready", changes=[]))
        audit(db, user, "document.uploaded", "document", doc.id, company_id=doc.company_id,
              summary=f"Uploaded {doc.filename}" + (f" to {company.name}" if company else ""), request=request)
        if doc.needs_ocr and ocr_service.ocr_available():
            doc.status = "analysing"  # OCR queued (background worker or browser-driven steps)
        db.commit()
        if doc.needs_ocr and ocr_service.ocr_available():
            dispatch("run_ocr", str(doc.id), str(user.id))
        return UploadResult(filename=name, ok=True, document=DocumentOut.model_validate(doc), duplicate_of=duplicate)
    except doc_service.UploadRejected as exc:
        db.rollback()
        return UploadResult(filename=name, ok=False, error=str(exc))
    except Exception as exc:  # keep processing remaining files
        db.rollback()
        return UploadResult(filename=name, ok=False, error=f"Upload failed: {exc}")


# Direct uploads: the browser sends the file straight to object storage with a
# one-time signed URL, so large PDFs never pass through the API's request-body
# limit (4.5 MB on Vercel). The API then reads the staged file and ingests it.


def _direct_upload_supported() -> bool:
    from app.services.storage import get_storage

    try:
        return hasattr(get_storage(), "create_upload_url")
    except Exception:
        return False


@router.get("/upload-options")
def upload_options(_: User = Depends(get_current_user)):
    settings = get_settings()
    direct = _direct_upload_supported()
    return {"direct": direct, "max_mb": settings.max_direct_upload_mb if direct else settings.max_upload_mb,
            "max_files": settings.max_batch_files}


class DirectUploadIn(BaseModel):
    filename: str
    size: int


class DirectCompleteIn(BaseModel):
    key: str
    filename: str
    company_id: uuid.UUID | None = None
    category: str = "auto"
    job_id: uuid.UUID | None = None


def _staging_prefix(user: User) -> str:
    return f"incoming/{user.id}/"


@router.post("/upload-url")
def create_upload_url(body: DirectUploadIn, user: User = Depends(require_role("editor"))):
    from app.services.storage import get_storage

    settings = get_settings()
    if not _direct_upload_supported():
        raise HTTPException(501, "Direct uploads are not available with this storage backend.")
    if not body.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are accepted.")
    if body.size <= 0 or body.size > settings.max_direct_upload_mb * 1024 * 1024:
        raise HTTPException(400, f"The file exceeds the maximum size of {settings.max_direct_upload_mb} MB.")
    key = f"{_staging_prefix(user)}{uuid.uuid4().hex}.pdf"
    return {"key": key, "url": get_storage().create_upload_url(key)}


@router.post("/upload-complete", response_model=UploadResult)
def complete_upload(body: DirectCompleteIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    from app.services.storage import StorageError, get_storage

    settings = get_settings()
    if not body.key.startswith(_staging_prefix(user)) or ".." in body.key:
        raise HTTPException(403, "This upload does not belong to you.")
    company = get_company_or_404(db, body.company_id) if body.company_id else None
    job = get_job_or_404(db, body.job_id) if body.job_id else None
    if job and job.company_id and company and job.company_id != company.id:
        raise HTTPException(400, "These documents belong to a different company than the batch.")
    if job and len(job.items) + 1 > settings.max_batch_files:
        raise HTTPException(400, f"A batch can contain at most {settings.max_batch_files} documents.")
    storage = get_storage()
    try:
        data = storage.read(body.key)
    except StorageError:
        raise HTTPException(404, "The uploaded file was not found. Please upload it again.")
    try:
        return _ingest_upload(db, request, user, body.filename, data, "application/pdf", company, job,
                              body.category, settings.max_direct_upload_mb * 1024 * 1024)
    finally:
        try:
            storage.delete(body.key)  # the document is stored under its own key; drop the staged copy
        except Exception:
            pass


@router.get("", response_model=Page)
def list_documents(
    q: str | None = None,
    company_id: uuid.UUID | None = None,
    unassigned: bool = False,
    category: str | None = None,
    status: str | None = None,
    edited: bool | None = None,
    year: int | None = None,
    month: int | None = Query(None, ge=1, le=12),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = Query("-created_at", pattern="^-?(created_at|filename|invoice_date|file_size|last_edited_at|"
                                               "invoice_number)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(Document).outerjoin(Company, Document.company_id == Company.id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Document.filename.ilike(like), Document.invoice_number.ilike(like),
                              Company.name.ilike(like)))
    if company_id:
        stmt = stmt.where(Document.company_id == company_id)
    elif unassigned:
        stmt = stmt.where(Document.company_id.is_(None))
    if category:
        stmt = stmt.where(Document.category.in_(category.split(",")))
    if status:
        stmt = stmt.where(Document.status.in_(status.split(",")))
    if edited is not None:
        stmt = stmt.where(Document.is_edited.is_(edited))
    if year:
        stmt = stmt.where(Document.folder_year == year)
    if month:
        stmt = stmt.where(Document.folder_month == month)
    if date_from:
        stmt = stmt.where(func.coalesce(Document.invoice_date, func.date(Document.created_at)) >= date_from)
    if date_to:
        stmt = stmt.where(func.coalesce(Document.invoice_date, func.date(Document.created_at)) <= date_to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    col = getattr(Document, sort.lstrip("-"))
    stmt = stmt.order_by(col.desc().nulls_last() if sort.startswith("-") else col.asc().nulls_last(),
                         Document.id)
    docs = db.scalars(stmt.options(selectinload(Document.company)).offset((page - 1) * page_size)
                      .limit(page_size)).all()
    return Page(items=[DocumentOut.model_validate(d) for d in docs], total=total, page=page, page_size=page_size)


@router.post("/download")
def download_many(body: IdsIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    docs = db.scalars(select(Document).where(Document.id.in_(body.ids))).all()
    if not docs:
        raise HTTPException(404, "No documents found.")
    entries = []
    for d in docs:
        if body.version == "original":
            v = doc_service.original_version(d)
        elif body.version == "edited":
            if not d.is_edited:
                continue
            v = d.current_version
        else:
            v = d.current_version
        folder = doc_service.slug(d.company.name) if d.company else "Unassigned"
        entries.append((folder, doc_service.download_name(d, v), v))
    if not entries:
        raise HTTPException(404, "None of the selected documents has an edited version.")
    data = build_zip(entries)
    audit(db, user, "documents.downloaded", "document", None, summary=f"Downloaded {len(entries)} document(s) as ZIP",
          details={"ids": [str(d.id) for d in docs]}, request=request, commit=True)
    return stream_bytes(data, "application/zip", {
        "Content-Disposition": f'attachment; filename="documents_{body.version}.zip"',
        "Cache-Control": "private, no-store"})


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return detail(db, get_document_or_404(db, document_id))


@router.get("/{document_id}/file")
def get_file(
    document_id: uuid.UUID,
    request: Request,
    version_id: uuid.UUID | None = None,
    which: str = Query("current", pattern="^(current|original)$"),
    download: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = get_document_or_404(db, document_id)
    if version_id:
        version = next((v for v in doc.versions if v.id == version_id), None)
        if not version:
            raise HTTPException(404, "Version not found.")
    elif which == "original":
        version = doc_service.original_version(doc)
    else:
        version = doc.current_version
    data = doc_service.read_version(version)
    if download:
        audit(db, user, "document.downloaded", "document", doc.id, company_id=doc.company_id,
              summary=f"Downloaded {doc.filename} (version {version.version_number})", request=request, commit=True)
    return stream_bytes(data, "application/pdf",
                    pdf_headers(doc_service.download_name(doc, version), inline=not download))


@router.patch("/{document_id}", response_model=DocumentOut)
def update_document(document_id: uuid.UUID, body: DocumentUpdateIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    doc = get_document_or_404(db, document_id)
    changes = {}
    if body.filename:
        new = doc_service.sanitize_filename(body.filename)
        changes["filename"] = [doc.filename, new]
        doc.filename = new
    if body.category and body.category != doc.category:
        changes["category"] = [doc.category, body.category]
        doc.category = body.category
        from app.services.validation import validate_invoice

        records = db.scalars(select(DetectedFieldRecord).where(
            DetectedFieldRecord.version_id == doc.current_version_id)).all()
        doc.validation = validate_invoice(doc_service.fields_from_records(records),
                                          is_invoice=doc.category in doc_service.INVOICE_CATEGORIES,
                                          company=doc.company)
    audit(db, user, "document.updated", "document", doc.id, company_id=doc.company_id,
          summary=f"Updated {doc.filename}", details=changes, request=request)
    db.commit()
    return doc


@router.post("/{document_id}/move", response_model=DocumentOut)
def move(document_id: uuid.UUID, body: MoveIn, request: Request, db: Session = Depends(get_db),
         user: User = Depends(require_role("editor"))):
    doc = get_document_or_404(db, document_id)
    company = get_company_or_404(db, body.company_id) if body.company_id else None
    old = doc.company.name if doc.company else "Unassigned"
    old_id = doc.company_id
    doc_service.move_document(db, doc, company)
    # re-detect fields: company specific detection (company name) changes
    version, data = doc_service.current_bytes(doc)
    doc_service.refresh_analysis(db, doc, version, data)
    audit(db, user, "document.moved", "document", doc.id, company_id=doc.company_id,
          summary=f"Moved {doc.filename} from {old} to {company.name if company else 'Unassigned'}",
          details={"from": str(old_id) if old_id else None, "to": str(body.company_id) if body.company_id else None},
          request=request)
    db.commit()
    return doc


@router.delete("/{document_id}")
def delete_document(document_id: uuid.UUID, request: Request, confirm: bool = Query(False),
                    db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    if not confirm:
        raise HTTPException(400, "Deletion must be confirmed.")
    doc = get_document_or_404(db, document_id)
    if user.role != "admin" and doc.uploaded_by_id != user.id:
        raise HTTPException(403, "Only administrators can delete documents uploaded by other users.")
    doc_service.delete_document_files(doc)
    audit(db, user, "document.deleted", "document", doc.id, company_id=doc.company_id,
          summary=f"Deleted {doc.filename} and {len(doc.versions)} version(s)", request=request)
    doc.current_version_id = None
    db.flush()
    db.delete(doc)
    db.commit()
    return {"ok": True}


OCR_STALE_MINUTES = 10


@router.post("/{document_id}/ocr", response_model=DocumentOut)
def start_ocr(document_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_role("editor"))):
    doc = get_document_or_404(db, document_id)
    if not ocr_service.ocr_available():
        raise HTTPException(503, "OCR is not available on this server (tesseract is not installed).")
    # Refuse a second run while one is in progress. A run that has been
    # "analysing" for over 10 minutes is treated as interrupted and may be retried.
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=OCR_STALE_MINUTES)
    claimed = db.execute(
        update(Document)
        .where(Document.id == doc.id, or_(Document.status != "analysing", Document.updated_at < cutoff))
        .values(status="analysing", updated_at=datetime.now(timezone.utc))
    ).rowcount
    if not claimed:
        db.rollback()
        raise HTTPException(409, "OCR is already running for this document. Please wait a moment.")
    doc.ocr_data = None
    doc.ocr_done = False
    db.commit()
    db.refresh(doc)
    audit(db, user, "document.ocr_started", "document", doc.id, company_id=doc.company_id,
          summary=f"Started OCR for {doc.filename}", request=request)
    db.commit()
    dispatch("run_ocr", str(doc.id), str(user.id))
    return doc


@router.post("/{document_id}/ocr/step")
def ocr_step(document_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(require_role("editor"))):
    """Advance OCR by a few pages (TASK_BACKEND=steps); otherwise just report progress."""
    from app.workers import tasks

    doc = get_document_or_404(db, document_id)
    if get_settings().task_backend == "steps" and doc.status == "analysing":
        progress = tasks.ocr_step(str(doc.id))
        db.expire_all()
        doc = get_document_or_404(db, document_id)
    else:
        progress = tasks.ocr_progress(doc)
    return {**progress, "document": DocumentOut.model_validate(doc).model_dump(mode="json")}


@router.post("/{document_id}/analyse", response_model=DocumentDetail)
def reanalyse(document_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(require_role("editor"))):
    doc = get_document_or_404(db, document_id)
    version, data = doc_service.current_bytes(doc)
    doc.analysis = pdf_engine.analyse_pdf(data).to_dict()
    doc_service.refresh_analysis(db, doc, version, data)
    db.commit()
    return detail(db, doc)


@router.get("/{document_id}/text")
def document_text(document_id: uuid.UUID, version_id: uuid.UUID | None = None, db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    """All text lines with positions (native text, or OCR words for scanned pages)."""
    doc = get_document_or_404(db, document_id)
    version = next((v for v in doc.versions if v.id == version_id), None) if version_id else doc.current_version
    if not version:
        raise HTTPException(404, "Version not found.")
    pdf, lines = doc_service.lines_for(doc, doc_service.read_version(version))
    pages = [{"number": p.number, "width": p.rect.width, "height": p.rect.height} for p in pdf]
    pdf.close()
    return {"pages": pages, "lines": pdf_engine.lines_as_dicts(lines)}


@router.post("/{document_id}/search")
def search_document(document_id: uuid.UUID, body: FindReplaceIn, db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    doc = get_document_or_404(db, document_id)
    _, data = doc_service.current_bytes(doc)
    pdf, lines = doc_service.lines_for(doc, data)
    matches = pdf_engine.find_matches(pdf, body.find, case_sensitive=body.case_sensitive,
                                      whole_word=body.whole_word, lines=lines)
    pdf.close()
    return [m.to_dict() for m in matches]


@router.get("/{document_id}/versions", response_model=list[VersionOut])
def list_versions(document_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return [version_out(v) for v in get_document_or_404(db, document_id).versions]


@router.get("/{document_id}/compare")
def compare_versions(document_id: uuid.UUID, a: uuid.UUID, b: uuid.UUID, db: Session = Depends(get_db),
                     _: User = Depends(get_current_user)):
    doc = get_document_or_404(db, document_id)
    va = next((v for v in doc.versions if v.id == a), None)
    vb = next((v for v in doc.versions if v.id == b), None)
    if not va or not vb:
        raise HTTPException(404, "Version not found.")
    diff = pdf_engine.compare_documents(doc_service.read_version(va), doc_service.read_version(vb))
    return {"a": version_out(va), "b": version_out(vb), "pages": diff}


@router.get("/{document_id}/versions/{version_id}/calculation.csv")
def calculation_csv(document_id: uuid.UUID, version_id: uuid.UUID, db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    """The calculation record of a saved version (figures changed, old/new value, difference, formula)."""
    from app.services import calculation as calc_service

    doc = get_document_or_404(db, document_id)
    version = next((v for v in doc.versions if v.id == version_id), None)
    if not version:
        raise HTTPException(404, "Version not found.")
    if not version.calculation:
        raise HTTPException(404, "This version has no calculation record.")
    stem = doc.filename.rsplit(".", 1)[0]
    return Response(calc_service.to_csv(version.calculation), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{stem}_v{version.version_number}_calculation.csv"'})


class TableCellsIn(BaseModel):
    page: int
    rect: list[float]


class TableColumnsIn(BaseModel):
    columns: dict[str, str]


ROLE_NAMES = {"description": "Description", "quantity": "Quantity", "unit_price": "Price per unit",
              "amount": "Line amount", "vat_rate": "VAT", "ignore": "Ignore"}


@router.post("/{document_id}/table-columns/cells")
def table_header_cells(document_id: uuid.UUID, body: TableCellsIn, db: Session = Depends(get_db),
                       _: User = Depends(get_current_user)):
    """The header cells inside a box the user drew over the line-item table's header row,
    with the role each one gets now (from the company's saved names or the built-in ones)."""
    from app.services import fields as field_service

    doc = get_document_or_404(db, document_id)
    _, data = doc_service.current_bytes(doc)
    pdf, lines = doc_service.lines_for(doc, data)
    pdf.close()
    x0, y0, x1, y1 = body.rect
    custom = doc_service.table_columns(doc.company)
    cells = []
    for ln in lines:
        b = ln.bbox
        if ln.page != body.page or not ln.text.strip():
            continue
        cy = (b[1] + b[3]) / 2
        if b[0] < x1 and b[2] > x0 and y0 <= cy <= y1:
            name = ln.text.strip()
            saved = (custom or {}).get(name)
            cells.append({"text": name, "rect": [round(v, 2) for v in b],
                          "role": saved or field_service.header_role(name, custom) or "ignore",
                          "saved": saved is not None})
    cells.sort(key=lambda c: c["rect"][0])
    return {"cells": cells, "company": doc.company.name if doc.company else None, "roles": ROLE_NAMES}


@router.put("/{document_id}/table-columns", response_model=DocumentDetail)
def save_table_columns(document_id: uuid.UUID, body: TableColumnsIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_role("editor"))):
    """Remember which line-item column each header is for this company, then read the document again."""
    doc = get_document_or_404(db, document_id)
    if not doc.company:
        raise HTTPException(400, "Choose the company for this document first: column names are remembered "
                                 "per company.")
    bad = [r for r in body.columns.values() if r not in ROLE_NAMES]
    if bad:
        raise HTTPException(422, f"Unknown column type: {bad[0]}")
    columns = {k.strip(): v for k, v in body.columns.items() if k.strip()}
    if not columns:
        raise HTTPException(422, "Assign at least one column.")
    roles = [r for r in columns.values() if r != "ignore"]
    if "description" not in roles or not ({"amount", "unit_price"} & set(roles)):
        raise HTTPException(422, "Mark at least the description column and the amount or price column.")
    dup = next((r for r in set(roles) if roles.count(r) > 1), None)
    if dup:
        raise HTTPException(422, f"{ROLE_NAMES[dup]} is assigned to more than one column.")
    company = doc.company
    company.table_columns = {**(company.table_columns or {}), **columns}
    version, data = doc_service.current_bytes(doc)
    doc_service.refresh_analysis(db, doc, version, data)
    lines = db.scalar(select(func.count()).select_from(DetectedFieldRecord).where(
        DetectedFieldRecord.version_id == version.id, DetectedFieldRecord.field_type == "line_item_amount"))
    audit(db, user, "company.table_columns", "company", company.id, company_id=company.id,
          summary=f"Set the line-item columns for {company.name}: "
                  + ", ".join(f"{k} = {ROLE_NAMES[v]}" for k, v in columns.items()),
          details={"columns": columns, "document_id": str(doc.id), "lines_found": lines}, request=request)
    db.commit()
    return detail(db, doc)


@router.post("/{document_id}/versions/{version_id}/redo", response_model=DocumentDetail)
def redo_version(document_id: uuid.UUID, version_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    """Apply an edited version's changes again to the PDF it was made from, with today's text drawing.

    The result is a new version; the old one stays in the history.
    """
    doc = get_document_or_404(db, document_id)
    v = next((x for x in doc.versions if x.id == version_id), None)
    if not v:
        raise HTTPException(404, "Version not found.")
    if v.id != doc.current_version_id:
        raise HTTPException(400, "Only the current version can be saved again.")
    parent = next((x for x in doc.versions if x.id == v.based_on_version_id), None)
    approved = [c for c in v.changes or [] if c.get("status") == "approved"]
    if v.kind != "edited" or not parent or not approved:
        raise HTTPException(400, "This version was not made in the editor, so there is nothing to apply again.")
    try:
        out, results = pdf_engine.apply_changes(doc_service.read_version(parent), editing.with_assets(approved),
                                                min_font_scale=get_settings().min_font_scale)
    except Exception as exc:
        raise HTTPException(422, f"The edits could not be applied again: {exc}")
    if not any(r.applied for r in results):
        raise HTTPException(422, "None of the edits could be applied again.")
    new = doc_service.create_version(
        db, doc, out, kind="edited", user=user, changes=approved, results=[r.to_dict() for r in results],
        rules=v.rules_applied, note=f"Version {v.version_number} saved again with the latest fixes",
        job_id=v.job_id, based_on=parent.id, approvals=v.approvals, calculation=v.calculation)
    doc_service.refresh_analysis(db, doc, new, out)
    audit(db, user, "document.edited", "document", doc.id, company_id=doc.company_id,
          summary=f"Saved version {v.version_number} of {doc.filename} again (new version {new.version_number})",
          request=request)
    db.commit()
    return detail(db, doc)


@router.post("/{document_id}/versions/{version_id}/restore", response_model=DocumentDetail)
def restore_version(document_id: uuid.UUID, version_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    doc = get_document_or_404(db, document_id)
    v = next((x for x in doc.versions if x.id == version_id), None)
    if not v:
        raise HTTPException(404, "Version not found.")
    if v.id == doc.current_version_id:
        raise HTTPException(400, "This version is already the current version.")
    data = doc_service.read_version(v)
    new = doc_service.create_version(db, doc, data, kind="restored", user=user, based_on=v.id,
                                     note=f"Restored from version {v.version_number}", changes=v.changes,
                                     rules=v.rules_applied)
    if v.kind == "original":
        doc.is_edited = False
    doc_service.refresh_analysis(db, doc, new, data)
    audit(db, user, "document.restored", "document", doc.id, company_id=doc.company_id,
          summary=f"Restored {doc.filename} to version {v.version_number} (new version {new.version_number})",
          request=request)
    db.commit()
    return detail(db, doc)
