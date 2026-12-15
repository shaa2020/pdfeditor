"""Sealing invoices: finalise, sign and freeze an invoice for good; check sealed files.

POST /api/invoices/{id}/seal       issue (when still a draft), sign and store the final PDF. Permanent.
GET  /api/invoices/{id}/seal       check the stored file: hash and signature.
POST /api/seal/verify              public: is this PDF an unchanged sealed invoice? (for customers, accountants)

There is no way to unseal. Corrections go on a new, linked document: a credit note or a revised copy.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.invoicing import _company, _findings, _invoice_dict, _load, _render_pdf, issue
from app.core.database import get_db
from app.core.security import RateLimiter, client_ip, get_current_user, require_role
from app.models import Invoice, User
from app.services import invoice_seal as seal
from app.services.audit import audit
from app.services.nl_invoicing import compliance
from app.services.nl_invoicing import types as nl_types
from app.services.storage import get_storage

logger = logging.getLogger(__name__)
router = APIRouter(tags=["sealing"])
verify_limiter = RateLimiter(limit=20, window_seconds=60)

SEALABLE = ("invoice", "credit_note", "debit_note")
MAX_VERIFY_BYTES = 10 * 1024 * 1024


class SealIn(BaseModel):
    # The person confirmed that sealing is permanent.
    confirm: bool = False
    # How strongly the stamp shows, in percent: 20 is faint, 100 is solid. Fixed once sealed.
    visibility: int = Field(seal.DEFAULT_VISIBILITY, ge=20, le=100)


@router.post("/api/invoices/{invoice_id}/seal")
def seal_invoice(invoice_id: uuid.UUID, body: SealIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("editor"))):
    if not body.confirm:
        raise HTTPException(422, "Confirm that you want to seal this invoice. Sealing can't be undone.")
    invoice = _load(db, invoice_id, lock=True)
    if invoice.sealed_at:
        raise HTTPException(409, "This invoice is already sealed.")
    if invoice.document_kind not in SEALABLE:
        raise HTTPException(409, "Only invoices, credit notes and debit notes can be sealed.")
    if invoice.status in ("void", "converted"):
        raise HTTPException(409, "A voided invoice can't be sealed.")
    if invoice.status == "draft":
        issue(db, invoice, user, request=request)  # numbers it and checks everything the law requires
    else:
        result = compliance.summary(_findings(db, invoice))
        if not result["ok"]:
            raise HTTPException(422, {"message": "This invoice is missing details the law requires, so it can't "
                                                 "be sealed. Make a credit note and a corrected invoice.", **result})
    db.flush()
    company = _company(db, invoice.company_id)
    sealed_at = datetime.now(timezone.utc).replace(microsecond=0)
    key, private_pem = seal.company_key(db, company)
    kind = nl_types.get_type(invoice.invoice_type).en.lower()
    try:
        stamped = seal.add_stamp(_render_pdf(db, invoice), sealed_at, body.visibility)
        signed = seal.sign(stamped, key, private_pem, signer_name=(company.legal_name or company.name),
                           reason=f"Sealed {kind} {invoice.invoice_number}")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Sealing invoice %s failed", invoice.id)
        raise HTTPException(500, "The invoice could not be signed. Nothing was changed; try again.") from exc
    check = seal.check_signature(signed, {key.fingerprint: key.certificate_pem})
    if not check.ok:
        logger.error("Fresh seal of invoice %s did not verify: %s", invoice.id, check.problem)
        raise HTTPException(500, "The signed invoice didn't pass its own check. Nothing was changed; try again.")
    digest = seal.sha256(signed)
    file_key = f"sealed/{company.id}/{invoice.id}-{digest[:16]}.pdf"
    try:
        get_storage().save(file_key, signed)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Storing sealed invoice %s failed", invoice.id)
        raise HTTPException(503, "The sealed invoice could not be stored. Nothing was changed; try again.") from exc
    invoice.sealed_at = sealed_at
    invoice.sealed_by_id = user.id
    invoice.seal_file_key = file_key
    invoice.seal_sha256 = digest
    invoice.seal_cert_fingerprint = key.fingerprint
    audit(db, user, "invoice.sealed", "invoice", invoice.id, company_id=company.id,
          details={"sha256": digest, "certificate_sha256": key.fingerprint, "file": file_key,
                   "stamp_visibility": body.visibility},
          summary=f"Sealed {kind} {invoice.invoice_number}", request=request)
    db.commit()
    db.refresh(invoice)
    return _invoice_dict(db, invoice)


def sealed_file(invoice: Invoice) -> bytes:
    """The stored sealed PDF. Raises 503 when it can't be read; a sealed invoice is never rendered again."""
    try:
        return get_storage().read(invoice.seal_file_key)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Sealed file of invoice %s can't be read", invoice.id)
        raise HTTPException(503, "The sealed PDF can't be read right now. Try again in a moment.") from exc


