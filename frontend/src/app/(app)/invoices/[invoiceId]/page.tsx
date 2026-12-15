"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Ban, BellRing, Check, Copy, Download, FileCode, FileMinus, FileOutput, Mail, Pencil, Plus, Share, X } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-provider";
import { ErrorBox, Notice, PageHeader, NoticeGroup } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { api, ApiError, download, shareFile } from "@/lib/api";
import { RecurringCard } from "@/components/recurring-card";
import { CompanyFormDialog } from "@/components/company-form";
import { CustomerEditDialog } from "@/components/customer-form";
import type { Company } from "@/lib/types";
import { BankDetailsCard, type BankState } from "@/components/bank-details-card";
import { KIND_LABEL, PAYMENT_LABEL, useInvoiceDesigns, type ComplianceResult } from "@/lib/invoicing";
import { SealCard, SealDialog, SealSwitch, type SealInfo } from "@/components/seal";

type Payment = { id: string; amount: string; paid_at: string; method: string; reference?: string | null; note?: string | null };
type Invoice = {
  id: string; company_id: string; customer_id: string; invoice_number: string | null; status: string;
  invoice_date: string; due_date: string; currency: string; subtotal: string; tax_total: string; total: string;
  paid_total: string; balance_due: string; notes?: string | null; terms?: string | null;
  document_kind: "invoice" | "credit_note" | "debit_note" | "proforma" | "quote"; invoice_type: string;
  type: { key: string; nl: string; en: string }; title: { nl: string; en: string };
  vat_treatment: string; discount_total: string; credited_total: string; tax_total_eur: string | null;
  vat_breakdown: { code: string; rate: string; base: string; vat: string }[]; wording: { nl: string[]; en: string[] }; language: "nl" | "en";
  related_invoice: { id: string; invoice_number: string | null; invoice_date: string } | null;
  supply_date: string | null; period_start: string | null; period_end: string | null; reference: string | null; payment_method: string | null;
  seller: Record<string, string | null>; customer: Record<string, string | null>;
  lines: { id: string; description: string; quantity: string; unit: string; unit_price: string; tax_rate: string; line_subtotal: string; line_tax: string; line_total: string }[];
  payments: Payment[]; issued_at?: string | null; sent_at?: string | null; pay_url?: string | null; updated_at?: string | null;
  seal?: SealInfo | null;
  bank?: BankState; reminders_sent?: number; last_reminder_at?: string | null; recurring_id?: string | null;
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
  if (status === "paid" || status === "accepted") return "success";
  if (status === "declined" || status === "expired") return "muted";
  if (status === "partially_paid") return "warning";
  if (status === "overdue") return "destructive";
  if (status === "draft" || status === "void" || status === "credited" || status === "converted") return "muted";
  return "default";
}

