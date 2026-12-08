"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { ArrowDown, ArrowUp, Download, Eye, FilePen, FileStack, FolderInput, Layers, MoreHorizontal, Pencil, ScanLine, Trash2 } from "lucide-react";
import { api, download, fileUrl, qs } from "@/lib/api";
import { CATEGORY_LABELS, formatBytes, formatDate } from "@/lib/format";
import type { Category, DocumentItem, PageResult } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, EmptyState, ErrorBox, StatusBadge } from "@/components/common";
import { CompanySelect } from "@/components/company-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox, Skeleton } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { PdfViewer } from "@/components/pdf/pdf-viewer";

export interface DocumentFilters {
  q?: string;
  company_id?: string | null;
  unassigned?: boolean;
  category?: string;
  status?: string;
  edited?: string;
  year?: number | null;
  month?: number | null;
  date_from?: string;
  date_to?: string;
}

export function DocumentTable({ filters, reloadKey, hideCompany }: { filters: DocumentFilters; reloadKey?: number; hideCompany?: boolean }) {
  const router = useRouter();
  const { can } = useAuth();
  const [sort, setSort] = useState("-created_at");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<PageResult<DocumentItem> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<DocumentItem | null>(null);
  const [rename, setRename] = useState<DocumentItem | null>(null);
  const [move, setMove] = useState<DocumentItem | null>(null);
  const [remove, setRemove] = useState<DocumentItem | null>(null);
  const [tick, setTick] = useState(0);
  const pageSize = 25;

  const query = useMemo(
    () =>
      qs({
        ...filters,
        company_id: filters.company_id ?? undefined,
        unassigned: filters.unassigned || undefined,
        year: filters.year ?? undefined,
        month: filters.month ?? undefined,
        sort,
        page,
        page_size: pageSize,
      }),
    [filters, sort, page],
  );

  useEffect(() => setPage(1), [filters]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .get<PageResult<DocumentItem>>(`/documents${query}`)
      .then((d) => {
        if (!cancelled) {
          setData(d);
          setError(null);
        }
      })
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [query, reloadKey, tick]);

  // poll while documents are being analysed / processed
  useEffect(() => {
    if (!data?.items.some((d) => d.status === "analysing" || d.status === "processing")) return;
    const t = setTimeout(() => setTick((x) => x + 1), 2500);
    return () => clearTimeout(t);
  }, [data]);

  const items = data?.items ?? [];
  const allSelected = items.length > 0 && items.every((d) => selected.has(d.id));
  const toggleSort = (col: string) => setSort(sort === `-${col}` ? col : `-${col}`);
  const sortIcon = (col: string) => (sort === `-${col}` ? <ArrowDown className="inline h-3 w-3" /> : sort === col ? <ArrowUp className="inline h-3 w-3" /> : null);

  const bulkDownload = async (version: "current" | "original" | "edited") => {
    try {
      await download("/documents/download", "documents.zip", { method: "POST", json: { ids: [...selected], version } });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Download failed");
    }
  };

  const startBulk = async () => {
    try {
      const job = await api.post<{ id: string }>("/jobs", { kind: "bulk", document_ids: [...selected], company_id: filters.company_id ?? null });
      router.push(`/bulk/${job.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not create batch");
    }
  };

  return (
    <div className="space-y-3">
      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-primary/5 px-3 py-2 text-sm">
          <span className="font-medium">{selected.size} selected</span>
          <div className="flex-1" />
          <Button size="sm" variant="outline" onClick={() => bulkDownload("current")}><Download /> Download ZIP</Button>
          <Button size="sm" variant="outline" onClick={() => bulkDownload("edited")}>Edited only</Button>
          <Button size="sm" variant="outline" onClick={() => bulkDownload("original")}>Originals only</Button>
          {can("editor") && <Button size="sm" onClick={startBulk}><Layers /> Bulk edit selected</Button>}
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
        </div>
      )}
      {error && <ErrorBox message={error} onRetry={() => setTick((x) => x + 1)} />}
      <div className="overflow-hidden rounded-xl border bg-card">
        <Table>
          <THead>
            <TR className="hover:bg-transparent">
              <TH className="w-10">
                <Checkbox
                  checked={allSelected ? true : selected.size > 0 && items.some((d) => selected.has(d.id)) ? "indeterminate" : false}
                  onCheckedChange={() => {
                    const next = new Set(selected);
                    if (allSelected) items.forEach((d) => next.delete(d.id));
                    else items.forEach((d) => next.add(d.id));
                    setSelected(next);
                  }}
                  aria-label="Select all"
                />
              </TH>
              <TH><button onClick={() => toggleSort("filename")}>File name {sortIcon("filename")}</button></TH>
              {!hideCompany && <TH>Company</TH>}
              <TH>Category</TH>
              <TH><button onClick={() => toggleSort("invoice_number")}>Invoice no. {sortIcon("invoice_number")}</button></TH>
              <TH><button onClick={() => toggleSort("invoice_date")}>Invoice date {sortIcon("invoice_date")}</button></TH>
              <TH><button onClick={() => toggleSort("created_at")}>Uploaded {sortIcon("created_at")}</button></TH>
              <TH><button onClick={() => toggleSort("last_edited_at")}>Last edited {sortIcon("last_edited_at")}</button></TH>
              <TH>Status</TH>
              <TH className="text-right"><button onClick={() => toggleSort("file_size")}>Size {sortIcon("file_size")}</button></TH>
              <TH className="w-10" />
            </TR>
          </THead>
          <TBody>
            {loading && !data &&
              Array.from({ length: 6 }).map((_, i) => (
                <TR key={i}><TD colSpan={11}><Skeleton className="h-6" /></TD></TR>
              ))}
            {items.map((d) => (
              <TR key={d.id} data-state={selected.has(d.id) ? "selected" : undefined}>
                <TD>
                  <Checkbox
                    checked={selected.has(d.id)}
                    onCheckedChange={(v) => {
                      const next = new Set(selected);
                      if (v) next.add(d.id);
                      else next.delete(d.id);
                      setSelected(next);
                    }}
                    aria-label={`Select ${d.filename}`}
                  />
                </TD>
                <TD className="max-w-72">
                  <Link href={`/documents/${d.id}`} className="block truncate font-medium hover:text-primary">{d.filename}</Link>
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    {d.page_count} page{d.page_count === 1 ? "" : "s"}
                    {d.is_edited && <Badge variant="success" className="py-0">Edited</Badge>}
                    {d.is_scanned && <Badge variant="warning" className="py-0"><ScanLine /> {d.ocr_done ? "OCR" : "Scanned"}</Badge>}
                  </div>
                </TD>
                {!hideCompany && <TD className="max-w-48 truncate">{d.company ? <Link className="hover:text-primary" href={`/companies/${d.company.id}`}>{d.company.name}</Link> : <span className="text-muted-foreground">Unassigned</span>}</TD>}
                <TD className="whitespace-nowrap">{CATEGORY_LABELS[d.category]}</TD>
                <TD className="whitespace-nowrap font-mono text-xs">{d.invoice_number ?? "—"}</TD>
                <TD className="whitespace-nowrap">{formatDate(d.invoice_date)}</TD>
                <TD className="whitespace-nowrap">{formatDate(d.created_at)}</TD>
                <TD className="whitespace-nowrap">{formatDate(d.last_edited_at)}</TD>
                <TD><StatusBadge status={d.status} /></TD>
                <TD className="whitespace-nowrap text-right tabular-nums">{formatBytes(d.file_size)}</TD>
                <TD>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon-sm" aria-label="Actions"><MoreHorizontal /></Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setPreview(d)}><Eye /> Preview</DropdownMenuItem>
                      {can("editor") && <DropdownMenuItem onClick={() => router.push(`/editor/${d.id}`)}><FilePen /> Edit</DropdownMenuItem>}
                      <DropdownMenuItem onClick={() => download(fileUrl(d.id, { download: true }), d.filename).catch((e) => toast.error(e.message))}><Download /> Download{d.is_edited ? " edited" : ""}</DropdownMenuItem>
                      {d.is_edited && <DropdownMenuItem onClick={() => download(fileUrl(d.id, { which: "original", download: true }), d.filename).catch((e) => toast.error(e.message))}><Download /> Download original</DropdownMenuItem>}
                      {can("editor") && (
                        <>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem onClick={() => setRename(d)}><Pencil /> Rename / category</DropdownMenuItem>
                          <DropdownMenuItem onClick={() => setMove(d)}><FolderInput /> Move to company</DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem destructive onClick={() => setRemove(d)}><Trash2 /> Delete</DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
        {!loading && items.length === 0 && (
          <EmptyState icon={FileStack} title="No documents found" description="Upload PDFs or adjust your filters." className="m-4" />
        )}
      </div>
      {data && data.total > pageSize && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, data.total)} of {data.total}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button size="sm" variant="outline" disabled={page * pageSize >= data.total} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        </div>
      )}

      <Dialog open={!!preview} onOpenChange={(o) => !o && setPreview(null)}>
        <DialogContent className="max-w-4xl p-3 sm:p-4">
          <DialogHeader><DialogTitle className="pr-8 text-base">{preview?.filename}</DialogTitle></DialogHeader>
          {preview && <PdfViewer src={fileUrl(preview.id)} minHeight={560} />}
        </DialogContent>
      </Dialog>

      <RenameDialog doc={rename} onClose={() => setRename(null)} onSaved={() => setTick((x) => x + 1)} />
      <MoveDialog doc={move} onClose={() => setMove(null)} onSaved={() => setTick((x) => x + 1)} />
      <ConfirmDialog
        open={!!remove}
        onOpenChange={(o) => !o && setRemove(null)}
        title="Delete document?"
        destructive
        confirmLabel="Delete permanently"
        description={<>This permanently deletes <b>{remove?.filename}</b> including its original and all edited versions. This cannot be undone.</>}
        onConfirm={async () => {
          try {
            await api.delete(`/documents/${remove!.id}?confirm=true`);
            toast.success("Document deleted");
            setTick((x) => x + 1);
          } catch (e) {
            toast.error(e instanceof Error ? e.message : "Delete failed");
          }
        }}
      />
    </div>
  );
}

function RenameDialog({ doc, onClose, onSaved }: { doc: DocumentItem | null; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState("");
  const [category, setCategory] = useState<Category>("other");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (doc) {
      setName(doc.filename);
      setCategory(doc.category);
    }
  }, [doc]);
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Rename document</DialogTitle></DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1.5"><Label>File name</Label><Input value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="space-y-1.5">
            <Label>Category</Label>
            <NativeSelect value={category} onChange={(e) => setCategory(e.target.value as Category)}>
              {Object.entries(CATEGORY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </NativeSelect>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            loading={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await api.patch(`/documents/${doc!.id}`, { filename: name, category });
                toast.success("Document updated");
                onSaved();
                onClose();
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "Update failed");
              } finally {
                setBusy(false);
              }
            }}
          >
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function MoveDialog({ doc, onClose, onSaved }: { doc: DocumentItem | null; onClose: () => void; onSaved: () => void }) {
  const [company, setCompany] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (doc) setCompany(doc.company_id);
  }, [doc]);
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Move document</DialogTitle></DialogHeader>
        <p className="text-sm text-muted-foreground">
          Move <b className="text-foreground">{doc?.filename}</b> and all of its versions to another company folder.
        </p>
        <CompanySelect value={company} onChange={setCompany} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            loading={busy}
            disabled={company === doc?.company_id}
            onClick={async () => {
              setBusy(true);
              try {
                await api.post(`/documents/${doc!.id}/move`, { company_id: company });
                toast.success("Document moved");
                onSaved();
                onClose();
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "Move failed");
              } finally {
                setBusy(false);
              }
            }}
          >
            Move
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
