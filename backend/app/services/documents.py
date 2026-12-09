"""Document lifecycle: upload validation, versions, analysis, moving, deleting, naming."""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Company, DetectedFieldRecord, Document, DocumentVersion, User
from app.services import fields as field_service
from app.services import pdf_engine
from app.services.storage import get_storage
from app.services.validation import parse_date, validate_invoice

CATEGORIES = ["sales_invoice", "purchase_invoice", "quotation", "receipt", "contract", "other"]
CATEGORY_LABELS = {
    "sales_invoice": "Invoice",
    "purchase_invoice": "PurchaseInvoice",
    "quotation": "Quotation",
    "receipt": "Receipt",
    "contract": "Contract",
    "other": "Document",
}
INVOICE_CATEGORIES = {"sales_invoice", "purchase_invoice"}


class UploadRejected(ValueError):
    pass


def sanitize_filename(name: str) -> str:
    name = unicodedata.normalize("NFKD", name or "document.pdf")
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" ._") or "document"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name[:200]


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "", text.title())
    return text[:40] or "Unassigned"


def validate_upload(filename: str, data: bytes, content_type: str | None = None,
                    max_bytes: int | None = None) -> pdf_engine.DocumentAnalysis:
    settings = get_settings()
    if not data:
        raise UploadRejected("The file is empty.")
    limit = max_bytes or settings.max_upload_bytes
    if len(data) > limit:
        raise UploadRejected(f"The file exceeds the maximum size of {limit // (1024 * 1024)} MB.")
    if not filename.lower().endswith(".pdf"):
        raise UploadRejected("Only PDF files are accepted.")
    if content_type and content_type not in ("application/pdf", "application/x-pdf", "application/octet-stream",
                                             "binary/octet-stream"):
        raise UploadRejected("Only PDF files are accepted.")
    if b"%PDF-" not in data[:1024]:
        raise UploadRejected("The file is not a valid PDF (missing PDF header).")
    try:
        analysis = pdf_engine.analyse_pdf(data)
    except pdf_engine.PDFValidationError as exc:
        raise UploadRejected(str(exc)) from exc
    if analysis.is_encrypted:
        raise UploadRejected("Password-protected PDFs cannot be edited. Remove the password and upload again.")
    if analysis.page_count == 0:
        raise UploadRejected("The PDF has no pages.")
    if analysis.page_count > settings.max_pages_per_document:
        raise UploadRejected(f"The PDF has {analysis.page_count} pages; the maximum is "
                             f"{settings.max_pages_per_document}.")
    if analysis.has_javascript and settings.reject_pdf_javascript:
        raise UploadRejected("The PDF contains embedded JavaScript or launch actions and was rejected for security "
                             "reasons.")
    return analysis


def storage_key(company_id: uuid.UUID | None, year: int, month: int, kind: str) -> str:
    folder = "edited" if kind in ("edited", "restored") else "original"
    base = f"companies/{company_id}" if company_id else "unassigned"
    return f"{base}/{year:04d}/{month:02d}/{folder}/{uuid.uuid4().hex}.pdf"


def read_version(version: DocumentVersion) -> bytes:
    return get_storage().read(version.storage_key)


def current_bytes(doc: Document) -> tuple[DocumentVersion, bytes]:
    version = doc.current_version or doc.versions[-1]
    return version, read_version(version)


def original_version(doc: Document) -> DocumentVersion:
    return next(v for v in doc.versions if v.version_number == 1)


def create_version(
    db: Session,
    doc: Document,
    data: bytes,
    *,
    kind: str,
    user: User | None,
    changes: list | None = None,
    results: list | None = None,
    rules: list | None = None,
    note: str | None = None,
    job_id: uuid.UUID | None = None,
    based_on: uuid.UUID | None = None,
    approvals: list | None = None,
    calculation: list | None = None,
) -> DocumentVersion:
    number = (db.scalar(select(func.max(DocumentVersion.version_number)).where(
        DocumentVersion.document_id == doc.id)) or 0) + 1
    key = storage_key(doc.company_id, doc.folder_year, doc.folder_month, kind)
    get_storage().save(key, data)
    page_count = pdf_engine.open_pdf(data).page_count
    version = DocumentVersion(
        document_id=doc.id,
        version_number=number,
        kind=kind,
        storage_key=key,
        file_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=page_count,
        changes=changes,
        results=results,
        rules_applied=rules,
        approvals=approvals,
        calculation=calculation,
        note=note,
        job_id=job_id,
        based_on_version_id=based_on,
        created_by_id=user.id if user else None,
    )
    doc.versions.append(version)
    db.flush()
    doc.current_version_id = version.id
    doc.current_version = version
    doc.file_size = len(data)
    doc.page_count = page_count
    if kind != "original":
        doc.is_edited = True
        doc.last_edited_at = datetime.now(timezone.utc)
    return version