@router.get("/api/invoices/{invoice_id}/seal")
def check_seal(invoice_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Check the stored sealed file: is it still exactly what was sealed, and is its signature intact?"""
    invoice = _load(db, invoice_id)
    if not invoice.sealed_at:
        raise HTTPException(404, "This invoice isn't sealed.")
    report = {"sealed_at": invoice.sealed_at, "sha256": invoice.seal_sha256,
              "certificate_sha256": invoice.seal_cert_fingerprint, "file_found": False, "hash_matches": False,
              "signature": None, "ok": False}
    try:
        data = get_storage().read(invoice.seal_file_key)
    except Exception:  # noqa: BLE001
        return report
    report["file_found"] = True
    report["hash_matches"] = seal.sha256(data) == invoice.seal_sha256
    check = seal.check_signature(data, seal.known_keys(db, invoice.company_id))
    report["signature"] = check.as_dict()
    report["ok"] = bool(report["hash_matches"] and check.ok and check.fingerprint == invoice.seal_cert_fingerprint)
    return report


@router.post("/api/seal/verify")
def verify_upload(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Public: check a PDF someone received. Says whether it is a sealed invoice exactly as it was sealed.

    Only details printed on the invoice itself are returned, and only for a file that matches. A plain `def`:
    checking a signature runs its own event loop, so it runs in a worker thread.
    """
    verify_limiter.check(f"verify:{client_ip(request)}")
    data = file.file.read(MAX_VERIFY_BYTES + 1)
    if len(data) > MAX_VERIFY_BYTES:
        raise HTTPException(413, "That file is too large to be an invoice from this app (10 MB at most).")
    if not data.startswith(b"%PDF"):
        return {"result": "not_pdf", "message": "This isn't a PDF file."}
    digest = seal.sha256(data)
    invoice = db.scalar(select(Invoice).where(Invoice.seal_sha256 == digest)
                        .execution_options(ignore_workspace_scope=True))
    check = seal.check_signature(data, seal.known_keys(db))
    if invoice and check.ok:
        seller = invoice.seller_snapshot or {}
        return {"result": "authentic", "sha256": digest,
                "message": "This is the sealed original. It hasn't been changed since it was sealed.",
                "invoice": {"number": invoice.invoice_number, "kind": invoice.document_kind,
                            "seller": seller.get("legal_name") or seller.get("name"),
                            "invoice_date": invoice.invoice_date, "total": str(invoice.total),
                            "currency": invoice.currency, "sealed_at": invoice.sealed_at},
                "signature": check.as_dict()}
    if check.signed and not check.ok:
        return {"result": "modified", "sha256": digest, "signature": check.as_dict(),
                "message": check.problem or "This file was changed after it was sealed."}
    if check.ok:
        # Valid signature with one of our keys, but no stored seal has this exact file.
        return {"result": "unrecognised", "sha256": digest, "signature": check.as_dict(),
                "message": "The signature is intact, but this file doesn't match any sealed invoice on record."}
    return {"result": "not_sealed", "sha256": digest, "signature": check.as_dict(),
            "message": "This PDF isn't a sealed invoice from this app."}
