"""Sealing invoices: a visible green stamp, a cryptographic PDF signature, and integrity checks.

Sealing renders the final invoice PDF, draws a small "SEALED / VERIFIED" stamp in a free spot at the bottom
right of the last page, and signs the file with the business's own key (PAdES, certified with "no changes
allowed"). The signed file and its SHA-256 hash are stored; from then on that exact file is the invoice.

The stamp is only a picture. What proves the file is genuine is:
- the signature: any change to the file breaks it, in this app and in PDF readers such as Adobe Acrobat;
- the stored hash: the app recomputes it to show the stored file is byte for byte what was sealed.

Each business gets its own key the first time it seals. The certificate is self-signed, so PDF readers show
the signature as intact but the signer as "unknown" unless the certificate is trusted there. A qualified
certificate from a trust service would make readers trust it out of the box.
"""

from __future__ import annotations

import hashlib
import io
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import fitz
from asn1crypto import keys as akeys
from asn1crypto import pem as apem
from asn1crypto import x509 as ax509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt, encrypt
from app.models import Company
from app.models.invoicing import SealKey

logger = logging.getLogger(__name__)

FIELD_NAME = "DocuFlowSeal"
GREEN = (0.082, 0.502, 0.239)  # #15803d
TINT = (0.941, 0.992, 0.957)  # #f0fdf4
STAMP_W, STAMP_H = 104.0, 42.0


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- keys

def _new_key(company: Company) -> SealKey:
    key = ec.generate_private_key(ec.SECP256R1())
    holder = (company.legal_name or company.name or "Business").strip()[:60]
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{holder} - invoice seal"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, holder),
                      x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Sealed with DocuFlow")])
    if company.country and len(company.country) == 2:
        name = x509.Name([*name, x509.NameAttribute(NameOID.COUNTRY_NAME, company.country.upper())])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365 * 30))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return SealKey(company_id=company.id, certificate_pem=cert.public_bytes(serialization.Encoding.PEM).decode(),
                   private_key_enc=encrypt(pem), fingerprint=cert.fingerprint(hashes.SHA256()).hex(), active=True)


def company_key(db: Session, company: Company) -> tuple[SealKey, str]:
    """The business's active signing key and its private key (PEM), made the first time it's needed.

    A key whose private part can no longer be read (SECRET_KEY changed) is retired and replaced; its
    certificate stays, so invoices sealed with it can still be checked.
    """
    for row in db.scalars(select(SealKey).where(SealKey.company_id == company.id, SealKey.active.is_(True))):
        pem = decrypt(row.private_key_enc)
        if pem:
            return row, pem
        row.active = False
        logger.warning("Seal key %s of company %s can't be read any more; making a new one", row.id, company.id)
    row = _new_key(company)
    db.add(row)
    db.flush()
    return row, decrypt(row.private_key_enc) or ""


def _asn1_cert(pem: str) -> ax509.Certificate:
    _, _, der = apem.unarmor(pem.encode())
    return ax509.Certificate.load(der)


# ---------------------------------------------------------------- stamp

def _obstacles(page: fitz.Page) -> list[fitz.Rect]:
    """Everything on the page the stamp must not cover: text, pictures and drawn shapes (not backgrounds)."""
    area = page.rect.width * page.rect.height
    found = [fitz.Rect(b[:4]) for b in page.get_text("blocks") if str(b[4]).strip()]
    found += [fitz.Rect(i["bbox"]) for i in page.get_image_info()]
    for d in page.get_drawings():
        r = fitz.Rect(d["rect"])
        if r.is_empty and r.width == 0 and r.height == 0:
            continue
        if r.width * r.height > area * 0.4:  # page background or a full-page frame
            continue
        found.append(r)
    return found


def find_spot(page: fitz.Page, w: float = STAMP_W, h: float = STAMP_H) -> fitz.Rect | None:
    """The lowest, right-most free spot for the stamp in the bottom right part of the page."""
    found = _obstacles(page)
    obstacles = [r + (-6, -6, 6, 6) for r in found]
    pw, ph = page.rect.width, page.rect.height
    # Line the stamp up with the right edge of the invoice's own content, when that edge is clear.
    edge = max((r.x1 for r in found if pw * 0.6 < r.x1 < pw - 8), default=pw - 28)
    right = min(max(pw - edge, 14.0), 60.0)
    for margin in (28.0, 14.0):
        y = ph - margin - h
        while y >= ph * 0.35:
            x = pw - (right if margin == 28.0 else 14.0) - w
            while x >= pw * 0.45:
                spot = fitz.Rect(x, y, x + w, y + h)
                if not any(spot.intersects(o) for o in obstacles):
                    return spot
                x -= 4
            y -= 4
    return None


DEFAULT_VISIBILITY = 60  # percent: clearly visible without drawing the eye away from the invoice


