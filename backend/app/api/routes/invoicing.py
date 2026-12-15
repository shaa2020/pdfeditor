"""Customer, catalog, invoice, and manual payment endpoints."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import Company, Invoice, InvoiceCustomer, InvoiceLineItem, InvoicePayment, ProductService, User
from app.schemas_invoicing import (
    CustomerCreate, CustomerUpdate, DuplicateIn, InvoiceCreate, InvoiceLineInput, InvoicePaymentCreate, InvoiceUpdate,
    ProductCreate, ProductUpdate,
)
from app.services.audit import audit
from app.services.storage import get_storage
from app.services.invoice_email import invoice_message, send_email
from app.services.invoice_pdf import render_invoice_pdf
from app.services.invoice_themes import THEMES
from app.services.money import round_currency
from app.services.payment_qr import epc_payload
from app.services.nl_invoicing import compliance
from app.services.nl_invoicing import types as nl_types
from app.services.nl_invoicing.vat import LineIn, calculate

logger = logging.getLogger(__name__)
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
            "is_business": row.is_business,
            "is_archived": row.is_archived, "created_at": row.created_at}


def _product_dict(row: ProductService) -> dict:
    return {"id": str(row.id), "company_id": str(row.company_id), "name": row.name,
            "description": row.description, "unit": row.unit, "unit_price": str(row.unit_price),
            "tax_rate": str(row.tax_rate), "currency": row.currency, "is_archived": row.is_archived}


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


@router.get("/api/invoice-customers/{customer_id}")
def get_customer(customer_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    row = db.get(InvoiceCustomer, customer_id)
    if not row:
        raise HTTPException(404, "Customer not found.")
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


# ---------------------------------------------------------------- Dutch invoicing helpers


def _seller_snapshot(company: Company) -> dict:
    return {"name": company.name, "legal_name": company.legal_name, "address": company.address,
            "postal_code": company.postal_code, "city": company.city,
            "postal_city": " ".join(x for x in (company.postal_code, company.city) if x),
            "country": company.country, "email": company.email, "phone": company.phone,
            "vat_number": company.vat_number, "kvk_number": company.kvk_number, "rsin": company.rsin,
            "legal_form": company.legal_form, "website": company.website, "iban": company.iban,
            "bic": company.bic, "account_holder": company.account_holder, "payment_qr": company.payment_qr}


def payee_name(seller: dict) -> str:
    """Who the money goes to: the bank account holder, else the business's legal name."""
    return (seller.get("account_holder") or seller.get("legal_name") or seller.get("name") or "").strip()


def _customer_snapshot(customer: InvoiceCustomer) -> dict:
    return {"name": customer.name, "legal_name": customer.legal_name, "address": customer.address,
            "postal_code": customer.postal_code, "city": customer.city, "country": customer.country,
            "email": customer.email, "phone": customer.phone, "tax_number": customer.tax_number,
            "is_business": customer.is_business}


def _m(value, currency: str) -> str:
    """Money as text with the currency's decimals (the database keeps four)."""
    return str(round_currency(Decimal(value or 0), currency))


def _num(value) -> str:
    """Quantity, price or rate without trailing zeros: 3.0000 -> 3, 95.5000 -> 95.5."""
    text = f"{Decimal(value or 0):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _line_dict(line: InvoiceLineItem, currency: str) -> dict:
    return {"id": str(line.id), "product_id": str(line.product_id) if line.product_id else None,
            "position": line.position, "description": line.description, "quantity": _num(line.quantity),
            "unit": line.unit, "unit_price": _num(line.unit_price), "tax_rate": _num(line.tax_rate),
            "vat_code": line.vat_code, "discount_percent": _num(line.discount_percent),
            "line_discount": _m(line.line_discount, currency), "supply_date": line.supply_date,
            "line_subtotal": _m(line.line_subtotal, currency), "line_tax": _m(line.line_tax, currency),
            "line_total": _m(line.line_total, currency)}


def _credited(db: Session, invoice: Invoice) -> Decimal:
    """What issued credit notes have taken off this invoice (a positive amount)."""
    if invoice.document_kind not in ("invoice", "debit_note"):
        return Decimal(0)
    total = db.scalar(select(func.coalesce(func.sum(Invoice.total), 0)).where(
        Invoice.related_invoice_id == invoice.id, Invoice.document_kind == "credit_note",
        Invoice.status.not_in(("draft", "void"))))
    return -Decimal(total or 0)


def _balance(invoice: Invoice, credited: Decimal) -> Decimal:
    return max(Decimal(invoice.total) - Decimal(invoice.paid_total) - credited, Decimal(0))


def _display_status(invoice: Invoice, today: date | None = None, credited: Decimal = Decimal(0)) -> str:
    if invoice.status == "void":
        return "void"
    if invoice.status == "draft":
        return "draft"
    if invoice.document_kind in ("proforma", "quote"):
        if invoice.status in ("converted", "declined"):
            return invoice.status
        if invoice.status == "accepted":
            return "accepted"
        if invoice.document_kind == "quote" and invoice.due_date < (today or date.today()):
            return "expired"
        return "sent" if invoice.status == "sent" else "issued"
    if invoice.document_kind == "credit_note":
        return "issued"
    if credited > 0 and credited >= invoice.total:
        return "credited"
    if invoice.paid_total + credited >= invoice.total and invoice.total > 0:
        return "paid"
    if invoice.paid_total > 0:
        return "partially_paid"
    if invoice.due_date < (today or date.today()):
        return "overdue"
    return invoice.status


