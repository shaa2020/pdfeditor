"use client";
import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { ArrowLeft, ChevronDown, ChevronRight, Download, Folder, FolderOpen, Globe, Mail, MapPin, Pencil, Phone, Trash2, Upload, Landmark, Hash } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { api, download, qs } from "@/lib/api";
import { MONTHS } from "@/lib/format";
import type { Company } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, ErrorBox, PageHeader } from "@/components/common";
import { CompanyFormDialog, CompanyLogo } from "@/components/company-form";
import { DocumentTable } from "@/components/document-table";
import { UploadDropzone } from "@/components/upload-dropzone";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

interface TreeYear { year: number; total: number; months: { month: number; original: number; edited: number; other: number; total: number }[] }

export default function CompanyDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { can } = useAuth();
  const { data: company, error, reload } = useFetch<Company>(`/companies/${id}`);
  const { data: tree, reload: reloadTree } = useFetch<TreeYear[]>(`/companies/${id}/tree`);
  const [folder, setFolder] = useState<{ year: number | null; month: number | null; edited?: boolean; category?: string }>({ year: null, month: null });
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [search, setSearch] = useState("");
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [dlOpen, setDlOpen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  if (error) return <ErrorBox message={error} onRetry={() => reload()} />;
  if (!company) return <Skeleton className="h-64" />;

  const refresh = () => {
    setReloadKey((k) => k + 1);
    reloadTree(true);
    reload(true);
  };

  const info = [
    { icon: Hash, label: "KVK", value: company.kvk_number },
    { icon: Hash, label: "VAT", value: company.vat_number },
    { icon: Landmark, label: "IBAN", value: company.iban },
    { icon: MapPin, label: "Address", value: [company.address, [company.postal_code, company.city].filter(Boolean).join(" "), company.country].filter(Boolean).join(", ") },
    { icon: Mail, label: "Email", value: company.email },
    { icon: Phone, label: "Phone", value: company.phone },
    { icon: Globe, label: "Website", value: company.website },
  ].filter((i) => i.value);

  const folderLabel = folder.year
    ? `${folder.year}${folder.month ? ` / ${MONTHS[folder.month - 1]}` : ""}${folder.edited ? " / Edited PDFs" : folder.category === "other" ? " / Other Documents" : folder.edited === false ? " / Original PDFs" : ""}`
    : "All documents";

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title={company.name}
        description={company.legal_name ?? undefined}
        actions={
          <>
            <Button variant="outline" onClick={() => setDlOpen(true)}><Download /> Download</Button>
            {can("editor") && <Button variant="outline" onClick={() => setEditOpen(true)}><Pencil /> Edit</Button>}
            {can("admin") && <Button variant="outline" className="text-destructive" onClick={() => setDeleteOpen(true)}><Trash2 /> Delete</Button>}
            {can("editor") && <Button onClick={() => setUploadOpen(true)}><Upload /> Upload PDFs</Button>}
          </>
        }
      >
        <Link href="/companies" className="tap mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> Companies</Link>
        <div className="mb-2"><CompanyLogo company={company} size={48} /></div>
      </PageHeader>

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm">Company details</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-sm">
              {info.length === 0 && <p className="text-muted-foreground">No details yet.</p>}
              {info.map((i) => (
                <div key={i.label} className="flex gap-2">
                  <i.icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <div className="min-w-0"><div className="text-[11px] text-muted-foreground">{i.label}</div><div className="break-words">{i.value}</div></div>
                </div>
              ))}
              <div className="grid grid-cols-3 gap-1 border-t pt-3 text-center">
                <div><div className="font-semibold">{company.document_count}</div><div className="text-[11px] text-muted-foreground">Docs</div></div>
                <div><div className="font-semibold">{company.invoice_count}</div><div className="text-[11px] text-muted-foreground">Invoices</div></div>
                <div><div className="font-semibold">{company.edited_count}</div><div className="text-[11px] text-muted-foreground">Edited</div></div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-sm">Document library</CardTitle></CardHeader>
            <CardContent className="space-y-0.5 text-sm">
              <button className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 max-md:min-h-11 hover:bg-accent", !folder.year && "bg-accent font-medium")} onClick={() => setFolder({ year: null, month: null })}>
                <FolderOpen className="h-4 w-4 text-primary" /> All documents
                <span className="ml-auto text-xs text-muted-foreground">{company.document_count}</span>
              </button>
              {(tree ?? []).map((y) => (
                <div key={y.year}>
                  <button
                    className={cn("flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 max-md:min-h-11 hover:bg-accent", folder.year === y.year && !folder.month && "bg-accent font-medium")}
                    onClick={() => {
                      const next = new Set(expanded);
                      if (next.has(y.year)) next.delete(y.year);
                      else next.add(y.year);
                      setExpanded(next);
                      setFolder({ year: y.year, month: null });
                    }}
                  >
                    {expanded.has(y.year) ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    <Folder className="h-4 w-4 text-amber-500" /> {y.year}
                    <span className="ml-auto text-xs text-muted-foreground">{y.total}</span>
                  </button>
                  {expanded.has(y.year) &&
                    y.months.map((m) => (
                      <div key={m.month} className="ml-5 border-l pl-2">
                        <button className={cn("flex w-full items-center gap-1.5 rounded-md px-2 py-1 hover:bg-accent", folder.year === y.year && folder.month === m.month && folder.edited === undefined && !folder.category && "bg-accent font-medium")} onClick={() => setFolder({ year: y.year, month: m.month })}>
                          <Folder className="h-3.5 w-3.5 text-amber-500" /> {MONTHS[m.month - 1]}
                          <span className="ml-auto text-xs text-muted-foreground">{m.total}</span>
                        </button>
                        {folder.year === y.year && folder.month === m.month && (
                          <div className="ml-4">
                            {[
                              { label: "Original PDFs", n: m.original, f: { edited: false } },
                              { label: "Edited PDFs", n: m.edited, f: { edited: true } },
                              { label: "Other Documents", n: m.other, f: { category: "other" } },
                            ].map((s) => (
                              <button key={s.label} className="flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs hover:bg-accent" onClick={() => setFolder({ year: y.year, month: m.month, ...s.f })}>
                                <Folder className="h-3 w-3 text-muted-foreground" /> {s.label}
                                <span className="ml-auto text-muted-foreground">{s.n}</span>
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
        <div className="min-w-0 space-y-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="flex-1 text-sm font-medium">{folderLabel}</div>
            <Input className="sm:w-72" placeholder="Search in this company…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <DocumentTable
            hideCompany
            reloadKey={reloadKey}
            filters={{
              company_id: id,
              q: search || undefined,
              year: folder.year,
              month: folder.month,
              edited: folder.edited === true ? "true" : undefined,
              category: folder.category === "other" ? "other" : folder.edited === false ? "sales_invoice,purchase_invoice,quotation,receipt,contract" : undefined,
            }}
          />
        </div>
      </div>

      <CompanyFormDialog open={editOpen} onOpenChange={setEditOpen} company={company} onSaved={() => reload()} />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        destructive
        title="Delete company?"
        requireText={company.name}
        confirmLabel="Delete company and documents"
        description={<>This permanently deletes <b>{company.name}</b> and all <b>{company.document_count}</b> of its documents, including originals and edited versions.</>}
        onConfirm={async () => {
          try {
            await api.delete(`/companies/${id}?confirm_name=${encodeURIComponent(company.name)}`);
            toast.success("Company deleted");
            router.push("/companies");
          } catch (e) {
            toast.error(e instanceof Error ? e.message : "Delete failed");
          }
        }}
      />
      <Dialog open={uploadOpen} onOpenChange={(o) => { setUploadOpen(o); if (!o) refresh(); }}>
        <DialogContent className="max-w-xl">
          <DialogHeader><DialogTitle>Upload PDFs to {company.name}</DialogTitle></DialogHeader>
          <UploadDropzone companyId={id} onUploaded={() => refresh()} />
        </DialogContent>
      </Dialog>
      <CompanyDownloadDialog open={dlOpen} onOpenChange={setDlOpen} company={company} years={(tree ?? []).map((y) => y.year)} />
    </div>
  );
}

function CompanyDownloadDialog({ open, onOpenChange, company, years }: { open: boolean; onOpenChange: (o: boolean) => void; company: Company; years: number[] }) {
  const [year, setYear] = useState("");
  const [month, setMonth] = useState("");
  const [versions, setVersions] = useState("both");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader><DialogTitle>Download {company.name} documents</DialogTitle></DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Year</Label>
            <NativeSelect value={year} onChange={(e) => setYear(e.target.value)}>
              <option value="">All years</option>
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </NativeSelect>
          </div>
          <div className="space-y-1.5">
            <Label>Month</Label>
            <NativeSelect value={month} onChange={(e) => setMonth(e.target.value)} disabled={!year}>
              <option value="">All months</option>
              {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
            </NativeSelect>
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label>Versions</Label>
            <NativeSelect value={versions} onChange={(e) => setVersions(e.target.value)}>
              <option value="both">Originals and edited versions (separate folders)</option>
              <option value="original">Originals only</option>
              <option value="edited">Edited versions only</option>
            </NativeSelect>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            loading={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await download(`/companies/${company.id}/download${qs({ year: year || undefined, month: month || undefined, versions })}`, "documents.zip");
                onOpenChange(false);
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "Download failed");
              } finally {
                setBusy(false);
              }
            }}
          >
            <Download /> Download ZIP
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
