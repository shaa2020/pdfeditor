"""Emails to customers and users, sent through Resend's HTTPS API (works on Vercel functions).

Messages are written in the invoice's language (Dutch or English). Values put into HTML are escaped.
"""

from __future__ import annotations

import base64
import logging
from html import escape

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)


def email_configured() -> bool:
    s = get_settings()
    return bool(s.resend_api_key and s.email_from)


def send_email(*, recipient: str, subject: str, text: str, html: str,
               attachments: list[tuple[str, bytes]] | None = None, reply_to: str | None = None) -> str:
    """Send one email; returns the provider's message id. Raises RuntimeError when not set up or rejected."""
    settings = get_settings()
    if not email_configured():
        raise RuntimeError("Email is not configured. Set RESEND_API_KEY and EMAIL_FROM.")
    body: dict = {"from": settings.email_from, "to": [recipient], "subject": subject, "text": text, "html": html}
    if reply_to:
        body["reply_to"] = reply_to
    if attachments:
        body["attachments"] = [{"filename": name, "content": base64.b64encode(data).decode("ascii")}
                               for name, data in attachments]
    try:
        response = httpx.post("https://api.resend.com/emails", json=body,
                              headers={"Authorization": f"Bearer {settings.resend_api_key}"}, timeout=8.0)
    except httpx.HTTPError as exc:
        log.warning("Email API request failed: %s", exc.__class__.__name__)
        raise RuntimeError("Could not reach the email provider. Please try again.") from exc
    if response.status_code >= 400:
        log.warning("Email provider rejected send with status %s", response.status_code)
        raise RuntimeError("The email provider rejected this message. Check the sender domain and provider setup.")
    try:
        return str(response.json().get("id", ""))
    except ValueError:
        return ""


# ---------------------------------------------------------------- invoice messages

_WORDS = {
    "nl": {
        "invoice": "factuur", "quote": "offerte", "credit_note": "creditfactuur", "debit_note": "debetnota",
        "proforma": "pro-formafactuur",
        "subject": "{Kind} {number} van {seller}",
        "reminder_subject": "Herinnering: factuur {number} van {seller}",
        "hello": "Beste {name},",
        "attached": "In de bijlage vindt u {kind} {number}.",
        "total": "Totaal: {amount}",
        "due": "Graag betalen vóór {due}.",
        "valid": "Deze offerte is geldig tot en met {due}.",
        "pay": "Direct betalen met iDEAL",
        "pay_text": "Direct betalen met iDEAL: {url}",
        "reminder": ("Volgens onze administratie staat factuur {number} van {amount} nog open. "
                     "De vervaldatum was {due}. Wilt u het bedrag zo snel mogelijk overmaken? "
                     "Heeft u al betaald, dan kunt u deze herinnering negeren."),
        "regards": "Met vriendelijke groet,",
    },
    "en": {
        "invoice": "invoice", "quote": "quote", "credit_note": "credit note", "debit_note": "debit note",
        "proforma": "pro forma invoice",
        "subject": "{Kind} {number} from {seller}",
        "reminder_subject": "Reminder: invoice {number} from {seller}",
        "hello": "Dear {name},",
        "attached": "Please find {kind} {number} attached.",
        "total": "Total: {amount}",
        "due": "Please pay by {due}.",
        "valid": "This quote is valid until {due}.",
        "pay": "Pay now with iDEAL",
        "pay_text": "Pay now with iDEAL: {url}",
        "reminder": ("Our records show that invoice {number} for {amount} is still unpaid. It was due on {due}. "
                     "Please pay it as soon as possible. If you have already paid, you can ignore this reminder."),
        "regards": "Kind regards,",
    },
}


def invoice_message(*, kind: str, language: str, number: str, amount: str, due: str, seller: str,
                    customer: str, pay_url: str | None = None, reminder: bool = False) -> tuple[str, str, str]:
    """(subject, text, html) for sending an invoice or quote, or for a payment reminder."""
    w = _WORDS.get(language, _WORDS["nl"])
    kind_word = w.get(kind, w["invoice"])
    if reminder:
        subject = w["reminder_subject"].format(number=number, seller=seller)
        paras = [w["reminder"].format(number=number, amount=amount, due=due)]
    else:
        subject = w["subject"].format(Kind=kind_word[:1].upper() + kind_word[1:], number=number, seller=seller)
        paras = [w["attached"].format(kind=kind_word, number=number), w["total"].format(amount=amount)]
        if kind == "quote":
            paras.append(w["valid"].format(due=due))
        elif kind in ("invoice", "debit_note"):
            paras.append(w["due"].format(due=due))
    greeting = w["hello"].format(name=customer)
    text_parts = [greeting, *paras]
    html_parts = [f"<p>{escape(greeting)}</p>", *(f"<p>{escape(p)}</p>" for p in paras)]
    if pay_url and kind in ("invoice", "debit_note"):
        text_parts.append(w["pay_text"].format(url=pay_url))
        html_parts.append(f'<p><a href="{escape(pay_url, quote=True)}" style="display:inline-block;padding:12px 20px;'
                          f'background:#2f45c5;color:#fff;border-radius:10px;text-decoration:none;font-weight:600">'
                          f'{escape(w["pay"])}</a></p>')
    text_parts += [w["regards"], seller]
    html_parts.append(f"<p>{escape(w['regards'])}<br>{escape(seller)}</p>")
    return subject, "\n\n".join(text_parts), "\n".join(html_parts)


def send_password_reset_email(*, recipient: str, link: str, minutes: int) -> None:
    """Email a password reset link. Raises RuntimeError when email is not set up or fails."""
    send_email(
        recipient=recipient,
        subject="Reset your DocuFlow password",
        text=(f"Someone asked to reset the password for this DocuFlow account.\n\n"
              f"Choose a new password here (the link works once, for {minutes} minutes):\n{link}\n\n"
              f"If it wasn't you, ignore this email; your password stays the same."),
        html=(f"<p>Someone asked to reset the password for this DocuFlow account.</p>"
              f'<p><a href="{escape(link, quote=True)}">Choose a new password</a></p>'
              f"<p>The link works once, for {minutes} minutes. If it wasn't you, ignore this email; "
              f"your password stays the same.</p>"),
    )
