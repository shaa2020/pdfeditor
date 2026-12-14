"""Receipts and purchase invoices (expenses), and the quarterly VAT return overview."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.invoicing import _company
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import Expense, Invoice, User
from app.services import pdf_engine
from app.services.audit import audit
from app.services.expenses import CATEGORIES, IMAGE_TYPES, file_text, quarter_bounds, read_receipt, vat_overview
from app.services.storage import get_storage

router = APIRouter(tags=["expenses"])


class ExpenseIn(BaseModel):
    company_id: uuid.UUID
    supplier: str = Field("", max_length=255)
    expense_date: date
    description: str | None = Field(None, max_length=2000)
    category: str = "other"
    currency: str = Field("EUR", min_length=3, max_length=3)
    total: Decimal = Field(ge=0, le=Decimal("100000000"))
    vat_amount: Decimal = Field(Decimal(0), ge=0, le=Decimal("100000000"))
    vat_rate: Decimal | None = Field(None, ge=0, le=100)
    status: Literal["draft", "confirmed"] = "confirmed"

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError("Unknown category.")
        return v


class ExpenseUpdate(BaseModel):
    supplier: str | None = Field(None, max_length=255)
    expense_date: date | None = None
    description: str | None = Field(None, max_length=2000)
    category: str | None = None
    currency: str | None = Field(None, min_length=3, max_length=3)
    total: Decimal | None = Field(None, ge=0, le=Decimal("100000000"))
    vat_amount: Decimal | None = Field(None, ge=0, le=Decimal("100000000"))
    vat_rate: Decimal | None = Field(None, ge=0, le=100)
    status: Literal["draft", "confirmed"] | None = None

    @field_validator("category")
    @classmethod
    def _category(cls, v: str | None) -> str | None:
        if v is not None and v not in CATEGORIES:
            raise ValueError("Unknown category.")
        return v


def _dict(e: Expense) -> dict:
    return {
        "id": str(e.id), "company_id": str(e.company_id), "supplier": e.supplier,
        "expense_date": e.expense_date.isoformat(), "description": e.description, "category": e.category,
        "currency": e.currency, "total": f"{Decimal(e.total):.2f}", "vat_amount": f"{Decimal(e.vat_amount):.2f}",
        "vat_rate": str(Decimal(e.vat_rate).normalize()) if e.vat_rate is not None else None, "status": e.status,
        "has_file": bool(e.file_key), "file_name": e.file_name, "file_type": e.file_type,
        "created_at": e.created_at.isoformat(),
    }


def _get(db: Session, expense_id: uuid.UUID) -> Expense:
    e = db.get(Expense, expense_id)
    if not e:
        raise HTTPException(404, "Expense not found.")
    return e


def _check(e: Expense) -> None:
    if Decimal(e.vat_amount) > Decimal(e.total):
        raise HTTPException(422, "The VAT can't be more than the total.")


@router.get("/api/expense-categories")
def expense_categories(_: User = Depends(get_current_user)):
    return [{"key": k, "label": v} for k, v in CATEGORIES.items()]


@router.get("/api/expenses")
def list_expenses(company_id: uuid.UUID | None = None, year: int | None = None, quarter: int | None = None,
                  status: str | None = None, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    stmt = select(Expense).order_by(Expense.expense_date.desc(), Expense.created_at.desc())
    if company_id:
        stmt = stmt.where(Expense.company_id == company_id)
    if year and quarter in (1, 2, 3, 4):
        start, end = quarter_bounds(year, quarter)
        stmt = stmt.where(Expense.expense_date >= start, Expense.expense_date < end)
    elif year:
        stmt = stmt.where(Expense.expense_date >= date(year, 1, 1), Expense.expense_date < date(year + 1, 1, 1))
    if status in ("draft", "confirmed"):
        stmt = stmt.where(Expense.status == status)
    return [_dict(e) for e in db.scalars(stmt.limit(1000)).all()]


@router.post("/api/expenses", status_code=201)
def create_expense(body: ExpenseIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    _company(db, body.company_id)
    e = Expense(**body.model_dump(), created_by_id=user.id)
    e.currency = e.currency.upper()
    _check(e)
    db.add(e)
    db.flush()
    audit(db, user, "expense.created", "expense", e.id, company_id=e.company_id,
          summary=f"Added expense {e.supplier or ''} {e.total}".strip(), request=request)
    db.commit()
    return _dict(e)


@router.post("/api/expenses/upload", status_code=201)
async def upload_expense(request: Request, company_id: uuid.UUID = Form(...), file: UploadFile = File(...),
                         db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    """A photo or PDF of a receipt. The values read from it are a draft to check and confirm."""
    _company(db, company_id)
    settings = get_settings()
    data = await file.read(min(settings.max_upload_bytes, 20 * 1024 * 1024) + 1)
    if len(data) > min(settings.max_upload_bytes, 20 * 1024 * 1024):
        raise HTTPException(413, "That file is too big. Take a smaller photo or a PDF under 20 MB.")
    if not data:
        raise HTTPException(422, "The file is empty.")
    if data[:5] == b"%PDF-":
        content_type = "application/pdf"
        try:
            with pdf_engine.open_pdf(data) as doc:
                if pdf_engine.detect_javascript(doc):
                    raise HTTPException(422, "This PDF contains scripts and was refused for safety.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "This PDF couldn't be opened.") from exc
    elif data[:3] == b"\xff\xd8\xff":
        content_type = "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        content_type = "image/png"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        content_type = "image/webp"
    else:
        raise HTTPException(415, "Upload a photo (JPEG, PNG or WebP) or a PDF.")
    text = file_text(data, content_type)
    guess = read_receipt(text)
    e = Expense(company_id=company_id, supplier=guess["supplier"] or "",
                expense_date=date.fromisoformat(guess["expense_date"]) if guess["expense_date"] else date.today(),
                total=Decimal(guess["total"] or 0), vat_amount=Decimal(guess["vat_amount"] or 0),
                vat_rate=Decimal(guess["vat_rate"]) if guess["vat_rate"] else None, status="draft",
                file_name=(file.filename or "receipt")[:255], file_type=content_type, read_text=text[:20000] or None,
                created_by_id=user.id)
    db.add(e)
    db.flush()
    ext = "pdf" if content_type == "application/pdf" else IMAGE_TYPES[content_type]
    e.file_key = f"expenses/{e.company_id}/{e.id}.{ext}"
    get_storage().save(e.file_key, data)
    audit(db, user, "expense.uploaded", "expense", e.id, company_id=e.company_id,
          summary=f"Uploaded receipt {e.file_name}", request=request)
    db.commit()
    return {**_dict(e), "read": {k: v for k, v in guess.items() if v}, "text_found": bool(text.strip())}


@router.patch("/api/expenses/{expense_id}")
def update_expense(expense_id: uuid.UUID, body: ExpenseUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    e = _get(db, expense_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None and field in ("supplier", "expense_date", "category", "currency", "total", "vat_amount",
                                       "status"):
            continue
        setattr(e, field, value.upper() if field == "currency" else value)
    _check(e)
    audit(db, user, "expense.updated", "expense", e.id, company_id=e.company_id,
          summary=f"{'Confirmed' if body.status == 'confirmed' else 'Changed'} expense {e.supplier}".strip(),
          request=request)
    db.commit()
    return _dict(e)


@router.delete("/api/expenses/{expense_id}")
def delete_expense(expense_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    e = _get(db, expense_id)
    if e.file_key:
        try:
            get_storage().delete(e.file_key)
        except Exception:
            pass
    audit(db, user, "expense.deleted", "expense", e.id, company_id=e.company_id,
          summary=f"Deleted expense {e.supplier}".strip(), request=request)
    db.delete(e)
    db.commit()
    return {"ok": True}


@router.get("/api/expenses/{expense_id}/file")
def expense_file(expense_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    e = _get(db, expense_id)
    if not e.file_key:
        raise HTTPException(404, "This expense has no file.")
    safe = "".join(c for c in (e.file_name or "receipt") if c.isalnum() or c in "._- ") or "receipt"
    return Response(get_storage().read(e.file_key), media_type=e.file_type or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{safe}"',
                             "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})


# ---------------------------------------------------------------- VAT return overview

def sales_for_period(db: Session, company_id: uuid.UUID, start: date, end: date) -> list[Invoice]:
    return list(db.scalars(select(Invoice).where(
        Invoice.company_id == company_id, Invoice.status.not_in(("draft", "void")),
        Invoice.document_kind.in_(("invoice", "credit_note", "debit_note")),
        Invoice.invoice_date >= start, Invoice.invoice_date < end).order_by(Invoice.invoice_date)).all())


@router.get("/api/vat-return")
def vat_return(company_id: uuid.UUID, year: int, quarter: int, format: str | None = None,
               db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    if quarter not in (1, 2, 3, 4) or not 2000 <= year <= 2100:
        raise HTTPException(422, "Pick a quarter from 1 to 4.")
    company = _company(db, company_id)
    start, end = quarter_bounds(year, quarter)
    invoices = sales_for_period(db, company_id, start, end)
    all_expenses = list(db.scalars(select(Expense).where(
        Expense.company_id == company_id, Expense.expense_date >= start, Expense.expense_date < end)).all())
    confirmed = [e for e in all_expenses if e.status == "confirmed"]
    result = vat_overview(invoices, confirmed)
    result.update(company=company.name, year=year, quarter=quarter, start=start.isoformat(),
                  end=date.fromordinal(end.toordinal() - 1).isoformat(), invoice_count=len(invoices),
                  draft_expenses=len(all_expenses) - len(confirmed), kor=bool(company.kor_enabled))
    if format == "csv":
        out = io.StringIO()
        w = csv.writer(out, delimiter=";")
        w.writerow(["Box", "Description", "Amount (excl. VAT)", "VAT", "Return: amount", "Return: VAT"])
        for b in result["boxes"]:
            w.writerow([b["box"], b["label"], b["base"], b["vat"], b["base_return"], b["vat_return"]])
        w.writerow(["5a", "VAT you charged", "", result["output_vat"]])
        w.writerow(["5b", "Input VAT", "", result["input_vat"]])
        w.writerow(["5c", "To pay" if result["to_pay"] else "To get back", "", result["balance"]])
        name = f"vat-return-{year}-Q{quarter}.csv"
        return Response("﻿" + out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return result
