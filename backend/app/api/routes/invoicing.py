"""Customer, catalog, invoice, and manual payment endpoints."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import Company, Invoice, InvoiceCustomer, InvoiceLineItem, InvoicePayment, ProductService, User
from app.schemas_invoicing import (
    CustomerCreate, CustomerUpdate, InvoiceCreate, InvoicePaymentCreate, InvoiceUpdate, ProductCreate, ProductUpdate,
)
from app.services.audit import audit
from app.services.invoice_email import send_invoice_email
from app.services.invoice_pdf import render_invoice_pdf
from app.services.money import round_currency

router = APIRouter(tags=["invoicing"])


def _company(db: Session, company_id: uuid.UUID) -> Company:
    row = db.get(Company, company_id)
    if not row:
        raise HTTPException(404, "Business not found.")
    return row


def _customer_dict(row: InvoiceCustomer) -> dict:
    return {"id": str(row.id), "company_id": str(row.company_id), "name": row.name, "legal_name": row.legal_name,
            "email": row.email, "phone": row.phone, "tax_number": row.tax_number, "address": row.address,
            "postal_code": row.postal_code, "city": row.city, "country": row.country, "notes": row.notes,
            "is_archived": row.is_archived, "created_at": row.created_at}


def _product_dict(row: ProductService) -> dict:
    return {"id": str(row.id), "company_id": str(row.company_id), "name": row.name,
            "description": row.description, "unit": row.unit, "unit_price": str(row.unit_price),
            "tax_rate": str(row.tax_rate), "currency": row.currency, "is_archived": row.is_archived}


def _seller_snapshot(company: Company) -> dict:
    return {"name": company.name, "legal_name": company.legal_name, "address": company.address,
            "postal_code": company.postal_code, "city": company.city,
            "postal_city": " ".join(x for x in (company.postal_code, company.city) if x),
            "country": company.country, "email": company.email, "phone": company.phone,
            "vat_number": company.vat_number, "kvk_number": company.kvk_number,
            "website": company.website, "iban": company.iban}


def _customer_snapshot(customer: InvoiceCustomer) -> dict:
    return {"name": customer.name, "legal_name": customer.legal_name, "address": customer.address,
            "postal_code": customer.postal_code, "city": customer.city, "country": customer.country,
            "email": customer.email, "phone": customer.phone, "tax_number": customer.tax_number}


def _m(value, currency: str) -> str:
    """Money as text with the currency's decimals (the database keeps four)."""
    return str(round_currency(Decimal(value or 0), currency))


def _num(value) -> str:
    """Quantity, price or rate without trailing zeros: 3.0000 -> 3, 95.5000 -> 95.50 stays 95.5."""
    text = f"{Decimal(value or 0):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _line_dict(line: InvoiceLineItem, currency: str) -> dict:
    return {"id": str(line.id), "product_id": str(line.product_id) if line.product_id else None,
            "position": line.position, "description": line.description, "quantity": _num(line.quantity),
            "unit": line.unit, "unit_price": _num(line.unit_price), "tax_rate": _num(line.tax_rate),
            "line_subtotal": _m(line.line_subtotal, currency), "line_tax": _m(line.line_tax, currency),
            "line_total": _m(line.line_total, currency)}


def _display_status(invoice: Invoice, today: date | None = None) -> str:
    if invoice.status == "void":
        return "void"
    if invoice.status == "draft":
        return "draft"
    if invoice.paid_total >= invoice.total and invoice.total > 0:
        return "paid"
    if invoice.paid_total > 0:
        return "partially_paid"
    if invoice.due_date < (today or date.today()):
        return "overdue"
    return invoice.status


def _invoice_dict(db: Session, invoice: Invoice) -> dict:
    customer = invoice.customer
    company = _company(db, invoice.company_id)
    seller = invoice.seller_snapshot or _seller_snapshot(company)
    customer_data = invoice.customer_snapshot or _customer_snapshot(customer)
    cur = invoice.currency
    return {
        "id": str(invoice.id), "company_id": str(invoice.company_id), "customer_id": str(invoice.customer_id),
        "invoice_number": invoice.invoice_number, "status": _display_status(invoice),
        "invoice_date": invoice.invoice_date, "due_date": invoice.due_date, "currency": invoice.currency,
        "subtotal": _m(invoice.subtotal, cur), "tax_total": _m(invoice.tax_total, cur),
        "total": _m(invoice.total, cur), "paid_total": _m(invoice.paid_total, cur),
        "balance_due": _m(max(invoice.total - invoice.paid_total, Decimal(0)), cur),
        "notes": invoice.notes, "terms": invoice.terms, "seller": seller, "customer": customer_data,
        "lines": [_line_dict(row, cur) for row in invoice.lines],
        "payments": [{"id": str(p.id), "amount": _m(p.amount, cur), "paid_at": p.paid_at, "method": p.method,
                      "reference": p.reference, "note": p.note} for p in invoice.payments],
        "issued_at": invoice.issued_at, "sent_at": invoice.sent_at,
        "created_at": invoice.created_at, "updated_at": invoice.updated_at,
    }