def _wording(invoice: Invoice) -> dict:
    """Legal wording printed for the treatment, in both languages."""
    info = nl_types.TREATMENTS.get(invoice.vat_treatment) or nl_types.TREATMENTS["standard"]
    lines_nl, lines_en = [], []
    if info["wording"]:
        lines_nl.append(info["wording"][0])
        lines_en.append(info["wording"][1])
    bases = (nl_types.EXEMPTION_BASES if invoice.vat_treatment == "exempt"
             else nl_types.ZERO_RATE_BASES if invoice.vat_treatment == "zero_rated" else {})
    if invoice.vat_basis in bases and invoice.vat_basis != "other":
        lines_nl.append(bases[invoice.vat_basis][0])
        lines_en.append(bases[invoice.vat_basis][1])
    if invoice.vat_note and invoice.vat_treatment != "standard":
        lines_nl.append(invoice.vat_note.strip())
        lines_en.append(invoice.vat_note.strip())
    if invoice.document_kind == "quote":
        lines_nl.append(f"Deze offerte is geldig tot en met {invoice.due_date.strftime('%d-%m-%Y')}. "
                        "Dit is geen factuur.")
        lines_en.append(f"This quote is valid until {invoice.due_date.strftime('%d-%m-%Y')}. It is not an invoice.")
    if invoice.document_kind == "proforma":
        lines_nl.append("Dit is geen factuur. Hierop kan geen btw worden afgetrokken.")
        lines_en.append("This is not an invoice. No VAT can be deducted on the basis of this document.")
    return {"nl": lines_nl, "en": lines_en}


def _render_pdf(db: Session, invoice: Invoice, template: str | None = None) -> bytes:
    """The invoice PDF in the business's chosen design (or template, to preview another), with its logo."""
    data = _invoice_dict(db, invoice)
    company = _company(db, invoice.company_id)
    data["template"] = template if template in THEMES else company.invoice_template
    if company.logo_key:
        try:
            data["logo"] = get_storage().read(company.logo_key)
        except Exception:  # noqa: BLE001 - a missing logo file must not stop the invoice
            logger.warning("Logo of company %s could not be read", company.id)
    return render_invoice_pdf(data)


def _invoice_file(db: Session, invoice: Invoice, template: str | None = None) -> bytes:
    """The invoice's PDF: for a sealed invoice always the stored, signed original; otherwise freshly made."""
    if invoice.sealed_at:
        from app.api.routes.sealing import sealed_file
        return sealed_file(invoice)
    return _render_pdf(db, invoice, template)


def _payment_qr(invoice: Invoice, company: Company, seller: dict, credited: Decimal) -> dict:
    """Whether the PDF carries a SEPA payment QR code, and its contents.

    Only for euro invoices and debit notes still to be paid by bank transfer, when the business has an IBAN
    and hasn't switched the code off. A draft gets a placeholder: the code needs the invoice number.
    """
    none = {"payload": None, "pending": False}
    enabled = seller.get("payment_qr", company.payment_qr)
    iban = seller.get("iban")
    if (not enabled or not iban or invoice.currency != "EUR" or invoice.document_kind not in ("invoice", "debit_note")
            or nl_types.get_type(invoice.invoice_type).paid_on_issue or invoice.payment_method in ("cash", "card")):
        return none
    if invoice.status == "draft":
        return {"payload": None, "pending": Decimal(invoice.total) > 0}
    if invoice.status in ("void", "paid", "credited", "converted"):
        return none
    amount = _balance(invoice, credited)
    if getattr(company, "payment_qr_kind", "link") == "link":
        # Most Dutch banking apps can't read the bank-app code; a link opens with any phone camera.
        from app.services.payments import pay_page_url
        url = pay_page_url(invoice)
        if url:
            return {"payload": url, "pending": False, "kind": "link"}
    # An older snapshot has no BIC: use the business's, as long as the IBAN is still the same.
    bic = seller.get("bic") if "bic" in seller else (company.bic if company.iban == iban else None)
    payload = epc_payload(name=payee_name(seller), iban=iban, bic=bic,
                          amount=amount, reference=invoice.invoice_number or "")
    return {"payload": payload, "pending": False, "kind": "bank"} if payload else {"payload": None, "pending": False}


def _bank_state(invoice: Invoice, company: Company, seller: dict) -> dict:
    """Which bank details the PDF shows, and whether the business's current ones differ (issued invoices keep theirs)."""
    on_invoice = {"iban": seller.get("iban"), "bic": seller.get("bic"),
                  "account_holder": seller.get("account_holder"), "payment_qr": seller.get("payment_qr", True)}
    current = {"iban": company.iban, "bic": company.bic, "account_holder": company.account_holder,
               "payment_qr": company.payment_qr}
    return {**on_invoice, "payee": payee_name(seller), "company_iban": company.iban,
            "company_account_holder": company.account_holder,
            "default_holder": company.legal_name or company.name,
            "outdated": bool(invoice.seller_snapshot) and on_invoice != current}


