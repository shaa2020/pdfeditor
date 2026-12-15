"""E-invoices (UBL) and the quarterly export for the accountant."""

from __future__ import annotations

import csv
import io
import re
import uuid
import zipfile
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.expenses import _dict as expense_dict
from app.api.routes.expenses import sales_for_period, vat_return
from app.api.routes.invoicing import _company, _credited, _display_status, _load, _invoice_file
from app.core.database import get_db
from app.core.security import get_current_user
from app.models import Expense, Invoice, User
from app.services.expenses import CATEGORIES, quarter_bounds
from app.services.storage import get_storage
from app.services.ubl import invoice_ubl

router = APIRouter(tags=["exports"])
MAX_INVOICES = 400


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "file"


def ubl_for(db: Session, invoice: Invoice) -> bytes:
    related = db.get(Invoice, invoice.related_invoice_id) if invoice.related_invoice_id else None
    return invoice_ubl(invoice, related_number=related.invoice_number if related else None,
                       credited=_credited(db, invoice))


@router.get("/api/invoices/{invoice_id}/ubl")
def invoice_ubl_file(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    invoice = _load(db, invoice_id)
    if invoice.status in ("draft", "void") or invoice.document_kind not in ("invoice", "credit_note", "debit_note"):
        raise HTTPException(409, "Only issued invoices and credit notes can be exported as an e-invoice.")
    name = f"{_safe(invoice.invoice_number or 'invoice')}.xml"
    return Response(ubl_for(db, invoice), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _csv(rows: list[list]) -> bytes:
    out = io.StringIO()
    csv.writer(out, delimiter=";").writerows(rows)
    return ("﻿" + out.getvalue()).encode("utf-8")


@router.get("/api/exports/accountant")
def accountant_export(company_id: uuid.UUID, year: int, quarter: int, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """A ZIP with every sales invoice (PDF and UBL), the receipts, CSV lists and the VAT overview."""
    if quarter not in (1, 2, 3, 4):
        raise HTTPException(422, "Pick a quarter from 1 to 4.")
    company = _company(db, company_id)
    start, end = quarter_bounds(year, quarter)
    invoices = sales_for_period(db, company_id, start, end)
    if len(invoices) > MAX_INVOICES:
        raise HTTPException(413, f"More than {MAX_INVOICES} invoices in this quarter: export them per month instead.")
    expenses = list(db.scalars(select(Expense).where(
        Expense.company_id == company_id, Expense.expense_date >= start, Expense.expense_date < end)
        .order_by(Expense.expense_date)).all())
    storage = get_storage()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        rows = [["Number", "Kind", "Date", "Due date", "Customer", "Customer VAT number", "Currency",
                 "Excl. VAT", "VAT", "Total", "Paid", "Status", "VAT treatment"]]
        for inv in invoices:
            snap = inv.customer_snapshot or {}
            credited = _credited(db, inv)
            rows.append([inv.invoice_number, inv.document_kind, inv.invoice_date.isoformat(),
                         inv.due_date.isoformat(), snap.get("legal_name") or snap.get("name"),
                         snap.get("tax_number") or "", inv.currency, f"{inv.subtotal:.2f}", f"{inv.tax_total:.2f}",
                         f"{inv.total:.2f}", f"{inv.paid_total:.2f}", _display_status(inv, credited=credited),
                         inv.vat_treatment])
            stem = _safe(inv.invoice_number or str(inv.id))
            z.writestr(f"sales/pdf/{stem}.pdf", _invoice_file(db, inv))
            z.writestr(f"sales/ubl/{stem}.xml", ubl_for(db, inv))
        z.writestr("sales/invoices.csv", _csv(rows))

        rows = [["Date", "Supplier", "Category", "Currency", "Total", "VAT", "VAT rate", "Status", "Note", "Receipt"]]
        for e in expenses:
            d = expense_dict(e)
            receipt = ""
            if e.file_key:
                ext = e.file_key.rsplit(".", 1)[-1]
                receipt = f"purchases/receipts/{e.expense_date.isoformat()}-{_safe(e.supplier or 'receipt')}-{str(e.id)[:8]}.{ext}"
                try:
                    z.writestr(receipt, storage.read(e.file_key))
                except Exception:
                    receipt = "(file missing)"
            rows.append([d["expense_date"], d["supplier"], CATEGORIES.get(e.category, e.category), d["currency"],
                         d["total"], d["vat_amount"], d["vat_rate"] or "", d["status"], d["description"] or "",
                         receipt])
        z.writestr("purchases/expenses.csv", _csv(rows))

        vat = vat_return(company_id, year, quarter, None, db, user)
        rows = [["Box", "Description", "Amount (excl. VAT)", "VAT"]]
        rows += [[b["box"], b["label"], b["base"], b["vat"]] for b in vat["boxes"]]
        rows += [["5a", "VAT you charged", "", vat["output_vat"]], ["5b", "Input VAT", "", vat["input_vat"]],
                 ["5c", "To pay" if vat["to_pay"] else "To get back", "", vat["balance"]]]
        z.writestr("vat-return.csv", _csv(rows))
        z.writestr("README.txt", (
            f"{company.name}: Q{quarter} {year} ({start:%d-%m-%Y} to {date.fromordinal(end.toordinal() - 1):%d-%m-%Y})\n\n"
            f"sales/invoices.csv      {len(invoices)} issued invoices and credit notes\n"
            "sales/pdf/              the invoices as sent\n"
            "sales/ubl/              the same invoices as UBL e-invoices (Peppol BIS 3.0) to import\n"
            f"purchases/expenses.csv  {len(expenses)} expenses (only 'confirmed' ones count for VAT)\n"
            "purchases/receipts/     the receipts\n"
            "vat-return.csv          the VAT return overview\n").encode("utf-8"))
    name = f"{_safe(company.name)}-{year}-Q{quarter}.zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
