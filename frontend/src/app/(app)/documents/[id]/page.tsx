"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";
import { ArrowLeft, Columns2, Download, Eye, FilePen, History, ListChecks, RotateCcw, ScanLine, ShieldCheck } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { api, download, fileUrl, qs } from "@/lib/api";
import { driveOcr } from "@/lib/ocr";
import { CATEGORY_LABELS, formatBytes, formatDate, isStaleAnalysis, timeAgo } from "@/lib/format";
import type { AuditEntry, DocumentDetail, PageResult, Version } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { ConfirmDialog, ErrorBox, Notice, PageHeader, StatusBadge, ValidationList } from "@/components/common";
import { CompareViewer, PdfViewer, type Highlight } from "@/components/pdf/pdf-viewer";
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
            {doc.company ? <Link className="hover:text-foreground" href={`/companies/${doc.company.id}`}>{doc.company.name}</Link> : "Unassigned"}
            <span aria-hidden className="h-1 w-1 rounded-full bg-border" /> {CATEGORY_LABELS[doc.category]}
            <span aria-hidden className="h-1 w-1 rounded-full bg-border" /> {doc.page_count} {doc.page_count === 1 ? "page" : "pages"}, {formatBytes(doc.file_size)}
            <StatusBadge status={doc.status} />
          </span>
        }
        actions={
          <>
            <Button variant="outline" onClick={() => download(fileUrl(doc.id, { which: "original", download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Original</Button>
            {doc.is_edited && <Button variant="outline" onClick={() => download(fileUrl(doc.id, { download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Edited</Button>}
            {can("editor") && doc.needs_ocr && !doc.ocr_done && (doc.status !== "analysing" || isStaleAnalysis(doc) || ocrBusy) && (
              <Button variant="outline" loading={ocrBusy} onClick={() => runOcr(true)}>
                <ScanLine /> {ocrBusy ? (ocr!.total ? `OCR page ${Math.min(ocr!.done + 1, ocr!.total)} of ${ocr!.total}…` : "Running OCR…") : isStaleAnalysis(doc) ? "Retry OCR" : "Run OCR"}
              </Button>
            )}
            {can("editor") && <Button asChild className="order-first max-sm:basis-full sm:order-none"><Link href={`/editor/${doc.id}`}><FilePen /> Edit document</Link></Button>}
          </>
        }
      >
        <Link href="/documents" className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> All documents</Link>
      </PageHeader>

      {doc.status === "analysing" && !isStaleAnalysis(doc) && (
        <Notice className="mb-4">
          {doc.needs_ocr ? (ocr?.total ? `Recognising text with OCR: page ${Math.min(ocr.done + 1, ocr.total)} of ${ocr.total}…` : "Recognising text with OCR…") : "Analysing document…"} Keep this page open; it updates automatically.
        </Notice>
      )}
      {isStaleAnalysis(doc) && <Notice variant="warning" className="mb-4">Analysis was interrupted. Click “Retry OCR” to run it again.</Notice>}
      {doc.error && <Notice variant="error" className="mb-4">{doc.error}</Notice>}
      {doc.needs_ocr && !doc.ocr_done && doc.status !== "analysing" && (
        <Notice variant="warning" className="mb-4">This is a scanned document without selectable text. Run OCR to recognise text before editing.</Notice>
      )}
      {doc.ocr_summary && (
        <Notice variant={doc.ocr_summary.quality === "good" ? "info" : "warning"} className="mb-4">
          Text was recognised with OCR (average confidence {doc.ocr_summary.average_confidence}%, {doc.ocr_summary.low_confidence_words} low-confidence words). OCR can make mistakes, so check values before editing.
        </Notice>
      )}

      <Tabs defaultValue="preview">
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
            <VersionCompare doc={doc} />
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
                    </div>
                    <div className="flex gap-2 [&>*]:flex-1 sm:[&>*]:flex-none">
                      <Button size="sm" variant="outline" onClick={() => download(fileUrl(doc.id, { versionId: v.id, download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Download</Button>
                      {can("editor") && v.id !== doc.current_version_id && (
                        <Button size="sm" variant="outline" onClick={() => setRestore(v)}><RotateCcw /> Restore</Button>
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

function VersionCompare({ doc }: { doc: DocumentDetail }) {
  const [a, setA] = useState(doc.versions[0].id);
  const [b, setB] = useState(doc.current_version_id ?? doc.versions[doc.versions.length - 1].id);
  const { data: diff } = useFetch<{ pages: { page: number; removed: string[]; added: string[] }[] }>(a !== b ? `/documents/${doc.id}/compare${qs({ a, b })}` : null);
  const vb = doc.versions.find((v) => v.id === b);
  const highlights: Highlight[] = useMemo(
    () => (vb?.results ?? []).filter((r) => r.inserted_rect).map((r) => {
      const c = vb?.changes?.find((x) => x.id === r.id);
      return { id: r.id, page: c?.page ?? 0, rect: r.inserted_rect!, tone: "approved" as const, label: c ? `${c.original_text} → ${c.new_text}` : undefined };
    }),
    [vb],
  );
  const va = doc.versions.find((v) => v.id === a);
  const beforeHighlights: Highlight[] = (vb?.changes ?? []).map((c) => ({ id: c.id, page: c.page, rect: c.rect, tone: "pending" as const, label: c.original_text }));
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-[auto_1fr] items-center gap-2 text-sm sm:flex sm:flex-wrap">
        <span>Compare</span>
        <NativeSelect className="sm:w-56" value={a} onChange={(e) => setA(e.target.value)}>
          {doc.versions.map((v) => <option key={v.id} value={v.id}>Version {v.version_number} ({v.kind})</option>)}
        </NativeSelect>
        <span>with</span>
        <NativeSelect className="sm:w-56" value={b} onChange={(e) => setB(e.target.value)}>
          {doc.versions.map((v) => <option key={v.id} value={v.id}>Version {v.version_number} ({v.kind})</option>)}
        </NativeSelect>
      </div>
      <CompareViewer
        left={{ src: fileUrl(doc.id, { versionId: a }), title: `Before · v${va?.version_number}`, highlights: vb?.based_on_version_id === a ? beforeHighlights : [] }}
        right={{ src: fileUrl(doc.id, { versionId: b }), title: `After · v${vb?.version_number}`, highlights: vb?.based_on_version_id === a ? highlights : [] }}
      />
      {diff && (
        <Card>
          <CardHeader><CardTitle className="text-sm">Text differences by page</CardTitle></CardHeader>
          <CardContent>
            {diff.pages.length === 0 ? (
              <p className="text-sm text-muted-foreground">No text differences.</p>
            ) : (
              <div className="space-y-3">
                {diff.pages.map((p) => (
                  <div key={p.page} className="rounded-lg border p-3 text-sm">
                    <div className="mb-1 font-medium">Page {p.page + 1}</div>
                    {p.removed.map((t, i) => <div key={`r${i}`} className="font-mono text-xs text-destructive">− {t}</div>)}
                    {p.added.map((t, i) => <div key={`a${i}`} className="font-mono text-xs text-success">+ {t}</div>)}
                  </div>
                ))}
              </div>
            )}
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
              </div>
              <span className="whitespace-nowrap text-xs text-muted-foreground" title={formatDate(a.created_at, true)}>{timeAgo(a.created_at)}</span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
