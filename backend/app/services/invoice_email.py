"""Send invoice emails through Resend's HTTPS API for Vercel compatibility."""

from __future__ import annotations

import base64
import logging
from decimal import Decimal

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)


def send_invoice_email(*, recipient: str, invoice_number: str, amount: Decimal, currency: str,
                       due_date: str, pdf: bytes) -> str:
    settings = get_settings()
    if not settings.resend_api_key or not settings.email_from:
        raise RuntimeError("Invoice email is not configured. Set RESEND_API_KEY and EMAIL_FROM.")
    filename = f"{invoice_number}.pdf"
    body = {
        "from": settings.email_from,
        "to": [recipient],
        "subject": f"Invoice {invoice_number}",
        "text": (f"Please find invoice {invoice_number} attached. The total is {amount} {currency}. "
                 f"Payment is due by {due_date}."),
        "html": (f"<p>Please find invoice <strong>{invoice_number}</strong> attached.</p>"
                 f"<p>Total: {amount} {currency}<br>Due date: {due_date}</p>"),
        "attachments": [{"filename": filename, "content": base64.b64encode(pdf).decode("ascii")}],
    }
    try:
        response = httpx.post("https://api.resend.com/emails", json=body,
                              headers={"Authorization": f"Bearer {settings.resend_api_key}"}, timeout=8.0)
    except httpx.HTTPError as exc:
        log.warning("Invoice email API request failed: %s", exc.__class__.__name__)
        raise RuntimeError("Could not reach the email provider. Please try again.") from exc
    if response.status_code >= 400:
        log.warning("Invoice email provider rejected send with status %s", response.status_code)
        raise RuntimeError("The email provider rejected this message. Check the sender domain and provider setup.")
    try:
        return str(response.json().get("id", ""))
    except ValueError:
        return ""


def send_password_reset_email(*, recipient: str, link: str, minutes: int) -> None:
    """Email a password reset link. Raises RuntimeError when email is not set up or fails."""
    settings = get_settings()
    if not settings.resend_api_key or not settings.email_from:
        raise RuntimeError("Email is not configured. Set RESEND_API_KEY and EMAIL_FROM.")
    body = {
        "from": settings.email_from,
        "to": [recipient],
        "subject": "Reset your DocuFlow password",
        "text": (f"Someone asked to reset the password for this DocuFlow account.\n\n"
                 f"Choose a new password here (the link works once, for {minutes} minutes):\n{link}\n\n"
                 f"If it wasn't you, ignore this email; your password stays the same."),
        "html": (f"<p>Someone asked to reset the password for this DocuFlow account.</p>"
                 f'<p><a href="{link}">Choose a new password</a></p>'
                 f"<p>The link works once, for {minutes} minutes. If it wasn't you, ignore this email; "
                 f"your password stays the same.</p>"),
    }
    try:
        response = httpx.post("https://api.resend.com/emails", json=body,
                              headers={"Authorization": f"Bearer {settings.resend_api_key}"}, timeout=8.0)
    except httpx.HTTPError as exc:
        log.warning("Password reset email request failed: %s", exc.__class__.__name__)
        raise RuntimeError("Could not reach the email provider.") from exc
    if response.status_code >= 400:
        log.warning("Password reset email rejected with status %s", response.status_code)
        raise RuntimeError("The email provider rejected the message.")
