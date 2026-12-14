"""Daily jobs: recurring invoices and payment reminders.

Both run from the "daily-invoicing" schedule (see vercel.json and routes/automation.py) across every
workspace, so each item switches the session to its own workspace before touching anything.
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import set_workspace
from app.models import Company, Invoice, RecurringInvoice, User
from app.services.audit import audit

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("issued", "sent")


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def reminder_schedule(days: str | None) -> list[int]:
    """"7,14,30" -> [7, 14, 30]."""
    out = sorted({int(p) for p in (days or "").replace(" ", "").split(",") if p.isdigit() and 0 < int(p) <= 365})
    return out[:5] or [7, 14, 30]


def _detail(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        detail = detail.get("message") or str(detail)
    return str(detail)


def reminder_due(invoice: Invoice, company: Company, balance: Decimal, today: date) -> bool:
    """Whether the next reminder for this invoice is due today."""
    if not company.reminders_enabled or balance <= 0:
        return False
    if invoice.document_kind not in ("invoice", "debit_note") or invoice.status not in OPEN_STATUSES:
        return False
    if invoice.last_reminder_at and invoice.last_reminder_at.date() >= today:
        return False
    schedule = reminder_schedule(company.reminder_days)
    sent = invoice.reminders_sent or 0
    return sent < len(schedule) and (today - invoice.due_date).days >= schedule[sent]


def send_reminder(db: Session, invoice: Invoice, user: User | None, *, request=None) -> str:
    """Email a payment reminder and record it. Raises HTTPException when it can't be sent."""
    from app.api.routes.invoicing import email_invoice

    recipient, email_id = email_invoice(db, invoice, reminder=True)
    invoice.reminders_sent = (invoice.reminders_sent or 0) + 1
    invoice.last_reminder_at = datetime.now(timezone.utc)
    audit(db, user, "invoice.reminder_sent", "invoice", invoice.id, company_id=invoice.company_id,
          details={"recipient": recipient, "provider_email_id": email_id, "number": invoice.reminders_sent,
                   "automatic": user is None},
          summary=f"Sent payment reminder {invoice.reminders_sent} for {invoice.invoice_number} to {recipient}",
          request=request)
    return recipient


def send_due_reminders(db: Session, today: date | None = None) -> dict:
    from app.api.routes.invoicing import _balance, _credited

    today = today or date.today()
    rows = db.execute(
        select(Invoice.id, Invoice.workspace_id)
        .join(Company, Company.id == Invoice.company_id)
        .where(Company.reminders_enabled.is_(True), Invoice.status.in_(OPEN_STATUSES),
               Invoice.document_kind.in_(("invoice", "debit_note")), Invoice.due_date < today)
        .execution_options(ignore_workspace_scope=True)).all()
    result = {"checked": len(rows), "sent": 0, "skipped": 0, "failed": 0}
    for invoice_id, workspace_id in rows:
        set_workspace(db, workspace_id)
        invoice = db.get(Invoice, invoice_id)
        company = db.get(Company, invoice.company_id) if invoice else None
        if not invoice or not company:
            continue
        if not reminder_due(invoice, company, _balance(invoice, _credited(db, invoice)), today):
            continue
        try:
            send_reminder(db, invoice, None)
            db.commit()
            result["sent"] += 1
        except HTTPException as exc:
            db.rollback()
            if exc.status_code == 503:  # email isn't set up: nothing else will go out either
                result["error"] = _detail(exc)
                break
            result["skipped" if exc.status_code == 422 else "failed"] += 1
        except Exception:
            db.rollback()
            logger.exception("Reminder for invoice %s failed", invoice_id)
            result["failed"] += 1
    return result


def create_from_schedule(db: Session, rec: RecurringInvoice) -> Invoice | None:
    """Make the next invoice of a recurring schedule and move the schedule on. The caller commits."""
    from app.api.routes.invoicing import _copy, email_invoice, issue

    source = db.get(Invoice, rec.source_invoice_id)
    if not source or source.status == "void":
        rec.active = False
        rec.last_error = "The original invoice was removed or voided, so this schedule stopped."
        return None
    user = db.get(User, rec.created_by_id) if rec.created_by_id else None
    kind = source.document_kind if source.document_kind in ("invoice", "debit_note") else "invoice"
    invoice_type = source.invoice_type if kind == source.document_kind else "standard"
    copy = _copy(db, source, user, invoice_type=invoice_type, kind=kind)
    term = max((source.due_date - source.invoice_date).days, 0)
    step = rec.interval_months * (rec.created_count + 1)
    copy.invoice_date = rec.next_date
    copy.due_date = rec.next_date + timedelta(days=term)
    copy.supply_date = None
    if source.period_start and source.period_end:
        copy.period_start = add_months(source.period_start, step)
        copy.period_end = add_months(source.period_end, step)
    copy.recurring_id = rec.id
    rec.last_error = None
    audit(db, user, "invoice.recurring_created", "invoice", copy.id, company_id=copy.company_id,
          summary=f"Made the next recurring invoice from {source.invoice_number or 'a draft'}")
    if rec.auto_issue:
        try:
            issue(db, copy, user)
        except HTTPException as exc:
            rec.last_error = f"Made a draft but couldn't issue it: {_detail(exc)}"
        if copy.status != "draft" and rec.auto_send:
            try:
                recipient, _ = email_invoice(db, copy)
                if copy.status == "issued":
                    copy.status = "sent"
                copy.sent_at = datetime.now(timezone.utc)
                audit(db, user, "invoice.sent", "invoice", copy.id, company_id=copy.company_id,
                      summary=f"Sent {copy.invoice_number} to {recipient} (recurring)")
            except HTTPException as exc:
                rec.last_error = f"Issued {copy.invoice_number} but couldn't email it: {_detail(exc)}"
    rec.created_count += 1
    rec.last_invoice_id = copy.id
    rec.next_date = add_months(rec.next_date, rec.interval_months)
    if rec.end_date and rec.next_date > rec.end_date:
        rec.active = False
    return copy


def run_recurring(db: Session, today: date | None = None) -> dict:
    today = today or date.today()
    rows = db.execute(
        select(RecurringInvoice.id, RecurringInvoice.workspace_id)
        .where(RecurringInvoice.active.is_(True), RecurringInvoice.next_date <= today)
        .execution_options(ignore_workspace_scope=True)).all()
    result = {"due": len(rows), "created": 0, "failed": 0}
    for rec_id, workspace_id in rows:
        set_workspace(db, workspace_id)
        rec = db.get(RecurringInvoice, rec_id)
        if not rec:
            continue
        try:
            if create_from_schedule(db, rec):
                result["created"] += 1
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception("Recurring invoice %s failed", rec_id)
            rec = db.get(RecurringInvoice, rec_id)
            if rec:
                rec.last_error = f"Couldn't make the invoice: {exc.__class__.__name__}"
                db.commit()
            result["failed"] += 1
    return result