def _invoice_dict(db: Session, invoice: Invoice, related: Invoice | None = None) -> dict:
    customer = invoice.customer
    company = _company(db, invoice.company_id)
    seller = invoice.seller_snapshot or _seller_snapshot(company)
    customer_data = invoice.customer_snapshot or _customer_snapshot(customer)
    cur = invoice.currency
    itype = nl_types.get_type(invoice.invoice_type)
    credited = _credited(db, invoice)
    if related is None and invoice.related_invoice_id:
        related = db.get(Invoice, invoice.related_invoice_id)
    breakdown = invoice.vat_breakdown or []
    eur_rate = Decimal(invoice.eur_rate) if invoice.eur_rate else None
    return {
        "id": str(invoice.id), "company_id": str(invoice.company_id), "customer_id": str(invoice.customer_id),
        "invoice_number": invoice.invoice_number, "status": _display_status(invoice, credited=credited),
        "document_kind": invoice.document_kind, "invoice_type": invoice.invoice_type,
        "type": {"key": itype.key, "nl": itype.nl, "en": itype.en, "columns": itype.columns},
        "title": {"nl": nl_types.KINDS[invoice.document_kind][2] if itype.key == "sales" else itype.nl,
                  "en": nl_types.KINDS[invoice.document_kind][3] if itype.key == "sales" else itype.en},
        "vat_treatment": invoice.vat_treatment, "vat_basis": invoice.vat_basis, "vat_note": invoice.vat_note,
        "language": invoice.language, "supply_date": invoice.supply_date, "period_start": invoice.period_start,
        "period_end": invoice.period_end, "reference": invoice.reference, "payment_method": invoice.payment_method,
        "eur_rate": _num(eur_rate) if eur_rate else None,
        "related_invoice": ({"id": str(related.id), "invoice_number": related.invoice_number,
                             "invoice_date": related.invoice_date} if related else None),
        "invoice_date": invoice.invoice_date, "due_date": invoice.due_date, "currency": cur,
        "subtotal": _m(invoice.subtotal, cur), "tax_total": _m(invoice.tax_total, cur),
        "discount_total": _m(invoice.discount_total, cur),
        "total": _m(invoice.total, cur), "paid_total": _m(invoice.paid_total, cur),
        "credited_total": _m(credited, cur),
        "balance_due": _m(_balance(invoice, credited) if invoice.document_kind in ("invoice", "debit_note")
                          else Decimal(0), cur),
        "tax_total_eur": (_m(Decimal(invoice.tax_total) * eur_rate, "EUR") if eur_rate and cur != "EUR" else None),
        "vat_breakdown": [{"code": b["code"], "rate": b["rate"], "base": _m(b["base"], cur),
                           "vat": _m(b["vat"], cur)} for b in breakdown],
        "wording": _wording(invoice),
        "payment_qr": _payment_qr(invoice, company, seller, credited),
        "notes": invoice.notes, "terms": invoice.terms, "seller": seller, "customer": customer_data,
        "lines": [_line_dict(row, cur) for row in invoice.lines],
        "payments": [{"id": str(p.id), "amount": _m(p.amount, cur), "paid_at": p.paid_at, "method": p.method,
                      "reference": p.reference, "note": p.note} for p in invoice.payments],
        "issued_at": invoice.issued_at, "sent_at": invoice.sent_at,
        "bank": _bank_state(invoice, company, seller),
        "pay_url": pay_url(invoice), "reminders_sent": invoice.reminders_sent,
        "last_reminder_at": invoice.last_reminder_at,
        "recurring_id": str(invoice.recurring_id) if invoice.recurring_id else None,
        "seal": {"sealed_at": invoice.sealed_at, "sha256": invoice.seal_sha256,
                 "certificate_sha256": invoice.seal_cert_fingerprint,
                 "sealed_by_id": str(invoice.sealed_by_id) if invoice.sealed_by_id else None} if invoice.sealed_at else None,
        "created_at": invoice.created_at, "updated_at": invoice.updated_at,
    }


def _vat_code_for(item) -> str:
    if item.vat_code:
        return item.vat_code
    rate = Decimal(item.tax_rate)
    for code in ("21", "9", "0"):
        if rate == Decimal(code):
            return code
    return "custom"


def _set_lines(db: Session, invoice: Invoice, lines) -> None:
    if invoice.lines:
        # Delete the old lines first: the new ones reuse their positions (unique per invoice).
        invoice.lines.clear()
        db.flush()
    inputs = []
    for item in lines:
        if item.product_id:
            product = db.get(ProductService, item.product_id)
            if not product or product.company_id != invoice.company_id:
                raise HTTPException(404, "Product or service not found for this business.")
        inputs.append(LineIn(quantity=Decimal(item.quantity), unit_price=Decimal(item.unit_price),
                             vat_code=_vat_code_for(item), discount_percent=Decimal(item.discount_percent or 0),
                             custom_rate=Decimal(item.tax_rate)))
    totals = calculate(inputs, invoice.vat_treatment, invoice.currency)
    for pos, (item, out) in enumerate(zip(lines, totals.lines)):
        invoice.lines.append(InvoiceLineItem(
            product_id=item.product_id, position=pos, description=item.description.strip(),
            quantity=Decimal(item.quantity), unit=item.unit, unit_price=Decimal(item.unit_price), tax_rate=out.rate,
            vat_code=out.vat_code, discount_percent=Decimal(item.discount_percent or 0), line_discount=out.discount,
            supply_date=item.supply_date, line_subtotal=out.net, line_tax=out.vat, line_total=out.total,
        ))
    invoice.subtotal = totals.subtotal
    invoice.tax_total = totals.vat
    invoice.discount_total = totals.discount
    invoice.total = totals.total
    invoice.vat_breakdown = [{"code": b["code"], "rate": str(b["rate"]), "base": str(b["base"]),
                              "vat": str(b["vat"])} for b in totals.breakdown]