def guess_category(fields: list[field_service.DetectedField], text: str, company: Company | None) -> str:
    lower = text.lower()
    if re.search(r"\b(quotation|quote|offerte)\b", lower):
        return "quotation"
    if re.search(r"\b(receipt|kassabon|kwitantie)\b", lower):
        return "receipt"
    if re.search(r"\b(agreement|contract|overeenkomst)\b", lower) and not any(
            f.field_type == "invoice_number" for f in fields):
        return "contract"
    if any(f.field_type == "invoice_number" for f in fields) or re.search(r"\b(invoice|factuur)\b", lower):
        if company:
            # if the company's details appear in the top part of page 1 or in the footer it is the issuer
            if any(f.field_type == "company_name" and f.page == 0 for f in fields):
                return "sales_invoice"
            if company.vat_number and company.vat_number.replace(" ", "") in text.replace(" ", ""):
                return "sales_invoice"
            return "purchase_invoice"
        return "sales_invoice"
    return "other"


def lines_for(doc: Document, data: bytes) -> tuple[Any, list[pdf_engine.Line]]:
    pdf = pdf_engine.open_pdf(data)
    ocr = None
    if doc.ocr_data:
        ocr = {int(k): v for k, v in doc.ocr_data.items()}
    return pdf, pdf_engine.extract_lines(pdf, ocr)


def table_columns(company: Company | None) -> dict[str, str] | None:
    """Line-item column names the user assigned for this company's invoices ({header: role})."""
    return dict(company.table_columns) if company and company.table_columns else None


def detect_and_store_fields(db: Session, doc: Document, version: DocumentVersion, data: bytes
                            ) -> list[field_service.DetectedField]:
    """Detect fields and store them for the version. A field found again at the same place keeps
    its id, so edits that refer to it (by field id) still point at it after re-detecting."""
    pdf, lines = lines_for(doc, data)
    names = []
    if doc.company:
        names = [n for n in {doc.company.name, doc.company.legal_name} if n]
    widths = {p.number: p.rect.width for p in pdf}
    detected = field_service.detect_fields(lines, widths, names, table_columns(doc.company))
    pdf.close()

    def key(field_type: str, page: int, rect: list[float]) -> tuple:
        return field_type, page, tuple(round(v) for v in rect)

    existing = {key(r.field_type, r.page, r.rect): r for r in db.scalars(
        select(DetectedFieldRecord).where(DetectedFieldRecord.version_id == version.id))}
    for f in detected:
        rec = existing.pop(key(f.field_type, f.page, f.rect), None)
        if rec is None:
            rec = DetectedFieldRecord(document_id=doc.id, version_id=version.id)
            db.add(rec)
        rec.field_type, rec.label, rec.value, rec.page, rec.rect = f.field_type, f.label, f.value, f.page, f.rect
        rec.confidence, rec.source, rec.group, rec.match = f.confidence, f.source, f.group, f.match
    for rec in existing.values():
        db.delete(rec)
    db.flush()
    doc.field_summary = field_service.summarise_fields(detected)
    doc.validation = validate_invoice(detected, is_invoice=doc.category in INVOICE_CATEGORIES, company=doc.company)
    return detected


def fields_from_records(records: list[DetectedFieldRecord]) -> list[field_service.DetectedField]:
    return [
        field_service.DetectedField(
            field_type=r.field_type, label=r.label, value=r.value, page=r.page, rect=r.rect,
            confidence=r.confidence, source=r.source, match=r.match, group=r.group,
        )
        for r in records
    ]


