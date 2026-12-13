"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { ArrowLeft, Ban, Check, Download, Mail, Pencil, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { ErrorBox, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";

type Payment = { id: string; amount: string; paid_at: string; method: string; reference?: string | null; note?: string | null };
type Invoice = {
  id: string; company_id: string; customer_id: string; invoice_number: string | null; status: string;
  invoice_date: string; due_date: string; currency: string; subtotal: string; tax_total: string; total: string;
  paid_total: string; balance_due: string; notes?: string | null; terms?: string | null;
  seller: Record<string, string | null>; customer: Record<string, string | null>;
  lines: { id: string; description: string; quantity: string; unit: string; unit_price: string; tax_rate: string; line_subtotal: string; line_tax: string; line_total: string }[];
  payments: Payment[]; issued_at?: string | null; sent_at?: string | null; updated_at?: string | null;
};

function money(value: string, currency: string) {
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(Number(value)); }
  catch { return `${value} ${currency}`; }
}
function dateText(value?: string | null) {
  if (!value) return "—";
  return new Date(`${value.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}
function badgeVariant(status: string): "success" | "warning" | "destructive" | "muted" | "default" {
  if (status === "paid") return "success";
  if (status === "partially_paid") return "warning";
  if (status === "overdue") return "destructive";
  if (status === "draft" || status === "void") return "muted";
  return "default";
}

function InvoiceDetailContent() {
  const { can } = useAuth();
  const params = useParams<{ invoiceId: string }>();
  const invoiceId = params.invoiceId;
  const { data: invoice, error, loading, reload } = useFetch<Invoice>(invoiceId ? `/invoices/${invoiceId}` : null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [paymentAmount, setPaymentAmount] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("bank_transfer");
  const [paymentReference, setPaymentReference] = useState("");
  const [paymentNote, setPaymentNote] = useState("");

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    if (invoiceId) api.get<Blob>(`/invoices/${invoiceId}/pdf`).then((blob) => {
      objectUrl = URL.createObjectURL(blob);
      if (active) setPdfUrl(objectUrl);
      else URL.revokeObjectURL(objectUrl);
    }).catch((e) => active && setPdfError(e instanceof Error ? e.message : "Could not load invoice preview."));
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [invoiceId, invoice?.updated_at]);

  useEffect(() => {
    if (invoice?.balance_due) setPaymentAmount(invoice.balance_due);
  }, [invoice?.balance_due]);

  const sellerLines = useMemo(() => invoice ? [invoice.seller.address,
    [invoice.seller.postal_code, invoice.seller.city].filter(Boolean).join(" "), invoice.seller.country,
    invoice.seller.email, invoice.seller.vat_number].filter(Boolean) : [], [invoice]);
  const customerLines = useMemo(() => invoice ? [invoice.customer.address,
    [invoice.customer.postal_code, invoice.customer.city].filter(Boolean).join(" "), invoice.customer.country,
    invoice.customer.email, invoice.customer.tax_number].filter(Boolean) : [], [invoice]);

  async function runAction(action: () => Promise<unknown>) {
    setActionError(null); setBusy(true);
    try { await action(); await reload(); }
    catch (e) { setActionError(e instanceof Error ? e.message : "Action failed."); }
    finally { setBusy(false); }
  }

  async function recordPayment(event: React.FormEvent) {
    event.preventDefault();
    await runAction(() => api.post(`/invoices/${invoiceId}/payments`, {
      amount: paymentAmount, method: paymentMethod, reference: paymentReference || null, note: paymentNote || null,
    }));
  }

  async function downloadPdf() {
    if (!invoice) return;
    setActionError(null); setBusy(true);
    try {
      const blob = await api.get<Blob>(`/invoices/${invoice.id}/pdf`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `${invoice.invoice_number || "draft-invoice"}.pdf`;
      a.click(); URL.revokeObjectURL(url);
    } catch (e) { setActionError(e instanceof Error ? e.message : "Could not download PDF."); }
    finally { setBusy(false); }
  }

  if (loading && !invoice) return <div className="mx-auto max-w-7xl space-y-3"><Skeleton className="h-16" /><Skeleton className="h-96" /></div>;
  if (error || !invoice) return <div className="mx-auto max-w-7xl"><ErrorBox message={error || "Invoice not found."} onRetry={() => reload()} /></div>;
  const status = invoice.status.replaceAll("_", " ");
  const canPay = !["draft", "paid", "void"].includes(invoice.status);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={invoice.invoice_number || "Draft invoice"} description={invoice.customer.legal_name || invoice.customer.name || "Invoice details"}
        actions={<><Button variant="outline" asChild><Link href="/invoices"><ArrowLeft /> Invoices</Link></Button>
          {invoice.status === "draft" && <Button variant="outline" asChild><Link href={`/invoices/${invoice.id}/edit`}><Pencil /> Edit draft</Link></Button>}
          {["issued", "sent", "partially_paid"].includes(invoice.status) && <Button variant="outline" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/send`))} loading={busy}><Mail /> {invoice.sent_at ? "Resend invoice" : "Send invoice"}</Button>}
          <Button onClick={downloadPdf} loading={busy}><Download /> Download PDF</Button></>} />
      {actionError && <div className="mb-4"><ErrorBox message={actionError} /></div>}
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.7fr)]">
        <div className="space-y-5">
          <Card><CardContent className="grid gap-5 p-4 sm:grid-cols-3 sm:p-5">
            <div><p className="text-xs uppercase tracking-wide text-muted-foreground">Status</p><div className="mt-1"><Badge variant={badgeVariant(invoice.status)} className="capitalize">{status}</Badge></div></div>
            <div><p className="text-xs uppercase tracking-wide text-muted-foreground">Invoice date</p><p className="mt-1 font-medium">{dateText(invoice.invoice_date)}</p></div>
            <div><p className="text-xs uppercase tracking-wide text-muted-foreground">Due date</p><p className="mt-1 font-medium">{dateText(invoice.due_date)}</p></div>
          </CardContent></Card>
          <Card><CardHeader><CardTitle>Invoice PDF</CardTitle></CardHeader><CardContent>
            {pdfUrl ? <iframe title="Invoice PDF preview" src={pdfUrl} className="h-[720px] w-full rounded-lg border bg-white" /> : <div className="flex h-56 items-center justify-center rounded-lg border bg-muted/30 text-sm text-muted-foreground">{pdfError || "Preparing preview…"}</div>}
          </CardContent></Card>
        </div>
        <aside className="space-y-5">
          <Card><CardHeader><CardTitle>Amounts</CardTitle></CardHeader><CardContent className="space-y-2.5 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">Subtotal</span><span>{money(invoice.subtotal, invoice.currency)}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Tax</span><span>{money(invoice.tax_total, invoice.currency)}</span></div>
            <div className="flex justify-between border-t pt-2.5 font-semibold"><span>Total</span><span>{money(invoice.total, invoice.currency)}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">Paid</span><span>{money(invoice.paid_total, invoice.currency)}</span></div>
            <div className="flex justify-between border-t pt-2.5 text-base font-semibold"><span>Balance due</span><span>{money(invoice.balance_due, invoice.currency)}</span></div>
            {invoice.status === "draft" && <Button className="mt-3 w-full" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/issue`))} loading={busy}><Check /> Issue invoice</Button>}
            {can("admin") && invoice.status !== "draft" && invoice.status !== "paid" && invoice.status !== "void" && <Button className="mt-3 w-full" variant="outline" onClick={() => { if (window.confirm("Void this invoice? The issued record will remain in history.")) void runAction(() => api.post(`/invoices/${invoice.id}/void`)); }} loading={busy}><Ban /> Void invoice</Button>}
          </CardContent></Card>
          {canPay && <Card><CardHeader><CardTitle>Record a payment</CardTitle></CardHeader><CardContent>
            <p className="mb-3 text-xs leading-relaxed text-muted-foreground">Record a bank or cash payment. Online checkout and automatic payment matching are planned for a later upgrade.</p>
            <form className="space-y-3" onSubmit={recordPayment}>
              <label className="grid gap-1.5 text-sm font-medium">Amount<Input type="number" min="0.01" max={invoice.balance_due} step="0.01" value={paymentAmount} onChange={(e) => setPaymentAmount(e.target.value)} required /></label>
              <label className="grid gap-1.5 text-sm font-medium">Method<NativeSelect value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}><option value="bank_transfer">Bank transfer</option><option value="cash">Cash</option><option value="other">Other</option></NativeSelect></label>
              <label className="grid gap-1.5 text-sm font-medium">Reference<Input value={paymentReference} onChange={(e) => setPaymentReference(e.target.value)} maxLength={160} placeholder="Optional bank reference" /></label>
              <label className="grid gap-1.5 text-sm font-medium">Note<Textarea value={paymentNote} onChange={(e) => setPaymentNote(e.target.value)} placeholder="Optional internal note" /></label>
              <Button className="w-full" type="submit" loading={busy}><Plus /> Record payment</Button>
            </form>
          </CardContent></Card>}
          <Card><CardHeader><CardTitle>From and to</CardTitle></CardHeader><CardContent className="grid gap-4 text-sm">
            <div><p className="font-medium">{invoice.seller.legal_name || invoice.seller.name}</p>{sellerLines.map((x, i) => <p className="text-muted-foreground" key={i}>{x}</p>)}</div>
            <div className="border-t pt-3"><p className="font-medium">{invoice.customer.legal_name || invoice.customer.name}</p>{customerLines.map((x, i) => <p className="text-muted-foreground" key={i}>{x}</p>)}</div>
          </CardContent></Card>
          {invoice.payments.length > 0 && <Card><CardHeader><CardTitle>Payment history</CardTitle></CardHeader><CardContent className="space-y-3">
            {invoice.payments.map((payment) => <div key={payment.id} className="flex justify-between gap-3 border-b pb-3 last:border-0 last:pb-0">
              <div><p className="text-sm font-medium">{payment.method.replaceAll("_", " ")}</p><p className="text-xs text-muted-foreground">{new Date(payment.paid_at).toLocaleDateString()}{payment.reference ? ` · ${payment.reference}` : ""}</p></div>
              <p className="shrink-0 text-sm font-semibold">{money(payment.amount, invoice.currency)}</p>
            </div>)}
          </CardContent></Card>}
        </aside>
      </div>
    </div>
  );
}

export default function InvoiceDetailPage() { return <InvoiceDetailContent />; }
