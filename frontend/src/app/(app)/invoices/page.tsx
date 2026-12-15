"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, FileText, Plus, Search, ShieldCheck } from "lucide-react";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import type { Company } from "@/lib/types";
import { useCatalog } from "@/lib/invoicing";

type InvoiceStatus = "draft" | "issued" | "sent" | "partially_paid" | "paid" | "overdue" | "void" | "credited" | "converted" | "accepted" | "declined" | "expired";
type InvoiceRow = {
  id: string; company_id: string; invoice_number: string | null; status: InvoiceStatus; invoice_date: string;
  due_date: string; currency: string; total: string; paid_total: string; balance_due: string;
  customer: { name: string; legal_name?: string | null }; document_kind: string; type: { key: string; en: string };
  reference?: string | null; seal?: { sealed_at: string } | null;
};
type Summary = Record<"draft" | "outstanding" | "overdue" | "paid" | "credit_notes" | "revenue" | "vat", Record<string, string>>;

const tabs: { value: string; label: string }[] = [
  { value: "all", label: "All invoices" }, { value: "draft", label: "Drafts" },
  { value: "outstanding", label: "Outstanding" }, { value: "overdue", label: "Overdue" },
  { value: "paid", label: "Paid" }, { value: "quotes", label: "Quotes" },
];

function amount(value: string, currency: string) {
  const parsed = Number(value);
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(parsed); }
  catch { return `${value} ${currency}`; }
}

function summaryAmounts(values?: Record<string, string>) {
  if (!values || Object.keys(values).length === 0) return "0";
  return Object.entries(values).sort(([a], [b]) => a.localeCompare(b)).map(([currency, value]) => amount(value, currency)).join(" · ");
}