def ingest_document(
    db: Session,
    *,
    user: User | None,
    filename: str,
    data: bytes,
    company: Company | None,
    category: str = "auto",
    analysis: pdf_engine.DocumentAnalysis | None = None,
) -> Document:
    """Store a validated upload as a new document with version 1 (original)."""
    analysis = analysis or validate_upload(filename, data)
    today = date.today()
    # file the document under the invoice month when an invoice date can be read reliably
    folder_date = today
    if not analysis.needs_ocr:
        try:
            pdf = pdf_engine.open_pdf(data)
            names = [n for n in {company.name, company.legal_name} if n] if company else []
            pre = field_service.detect_fields(pdf_engine.extract_lines(pdf), {p.number: p.rect.width for p in pdf},
                                              names, table_columns(company))
            pdf.close()
            parsed = parse_date(field_service.summarise_fields(pre).get("invoice_date"))
            if parsed and 1990 <= parsed.year <= today.year + 1:
                folder_date = parsed
        except Exception:
            pass
    safe = sanitize_filename(filename)
    doc = Document(
        company_id=company.id if company else None,
        company=company,
        filename=safe,
        original_filename=safe,
        category=category if category in CATEGORIES else "other",
        status="analysing",
        folder_year=folder_date.year,
        folder_month=folder_date.month,
        sha256=hashlib.sha256(data).hexdigest(),
        file_size=len(data),
        page_count=analysis.page_count,
        is_scanned=analysis.is_scanned,
        needs_ocr=analysis.needs_ocr,
        analysis=analysis.to_dict(),
        warnings=list(analysis.warnings),
        uploaded_by_id=user.id if user else None,
    )
    db.add(doc)
    db.flush()
    version = create_version(db, doc, data, kind="original", user=user, note="Original upload")
    refresh_analysis(db, doc, version, data, category=category)
    return doc


def refresh_analysis(db: Session, doc: Document, version: DocumentVersion, data: bytes, category: str = "keep"
                     ) -> None:
    detected = detect_and_store_fields(db, doc, version, data)
    if category == "auto":
        text = "\n".join(pdf_engine.page_texts(data))
        if doc.ocr_data:
            text += "\n" + " ".join(w["text"] for words in doc.ocr_data.values() for w in words)
        doc.category = guess_category(detected, text, doc.company)
        doc.validation = validate_invoice(detected, is_invoice=doc.category in INVOICE_CATEGORIES, company=doc.company)
    summary = doc.field_summary or {}
    doc.invoice_number = (summary.get("invoice_number") or None)
    doc.invoice_date = parse_date(summary.get("invoice_date"))
    if doc.needs_ocr and not doc.ocr_done:
        doc.status = "requires_review"
    else:
        doc.status = "completed" if doc.is_edited else "ready"


def unique_name(name: str, used: set[str]) -> str:
    base, ext = (name[:-4], ".pdf") if name.lower().endswith(".pdf") else (name, "")
    candidate = f"{base}{ext}"
    i = 2
    while candidate.lower() in used:
        candidate = f"{base}_{i}{ext}"
        i += 1
    used.add(candidate.lower())
    return candidate


def download_name(doc: Document, version: DocumentVersion | None = None, sequence: int | None = None) -> str:
    company = slug(doc.company.name) if doc.company else "Unassigned"
    label = CATEGORY_LABELS.get(doc.category, "Document")
    year = doc.invoice_date.year if doc.invoice_date else doc.folder_year
    if doc.invoice_number:
        ident = re.sub(r"[^A-Za-z0-9\-]+", "", doc.invoice_number)[:40]
    else:
        ident = re.sub(r"[^A-Za-z0-9\-]+", "", doc.filename[:-4] if doc.filename.lower().endswith(".pdf")
                       else doc.filename)[:40] or f"{sequence or 1:03d}"
    suffix = ""
    if version is not None:
        if version.kind == "original":
            suffix = "_original"
        elif version.version_number > 1 and doc.current_version_id != version.id:
            suffix = f"_v{version.version_number}"
        else:
            suffix = "_edited" if version.kind != "original" else ""
    return f"{company}_{label}_{year}_{ident}{suffix}.pdf"


def move_document(db: Session, doc: Document, company: Company | None) -> None:
    """Move a document (and all its versions) to another company's folder."""
    storage = get_storage()
    new_company_id = company.id if company else None
    if doc.company_id == new_company_id:
        return
    old_keys = []
    for v in doc.versions:
        data = storage.read(v.storage_key)
        new_key = storage_key(new_company_id, doc.folder_year, doc.folder_month, v.kind)
        storage.save(new_key, data)
        old_keys.append(v.storage_key)
        v.storage_key = new_key
    doc.company_id = new_company_id
    doc.company = company
    db.flush()
    for key in old_keys:
        storage.delete(key)


def delete_document_files(doc: Document) -> None:
    storage = get_storage()
    for v in doc.versions:
        try:
            storage.delete(v.storage_key)
        except Exception:
            pass
