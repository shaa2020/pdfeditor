"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, FileText, Plus, Search } from "lucide-react";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import type { Company } from "@/lib/types";

type InvoiceStatus = "draft" | "issued" | "sent" | "partially_paid" | "paid" | "overdue" | "void";
type InvoiceRow = {
  id: string; company_id: string; invoice_number: string | null; status: InvoiceStatus; invoice_date: string;
  due_date: string; currency: string; total: string; paid_total: string; balance_due: string;
  customer: { name: string; legal_name?: string | null };
};
type Summary = Record<"draft" | "outstanding" | "overdue" | "paid", Record<string, string>>;

const tabs: { value: string; label: string }[] = [
  { value: "all", label: "All invoices" }, { value: "draft", label: "Drafts" },
  { value: "outstanding", label: "Outstanding" }, { value: "overdue", label: "Overdue" },
  { value: "paid", label: "Paid" },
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
  if (status === "paid") return "border-success/30 bg-success/10 text-success";
  if (status === "overdue") return "border-destructive/25 bg-destructive/8 text-destructive";
  if (status === "draft") return "border-input bg-muted text-muted-foreground";
  if (status === "void") return "border-input bg-muted text-muted-foreground line-through";
  if (status === "partially_paid") return "border-warning/30 bg-warning/10 text-amber-700 dark:text-amber-300";
  return "border-primary/20 bg-primary/5 text-primary";
}

function InvoicesContent() {
  const [companyId, setCompanyId] = useState("");
  const [tab, setTab] = useState("all");
  const [query, setQuery] = useState("");
  const { data: companies } = useFetch<Company[]>("/companies");
  const companyQuery = companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
  const { data: invoices, error, loading, reload } = useFetch<InvoiceRow[]>(`/invoices${companyQuery}`);
  const { data: summary } = useFetch<Summary>(`/invoices/summary${companyQuery}`);
  const visible = useMemo(() => (invoices ?? []).filter((invoice) => {
    const matchesText = !query || `${invoice.invoice_number ?? "draft"} ${invoice.customer.name}`.toLowerCase().includes(query.toLowerCase());
    const matchesTab = tab === "all" || (tab === "outstanding" ? ["issued", "sent", "partially_paid"].includes(invoice.status) : invoice.status === tab);
    return matchesText && matchesTab;
  }), [invoices, query, tab]);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Invoices" description="Create, issue, and track invoices for your businesses."
        actions={<Button asChild><Link href="/invoices/new"><Plus /> New invoice</Link></Button>} />
      <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "Drafts", value: summary?.draft, hint: "Ready to review", icon: FileText, tone: "text-muted-foreground" },
          { label: "Outstanding", value: summary?.outstanding, hint: "Awaiting payment", icon: ArrowDownLeft, tone: "text-primary" },
          { label: "Overdue", value: summary?.overdue, hint: "Past due date", icon: ArrowUpRight, tone: "text-destructive" },
          { label: "Paid", value: summary?.paid, hint: "Received in full", icon: FileText, tone: "text-success" },
        ].map((item) => <Card key={item.label}><CardContent className="flex items-start justify-between p-4 sm:p-5">
          <div><p className="text-sm text-muted-foreground">{item.label}</p><p className="mt-1 text-xl font-semibold tracking-tight">{summaryAmounts(item.value)}</p><p className="mt-1 text-xs text-muted-foreground">{item.hint}</p></div>
          <item.icon className={`mt-1 h-5 w-5 ${item.tone}`} />
        </CardContent></Card>)}
      </div>
      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Search invoice or customer" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
        <NativeSelect className="sm:w-56" value={companyId} onChange={(e) => setCompanyId(e.target.value)}>
          <option value="">All businesses</option>{(companies ?? []).map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </NativeSelect>
      </div>
      <div className="mb-3 flex gap-1 overflow-x-auto border-b" role="tablist" aria-label="Invoice status">
        {tabs.map((item) => <button key={item.value} role="tab" aria-selected={tab === item.value} onClick={() => setTab(item.value)}
          className={`shrink-0 border-b-2 px-3 py-2 text-sm ${tab === item.value ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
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
            <div className="flex items-center justify-between gap-2 md:block"><span className="font-medium">{invoice.invoice_number ?? "Draft"}</span><span className={`rounded-md border px-2 py-0.5 text-xs md:hidden ${statusStyle(invoice.status)}`}>{invoice.status.replaceAll("_", " ")}</span></div>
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
