"""The Dutch VAT engine: line amounts with discounts, VAT per rate, and totals.

Each line is quantity x unit price, minus its discount percentage, rounded to the currency's
smallest unit; VAT is calculated per line and rounded. Under a treatment that charges no Dutch VAT
(reverse charge, intra-community supply, export, exemption, KOR) every line carries 0 and the
breakdown shows the treatment instead of a rate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.services.money import round_currency
from app.services.nl_invoicing.types import TREATMENTS, VAT_RATES

HUNDRED = Decimal("100")


@dataclass
class LineIn:
    quantity: Decimal
    unit_price: Decimal
    vat_code: str = "21"
    discount_percent: Decimal = Decimal("0")
    custom_rate: Decimal = Decimal("0")  # for "custom": a rate kept from before VAT codes existed


@dataclass
class LineOut:
    gross: Decimal  # quantity x price, before discount
    discount: Decimal
    net: Decimal
    vat_code: str
    rate: Decimal
    vat: Decimal
    total: Decimal


@dataclass
class Totals:
    lines: list[LineOut]
    gross: Decimal
    discount: Decimal
    subtotal: Decimal  # total excluding VAT, after discounts
    vat: Decimal
    total: Decimal  # total including VAT (payable)
    breakdown: list[dict] = field(default_factory=list)


def line_vat_code(treatment: str, requested: str | None) -> str:
    """The VAT code a line ends up with under the invoice's treatment."""
    if TREATMENTS.get(treatment, TREATMENTS["standard"])["charges_vat"]:
        return requested if requested in VAT_RATES or requested == "custom" else "21"
    return treatment


def rate_for(code: str) -> Decimal:
    return Decimal(VAT_RATES.get(code, "0"))


def calculate(lines: list[LineIn], treatment: str, currency: str) -> Totals:
    out: list[LineOut] = []
    groups: dict[str, dict] = {}
    for line in lines:
        code = line_vat_code(treatment, line.vat_code)
        rate = line.custom_rate if code == "custom" else rate_for(code)
        gross = round_currency(line.quantity * line.unit_price, currency)
        discount = round_currency(gross * (line.discount_percent or 0) / HUNDRED, currency)
        net = gross - discount
        vat = round_currency(net * rate / HUNDRED, currency)
        out.append(LineOut(gross, discount, net, code, rate, vat, net + vat))
        key = f"custom:{rate}" if code == "custom" else code
        g = groups.setdefault(key, {"code": code, "rate": rate, "base": Decimal(0), "vat": Decimal(0)})
        g["base"] += net
        g["vat"] += vat
    gross = sum((x.gross for x in out), Decimal(0))
    discount = sum((x.discount for x in out), Decimal(0))
    subtotal = sum((x.net for x in out), Decimal(0))
    vat = sum((x.vat for x in out), Decimal(0))
    order = {"21": 0, "9": 1, "0": 2, "exempt": 3}
    breakdown = sorted(groups.values(), key=lambda g: order.get(g["code"], 9))
    return Totals(out, gross, discount, subtotal, vat, subtotal + vat, breakdown)
