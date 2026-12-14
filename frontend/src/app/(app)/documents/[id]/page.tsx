"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { ArrowLeft, ArrowLeftRight, Calculator, RefreshCw, ChevronDown, Columns2, Diff, Download, Eye, FilePen, GitCompareArrows, History, ListChecks, RotateCcw, ScanLine, ShieldCheck, SplitSquareHorizontal, UserCheck } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { api, download, fileUrl, qs } from "@/lib/api";
import { driveOcr } from "@/lib/ocr";
import { CATEGORY_LABELS, formatBytes, formatDate, isStaleAnalysis, timeAgo } from "@/lib/format";
import type { AuditEntry, ComparePage, DocumentDetail, PageResult, Version } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, ErrorBox, Notice, PageHeader, StatusBadge, ValidationList } from "@/components/common";
import { PdfViewer, type Highlight, type ZoomState } from "@/components/pdf/pdf-viewer";
import { PageCompare, type CompareMode } from "@/components/pdf/page-compare";
import { PageThumbnails, type PageMark } from "@/components/pdf/page-thumbnails";
import { AuditCalculation, CalculationTable } from "@/components/editor/calculation-table";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export default function DocumentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const { data: doc, error, reload } = useFetch<DocumentDetail>(`/documents/${id}`);
  const [restore, setRestore] = useState<Version | null>(null);
  const [redo, setRedo] = useState<Version | null>(null);
  const [tab, setTab] = useState("preview");
  const [pair, setPair] = useState<{ a: string; b: string } | null>(null);
  const compareVersions = (a: string, b: string) => {
    setPair({ a, b });
    setTab("compare");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  const [ocr, setOcr] = useState<{ done: number; total: number } | null>(null);
  const ocrBusy = ocr !== null;

  const runOcr = useCallback(async (start: boolean) => {
    setOcr({ done: 0, total: 0 });
    try {
      await driveOcr(id, { start, onProgress: (p) => setOcr({ done: p.pages_done, total: p.pages_total }) });
      toast.success("OCR finished");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "OCR failed");
    } finally {
      setOcr(null);
      reload(true);
    }
  }, [id, reload]);

  // A scanned document waiting for OCR: drive it from here (also resumes after a reload).
  const waitingForOcr = !!doc && doc.status === "analysing" && doc.needs_ocr && !doc.ocr_done && !isStaleAnalysis(doc);
  useEffect(() => {
    if (waitingForOcr && can("editor")) runOcr(false); // joins a run already in progress in this tab
  }, [waitingForOcr, can, id, runOcr]);
  useEffect(() => {
    if (doc?.status !== "analysing" || waitingForOcr) return;
    const t = setInterval(() => reload(true), 2500);
    return () => clearInterval(t);
  }, [doc?.status, waitingForOcr, reload]);

  if (error) return <ErrorBox message={error} onRetry={() => reload()} />;
  if (!doc) return <Skeleton className="h-96" />;
  const current = doc.versions.find((v) => v.id === doc.current_version_id) ?? doc.versions[doc.versions.length - 1];

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        title={doc.filename}
        description={
          <span className="flex flex-wrap items-center gap-2">
            {doc.company ? <Link className="tap hover:text-foreground" href={`/companies/${doc.company.id}`}>{doc.company.name}</Link> : "Unassigned"}
            <span aria-hidden className="h-1 w-1 rounded-full bg-border" /> {CATEGORY_LABELS[doc.category]}
            <span aria-hidden className="h-1 w-1 rounded-full bg-border" /> {doc.page_count} {doc.page_count === 1 ? "page" : "pages"}, {formatBytes(doc.file_size)}
            <StatusBadge status={doc.status} />
          </span>
        }
        actions={
          <>
            <Button variant="outline" onClick={() => download(fileUrl(doc.id, { which: "original", download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Original</Button>
            {doc.is_edited && <Button variant="outline" onClick={() => download(fileUrl(doc.id, { download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Edited</Button>}
            {can("editor") && current?.kind === "edited" && current.based_on_version_id && (
              <Button variant="outline" onClick={() => setRedo(current)} title="Apply the same edits again to the original, with the latest fixes"><RefreshCw /> Re-save with fixes</Button>
            )}
            {can("editor") && doc.needs_ocr && !doc.ocr_done && (doc.status !== "analysing" || isStaleAnalysis(doc) || ocrBusy) && (
              <Button variant="outline" loading={ocrBusy} onClick={() => runOcr(true)}>
                <ScanLine /> {ocrBusy ? (ocr!.total ? `OCR page ${Math.min(ocr!.done + 1, ocr!.total)} of ${ocr!.total}…` : "Running OCR…") : isStaleAnalysis(doc) ? "Retry OCR" : "Run OCR"}
              </Button>
            )}
            {can("editor") && <Button asChild className="order-first max-sm:basis-full sm:order-none"><Link href={`/editor/${doc.id}`}><FilePen /> Edit document</Link></Button>}
          </>
        }
      >
        <Link href="/documents" className="tap mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> All documents</Link>
      </PageHeader>

      {doc.status === "analysing" && !isStaleAnalysis(doc) && (
        <Notice className="mb-4">
          {doc.needs_ocr ? (ocr?.total ? `Recognising text with OCR: page ${Math.min(ocr.done + 1, ocr.total)} of ${ocr.total}…` : "Recognising text with OCR…") : "Analysing document…"} Keep this page open; it updates automatically.
        </Notice>
      )}
      {isStaleAnalysis(doc) && <Notice dismissible variant="warning" className="mb-4">Analysis was interrupted. Click “Retry OCR” to run it again.</Notice>}
      {doc.error && <Notice variant="error" className="mb-4">{doc.error}</Notice>}
      {doc.needs_ocr && !doc.ocr_done && doc.status !== "analysing" && (
        <Notice dismissible variant="warning" className="mb-4">This is a scanned document without selectable text. Run OCR to recognise text before editing.</Notice>
      )}
      {doc.ocr_summary && (
        <Notice dismissible variant={doc.ocr_summary.quality === "good" ? "info" : "warning"} className="mb-4">
          Text was recognised with OCR (average confidence {doc.ocr_summary.average_confidence}%, {doc.ocr_summary.low_confidence_words} low-confidence words). OCR can make mistakes, so check values before editing.
        </Notice>
      )}

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="w-full sm:w-auto">
          <TabsTrigger value="preview"><Eye /> Preview</TabsTrigger>
          {doc.versions.length > 1 && <TabsTrigger value="compare"><Columns2 /> Compare</TabsTrigger>}
          <TabsTrigger value="fields"><ListChecks /> Fields<span className="hidden sm:inline">&nbsp;& checks</span></TabsTrigger>
          <TabsTrigger value="versions"><History /> Versions <span className="rounded bg-foreground/10 px-1 text-[11px] tabular-nums">{doc.versions.length}</span></TabsTrigger>
          <TabsTrigger value="activity"><ShieldCheck /> Activity</TabsTrigger>
        </TabsList>

        <TabsContent value="preview">
          <PdfViewer src={fileUrl(doc.id, { versionId: current?.id })} reloadKey={current?.id} title={`Version ${current?.version_number} (${current?.kind})`} minHeight={640} />
        </TabsContent>

        {doc.versions.length > 1 && (
          <TabsContent value="compare">
            <VersionCompare key={pair ? `${pair.a}:${pair.b}` : "default"} doc={doc} initial={pair} />
          </TabsContent>
        )}

        <TabsContent value="fields">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader><CardTitle className="text-sm">Detected fields</CardTitle></CardHeader>
              <CardContent>
                {doc.fields.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No structured fields could be detected reliably. You can still edit any text manually in the editor.</p>
                ) : (
                  <dl className="divide-y text-sm">
                    {doc.fields.filter((f) => !f.group).map((f) => (
                      <div key={f.id} className="flex items-center justify-between gap-3 py-1.5">
                        <dt className="text-muted-foreground">{f.label}</dt>
                        <dd className="flex items-center gap-2 text-right font-medium">
                          {f.value}
                          {f.confidence < 0.7 && <Badge variant="warning">{Math.round(f.confidence * 100)}%</Badge>}
                        </dd>
                      </div>
                    ))}
                  </dl>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle className="text-sm">Invoice validation</CardTitle></CardHeader>
              <CardContent><ValidationList issues={doc.validation} /></CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="versions">
          <Card>
            <CardContent className="p-0">
              <ul className="divide-y">
                {[...doc.versions].reverse().map((v) => (
                  <li key={v.id} className="flex flex-col gap-2 p-4 sm:flex-row sm:items-start">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">Version {v.version_number}</span>
                        <Badge variant={v.kind === "original" ? "secondary" : v.kind === "restored" ? "default" : "success"} className="capitalize">{v.kind}</Badge>
                        {v.id === doc.current_version_id && <Badge variant="outline">Current</Badge>}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {formatDate(v.created_at, true)}, {v.created_by_name ?? "System"}, {formatBytes(v.file_size)}
                        {v.note ? `. ${v.note}` : ""}
                      </div>
                      {(v.approvals?.length ?? 0) > 1 && (
                        <div className="mt-1 inline-flex items-center gap-1 rounded-md bg-primary/8 px-1.5 py-0.5 text-xs text-primary">
                          <UserCheck className="h-3.5 w-3.5" /> Edited by {v.approvals![0].name}, approved by {v.approvals![1].name}
                          {v.approvals![1].note ? <span className="text-muted-foreground">: “{v.approvals![1].note}”</span> : null}
                        </div>
                      )}
                      {v.changes && v.changes.length > 0 && v.kind === "edited" && (
                        <ul className="mt-2 space-y-1 text-xs">
                          {v.changes.map((c) => (
                            <li key={c.id} className="flex flex-wrap items-center gap-1.5">
                              <span className="text-muted-foreground">p.{c.page + 1}</span>
                              <span className="rounded bg-destructive/10 px-1 text-destructive line-through">{c.original_text || "(empty)"}</span>→
                              <span className="rounded bg-success/12 px-1 text-success">{c.new_text || "(removed)"}</span>
                              {c.rule_find && <span className="text-muted-foreground">rule “{c.rule_find}”</span>}
                            </li>
                          ))}
                        </ul>
                      )}
                      {v.calculation && v.calculation.length > 0 && (
                        <details className="group mt-2">
                          <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-md px-1 py-0.5 text-xs font-medium text-primary hover:bg-primary/8">
                            <Calculator className="h-3.5 w-3.5" /> Calculation record: {v.calculation.length} figure{v.calculation.length === 1 ? "" : "s"}
                            <ChevronDown className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
                          </summary>
                          <CalculationTable className="mt-2" rows={v.calculation} layout="table" title={null}
                            csv={{ path: `/documents/${doc.id}/versions/${v.id}/calculation.csv`, filename: `${doc.filename.replace(/\.pdf$/i, "")}_v${v.version_number}_calculation.csv` }} />
                        </details>
                      )}
                    </div>
                    <div className="flex gap-2 [&>*]:flex-1 sm:[&>*]:flex-none">
                      <Button size="sm" variant="outline" onClick={() => download(fileUrl(doc.id, { versionId: v.id, download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Download</Button>
                      {v.based_on_version_id && doc.versions.some((x) => x.id === v.based_on_version_id) ? (
                        <Button size="sm" variant="outline" onClick={() => compareVersions(v.based_on_version_id!, v.id)} title="Compare with the version it was made from"><GitCompareArrows /> Compare</Button>
                      ) : v.id !== doc.current_version_id ? (
                        <Button size="sm" variant="outline" onClick={() => compareVersions(v.id, doc.current_version_id!)} title="Compare with the current version"><GitCompareArrows /> Compare</Button>
                      ) : null}
                      {can("editor") && v.id !== doc.current_version_id && (
                        <Button size="sm" variant="outline" onClick={() => setRestore(v)}><RotateCcw /> Restore</Button>
                      )}
                      {can("editor") && v.id === doc.current_version_id && v.kind === "edited" && v.based_on_version_id && (
                        <Button size="sm" variant="outline" onClick={() => setRedo(v)} title="Apply the same edits again, with the latest fixes"><RefreshCw /> Re-save with fixes</Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="activity">
          <DocumentActivity documentId={doc.id} />
        </TabsContent>
      </Tabs>

      <ConfirmDialog
        open={!!redo}
        onOpenChange={(o) => !o && setRedo(null)}
        title={`Re-save version ${redo?.version_number} with the latest fixes?`}
        description="The same edits are applied again to the PDF they were made on, with today's improvements (for example cleaner bold text). This creates a new version; the current one stays in the history."
        confirmLabel="Re-save"
        onConfirm={async () => {
          try {
            await api.post(`/documents/${doc.id}/versions/${redo!.id}/redo`);
            toast.success("Saved again with the latest fixes");
            reload(true);
          } catch (e) {
            toast.error(e instanceof Error ? e.message : "Could not save again");
          }
        }}
      />
      <ConfirmDialog
        open={!!restore}
        onOpenChange={(o) => !o && setRestore(null)}
        title={`Restore version ${restore?.version_number}?`}
        description="A new version will be created with the content of the selected version. No existing version is overwritten or deleted."
        confirmLabel="Restore"
        onConfirm={async () => {
          try {
            await api.post(`/documents/${doc.id}/versions/${restore!.id}/restore`);
            toast.success("Version restored");
            reload(true);
          } catch (e) {
            toast.error(e instanceof Error ? e.message : "Restore failed");
          }
        }}
      />
    </div>
  );
}

function VersionCompare({ doc, initial }: { doc: DocumentDetail; initial: { a: string; b: string } | null }) {
  const [a, setA] = useState(initial?.a ?? doc.versions[0].id);
  const [b, setB] = useState(initial?.b ?? doc.current_version_id ?? doc.versions[doc.versions.length - 1].id);
  const [mode, setMode] = useState<"side" | CompareMode>("side");
  const [page, setPage] = useState(0);
  const [zoom, setZoom] = useState<ZoomState>({ mode: "fit-width", scale: 1 });
  const [pdfA, setPdfA] = useState<PDFDocumentProxy | null>(null);
  const [pdfB, setPdfB] = useState<PDFDocumentProxy | null>(null);
  const { data: diff } = useFetch<{ pages: ComparePage[] }>(a !== b ? `/documents/${doc.id}/compare${qs({ a, b })}` : null);
  const va = doc.versions.find((v) => v.id === a);
  const vb = doc.versions.find((v) => v.id === b);
  const pages = useMemo(() => (a !== b ? diff?.pages : []), [a, b, diff]);
  // highlight the lines that differ, for any two versions
  const before: Highlight[] = useMemo(() => (pages ?? []).flatMap((p) => (p.removed_lines ?? []).map((l, i) => ({ id: `r${p.page}-${i}`, page: p.page, rect: l.rect, tone: "flagged" as const, label: `Removed: ${l.text}` }))), [pages]);
  const after: Highlight[] = useMemo(() => (pages ?? []).flatMap((p) => (p.added_lines ?? []).map((l, i) => ({ id: `a${p.page}-${i}`, page: p.page, rect: l.rect, tone: "approved" as const, label: `Added: ${l.text}` }))), [pages]);
  const marks: Record<number, PageMark> = {};
  for (const p of pages ?? []) marks[p.page] = { count: Math.max(p.removed.length, p.added.length), tone: "diff", label: "differences" };
  const label = (v?: Version) => (v ? `v${v.version_number}` : "");
  const options = doc.versions.map((v) => <option key={v.id} value={v.id}>Version {v.version_number} ({v.kind}{v.id === doc.current_version_id ? ", current" : ""})</option>);
  const changedPages = (pages ?? []).map((p) => p.page);
  const height = "lg:h-[calc(100dvh-260px)]";
  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-2 lg:flex-row lg:items-center">
        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-sm lg:flex">
          <NativeSelect aria-label="Before" className="lg:w-60" value={a} onChange={(e) => setA(e.target.value)}>{options}</NativeSelect>
          <Button variant="ghost" size="icon-sm" onClick={() => { setA(b); setB(a); }} aria-label="Swap versions" title="Swap"><ArrowLeftRight /></Button>
          <NativeSelect aria-label="After" className="lg:w-60" value={b} onChange={(e) => setB(e.target.value)}>{options}</NativeSelect>
        </div>
        <div className="flex-1" />
        <div className="inline-flex self-start rounded-xl border bg-card p-1" role="tablist" aria-label="Compare view">
          {([["side", "Side by side", Columns2], ["slider", "Overlay", SplitSquareHorizontal], ["diff", "Differences", Diff]] as const).map(([m, text, Icon]) => (
            <Button key={m} role="tab" aria-selected={mode === m} size="sm" variant="ghost" className={cn("h-7 gap-1.5 px-2.5", mode === m && "bg-accent text-accent-foreground")} onClick={() => setMode(m)}>
              <Icon /> {text}
            </Button>
          ))}
        </div>
      </div>
      {a === b ? (
        <Notice>Pick two different versions to compare.</Notice>
      ) : pages && (
        <div className="text-sm text-muted-foreground">
          {pages.length === 0 ? "The text of these versions is the same." : (
            <>Text differs on {changedPages.length === 1 ? "page" : "pages"} {changedPages.map((p, i) => (
              <span key={p}>{i ? ", " : ""}<button type="button" className="font-medium text-foreground underline-offset-2 hover:underline" onClick={() => setPage(p)}>{p + 1}</button></span>
            ))}.</>
          )}
        </div>
      )}
      <div className="flex gap-3">
        <PageThumbnails className={cn("hidden w-[100px] shrink-0 lg:block", height)} pdf={pdfB} page={page} onPage={setPage} marks={marks} />
        <div className="min-w-0 flex-1">
          <div className={cn("grid gap-3", mode === "side" ? "xl:grid-cols-2" : "hidden")}>
            <PdfViewer className={height} src={fileUrl(doc.id, { versionId: a })} title={`Before: ${label(va)}`} highlights={before} page={page} onPageChange={setPage} zoom={zoom} onZoomChange={setZoom} minHeight={560} onDocument={setPdfA} />
            <PdfViewer className={height} src={fileUrl(doc.id, { versionId: b })} title={`After: ${label(vb)}`} highlights={after} page={page} onPageChange={setPage} zoom={zoom} onZoomChange={setZoom} minHeight={560} onDocument={setPdfB} />
          </div>
          {mode !== "side" && (
            <div className="space-y-2">
              <PageCompare className={height} hideModeSwitch before={pdfA} after={pdfB} page={page} mode={mode} onModeChange={setMode} beforeLabel={`Before (${label(va)})`} afterLabel={`After (${label(vb)})`} minHeight={560} />
              {Math.max(pdfA?.numPages ?? 0, pdfB?.numPages ?? 0) > 1 && (
                <div className="flex items-center justify-center gap-2 text-xs text-muted-foreground lg:hidden">
                  <Button variant="outline" size="sm" disabled={page <= 0} onClick={() => setPage(page - 1)}>Previous page</Button>
                  <span className="tabular-nums">{page + 1} / {Math.max(pdfA?.numPages ?? 0, pdfB?.numPages ?? 0)}</span>
                  <Button variant="outline" size="sm" disabled={page >= Math.max(pdfA?.numPages ?? 0, pdfB?.numPages ?? 0) - 1} onClick={() => setPage(page + 1)}>Next page</Button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {pages && pages.length > 0 && (
        <Card>
          <CardHeader><CardTitle className="text-sm">Text differences by page</CardTitle></CardHeader>
          <CardContent>
            <div className="space-y-3">
              {pages.map((p) => (
                <button type="button" key={p.page} onClick={() => setPage(p.page)} className={cn("block w-full rounded-lg border p-3 text-left text-sm hover:bg-muted/40", p.page === page && "border-primary/50")}>
                  <div className="mb-1 font-medium">Page {p.page + 1}</div>
                  {p.removed.map((t, i) => <div key={`r${i}`} className="font-mono text-xs text-destructive">− {t}</div>)}
                  {p.added.map((t, i) => <div key={`a${i}`} className="font-mono text-xs text-success">+ {t}</div>)}
                </button>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function DocumentActivity({ documentId }: { documentId: string }) {
  const { data } = useFetch<PageResult<AuditEntry>>(`/audit${qs({ entity_type: "document", entity_id: documentId })}`);
  if (!data) return <Skeleton className="h-32" />;
  if (!data.items.length) return <p className="text-sm text-muted-foreground">No activity recorded.</p>;
  return (
    <Card>
      <CardContent className="p-0">
        <ul className="divide-y">
          {data.items.map((a) => (
            <li key={a.id} className="flex items-start justify-between gap-3 p-3 text-sm">
              <div>
                <div>{a.summary}</div>
                <div className="text-xs text-muted-foreground">{a.user_name}, {a.action}</div>
                <AuditCalculation details={a.details} filename={`calculation_${a.created_at.slice(0, 10)}.csv`} />
              </div>
              <span className="whitespace-nowrap text-xs text-muted-foreground" title={formatDate(a.created_at, true)}>{timeAgo(a.created_at)}</span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