def _set_lines(db: Session, invoice: Invoice, lines) -> None:
    if invoice.lines:
        # Delete the old lines first: the new ones reuse their positions (unique per invoice).
        invoice.lines.clear()
        db.flush()
    subtotal = Decimal("0")
    tax_total = Decimal("0")
    for pos, item in enumerate(lines):
        if item.product_id:
            product = db.get(ProductService, item.product_id)
            if not product or product.company_id != invoice.company_id:
                raise HTTPException(404, "Product or service not found for this business.")
        quantity = Decimal(item.quantity)
        unit_price = Decimal(item.unit_price)
        tax_rate = Decimal(item.tax_rate)
        line_subtotal = round_currency(quantity * unit_price, invoice.currency)
        line_tax = round_currency(line_subtotal * tax_rate / Decimal("100"), invoice.currency)
        line_total = line_subtotal + line_tax
        invoice.lines.append(InvoiceLineItem(
            product_id=item.product_id, position=pos, description=item.description.strip(), quantity=quantity,
            unit=item.unit, unit_price=unit_price, tax_rate=tax_rate, line_subtotal=line_subtotal,
            line_tax=line_tax, line_total=line_total,
        ))
        subtotal += line_subtotal
        tax_total += line_tax
    invoice.subtotal = round_currency(subtotal, invoice.currency)
    invoice.tax_total = round_currency(tax_total, invoice.currency)
    invoice.total = invoice.subtotal + invoice.tax_total


def _invoice_query():
    return select(Invoice).options(selectinload(Invoice.lines), selectinload(Invoice.payments),
                                   selectinload(Invoice.customer))


@router.get("/api/invoice-customers")
def list_customers(company_id: uuid.UUID, include_archived: bool = False, db: Session = Depends(get_db),
                   _: User = Depends(get_current_user)):
    _company(db, company_id)
    stmt = select(InvoiceCustomer).where(InvoiceCustomer.company_id == company_id)
    if not include_archived:
        stmt = stmt.where(InvoiceCustomer.is_archived.is_(False))
    return [_customer_dict(x) for x in db.scalars(stmt.order_by(InvoiceCustomer.name)).all()]


