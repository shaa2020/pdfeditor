"""Background tasks (OCR and bulk processing).

Tasks run either on Celery workers (TASK_BACKEND=celery) or in a thread pool
inside the API process (TASK_BACKEND=inline). Each bulk item is processed in
its own transaction so one failing document never stops the others.
"""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Document, EditingJob, EditingJobItem, User
from app.services import documents as doc_service
from app.services import ocr as ocr_service
from app.services.editing import commit_item, refresh_job_status, rules_for_item

log = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-worker")


def run_ocr(document_id: str, user_id: str | None = None) -> None:
    db = SessionLocal()
    try:
        doc = db.get(Document, uuid.UUID(document_id))
        if not doc:
            return
        try:
            doc.status = "analysing"
            db.commit()
            version = doc_service.original_version(doc)
            data = doc_service.read_version(version)
            result = ocr_service.ocr_document(data)
            doc.ocr_data = {str(k): v for k, v in result.items()}
            doc.ocr_summary = ocr_service.ocr_summary(result)
            doc.ocr_done = True
            current, cur_data = doc_service.current_bytes(doc)
            doc_service.refresh_analysis(db, doc, current, cur_data, category="auto" if doc.category == "other"
                                         else "keep")
            doc.warnings = [w for w in (doc.warnings or []) if "OCR is required" not in w and "need OCR" not in w]
            quality = doc.ocr_summary["quality"]
            doc.warnings.append(f"OCR completed (average confidence {doc.ocr_summary['average_confidence']}%, "
                                f"quality: {quality}). Verify recognised values before editing.")
            doc.status = "ready" if quality != "poor" else "requires_review"
            doc.error = None
        except Exception as exc:  # pragma: no cover - depends on tesseract
            log.exception("OCR failed")
            doc.status = "failed"
            doc.error = f"OCR failed: {exc}"
        db.commit()
    finally:
        db.close()


def process_item(item_id: str, user_id: str | None = None) -> None:
    db = SessionLocal()
    try:
        item = db.get(EditingJobItem, uuid.UUID(item_id))
        if not item:
            return
        user = db.get(User, uuid.UUID(user_id)) if user_id else None
        job = item.job
        item.status = "processing"
        item.started_at = datetime.now(timezone.utc)
        item.document.status = "processing"
        db.commit()
        try:
            rules = rules_for_item(job, item)
            commit_item(db, item, user, rules=rules)
            if item.status == "no_changes":
                item.document.status = "completed" if item.document.is_edited else "ready"
            item.error = None
            db.commit()
        except Exception as exc:
            db.rollback()
            item = db.get(EditingJobItem, uuid.UUID(item_id))
            log.exception("Processing failed for item %s", item_id)
            item.status = "failed"
            item.error = _friendly_error(exc)
            item.finished_at = datetime.now(timezone.utc)
            item.document.status = "failed"
            item.document.error = item.error
            db.commit()
        job = db.get(EditingJob, item.job_id)
        db.refresh(job)
        refresh_job_status(job)
        db.commit()
    finally:
        db.close()


def _friendly_error(exc: Exception) -> str:
    msg = str(exc) or exc.__class__.__name__
    if "File not found" in msg:
        return "The stored PDF file could not be found."
    return f"Processing failed: {msg[:300]}"


def process_job(job_id: str, user_id: str | None = None, item_ids: list[str] | None = None) -> None:
    db = SessionLocal()
    try:
        ids = item_ids
        if ids is None:
            ids = [str(i) for i in db.scalars(select(EditingJobItem.id).where(
                EditingJobItem.job_id == uuid.UUID(job_id), EditingJobItem.status == "queued"))]
    finally:
        db.close()
    for item_id in ids:
        process_item(item_id, user_id)


# --------------------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------------------


def dispatch(name: str, *args) -> None:
    settings = get_settings()
    if settings.task_backend == "celery":
        from app.workers.celery_app import celery_app

        celery_app.send_task(f"app.workers.tasks.{name}_task", args=list(args))
    elif settings.task_backend == "sync":
        globals()[name](*args)
    else:
        _executor.submit(_safe_call, name, *args)


def _safe_call(name: str, *args) -> None:
    try:
        globals()[name](*args)
    except Exception:  # pragma: no cover
        log.exception("Background task %s failed", name)


try:  # register Celery tasks when celery is importable
    from app.workers.celery_app import celery_app

    @celery_app.task(name="app.workers.tasks.run_ocr_task")
    def run_ocr_task(document_id: str, user_id: str | None = None) -> None:
        run_ocr(document_id, user_id)

    @celery_app.task(name="app.workers.tasks.process_job_task")
    def process_job_task(job_id: str, user_id: str | None = None, item_ids: list[str] | None = None) -> None:
        # fan out: one task per item so a crash in one document never blocks others
        db = SessionLocal()
        try:
            ids = item_ids or [str(i) for i in db.scalars(select(EditingJobItem.id).where(
                EditingJobItem.job_id == uuid.UUID(job_id), EditingJobItem.status == "queued"))]
        finally:
            db.close()
        for item_id in ids:
            celery_app.send_task("app.workers.tasks.process_item_task", args=[item_id, user_id])

    @celery_app.task(name="app.workers.tasks.process_item_task")
    def process_item_task(item_id: str, user_id: str | None = None) -> None:
        process_item(item_id, user_id)
except Exception:  # pragma: no cover
    pass