def _draw_stamp(page: fitz.Page, rect: fitz.Rect, sealed_at: datetime, visibility: int = DEFAULT_VISIBILITY) -> None:
    """The stamp, see-through by `visibility` percent (20 = faint, 100 = solid)."""
    o = max(20, min(100, int(visibility))) / 100
    shape = page.new_shape()
    shape.draw_rect(rect, radius=0.12)
    shape.finish(color=GREEN, fill=TINT, width=1.4, stroke_opacity=o, fill_opacity=o)
    inner = rect + (3, 3, -3, -3)
    shape.draw_rect(inner, radius=0.1)
    shape.finish(color=GREEN, width=0.5, stroke_opacity=o)
    # check mark, drawn so it doesn't depend on a font having the glyph
    cx, cy = rect.x0 + 12, rect.y0 + 15
    shape.draw_polyline([(cx - 4.2, cy), (cx - 1.2, cy + 3.2), (cx + 4.8, cy - 4)])
    shape.finish(color=GREEN, width=1.8, closePath=False, lineCap=1, lineJoin=1, stroke_opacity=o)
    shape.commit()
    page.insert_text((rect.x0 + 20, rect.y0 + 19), "SEALED", fontname="hebo", fontsize=11.5, color=GREEN,
                     fill_opacity=o)
    page.insert_text((rect.x0 + 9, rect.y0 + 29.5), "V E R I F I E D", fontname="hebo", fontsize=6.2, color=GREEN,
                     fill_opacity=o)
    page.insert_text((rect.x0 + 9, rect.y0 + 37), sealed_at.strftime("%d-%m-%Y %H:%M UTC"), fontname="helv",
                     fontsize=5.2, color=GREEN, fill_opacity=o)


def add_stamp(pdf: bytes, sealed_at: datetime, visibility: int = DEFAULT_VISIBILITY) -> bytes:
    """Draw the stamp on the last page; when that page is full, on a new last page."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    page = doc[-1]
    spot = find_spot(page)
    if spot is None:
        page = doc.new_page(width=page.rect.width, height=page.rect.height)
        spot = find_spot(page)
    _draw_stamp(page, spot, sealed_at, visibility)
    return doc.tobytes(garbage=3, deflate=True)


# ---------------------------------------------------------------- signing

def sign(pdf: bytes, key: SealKey, private_pem: str, *, signer_name: str, reason: str) -> bytes:
    """Certify the PDF with the business's key: PAdES signature, no later changes allowed."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    from pyhanko.sign.signers.pdf_signer import PdfSignatureMetadata
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    cert = _asn1_cert(key.certificate_pem)
    _, _, der = apem.unarmor(private_pem.encode())
    signer = signers.SimpleSigner(signing_cert=cert, signing_key=akeys.PrivateKeyInfo.load(der),
                                  cert_registry=SimpleCertificateStore.from_certs([cert]))
    meta = PdfSignatureMetadata(field_name=FIELD_NAME, name=signer_name, reason=reason, certify=True,
                                docmdp_permissions=fields.MDPPerm.NO_CHANGES,
                                subfilter=fields.SigSeedSubFilter.PADES, md_algorithm="sha256")
    timestamper = None
    tsa = get_settings().seal_tsa_url
    if tsa:
        from pyhanko.sign.timestamps import HTTPTimeStamper
        timestamper = HTTPTimeStamper(tsa)
    pdf_signer = signers.PdfSigner(meta, signer, timestamper=timestamper)
    return pdf_signer.sign_pdf(IncrementalPdfFileWriter(io.BytesIO(pdf))).getvalue()


# ---------------------------------------------------------------- checking

@dataclass
class SignatureCheck:
    signed: bool = False  # carries a seal signature made with one of our keys
    intact: bool = False  # the signed bytes are unchanged
    whole_file: bool = False  # nothing was added after signing
    fingerprint: str | None = None
    signer: str | None = None
    signed_at: datetime | None = None
    problem: str | None = None

    @property
    def ok(self) -> bool:
        return self.signed and self.intact and self.whole_file

    def as_dict(self) -> dict:
        return {"signed": self.signed, "intact": self.intact, "whole_file": self.whole_file, "ok": self.ok,
                "fingerprint": self.fingerprint, "signer": self.signer,
                "signed_at": self.signed_at.isoformat() if self.signed_at else None, "problem": self.problem}


def check_signature(data: bytes, known: dict[str, str]) -> SignatureCheck:
    """Check the seal signature in a PDF. `known` maps certificate fingerprints to their PEM.

    Only signatures made with one of the known certificates count, so a file signed by someone else with a
    look-alike stamp is not accepted.
    """
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import SignatureCoverageLevel, validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    result = SignatureCheck()
    try:
        reader = PdfFileReader(io.BytesIO(data), strict=False)
        signatures = list(reader.embedded_signatures)
    except Exception:  # noqa: BLE001 - any unreadable upload is simply "not a sealed invoice"
        result.problem = "This file can't be read as a PDF."
        return result
    for embedded in signatures:
        try:
            fingerprint = embedded.signer_cert.sha256.hex()
        except Exception:  # noqa: BLE001
            continue
        if fingerprint not in known:
            continue
        result.signed = True
        result.fingerprint = fingerprint
        result.signer = embedded.signer_cert.subject.native.get("organization_name")
        try:
            status = validate_pdf_signature(embedded, ValidationContext(trust_roots=[_asn1_cert(known[fingerprint])]))
        except Exception as exc:  # noqa: BLE001 - a broken signature is reported, not raised
            result.problem = f"The signature could not be checked: {type(exc).__name__}."
            return result
        result.intact = bool(status.intact and status.valid)
        result.whole_file = status.coverage == SignatureCoverageLevel.ENTIRE_FILE
        result.signed_at = status.signer_reported_dt
        if not result.intact:
            result.problem = "The file was changed after it was sealed: the signature no longer matches."
        elif not result.whole_file:
            result.problem = "Something was added to the file after it was sealed."
        return result
    result.problem = "This file has no seal signature from DocuFlow." if not signatures else \
        "This file is signed, but not with a DocuFlow seal key."
    return result


def known_keys(db: Session, company_id: uuid.UUID | None = None) -> dict[str, str]:
    q = select(SealKey.fingerprint, SealKey.certificate_pem)
    if company_id:
        q = q.where(SealKey.company_id == company_id)
    return {fp: pem for fp, pem in db.execute(q)}