def _apply_fields(invoice: Invoice, body, company: Company) -> None:
    """Copies the Dutch invoicing fields from a create/update body, checking the type and treatment."""
    itype = nl_types.get_type(body.invoice_type)
    if itype.key != body.invoice_type:
        raise HTTPException(422, f"Unknown invoice type '{body.invoice_type}'.")
    if not itype.available:
        raise HTTPException(422, f"{itype.nl} is not available yet: {itype.planned_reason}")
    if itype.kind == "credit_note" and invoice.document_kind != "credit_note":
        raise HTTPException(422, "Create a credit note from the invoice it corrects (Create credit note).")
    if invoice.document_kind == "credit_note" and itype.kind != "credit_note":
        raise HTTPException(422, "A credit note can't be changed into another type.")
    treatment = body.vat_treatment or (invoice.vat_treatment if invoice.invoice_type == itype.key
                                       else itype.default_treatment)
    if treatment not in nl_types.TREATMENTS:
        raise HTTPException(422, f"Unknown VAT treatment '{treatment}'.")
    if treatment not in itype.treatments:
        raise HTTPException(422, f"A {itype.nl} can't use '{nl_types.TREATMENTS[treatment]['en']}'.")
    if body.period_start and body.period_end and body.period_end < body.period_start:
        raise HTTPException(422, "The period ends before it starts.")
    invoice.invoice_type = itype.key
    invoice.document_kind = itype.kind
    invoice.vat_treatment = treatment
    invoice.vat_basis = body.vat_basis
    invoice.vat_note = body.vat_note
    invoice.language = body.language or invoice.language or company.invoice_language or "nl"
    invoice.supply_date = body.supply_date
    invoice.period_start = body.period_start
    invoice.period_end = body.period_end
    invoice.reference = body.reference
    invoice.payment_method = itype.paid_on_issue or body.payment_method
    invoice.eur_rate = body.eur_rate if body.currency.upper() != "EUR" else None


def _deduction_lines(db: Session, invoice: Invoice, ids) -> list[InvoiceLineInput]:
    """Negative lines that take earlier advance or instalment invoices off a final invoice, per VAT rate."""
    out = []
    for inv_id in ids:
        prior = db.get(Invoice, inv_id)
        if (not prior or prior.company_id != invoice.company_id or prior.customer_id != invoice.customer_id
                or prior.document_kind != "invoice" or prior.status in ("draft", "void")):
            raise HTTPException(404, "An invoice to deduct was not found among this customer's issued invoices.")
        if prior.invoice_type not in ("advance", "instalment", "partial"):
            raise HTTPException(422, f"{prior.invoice_number} is not an advance, instalment or partial invoice.")
        for b in prior.vat_breakdown or []:
            code = b["code"] if b["code"] in nl_types.VAT_RATES else None
            out.append(InvoiceLineInput(
                description=f"Af: {nl_types.get_type(prior.invoice_type).nl.lower()} {prior.invoice_number} "
                            f"van {prior.invoice_date:%d-%m-%Y}",
                quantity=Decimal(1), unit="", unit_price=-Decimal(b["base"]), tax_rate=Decimal(b["rate"]),
                vat_code=code))
    return out


def _invoice_query():
    return select(Invoice).options(selectinload(Invoice.lines), selectinload(Invoice.payments),
                                   selectinload(Invoice.customer))


def _load(db: Session, invoice_id: uuid.UUID, lock: bool = False) -> Invoice:
    stmt = _invoice_query().where(Invoice.id == invoice_id)
    if lock:
        stmt = stmt.with_for_update()
    invoice = db.scalars(stmt).unique().first()
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    return invoice


def _findings(db: Session, invoice: Invoice):
    company = _company(db, invoice.company_id)
    related = db.get(Invoice, invoice.related_invoice_id) if invoice.related_invoice_id else None
    credited_before = _credited(db, related) if related is not None else Decimal(0)
    return compliance.check(invoice, company, invoice.customer, related=related, credited_before=credited_before)


# ---------------------------------------------------------------- catalog

@router.get("/api/invoice-types")
def invoice_types(_: User = Depends(get_current_user)):
    return nl_types.catalog()


@router.get("/api/invoice-designs")
def invoice_designs(_: User = Depends(get_current_user)):
    """The invoice designs a business can choose from, in display order."""
    hexed = lambda c: "#" + "".join(f"{round(x * 255):02x}" for x in c)  # noqa: E731
    return [{"key": t.key, "name": t.name, "description": t.description, "accent": hexed(t.accent)}
            for t in THEMES.values()]


