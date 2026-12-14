"use client";

import Link from "next/link";
import { cloneElement, isValidElement, useEffect, useId, useMemo, useState } from "react";
import { FileText, Plus, Trash2 } from "lucide-react";
import { ErrorBox, Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import { invoiceTotals, lineAmounts } from "@/lib/invoice-math";
import { columnLabel, PAYMENT_LABEL, useCatalog, type InvoiceTypeDef } from "@/lib/invoicing";
import type { Company } from "@/lib/types";

const DUTCH_SPEAKING = new Set(["nl", "be", "sr", "netherlands", "the netherlands", "nederland", "belgium", "belgië", "belgie", "suriname"]);
/** True for the Netherlands, Belgium and Suriname, and when the country isn't known. */
function speaksDutch(country: string | null | undefined) {
  return !country?.trim() || DUTCH_SPEAKING.has(country.trim().toLowerCase());
}

type Customer = { id: string; name: string; legal_name: string | null; country: string | null; is_business: boolean; is_archived: boolean };
type Product = { id: string; name: string; description: string | null; unit: string; unit_price: string; tax_rate: string; currency: string };
type PriorInvoice = { id: string; invoice_number: string | null; invoice_type: string; status: string; invoice_date: string; total: string; currency: string; type?: { en: string } };

export type FormLine = {
  key: string; product_id: string; description: string; quantity: string; unit: string; unit_price: string;
  tax_rate: string; vat_code: string; discount_percent: string; supply_date: string;
};

/** What the edit page passes in: the draft as the API returns it. */
export type DraftInvoice = {
  id: string; status: string; company_id: string; customer_id: string; invoice_type: string; document_kind: string;
  vat_treatment: string; vat_basis: string | null; vat_note: string | null; language: "nl" | "en";
  invoice_date: string; due_date: string; supply_date: string | null; period_start: string | null; period_end: string | null;
  reference: string | null; payment_method: string | null; currency: string; eur_rate: string | null;
  notes: string | null; terms: string | null; related_invoice: { invoice_number: string | null } | null;
  lines: { product_id: string | null; description: string; quantity: string; unit: string; unit_price: string; tax_rate: string;
    vat_code: string; discount_percent: string; supply_date: string | null }[];
};

const today = () => new Date().toISOString().slice(0, 10);
function plusDays(date: string, days: number) {
  const d = new Date(`${date}T12:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}
const codeForRate = (rate: string) => {
  const n = Number(rate);
  return n === 21 ? "21" : n === 9 ? "9" : n === 0 ? "0" : "custom";
};
const newLine = (unit = "unit", vat = "21"): FormLine => ({
  key: crypto.randomUUID(), product_id: "", description: "", quantity: "1", unit, unit_price: "0",
  tax_rate: vat === "9" ? "9" : vat === "21" ? "21" : "0", vat_code: vat, discount_percent: "0", supply_date: "",
});

/** A labelled control; the hint is linked as its description, not part of its name. */
function Field({ label, hint, children, className }: { label: string; hint?: React.ReactNode; children: React.ReactElement<{ id?: string; "aria-describedby"?: string }>; className?: string }) {
  const id = useId();
  const control = isValidElement(children) ? cloneElement(children, { id, "aria-describedby": hint ? `${id}-hint` : undefined }) : children;
  return <div className={`grid content-start gap-1.5 text-sm font-medium ${className ?? ""}`}>
    <label htmlFor={id}>{label}</label>{control}
    {hint && <span id={`${id}-hint`} className="text-xs font-normal leading-relaxed text-muted-foreground">{hint}</span>}</div>;
}

export function InvoiceForm({ draft, onSaved, initialType }: { draft?: DraftInvoice; onSaved: (id: string) => void; initialType?: string }) {
  const editing = !!draft;
  const { catalog, error: catalogError } = useCatalog();
  const { data: companies } = useFetch<Company[]>("/companies");
  const [companyId, setCompanyId] = useState(draft?.company_id ?? "");
  const [customerId, setCustomerId] = useState(draft?.customer_id ?? "");
  const [typeKey, setTypeKey] = useState(draft?.invoice_type ?? initialType ?? "sales");
  const [treatment, setTreatment] = useState(draft?.vat_treatment ?? "standard");
  const [vatBasis, setVatBasis] = useState(draft?.vat_basis ?? "");
  const [vatNote, setVatNote] = useState(draft?.vat_note ?? "");
  const [language, setLanguage] = useState<"nl" | "en">(draft?.language ?? "nl");
  const [invoiceDate, setInvoiceDate] = useState(draft?.invoice_date ?? today());
  const [dueDate, setDueDate] = useState(draft?.due_date ?? plusDays(today(), 30));
  const [supplyDate, setSupplyDate] = useState(draft?.supply_date ?? "");
  const [periodStart, setPeriodStart] = useState(draft?.period_start ?? "");
  const [periodEnd, setPeriodEnd] = useState(draft?.period_end ?? "");
  const [reference, setReference] = useState(draft?.reference ?? "");
  const [paymentMethod, setPaymentMethod] = useState(draft?.payment_method ?? "bank_transfer");
  const [currency, setCurrency] = useState(draft?.currency ?? "EUR");
  const [eurRate, setEurRate] = useState(draft?.eur_rate ?? "");
  const [notes, setNotes] = useState(draft?.notes ?? "");
  const [terms, setTerms] = useState(draft?.terms ?? "");
  const [deductIds, setDeductIds] = useState<string[]>([]);
  const [lines, setLines] = useState<FormLine[]>(() => draft
    ? draft.lines.map((l) => ({ key: crypto.randomUUID(), product_id: l.product_id ?? "", description: l.description,
      quantity: l.quantity, unit: l.unit, unit_price: l.unit_price, tax_rate: l.tax_rate,
      // Under a treatment without VAT the stored code is the treatment; keep the rate for switching back.
      vat_code: ["21", "9", "0", "exempt", "custom"].includes(l.vat_code) ? l.vat_code : codeForRate(l.tax_rate),
      discount_percent: l.discount_percent, supply_date: l.supply_date ?? "" }))
    : [newLine()]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [touchedTreatment, setTouchedTreatment] = useState(editing);

  const company = companies?.find((x) => x.id === companyId);
  const { data: customers } = useFetch<Customer[]>(companyId ? `/invoice-customers?company_id=${encodeURIComponent(companyId)}&include_archived=${editing}` : null);
  const { data: products } = useFetch<Product[]>(companyId ? `/products?company_id=${encodeURIComponent(companyId)}` : null);
  const customer = customers?.find((x) => x.id === customerId);

  const types = catalog?.types ?? [];
  const itype: InvoiceTypeDef | undefined = types.find((t) => t.key === typeKey);
  const isCredit = itype?.kind === "credit_note";
  const treatmentInfo = catalog?.treatments.find((t) => t.key === treatment);
  const chargesVat = treatmentInfo?.charges_vat ?? true;
  const requires = new Set(itype?.requires ?? []);
  const [qtyPair, pricePair] = itype?.columns ?? [];

  useEffect(() => {
    if (!companyId && companies?.length) setCompanyId(companies[0].id);
  }, [companyId, companies]);
  // New invoices: Dutch-speaking customers get the business's language, everyone abroad gets English.
  useEffect(() => {
    if (editing || !company) return;
    const home = company.invoice_language ?? "nl";
    setLanguage(customer && !speaksDutch(customer.country) ? "en" : home);
  }, [editing, company, customer]);
  useEffect(() => {
    if (customerId && customers && !customers.some((x) => x.id === customerId)) setCustomerId("");
  }, [customerId, customers]);

  // Keep the treatment valid for the chosen type; a KOR business starts on the KOR treatment.
  useEffect(() => {
    if (!itype) return;
    const wanted = company?.kor_enabled && itype.treatments.includes("kor") ? "kor" : itype.default_treatment;
    if (!itype.treatments.includes(treatment) || (!touchedTreatment && treatment !== wanted)) setTreatment(wanted);
  }, [itype, treatment, touchedTreatment, company?.kor_enabled]);

  const prior = useFetch<PriorInvoice[]>(!editing && itype?.deducts_advances && customerId
    ? `/invoices?customer_id=${encodeURIComponent(customerId)}&document_kind=invoice` : null);
  const deductible = (prior.data ?? []).filter((x) => !["draft", "void"].includes(x.status) && x.currency === currency);

  const totals = useMemo(() => invoiceTotals(lines, currency, chargesVat, treatment), [lines, currency, chargesVat, treatment]);
  const fmt = (n: number) => {
    try { return new Intl.NumberFormat("nl-NL", { style: "currency", currency }).format(n); }
    catch { return `${n.toFixed(2)} ${currency}`; }
  };
  const vatLabel = (code: string, rate: number) =>
    code === "exempt" ? "Exempt" : code === "custom" ? `${rate}% (old rate)` : `${code}%`;

  function chooseType(key: string) {
    setTypeKey(key);
    const t = types.find((x) => x.key === key);
    if (t && t.default_unit !== "unit") setLines((rows) => rows.map((r) => r.unit === "unit" ? { ...r, unit: t.default_unit } : r));
  }
  function updateLine(key: string, patch: Partial<FormLine>) {
    setLines((rows) => rows.map((r) => r.key === key ? { ...r, ...patch } : r));
  }
  function chooseProduct(key: string, productId: string) {
    const p = products?.find((x) => x.id === productId);
    if (!p) { updateLine(key, { product_id: "" }); return; }
    const code = codeForRate(p.tax_rate);
    updateLine(key, { product_id: p.id, description: p.description || p.name, unit: p.unit,
      unit_price: isCredit ? String(-Math.abs(Number(p.unit_price))) : p.unit_price, tax_rate: p.tax_rate,
      vat_code: code });
    if (!lines.some((l) => l.product_id)) setCurrency(p.currency);
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (!companyId || !customerId) { setError("Choose a business and a customer first."); return; }
    if (lines.some((l) => !l.description.trim())) { setError("Add a description to every line."); return; }
    setSaving(true);
    const body = {
      customer_id: customerId, invoice_date: invoiceDate, due_date: dueDate, currency: currency.toUpperCase(),
      notes: notes || null, terms: terms || null, invoice_type: typeKey, vat_treatment: treatment,
      vat_basis: ["exempt", "zero_rated"].includes(treatment) ? vatBasis || null : null, vat_note: vatNote || null,
      language, supply_date: supplyDate || null, period_start: periodStart || null, period_end: periodEnd || null,
      reference: reference || null, payment_method: itype?.paid_on_issue ? null : paymentMethod,
      eur_rate: currency.toUpperCase() !== "EUR" && eurRate ? eurRate : null,
      lines: lines.map((l) => ({
        product_id: l.product_id || null, description: l.description, quantity: l.quantity, unit: l.unit || "unit",
        unit_price: l.unit_price, discount_percent: l.discount_percent || "0", supply_date: l.supply_date || null,
        // An old custom rate is sent as a rate; the server keeps it as "custom".
        vat_code: l.vat_code === "custom" ? null : l.vat_code,
        tax_rate: l.vat_code === "custom" ? l.tax_rate : l.vat_code === "exempt" ? "0" : l.vat_code,
      })),
    };
    try {
      const saved = editing
        ? await api.put<{ id: string }>(`/invoices/${draft.id}`, body)
        : await api.post<{ id: string }>("/invoices", { ...body, company_id: companyId, deduct_invoice_ids: deductIds });
      onSaved(saved.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save this draft.");
      setSaving(false);
    }
  }

  if (catalogError) return <ErrorBox message={catalogError} />;
  if (companies && !companies.length) return <Card><CardContent className="p-6 text-center">
    <p className="font-medium">Add a business before creating an invoice</p>
    <Button className="mt-4" asChild><Link href="/companies?new=1">Add business</Link></Button>
  </CardContent></Card>;

  const groups = catalog?.groups ?? [];
  const selectable = types.filter((t) => t.available && (t.kind !== "credit_note" || isCredit));

  return <form onSubmit={save} className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.65fr)]">
    <div className="space-y-5">
      {error && <ErrorBox message={error} />}
      <Card><CardHeader><CardTitle>Type and VAT</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
        <Field label="Invoice type" className="sm:col-span-2" hint={itype ? <>{itype.hint_en}{isCredit && draft?.related_invoice ? ` Corrects ${draft.related_invoice.invoice_number}.` : ""}</> : null}>
          <NativeSelect value={typeKey} onChange={(e) => chooseType(e.target.value)} disabled={isCredit || !catalog}>
            {groups.map((g) => <optgroup key={g.key} label={g.en}>
              {selectable.filter((t) => t.group === g.key).map((t) => <option key={t.key} value={t.key}>{t.en} · {t.nl}</option>)}
            </optgroup>)}
          </NativeSelect>
        </Field>
        <Field label="VAT treatment" hint={treatment === "kor" && !company?.kor_enabled ? "This business is not marked as KOR-registered." : undefined}>
          <NativeSelect value={treatment} onChange={(e) => { setTouchedTreatment(true); setTreatment(e.target.value); }}>
            {(itype?.treatments ?? ["standard"]).map((k) => <option key={k} value={k}>{catalog?.treatments.find((t) => t.key === k)?.en ?? k}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Invoice language" hint="Chosen from the customer’s country: Dutch at home, English abroad. Change it any time.">
          <NativeSelect value={language} onChange={(e) => setLanguage(e.target.value as "nl" | "en")}>
            <option value="nl">Dutch</option><option value="en">English</option>
          </NativeSelect>
        </Field>
        {treatment === "exempt" && <Field label="Exemption" hint="The legal basis is printed on the invoice.">
          <NativeSelect value={vatBasis} onChange={(e) => setVatBasis(e.target.value)} required>
            <option value="">Choose the exemption</option>
            {catalog?.exemption_bases.map((b) => <option key={b.key} value={b.key}>{b.en}</option>)}
          </NativeSelect>
        </Field>}
        {treatment === "zero_rated" && <Field label="Zero-rate basis" hint="The legal basis is printed on the invoice.">
          <NativeSelect value={vatBasis} onChange={(e) => setVatBasis(e.target.value)} required>
            <option value="">Choose the basis</option>
            {catalog?.zero_rate_bases.map((b) => <option key={b.key} value={b.key}>{b.en}</option>)}
          </NativeSelect>
        </Field>}
        {(!chargesVat || vatBasis === "other") && <Field label="VAT note on the invoice" className={["exempt", "zero_rated"].includes(treatment) ? "" : "sm:col-span-2"}
          hint="Optional. Printed under the standard wording, for example the article that applies.">
          <Input value={vatNote} onChange={(e) => setVatNote(e.target.value)} maxLength={1000} />
        </Field>}
        {customer && !customer.is_business && ["reverse_charge_domestic", "eu_services", "eu_goods"].includes(treatment) &&
          <Notice variant="warning" className="sm:col-span-2">Reverse charge and intra-community supplies only apply to business customers. This customer is marked as a consumer.</Notice>}
      </CardContent></Card>

      <Card><CardHeader><CardTitle>Customer and dates</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
        <Field label="Business">
          <NativeSelect value={companyId} onChange={(e) => setCompanyId(e.target.value)} disabled={editing} required>
            {companies?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Customer" hint={companyId ? <Link className="tap text-primary hover:underline" href={`/customers?company_id=${encodeURIComponent(companyId)}`}>Manage customers</Link> : null}>
          <NativeSelect value={customerId} onChange={(e) => setCustomerId(e.target.value)} required disabled={!customers?.length || (editing && isCredit)}>
            <option value="">{customers?.length ? "Choose a customer" : "Add a customer first"}</option>
            {customers?.filter((x) => !x.is_archived || x.id === customerId).map((x) => <option key={x.id} value={x.id}>{x.legal_name || x.name}{x.is_business ? "" : " (consumer)"}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Invoice date"><Input type="date" value={invoiceDate} onChange={(e) => setInvoiceDate(e.target.value)} required /></Field>
        <Field label={isCredit ? "Settle by" : itype?.kind === "quote" ? "Valid until" : "Due date"}><Input type="date" min={invoiceDate} value={dueDate} onChange={(e) => setDueDate(e.target.value)} required /></Field>
        {!requires.has("period") && <Field label={requires.has("supply_date") || requires.has("supply_date_or_period") ? "Delivery date (required)" : "Delivery date"}
          hint={requires.has("supply_date_or_period") ? "Or fill in a period below." : "When the goods or services were supplied, if not the invoice date."}>
          <Input type="date" value={supplyDate} onChange={(e) => setSupplyDate(e.target.value)} required={requires.has("supply_date")} />
        </Field>}
        <Field label={requires.has("reference") ? "Reference (required)" : "Reference"} hint="Order, contract or project number.">
          <Input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={200} required={requires.has("reference")} />
        </Field>
        {(requires.has("period") || requires.has("supply_date_or_period") || periodStart || periodEnd) && <>
          <Field label={requires.has("period") ? "Period from (required)" : "Period from"}><Input type="date" value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} required={requires.has("period")} /></Field>
          <Field label={requires.has("period") ? "Period to (required)" : "Period to"}><Input type="date" min={periodStart || undefined} value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} required={requires.has("period")} /></Field>
        </>}
        <Field label="Currency" hint="Three-letter code, for example EUR or USD.">
          <Input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} maxLength={3} minLength={3} pattern="[A-Z]{3}" required />
        </Field>
        {currency !== "EUR" && currency.length === 3 && <Field label={`Euro rate (1 ${currency} = … EUR)`} hint="Dutch invoices in another currency must show the VAT in euro.">
          <Input type="number" min="0.00000001" step="0.00000001" value={eurRate} onChange={(e) => setEurRate(e.target.value)} required={chargesVat} />
        </Field>}
        {!isCredit && (itype?.paid_on_issue
          ? <Notice className="sm:col-span-2">Recorded as paid in full by {PAYMENT_LABEL[itype.paid_on_issue]?.toLowerCase()} when you issue it.</Notice>
          : <Field label="Payment method">
            <NativeSelect value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}>
              {(catalog?.payment_methods ?? ["bank_transfer"]).map((m) => <option key={m} value={m}>{PAYMENT_LABEL[m] ?? m}</option>)}
            </NativeSelect>
          </Field>)}
      </CardContent></Card>

      {itype?.deducts_advances && !editing && <Card><CardHeader><CardTitle>Deduct earlier invoices</CardTitle></CardHeader><CardContent className="space-y-2 text-sm">
        <p className="text-muted-foreground">Advance, instalment and partial invoices you tick are taken off this final invoice as negative lines, per VAT rate.</p>
        {!customerId ? <p className="text-muted-foreground">Choose a customer first.</p>
          : !deductible.length ? <p className="text-muted-foreground">This customer has no issued invoices in {currency} to deduct.</p>
          : deductible.map((x) => <label key={x.id} className="flex items-center gap-2.5 rounded-lg border px-3 py-2">
            <input type="checkbox" className="h-4 w-4" checked={deductIds.includes(x.id)}
              onChange={(e) => setDeductIds((ids) => e.target.checked ? [...ids, x.id] : ids.filter((i) => i !== x.id))} />
            <span className="flex-1">{x.invoice_number} · {x.type?.en ?? x.invoice_type} · {x.invoice_date}</span>
            <span className="font-medium">{fmt(Number(x.total))}</span>
          </label>)}
      </CardContent></Card>}

      <Card><CardHeader className="flex-row items-center justify-between"><CardTitle>Lines</CardTitle>
        <Button type="button" size="sm" variant="outline" onClick={() => setLines((rows) => [...rows, newLine(itype?.default_unit, rows.at(-1)?.vat_code ?? "21")])}><Plus /> Add line</Button>
      </CardHeader><CardContent className="space-y-4">
        {isCredit && <p className="text-xs text-muted-foreground">Credit note lines are negative. Lower the quantities or remove lines to credit only part of the invoice.</p>}
        {lines.map((line, index) => {
          const a = lineAmounts(line, currency, chargesVat, treatment);
          return <div key={line.key} className="rounded-xl border p-3 sm:p-4">
            <div className="mb-3 flex items-center justify-between"><span className="text-xs font-semibold text-muted-foreground">Line {index + 1}</span>
              {lines.length > 1 && <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove line ${index + 1}`} onClick={() => setLines((rows) => rows.filter((x) => x.key !== line.key))}><Trash2 /></Button>}
            </div>
            {products?.length ? <NativeSelect className="mb-3" aria-label="Saved product" value={line.product_id} onChange={(e) => chooseProduct(line.key, e.target.value)}>
              <option value="">Custom item</option>{products.filter((x) => x.currency === currency).map((x) => <option key={x.id} value={x.id}>{x.name} · {fmt(Number(x.unit_price))}</option>)}
            </NativeSelect> : null}
            <Field label="Description"><Input value={line.description} onChange={(e) => updateLine(line.key, { description: e.target.value })} maxLength={2000} required /></Field>
            <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5">
              <Field label={columnLabel(qtyPair, "Quantity")}><Input type="number" min="0.0001" step="0.0001" value={line.quantity} onChange={(e) => updateLine(line.key, { quantity: e.target.value })} required /></Field>
              <Field label="Unit"><Input value={line.unit} onChange={(e) => updateLine(line.key, { unit: e.target.value })} maxLength={40} /></Field>
              <Field label={columnLabel(pricePair, "Price excl. VAT")}><Input type="number" step="0.0001" value={line.unit_price} onChange={(e) => updateLine(line.key, { unit_price: e.target.value })} required /></Field>
              <Field label="Discount %"><Input type="number" min="0" max="100" step="0.01" value={line.discount_percent} onChange={(e) => updateLine(line.key, { discount_percent: e.target.value })} /></Field>
              {chargesVat
                ? <Field label="VAT"><NativeSelect value={line.vat_code} onChange={(e) => updateLine(line.key, { vat_code: e.target.value })}>
                  {catalog?.vat_codes.map((c) => <option key={c.key} value={c.key}>{c.en}</option>)}
                  {line.vat_code === "custom" && <option value="custom">{line.tax_rate}% (old rate)</option>}
                </NativeSelect></Field>
                : <div className="grid content-start gap-1.5 text-sm font-medium">VAT<span className="flex h-9 items-center text-xs font-normal text-muted-foreground">Not charged</span></div>}
            </div>
            {requires.has("line_dates") && <Field className="mt-3 sm:w-1/2" label="Delivery date of this line (required)">
              <Input type="date" value={line.supply_date} onChange={(e) => updateLine(line.key, { supply_date: e.target.value })} required />
            </Field>}
            <div className="mt-3 flex flex-wrap justify-end gap-x-4 text-sm">
              {a.discount !== 0 && <span className="text-muted-foreground">Discount {fmt(-a.discount)}</span>}
              <span className="font-medium">Line total excl. VAT {fmt(a.net)}</span>
            </div>
          </div>;
        })}
        <Button type="button" variant="ghost" size="sm" asChild><Link href={`/products${companyId ? `?company_id=${encodeURIComponent(companyId)}` : ""}`}>Manage products and services</Link></Button>
      </CardContent></Card>

      <Card><CardHeader><CardTitle>Notes and terms</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
        <Field label="Note for the customer"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={3000} /></Field>
        <Field label="Payment terms"><Textarea value={terms} onChange={(e) => setTerms(e.target.value)} maxLength={3000} /></Field>
      </CardContent></Card>
    </div>

    <aside className="space-y-4 lg:sticky lg:top-4">
      <Card><CardHeader><CardTitle>Totals</CardTitle></CardHeader><CardContent className="space-y-2.5 text-sm">
        {totals.discount !== 0 && <div className="flex justify-between"><span className="text-muted-foreground">Discount included</span><span>{fmt(-totals.discount)}</span></div>}
        <div className="flex justify-between"><span className="text-muted-foreground">Subtotal excl. VAT</span><span>{fmt(totals.subtotal)}</span></div>
        {chargesVat
          ? totals.breakdown.filter((g) => g.code !== "exempt").map((g) => <div key={`${g.code}${g.rate}`} className="flex justify-between">
            <span className="text-muted-foreground">VAT {vatLabel(g.code, g.rate)} on {fmt(g.base)}</span><span>{fmt(g.vat)}</span></div>)
          : <div className="flex justify-between gap-4"><span className="text-muted-foreground">VAT</span><span className="text-right">{fmt(0)}<span className="block text-xs text-muted-foreground">{treatmentInfo?.en}</span></span></div>}
        <div className="flex justify-between border-t pt-2.5 text-base font-semibold"><span>Total</span><span>{fmt(totals.total)}</span></div>
        {itype?.simplified && totals.total > 100 && <Notice variant="error">A simplified invoice may total at most € 100 including VAT. Choose “VAT invoice” instead.</Notice>}
        <div className="flex items-start gap-2 rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-muted-foreground"><FileText className="mt-0.5 h-4 w-4 shrink-0" />
          Saving keeps this as a draft. On the next page you see the PDF and the checks it must pass before you issue it.</div>
        <Button className="w-full" type="submit" loading={saving} disabled={!catalog}>Save draft</Button>
      </CardContent></Card>
    </aside>
  </form>;
}
