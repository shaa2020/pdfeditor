"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Camera, Download, FileArchive, Paperclip, Plus, Receipt, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-provider";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { api, download } from "@/lib/api";
import type { Company } from "@/lib/types";

type Expense = {
  id: string; company_id: string; supplier: string; expense_date: string; description: string | null; category: string;
  currency: string; total: string; vat_amount: string; vat_rate: string | null; status: "draft" | "confirmed";
  has_file: boolean; file_name: string | null;
};
type VatBox = { box: string; label: string; base: string; vat: string; base_return: string; vat_return: string };
type VatReturn = {
  boxes: VatBox[]; output_vat: string; input_vat: string; balance: string; to_pay: boolean; invoice_count: number;
  expense_count: number; draft_expenses: number; skipped_invoices: string[]; foreign_expenses: number; start: string; end: string;
  not_reported_base: string; kor: boolean;
};

const today = new Date();
const thisQuarter = Math.floor(today.getMonth() / 3) + 1;

function eur(value: string | number, currency = "EUR") {
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(Number(value)); }
  catch { return `${value} ${currency}`; }
}

function quarterOptions() {
  const out: { year: number; quarter: number }[] = [];
  let y = today.getFullYear(), q = thisQuarter;
  for (let i = 0; i < 8; i++) { out.push({ year: y, quarter: q }); q -= 1; if (q === 0) { q = 4; y -= 1; } }
  return out;
}