@router.post("/api/invoice-customers", status_code=201)
def create_customer(body: CustomerCreate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    _company(db, body.company_id)
    row = InvoiceCustomer(**body.model_dump(), created_by_id=user.id)
    db.add(row)
    db.flush()
    audit(db, user, "invoice_customer.created", "invoice_customer", row.id, company_id=row.company_id,
          summary=f"Added invoice customer {row.name}", request=request)
    db.commit()
    return _customer_dict(row)


@router.patch("/api/invoice-customers/{customer_id}")
def update_customer(customer_id: uuid.UUID, body: CustomerUpdate, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    row = db.get(InvoiceCustomer, customer_id)
    if not row:
        raise HTTPException(404, "Customer not found.")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    audit(db, user, "invoice_customer.updated", "invoice_customer", row.id, company_id=row.company_id,
          summary=f"Updated invoice customer {row.name}", request=request)
    db.commit()
    return _customer_dict(row)


@router.get("/api/products")
def list_products(company_id: uuid.UUID, include_archived: bool = False, db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    _company(db, company_id)
    stmt = select(ProductService).where(ProductService.company_id == company_id)
    if not include_archived:
        stmt = stmt.where(ProductService.is_archived.is_(False))
    return [_product_dict(x) for x in db.scalars(stmt.order_by(ProductService.name)).all()]


@router.post("/api/products", status_code=201)
def create_product(body: ProductCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    _company(db, body.company_id)
    if db.scalar(select(ProductService).where(ProductService.company_id == body.company_id,
                                              func.lower(ProductService.name) == body.name.lower())):
        raise HTTPException(409, "A product or service with this name already exists.")
    row = ProductService(**body.model_dump(), created_by_id=user.id)
    db.add(row)
    db.flush()
    audit(db, user, "product.created", "product", row.id, company_id=row.company_id,
          summary=f"Added product or service {row.name}", request=request)
    db.commit()
    return _product_dict(row)


@router.patch("/api/products/{product_id}")
def update_product(product_id: uuid.UUID, body: ProductUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    row = db.get(ProductService, product_id)
    if not row:
        raise HTTPException(404, "Product or service not found.")
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and db.scalar(select(ProductService).where(
            ProductService.company_id == row.company_id, func.lower(ProductService.name) == changes["name"].lower(),
            ProductService.id != row.id)):
        raise HTTPException(409, "A product or service with this name already exists.")
    for field, value in changes.items():
        setattr(row, field, value)
    audit(db, user, "product.updated", "product", row.id, company_id=row.company_id,
          summary=f"Updated product or service {row.name}", request=request)
    db.commit()
    return _product_dict(row)


@router.get("/api/invoices")
def list_invoices(company_id: uuid.UUID | None = None, status: str | None = None, q: str | None = None,
                  limit: int = Query(100, ge=1, le=250), db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    stmt = _invoice_query().order_by(Invoice.created_at.desc()).limit(limit)
    if company_id:
        _company(db, company_id)
        stmt = stmt.where(Invoice.company_id == company_id)
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.join(InvoiceCustomer, InvoiceCustomer.id == Invoice.customer_id).where(
            or_(Invoice.invoice_number.ilike(term), InvoiceCustomer.name.ilike(term)))
    rows = db.scalars(stmt).unique().all()
    if status:
        rows = [row for row in rows if _display_status(row) == status]
    return [_invoice_dict(db, row) for row in rows]


@router.get("/api/invoices/summary")
def invoice_summary(company_id: uuid.UUID | None = None, db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    stmt = _invoice_query()
    if company_id:
        _company(db, company_id)
        stmt = stmt.where(Invoice.company_id == company_id)
    rows = db.scalars(stmt).unique().all()
    totals: dict[str, dict[str, Decimal]] = {key: {} for key in ("draft", "outstanding", "overdue", "paid")}
    for row in rows:
        status = _display_status(row)
        if status == "draft":
            currency_totals = totals["draft"]
            currency_totals[row.currency] = currency_totals.get(row.currency, Decimal("0")) + row.total
        elif status == "paid":
            currency_totals = totals["paid"]
            currency_totals[row.currency] = currency_totals.get(row.currency, Decimal("0")) + row.total
        elif status == "overdue":
            currency_totals = totals["overdue"]
            currency_totals[row.currency] = currency_totals.get(row.currency, Decimal("0")) + row.total - row.paid_total
        elif status != "void":
            currency_totals = totals["outstanding"]
            currency_totals[row.currency] = currency_totals.get(row.currency, Decimal("0")) + row.total - row.paid_total
    return {key: {currency: str(round_currency(value, currency)) for currency, value in group.items()}
            for key, group in totals.items()}


@router.post("/api/invoices", status_code=201)
def create_invoice(body: InvoiceCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    company = _company(db, body.company_id)
    customer = db.get(InvoiceCustomer, body.customer_id)
    if not customer or customer.company_id != company.id:
        raise HTTPException(404, "Customer not found for this business.")
    if body.due_date < body.invoice_date:
        raise HTTPException(422, "Due date cannot be before invoice date.")
    invoice = Invoice(company_id=company.id, customer_id=customer.id, invoice_date=body.invoice_date,
                      due_date=body.due_date, currency=body.currency, notes=body.notes, terms=body.terms,
                      status="draft", created_by_id=user.id)
    db.add(invoice)
    _set_lines(db, invoice, body.lines)
    db.flush()
    audit(db, user, "invoice.draft_created", "invoice", invoice.id, company_id=company.id,
          summary="Created invoice draft", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id)).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    return _invoice_dict(db, invoice)


@router.put("/api/invoices/{invoice_id}")
def update_invoice(invoice_id: uuid.UUID, body: InvoiceUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id)).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status != "draft":
        raise HTTPException(409, "Issued invoices are locked. Duplicate the invoice to make a revised copy.")
    customer = db.get(InvoiceCustomer, body.customer_id)
    if not customer or customer.company_id != invoice.company_id:
        raise HTTPException(404, "Customer not found for this business.")
    if body.due_date < body.invoice_date:
        raise HTTPException(422, "Due date cannot be before invoice date.")
    invoice.customer_id = customer.id
    invoice.invoice_date = body.invoice_date
    invoice.due_date = body.due_date
    invoice.currency = body.currency
    invoice.notes = body.notes
    invoice.terms = body.terms
    _set_lines(db, invoice, body.lines)
    audit(db, user, "invoice.draft_updated", "invoice", invoice.id, company_id=invoice.company_id,
          summary="Updated invoice draft", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.delete("/api/invoices/{invoice_id}")
def delete_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status != "draft":
        raise HTTPException(409, "Only draft invoices can be deleted. Void an issued invoice instead.")
    audit(db, user, "invoice.draft_deleted", "invoice", invoice.id, company_id=invoice.company_id,
          summary="Deleted invoice draft", request=request)
    db.delete(invoice)
    db.commit()
    return {"ok": True}


@router.post("/api/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_role("editor"))):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id).with_for_update()).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status != "draft":
        raise HTTPException(409, "Only a draft invoice can be issued.")
    company = db.scalar(select(Company).where(Company.id == invoice.company_id).with_for_update())
    customer = invoice.customer
    if not company or not company.name.strip() or not company.country:
        raise HTTPException(422, "Complete the business name and country in Companies before issuing invoices.")
    if not customer.name.strip():
        raise HTTPException(422, "The customer needs a name before this invoice can be issued.")
    year_start = date(invoice.invoice_date.year, 1, 1)
    year_end = date(invoice.invoice_date.year + 1, 1, 1)
    used = db.scalar(select(func.count(Invoice.id)).where(
        Invoice.company_id == company.id, Invoice.invoice_number.is_not(None),
        Invoice.invoice_date >= year_start, Invoice.invoice_date < year_end)) or 0
    invoice.invoice_number = f"INV-{invoice.invoice_date.year}-{used + 1:04d}"
    invoice.status = "issued"
    invoice.issued_at = datetime.now(timezone.utc)
    invoice.seller_snapshot = _seller_snapshot(company)
    invoice.customer_snapshot = _customer_snapshot(customer)
    audit(db, user, "invoice.issued", "invoice", invoice.id, company_id=company.id,
          summary=f"Issued invoice {invoice.invoice_number}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.post("/api/invoices/{invoice_id}/payments", status_code=201)
def record_payment(invoice_id: uuid.UUID, body: InvoicePaymentCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id).with_for_update()).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status in ("draft", "void"):
        raise HTTPException(409, "Record payments only on an issued invoice.")
    amount = round_currency(Decimal(body.amount), invoice.currency)
    outstanding = round_currency(invoice.total - invoice.paid_total, invoice.currency)
    if amount > outstanding:
        raise HTTPException(422, "Payment cannot exceed the remaining invoice balance.")
    paid_at = body.paid_at
    if paid_at.tzinfo is None:
        paid_at = paid_at.replace(tzinfo=timezone.utc)
    payment = InvoicePayment(invoice_id=invoice.id, amount=amount, paid_at=paid_at, method=body.method,
                             reference=body.reference, note=body.note, created_by_id=user.id)
    db.add(payment)
    invoice.paid_total = round_currency(invoice.paid_total + amount, invoice.currency)
    if invoice.paid_total >= invoice.total:
        invoice.status = "paid"
    else:
        invoice.status = "partially_paid"
    audit(db, user, "invoice.payment_recorded", "invoice", invoice.id, company_id=invoice.company_id,
          details={"amount": str(amount), "method": body.method, "reference": body.reference},
          summary=f"Recorded {amount} {invoice.currency} payment for invoice {invoice.invoice_number}",
          request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.post("/api/invoices/{invoice_id}/send")
def send_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id).with_for_update()).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status in ("draft", "void"):
        raise HTTPException(409, "Issue this invoice before sending it.")
    customer = invoice.customer
    recipient = (invoice.customer_snapshot or {}).get("email") or customer.email
    if not recipient:
        raise HTTPException(422, "Add an email address to the customer before sending this invoice.")
    pdf = render_invoice_pdf(_invoice_dict(db, invoice))
    try:
        email_id = send_invoice_email(recipient=recipient, invoice_number=invoice.invoice_number or "invoice",
                                      amount=invoice.total, currency=invoice.currency,
                                      due_date=invoice.due_date.isoformat(), pdf=pdf)
    except RuntimeError as exc:
        message = str(exc)
        code = 503 if "not configured" in message.lower() else 502
        raise HTTPException(code, message) from exc
    if invoice.status == "issued":
        invoice.status = "sent"
    invoice.sent_at = datetime.now(timezone.utc)
    audit(db, user, "invoice.sent", "invoice", invoice.id, company_id=invoice.company_id,
          details={"recipient": recipient, "provider": "resend", "provider_email_id": email_id},
          summary=f"Sent invoice {invoice.invoice_number} to {recipient}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.post("/api/invoices/{invoice_id}/void")
def void_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("admin"))):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.status in ("draft", "paid", "void") or invoice.paid_total > 0:
        raise HTTPException(409, "This invoice cannot be voided. Delete a draft or issue a correction for a paid invoice.")
    invoice.status = "void"
    audit(db, user, "invoice.voided", "invoice", invoice.id, company_id=invoice.company_id,
          summary=f"Voided invoice {invoice.invoice_number}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.get("/api/invoices/{invoice_id}/pdf")
def invoice_pdf(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    invoice = db.scalars(_invoice_query().where(Invoice.id == invoice_id)).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    payload = _invoice_dict(db, invoice)
    data = render_invoice_pdf(payload)
    filename = f"{invoice.invoice_number or 'draft-invoice'}.pdf"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"})
