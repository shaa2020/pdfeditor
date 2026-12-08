"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Search, SlidersHorizontal, Upload, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { CATEGORY_LABELS, STATUS_META } from "@/lib/format";
import { useAuth } from "@/components/auth-provider";
import { PageHeader } from "@/components/common";
import { CompanySelect } from "@/components/company-select";
import { DocumentTable, type DocumentFilters } from "@/components/document-table";
import { UploadDropzone } from "@/components/upload-dropzone";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

function DocumentsContent() {
  const params = useSearchParams();
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState<DocumentFilters>({
    status: params.get("status") ?? undefined,
    edited: params.get("edited") ?? undefined,
  });
  const [uploadOpen, setUploadOpen] = useState(params.get("upload") === "1");
  const [uploadCompany, setUploadCompany] = useState<string | null>(null);
  const [uploadCategory, setUploadCategory] = useState("auto");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => ({ ...f, q: q || undefined })), 300);
    return () => clearTimeout(t);
  }, [q]);

  const set = (patch: Partial<DocumentFilters>) => setFilters((f) => ({ ...f, ...patch }));
  const activeCount = Object.entries(filters).filter(([k, v]) => k !== "q" && k !== "unassigned" && v).length;
  const active = activeCount > 0;
  const [showFilters, setShowFilters] = useState(false);

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        title="All documents"
        description="Every PDF across all companies. Search, preview, download or edit."
        actions={can("editor") && <Button onClick={() => setUploadOpen(true)}><Upload /> Upload documents</Button>}
      />
      <div className="mb-4 space-y-2">
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input type="search" className="pl-9" placeholder="Search documents" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Button variant="outline" className="md:hidden" onClick={() => setShowFilters((v) => !v)} aria-expanded={showFilters}>
            <SlidersHorizontal /> Filters
            {active && <span className="ml-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1 text-[11px] font-semibold text-primary-foreground">{activeCount}</span>}
          </Button>
        </div>
        <div className={cn("grid-cols-2 gap-2 lg:grid-cols-6", showFilters ? "grid" : "hidden md:grid", "md:grid-cols-3")}>
          <CompanySelect
            value={filters.company_id ?? null}
            onChange={(v) => set({ company_id: v, unassigned: false })}
            noneLabel="All companies"
          />
          <NativeSelect value={filters.category ?? ""} onChange={(e) => set({ category: e.target.value || undefined })}>
            <option value="">All types</option>
            {Object.entries(CATEGORY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </NativeSelect>
          <NativeSelect value={filters.status ?? ""} onChange={(e) => set({ status: e.target.value || undefined })}>
            <option value="">All statuses</option>
            {(["ready", "analysing", "pending_approval", "processing", "completed", "failed", "requires_review"] as const).map((s) => (
              <option key={s} value={s}>{STATUS_META[s].label}</option>
            ))}
          </NativeSelect>
          <NativeSelect value={filters.edited ?? ""} onChange={(e) => set({ edited: e.target.value || undefined })}>
            <option value="">Original & edited</option>
            <option value="true">Edited only</option>
            <option value="false">Not edited</option>
          </NativeSelect>
          <Input className="col-span-1" type="date" value={filters.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || undefined })} aria-label="From date" title="Invoice date from" />
          <Input type="date" value={filters.date_to ?? ""} onChange={(e) => set({ date_to: e.target.value || undefined })} aria-label="To date" title="Invoice date to" />
        </div>
        {active && (
          <Button variant="ghost" size="sm" onClick={() => setFilters({ q: filters.q })}><X /> Clear filters</Button>
        )}
      </div>
      <DocumentTable filters={filters} reloadKey={reloadKey} />

      <Dialog open={uploadOpen} onOpenChange={(o) => { setUploadOpen(o); if (!o) setReloadKey((k) => k + 1); }}>
        <DialogContent className="max-w-xl">
          <DialogHeader><DialogTitle>Upload documents</DialogTitle></DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label>Company</Label>
              <CompanySelect value={uploadCompany} onChange={setUploadCompany} />
            </div>
            <div className="space-y-1.5">
              <Label>Document type</Label>
              <NativeSelect value={uploadCategory} onChange={(e) => setUploadCategory(e.target.value)}>
                <option value="auto">Detect automatically</option>
                {Object.entries(CATEGORY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </NativeSelect>
            </div>
          </div>
          <UploadDropzone companyId={uploadCompany} category={uploadCategory} onUploaded={() => setReloadKey((k) => k + 1)} />
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function DocumentsPage() {
  return (
    <Suspense>
      <DocumentsContent />
    </Suspense>
  );
}
