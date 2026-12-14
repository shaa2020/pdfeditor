"""Online payments: iDEAL (and the other methods the business enabled) through the business's own Mollie account.

Each business connects its own Mollie API key, so customer money goes straight to that business. The flow:

1. The invoice PDF and email carry a pay link: <app>/pay/<token> (token: random, one per invoice).
2. That page shows the amount; "Pay" calls /api/pay/<token>/checkout, which starts a Mollie payment for
   the open balance and redirects to Mollie's checkout.
3. Mollie calls /api/pay/<token>/webhook with the payment id. We never trust that call: we fetch the
   payment from Mollie with the business's key and record it only when Mollie says it is paid.
"""

from __future__ import annotations

import logging
from decimal import Decimal

import httpx
from sqlalchemy.orm import object_session

from app.core.config import public_app_url
from app.core.crypto import decrypt

log = logging.getLogger(__name__)

MOLLIE_API = "https://api.mollie.com/v2"
PAYABLE_KINDS = ("invoice", "debit_note")


class PaymentError(RuntimeError):
    """A clear, user-facing reason a payment could not be started or checked."""


def key_mode(key: str) -> str | None:
    """'test' or 'live' for a Mollie API key, None when it doesn't look like one."""
    key = (key or "").strip()
    for mode in ("test", "live"):
        if key.startswith(f"{mode}_") and len(key) >= 30 and key.replace("_", "").isalnum():
            return mode
    return None


def _call(method: str, path: str, key: str, json: dict | None = None) -> dict:
    try:
        r = httpx.request(method, f"{MOLLIE_API}{path}", json=json, timeout=10.0,
                          headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        log.warning("Mollie request failed: %s", exc.__class__.__name__)
        raise PaymentError("Could not reach the payment provider. Please try again in a moment.") from exc
    if r.status_code == 401:
        raise PaymentError("The payment provider refused the API key. Check the key in the business settings.")
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail") or ""
        except ValueError:
            detail = ""
        log.warning("Mollie returned %s: %s", r.status_code, detail[:200])
        raise PaymentError(f"The payment provider refused the payment{': ' + detail if detail else ''}.")
    return r.json()


def verify_key(key: str) -> str:
    """Check the key with Mollie; returns its mode. Raises PaymentError when it doesn't work."""
    mode = key_mode(key)
    if not mode:
        raise PaymentError("This isn't a Mollie API key. It starts with live_ or test_ (Mollie dashboard, "
                           "Developers, API keys).")
    _call("GET", "/methods", key.strip())
    return mode


def company_key(company) -> str | None:
    return decrypt(getattr(company, "mollie_key_enc", None))


def _company_of(invoice):
    from app.models import Company

    db = object_session(invoice)
    return db.get(Company, invoice.company_id) if db else None


def balance_of(invoice) -> Decimal:
    from app.api.routes.invoicing import _balance, _credited

    return _balance(invoice, _credited(object_session(invoice), invoice))


def can_pay_online(invoice) -> bool:
    if invoice.document_kind not in PAYABLE_KINDS or invoice.status in ("draft", "void", "paid"):
        return False
    if invoice.currency != "EUR" or not invoice.pay_token:
        return False
    company = _company_of(invoice)
    return bool(company and company.mollie_key_enc)


def can_pay(invoice) -> bool:
    """Something is still open on an issued euro invoice: the pay page shows how to pay it."""
    return (invoice.document_kind in PAYABLE_KINDS and invoice.status not in ("draft", "void", "paid")
            and invoice.currency == "EUR" and bool(invoice.pay_token) and balance_of(invoice) > 0)


def pay_page_url(invoice) -> str | None:
    """The invoice's pay page, with or without online payments (it then shows the bank details)."""
    base = public_app_url()
    return f"{base}/pay/{invoice.pay_token}" if base and can_pay(invoice) else None


def public_pay_url(invoice) -> str | None:
    """The customer's pay link, when the business takes online payments and something is still open."""
    base = public_app_url()
    if not base or not can_pay_online(invoice) or balance_of(invoice) <= 0:
        return None
    return f"{base}/pay/{invoice.pay_token}"


def start_payment(invoice) -> str:
    """Start a Mollie payment for the open balance; returns the checkout URL to send the customer to."""
    company = _company_of(invoice)
    key = company_key(company) if company else None
    base = public_app_url()
    if not key or not base:
        raise PaymentError("This business doesn't take online payments.")
    amount = balance_of(invoice)
    if amount <= 0:
        raise PaymentError("This invoice has already been paid.")
    seller = (invoice.seller_snapshot or {}).get("name") or company.name
    body = {
        "amount": {"currency": "EUR", "value": f"{amount:.2f}"},
        "description": f"{seller} {invoice.invoice_number}"[:255],
        "redirectUrl": f"{base}/pay/{invoice.pay_token}?returned=1",
        "webhookUrl": f"{base}/api/pay/{invoice.pay_token}/webhook",
        "metadata": {"invoice_id": str(invoice.id), "token": invoice.pay_token},
        "locale": "nl_NL" if invoice.language == "nl" else "en_US",
    }
    data = _call("POST", "/payments", key, json=body)
    invoice.payment_ref = data.get("id")
    checkout = ((data.get("_links") or {}).get("checkout") or {}).get("href")
    if not checkout:
        raise PaymentError("The payment provider didn't return a checkout page.")
    return checkout


def fetch_payment(invoice, payment_id: str) -> dict:
    company = _company_of(invoice)
    key = company_key(company) if company else None
    if not key:
        raise PaymentError("This business doesn't take online payments.")
    if not (payment_id or "").startswith("tr_"):
        raise PaymentError("Unknown payment.")
    return _call("GET", f"/payments/{payment_id}", key)
