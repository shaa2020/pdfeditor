"""Shared API dependencies and helpers."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Company, Document, EditingJob, EditingJobItem


def get_company_or_404(db: Session, company_id: uuid.UUID) -> Company:
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(404, "Company not found.")
    return company


def get_document_or_404(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    return doc


def get_job_or_404(db: Session, job_id: uuid.UUID) -> EditingJob:
    job = db.get(EditingJob, job_id)
    if not job:
        raise HTTPException(404, "Editing job not found.")
    return job


def get_item_or_404(db: Session, job: EditingJob, item_id: uuid.UUID) -> EditingJobItem:
    item = db.get(EditingJobItem, item_id)
    if not item or item.job_id != job.id:
        raise HTTPException(404, "Document is not part of this job.")
    return item


def pdf_headers(filename: str, inline: bool = True) -> dict[str, str]:
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode().replace('"', "") or "document.pdf"
    disposition = "inline" if inline else "attachment"
    return {
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }


def stream_bytes(data: bytes, media_type: str, headers: dict[str, str] | None = None):
    """Send a file in chunks.

    Streamed (chunked) responses are not subject to the response-size cap of
    serverless hosts such as Vercel, so large PDFs and ZIPs still download.
    """
    from fastapi.responses import StreamingResponse

    chunk = 256 * 1024

    def gen():
        for i in range(0, len(data), chunk):
            yield data[i:i + chunk]

    return StreamingResponse(gen(), media_type=media_type, headers=headers)
