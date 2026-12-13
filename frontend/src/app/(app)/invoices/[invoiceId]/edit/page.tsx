"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";
import { ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import type { Company } from "@/lib/types";

type Line = { key: string; product_id: string; description: string; quantity: string; unit: string; unit_price: string; tax_rate: string };
type Invoice = { id: string; status: string; company_id: string; customer_id: string; invoice_date: string; due_date: string; currency: string; notes: string | null; terms: string | null; lines: Omit<Line, "key">[] };
type Customer = { id: string; name: string; legal_name: string | null; is_archived: boolean };
type Product = { id: string; name: string; description: string | null; unit: string; unit_price: string; tax_rate: string; currency: string };

function EditInvoiceContent() {
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const { data: invoice, error: loadError } = useFetch<Invoice>(params.invoiceId ? `/invoices/${params.invoiceId}` : null);
  const { data: companies } = useFetch<Company[]>("/companies");
  const [companyId, setCompanyId] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [currency, setCurrency] = useState("EUR");
  const [notes, setNotes] = useState("");
  const [terms, setTerms] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [initialized, setInitialized] = useState(false);
  const { data: customers } = useFetch<Customer[]>(companyId ? `/invoice-customers?company_id=${encodeURIComponent(companyId)}&include_archived=true` : null);
  const { data: products } = useFetch<Product[]>(companyId ? `/products?company_id=${encodeURIComponent(companyId)}` : null);

  useEffect(() => {
    if (!invoice || initialized) return;
    setCompanyId(invoice.company_id); setCustomerId(invoice.customer_id); setInvoiceDate(invoice.invoice_date);
    setDueDate(invoice.due_date); setCurrency(invoice.currency); setNotes(invoice.notes || ""); setTerms(invoice.terms || "");
    setLines(invoice.lines.map((line) => ({ ...line, key: crypto.randomUUID(), product_id: line.product_id || "" })));
    setInitialized(true);
  }, [invoice, initialized]);

  const totals = useMemo(() => lines.reduce((acc, line) => {
    const net = Number(line.quantity || 0) * Number(line.unit_price || 0);
    const tax = net * Number(line.tax_rate || 0) / 100;
    return { subtotal: acc.subtotal + net, tax: acc.tax + tax };
  }, { subtotal: 0, tax: 0 }), [lines]);
  const fmt = (n: number) => { try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(n); } catch { return `${n.toFixed(2)} ${currency}`; } };
  function updateLine(key: string, patch: Partial<Line>) { setLines((rows) => rows.map((row) => row.key === key ? { ...row, ...patch } : row)); }
  function chooseProduct(key: string, id: string) {
    const p = products?.find((x) => x.id === id);
    updateLine(key, p ? { product_id: p.id, description: p.description || p.name, unit: p.unit, unit_price: p.unit_price, tax_rate: p.tax_rate } : { product_id: "" });
  }
  async function save(event: React.FormEvent) {
    event.preventDefault(); setError(null); setBusy(true);
    try {
      await api.put(`/invoices/${params.invoiceId}`, { customer_id: customerId, invoice_date: invoiceDate, due_date: dueDate,
        currency: currency.toUpperCase(), notes: notes || null, terms: terms || null,
        lines: lines.map(({ key, product_id, ...row }) => ({ ...row, product_id: product_id || null })) });
      router.push(`/invoices/${params.invoiceId}`);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save this invoice."); setBusy(false); }
  }

  if (loadError) return <div className="mx-auto max-w-7xl"><ErrorBox message={loadError} /></div>;
  if (!invoice || !initialized) return <div className="mx-auto max-w-7xl space-y-3"><Skeleton className="h-14" /><Skeleton className="h-96" /></div>;
  if (invoice.status !== "draft") return <div className="mx-auto max-w-7xl"><ErrorBox message="Issued invoices are locked and cannot be edited." /><Button className="mt-4" variant="outline" asChild><Link href={`/invoices/${invoice.id}`}><ArrowLeft /> Back to invoice</Link></Button></div>;

  return <div className="mx-auto max-w-7xl">
    <PageHeader title="Edit invoice draft" description="Issued invoices stay unchanged. Save this draft when you are ready."
      actions={<Button variant="outline" asChild><Link href={`/invoices/${invoice.id}`}><ArrowLeft /> Back to invoice</Link></Button>} />
    {error && <div className="mb-4"><ErrorBox message={error} /></div>}
    <form onSubmit={save} className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.65fr)]">
      <div className="space-y-5">
        <Card><CardHeader><CardTitle>Invoice details</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-medium">Business<NativeSelect value={companyId} disabled>{companies?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</NativeSelect></label>
          <label className="grid gap-1.5 text-sm font-medium">Customer<NativeSelect value={customerId} onChange={(e) => setCustomerId(e.target.value)} required><option value="">Choose customer</option>{customers?.map((x) => <option key={x.id} value={x.id}>{x.legal_name || x.name}{x.is_archived ? " (archived)" : ""}</option>)}</NativeSelect></label>
          <label className="grid gap-1.5 text-sm font-medium">Invoice date<Input type="date" value={invoiceDate} onChange={(e) => setInvoiceDate(e.target.value)} required /></label>
          <label className="grid gap-1.5 text-sm font-medium">Due date<Input type="date" min={invoiceDate} value={dueDate} onChange={(e) => setDueDate(e.target.value)} required /></label>
          <label className="grid gap-1.5 text-sm font-medium">Currency<Input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase().slice(0, 3))} maxLength={3} minLength={3} pattern="[A-Z]{3}" required /></label>
        </CardContent></Card>
        <Card><CardHeader className="flex-row items-center justify-between"><CardTitle>Line items</CardTitle><Button type="button" size="sm" variant="outline" onClick={() => setLines((rows) => [...rows, { key: crypto.randomUUID(), product_id: "", description: "", quantity: "1", unit: "unit", unit_price: "0", tax_rate: "0" }])}><Plus /> Add line</Button></CardHeader>
          <CardContent className="space-y-4">{lines.map((line, i) => <div key={line.key} className="rounded-xl border p-3 sm:p-4">
            <div className="mb-3 flex items-center justify-between"><span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Item {i + 1}</span>{lines.length > 1 && <Button type="button" size="icon-sm" variant="ghost" onClick={() => setLines((rows) => rows.filter((x) => x.key !== line.key))} aria-label="Remove line"><Trash2 /></Button>}</div>
            {products?.length ? <NativeSelect className="mb-3" value={line.product_id} onChange={(e) => chooseProduct(line.key, e.target.value)}><option value="">Custom item</option>{products.filter((x) => x.currency === currency).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</NativeSelect> : null}
            <label className="grid gap-1.5 text-sm font-medium">Description<Input value={line.description} onChange={(e) => updateLine(line.key, { description: e.target.value })} required /></label>
            <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Quantity<Input type="number" min="0.0001" step="0.0001" value={line.quantity} onChange={(e) => updateLine(line.key, { quantity: e.target.value })} required /></label>
              <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Unit<Input value={line.unit} onChange={(e) => updateLine(line.key, { unit: e.target.value })} /></label>
              <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Unit price<Input type="number" min="0" step="0.0001" value={line.unit_price} onChange={(e) => updateLine(line.key, { unit_price: e.target.value })} required /></label>
              <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">Tax %<Input type="number" min="0" max="100" step="0.0001" value={line.tax_rate} onChange={(e) => updateLine(line.key, { tax_rate: e.target.value })} required /></label>
            </div>
          </div>)}</CardContent>
        </Card>
        <Card><CardHeader><CardTitle>Notes and terms</CardTitle></CardHeader><CardContent className="grid gap-4 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-medium">Customer note<Textarea value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
          <label className="grid gap-1.5 text-sm font-medium">Payment terms<Textarea value={terms} onChange={(e) => setTerms(e.target.value)} /></label>
        </CardContent></Card>
      </div>
      <aside className="space-y-4 lg:sticky lg:top-4"><Card><CardHeader><CardTitle>Draft totals</CardTitle></CardHeader><CardContent className="space-y-3">
        <div className="flex justify-between text-sm"><span className="text-muted-foreground">Subtotal</span><span>{fmt(totals.subtotal)}</span></div>
        <div className="flex justify-between text-sm"><span className="text-muted-foreground">Tax</span><span>{fmt(totals.tax)}</span></div>
        <div className="flex justify-between border-t pt-3 font-semibold"><span>Total</span><span>{fmt(totals.subtotal + totals.tax)}</span></div>
        <Button className="w-full" type="submit" loading={busy}>Save draft</Button>
      </CardContent></Card></aside>
    </form>
  </div>;
}

export default function EditInvoicePage() { return <EditInvoiceContent />; }
