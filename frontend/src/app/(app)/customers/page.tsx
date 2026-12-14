"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Plus, Search, UserRound } from "lucide-react";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { CustomerEditDialog } from "@/components/customer-form";
import { api } from "@/lib/api";
import type { Company } from "@/lib/types";

type Customer = { id: string; company_id: string; name: string; legal_name: string | null; email: string | null; tax_number: string | null; country: string | null; is_business: boolean; is_archived: boolean };

function CustomersContent() {
  const { data: companies } = useFetch<Company[]>("/companies");
  const [companyId, setCompanyId] = useState("");
  const [search, setSearch] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", legal_name: "", email: "", tax_number: "", address: "", postal_code: "", city: "", country: "", phone: "", notes: "", is_business: true });
  const { data: customers, loading, reload } = useFetch<Customer[]>(companyId ? `/invoice-customers?company_id=${encodeURIComponent(companyId)}` : null);
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("company_id");
    if (fromUrl && companies?.some((x) => x.id === fromUrl)) setCompanyId(fromUrl);
    else if (!companyId && companies?.length) setCompanyId(companies[0].id);
  }, [companyId, companies]);
  const visible = (customers ?? []).filter((x) => `${x.name} ${x.legal_name ?? ""} ${x.email ?? ""}`.toLowerCase().includes(search.toLowerCase()));

  async function createCustomer(event: React.FormEvent) {
    event.preventDefault(); setError(null); setBusy(true);
    try {
      await api.post("/invoice-customers", { ...form, company_id: companyId, email: form.email || null,
        legal_name: form.legal_name || null, tax_number: form.tax_number || null, address: form.address || null,
        postal_code: form.postal_code || null, city: form.city || null, country: form.country || null,
        phone: form.phone || null, notes: form.notes || null });
      setForm({ name: "", legal_name: "", email: "", tax_number: "", address: "", postal_code: "", city: "", country: "", phone: "", notes: "", is_business: true });
      setShowForm(false); await reload();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save this customer."); }
    finally { setBusy(false); }
  }

  async function archive(customer: Customer) {
    if (!window.confirm(`Archive ${customer.legal_name || customer.name}? It will remain on existing invoices.`)) return;
    setError(null); setBusy(true);
    try { await api.patch(`/invoice-customers/${customer.id}`, { is_archived: true }); await reload(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not archive this customer."); }
    finally { setBusy(false); }
  }

  return <div className="mx-auto max-w-7xl">
    <PageHeader title="Customers" description="Keep customer details ready for new invoices. Historical invoices retain their own customer snapshot."
      actions={<Button onClick={() => setShowForm((x) => !x)} disabled={!companyId}><Plus /> Add customer</Button>} />
    {!companies?.length && <Card><CardContent className="p-6 text-center"><p className="font-medium">Add a business first</p><Button className="mt-4" asChild><Link href="/companies?new=1">Add business</Link></Button></CardContent></Card>}
    {!!companies?.length && <div className="mb-4 flex flex-col gap-3 sm:flex-row">
      <div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" /><Input className="pl-9" placeholder="Search customers" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
      <NativeSelect className="sm:w-64" value={companyId} onChange={(e) => setCompanyId(e.target.value)}>
        {(companies ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
      </NativeSelect>
    </div>}
    {error && <div className="mb-4"><ErrorBox message={error} /></div>}
    {showForm && companyId && <Card className="mb-5"><CardHeader><CardTitle>New customer</CardTitle></CardHeader><CardContent>
      <form onSubmit={createCustomer} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className="grid gap-1 text-sm font-medium">Display name<Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={255} /></label>
        <label className="grid gap-1 text-sm font-medium">Legal name<Input value={form.legal_name} onChange={(e) => setForm({ ...form, legal_name: e.target.value })} maxLength={255} /></label>
        <label className="grid gap-1 text-sm font-medium">Email<Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
        <label className="grid gap-1 text-sm font-medium">Customer is
          <NativeSelect value={form.is_business ? "business" : "consumer"} onChange={(e) => setForm({ ...form, is_business: e.target.value === "business" })}>
            <option value="business">A business</option><option value="consumer">A consumer (private person)</option>
          </NativeSelect>
        </label>
        <label className="grid gap-1 text-sm font-medium">VAT number<Input placeholder={form.is_business ? "For example DE123456789" : "Not needed for consumers"} value={form.tax_number} onChange={(e) => setForm({ ...form, tax_number: e.target.value })} maxLength={50} /></label>
        <label className="grid gap-1 text-sm font-medium">Address<Input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} maxLength={255} /></label>
        <label className="grid gap-1 text-sm font-medium">Postal code<Input value={form.postal_code} onChange={(e) => setForm({ ...form, postal_code: e.target.value })} maxLength={30} /></label>
        <label className="grid gap-1 text-sm font-medium">City<Input value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} maxLength={120} /></label>
        <label className="grid gap-1 text-sm font-medium">Country<Input value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} maxLength={80} /></label>
        <label className="grid gap-1 text-sm font-medium">Phone<Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} maxLength={50} /></label>
        <div className="flex items-end gap-2 sm:col-span-2 lg:col-span-3"><Button type="submit" loading={busy}>Save customer</Button><Button type="button" variant="outline" onClick={() => setShowForm(false)}>Cancel</Button></div>
      </form>
    </CardContent></Card>}
    {loading && !customers && <div className="space-y-2">{[1, 2, 3].map((x) => <Skeleton className="h-14" key={x} />)}</div>}
    {customers?.length === 0 && <EmptyState icon={UserRound} title="No customers yet" description="Add a customer to use them on invoices." action={<Button onClick={() => setShowForm(true)}><Plus /> Add customer</Button>} />}
    {customers && customers.length > 0 && visible.length === 0 && <EmptyState icon={Search} title="No matching customers" description="Try another search." />}
    {visible.length > 0 && <div className="overflow-hidden rounded-xl border bg-card">
      <div className="hidden grid-cols-[1.4fr_1fr_0.8fr_0.8fr_auto] gap-3 border-b bg-muted/40 px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-muted-foreground sm:grid"><span>Customer</span><span>Email</span><span>VAT number</span><span>Country</span><span /></div>
      <div className="divide-y">{visible.map((x) => <div key={x.id} className="grid gap-2 px-4 py-3.5 sm:grid-cols-[1.4fr_1fr_0.8fr_0.8fr_auto] sm:items-center sm:gap-3">
        <div className="min-w-0"><p className="truncate text-sm font-medium">{x.legal_name || x.name}</p><p className="truncate text-xs text-muted-foreground">{[x.legal_name ? x.name : null, x.is_business ? null : "Consumer"].filter(Boolean).join(" · ")}</p></div>
        <p className="truncate text-sm text-muted-foreground">{x.email || "—"}</p><p className="text-sm text-muted-foreground">{x.tax_number || "—"}</p><p className="text-sm text-muted-foreground">{x.country || "—"}</p>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => setEditing(x.id)}>Edit</Button>
          <Button size="sm" variant="outline" disabled={busy || x.is_archived} onClick={() => archive(x)}>{x.is_archived ? "Archived" : "Archive"}</Button>
        </div>
      </div>)}</div>
    </div>}
    <CustomerEditDialog customerId={editing} open={!!editing} onOpenChange={(o) => !o && setEditing(null)} onSaved={() => reload()} />
  </div>;
}

export default function CustomersPage() { return <CustomersContent />; }