function InvoiceDetailContent() {
  const { can } = useAuth();
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const invoiceId = params.invoiceId;
  const { data: invoice, error, loading, reload } = useFetch<Invoice>(invoiceId ? `/invoices/${invoiceId}` : null);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  // "" shows the business's own design; any other key previews (and downloads) the invoice in that design.
  const [design, setDesign] = useState("");
  const { designs } = useInvoiceDesigns();
  const designQuery = design ? `?template=${encodeURIComponent(design)}` : "";
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [paymentAmount, setPaymentAmount] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("bank_transfer");
  const [paymentReference, setPaymentReference] = useState("");
  const [paymentNote, setPaymentNote] = useState("");
  const [checks, setChecks] = useState<ComplianceResult | null>(null);
  const [pdfVersion, setPdfVersion] = useState(0);
  const [checksVersion, setChecksVersion] = useState(0);
  const [fixing, setFixing] = useState<"company" | "customer" | null>(null);
  const [sealOpen, setSealOpen] = useState(false);
  const { data: companyRecord, reload: reloadCompany } = useFetch<Company>(invoice && fixing === "company" ? `/companies/${invoice.company_id}` : null);

  // The checks an invoice must pass before it can be issued (re-run whenever the draft changes).
  useEffect(() => {
    let active = true;
    if (invoiceId && invoice?.status === "draft") api.get<ComplianceResult>(`/invoices/${invoiceId}/compliance`)
      .then((r) => active && setChecks(r)).catch(() => active && setChecks(null));
    return () => { active = false; };
  }, [invoiceId, invoice?.status, invoice?.updated_at, checksVersion]);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    if (invoiceId) api.get<Blob>(`/invoices/${invoiceId}/pdf${designQuery}`).then((blob) => {
      objectUrl = URL.createObjectURL(blob);
      if (active) setPdfUrl(objectUrl);
      else URL.revokeObjectURL(objectUrl);
    }).catch((e) => active && setPdfError(e instanceof Error ? e.message : "Could not load invoice preview."));
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [invoiceId, invoice?.updated_at, designQuery, pdfVersion]);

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
    catch (e) {
      if (e instanceof ApiError && e.detail && Array.isArray(e.detail.errors)) setChecks(e.detail as unknown as ComplianceResult);
      setActionError(e instanceof Error ? e.message : "Action failed.");
    }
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
      await download(`/invoices/${invoice.id}/pdf${designQuery}`, `${invoice.invoice_number || "draft-invoice"}.pdf`);
    } catch (e) { setActionError(e instanceof Error ? e.message : "Could not download PDF."); }
    finally { setBusy(false); }
  }

  async function sharePdf() {
    if (!invoice) return;
    setActionError(null); setBusy(true);
    try {
      const name = `${invoice.invoice_number || "draft-invoice"}.pdf`;
      const kind = invoice.document_kind === "quote" ? "quote" : "invoice";
      await shareFile(`/invoices/${invoice.id}/pdf${designQuery}`, name,
        invoice.pay_url && kind === "invoice" ? `Pay online: ${invoice.pay_url}` : `Here is ${kind} ${invoice.invoice_number ?? ""}`.trim());
    } catch (e) { setActionError(e instanceof Error ? e.message : "Could not share the PDF."); }
    finally { setBusy(false); }
  }

  async function createFrom(path: string, body?: unknown) {
    setActionError(null); setBusy(true);
    try {
      const created = await api.post<{ id: string }>(path, body);
      router.push(`/invoices/${created.id}`);
    } catch (e) { setActionError(e instanceof Error ? e.message : "Action failed."); setBusy(false); }
  }

  if (loading && !invoice) return <div className="mx-auto max-w-7xl space-y-3"><Skeleton className="h-16" /><Skeleton className="h-96" /></div>;
  if (error || !invoice) return <div className="mx-auto max-w-7xl"><ErrorBox message={error || "Invoice not found."} onRetry={() => reload()} /></div>;
  const status = invoice.status.replaceAll("_", " ");
  const payable = invoice.document_kind === "invoice" || invoice.document_kind === "debit_note";
  const canPay = payable && !["draft", "paid", "void", "credited"].includes(invoice.status);
  const issued = !["draft", "void"].includes(invoice.status);
  const canCredit = payable && issued && Number(invoice.credited_total) < Number(invoice.total);
  const title = invoice.title.en;
  const vatName = (code: string, rate: string) => code === "exempt" ? "VAT exempt" : `VAT ${Number(rate)}%`;
  const blocking = checks?.errors.length ?? 0;
  const sealed = !!invoice.seal;
  const sealable = ["invoice", "credit_note", "debit_note"].includes(invoice.document_kind) && !["void", "converted"].includes(invoice.status);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={invoice.invoice_number ? `${title} ${invoice.invoice_number}` : `${title} (draft)`} description={invoice.customer.legal_name || invoice.customer.name || "Invoice details"}
        actions={<><Button variant="outline" asChild><Link href="/invoices"><ArrowLeft /> Invoices</Link></Button>
          {invoice.status === "draft" && <Button variant="outline" asChild><Link href={`/invoices/${invoice.id}/edit`}><Pencil /> Edit draft</Link></Button>}
          {invoice.document_kind === "proforma" && invoice.status === "issued" && <Button variant="outline" onClick={() => createFrom(`/invoices/${invoice.id}/duplicate`, { invoice_type: "sales" })} loading={busy}><FileOutput /> Convert to invoice</Button>}
          {invoice.document_kind === "quote" && ["issued", "sent", "expired", "declined"].includes(invoice.status) && <Button variant="outline" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/quote-decision`, { decision: "accepted" }))} loading={busy}><Check /> Customer accepted</Button>}
          {invoice.document_kind === "quote" && ["issued", "sent", "expired"].includes(invoice.status) && <Button variant="outline" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/quote-decision`, { decision: "declined" }))} loading={busy}><X /> Declined</Button>}
          {invoice.document_kind === "quote" && ["issued", "sent", "accepted", "expired"].includes(invoice.status) && <Button onClick={() => createFrom(`/invoices/${invoice.id}/duplicate`, { invoice_type: "sales" })} loading={busy}><FileOutput /> Turn into invoice</Button>}
          {canCredit && <Button variant="outline" onClick={() => createFrom(`/invoices/${invoice.id}/credit-note`)} loading={busy}><FileMinus /> Create credit note</Button>}
          {invoice.document_kind !== "credit_note" && <Button variant="outline" onClick={() => createFrom(`/invoices/${invoice.id}/duplicate`, {})} loading={busy}><Copy /> Duplicate</Button>}
          {["issued", "sent", "partially_paid"].includes(invoice.status) && <Button variant="outline" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/send`))} loading={busy}><Mail /> {invoice.sent_at ? "Send again" : invoice.document_kind === "quote" ? "Send quote" : "Send invoice"}</Button>}
          <Button variant="outline" onClick={sharePdf} loading={busy}><Share /> Share</Button>
          {issued && invoice.document_kind !== "proforma" && invoice.document_kind !== "quote" && <Button variant="outline" onClick={() => { download(`/invoices/${invoice.id}/ubl`, `${invoice.invoice_number}.xml`).catch((e) => setActionError(e instanceof Error ? e.message : "Could not export")); }}><FileCode /> E-invoice (UBL)</Button>}
          {(sealed || (sealable && can("editor"))) && <SealSwitch sealed={sealed} disabled={busy || (invoice.status === "draft" && blocking > 0)} onClick={() => setSealOpen(true)} />}
          <Button onClick={downloadPdf} loading={busy}><Download /> Download PDF</Button></>} />
      {actionError && <div className="mb-4"><ErrorBox message={actionError} /></div>}
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.7fr)]">
        <div className="space-y-5">
          <Card><CardContent className="grid gap-5 p-4 sm:grid-cols-4 sm:p-5">
            <div><p className="text-xs text-muted-foreground">Status</p><div className="mt-1"><Badge variant={badgeVariant(invoice.status)} className="capitalize">{status}</Badge></div></div>
            <div><p className="text-xs text-muted-foreground">Type</p><p className="mt-1 font-medium">{invoice.type.en}</p><p className="text-xs text-muted-foreground">{invoice.type.nl}</p></div>
            <div><p className="text-xs text-muted-foreground">Invoice date</p><p className="mt-1 font-medium">{dateText(invoice.invoice_date)}</p></div>
            <div><p className="text-xs text-muted-foreground">{payable ? "Due date" : invoice.document_kind === "quote" ? "Valid until" : "Kind"}</p><p className="mt-1 font-medium">{payable || invoice.document_kind === "quote" ? dateText(invoice.due_date) : KIND_LABEL[invoice.document_kind]}</p></div>
            {invoice.related_invoice && <p className="text-sm sm:col-span-4">{invoice.document_kind === "credit_note" ? "Corrects" : "Relates to"} invoice <Link className="font-medium text-primary hover:underline" href={`/invoices/${invoice.related_invoice.id}`}>{invoice.related_invoice.invoice_number}</Link> of {dateText(invoice.related_invoice.invoice_date)}.</p>}
            {invoice.document_kind === "quote" && <p className="text-sm text-muted-foreground sm:col-span-4">A quote is valid until {dateText(invoice.due_date)}. When the customer accepts, tap “Turn into invoice”: a draft invoice is made with the same lines.</p>}
            {invoice.document_kind === "proforma" && <p className="text-sm text-muted-foreground sm:col-span-4">A pro forma is not an invoice: the customer can&apos;t reclaim VAT on it and it is not booked as revenue. Convert it into an invoice once the deal is final.</p>}
          </CardContent></Card>
          {invoice.status === "draft" && checks && <Card><CardHeader><CardTitle>Checks before issuing</CardTitle></CardHeader><CardContent className="space-y-2">
            {blocking > 0 && <Notice variant="error">This can&apos;t be issued yet: {blocking === 1 ? "1 thing" : `${blocking} things`} to fix. They&apos;re listed by the Issue button, each with a button to fix it.</Notice>}
            <NoticeGroup items={checks.warnings.map((f) => ({ variant: "warning" as const, message: f.message, key: f.code + f.message }))} />
            {checks.ok && !checks.warnings.length && <Notice variant="success">Everything Dutch law requires on this document is present.</Notice>}
            {checks.ok && checks.warnings.length > 0 && <p className="text-xs text-muted-foreground">Warnings don&apos;t block issuing, but check them first.</p>}
          </CardContent></Card>}
          <Card><CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 space-y-0"><CardTitle>Invoice PDF</CardTitle>
            {designs && !sealed && <label className="flex items-center gap-2 text-sm text-muted-foreground">Design
              <NativeSelect value={design} onChange={(e) => setDesign(e.target.value)} className="w-44">
                <option value="">Business default</option>
                {designs.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
              </NativeSelect></label>}
          </CardHeader><CardContent className="space-y-2">
            {sealed && <p className="text-xs text-muted-foreground">This is the sealed original: it is downloaded, printed and emailed exactly like this.</p>}
            {design && !sealed && <p className="text-xs text-muted-foreground">Previewing another design: Download PDF uses it too. Emails use the design chosen for the business under Companies.</p>}
            {pdfUrl ? <iframe title="Invoice PDF preview" src={pdfUrl} className="h-[720px] w-full rounded-lg border bg-white" /> : <div className="flex h-56 items-center justify-center rounded-lg border bg-muted/30 text-sm text-muted-foreground">{pdfError || "Preparing preview…"}</div>}
          </CardContent></Card>
        </div>
        <aside className="space-y-5">
          {invoice.seal && <SealCard invoiceId={invoice.id} seal={invoice.seal} canCorrect={can("editor")} canCredit={canCredit} canCopy={invoice.document_kind !== "credit_note"} busy={busy}
            onCredit={() => createFrom(`/invoices/${invoice.id}/credit-note`)} onCopy={() => createFrom(`/invoices/${invoice.id}/duplicate`, {})} />}
          {!sealed && payable && invoice.bank && !["void", "paid", "credited"].includes(invoice.status) && (!invoice.bank.iban || invoice.bank.outdated) &&
            <BankDetailsCard invoiceId={invoice.id} bank={invoice.bank} issued={issued} canEdit={can("editor")} currency={invoice.currency} onSaved={() => { void reload(); setPdfVersion((v) => v + 1); }} />}
          <Card><CardHeader><CardTitle>Amounts</CardTitle></CardHeader><CardContent className="space-y-2.5 text-sm">
            {Number(invoice.discount_total) !== 0 && <div className="flex justify-between"><span className="text-muted-foreground">Discount included</span><span>{money(String(-Number(invoice.discount_total)), invoice.currency)}</span></div>}
            <div className="flex justify-between"><span className="text-muted-foreground">Subtotal excl. VAT</span><span>{money(invoice.subtotal, invoice.currency)}</span></div>
            {invoice.vat_breakdown.filter((b) => b.code === "21" || b.code === "9" || b.code === "0" || b.code === "custom").map((b) => <div key={b.code + b.rate} className="flex justify-between"><span className="text-muted-foreground">{vatName(b.code, b.rate)} on {money(b.base, invoice.currency)}</span><span>{money(b.vat, invoice.currency)}</span></div>)}
            {invoice.vat_breakdown.length === 0 || !invoice.vat_breakdown.some((b) => ["21", "9", "0", "custom"].includes(b.code)) ? <div className="flex justify-between"><span className="text-muted-foreground">VAT</span><span>{money(invoice.tax_total, invoice.currency)}</span></div> : null}
            {invoice.tax_total_eur && <div className="flex justify-between"><span className="text-muted-foreground">VAT in euro</span><span>{money(invoice.tax_total_eur, "EUR")}</span></div>}
            <div className="flex justify-between border-t pt-2.5 font-semibold"><span>Total</span><span>{money(invoice.total, invoice.currency)}</span></div>
            {invoice.wording[invoice.language]?.length > 0 && <div className="rounded-lg bg-muted/60 p-2.5 text-xs leading-relaxed" title="Printed on the invoice">{invoice.wording[invoice.language].map((w) => <p key={w}>{w}</p>)}</div>}
            {payable && <>
              {Number(invoice.credited_total) > 0 && <div className="flex justify-between"><span className="text-muted-foreground">Credited</span><span>{money(String(-Number(invoice.credited_total)), invoice.currency)}</span></div>}
              <div className="flex justify-between"><span className="text-muted-foreground">Paid</span><span>{money(invoice.paid_total, invoice.currency)}</span></div>
              <div className="flex justify-between border-t pt-2.5 text-base font-semibold"><span>Balance due</span><span>{money(invoice.balance_due, invoice.currency)}</span></div>
            </>}
            {invoice.status === "draft" && blocking > 0 && checks && <div className="mt-3 space-y-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3" role="alert">
              <p className="font-medium text-destructive">Fix {blocking === 1 ? "this" : `these ${blocking} things`} to issue</p>
              <ul className="space-y-2.5">
                {checks.errors.map((f) => {
                  const where = f.field === "company" ? "company" : f.field === "customer" ? "customer" : "draft";
                  return <li key={f.code + f.message} className="space-y-1.5">
                    <p className="text-sm">{f.message}</p>
                    {can("editor") && (where === "draft"
                      ? <Button size="sm" variant="outline" asChild><Link href={`/invoices/${invoice.id}/edit`}><Pencil /> Fix in the draft</Link></Button>
                      : <Button size="sm" variant="outline" onClick={() => setFixing(where)}><Pencil /> {where === "company" ? "Edit business details" : "Edit customer"}</Button>)}
                  </li>;
                })}
              </ul>
            </div>}
            {invoice.status === "draft" && <Button className="mt-3 w-full" onClick={() => runAction(() => api.post(`/invoices/${invoice.id}/issue`))} loading={busy} disabled={blocking > 0}><Check /> Issue {title}</Button>}
            {can("admin") && !sealed && invoice.status !== "draft" && !["paid", "void", "credited", "converted"].includes(invoice.status) && <Button className="mt-3 w-full" variant="outline" onClick={() => { if (window.confirm("Void this invoice? The issued record will remain in history.")) void runAction(() => api.post(`/invoices/${invoice.id}/void`)); }} loading={busy}><Ban /> Void invoice</Button>}
          </CardContent></Card>
          {canPay && <Card><CardHeader><CardTitle>Record a payment</CardTitle></CardHeader><CardContent>
            <p className="mb-3 text-xs leading-relaxed text-muted-foreground">Record a bank or cash payment. {invoice.pay_url ? "Payments through the iDEAL pay link are recorded by themselves." : "Connect Mollie under Companies to let customers pay online with iDEAL."}</p>
            <form className="space-y-3" onSubmit={recordPayment}>
              <label className="grid gap-1.5 text-sm font-medium">Amount<Input type="number" min="0.01" max={invoice.balance_due} step="0.01" value={paymentAmount} onChange={(e) => setPaymentAmount(e.target.value)} required /></label>
              <label className="grid gap-1.5 text-sm font-medium">Method<NativeSelect value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}>{Object.entries(PAYMENT_LABEL).filter(([k]) => k !== "ideal" && k !== "online").map(([k, v]) => <option key={k} value={k}>{v}</option>)}</NativeSelect></label>
              <label className="grid gap-1.5 text-sm font-medium">Reference<Input value={paymentReference} onChange={(e) => setPaymentReference(e.target.value)} maxLength={160} placeholder="Optional bank reference" /></label>
              <label className="grid gap-1.5 text-sm font-medium">Note<Textarea value={paymentNote} onChange={(e) => setPaymentNote(e.target.value)} placeholder="Optional internal note" /></label>
              <Button className="w-full" type="submit" loading={busy}><Plus /> Record payment</Button>
            </form>
          </CardContent></Card>}
          {canPay && issued && <Card><CardHeader><CardTitle>Getting paid</CardTitle></CardHeader><CardContent className="space-y-3 text-sm">
            {invoice.pay_url ? <div>
              <p className="font-medium">iDEAL pay link</p>
              <p className="text-xs text-muted-foreground">On the PDF and in the email. Share it in a chat too.</p>
              <div className="mt-2 flex gap-2">
                <Input readOnly value={invoice.pay_url} onFocus={(e) => e.currentTarget.select()} aria-label="Pay link" />
                <Button size="sm" variant="outline" className="shrink-0" onClick={() => { void navigator.clipboard.writeText(invoice.pay_url!).then(() => toast.success("Pay link copied")); }}><Copy /> Copy</Button>
              </div>
            </div> : <p className="text-xs text-muted-foreground">No online pay link: connect Mollie under Companies to add an iDEAL button to invoices in euros.</p>}
            <div className="border-t pt-3">
              <p className="font-medium">Payment reminders</p>
              <p className="text-xs text-muted-foreground">{invoice.reminders_sent ? `${invoice.reminders_sent} sent, last on ${dateText(invoice.last_reminder_at)}.` : "None sent yet."} Automatic reminders are switched on per business under Companies.</p>
              {can("editor") && <Button size="sm" variant="outline" className="mt-2" loading={busy} onClick={() => runAction(async () => { await api.post(`/invoices/${invoice.id}/remind`); toast.success("Reminder sent"); })}><BellRing /> Send a reminder now</Button>}
            </div>
          </CardContent></Card>}
          {!sealed && payable && invoice.bank?.iban && !invoice.bank.outdated && !["void", "paid", "credited"].includes(invoice.status) &&
            <BankDetailsCard invoiceId={invoice.id} bank={invoice.bank} issued={issued} canEdit={can("editor")} currency={invoice.currency} onSaved={() => { void reload(); setPdfVersion((v) => v + 1); }} />}
          {payable && issued && invoice.status !== "void" && <RecurringCard invoiceId={invoice.id} canEdit={can("editor")} />}
          {invoice.recurring_id && <p className="px-1 text-xs text-muted-foreground">Made automatically by a repeating invoice.</p>}
          <Card><CardHeader><CardTitle>From and to</CardTitle></CardHeader><CardContent className="grid gap-4 text-sm">
            <div><p className="font-medium">{invoice.seller.legal_name || invoice.seller.name}</p>{sellerLines.map((x, i) => <p className="text-muted-foreground" key={i}>{x}</p>)}</div>
            <div className="border-t pt-3"><p className="font-medium">{invoice.customer.legal_name || invoice.customer.name}</p>{customerLines.map((x, i) => <p className="text-muted-foreground" key={i}>{x}</p>)}</div>
          </CardContent></Card>
          {invoice.payments.length > 0 && <Card><CardHeader><CardTitle>Payment history</CardTitle></CardHeader><CardContent className="space-y-3">
            {invoice.payments.map((payment) => <div key={payment.id} className="flex justify-between gap-3 border-b pb-3 last:border-0 last:pb-0">
              <div><p className="text-sm font-medium">{PAYMENT_LABEL[payment.method] ?? payment.method}</p><p className="text-xs text-muted-foreground">{new Date(payment.paid_at).toLocaleDateString()}{payment.reference ? ` · ${payment.reference}` : ""}</p></div>
              <p className="shrink-0 text-sm font-semibold">{money(payment.amount, invoice.currency)}</p>
            </div>)}
          </CardContent></Card>}
        </aside>
      </div>
      <SealDialog invoiceId={invoice.id} open={sealOpen} onOpenChange={setSealOpen} draft={invoice.status === "draft"} title={title}
        onSealed={() => { setDesign(""); void reload(); setPdfVersion((v) => v + 1); }} />
      <CompanyFormDialog open={fixing === "company" && !!companyRecord} onOpenChange={(o) => !o && setFixing(null)} company={companyRecord}
        onSaved={() => { void reloadCompany(); void reload(); setChecksVersion((v) => v + 1); setPdfVersion((v) => v + 1); }} />
      <CustomerEditDialog customerId={invoice.customer_id} open={fixing === "customer"} onOpenChange={(o) => !o && setFixing(null)}
        onSaved={() => { void reload(); setChecksVersion((v) => v + 1); setPdfVersion((v) => v + 1); }} />
    </div>
  );
}

export default function InvoiceDetailPage() { return <InvoiceDetailContent />; }
