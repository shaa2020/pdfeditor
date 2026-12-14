"use client";

import { useState } from "react";
import { Repeat } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/input";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";

export type Recurring = {
  id: string; company_id: string; source_invoice_id: string; source_number: string | null; customer_name: string;
  total: string | null; currency: string; interval_months: number; next_date: string; end_date: string | null;
  auto_issue: boolean; auto_send: boolean; active: boolean; created_count: number;
  last_invoice_id: string | null; last_invoice_number: string | null; last_error: string | null;
};

export const INTERVALS: Record<number, string> = { 1: "Every month", 2: "Every 2 months", 3: "Every quarter", 6: "Every 6 months", 12: "Every year" };

export function dateText(value?: string | null) {
  if (!value) return "—";
  return new Date(`${value.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

function isoPlusMonths(months: number) {
  const d = new Date();
  d.setMonth(d.getMonth() + months);
  return d.toISOString().slice(0, 10);
}

/** On an issued invoice: make it repeat, or show and manage the schedule it already has. */
export function RecurringCard({ invoiceId, canEdit }: { invoiceId: string; canEdit: boolean }) {
  const { data, reload } = useFetch<Recurring[]>(`/recurring?source_invoice_id=${invoiceId}`);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ interval_months: 1, next_date: isoPlusMonths(1), end_date: "", auto_issue: true, auto_send: false });
  const rec = data?.[0];

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try { await action(); await reload(); toast.success(done); setOpen(false); }
    catch (e) { toast.error(e instanceof Error ? e.message : "That didn't work."); }
    finally { setBusy(false); }
  }

  if (!data) return null;
  return (
    <Card>
      <CardHeader><CardTitle className="flex items-center gap-2"><Repeat className="h-4 w-4" /> Repeat this invoice</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        {rec ? (
          <>
            <p>{INTERVALS[rec.interval_months] ?? `Every ${rec.interval_months} months`}{rec.active ? <>, next on <span className="font-medium">{dateText(rec.next_date)}</span></> : ", paused"}.
              {rec.end_date ? ` Stops after ${dateText(rec.end_date)}.` : ""}</p>
            <p className="text-xs text-muted-foreground">
              {rec.auto_send ? "Each new invoice is issued and emailed to the customer by itself." : rec.auto_issue ? "Each new invoice is issued by itself; you send it." : "Each new invoice waits as a draft for you to check."}
              {rec.created_count > 0 && ` ${rec.created_count} made so far${rec.last_invoice_number ? `, latest ${rec.last_invoice_number}` : ""}.`}
            </p>
            {rec.last_error && <p className="rounded-lg bg-warning/15 p-2.5 text-xs">{rec.last_error}</p>}
            {canEdit && <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" loading={busy} onClick={() => run(() => api.patch(`/recurring/${rec.id}`, { active: !rec.active }), rec.active ? "Paused" : "Resumed")}>{rec.active ? "Pause" : "Resume"}</Button>
              <Button size="sm" variant="outline" loading={busy} onClick={() => { if (window.confirm("Stop repeating this invoice? Invoices already made stay.")) void run(() => api.delete(`/recurring/${rec.id}`), "Stopped repeating"); }}>Stop repeating</Button>
            </div>}
          </>
        ) : !open ? (
          <>
            <p className="text-xs text-muted-foreground">For subscriptions, rent or a monthly retainer: a new invoice with the same customer and lines is made on schedule.</p>
            {canEdit && <Button size="sm" variant="outline" onClick={() => setOpen(true)}><Repeat /> Set up repeating</Button>}
          </>
        ) : (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void run(() => api.post("/recurring", { source_invoice_id: invoiceId, ...form, end_date: form.end_date || null }), "This invoice now repeats"); }}>
            <label className="grid gap-1.5 font-medium">How often
              <NativeSelect value={form.interval_months} onChange={(e) => setForm({ ...form, interval_months: Number(e.target.value) })}>
                {Object.entries(INTERVALS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </NativeSelect></label>
            <div className="grid grid-cols-2 gap-2">
              <label className="grid gap-1.5 font-medium">First new invoice<Input type="date" required value={form.next_date} min={new Date().toISOString().slice(0, 10)} onChange={(e) => setForm({ ...form, next_date: e.target.value })} /></label>
              <label className="grid gap-1.5 font-medium">Stop after<Input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></label>
            </div>
            <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5 h-4 w-4" checked={form.auto_issue} onChange={(e) => setForm({ ...form, auto_issue: e.target.checked, auto_send: e.target.checked && form.auto_send })} />
              <span>Issue it by itself<span className="block text-xs text-muted-foreground">Off: it waits as a draft for you to check.</span></span></label>
            <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5 h-4 w-4" disabled={!form.auto_issue} checked={form.auto_send} onChange={(e) => setForm({ ...form, auto_send: e.target.checked })} />
              <span>Email it to the customer<span className="block text-xs text-muted-foreground">Sent with the PDF and, if connected, the iDEAL pay button.</span></span></label>
            <div className="flex gap-2">
              <Button type="submit" size="sm" loading={busy}>Start repeating</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
