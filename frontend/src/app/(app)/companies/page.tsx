"use client";
import { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Building2, MapPin, Plus, Search } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { qs } from "@/lib/api";
import type { Company } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { CompanyFormDialog, CompanyLogo } from "@/components/company-form";
import { Button } from "@/components/ui/button";
import { Input, NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";

function CompaniesContent() {
  const params = useSearchParams();
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [city, setCity] = useState("");
  const [docs, setDocs] = useState("");
  const [sort, setSort] = useState("name");
  const [open, setOpen] = useState(params.get("new") === "1");

  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);

  const { data, error, loading, reload } = useFetch<Company[]>(
    `/companies${qs({ q: debounced, city, has_documents: docs || undefined, sort })}`,
  );
  const { data: all } = useFetch<Company[]>("/companies");
  const cities = useMemo(() => [...new Set((all ?? []).map((c) => c.city).filter(Boolean))].sort() as string[], [all]);

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title="Companies"
        description="Each company keeps its own document library, filed by year and month."
        actions={can("editor") && <Button onClick={() => setOpen(true)}><Plus /> Add company</Button>}
      />
      <div className="mb-4 grid grid-cols-3 gap-2 sm:flex">
        <div className="relative col-span-3 flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" type="search" placeholder="Search name, KVK, VAT or city" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <NativeSelect className="min-w-0 sm:w-44" value={city} onChange={(e) => setCity(e.target.value)}>
          <option value="">All cities</option>
          {cities.map((c) => <option key={c} value={c}>{c}</option>)}
        </NativeSelect>
        <NativeSelect className="min-w-0 sm:w-44" value={docs} onChange={(e) => setDocs(e.target.value)}>
          <option value="">Any docs</option>
          <option value="true">With documents</option>
          <option value="false">Without documents</option>
        </NativeSelect>
        <NativeSelect className="min-w-0 sm:w-44" value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="name">A–Z</option>
          <option value="documents">Most documents</option>
          <option value="created_at">Newest first</option>
        </NativeSelect>
      </div>
      {error && <ErrorBox message={error} onRetry={() => reload()} />}
      {loading && !data ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-36 rounded-xl" />)}</div>
      ) : data && data.length === 0 ? (
        <EmptyState
          icon={Building2}
          title={debounced || city || docs ? "No companies match your filters" : "No companies yet"}
          description="Companies are the main way documents are organised."
          action={can("editor") && <Button onClick={() => setOpen(true)}><Plus /> Add company</Button>}
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {data?.map((c) => (
            <Link key={c.id} href={`/companies/${c.id}`} className="group rounded-2xl border bg-card p-4 transition hover:border-primary/40 sm:p-5">
              <div className="flex items-start gap-3">
                <CompanyLogo company={c} size={44} />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-semibold group-hover:text-primary">{c.name}</div>
                  <div className="truncate text-xs text-muted-foreground">{c.legal_name || (c.kvk_number ? `KVK ${c.kvk_number}` : "—")}</div>
                  {c.city && <div className="mt-1 flex items-center gap-1 text-xs text-muted-foreground"><MapPin className="h-3 w-3" />{c.city}{c.country ? `, ${c.country}` : ""}</div>}
                </div>
              </div>
              <div className="mt-4 grid grid-cols-3 gap-2 border-t pt-3">
                <div><div className="text-lg font-semibold tabular-nums">{c.document_count}</div><div className="text-[11px] text-muted-foreground">Documents</div></div>
                <div><div className="text-lg font-semibold tabular-nums">{c.invoice_count}</div><div className="text-[11px] text-muted-foreground">Invoices</div></div>
                <div><div className="text-lg font-semibold tabular-nums"><span className={c.edited_count ? "marker" : undefined}>{c.edited_count}</span></div><div className="text-[11px] text-muted-foreground">Edited</div></div>
              </div>
            </Link>
          ))}
        </div>
      )}
      <CompanyFormDialog open={open} onOpenChange={setOpen} onSaved={() => reload()} />
    </div>
  );
}

export default function CompaniesPage() {
  return (
    <Suspense>
      <CompaniesContent />
    </Suspense>
  );
}
