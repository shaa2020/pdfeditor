"""UBL 2.1 e-invoices following Peppol BIS Billing 3.0 (EN 16931), for accounting software and Peppol.

Credit notes become a UBL CreditNote with positive amounts, as the standard requires.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from app.services.nl_invoicing.countries import country_code
from app.services.nl_invoicing.types import TREATMENTS

NS = {
    "inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cn": "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CUSTOMIZATION = "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"
PROFILE = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
UNIT_CODES = {"hour": "HUR", "hours": "HUR", "uur": "HUR", "day": "DAY", "dag": "DAY", "kg": "KGM", "km": "KMT",
              "m": "MTR", "m2": "MTK", "m3": "MTQ", "l": "LTR", "litre": "LTR", "month": "MON", "maand": "MON",
              "piece": "H87", "stuk": "H87"}

ET.register_namespace("", NS["inv"])
ET.register_namespace("cac", NS["cac"])
ET.register_namespace("cbc", NS["cbc"])


def _q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


def _amt(value) -> str:
    return f"{Decimal(value or 0).quantize(Decimal('0.01')):.2f}"


def _sub(parent, tag: str, text=None, **attrs):
    prefix, name = tag.split(":")
    el = ET.SubElement(parent, _q(prefix, name), {k.replace("_", ""): str(v) for k, v in attrs.items()})
    if text is not None:
        el.text = str(text)
    return el


def tax_category(treatment: str, code: str, rate) -> tuple[str, Decimal | None]:
    """EN 16931 VAT category (UNCL5305) and percent for a VAT line."""
    if treatment == "reverse_charge_domestic":
        return "AE", Decimal(0)
    if treatment in ("eu_goods", "eu_services"):
        return "K", Decimal(0)
    if treatment == "export":
        return "G", Decimal(0)
    if treatment == "non_eu_services":
        return "O", None
    if treatment in ("exempt", "kor") or code == "exempt":
        return "E", Decimal(0)
    if treatment == "zero_rated" or code == "0" or Decimal(rate or 0) == 0:
        return "Z", Decimal(0)
    return "S", Decimal(rate)


def _party(parent, tag: str, info: dict, *, seller: bool):
    party = _sub(_sub(parent, tag), "cac:Party")
    vat = re.sub(r"[^A-Z0-9]", "", (info.get("vat_number") or info.get("tax_number") or "").upper())
    kvk = re.sub(r"\D", "", info.get("kvk_number") or "") if seller else ""
    country = country_code(info.get("country")) or "NL"
    if kvk and country == "NL":
        _sub(party, "cbc:EndpointID", kvk, schemeID="0106")
    elif vat.startswith("NL"):
        _sub(party, "cbc:EndpointID", vat, schemeID="9944")
    elif info.get("email"):
        _sub(party, "cbc:EndpointID", info["email"], schemeID="EM")
    _sub(_sub(party, "cac:PartyName"), "cbc:Name", info.get("name") or info.get("legal_name") or "")
    address = _sub(party, "cac:PostalAddress")
    if info.get("address"):
        _sub(address, "cbc:StreetName", info["address"])
    if info.get("city"):
        _sub(address, "cbc:CityName", info["city"])
    if info.get("postal_code"):
        _sub(address, "cbc:PostalZone", info["postal_code"])
    _sub(_sub(address, "cac:Country"), "cbc:IdentificationCode", country)
    if vat:
        scheme = _sub(party, "cac:PartyTaxScheme")
        _sub(scheme, "cbc:CompanyID", vat)
        _sub(_sub(scheme, "cac:TaxScheme"), "cbc:ID", "VAT")
    legal = _sub(party, "cac:PartyLegalEntity")
    _sub(legal, "cbc:RegistrationName", info.get("legal_name") or info.get("name") or "")
    if kvk:
        _sub(legal, "cbc:CompanyID", kvk, schemeID="0106")
    if info.get("email") or info.get("phone"):
        contact = _sub(party, "cac:Contact")
        if info.get("phone"):
            _sub(contact, "cbc:Telephone", info["phone"])
        if info.get("email"):
            _sub(contact, "cbc:ElectronicMail", info["email"])


def _tax_category_el(parent, tag: str, cat: str, percent: Decimal | None, reason: str | None):
    el = _sub(parent, tag)
    _sub(el, "cbc:ID", cat)
    if percent is not None:
        _sub(el, "cbc:Percent", f"{percent.normalize():f}")
    if cat in ("E", "AE", "K", "G", "O") and reason:
        _sub(el, "cbc:TaxExemptionReason", reason)
    _sub(_sub(el, "cac:TaxScheme"), "cbc:ID", "VAT")


def invoice_ubl(invoice, *, related_number: str | None = None, credited: Decimal = Decimal(0)) -> bytes:
    """The issued invoice (or credit note) as Peppol BIS 3.0 UBL XML."""
    credit = invoice.document_kind == "credit_note"
    sign = Decimal(-1) if credit else Decimal(1)
    root_tag = _q("cn", "CreditNote") if credit else _q("inv", "Invoice")
    if credit:
        ET.register_namespace("", NS["cn"])
    else:
        ET.register_namespace("", NS["inv"])
    root = ET.Element(root_tag)
    cur = invoice.currency
    wording = (TREATMENTS.get(invoice.vat_treatment) or {}).get("wording")
    reason = (wording[1] if wording else None) or invoice.vat_note

    _sub(root, "cbc:CustomizationID", CUSTOMIZATION)
    _sub(root, "cbc:ProfileID", PROFILE)
    _sub(root, "cbc:ID", invoice.invoice_number or str(invoice.id))
    _sub(root, "cbc:IssueDate", invoice.invoice_date.isoformat())
    if not credit:
        _sub(root, "cbc:DueDate", invoice.due_date.isoformat())
    _sub(root, "cbc:CreditNoteTypeCode" if credit else "cbc:InvoiceTypeCode", "381" if credit else "380")
    if invoice.notes:
        _sub(root, "cbc:Note", invoice.notes[:1000])
    _sub(root, "cbc:DocumentCurrencyCode", cur)
    _sub(root, "cbc:BuyerReference", invoice.reference or invoice.invoice_number or "n/a")
    if invoice.period_start and invoice.period_end:
        period = _sub(root, "cac:InvoicePeriod")
        _sub(period, "cbc:StartDate", invoice.period_start.isoformat())
        _sub(period, "cbc:EndDate", invoice.period_end.isoformat())
    if credit and related_number:
        _sub(_sub(_sub(root, "cac:BillingReference"), "cac:InvoiceDocumentReference"), "cbc:ID", related_number)

    seller = invoice.seller_snapshot or {}
    customer = invoice.customer_snapshot or {}
    _party(root, "cac:AccountingSupplierParty", seller, seller=True)
    _party(root, "cac:AccountingCustomerParty", customer, seller=False)
    if invoice.supply_date:
        _sub(_sub(root, "cac:Delivery"), "cbc:ActualDeliveryDate", invoice.supply_date.isoformat())

    iban = re.sub(r"\s", "", seller.get("iban") or "").upper()
    if iban and not credit:
        means = _sub(root, "cac:PaymentMeans")
        _sub(means, "cbc:PaymentMeansCode", "58")
        _sub(means, "cbc:PaymentID", invoice.invoice_number or "")
        account = _sub(means, "cac:PayeeFinancialAccount")
        _sub(account, "cbc:ID", iban)
        payee = seller.get("account_holder") or seller.get("legal_name") or seller.get("name") or ""
        _sub(account, "cbc:Name", payee)
        if seller.get("bic"):
            _sub(_sub(account, "cac:FinancialInstitutionBranch"), "cbc:ID", seller["bic"])
    if invoice.terms:
        _sub(_sub(root, "cac:PaymentTerms"), "cbc:Note", invoice.terms[:1000])

    # VAT totals, one subtotal per category and rate
    groups: dict[tuple, list[Decimal]] = {}
    for b in invoice.vat_breakdown or []:
        cat, pct = tax_category(invoice.vat_treatment, b["code"], b["rate"])
        g = groups.setdefault((cat, pct), [Decimal(0), Decimal(0)])
        g[0] += Decimal(b["base"]) * sign
        g[1] += Decimal(b["vat"]) * sign
    tax_total = _sub(root, "cac:TaxTotal")
    vat_sum = sum((v[1].quantize(Decimal("0.01")) for v in groups.values()), Decimal(0))
    _sub(tax_total, "cbc:TaxAmount", _amt(vat_sum), currencyID=cur)
    for (cat, pct), (base, vat) in groups.items():
        st = _sub(tax_total, "cac:TaxSubtotal")
        _sub(st, "cbc:TaxableAmount", _amt(base), currencyID=cur)
        _sub(st, "cbc:TaxAmount", _amt(vat), currencyID=cur)
        _tax_category_el(st, "cac:TaxCategory", cat, pct, reason)

    lines_net = sum(((Decimal(line.line_subtotal) * sign).quantize(Decimal("0.01")) for line in invoice.lines),
                    Decimal(0))
    prepaid = Decimal(0) if credit else (Decimal(invoice.paid_total) + credited).quantize(Decimal("0.01"))
    totals = _sub(root, "cac:LegalMonetaryTotal")
    _sub(totals, "cbc:LineExtensionAmount", _amt(lines_net), currencyID=cur)
    _sub(totals, "cbc:TaxExclusiveAmount", _amt(lines_net), currencyID=cur)
    _sub(totals, "cbc:TaxInclusiveAmount", _amt(lines_net + vat_sum), currencyID=cur)
    if prepaid:
        _sub(totals, "cbc:PrepaidAmount", _amt(prepaid), currencyID=cur)
    _sub(totals, "cbc:PayableAmount", _amt(max(lines_net + vat_sum - prepaid, Decimal(0)) if not credit
                                           else lines_net + vat_sum), currencyID=cur)

    for n, line in enumerate(sorted(invoice.lines, key=lambda x: x.position), start=1):
        el = _sub(root, "cac:CreditNoteLine" if credit else "cac:InvoiceLine")
        _sub(el, "cbc:ID", n)
        effective = Decimal(line.unit_price) * sign
        qty = Decimal(line.quantity) if effective >= 0 else -Decimal(line.quantity)
        price = abs(effective)
        _sub(el, "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity", f"{qty.normalize():f}",
             unitCode=UNIT_CODES.get((line.unit or "").lower(), "C62"))
        _sub(el, "cbc:LineExtensionAmount", _amt(Decimal(line.line_subtotal) * sign), currencyID=cur)
        if line.supply_date:
            period = _sub(el, "cac:InvoicePeriod")
            _sub(period, "cbc:StartDate", line.supply_date.isoformat())
            _sub(period, "cbc:EndDate", line.supply_date.isoformat())
        discount = abs(Decimal(line.line_discount or 0))
        if discount:
            ac = _sub(el, "cac:AllowanceCharge")
            _sub(ac, "cbc:ChargeIndicator", "false")
            _sub(ac, "cbc:AllowanceChargeReason", "Discount")
            _sub(ac, "cbc:Amount", _amt(discount), currencyID=cur)
        item = _sub(el, "cac:Item")
        _sub(item, "cbc:Name", (line.description or "Item")[:200])
        cat, pct = tax_category(invoice.vat_treatment, line.vat_code, line.tax_rate)
        _tax_category_el(item, "cac:ClassifiedTaxCategory", cat, pct, None)
        _sub(_sub(el, "cac:Price"), "cbc:PriceAmount", f"{price.quantize(Decimal('0.0001')).normalize():f}",
             currencyID=cur)

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
