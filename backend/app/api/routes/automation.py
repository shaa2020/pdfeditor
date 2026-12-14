"""Payment reminders, recurring invoices, and the daily job that runs both."""

from __future__ import annotations

import hmac
import logging
import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.invoicing import _balance, _credited, _invoice_dict, _load
from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.security import get_current_user, require_role
from app.models import Invoice, RecurringInvoice, User
from app.services.audit import audit
from app.services.automation import run_recurring, send_due_reminders, send_reminder

logger = logging.getLogger(__name__)
router = APIRouter(tags=["automation"])


# ---------------------------------------------------------------- the daily job

@router.get("/api/internal/daily", include_in_schema=False)
def daily_job(authorization: str | None = Header(default=None)):
    """Run by the Vercel schedule "daily-invoicing": make recurring invoices, then send due reminders."""
    secret = get_settings().cron_secret
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Scheduled jobs are not configured.")
    if not authorization or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authorised.")
    db = SessionLocal()
    try:
        recurring = run_recurring(db)
        reminders = send_due_reminders(db)
    finally:
        db.close()
    logger.info("Daily invoicing: recurring=%s reminders=%s", recurring, reminders)
    return {"recurring": recurring, "reminders": reminders}


# ---------------------------------------------------------------- reminders

@router.post("/api/invoices/{invoice_id}/remind")
def remind_now(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_role("editor"))):
    """Send a payment reminder right away."""
    invoice = _load(db, invoice_id, lock=True)
    if invoice.document_kind not in ("invoice", "debit_note") or invoice.status in ("draft", "void"):
        raise HTTPException(409, "Reminders are only for issued invoices.")
    if _balance(invoice, _credited(db, invoice)) <= 0:
        raise HTTPException(409, "This invoice is already paid.")
    send_reminder(db, invoice, user, request=request)
    db.commit()
    return _invoice_dict(db, invoice)


# ---------------------------------------------------------------- recurring invoices

class RecurringIn(BaseModel):
    source_invoice_id: uuid.UUID
    interval_months: Literal[1, 2, 3, 6, 12] = 1
    next_date: date
    end_date: date | None = None
    auto_issue: bool = True
    auto_send: bool = False

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date and self.end_date < self.next_date:
            raise ValueError("The end date must be after the first date.")
        if self.auto_send and not self.auto_issue:
            raise ValueError("Invoices are only emailed once they are issued.")
        return self


class RecurringUpdate(BaseModel):
    interval_months: Literal[1, 2, 3, 6, 12] | None = None
    next_date: date | None = None
    end_date: date | None = None
    auto_issue: bool | None = None
    auto_send: bool | None = None
    active: bool | None = None
    clear_end_date: bool = Field(False, description="Remove the end date.")


def _recurring_dict(db: Session, rec: RecurringInvoice) -> dict:
    source = db.get(Invoice, rec.source_invoice_id)
    last = db.get(Invoice, rec.last_invoice_id) if rec.last_invoice_id else None
    customer = ((source.customer_snapshot or {}).get("name") or source.customer.name) if source else ""
    return {
        "id": str(rec.id), "company_id": str(rec.company_id), "source_invoice_id": str(rec.source_invoice_id),
        "source_number": source.invoice_number if source else None, "customer_name": customer,
        "total": str(source.total) if source else None, "currency": source.currency if source else "EUR",
        "interval_months": rec.interval_months, "next_date": rec.next_date.isoformat(),
        "end_date": rec.end_date.isoformat() if rec.end_date else None, "auto_issue": rec.auto_issue,
        "auto_send": rec.auto_send, "active": rec.active, "created_count": rec.created_count,
        "last_invoice_id": str(rec.last_invoice_id) if rec.last_invoice_id else None,
        "last_invoice_number": last.invoice_number if last else None, "last_error": rec.last_error,
    }


def _get_recurring(db: Session, rec_id: uuid.UUID) -> RecurringInvoice:
    rec = db.get(RecurringInvoice, rec_id)
    if not rec:
        raise HTTPException(404, "Recurring invoice not found.")
    return rec


@router.get("/api/recurring")
def list_recurring(company_id: uuid.UUID | None = None, source_invoice_id: uuid.UUID | None = None,
                   db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    stmt = select(RecurringInvoice).order_by(RecurringInvoice.active.desc(), RecurringInvoice.next_date)
    if company_id:
        stmt = stmt.where(RecurringInvoice.company_id == company_id)
    if source_invoice_id:
        stmt = stmt.where(RecurringInvoice.source_invoice_id == source_invoice_id)
    return [_recurring_dict(db, r) for r in db.scalars(stmt).all()]


@router.post("/api/recurring", status_code=201)
def create_recurring(body: RecurringIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_role("editor"))):
    source = _load(db, body.source_invoice_id)
    if source.document_kind not in ("invoice", "debit_note") or source.status == "void":
        raise HTTPException(422, "Only an invoice can repeat. Pick an invoice that isn't voided.")
    if body.next_date < date.today():
        raise HTTPException(422, "The first date can't be in the past.")
    rec = RecurringInvoice(company_id=source.company_id, source_invoice_id=source.id,
                           interval_months=body.interval_months, next_date=body.next_date, end_date=body.end_date,
                           auto_issue=body.auto_issue, auto_send=body.auto_send, created_by_id=user.id)
    db.add(rec)
    db.flush()
    audit(db, user, "invoice.recurring_started", "invoice", source.id, company_id=source.company_id,
          summary=f"Set {source.invoice_number or 'a draft'} to repeat every {body.interval_months} month(s)",
          request=request)
    db.commit()
    return _recurring_dict(db, rec)


@router.patch("/api/recurring/{rec_id}")
def update_recurring(rec_id: uuid.UUID, body: RecurringUpdate, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_role("editor"))):
    rec = _get_recurring(db, rec_id)
    for field in ("interval_months", "next_date", "end_date", "auto_issue", "auto_send", "active"):
        value = getattr(body, field)
        if value is not None:
            setattr(rec, field, value)
    if body.clear_end_date:
        rec.end_date = None
    if rec.auto_send and not rec.auto_issue:
        rec.auto_send = False
    if rec.active and rec.end_date and rec.end_date < rec.next_date:
        raise HTTPException(422, "The end date must be after the next date.")
    if body.active:
        rec.last_error = None
    audit(db, user, "invoice.recurring_updated", "invoice", rec.source_invoice_id, company_id=rec.company_id,
          summary="Changed a recurring invoice", request=request)
    db.commit()
    return _recurring_dict(db, rec)


@router.delete("/api/recurring/{rec_id}")
def delete_recurring(rec_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_role("editor"))):
    rec = _get_recurring(db, rec_id)
    audit(db, user, "invoice.recurring_stopped", "invoice", rec.source_invoice_id, company_id=rec.company_id,
          summary="Stopped a recurring invoice", request=request)
    db.delete(rec)
    db.commit()
    return {"ok": True}