@router.get("/api/invoices")
def list_invoices(company_id: uuid.UUID | None = None, status: str | None = None, q: str | None = None,
                  invoice_type: str | None = None, document_kind: str | None = None,
                  customer_id: uuid.UUID | None = None, currency: str | None = None,
                  date_from: date | None = None, date_to: date | None = None,
                  limit: int = Query(100, ge=1, le=250), db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    stmt = _invoice_query().order_by(Invoice.created_at.desc()).limit(limit)
    if company_id:
        _company(db, company_id)
        stmt = stmt.where(Invoice.company_id == company_id)
    if invoice_type:
        stmt = stmt.where(Invoice.invoice_type == invoice_type)
    if document_kind:
        stmt = stmt.where(Invoice.document_kind == document_kind)
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if currency:
        stmt = stmt.where(Invoice.currency == currency.upper())
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if q:
        term = f"%{q.strip()}%"
        stmt = stmt.join(InvoiceCustomer, InvoiceCustomer.id == Invoice.customer_id).where(
            or_(Invoice.invoice_number.ilike(term), InvoiceCustomer.name.ilike(term), Invoice.reference.ilike(term)))
    rows = db.scalars(stmt).unique().all()
    out = [_invoice_dict(db, row) for row in rows]
    if status:
        out = [row for row in out if row["status"] == status]
    return out


@router.get("/api/invoices/summary")
def invoice_summary(company_id: uuid.UUID | None = None, db: Session = Depends(get_db),
                    _: User = Depends(get_current_user)):
    stmt = _invoice_query()
    if company_id:
        _company(db, company_id)
        stmt = stmt.where(Invoice.company_id == company_id)
    rows = db.scalars(stmt).unique().all()
    keys = ("draft", "outstanding", "overdue", "paid", "credit_notes", "revenue", "vat", "quotes_open")
    totals: dict[str, dict[str, Decimal]] = {key: {} for key in keys}
    counts = {key: 0 for key in ("total", "draft", "outstanding", "overdue", "paid", "credit_notes", "proforma",
                                  "quotes_open")}

    def add(group: str, currency: str, amount: Decimal) -> None:
        totals[group][currency] = totals[group].get(currency, Decimal("0")) + amount

    for row in rows:
        credited = _credited(db, row)
        status = _display_status(row, credited=credited)
        if row.document_kind == "proforma":
            counts["proforma"] += 1
            continue
        if row.document_kind == "quote":
            if status in ("issued", "sent", "accepted"):
                counts["quotes_open"] += 1
                add("quotes_open", row.currency, row.total)
            continue
        counts["total"] += 1
        if status == "draft":
            counts["draft"] += 1
            add("draft", row.currency, row.total)
            continue
        if status == "void":
            continue
        add("revenue", row.currency, row.subtotal)
        add("vat", row.currency, row.tax_total)
        if row.document_kind == "credit_note":
            counts["credit_notes"] += 1
            add("credit_notes", row.currency, row.total)
        elif status == "paid":
            counts["paid"] += 1
            add("paid", row.currency, row.total)
        elif status == "overdue":
            counts["overdue"] += 1
            add("overdue", row.currency, _balance(row, credited))
        elif status != "credited":
            counts["outstanding"] += 1
            add("outstanding", row.currency, _balance(row, credited))
    result = {key: {currency: str(round_currency(value, currency)) for currency, value in group.items()}
              for key, group in totals.items()}
    result["counts"] = counts
    return result


@router.post("/api/invoices", status_code=201)
def create_invoice(body: InvoiceCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    company = _company(db, body.company_id)
    customer = db.get(InvoiceCustomer, body.customer_id)
    if not customer or customer.company_id != company.id:
        raise HTTPException(404, "Customer not found for this business.")
    invoice = Invoice(company_id=company.id, customer_id=customer.id, invoice_date=body.invoice_date,
                      due_date=body.due_date, currency=body.currency, notes=body.notes, terms=body.terms,
                      status="draft", created_by_id=user.id, document_kind="invoice", invoice_type="sales",
                      vat_treatment="standard", language=company.invoice_language or "nl")
    _apply_fields(invoice, body, company)
    if invoice.document_kind == "debit_note":
        related = db.get(Invoice, body.related_invoice_id) if body.related_invoice_id else None
        if (not related or related.company_id != company.id or related.customer_id != customer.id
                or related.status in ("draft", "void") or related.document_kind != "invoice"):
            raise HTTPException(422, "A debit note needs the issued invoice it adds to, for the same customer.")
        invoice.related_invoice_id = related.id
    db.add(invoice)
    lines = list(body.lines)
    if body.deduct_invoice_ids:
        if not nl_types.get_type(invoice.invoice_type).deducts_advances:
            raise HTTPException(422, "Only a final invoice deducts earlier invoices.")
        lines += _deduction_lines(db, invoice, body.deduct_invoice_ids)
    _set_lines(db, invoice, lines)
    db.flush()
    audit(db, user, "invoice.draft_created", "invoice", invoice.id, company_id=company.id,
          summary=f"Created {nl_types.get_type(invoice.invoice_type).en.lower()} draft", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return _invoice_dict(db, _load(db, invoice_id))


@router.get("/api/invoices/{invoice_id}/compliance")
def invoice_compliance(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    invoice = _load(db, invoice_id)
    return compliance.summary(_findings(db, invoice))


@router.put("/api/invoices/{invoice_id}")
def update_invoice(invoice_id: uuid.UUID, body: InvoiceUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = _load(db, invoice_id)
    if invoice.sealed_at:
        raise HTTPException(409, "This invoice is sealed and can't be changed. Make a credit note or a corrected copy.")
    if invoice.status != "draft":
        raise HTTPException(409, "Issued invoices are locked. Duplicate the invoice to make a revised copy.")
    customer = db.get(InvoiceCustomer, body.customer_id)
    if not customer or customer.company_id != invoice.company_id:
        raise HTTPException(404, "Customer not found for this business.")
    if invoice.related_invoice_id and customer.id != invoice.customer_id:
        raise HTTPException(422, "A credit or debit note stays with the customer of the invoice it corrects.")
    company = _company(db, invoice.company_id)
    invoice.customer_id = customer.id
    invoice.invoice_date = body.invoice_date
    invoice.due_date = body.due_date
    invoice.currency = body.currency
    invoice.notes = body.notes
    invoice.terms = body.terms
    _apply_fields(invoice, body, company)
    _set_lines(db, invoice, body.lines)
    audit(db, user, "invoice.draft_updated", "invoice", invoice.id, company_id=invoice.company_id,
          summary="Updated invoice draft", request=request)
    db.commit()
    db.refresh(invoice)
    return _invoice_dict(db, invoice)


@router.delete("/api/invoices/{invoice_id}")
def delete_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.sealed_at:
        raise HTTPException(409, "A sealed invoice is kept for good and can't be deleted.")
    if invoice.status != "draft":
        raise HTTPException(409, "Only draft invoices can be deleted. Void an issued invoice instead.")
    audit(db, user, "invoice.draft_deleted", "invoice", invoice.id, company_id=invoice.company_id,
          summary="Deleted invoice draft", request=request)
    db.delete(invoice)
    db.commit()
    return {"ok": True}


def _copy(db: Session, source: Invoice, user: User | None, *, invoice_type: str, kind: str, negate: bool = False,
          related_id: uuid.UUID | None = None) -> Invoice:
    today = date.today()
    term = max((source.due_date - source.invoice_date).days, 0)
    copy = Invoice(company_id=source.company_id, customer_id=source.customer_id, invoice_date=today,
                   due_date=today + timedelta(days=term), currency=source.currency, notes=source.notes,
                   terms=source.terms, status="draft", created_by_id=user.id if user else None, document_kind=kind,
                   invoice_type=invoice_type, vat_treatment=source.vat_treatment, vat_basis=source.vat_basis,
                   vat_note=source.vat_note, language=source.language, supply_date=source.supply_date,
                   period_start=source.period_start, period_end=source.period_end, reference=source.reference,
                   payment_method=nl_types.get_type(invoice_type).paid_on_issue or source.payment_method,
                   eur_rate=source.eur_rate, related_invoice_id=related_id)
    allowed = nl_types.get_type(invoice_type).treatments
    if copy.vat_treatment not in allowed:
        copy.vat_treatment = nl_types.get_type(invoice_type).default_treatment
    db.add(copy)
    sign = Decimal(-1) if negate else Decimal(1)
    lines = [InvoiceLineInput(product_id=line.product_id, description=line.description, quantity=line.quantity,
                              unit=line.unit, unit_price=sign * Decimal(line.unit_price), tax_rate=line.tax_rate,
                              vat_code=line.vat_code if line.vat_code in nl_types.VAT_RATES else None,
                              discount_percent=line.discount_percent, supply_date=line.supply_date)
             for line in source.lines]
    _set_lines(db, copy, lines)
    db.flush()
    return copy


@router.post("/api/invoices/{invoice_id}/duplicate", status_code=201)
def duplicate_invoice(invoice_id: uuid.UUID, body: DuplicateIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_role("editor"))):
    """A new draft with the same customer and lines. From a pro forma, `invoice_type` makes it a real invoice."""
    source = _load(db, invoice_id)
    target = nl_types.get_type(body.invoice_type or source.invoice_type)
    if body.invoice_type and target.key != body.invoice_type:
        raise HTTPException(422, f"Unknown invoice type '{body.invoice_type}'.")
    if not target.available or target.kind in ("credit_note", "debit_note"):
        raise HTTPException(422, "Duplicate as an invoice or pro forma. Credit notes are made from the invoice.")
    copy = _copy(db, source, user, invoice_type=target.key, kind=target.kind)
    if source.document_kind in ("proforma", "quote") and target.kind == "invoice":
        copy.related_invoice_id = None
        if source.status in ("issued", "sent", "accepted"):
            source.status = "converted"
        what = "quote" if source.document_kind == "quote" else "pro forma"
        audit(db, user, f"invoice.{source.document_kind}_converted", "invoice", copy.id, company_id=copy.company_id,
              summary=f"Turned {what} {source.invoice_number or ''} into an invoice draft", request=request)
    else:
        audit(db, user, "invoice.duplicated", "invoice", copy.id, company_id=copy.company_id,
              summary=f"Duplicated {source.invoice_number or 'a draft'}", request=request)
    db.commit()
    return _invoice_dict(db, copy)


@router.post("/api/invoices/{invoice_id}/credit-note", status_code=201)
def create_credit_note(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_role("editor"))):
    """A draft credit note for what is left to credit on an issued invoice. Edit its lines for a partial credit."""
    source = _load(db, invoice_id)
    if source.document_kind not in ("invoice", "debit_note") or source.status in ("draft", "void"):
        raise HTTPException(409, "Only an issued invoice can be credited.")
    if _credited(db, source) >= source.total:
        raise HTTPException(409, "This invoice has already been credited in full.")
    note = _copy(db, source, user, invoice_type="credit_note", kind="credit_note", negate=True,
                 related_id=source.id)
    note.payment_method = None
    note.due_date = note.invoice_date
    note.notes = None
    audit(db, user, "invoice.credit_note_created", "invoice", note.id, company_id=note.company_id,
          summary=f"Started a credit note for {source.invoice_number}", request=request)
    db.commit()
    return _invoice_dict(db, note)


def _next_number(db: Session, company: Company, invoice: Invoice) -> str:
    prefix = nl_types.KINDS[invoice.document_kind][0]
    year = invoice.invoice_date.year
    stem = f"{prefix}-{year}-"
    used = db.scalars(select(Invoice.invoice_number).where(
        Invoice.company_id == company.id, Invoice.invoice_number.like(f"{stem}%"))).all()
    highest = max((int(n[len(stem):]) for n in used if n and n[len(stem):].isdigit()), default=0)
    return f"{stem}{highest + 1:04d}"


@router.post("/api/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_role("editor"))):
    invoice = _load(db, invoice_id, lock=True)
    issue(db, invoice, user, request=request)
    db.commit()
    db.refresh(invoice)
    return _invoice_dict(db, invoice)


def issue(db: Session, invoice: Invoice, user: User | None, *, request: Request | None = None) -> None:
    """Number and lock a draft. Raises HTTPException when it can't be issued. The caller commits."""
    if invoice.status != "draft":
        raise HTTPException(409, "Only a draft invoice can be issued.")
    company = db.scalar(select(Company).where(Company.id == invoice.company_id).with_for_update())
    if not company or not company.name.strip() or not company.country:
        raise HTTPException(422, "Complete the business name and country in Companies before issuing invoices.")
    customer = invoice.customer
    if not customer.name.strip():
        raise HTTPException(422, "The customer needs a name before this invoice can be issued.")
    result = compliance.summary(_findings(db, invoice))
    if not result["ok"]:
        raise HTTPException(422, {"message": "This invoice is missing details the law requires. Fix them, then "
                                             "issue it.", **result})
    invoice.invoice_number = _next_number(db, company, invoice)
    invoice.status = "issued"
    invoice.issued_at = datetime.now(timezone.utc)
    invoice.seller_snapshot = _seller_snapshot(company)
    invoice.customer_snapshot = _customer_snapshot(customer)
    itype = nl_types.get_type(invoice.invoice_type)
    if itype.paid_on_issue and invoice.total > 0:
        db.add(InvoicePayment(invoice_id=invoice.id, amount=invoice.total, paid_at=invoice.issued_at,
                              method=itype.paid_on_issue, reference=invoice.invoice_number,
                              note="Paid when issued", created_by_id=user.id if user else None))
        invoice.paid_total = invoice.total
        invoice.status = "paid"
    audit(db, user, "invoice.issued", "invoice", invoice.id, company_id=company.id,
          details={"warnings": [w["code"] for w in result["warnings"]]},
          summary=f"Issued {itype.en.lower()} {invoice.invoice_number}", request=request)


@router.post("/api/invoices/{invoice_id}/payments", status_code=201)
def record_payment(invoice_id: uuid.UUID, body: InvoicePaymentCreate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    invoice = _load(db, invoice_id, lock=True)
    if invoice.status in ("draft", "void"):
        raise HTTPException(409, "Record payments only on an issued invoice.")
    if invoice.document_kind not in ("invoice", "debit_note"):
        raise HTTPException(409, "Payments are recorded on invoices, not on credit notes or pro formas.")
    amount = round_currency(Decimal(body.amount), invoice.currency)
    outstanding = round_currency(_balance(invoice, _credited(db, invoice)), invoice.currency)
    if amount > outstanding:
        raise HTTPException(422, "Payment cannot exceed the remaining invoice balance.")
    paid_at = body.paid_at
    if paid_at.tzinfo is None:
        paid_at = paid_at.replace(tzinfo=timezone.utc)
    payment = InvoicePayment(invoice_id=invoice.id, amount=amount, paid_at=paid_at, method=body.method,
                             reference=body.reference, note=body.note, created_by_id=user.id)
    db.add(payment)
    invoice.paid_total = round_currency(invoice.paid_total + amount, invoice.currency)
    invoice.status = "paid" if amount >= outstanding else "partially_paid"
    audit(db, user, "invoice.payment_recorded", "invoice", invoice.id, company_id=invoice.company_id,
          details={"amount": str(amount), "method": body.method, "reference": body.reference},
          summary=f"Recorded {amount} {invoice.currency} payment for invoice {invoice.invoice_number}",
          request=request)
    db.commit()
    db.refresh(invoice)
    return _invoice_dict(db, invoice)


def _email_amount(value, currency: str, language: str) -> str:
    """"€ 1.234,50" in Dutch, "€ 1,234.50" in English."""
    text = f"{round_currency(Decimal(value or 0), currency):,.2f}"
    if language == "nl":
        text = text.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(currency, currency)
    return f"{symbol} {text}"


def pay_url(invoice: Invoice) -> str | None:
    """The customer's online payment link, when this business takes online payments (see payments.py)."""
    from app.services.payments import public_pay_url
    return public_pay_url(invoice)


def email_invoice(db: Session, invoice: Invoice, *, reminder: bool = False) -> tuple[str, str]:
    """Email the invoice PDF (or a payment reminder) to the customer. Returns (recipient, provider id).

    Raises HTTPException with a clear message when there is no address or email isn't set up.
    """
    customer = invoice.customer
    snapshot = invoice.customer_snapshot or {}
    recipient = snapshot.get("email") or customer.email
    if not recipient:
        raise HTTPException(422, "Add an email address to the customer before sending this invoice.")
    seller_info = invoice.seller_snapshot or _seller_snapshot(_company(db, invoice.company_id))
    seller = seller_info.get("legal_name") or seller_info.get("name") or ""
    pdf = _invoice_file(db, invoice)
    language = invoice.language if invoice.language in ("nl", "en") else "nl"
    amount_value = _balance(invoice, _credited(db, invoice)) if reminder else invoice.total
    subject, text, html = invoice_message(
        kind=invoice.document_kind, language=language, number=invoice.invoice_number or "",
        amount=_email_amount(amount_value, invoice.currency, language), due=invoice.due_date.strftime("%d-%m-%Y"),
        seller=seller, customer=snapshot.get("name") or customer.name,
        pay_url=pay_url(invoice), reminder=reminder)
    try:
        email_id = send_email(recipient=recipient, subject=subject, text=text, html=html,
                              attachments=[(f"{invoice.invoice_number or 'invoice'}.pdf", pdf)],
                              reply_to=seller_info.get("email"))
    except RuntimeError as exc:
        message = str(exc)
        code = 503 if "not configured" in message.lower() else 502
        raise HTTPException(code, message) from exc
    return recipient, email_id


@router.post("/api/invoices/{invoice_id}/send")
def send_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    invoice = _load(db, invoice_id, lock=True)
    if invoice.status in ("draft", "void"):
        raise HTTPException(409, "Issue this invoice before sending it.")
    recipient, email_id = email_invoice(db, invoice)
    if invoice.status == "issued":
        invoice.status = "sent"
    invoice.sent_at = datetime.now(timezone.utc)
    audit(db, user, "invoice.sent", "invoice", invoice.id, company_id=invoice.company_id,
          details={"recipient": recipient, "provider": "resend", "provider_email_id": email_id},
          summary=f"Sent {invoice.invoice_number} to {recipient}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


class BankDetailsIn(BaseModel):
    iban: str = Field(min_length=15, max_length=40)
    bic: str | None = Field(None, max_length=11)
    account_holder: str = Field(min_length=2, max_length=70)
    payment_qr: bool = True

    @field_validator("account_holder")
    @classmethod
    def _holder(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Enter the name exactly as it is on the bank account.")
        return v

    @field_validator("iban")
    @classmethod
    def _iban(cls, v: str) -> str:
        from app.services.fields import _iban_valid

        v = re.sub(r"[\s.-]", "", v).upper()
        if not _iban_valid(v):
            raise ValueError("This IBAN is not valid. Check it against your bank app.")
        return v

    @field_validator("bic")
    @classmethod
    def _bic(cls, v: str | None) -> str | None:
        v = (v or "").replace(" ", "").upper() or None
        if v and not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", v):
            raise ValueError("The BIC is 8 or 11 letters and digits, e.g. ABNANL2A.")
        return v


@router.put("/api/invoices/{invoice_id}/bank-details")
def set_bank_details(invoice_id: uuid.UUID, request: Request, body: BankDetailsIn | None = None,
                     db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    """Save the business's bank details and put them on this invoice.

    With no body, copies the business's current bank details onto an issued invoice. Bank details are payment
    instructions, not part of what was invoiced, so they may be brought up to date while the invoice is unpaid.
    """
    invoice = _load(db, invoice_id, lock=True)
    if invoice.sealed_at:
        raise HTTPException(409, "This invoice is sealed, so the bank details on it stay as they were. Change "
                                 "them in Companies for your next invoices.")
    company = _company(db, invoice.company_id)
    if body is not None:
        before = {"iban": company.iban, "bic": company.bic, "account_holder": company.account_holder,
                  "payment_qr": company.payment_qr}
        company.iban, company.bic, company.payment_qr = body.iban, body.bic, body.payment_qr
        company.account_holder = body.account_holder
        audit(db, user, "company.updated", "company", company.id, company_id=company.id,
              summary=f"Updated bank details of {company.name}", request=request,
              details={"changed": {k: [before[k], getattr(company, k)] for k in before
                                   if before[k] != getattr(company, k)}})
    if not company.iban:
        raise HTTPException(422, "Add the business's IBAN first.")
    if invoice.seller_snapshot:
        if invoice.status in ("void", "paid", "credited", "converted"):
            raise HTTPException(409, "This invoice is closed, so its bank details stay as they were.")
        invoice.seller_snapshot = {**invoice.seller_snapshot, "iban": company.iban, "bic": company.bic,
                                   "account_holder": company.account_holder, "payment_qr": company.payment_qr}
        audit(db, user, "invoice.bank_details_updated", "invoice", invoice.id, company_id=company.id,
              summary=f"Put the current bank details on {invoice.invoice_number}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


class QuoteDecisionIn(BaseModel):
    decision: Literal["accepted", "declined"]


@router.post("/api/invoices/{invoice_id}/quote-decision")
def decide_quote(invoice_id: uuid.UUID, body: QuoteDecisionIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    """Record that the customer accepted or declined a quote. Accepted quotes are converted with duplicate."""
    invoice = _load(db, invoice_id, lock=True)
    if invoice.document_kind != "quote":
        raise HTTPException(409, "Only quotes can be accepted or declined.")
    if invoice.status not in ("issued", "sent", "accepted", "declined"):
        raise HTTPException(409, "Issue the quote first." if invoice.status == "draft"
                            else "This quote has already been turned into an invoice.")
    invoice.status = body.decision
    audit(db, user, f"invoice.quote_{body.decision}", "invoice", invoice.id, company_id=invoice.company_id,
          summary=f"Quote {invoice.invoice_number} marked {body.decision}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.post("/api/invoices/{invoice_id}/void")
def void_invoice(invoice_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("admin"))):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found.")
    if invoice.sealed_at:
        raise HTTPException(409, "A sealed invoice can't be voided. Make a credit note to cancel it.")
    if invoice.status in ("draft", "paid", "void") or invoice.paid_total > 0:
        raise HTTPException(409, "This invoice cannot be voided. Delete a draft or issue a correction for a paid invoice.")
    invoice.status = "void"
    audit(db, user, "invoice.voided", "invoice", invoice.id, company_id=invoice.company_id,
          summary=f"Voided invoice {invoice.invoice_number}", request=request)
    db.commit()
    return _invoice_dict(db, invoice)


@router.get("/api/invoices/{invoice_id}/pdf")
def invoice_pdf(invoice_id: uuid.UUID, template: str | None = None, inline: bool = False,
                db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """The invoice PDF; template previews it in another design, inline opens it in the browser."""
    invoice = _load(db, invoice_id)
    data = _invoice_file(db, invoice, template)
    filename = f"{invoice.invoice_number or 'draft-invoice'}.pdf"
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'{disposition}; filename="{filename}"', "Cache-Control": "private, no-store"})
