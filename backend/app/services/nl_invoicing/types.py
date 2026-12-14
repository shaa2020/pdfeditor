"""The invoice types used in the Netherlands, each a preset of kind, VAT treatment, required fields and wording.

See docs/dutch-invoicing.md for why the types are presets and for the sources of the rules.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# ---------------------------------------------------------------- document kinds

KINDS = {
    # kind: (number prefix, legal invoice, Dutch title, English title)
    "invoice": ("INV", True, "Factuur", "Invoice"),
    "credit_note": ("CN", True, "Creditfactuur", "Credit note"),
    "debit_note": ("DN", True, "Debetnota", "Debit note"),
    "proforma": ("PRO", False, "Pro-formafactuur", "Pro forma invoice"),
    "quote": ("OFF", False, "Offerte", "Quote"),
}

# ---------------------------------------------------------------- VAT treatments

TREATMENTS = {
    # key: Dutch label, English label, printed wording (nl, en) or None, whether VAT is charged
    "standard": {"nl": "Btw berekend (Nederland)", "en": "Dutch VAT charged", "charges_vat": True,
                 "wording": None},
    "reverse_charge_domestic": {"nl": "Btw verlegd (binnenland)", "en": "Domestic reverse charge",
                                "charges_vat": False,
                                "wording": ("Btw verlegd", "VAT reverse charged (btw verlegd)")},
    "eu_services": {"nl": "Dienst aan EU-ondernemer (btw verlegd)", "en": "Services to an EU business (reverse charge)",
                    "charges_vat": False,
                    "wording": ("Btw verlegd", "VAT reverse charged, article 196 Directive 2006/112/EC")},
    "eu_goods": {"nl": "Intracommunautaire levering (0%)", "en": "Intra-community supply of goods (0%)",
                 "charges_vat": False,
                 "wording": ("Intracommunautaire levering, art. 138 lid 1 Richtlijn 2006/112/EG",
                             "Intra-community supply, article 138(1) Directive 2006/112/EC")},
    "export": {"nl": "Export buiten de EU (0%)", "en": "Export outside the EU (0%)", "charges_vat": False,
               "wording": ("Export, 0% btw (uitvoer buiten de EU)", "Export, 0% VAT (goods leaving the EU)")},
    "non_eu_services": {"nl": "Dienst aan ondernemer buiten de EU", "en": "Services to a business outside the EU",
                        "charges_vat": False,
                        "wording": ("Btw niet van toepassing; dienst belast buiten Nederland",
                                    "Dutch VAT not applicable; service taxable outside the Netherlands")},
    "zero_rated": {"nl": "0% btw (andere grondslag)", "en": "Zero-rated (other basis)", "charges_vat": False,
                   "wording": ("0% btw", "0% VAT")},
    "exempt": {"nl": "Vrijgesteld van btw", "en": "VAT exempt", "charges_vat": False,
               "wording": ("Vrijgesteld van btw (art. 11 Wet OB 1968)", "Exempt from VAT (article 11 Dutch VAT Act)")},
    "kor": {"nl": "Kleineondernemersregeling (KOR)", "en": "Small business scheme (KOR)", "charges_vat": False,
            "wording": ("Factuur vrijgesteld van OB o.g.v. artikel 25 Wet OB",
                        "Invoice exempt from VAT under article 25 Dutch VAT Act (small business scheme)")},
}

ALL_TREATMENTS = list(TREATMENTS)

# VAT rates for a standard (Dutch VAT) line. "exempt" lines carry no VAT.
VAT_RATES = {"21": "21", "9": "9", "0": "0", "exempt": "0"}
VAT_CODE_LABELS = {"21": ("21%", "21%"), "9": ("9%", "9%"), "0": ("0%", "0%"),
                   "exempt": ("vrijgesteld", "exempt")}

# Bases a user can pick for an exempt supply (article 11 Wet OB 1968). Printed after the general wording.
EXEMPTION_BASES = {
    "medical": ("Medische zorg", "Medical care"),
    "education": ("Onderwijs", "Education"),
    "real_estate_rental": ("Verhuur van onroerende zaken", "Letting of immovable property"),
    "financial": ("Financiële diensten", "Financial services"),
    "insurance": ("Verzekeringen", "Insurance"),
    "childcare": ("Kinderopvang", "Childcare"),
    "sports": ("Sport (niet-winstbeogende instelling)", "Sport (non-profit body)"),
    "culture": ("Culturele diensten", "Cultural services"),
    "social_care": ("Maatschappelijke dienstverlening", "Social welfare services"),
    "other": ("Andere vrijstelling (zie toelichting)", "Other exemption (see note)"),
}

# Ready-made bases for zero-rated supplies other than export and intra-community supplies.
ZERO_RATE_BASES = {
    "international_transport": ("Internationaal vervoer (tabel II, post b Wet OB 1968)",
                                "International transport (Table II, item b, Dutch VAT Act)"),
    "ship_aircraft": ("Levering/onderhoud zeeschepen of luchtvaartuigen (tabel II)",
                      "Supply or maintenance of sea vessels or aircraft (Table II)"),
    "other": ("Andere grondslag (zie toelichting)", "Other basis (see note)"),
}

PAYMENT_METHODS = ("bank_transfer", "cash", "card", "other")


@dataclass(frozen=True)
class InvoiceType:
    key: str
    number: int
    nl: str
    en: str
    group: str
    kind: str = "invoice"
    treatments: list[str] = field(default_factory=lambda: list(ALL_TREATMENTS))
    default_treatment: str = "standard"
    requires: tuple[str, ...] = ()  # supply_date | period | reference | related_invoice | line_dates
    paid_on_issue: str | None = None  # payment method recorded in full when issued
    simplified: bool = False  # the €100 simplified invoice
    full_only: bool = False
    deducts_advances: bool = False
    default_unit: str = "unit"
    columns: tuple[str, str] | None = None  # (quantity label, price label) as Dutch|English pairs
    hint_nl: str = ""
    hint_en: str = ""
    available: bool = True
    planned_reason: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        data["kind_title"] = {"nl": KINDS[self.kind][2], "en": KINDS[self.kind][3]}
        return data


HOURS = ("Uren|Hours", "Uurtarief|Hourly rate")

_T = InvoiceType
TYPES: list[InvoiceType] = [
    # 1. Standard business invoices
    _T("sales", 1, "Verkoopfactuur", "Sales invoice", "standard",
       hint_nl="De gewone factuur voor wat u verkoopt.", hint_en="The ordinary invoice for what you sell."),
    _T("purchase", 2, "Inkoopfactuur", "Purchase invoice", "standard", available=False,
       planned_reason="A received invoice is a bookkeeping record, not one you issue. Planned with a purchase ledger."),
    _T("vat_invoice", 3, "Btw-factuur", "VAT invoice", "standard", treatments=["standard"], full_only=True,
       hint_nl="Volledige factuur met btw, ook onder € 100.", hint_en="Full VAT invoice, also below €100."),
    _T("simplified", 4, "Vereenvoudigde factuur", "Simplified invoice", "standard", treatments=["standard"],
       simplified=True, hint_nl="Mag als het totaal niet hoger is dan € 100 inclusief btw.",
       hint_en="Allowed when the total is at most €100 including VAT."),
    _T("proforma", 5, "Pro-formafactuur", "Pro forma invoice", "standard", kind="proforma",
       hint_nl="Een offerte in factuurvorm. Geen factuur: er kan geen btw op worden afgetrokken.",
       hint_en="A quote in invoice form. Not an invoice: no VAT can be reclaimed on it."),
    _T("quote", 49, "Offerte", "Quote", "standard", kind="quote",
       hint_nl="Een prijsopgave. Wordt de offerte geaccepteerd, dan maakt u er met één tik een factuur van.",
       hint_en="A price offer. Once the customer accepts, turn it into an invoice in one tap."),
    _T("credit_note", 6, "Creditfactuur", "Credit note", "standard", kind="credit_note", requires=("related_invoice",),
       hint_nl="Maak een creditfactuur vanaf de factuur die u corrigeert.",
       hint_en="Create a credit note from the invoice you are correcting."),
    _T("debit_note", 7, "Debetnota", "Debit note", "standard", kind="debit_note", requires=("related_invoice",),
       hint_nl="Extra kosten bij een eerdere factuur.", hint_en="An extra charge on an earlier invoice."),
    _T("consolidated", 8, "Verzamelfactuur", "Consolidated invoice", "standard", requires=("line_dates",),
       hint_nl="Meerdere leveringen op één factuur, elk met een leverdatum.",
       hint_en="Several deliveries on one invoice, each with its delivery date."),
    _T("self_billing", 9, "Self-billing factuur", "Self-billing invoice", "standard", available=False,
       planned_reason="Issued by the customer in their own series under a written agreement. Planned."),
    _T("cash", 10, "Contantfactuur", "Cash invoice", "standard", paid_on_issue="cash",
       hint_nl="Contant betaald bij uitgifte.", hint_en="Paid in cash when issued."),
    _T("cash_register", 11, "Kasfactuur", "Cash register invoice", "standard", paid_on_issue="cash",
       hint_nl="Afgerekend aan de kassa bij uitgifte.", hint_en="Paid at the till when issued."),
    _T("card", 12, "Pinbetaling factuur", "Card payment invoice", "standard", paid_on_issue="card",
       hint_nl="Betaald met pin bij uitgifte.", hint_en="Paid by card when issued."),
    # 2. Payment and instalment invoices
    _T("advance", 13, "Voorschotfactuur", "Advance payment invoice", "payment", requires=("reference",),
       hint_nl="Btw is verschuldigd over het voorschot. Wordt later verrekend op de eindfactuur.",
       hint_en="VAT is due on the advance. Deducted later on the final invoice."),
    _T("instalment", 14, "Termijnfactuur", "Instalment invoice", "payment", requires=("reference",),
       hint_nl="Vermeld project en termijn, bijvoorbeeld 'Termijn 2 van 4'.",
       hint_en="Give the project and instalment, for example 'Instalment 2 of 4'."),
    _T("final", 15, "Eindfactuur", "Final invoice", "payment", requires=("reference",), deducts_advances=True,
       hint_nl="Het totaal van het project, min de eerdere voorschot- en termijnfacturen.",
       hint_en="The project total, minus the earlier advance and instalment invoices."),
    _T("partial", 16, "Deelfactuur", "Partial invoice", "payment", requires=("reference",),
       hint_nl="Voor een deel van een levering of opdracht.", hint_en="For part of a delivery or assignment."),
    _T("periodic", 17, "Periodieke factuur", "Periodic invoice", "payment", requires=("period",),
       hint_nl="Voor een vaste periode.", hint_en="For a fixed period."),
    _T("subscription", 18, "Abonnementsfactuur", "Subscription invoice", "payment", requires=("period",),
       hint_nl="Abonnement over een periode.", hint_en="A subscription for a period."),
    _T("hourly", 19, "Urenfactuur", "Hourly invoice", "payment", requires=("supply_date_or_period",),
       default_unit="uur", columns=HOURS, hint_nl="Gewerkte uren tegen een uurtarief.",
       hint_en="Hours worked at an hourly rate."),
    _T("retainer", 20, "Retainerfactuur", "Retainer invoice", "payment", requires=("period",),
       hint_nl="Vast bedrag voor beschikbaarheid over een periode.",
       hint_en="A fixed fee for availability over a period."),
    _T("reminder", 21, "Herinnering", "Payment reminder", "payment", available=False,
       planned_reason="Not an invoice. Planned as a reminder flow from overdue invoices."),
    _T("demand", 22, "Aanmaning", "Payment demand", "payment", available=False,
       planned_reason="Not an invoice. Planned with the reminder flow and the 14-day letter."),
    _T("interest_notice", 23, "Rente- en incassokostennota", "Interest and collection cost notice", "payment",
       available=False, planned_reason="Needs the statutory collection-cost scale and interest rates. Planned."),
    # 3. International and VAT-specific invoices
    _T("export", 24, "Exportfactuur", "Export invoice", "international", treatments=["export", "non_eu_services"],
       default_treatment="export", hint_nl="Goederen of diensten naar een klant buiten de EU.",
       hint_en="Goods or services to a customer outside the EU."),
    _T("import", 25, "Importfactuur", "Import invoice", "international", available=False,
       planned_reason="Purchase side (import VAT). Planned with purchase invoices."),
    _T("eu_goods", 26, "Intracommunautaire levering", "EU goods supply invoice", "international",
       treatments=["eu_goods"], default_treatment="eu_goods",
       hint_nl="Goederen naar een ondernemer in een ander EU-land, 0% btw.",
       hint_en="Goods to a business in another EU country, 0% VAT."),
    _T("eu_services", 27, "Intracommunautaire dienst", "EU services invoice", "international",
       treatments=["eu_services"], default_treatment="eu_services",
       hint_nl="Diensten aan een ondernemer in een ander EU-land, btw verlegd.",
       hint_en="Services to a business in another EU country, VAT reverse charged."),
    _T("reverse_charge", 28, "Btw-verlegd factuur", "Reverse charge invoice", "international",
       treatments=["reverse_charge_domestic"], default_treatment="reverse_charge_domestic",
       hint_nl="Btw verlegd naar de Nederlandse afnemer, bijvoorbeeld bij onderaanneming in de bouw.",
       hint_en="VAT shifted to the Dutch customer, for example subcontracting in construction."),
    _T("zero_rate", 29, "0%-btw factuur", "Zero-rated VAT invoice", "international", treatments=["zero_rated"],
       default_treatment="zero_rated", hint_nl="Alleen als het 0%-tarief echt van toepassing is; vermeld de grondslag.",
       hint_en="Only when the 0% rate really applies; state the legal basis."),
    _T("exempt", 30, "Btw-vrijgestelde factuur", "VAT-exempt invoice", "international", treatments=["exempt"],
       default_treatment="exempt", hint_nl="Voor vrijgestelde prestaties; kies de vrijstelling.",
       hint_en="For exempt supplies; choose the exemption."),
    _T("kor", 31, "KOR-factuur", "Small business scheme invoice", "international", treatments=["kor"],
       default_treatment="kor", hint_nl="U gebruikt de kleineondernemersregeling: geen btw op de factuur.",
       hint_en="You use the small business scheme: no VAT on the invoice."),
    _T("foreign_vat", 32, "Buitenlandse btw-factuur", "Foreign VAT invoice", "international", available=False,
       planned_reason="Needs the other country's VAT rates and your registration there. Planned."),
    _T("oss", 33, "OSS/IOSS-factuur", "OSS/IOSS invoice", "international", available=False,
       planned_reason="Needs destination-country VAT rates and the OSS return. Planned."),
    _T("icp", 34, "ICP-factuur", "ICP invoice", "international", treatments=["eu_goods", "eu_services"],
       default_treatment="eu_goods", hint_nl="Goederen of diensten aan een EU-ondernemer; komt in de opgaaf ICP.",
       hint_en="Goods or services to an EU business; goes on the ICP return."),
    # 4. Industry invoices
    _T("service", 35, "Dienstverleningsfactuur", "Service invoice", "industry", requires=("supply_date_or_period",)),
    _T("commercial", 36, "Handelsfactuur", "Commercial invoice", "industry", available=False,
       planned_reason="For customs it needs HS codes, origin, weights and Incoterms. Planned."),
    _T("hospitality", 37, "Horecafactuur", "Hospitality invoice", "industry",
       hint_nl="Eten en alcoholvrije drank meestal 9%, alcohol 21%. Kies per regel.",
       hint_en="Food and soft drinks are usually 9%, alcohol 21%. Choose per line."),
    _T("restaurant", 38, "Restaurantfactuur", "Restaurant invoice", "industry",
       hint_nl="Eten meestal 9%, alcohol 21%. Kies per regel.", hint_en="Food usually 9%, alcohol 21%. Choose per line."),
    _T("construction", 39, "Bouwfactuur", "Construction invoice", "industry", requires=("reference",),
       treatments=["standard", "reverse_charge_domestic"],
       hint_nl="Bij onderaanneming is de btw meestal verlegd.", hint_en="When subcontracting, VAT is usually reverse charged."),
    _T("contractor", 40, "Aannemersfactuur", "Contractor invoice", "industry", requires=("reference",),
       treatments=["standard", "reverse_charge_domestic"]),
    _T("transport", 41, "Transportfactuur", "Transport invoice", "industry", requires=("supply_date_or_period",),
       treatments=["standard", "zero_rated", "eu_services", "non_eu_services", "reverse_charge_domestic"],
       hint_nl="Internationaal goederenvervoer kan onder 0% vallen; kies dan de grondslag.",
       hint_en="International goods transport may be zero-rated; then choose the basis."),
    _T("freelance", 42, "Freelancefactuur", "Freelancer invoice", "industry", requires=("supply_date_or_period",),
       default_unit="uur", columns=HOURS),
    _T("consultancy", 43, "Consultancyfactuur", "Consultancy invoice", "industry", requires=("supply_date_or_period",),
       default_unit="uur", columns=HOURS),
    _T("rental", 44, "Huurfactuur", "Rental invoice", "industry", requires=("period",),
       treatments=["standard", "exempt", "kor"],
       hint_nl="Verhuur van woonruimte is vrijgesteld; bedrijfsruimte kan belast zijn als dat is gekozen.",
       hint_en="Letting homes is exempt; business premises can be taxed when opted for."),
    _T("maintenance", 45, "Onderhoudsfactuur", "Maintenance invoice", "industry", requires=("supply_date_or_period",)),
    _T("repair", 46, "Reparatiefactuur", "Repair invoice", "industry", requires=("supply_date_or_period",)),
    _T("delivery", 47, "Leveringsfactuur", "Delivery invoice", "industry", requires=("supply_date",)),
    _T("project", 48, "Projectfactuur", "Project invoice", "industry", requires=("reference",)),
]

BY_KEY = {t.key: t for t in TYPES}
GROUPS = {"standard": ("Standaard", "Standard business invoices"),
          "payment": ("Betaling en termijnen", "Payment and instalment invoices"),
          "international": ("Internationaal en btw", "International and VAT-specific"),
          "industry": ("Branche", "Industry invoices")}


def get_type(key: str | None) -> InvoiceType:
    return BY_KEY.get(key or "sales") or BY_KEY["sales"]


def catalog() -> dict:
    return {
        "groups": [{"key": k, "nl": v[0], "en": v[1]} for k, v in GROUPS.items()],
        "types": [t.to_dict() for t in TYPES],
        "treatments": [{"key": k, "nl": v["nl"], "en": v["en"], "charges_vat": v["charges_vat"]}
                       for k, v in TREATMENTS.items()],
        "vat_codes": [{"key": k, "nl": v[0], "en": v[1]} for k, v in VAT_CODE_LABELS.items()],
        "exemption_bases": [{"key": k, "nl": v[0], "en": v[1]} for k, v in EXEMPTION_BASES.items()],
        "zero_rate_bases": [{"key": k, "nl": v[0], "en": v[1]} for k, v in ZERO_RATE_BASES.items()],
        "payment_methods": list(PAYMENT_METHODS),
        "legal_forms": LEGAL_FORMS,
    }


LEGAL_FORMS = [
    {"key": "zzp", "nl": "Zzp (eenmanszaak zonder personeel)", "en": "Self-employed (zzp)"},
    {"key": "eenmanszaak", "nl": "Eenmanszaak", "en": "Sole proprietorship"},
    {"key": "vof", "nl": "Vennootschap onder firma (vof)", "en": "General partnership (vof)"},
    {"key": "maatschap", "nl": "Maatschap", "en": "Professional partnership"},
    {"key": "cv", "nl": "Commanditaire vennootschap (cv)", "en": "Limited partnership (cv)"},
    {"key": "bv", "nl": "Besloten vennootschap (bv)", "en": "Private limited company (bv)"},
    {"key": "nv", "nl": "Naamloze vennootschap (nv)", "en": "Public limited company (nv)"},
    {"key": "stichting", "nl": "Stichting", "en": "Foundation"},
    {"key": "vereniging", "nl": "Vereniging", "en": "Association"},
    {"key": "cooperatie", "nl": "Coöperatie", "en": "Cooperative"},
    {"key": "foreign", "nl": "Buitenlandse onderneming", "en": "Foreign business"},
    {"key": "other", "nl": "Andere rechtsvorm", "en": "Other legal form"},
]
# Legal entities have an RSIN; sole traders and partnerships don't need one on invoices.
LEGAL_ENTITIES = {"bv", "nv", "stichting", "vereniging", "cooperatie"}
