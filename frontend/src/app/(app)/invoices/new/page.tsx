"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, FileText, Plus, Trash2 } from "lucide-react";
import { ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import type { Company } from "@/lib/types";

type Customer = { id: string; company_id: string; name: string; legal_name: string | null; is_archived: boolean };
type Product = { id: string; name: string; description: string | null; unit: string; unit_price: string; tax_rate: string; currency: string };
type Line = { key: string; product_id: string; description: string; quantity: string; unit: string; unit_price: string; tax_rate: string };
type CreatedInvoice = { id: string };

function datePlusDays(date: string, days: number) {
  const d = new Date(`${date}T12:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

function NewInvoiceContent() {
  const router = useRouter();
  const { data: companies } = useFetch<Company[]>("/companies");
  const [companyId, setCompanyId] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [dueDate, setDueDate] = useState(() => datePlusDays(new Date().toISOString().slice(0, 10), 30));
  const [currency, setCurrency] = useState("EUR");
  const [notes, setNotes] = useState("");
  const [terms, setTerms] = useState("");
  const [lines, setLines] = useState<Line[]>([{ key: crypto.randomUUID(), product_id: "", description: "", quantity: "1", unit: "unit", unit_price: "0", tax_rate: "0" }]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const company = companies?.find((x) => x.id === companyId);
  const customerPath = companyId ? `/invoice-customers?company_id=${encodeURIComponent(companyId)}` : null;
  const productPath = companyId ? `/products?company_id=${encodeURIComponent(companyId)}` : null;
  const { data: customers } = useFetch<Customer[]>(customerPath);
  const { data: products } = useFetch<Product[]>(productPath);

  useEffect(() => {
    if (!companyId && companies?.length) setCompanyId(companies[0].id);
  }, [companyId, companies]);
  useEffect(() => {
    if (customerId && !customers?.some((x) => x.id === customerId)) setCustomerId("");
  }, [customerId, customers]);

  const totals = useMemo(() => lines.reduce((acc, line) => {
    const net = Number(line.quantity || 0) * Number(line.unit_price || 0);
    const tax = net * Number(line.tax_rate || 0) / 100;
    return { subtotal: acc.subtotal + net, tax: acc.tax + tax };
  }, { subtotal: 0, tax: 0 }), [lines]);
  const total = totals.subtotal + totals.tax;
  const formatted = (n: number) => {
    try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(n); }
    catch { return `${n.toFixed(2)} ${currency}`; }
  };

  function updateLine(key: string, patch: Partial<Line>) {
    setLines((current) => current.map((line) => line.key === key ? { ...line, ...patch } : line));
  }

  function chooseProduct(key: string, productId: string) {
    const product = products?.find((x) => x.id === productId);
    updateLine(key, product ? { product_id: product.id, description: product.description || product.name,
      unit: product.unit, unit_price: product.unit_price, tax_rate: product.tax_rate } : { product_id: "" });
    if (product && !lines.some((line) => line.product_id)) setCurrency(product.currency);
  }

  async function saveDraft(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (!companyId || !customerId) { setError("Choose a business and a customer first."); return; }
    if (lines.some((line) => !line.description.trim())) { setError("Add a description to every invoice line."); return; }
    setSaving(true);
    try {
      const invoice = await api.post<CreatedInvoice>("/invoices", {
        company_id: companyId, customer_id: customerId, invoice_date: invoiceDate, due_date: dueDate,
        currency: currency.toUpperCase(), notes: notes || null, terms: terms || null,
        lines: lines.map(({ product_id, ...line }) => ({ ...line, product_id: product_id || null })),
      });
      router.push(`/invoices/${invoice.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save this invoice.");
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="New invoice" description="Build a draft, check the PDF, then issue it."
        actions={<Button variant="outline" asChild><Link href="/invoices"><ArrowLeft /> Back to invoices</Link></Button>} />
      {error && <div className="mb-4"><ErrorBox message={error} /></div>}
      {!companies?.length ? <Card><CardContent className="p-6 text-center">
        <p className="font-medium">Add a business before creating an invoice</p>
        <p className="mt-1 text-sm text-muted-foreground">Your existing companies remain available as invoice issuers.</p>
        <Button className="mt-4" asChild><Link href="/companies?new=1">Add business</Link></Button>
      </CardContent></Card> : <form onSubmit={saveDraft} className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.65fr)]">
        <div className="space-y-5">
          <Card><CardHeader><CardTitle>Invoice details</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-1.5 text-sm font-medium">Business
              <NativeSelect value={companyId} onChange={(e) => setCompanyId(e.target.value)} required>
                <option value="">Choose a business</option>{companies?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </NativeSelect>
            </label>
            <label className="grid gap-1.5 text-sm font-medium">Customer
              <NativeSelect value={customerId} onChange={(e) => setCustomerId(e.target.value)} required disabled={!customers?.length}>
                <option value="">{customers?.length ? "Choose a customer" : "Add a customer first"}</option>
                {customers?.filter((x) => !x.is_archived).map((x) => <option key={x.id} value={x.id}>{x.legal_name || x.name}</option>)}
              </NativeSelect>
            </label>
            <div className="sm:col-span-2 -mt-2 text-xs text-muted-foreground">
              {companyId && <Link className="text-primary hover:underline" href={`/customers?company_id=${encodeURIComponent(companyId)}`}>Manage customers</Link>}
              {company && !company.country && <span className="ml-2">Add a country in the business profile before issuing.</span>}
            </div>
            <label className="grid gap-1.5 text-sm font-medium">Invoice date<Input type="date" value={invoiceDate} onChange={(e) => setInvoiceDate(e.target.value)} required /></label>
            <label className="grid gap-1.5 text-sm font-medium">Due date<Input type="date" min={invoiceDate} value={dueDate} onChange={(e) => setDueDate(e.target.value)} required /></label>
            <label className="grid gap-1.5 text-sm font-medium">Currency
              <Input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} maxLength={3} minLength={3} pattern="[A-Z]{3}" required />
              <span className="text-xs font-normal text-muted-foreground">Three-letter currency code, for example EUR or USD.</span>
            </label>
          </CardContent></Card>

          <Card><CardHeader className="flex-row items-center justify-between"><CardTitle>Line items</CardTitle>
            <Button type="button" size="sm" variant="outline" onClick={() => setLines((current) => [...current, { key: crypto.randomUUID(), product_id: "", description: "", quantity: "1", unit: "unit", unit_price: "0", tax_rate: "0" }])}><Plus /> Add line</Button>
          </CardHeader><CardContent className="space-y-4">
            {products?.length ? <div className="text-xs text-muted-foreground">Choose a saved product to fill a line, or enter a custom item.</div> : null}
            {lines.map((line, index) => <div key={line.key} className="rounded-xl border p-3 sm:p-4">
              <div className="mb-3 flex items-center justify-between"><span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Item {index + 1}</span>
                {lines.length > 1 && <Button type="button" variant="ghost" size="icon-sm" aria-label="Remove line" onClick={() => setLines((current) => current.filter((x) => x.key !== line.key))}><Trash2 /></Button>}
              </div>
              {products?.length ? <NativeSelect className="mb-3" value={line.product_id} onChange={(e) => chooseProduct(line.key, e.target.value)}>
                <option value="">Custom item</option>{products.filter((x) => x.currency === currency).map((x) => <option key={x.id} value={x.id}>{x.name} · {formatted(Number(x.unit_price))}</option>)}
              </NativeSelect> : null}
              <label className="grid gap-1.5 text-sm font-medium">Description<Input value={line.description} onChange={(e) => updateLine(line.key, { description: e.target.value })} maxLength={2000} required /></label>
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Quantity<Input type="number" min="0.0001" step="0.0001" value={line.quantity} onChange={(e) => updateLine(line.key, { quantity: e.target.value })} required /></label>
                <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Unit<Input value={line.unit} onChange={(e) => updateLine(line.key, { unit: e.target.value })} maxLength={40} /></label>
                <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Unit price<Input type="number" min="0" step="0.0001" value={line.unit_price} onChange={(e) => updateLine(line.key, { unit_price: e.target.value })} required /></label>
                <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Tax %<Input type="number" min="0" max="100" step="0.0001" value={line.tax_rate} onChange={(e) => updateLine(line.key, { tax_rate: e.target.value })} required /></label>
              </div>
              <div className="mt-3 text-right text-sm font-medium">Line total {formatted(Number(line.quantity || 0) * Number(line.unit_price || 0) * (1 + Number(line.tax_rate || 0) / 100))}</div>
            </div>)}
            <Button type="button" variant="ghost" size="sm" asChild><Link href={`/products${companyId ? `?company_id=${encodeURIComponent(companyId)}` : ""}`}>Manage products and services</Link></Button>
          </CardContent></Card>
          <Card><CardHeader><CardTitle>Notes and terms</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-1.5 text-sm font-medium">Customer note<Textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={3000} placeholder="Optional message for your customer" /></label>
            <label className="grid gap-1.5 text-sm font-medium">Payment terms<Textarea value={terms} onChange={(e) => setTerms(e.target.value)} maxLength={3000} placeholder="Optional terms to show on the invoice" /></label>
          </CardContent></Card>
        </div>
        <aside className="space-y-4 lg:sticky lg:top-4">
          <Card><CardHeader><CardTitle>Live totals</CardTitle></CardHeader><CardContent className="space-y-3">
            <div className="flex justify-between text-sm"><span className="text-muted-foreground">Subtotal</span><span>{formatted(totals.subtotal)}</span></div>
            <div className="flex justify-between text-sm"><span className="text-muted-foreground">Tax</span><span>{formatted(totals.tax)}</span></div>
            <div className="flex justify-between border-t pt-3 text-base font-semibold"><span>Total</span><span>{formatted(total)}</span></div>
            <div className="flex items-start gap-2 rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-muted-foreground"><FileText className="mt-0.5 h-4 w-4 shrink-0" />Save the draft to preview its PDF. Issuing locks the invoice values and assigns a number.</div>
            <Button className="w-full" type="submit" loading={saving}><FileText /> Save draft</Button>
          </CardContent></Card>
          {company && <Card><CardHeader><CardTitle>From</CardTitle></CardHeader><CardContent className="text-sm leading-relaxed">
            <div className="font-medium">{company.legal_name || company.name}</div>
            {[company.address, [company.postal_code, company.city].filter(Boolean).join(" "), company.country, company.email, company.vat_number].filter(Boolean).map((value, i) => <div className="text-muted-foreground" key={i}>{value}</div>)}
          </CardContent></Card>}
        </aside>
      </form>}
    </div>
  );
}

export default function NewInvoicePage() { return <NewInvoiceContent />; }
