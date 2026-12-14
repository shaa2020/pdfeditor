"""Checks an invoice against the Dutch invoice requirements before it is issued.

Errors block issuing; warnings are shown and can be accepted. Every finding says what is wrong, why it
matters and how to fix it. The rules and their sources are in docs/dutch-invoicing.md.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.checks import iban_length_problem, kvk_problem, split_vat, vat_format_problem
from app.services.nl_invoicing.countries import country_code, in_eu
from app.services.nl_invoicing.types import KINDS, LEGAL_ENTITIES, TREATMENTS, VAT_RATES, get_type

SIMPLIFIED_LIMIT_EUR = Decimal("100")
LONG_TERM_DAYS = 60


@dataclass
class Finding:
    severity: str  # error | warning
    code: str
    field: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def _vat_country(vat: str | None) -> str | None:
    parts = split_vat(vat)
    if not parts:
        return None
    return "GR" if parts[0] == "EL" else parts[0]


def _addr_complete(party: dict) -> bool:
    return bool((party.get("address") or "").strip() and ((party.get("city") or "").strip()
                                                         or (party.get("postal_code") or "").strip()))


def check(invoice: Any, company: Any, customer: Any, *, related: Any = None, credited_before: Decimal = Decimal(0),
          today: date | None = None) -> list[Finding]:
    """Findings for an invoice (ORM object or anything with the same attributes)."""
    today = today or date.today()
    out: list[Finding] = []

    def err(code, fld, msg):
        out.append(Finding("error", code, fld, msg))

    def warn(code, fld, msg):
        out.append(Finding("warning", code, fld, msg))

    itype = get_type(invoice.invoice_type)
    kind = invoice.document_kind or itype.kind
    treatment = invoice.vat_treatment or "standard"
    t_info = TREATMENTS.get(treatment)
    legal_invoice = KINDS.get(kind, KINDS["invoice"])[1]
    simplified = itype.simplified
    kor = treatment == "kor"

    if not itype.available:
        err("type_planned", "invoice_type", f"{itype.nl} can't be issued yet: {itype.planned_reason}")
    if t_info is None:
        err("treatment_unknown", "vat_treatment", f"Unknown VAT treatment '{treatment}'.")
        return out
    if treatment not in itype.treatments:
        err("treatment_not_allowed", "vat_treatment",
            f"A {itype.nl} can't use '{t_info['en']}'. Choose one of the treatments this type allows.")

    # ---------------------------------------------------------------- supplier
    seller_country = country_code(company.country)
    if not (company.legal_name or company.name or "").strip():
        err("seller_name", "company", "The business needs its legal name on the invoice. Add it under Companies.")
    if not simplified and not _addr_complete({"address": company.address, "city": company.city,
                                                "postal_code": company.postal_code}):
        err("seller_address", "company", "The business address is incomplete: an invoice needs the street, postal "
                                         "code and city of the business (no PO box). Add it under Companies.")
    if not company.country:
        err("seller_country", "company", "Add the business's country under Companies.")
    if legal_invoice and not kor:
        if not company.vat_number:
            err("seller_vat", "company", "Your btw-identificatienummer (VAT number) must be on the invoice. "
                                         "Add it under Companies.")
        else:
            problem = vat_format_problem(company.vat_number)
            if problem:
                err("seller_vat_format", "company", f"Your VAT number {company.vat_number} looks wrong: {problem}.")
    if seller_country == "NL" and legal_invoice:
        if not company.kvk_number:
            err("seller_kvk", "company", "Dutch businesses must put their KVK number on invoices "
                                         "(Handelsregisterwet). Add it under Companies.")
        elif kvk_problem(company.kvk_number):
            err("seller_kvk_format", "company", f"The KVK number looks wrong: {kvk_problem(company.kvk_number)}.")
    if (company.legal_form or "") in LEGAL_ENTITIES and not company.rsin:
        warn("seller_rsin", "company", "A legal entity (bv, nv, stichting, vereniging) has an RSIN. Adding it "
                                       "under Companies makes the invoice complete for structured e-invoices.")
    if kor and not company.kor_enabled:
        err("kor_not_registered", "vat_treatment", "Only a business registered for the small business scheme "
                                                    "(KOR) may leave VAT off this way. Turn on KOR under Companies "
                                                    "if you are registered, or choose another treatment.")
    if company.kor_enabled and t_info["charges_vat"]:
        warn("kor_but_vat", "vat_treatment", "This business uses the KOR, but the invoice charges VAT. Under the "
                                             "KOR you don't charge VAT; if you do, you must pay it to the "
                                             "Belastingdienst.")

    # ---------------------------------------------------------------- customer
    cust_country = country_code(customer.country)
    cust_vat = (customer.tax_number or "").strip()
    if not (customer.legal_name or customer.name or "").strip():
        err("customer_name", "customer", "The customer needs a name.")
    if not simplified and legal_invoice and not _addr_complete({"address": customer.address, "city": customer.city,
                                                                  "postal_code": customer.postal_code}):
        err("customer_address", "customer", "A full invoice needs the customer's address (street, postal code, "
                                            "city). Add it to the customer.")
    needs_vat_id = treatment in ("reverse_charge_domestic", "eu_services", "eu_goods")
    if needs_vat_id:
        if not customer.is_business:
            err("customer_not_business", "customer", f"'{t_info['en']}' only applies when the customer is a "
                                                     "business. Mark the customer as a business or choose "
                                                     "another treatment.")
        if not cust_vat:
            err("customer_vat", "customer", "With reverse charge or an intra-community supply, the customer's VAT "
                                            "number must be on the invoice. Add it to the customer.")
        else:
            problem = vat_format_problem(cust_vat)
            if problem:
                err("customer_vat_format", "customer", f"The customer's VAT number {cust_vat} looks wrong: {problem}.")
    if treatment in ("eu_services", "eu_goods"):
        if not cust_country:
            err("customer_country", "customer", "Add the customer's country: this treatment needs a customer in "
                                                "another EU country.")
        elif cust_country == seller_country or not in_eu(cust_country):
            err("customer_country_eu", "customer", "This treatment is only for a customer in another EU country. "
                                                   f"The customer is in {cust_country}.")
        vat_cc = _vat_country(cust_vat)
        if cust_vat and cust_country and vat_cc and vat_cc != cust_country:
            warn("customer_vat_country", "customer", f"The customer's VAT number is from {vat_cc} but the customer "
                                                     f"is in {cust_country}. Check which number applies.")
        if treatment == "eu_goods":
            warn("ic_proof", "vat_treatment", "Keep proof that the goods left the Netherlands (transport documents) "
                                              "and report this supply on the ICP return.")
        else:
            warn("icp_services", "vat_treatment", "Report this service on the ICP return.")
    if treatment == "reverse_charge_domestic":
        if cust_vat and _vat_country(cust_vat) not in (None, "NL"):
            err("customer_vat_nl", "customer", "Domestic reverse charge needs the customer's Dutch VAT number.")
    if treatment in ("export", "non_eu_services"):
        if not cust_country:
            err("customer_country", "customer", "Add the customer's country: this treatment needs a customer "
                                                "outside the EU.")
        elif in_eu(cust_country):
            err("customer_country_non_eu", "customer", f"The customer is in {cust_country}, inside the EU. Export "
                                                       "treatment is only for customers outside the EU.")
        if treatment == "export":
            warn("export_proof", "vat_treatment", "0% applies only if you can prove the goods left the EU (export "
                                                  "declaration). Keep that proof with this invoice.")
        if treatment == "non_eu_services" and not customer.is_business:
            err("customer_not_business", "customer", "Services to consumers outside the EU are often taxed in the "
                                                     "Netherlands. This treatment is for business customers.")
    if (treatment == "standard" and not customer.is_business and cust_country and cust_country != seller_country
            and in_eu(cust_country)):
        warn("oss", "vat_treatment", "Sales to consumers in other EU countries can be taxed in the customer's "
                                     "country once you pass €10,000 a year (OSS). Check this before issuing.")

    # ---------------------------------------------------------------- treatment details
    if treatment == "exempt" and not (invoice.vat_basis or (invoice.vat_note or "").strip()):
        err("exempt_basis", "vat_basis", "Say why the supply is exempt (for example medical care or education). "
                                         "The invoice must make the exemption clear.")
    if treatment == "zero_rated" and not (invoice.vat_basis and invoice.vat_basis != "other"
                                          or (invoice.vat_note or "").strip()):
        err("zero_basis", "vat_basis", "Give the legal basis for 0% VAT. Never use 0% unless it applies.")

    # ---------------------------------------------------------------- lines and amounts
    lines = list(invoice.lines)
    if not lines:
        err("no_lines", "lines", "Add at least one line.")
    for i, line in enumerate(lines, start=1):
        if not (line.description or "").strip():
            err("line_description", f"lines.{i}", f"Line {i} needs a description of the goods or service.")
        if t_info["charges_vat"]:
            if line.vat_code not in VAT_RATES:
                err("line_rate", f"lines.{i}", f"Line {i} has a {line.tax_rate}% rate. Dutch VAT is 21%, 9%, 0% or "
                                               "exempt; choose one.")
            elif line.vat_code == "0":
                warn("line_zero", f"lines.{i}", f"Line {i} is at 0%. That rate only applies to specific supplies; "
                                                "check that it does here.")
    if itype.requires and "line_dates" in itype.requires:
        for i, line in enumerate(lines, start=1):
            if not line.supply_date:
                err("line_date", f"lines.{i}", f"Line {i} needs its delivery date on a consolidated invoice.")

    total = Decimal(invoice.total or 0)
    tax = Decimal(invoice.tax_total or 0)
    if kind == "credit_note":
        if total >= 0:
            err("credit_sign", "lines", "A credit note must have a negative total.")
    elif total < 0:
        err("negative_total", "lines", "The total is negative. Use a credit note to refund or correct an invoice.")

    currency = (invoice.currency or "EUR").upper()
    eur_rate = Decimal(invoice.eur_rate) if invoice.eur_rate else None
    if currency != "EUR" and tax != 0 and not eur_rate:
        err("eur_rate", "eur_rate", "When the invoice is in another currency, the VAT must also be shown in euro. "
                                    "Enter the exchange rate.")

    if simplified:
        total_eur = total if currency == "EUR" else (total * eur_rate if eur_rate else None)
        if total_eur is None:
            err("simplified_rate", "eur_rate", "Enter the exchange rate to check the €100 limit.")
        elif total_eur > SIMPLIFIED_LIMIT_EUR:
            err("simplified_limit", "invoice_type", f"A simplified invoice is only allowed up to €100 including VAT "
                                                    f"(this one is €{total_eur:.2f}). Use a full invoice.")
    # ---------------------------------------------------------------- dates, references, links
    req = set(itype.requires)
    if "supply_date" in req and not invoice.supply_date:
        err("supply_date", "supply_date", "Add the delivery date.")
    if "period" in req and not (invoice.period_start and invoice.period_end):
        err("period", "period", "Add the period this invoice covers (start and end).")
    if "supply_date_or_period" in req and not (invoice.supply_date or (invoice.period_start and invoice.period_end)):
        err("supply_date_or_period", "supply_date", "Add the date or the period of the work.")
    if invoice.period_start and invoice.period_end and invoice.period_end < invoice.period_start:
        err("period_order", "period", "The period ends before it starts.")
    if "reference" in req and not (invoice.reference or "").strip():
        err("reference", "reference", "Add a reference (project, order or instalment) so the customer can match "
                                      "this invoice.")
    if legal_invoice and not (req & {"supply_date", "period", "supply_date_or_period", "line_dates"}) \
            and not invoice.supply_date and not (invoice.period_start and invoice.period_end) and kind == "invoice":
        warn("no_supply_date", "supply_date", "No delivery date. That's fine when it is the invoice date; "
                                              "otherwise add it.")
    supply = invoice.supply_date or invoice.period_end
    if supply and invoice.invoice_date:
        deadline_month = supply.month % 12 + 1
        deadline_year = supply.year + (1 if supply.month == 12 else 0)
        deadline = date(deadline_year, deadline_month, 15)
        if invoice.invoice_date > deadline:
            warn("late", "invoice_date", f"An invoice must be issued by the 15th of the month after the supply "
                                         f"({deadline:%d-%m-%Y}). This one is dated later.")

    if "related_invoice" in req or kind in ("credit_note", "debit_note"):
        if related is None:
            err("related_missing", "related_invoice", "Link the invoice this document corrects.")
        else:
            if related.status in ("draft",) or related.document_kind not in ("invoice", "debit_note"):
                err("related_state", "related_invoice", "The linked document must be an issued invoice.")
            if related.customer_id != invoice.customer_id or related.company_id != invoice.company_id:
                err("related_party", "related_invoice", "The linked invoice is for another customer or business.")
            if kind == "credit_note" and related.total is not None:
                remaining = Decimal(related.total) - credited_before
                if -total > remaining + Decimal("0.005"):
                    err("credit_too_much", "lines", f"This credits {-total:.2f}, but only {remaining:.2f} of "
                                                    f"{related.invoice_number} is left to credit.")

    # ---------------------------------------------------------------- payment
    unpaid_on_issue = itype.paid_on_issue is None and kind in ("invoice", "debit_note")
    if unpaid_on_issue and not company.iban:
        warn("no_iban", "company", "No IBAN on file: the customer won't see where to pay. Add it under Companies.")
    elif company.iban and iban_length_problem(company.iban):
        warn("iban_format", "company", f"The IBAN looks wrong: {iban_length_problem(company.iban)}.")
    if invoice.due_date and invoice.invoice_date and kind != "credit_note":
        days = (invoice.due_date - invoice.invoice_date).days
        if days > LONG_TERM_DAYS and customer.is_business:
            warn("long_term", "due_date", f"A payment term of {days} days. Between businesses a term over 60 days "
                                          "is only valid if explicitly agreed and not grossly unfair to the supplier.")
    return out


def summary(findings: list[Finding]) -> dict:
    errors = [f.to_dict() for f in findings if f.severity == "error"]
    warnings = [f.to_dict() for f in findings if f.severity == "warning"]
    return {"ok": not errors, "errors": errors, "warnings": warnings}
