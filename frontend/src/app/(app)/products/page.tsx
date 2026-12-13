"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Archive, Package, Plus, Search } from "lucide-react";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import type { Company } from "@/lib/types";

type Product = { id: string; company_id: string; name: string; description: string | null; unit: string; unit_price: string; tax_rate: string; currency: string; is_archived: boolean };
const empty = { name: "", description: "", unit: "unit", unit_price: "0", tax_rate: "0", currency: "EUR" };
function displayPrice(value: string, currency: string) {
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(Number(value)); }
  catch { return `${value} ${currency}`; }
}

function ProductsContent() {
  const { data: companies } = useFetch<Company[]>("/companies");
  const [companyId, setCompanyId] = useState("");
  const [query, setQuery] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState(empty);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { data: products, loading, reload } = useFetch<Product[]>(companyId ? `/products?company_id=${encodeURIComponent(companyId)}` : null);
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("company_id");
    if (fromUrl && companies?.some((x) => x.id === fromUrl)) setCompanyId(fromUrl);
    else if (!companyId && companies?.length) setCompanyId(companies[0].id);
  }, [companyId, companies]);
  const visible = (products ?? []).filter((x) => `${x.name} ${x.description ?? ""}`.toLowerCase().includes(query.toLowerCase()));

  function edit(product: Product) {
    setEditingId(product.id); setShowForm(true);
    setForm({ name: product.name, description: product.description || "", unit: product.unit,
      unit_price: product.unit_price, tax_rate: product.tax_rate, currency: product.currency });
  }
  function closeForm() { setShowForm(false); setEditingId(null); setForm(empty); }
  async function save(event: React.FormEvent) {
    event.preventDefault(); setError(null); setBusy(true);
    const body = { ...form, currency: form.currency.toUpperCase() };
    try {
      if (editingId) await api.patch(`/products/${editingId}`, body);
      else await api.post("/products", { ...body, company_id: companyId });
      closeForm(); await reload();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save this product or service."); }
    finally { setBusy(false); }
  }
  async function archive(product: Product) {
    if (!window.confirm(`Archive ${product.name}? It will remain on existing invoices.`)) return;
    setError(null); setBusy(true);
    try { await api.patch(`/products/${product.id}`, { is_archived: true }); await reload(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not archive this product or service."); }
    finally { setBusy(false); }
  }

  return <div className="mx-auto max-w-7xl">
    <PageHeader title="Products & services" description="Save standard items to add them quickly to future invoices."
      actions={<Button onClick={() => { setEditingId(null); setForm(empty); setShowForm((x) => !x); }} disabled={!companyId}><Plus /> Add item</Button>} />
    {!companies?.length && <Card><CardContent className="p-6 text-center"><p className="font-medium">Add a business first</p><Button className="mt-4" asChild><Link href="/companies?new=1">Add business</Link></Button></CardContent></Card>}
    {!!companies?.length && <div className="mb-4 flex flex-col gap-3 sm:flex-row">
      <div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" /><Input className="pl-9" placeholder="Search products and services" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
      <NativeSelect className="sm:w-64" value={companyId} onChange={(e) => setCompanyId(e.target.value)}>{companies?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</NativeSelect>
    </div>}
    {error && <div className="mb-4"><ErrorBox message={error} /></div>}
    {showForm && companyId && <Card className="mb-5"><CardHeader><CardTitle>{editingId ? "Edit item" : "New product or service"}</CardTitle></CardHeader><CardContent>
      <form onSubmit={save} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className="grid gap-1 text-sm font-medium">Name<Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} maxLength={255} required /></label>
        <label className="grid gap-1 text-sm font-medium">Unit<Input value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} maxLength={40} required /></label>
        <label className="grid gap-1 text-sm font-medium">Unit price<Input type="number" min="0" step="0.0001" value={form.unit_price} onChange={(e) => setForm({ ...form, unit_price: e.target.value })} required /></label>
        <label className="grid gap-1 text-sm font-medium">Tax %<Input type="number" min="0" max="100" step="0.0001" value={form.tax_rate} onChange={(e) => setForm({ ...form, tax_rate: e.target.value })} required /></label>
        <label className="grid gap-1 text-sm font-medium">Currency<Input value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase().slice(0, 3) })} maxLength={3} minLength={3} pattern="[A-Z]{3}" required /></label>
        <label className="grid gap-1 text-sm font-medium sm:col-span-2 lg:col-span-3">Description<Textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
        <div className="flex gap-2 sm:col-span-2 lg:col-span-3"><Button type="submit" loading={busy}>Save item</Button><Button type="button" variant="outline" onClick={closeForm}>Cancel</Button></div>
      </form>
    </CardContent></Card>}
    {loading && !products && <div className="space-y-2">{[1, 2, 3].map((x) => <Skeleton className="h-14" key={x} />)}</div>}
    {products?.length === 0 && <EmptyState icon={Package} title="No saved items" description="Create products and services to reuse descriptions, prices, and tax rates." action={<Button onClick={() => setShowForm(true)}><Plus /> Add item</Button>} />}
    {products && products.length > 0 && visible.length === 0 && <EmptyState icon={Search} title="No matching items" description="Try another search." />}
    {visible.length > 0 && <div className="overflow-hidden rounded-xl border bg-card">
      <div className="hidden grid-cols-[1.5fr_1fr_0.8fr_0.7fr_auto] gap-3 border-b bg-muted/40 px-4 py-2.5 text-xs font-medium uppercase tracking-wide text-muted-foreground sm:grid"><span>Item</span><span>Unit</span><span>Tax</span><span className="text-right">Price</span><span /></div>
      <div className="divide-y">{visible.map((x) => <div key={x.id} className="grid gap-2 px-4 py-3.5 sm:grid-cols-[1.5fr_1fr_0.8fr_0.7fr_auto] sm:items-center sm:gap-3">
        <div className="min-w-0"><p className="truncate text-sm font-medium">{x.name}</p>{x.description && <p className="truncate text-xs text-muted-foreground">{x.description}</p>}</div>
        <p className="text-sm text-muted-foreground">{x.unit}</p><p className="text-sm text-muted-foreground">{x.tax_rate}%</p><p className="text-sm font-medium sm:text-right">{displayPrice(x.unit_price, x.currency)}</p>
        <div className="flex gap-2"><Button size="sm" variant="outline" disabled={busy || x.is_archived} onClick={() => edit(x)}>{x.is_archived ? "Archived" : "Edit"}</Button>{!x.is_archived && <Button size="sm" variant="ghost" disabled={busy} onClick={() => archive(x)} aria-label="Archive item"><Archive /></Button>}</div>
      </div>)}</div>
    </div>}
  </div>;
}

export default function ProductsPage() { return <ProductsContent />; }
