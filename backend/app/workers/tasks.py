"""Background tasks (OCR and bulk processing).

Tasks run on Celery workers (TASK_BACKEND=celery), in a thread pool inside
the API process (inline), synchronously (sync, tests), or in short steps driven
by the browser (steps, for serverless hosts where long requests are dropped). Each bulk item is processed in
its own transaction so one failing document never stops the others.
"""

from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.tenancy import set_workspace
from app.models import Document, EditingJob, EditingJobItem, User
from app.services import documents as doc_service
from app.services import ocr as ocr_service
from app.services.editing import commit_item, refresh_job_status, rules_for_item

log = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-worker")


def run_ocr(document_id: str, user_id: str | None = None) -> None:
    """OCR every page of a document in one go (worker/background modes)."""
    db = SessionLocal()
    try:
        doc = db.get(Document, uuid.UUID(document_id))
        if not doc:
            return
        set_workspace(db, doc.workspace_id)
        doc.status = "analysing"
        doc.ocr_data = None
        doc.ocr_done = False
        db.commit()
    finally:
        db.close()
    ocr_step(document_id, budget_s=None)


def ocr_progress(doc: Document) -> dict:
    total = max(doc.page_count or 0, 1)
    done = len(doc.ocr_data or {})
    finished = doc.status != "analysing" or doc.ocr_done
    return {"pages_done": total if doc.ocr_done else min(done, total), "pages_total": total, "finished": finished}


def ocr_step(document_id: str, budget_s: float | None = 12.0) -> dict:
    """OCR the next page(s) of a document, saving progress after each call.

    Used directly by the API when TASK_BACKEND=steps: the browser calls it
    repeatedly, so no single HTTP request runs for long (serverless hosts and
    mobile browsers drop long requests). The document row is locked while a
    step runs so two callers never OCR the same page twice.
    """
    db = SessionLocal()
    try:
        doc = db.scalars(select(Document).where(Document.id == uuid.UUID(document_id)).with_for_update()).first()
        if not doc:
            return {"pages_done": 0, "pages_total": 0, "finished": True}
        set_workspace(db, doc.workspace_id)
        if doc.status != "analysing" or doc.ocr_done:
            db.commit()
            return ocr_progress(doc)
        try:
            data = doc_service.read_version(doc_service.original_version(doc))
            partial = dict(doc.ocr_data or {})
            total = max(doc.page_count or 0, 1)
            todo = [p for p in range(total) if str(p) not in partial]
            started = time.monotonic()
            for n, page_no in enumerate(todo):
                if budget_s is not None and n > 0 and time.monotonic() - started > budget_s:
                    break
                result = ocr_service.ocr_document(data, pages=[page_no])
                partial[str(page_no)] = result.get(page_no, [])
            doc.ocr_data = partial
            flag_modified(doc, "ocr_data")
            doc.updated_at = datetime.now(timezone.utc)
            if len(partial) >= total:
                _finish_ocr(db, doc)
        except Exception as exc:  # pragma: no cover - depends on tesseract
            log.exception("OCR failed")
            doc.status = "failed"
            doc.error = f"OCR failed: {str(exc)[:300]}"
        db.commit()
        return ocr_progress(doc)
    finally:
        db.close()


def _finish_ocr(db, doc: Document) -> None:
    result = {int(k): v for k, v in (doc.ocr_data or {}).items()}
    doc.ocr_summary = ocr_service.ocr_summary(result)
    doc.ocr_done = True
    current, cur_data = doc_service.current_bytes(doc)
    doc_service.refresh_analysis(db, doc, current, cur_data, category="auto" if doc.category == "other" else "keep")
    doc.warnings = [w for w in (doc.warnings or []) if "OCR is required" not in w and "need OCR" not in w]
    quality = doc.ocr_summary["quality"]
    doc.warnings.append(f"OCR completed (average confidence {doc.ocr_summary['average_confidence']}%, "
                        f"quality: {quality}). Verify recognised values before editing.")
    doc.status = "ready" if quality != "poor" else "requires_review"
    doc.error = None


def job_step(job_id: str, user_id: str | None = None, budget_s: float = 15.0) -> None:
    """Process queued items of a job for up to ``budget_s`` seconds (TASK_BACKEND=steps)."""
    started = time.monotonic()
    processed = 0
    db = SessionLocal()
    try:  # items left "processing" by an interrupted call go back to the queue
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
        job = db.get(EditingJob, uuid.UUID(job_id))
        if not job:
            return
        set_workspace(db, job.workspace_id)
        for stuck in db.scalars(select(EditingJobItem).where(
                EditingJobItem.job_id == uuid.UUID(job_id), EditingJobItem.status == "processing",
                EditingJobItem.started_at < cutoff)):
            stuck.status = "queued"
        db.commit()
    finally:
        db.close()
    while processed == 0 or time.monotonic() - started < budget_s:
        db = SessionLocal()
        try:
            job = db.get(EditingJob, uuid.UUID(job_id))
            if not job:
                return
            set_workspace(db, job.workspace_id)
            # Claim one queued item; SKIP LOCKED keeps concurrent callers apart.
            item = db.scalars(select(EditingJobItem).where(
                EditingJobItem.job_id == uuid.UUID(job_id), EditingJobItem.status == "queued")
                .order_by(EditingJobItem.position).limit(1).with_for_update(skip_locked=True)).first()
            if not item:
                job = db.get(EditingJob, uuid.UUID(job_id))
                if job:
                    refresh_job_status(job)
                    db.commit()
                return
            item.status = "processing"
            item_id = str(item.id)
            db.commit()
        finally:
            db.close()
        process_item(item_id, user_id)
        processed += 1


def process_item(item_id: str, user_id: str | None = None) -> None:
    db = SessionLocal()
    try:
        item = db.get(EditingJobItem, uuid.UUID(item_id))
        if not item:
            return
        set_workspace(db, item.workspace_id)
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
        job = db.get(EditingJob, uuid.UUID(job_id))
        if not job:
            return
        set_workspace(db, job.workspace_id)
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
    elif settings.task_backend == "steps":
        return  # the browser drives the work in short steps (see ocr_step / job_step)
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
            job = db.get(EditingJob, uuid.UUID(job_id))
            if not job:
                return
            set_workspace(db, job.workspace_id)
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

