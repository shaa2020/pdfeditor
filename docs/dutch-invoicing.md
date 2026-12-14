# Dutch invoicing: invoice types, VAT and compliance

This describes how DocuFlow handles invoicing in the Netherlands: which invoice types exist, what each one does
differently, how VAT is calculated, and what is checked before an invoice is issued. It also lists what is
planned and not built yet, so nothing in the app pretends to do more than it does.

The rules come from the Belastingdienst, KVK and RVO pages listed under [Sources](#sources). Rules change: check
them again before relying on them, and ask an accountant about your own situation. The app never decides on its
own that a supply qualifies for 0%, an exemption or reverse charge; the user chooses, and the app checks that the
invoice then contains what that choice requires.

## How the types are built

Many of the 48 names in the request describe the same legal document used in a different situation. A *Huurfactuur*
and a *Consultancyfactuur* are both ordinary invoices; what differs is the VAT treatment, which fields are
required and which wording is printed. So every type is a **preset** of:

| Part | What it decides |
| --- | --- |
| Document kind | `invoice`, `credit_note`, `debit_note` or `proforma`. Sets the number series and whether it is a legal invoice. |
| VAT treatment | One of the treatments below. Some types fix it, others let the user choose from an allowed list. |
| Required fields | Supply date, period, reference, linked invoice, payment method, exemption basis. |
| Wording | The legal text printed on the document. |
| Layout | Column names (for example *Uren* and *Uurtarief* on an hourly invoice). |

The catalogue is in `backend/app/services/nl_invoicing/types.py`. Types marked *planned* are not offered in the app.

### Document kinds and number series

Each business has its own series per kind and year. Numbers are given when the document is issued, never to drafts.

| Kind | Number | Legal invoice | Notes |
| --- | --- | --- | --- |
| Invoice | `INV-2026-0001` | Yes | All invoice types share one unbroken series. |
| Credit note | `CN-2026-0001` | Yes | Refers to the invoice it corrects; amounts are negative. |
| Debit note | `DN-2026-0001` | Yes | Extra charge on an earlier invoice, which it refers to. |
| Pro forma | `PRO-2026-0001` | **No** | Printed with "Dit is geen factuur". No VAT can be reclaimed on it, no payments are recorded on it, and it is left out of revenue. It can be turned into an invoice. |

### VAT treatments

| Treatment | VAT on the invoice | Printed wording | Checked |
| --- | --- | --- | --- |
| Standard (NL) | 21%, 9%, 0% or exempt per line; several rates on one invoice | — | Rates are 21, 9 or 0; a 0% line gives a warning to check that it applies |
| Domestic reverse charge | none | "Btw verlegd" | Customer's btw-id present and Dutch |
| EU services (B2B) | none | "Btw verlegd" / "VAT reverse charged" | Customer in another EU country with a VAT number of that country |
| Intra-community supply of goods | 0% | "Intracommunautaire levering, art. 138 lid 1 Richtlijn 2006/112/EG" | As above; listed for the ICP return |
| Export of goods outside the EU | 0% | "Export, 0% btw (uitvoer buiten de EU)" | Customer outside the EU; warning to keep proof of export |
| Services to a business outside the EU | none | "Btw niet van toepassing; dienst verricht buiten Nederland" | Customer outside the EU and a business |
| Zero-rated (other) | 0% | The legal basis the user enters | Basis required |
| Exempt | none | "Vrijgesteld van btw (art. 11 Wet OB 1968)" plus the basis the user chooses | Basis required |
| Small business scheme (KOR) | none | "Factuur vrijgesteld van OB o.g.v. artikel 25 Wet OB" | The business must be registered for the KOR |

Amounts: each line is quantity × unit price, minus its discount, rounded to cents. VAT is calculated per line and
shown per rate on the invoice. Invoices in another currency must also show the VAT in euro, so they ask for the
exchange rate.

## What is checked before issuing

Errors block issuing; warnings are shown and can be accepted.

Errors:
- Supplier: name, full address, country, btw-id (valid format), KVK number for Dutch businesses.
- Customer: name and address (except on a simplified invoice), btw-id where the treatment needs it, and a country
  that fits the treatment.
- Invoice date, at least one line, a description on every line.
- A supply date or period where the type needs one, a reference where it needs one, an exemption or zero-rate
  basis where the treatment needs one.
- Simplified invoice: total at most €100 including VAT, and not with reverse charge or intra-community supplies.
- Credit note: linked to an issued invoice of the same customer and business, negative total, not more than what
  is left to credit.
- KOR treatment while the business is not registered for the KOR.
- Foreign currency with VAT and no exchange rate.

Warnings:
- 0% on a standard line; standard VAT while the business uses the KOR.
- Sales of services to consumers in other EU countries (may need OSS).
- No IBAN or payment instructions on an unpaid invoice.
- Payment term longer than 60 days.
- Issued after the 15th of the month after the supply.
- No supply date given (needed when it differs from the invoice date).

## Types

Available now:

| # | Type | Kind | VAT treatment | Extra |
| --- | --- | --- | --- | --- |
| 1 | Verkoopfactuur | invoice | any | — |
| 3 | Btw-factuur | invoice | standard | always the full invoice, never simplified |
| 4 | Vereenvoudigde factuur | invoice | standard | ≤ €100 incl. VAT; fewer customer details required |
| 5 | Pro-formafactuur | proforma | any | not a legal invoice; can be turned into one |
| 6 | Creditfactuur | credit note | from the invoice | made from an issued invoice |
| 7 | Debetnota | debit note | any | refers to an earlier invoice |
| 8 | Verzamelfactuur | invoice | any | a supply date per line |
| 10 | Contantfactuur | invoice | standard | paid in cash when issued |
| 11 | Kasfactuur | invoice | standard | paid at the till when issued |
| 12 | Pinbetaling factuur | invoice | standard | paid by card when issued |
| 13 | Voorschotfactuur | invoice | any | VAT is due on the advance; reference required |
| 14 | Termijnfactuur | invoice | any | reference (project and instalment) required |
| 15 | Eindfactuur | invoice | any | deducts earlier advance and instalment invoices |
| 16 | Deelfactuur | invoice | any | reference required |
| 17 | Periodieke factuur | invoice | any | period required |
| 18 | Abonnementsfactuur | invoice | any | period required |
| 19 | Urenfactuur | invoice | any | hours and hourly rate; period or date required |
| 20 | Retainerfactuur | invoice | any | period required |
| 24 | Exportfactuur | invoice | export / non-EU services | |
| 26 | Intracommunautaire levering | invoice | EU goods | |
| 27 | Intracommunautaire dienst | invoice | EU services | |
| 28 | Btw-verlegd factuur | invoice | domestic reverse charge | |
| 29 | 0%-btw factuur | invoice | zero-rated (basis required) | |
| 30 | Btw-vrijgestelde factuur | invoice | exempt (basis required) | |
| 31 | KOR-factuur | invoice | KOR | |
| 34 | ICP-factuur | invoice | EU goods or EU services | |
| 35–48 | Dienstverlening, Horeca, Restaurant, Bouw, Aannemer, Transport, Freelance, Consultancy, Huur, Onderhoud, Reparatie, Levering, Project | invoice | standard, plus what fits the trade (domestic reverse charge for construction subcontracting, exempt for residential rent, zero-rated for international transport) | trade-specific columns and required fields |

Planned, not offered yet:

| # | Type | Why not yet |
| --- | --- | --- |
| 2 | Inkoopfactuur | A received invoice is a bookkeeping record, not something you issue. Needs a purchase ledger (upload, OCR, approve, VAT to reclaim). |
| 9 | Self-billing | The customer issues it in their own series under a written agreement; needs supplier records and an agreement per supplier. |
| 21–23 | Herinnering, Aanmaning, Rente- en incassokostennota | Not invoices. Need a reminder flow from overdue invoices and the statutory collection-cost scale (WIK) and interest rates. |
| 25 | Importfactuur | Purchase side (import VAT, article 23 licence). |
| 32 | Buitenlandse btw-factuur | Needs the other country's VAT rates and registration. |
| 33 | OSS/IOSS | Needs destination-country rates and the OSS return. |
| 36 | Handelsfactuur | For customs it needs HS codes, origin, weights and Incoterms. |

## Phases

1. **Now:** types above, VAT engine, compliance check, number series, credit and debit notes, pro forma to
   invoice, duplicates, final invoice deductions, Dutch and English PDF with VAT per rate and legal wording,
   business legal form, RSIN and KOR.
2. Reminders and demands with statutory collection costs, recurring subscription invoices, purchase invoices,
   dashboard filters and VAT totals per rate and period.
3. Structured exports: UBL 2.1 and Peppol BIS Billing 3.0 (validated against the official rules), CSV and Excel.
   Sending through Peppol needs an access-point provider; it is not claimed until one is connected and tested.
4. Templates (modern, minimalist, corporate, …), logo and signature, attachments, more languages.
5. Bulk invoice generation; PDF merge, split, rotate and compress for uploaded documents.

## Sources

- Belastingdienst: [Facturen maken](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/administratie_bijhouden/facturen_maken),
  [U maakt gebruik van de verleggingsregeling](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/administratie_bijhouden/facturen_maken/factuureisen/aangepaste_regels_facturen/u_maakt_gebruik_van_de_verleggingsregeling),
  [Hoe werkt btw verleggen?](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/btw_berekenen_aan_uw_klanten/waarover_btw_berekenen/verleggingsregeling/hoe_werkt_btw_verleggen),
  [Extra factuureisen bij goederen](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/zakendoen_met_het_buitenland/goederen_en_diensten_naar_andere_eu_landen/factureren/extra_factuureisen_bij_goederen),
  [Btw bij export buiten de EU](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/zakendoen_met_het_buitenland/zakendoen_buiten_de_eu/btw_berekenen/btw_berekenen_bij_export_van_goederen_naar_niet_eu_landen/btw_berekenen_bij_het_uitvoeren_naar_niet_eu_landen),
  [Uitgaande facturen administreren](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/btw/administratie_bijhouden/wat_administreert_u_voor_de_btw/uitgaande_facturen_administreren),
  [Toelichting verzoek teruggaaf btw (vereenvoudigde factuur tot € 100)](https://download.belastingdienst.nl/belastingdienst/docs/toelichting_verzoek_teruggaaf_btw_andere_eu_ob4091t21fd.pdf).
- KVK: [Een factuur maken](https://www.kvk.nl/starten/een-factuur-maken-in-4-stappen/),
  [Kleineondernemersregeling](https://www.kvk.nl/advies-en-informatie/wetten-en-regels/kleineondernemersregeling-gebruiken/).
- RVO: [Btw en intracommunautaire levering](https://www.rvo.nl/onderwerpen/eu-wetgeving/btw-en-intracommunautaire-levering).
- EU VAT Directive 2006/112/EC, articles 219 (documents amending an invoice), 226 (invoice details) and 230 (VAT in
  the national currency).
