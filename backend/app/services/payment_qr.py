"""SEPA payment QR codes ("EPC QR" / GiroCode), as defined by the European Payments Council (EPC069-12).

A banking app that supports it fills in the beneficiary, IBAN, amount and payment reference from the
code. The standard only covers euro credit transfers; the payload is at most 331 bytes.
"""

from __future__ import annotations

import re
from decimal import Decimal

import segno

BIC_RE = re.compile(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")
MAX_AMOUNT = Decimal("999999999.99")


def epc_payload(*, name: str, iban: str, amount: Decimal, reference: str, bic: str | None = None) -> str | None:
    """The text a SEPA payment QR code holds, or None when the payment can't be expressed in one."""
    iban = re.sub(r"\s+", "", iban or "").upper()
    name = " ".join((name or "").split())[:70]
    if not iban or not name or not (Decimal("0.01") <= amount <= MAX_AMOUNT):
        return None
    bic = (bic or "").replace(" ", "").upper()
    if bic and not BIC_RE.match(bic):
        bic = ""
    lines = [
        "BCD",  # service tag
        "002",  # version: the BIC may be left out within the EEA
        "1",  # character set: UTF-8
        "SCT",  # SEPA credit transfer
        bic,
        name,
        iban,
        f"EUR{amount.quantize(Decimal('0.01'))}",
        "",  # purpose code (none)
        "",  # structured creditor reference (none: we use the free text below)
        " ".join(reference.split())[:140],
    ]
    payload = "\n".join(lines)
    return payload if len(payload.encode("utf-8")) <= 331 else None


def qr_matrix(payload: str) -> list[list[bool]]:
    """Dark/light modules of the QR code, without the quiet zone. Error correction M, as the standard asks."""
    code = segno.make_qr(payload, error="m", boost_error=False, encoding="utf-8")
    return [[bool(cell) for cell in row] for row in code.matrix]
