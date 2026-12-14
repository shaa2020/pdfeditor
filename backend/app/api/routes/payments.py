"""Online payment links (public, for the business's customers) and connecting a Mollie account."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import encrypt
from app.core.database import get_db
from app.core.security import RateLimiter, client_ip, require_role
from app.core.tenancy import set_workspace
from app.models import Company, Invoice, InvoicePayment, User
from app.services.audit import audit
from app.services.money import round_currency
from app.services.payments import (
    PaymentError, balance_of, can_pay, can_pay_online, fetch_payment, key_mode, start_payment, verify_key,
)

router = APIRouter(tags=["payments"])
pay_limiter = RateLimiter(limit=20, window_seconds=60)


def _invoice_by_token(db: Session, token: str) -> Invoice:
    if not token or len(token) > 64 or not token.isalnum():
        raise HTTPException(404, "This payment link doesn't exist.")
    invoice = db.scalar(select(Invoice).where(Invoice.pay_token == token)
                        .execution_options(ignore_workspace_scope=True))
    if not invoice:
        raise HTTPException(404, "This payment link doesn't exist.")
    set_workspace(db, invoice.workspace_id)
    return invoice


def apply_payment(db: Session, invoice: Invoice, payment: dict) -> bool:
    """Record a Mollie payment that Mollie itself reports as paid. Returns True when it was recorded now."""
    if payment.get("status") != "paid" or (payment.get("metadata") or {}).get("token") != invoice.pay_token:
        return False
    ref = str(payment.get("id"))
    if db.scalar(select(InvoicePayment.id).where(InvoicePayment.invoice_id == invoice.id,
                                                 InvoicePayment.reference == ref)):
        return False  # already recorded (webhooks can arrive more than once)
    amount = Decimal(str((payment.get("amount") or {}).get("value") or "0"))
    amount = round_currency(min(amount, balance_of(invoice)), invoice.currency)
    if amount <= 0:
        return False
    paid_at = payment.get("paidAt")
    try:
        when = datetime.fromisoformat(paid_at.replace("Z", "+00:00")) if paid_at else datetime.now(timezone.utc)
    except ValueError:
        when = datetime.now(timezone.utc)
    method = "ideal" if payment.get("method") == "ideal" else "online"
    db.add(InvoicePayment(invoice_id=invoice.id, amount=amount, paid_at=when, method=method, reference=ref,
                          note="Paid online"))
    remaining = balance_of(invoice) - amount
    invoice.paid_total = round_currency(invoice.paid_total + amount, invoice.currency)
    invoice.status = "paid" if remaining <= 0 else "partially_paid"
    audit(db, None, "invoice.paid_online", "invoice", invoice.id, company_id=invoice.company_id,
          details={"amount": str(amount), "provider": "mollie", "payment_id": ref, "method": method},
          summary=f"Customer paid {amount} {invoice.currency} online for {invoice.invoice_number}")
    return True


def _public_view(db: Session, invoice: Invoice) -> dict:
    seller = invoice.seller_snapshot or {}
    balance = balance_of(invoice) if invoice.document_kind in ("invoice", "debit_note") else Decimal(0)
    if invoice.status == "void":
        state = "unavailable"
    elif balance <= 0 and invoice.paid_total > 0:
        state = "paid"
    elif can_pay_online(invoice) or can_pay(invoice):
        state = "open"
    else:
        state = "unavailable"
    iban = (seller.get("iban") or "").replace(" ", "")
    bank = None
    if state == "open" and iban:  # the same details the invoice itself prints
        bank = {"name": seller.get("account_holder") or seller.get("legal_name") or seller.get("name") or "",
                "iban": " ".join(iban[i:i + 4] for i in range(0, len(iban), 4)), "bic": seller.get("bic") or "",
                "reference": invoice.invoice_number or ""}
    return {
        "online": can_pay_online(invoice), "bank": bank,
        "seller": seller.get("legal_name") or seller.get("name") or "",
        "invoice_number": invoice.invoice_number, "currency": invoice.currency,
        "amount": f"{round_currency(balance, invoice.currency):.2f}", "total": f"{invoice.total:.2f}",
        "due_date": invoice.due_date.isoformat(), "language": invoice.language, "state": state,
    }


@router.get("/api/pay/{token}")
def pay_info(token: str, request: Request, check: bool = False, db: Session = Depends(get_db)):
    """What the customer sees on the pay page. check=1 (after returning from checkout) asks Mollie directly."""
    pay_limiter.check(f"pay:{client_ip(request)}")
    invoice = _invoice_by_token(db, token)
    if check and invoice.payment_ref and invoice.status not in ("paid", "void"):
        try:
            if apply_payment(db, invoice, fetch_payment(invoice, invoice.payment_ref)):
                db.commit()
        except PaymentError:
            pass  # the webhook will still record it
    return _public_view(db, invoice)


@router.post("/api/pay/{token}/checkout")
def pay_checkout(token: str, request: Request, db: Session = Depends(get_db)):
    pay_limiter.check(f"checkout:{client_ip(request)}")
    invoice = _invoice_by_token(db, token)
    if not can_pay_online(invoice):
        raise HTTPException(409, "This invoice can't be paid online.")
    try:
        url = start_payment(invoice)
    except PaymentError as exc:
        raise HTTPException(502, str(exc)) from exc
    db.commit()
    return {"checkout_url": url}


@router.post("/api/pay/{token}/webhook")
def pay_webhook(token: str, id: str = Form(...), db: Session = Depends(get_db)):
    """Mollie's notice that a payment changed. The payment is fetched from Mollie, never taken from this call."""
    invoice = _invoice_by_token(db, token)
    try:
        payment = fetch_payment(invoice, id)
    except PaymentError as exc:
        raise HTTPException(400, str(exc)) from exc
    if apply_payment(db, invoice, payment):
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- connecting the business's account

class MollieKeyIn(BaseModel):
    api_key: str


def _company(db: Session, company_id: uuid.UUID) -> Company:
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(404, "Business not found.")
    return company


@router.put("/api/companies/{company_id}/online-payments")
def connect_mollie(company_id: uuid.UUID, body: MollieKeyIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("admin"))):
    company = _company(db, company_id)
    key = body.api_key.strip()
    try:
        mode = verify_key(key)
    except PaymentError as exc:
        raise HTTPException(422, str(exc)) from exc
    company.mollie_key_enc = encrypt(key)
    audit(db, user, "company.online_payments_connected", "company", company.id, company_id=company.id,
          details={"provider": "mollie", "mode": mode},
          summary=f"Connected Mollie ({mode}) for online payments", request=request)
    db.commit()
    return {"online_payments": True, "mode": mode}


@router.delete("/api/companies/{company_id}/online-payments")
def disconnect_mollie(company_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_role("admin"))):
    company = _company(db, company_id)
    company.mollie_key_enc = None
    audit(db, user, "company.online_payments_disconnected", "company", company.id, company_id=company.id,
          summary="Turned off online payments", request=request)
    db.commit()
    return {"online_payments": False, "mode": None}


def online_payments_state(company: Company) -> dict:
    """For CompanyOut: whether online payments are on and in which mode (never the key itself)."""
    from app.services.payments import company_key

    key = company_key(company)
    return {"online_payments": bool(key), "online_payments_mode": key_mode(key) if key else None}