function ExpenseRow({ expense, categories, canEdit, onChanged }: { expense: Expense; categories: { key: string; label: string }[]; canEdit: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(expense.status === "draft");
  const [form, setForm] = useState(expense);
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm(expense), [expense]);

  async function save(confirm: boolean) {
    setBusy(true);
    try {
      await api.patch(`/expenses/${expense.id}`, {
        supplier: form.supplier, expense_date: form.expense_date, category: form.category, total: form.total || "0",
        vat_amount: form.vat_amount || "0", vat_rate: form.vat_rate || null, description: form.description || null,
        ...(confirm ? { status: "confirmed" } : {}),
      });
      toast.success(confirm ? "Expense confirmed" : "Saved");
      setOpen(false); onChanged();
    } catch (e) { toast.error(e instanceof Error ? e.message : "Could not save"); }
    finally { setBusy(false); }
  }
  async function remove() {
    if (!window.confirm("Delete this expense and its receipt?")) return;
    setBusy(true);
    try { await api.delete(`/expenses/${expense.id}`); onChanged(); }
    catch (e) { toast.error(e instanceof Error ? e.message : "Could not delete"); setBusy(false); }
  }

  return (
    <div className="border-b py-3 last:border-0">
      <button type="button" className="flex w-full items-start justify-between gap-3 text-left" onClick={() => setOpen((x) => !x)}>
        <div className="min-w-0">
          <p className="truncate font-medium">{expense.supplier || "Unknown supplier"}{expense.status === "draft" && <Badge variant="warning" className="ml-2 align-middle">Check</Badge>}</p>
          <p className="text-xs text-muted-foreground">{new Date(`${expense.expense_date}T12:00:00`).toLocaleDateString()} · {categories.find((c) => c.key === expense.category)?.label ?? expense.category}{expense.has_file ? " · receipt" : ""}</p>
        </div>
        <div className="shrink-0 text-right">
          <p className="font-semibold tabular-nums">{eur(expense.total, expense.currency)}</p>
          <p className="text-xs text-muted-foreground tabular-nums">VAT {eur(expense.vat_amount, expense.currency)}</p>
        </div>
      </button>
      {open && (
        <div className="mt-3 space-y-3 rounded-lg bg-muted/40 p-3">
          {expense.status === "draft" && <p className="text-xs text-muted-foreground">These values were read from the receipt. Check them against the receipt, then confirm: only confirmed expenses count in the VAT overview.</p>}
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="grid gap-1 text-sm font-medium">Supplier<Input value={form.supplier} disabled={!canEdit} onChange={(e) => setForm({ ...form, supplier: e.target.value })} /></label>
            <label className="grid gap-1 text-sm font-medium">Date<Input type="date" value={form.expense_date} disabled={!canEdit} onChange={(e) => setForm({ ...form, expense_date: e.target.value })} /></label>
            <label className="grid gap-1 text-sm font-medium">Total incl. VAT<Input inputMode="decimal" value={form.total} disabled={!canEdit} onChange={(e) => setForm({ ...form, total: e.target.value.replace(",", ".") })} /></label>
            <label className="grid gap-1 text-sm font-medium">VAT paid<Input inputMode="decimal" value={form.vat_amount} disabled={!canEdit} onChange={(e) => setForm({ ...form, vat_amount: e.target.value.replace(",", ".") })} /></label>
            <label className="grid gap-1 text-sm font-medium">Category
              <NativeSelect value={form.category} disabled={!canEdit} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {categories.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </NativeSelect></label>
            <label className="grid gap-1 text-sm font-medium">Note<Input value={form.description ?? ""} disabled={!canEdit} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          </div>
          <div className="flex flex-wrap gap-2">
            {canEdit && expense.status === "draft" && <Button size="sm" loading={busy} onClick={() => save(true)}>Confirm</Button>}
            {canEdit && <Button size="sm" variant="outline" loading={busy} onClick={() => save(false)}>Save</Button>}
            {expense.has_file && <Button size="sm" variant="outline" asChild><a href={`/api/expenses/${expense.id}/file`} target="_blank" rel="noreferrer"><Paperclip /> Receipt</a></Button>}
            {canEdit && <Button size="sm" variant="ghost" loading={busy} onClick={remove}><Trash2 /> Delete</Button>}
          </div>
        </div>
      )}
    </div>
  );
}

function ExpensesContent() {
  const { can } = useAuth();
  const canEdit = can("editor");
  const { data: companies } = useFetch<Company[]>("/companies");
  const { data: categories } = useFetch<{ key: string; label: string }[]>("/expense-categories");
  const [companyId, setCompanyId] = useState("");
  const [period, setPeriod] = useState(`${today.getFullYear()}-${thisQuarter}`);
  const [year, quarter] = period.split("-").map(Number);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  useEffect(() => { if (!companyId && companies?.length) setCompanyId(companies[0].id); }, [companyId, companies]);

  const q = companyId ? `company_id=${companyId}&year=${year}&quarter=${quarter}` : null;
  const { data: expenses, loading, reload } = useFetch<Expense[]>(q ? `/expenses?${q}` : null);
  const { data: vat, reload: reloadVat } = useFetch<VatReturn>(q ? `/vat-return?${q}` : null);
  const refresh = () => { void reload(); void reloadVat(); };

  async function upload(files: FileList | null) {
    if (!files?.length || !companyId) return;
    setUploading(true); setError(null);
    try {
      for (const file of Array.from(files)) {
        const fd = new FormData();
        fd.append("company_id", companyId);
        fd.append("file", file);
        const res = await fetch("/api/expenses/upload", { method: "POST", body: fd, credentials: "same-origin" });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Upload failed");
        toast.success(body.text_found ? "Receipt read: check the values" : "Receipt saved: fill in the amounts");
        const d = body.expense_date as string;
        const [y, m] = d.split("-").map(Number);
        setPeriod(`${y}-${Math.floor((m - 1) / 3) + 1}`);
      }
      refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
    finally { setUploading(false); if (fileInput.current) fileInput.current.value = ""; }
  }

  async function addByHand() {
    try {
      const start = `${year}-${String((quarter - 1) * 3 + 1).padStart(2, "0")}-01`;
      const date = today.getFullYear() === year && thisQuarter === quarter ? today.toISOString().slice(0, 10) : start;
      await api.post<Expense>("/expenses", { company_id: companyId, supplier: "", expense_date: date, total: "0", vat_amount: "0", category: "other", status: "draft" });
      refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not add"); }
  }

  const boxes = vat?.boxes.filter((b) => Number(b.base) !== 0 || ["1a", "1b"].includes(b.box)) ?? [];
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Expenses & VAT" description="Snap your receipts and see what goes in your VAT return each quarter."
        actions={canEdit && companyId ? <>
          <Button variant="outline" onClick={addByHand}><Plus /> Add by hand</Button>
          <Button onClick={() => fileInput.current?.click()} loading={uploading}><Camera /> Add receipt</Button>
        </> : undefined} />
      <input ref={fileInput} type="file" className="hidden" multiple accept="image/jpeg,image/png,image/webp,application/pdf" onChange={(e) => upload(e.target.files)} />
      {!companies?.length && companies && <Card><CardContent className="p-6 text-center"><p className="font-medium">Add a business first</p><Button className="mt-4" asChild><Link href="/companies?new=1">Add business</Link></Button></CardContent></Card>}
      {!!companies?.length && <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <NativeSelect className="sm:w-64" value={companyId} onChange={(e) => setCompanyId(e.target.value)} aria-label="Business">
          {companies.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </NativeSelect>
        <NativeSelect className="sm:w-48" value={period} onChange={(e) => setPeriod(e.target.value)} aria-label="Quarter">
          {quarterOptions().map((p) => <option key={`${p.year}-${p.quarter}`} value={`${p.year}-${p.quarter}`}>Q{p.quarter} {p.year}</option>)}
        </NativeSelect>
      </div>}
      {error && <div className="mb-4"><ErrorBox message={error} /></div>}
      {companyId && <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(320px,420px)]">
        <Card><CardHeader><CardTitle>Receipts and purchase invoices</CardTitle></CardHeader><CardContent>
          {loading && !expenses ? <Skeleton className="h-40" /> : !expenses?.length ? (
            <EmptyState icon={Receipt} title="No expenses this quarter" description="Take a photo of a receipt or upload a supplier's PDF invoice. The supplier, date, total and VAT are read for you to check." />
          ) : expenses.map((e) => <ExpenseRow key={e.id} expense={e} categories={categories ?? []} canEdit={canEdit} onChanged={refresh} />)}
        </CardContent></Card>
        <aside className="space-y-5">
          {vat && <Card><CardHeader><CardTitle>VAT return Q{quarter} {year}</CardTitle></CardHeader><CardContent className="space-y-3 text-sm">
            {vat.kor && <p className="rounded-lg bg-muted/60 p-2.5 text-xs">This business uses the small business scheme (KOR), so it usually files no VAT return.</p>}
            <div className="space-y-2">
              {boxes.map((b) => <div key={b.box} className="flex justify-between gap-3">
                <span className="text-muted-foreground"><span className="mr-1.5 font-medium text-foreground">{b.box}</span>{b.label}</span>
                <span className="shrink-0 text-right tabular-nums">{eur(b.base)}{["1a", "1b", "1c"].includes(b.box) && <span className="block text-xs text-muted-foreground">VAT {eur(b.vat)}</span>}</span>
              </div>)}
            </div>
            <div className="space-y-1.5 border-t pt-3">
              <div className="flex justify-between"><span><span className="mr-1.5 font-medium">5a</span>VAT you charged</span><span className="tabular-nums">{eur(vat.output_vat)}</span></div>
              <div className="flex justify-between"><span><span className="mr-1.5 font-medium">5b</span>VAT you paid ({vat.expense_count} expenses)</span><span className="tabular-nums">− {eur(vat.input_vat)}</span></div>
              <div className="flex justify-between border-t pt-2 text-base font-semibold"><span>{vat.to_pay ? "To pay" : "To get back"}</span><span className="tabular-nums">{eur(Math.abs(Number(vat.balance)))}</span></div>
            </div>
            {vat.draft_expenses > 0 && <p className="text-xs text-warning">{vat.draft_expenses} expense{vat.draft_expenses === 1 ? "" : "s"} still to check: not counted yet.</p>}
            {vat.skipped_invoices.length > 0 && <p className="text-xs text-muted-foreground">Left out (foreign currency without a euro rate): {vat.skipped_invoices.join(", ")}.</p>}
            {vat.foreign_expenses > 0 && <p className="text-xs text-muted-foreground">{vat.foreign_expenses} expense(s) in another currency are left out.</p>}
            <p className="text-xs text-muted-foreground">An overview from {vat.invoice_count} issued invoices and your confirmed expenses, to help fill in the return on Mijn Belastingdienst. Purchases from abroad (boxes 2a, 4a, 4b) and private use aren&apos;t included. Check with your accountant when unsure.</p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" onClick={() => download(`/vat-return?${q}&format=csv`, `vat-return-${year}-Q${quarter}.csv`).catch((e) => toast.error(e.message))}><Download /> CSV</Button>
              <Button size="sm" variant="outline" onClick={() => { toast.message("Preparing the export…"); download(`/exports/accountant?${q}`, `docuflow-${year}-Q${quarter}.zip`).catch((e) => toast.error(e.message)); }}><FileArchive /> Export for accountant</Button>
            </div>
          </CardContent></Card>}
        </aside>
      </div>}
    </div>
  );
}

export default function ExpensesPage() { return <ExpensesContent />; }