function dateLabel(value: string) {
  return new Date(`${value.slice(0, 10)}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function statusStyle(status: InvoiceStatus) {
  if (status === "paid" || status === "accepted") return "border-success/30 bg-success/10 text-success";
  if (status === "declined" || status === "expired") return "border-input bg-muted text-muted-foreground";
  if (status === "overdue") return "border-destructive/25 bg-destructive/8 text-destructive";
  if (status === "draft") return "border-input bg-muted text-muted-foreground";
  if (status === "credited" || status === "converted") return "border-input bg-muted text-muted-foreground";
  if (status === "void") return "border-input bg-muted text-muted-foreground line-through";
  if (status === "partially_paid") return "border-warning/30 bg-warning/10 text-amber-700 dark:text-amber-300";
  return "border-primary/20 bg-primary/5 text-primary";
}

function InvoicesContent() {
  const [companyId, setCompanyId] = useState("");
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const [typeKey, setTypeKey] = useState("");
  const { catalog } = useCatalog();
  const { data: companies } = useFetch<Company[]>("/companies");
  const companyQuery = companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
  const listQuery = [companyId && `company_id=${encodeURIComponent(companyId)}`, typeKey && `invoice_type=${encodeURIComponent(typeKey)}`].filter(Boolean).join("&");
  const { data: invoices, error, loading, reload } = useFetch<InvoiceRow[]>(`/invoices${listQuery ? `?${listQuery}` : ""}`);
  const { data: summary } = useFetch<Summary>(`/invoices/summary${companyQuery}`);
  const visible = useMemo(() => (invoices ?? []).filter((invoice) => {
    const matchesText = !query || `${invoice.invoice_number ?? "draft"} ${invoice.customer.name} ${invoice.customer.legal_name ?? ""} ${invoice.reference ?? ""}`.toLowerCase().includes(query.toLowerCase());
    const isQuote = invoice.document_kind === "quote";
    const matchesTab = tab === "quotes" ? isQuote : !isQuote && (tab === "all" || (tab === "outstanding" ? ["issued", "sent", "partially_paid"].includes(invoice.status) : invoice.status === tab));
    return matchesText && matchesTab;
  }), [invoices, query, tab]);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Invoices" description="Create, issue, and track invoices for your businesses."
        actions={<><Button asChild><Link href="/invoices/new"><Plus /> New invoice</Link></Button>
          <Button variant="outline" asChild><Link href="/invoices/new?type=quote"><Plus /> New quote</Link></Button></>} />
      <div className="mb-5 grid grid-cols-2 gap-2.5 sm:gap-3 xl:grid-cols-3">
        {[
          { label: "Drafts", value: summary?.draft, hint: "Ready to review", icon: FileText, tone: "text-muted-foreground" },
          { label: "Outstanding", value: summary?.outstanding, hint: "Awaiting payment", icon: ArrowDownLeft, tone: "text-primary" },
          { label: "Overdue", value: summary?.overdue, hint: "Past due date", icon: ArrowUpRight, tone: "text-destructive" },
          { label: "Paid", value: summary?.paid, hint: "Received in full", icon: FileText, tone: "text-success" },
          { label: "Revenue excl. VAT", value: summary?.revenue, hint: "Issued invoices minus credit notes; pro formas excluded", icon: ArrowDownLeft, tone: "text-primary" },
          { label: "VAT charged", value: summary?.vat, hint: "For your VAT return, per currency", icon: FileText, tone: "text-muted-foreground" },
        ].map((item) => <Card key={item.label}><CardContent className="flex items-start justify-between gap-2 p-3.5 sm:p-5">
          <div className="min-w-0"><p className="truncate text-[13px] text-muted-foreground sm:text-sm">{item.label}</p><p className="mt-1 break-words text-lg font-semibold tracking-tight tabular-nums sm:text-xl">{summaryAmounts(item.value)}</p><p className="mt-1 hidden text-xs text-muted-foreground sm:block">{item.hint}</p></div>
          <item.icon className={`mt-0.5 h-4 w-4 shrink-0 sm:mt-1 sm:h-5 sm:w-5 ${item.tone}`} />
        </CardContent></Card>)}
      </div>
      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Search invoice or customer" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
        <NativeSelect className="sm:w-56" aria-label="Invoice type" value={typeKey} onChange={(e) => setTypeKey(e.target.value)}>
          <option value="">All types</option>
          {catalog?.groups.map((g) => <optgroup key={g.key} label={g.en}>{catalog.types.filter((t) => t.group === g.key && t.available).map((t) => <option key={t.key} value={t.key}>{t.en}</option>)}</optgroup>)}
        </NativeSelect>
        <NativeSelect className="sm:w-56" aria-label="Business" value={companyId} onChange={(e) => setCompanyId(e.target.value)}>
          <option value="">All businesses</option>{(companies ?? []).map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </NativeSelect>
      </div>
      <div className="mb-3 flex gap-1 overflow-x-auto border-b" role="tablist" aria-label="Invoice status">
        {tabs.map((item) => <button key={item.value} role="tab" aria-selected={tab === item.value} onClick={() => setTab(item.value)}
          className={`min-h-11 shrink-0 border-b-2 px-3 py-2 text-[15px] md:min-h-0 md:text-sm ${tab === item.value ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
          {item.label}{item.value === "all" ? <span className="ml-2 text-xs text-muted-foreground">{invoices?.length ?? ""}</span> : null}
        </button>)}
      </div>
      {error && <ErrorBox message={error} onRetry={() => reload()} />}
      {loading && !invoices ? <div className="space-y-2">{[1, 2, 3].map((x) => <Skeleton className="h-14" key={x} />)}</div> : null}
      {!loading && invoices?.length === 0 && <EmptyState icon={FileText} title="No invoices yet" description="Create an invoice draft and preview the PDF before issuing it."
        action={<Button asChild><Link href="/invoices/new"><Plus /> Create first invoice</Link></Button>} />}
      {invoices?.length && visible.length === 0 ? <EmptyState icon={Search} title="No matching invoices" description="Try another search or status filter." /> : null}
      {visible.length > 0 && <div className="overflow-hidden rounded-xl border bg-card">
        <div className="hidden grid-cols-[1.05fr_1.5fr_1fr_1fr_1.1fr_0.85fr] gap-3 border-b bg-muted/40 px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-muted-foreground md:grid">
          <span>Invoice</span><span>Customer</span><span>Issued</span><span>Due</span><span className="text-right">Amount</span><span>Status</span>
        </div>
        <div className="divide-y">
          {visible.map((invoice) => <Link key={invoice.id} href={`/invoices/${invoice.id}`} className="grid gap-2 px-4 py-3.5 transition-colors hover:bg-muted/40 md:grid-cols-[1.05fr_1.5fr_1fr_1fr_1.1fr_0.85fr] md:items-center md:gap-3">
            <div className="flex items-center justify-between gap-2 md:block"><span><span className="font-medium">{invoice.invoice_number ?? "Draft"}</span>{invoice.seal && <span title="Sealed" className="ml-1 inline-flex align-[-2px] text-success"><ShieldCheck className="h-3.5 w-3.5" aria-hidden /><span className="sr-only">Sealed</span></span>}{invoice.type.key !== "sales" && <span className="block text-xs text-muted-foreground">{invoice.type.en}</span>}</span><span className={`rounded-md border px-2 py-0.5 text-xs md:hidden ${statusStyle(invoice.status)}`}>{invoice.status.replaceAll("_", " ")}</span></div>
            <div className="truncate text-sm text-muted-foreground md:text-foreground">{invoice.customer.legal_name || invoice.customer.name}</div>
            <div className="text-xs text-muted-foreground md:text-sm">Issued {dateLabel(invoice.invoice_date)}</div>
            <div className="text-xs text-muted-foreground md:text-sm">Due {dateLabel(invoice.due_date)}</div>
            <div className="flex items-center justify-between text-sm font-medium md:justify-end">{amount(invoice.total, invoice.currency)}<span className="text-xs text-muted-foreground md:hidden">Due {amount(invoice.balance_due, invoice.currency)}</span></div>
            <div className="hidden md:block"><span className={`rounded-md border px-2 py-1 text-xs capitalize ${statusStyle(invoice.status)}`}>{invoice.status.replaceAll("_", " ")}</span></div>
          </Link>)}
        </div>
      </div>}
    </div>
  );
}

export default function InvoicesPage() { return <InvoicesContent />; }
