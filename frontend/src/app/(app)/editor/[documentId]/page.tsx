"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";
import { ArrowLeft, CheckCircle2, Columns2, Download, Eye, FileSearch, ListChecks, Pencil, Plus, Replace, Save, ScanLine, Search, Type } from "lucide-react";
import { api, download, fileUrl } from "@/lib/api";
import { isStaleAnalysis } from "@/lib/format";
import { driveOcr } from "@/lib/ocr";
import type { Change, ChangeResult, DetectedField, DocumentDetail, JobDetail, JobItem, TextLine } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useAuth } from "@/components/auth-provider";
import { ErrorBox, Notice, StatusBadge, ValidationList } from "@/components/common";
import { ChangeDetail, ChangeList, DecisionBar } from "@/components/editor/change-panels";
import { changeTone, changesKey, itemApi } from "@/components/editor/item-actions";
import { CompareViewer, PdfViewer, type Highlight } from "@/components/pdf/pdf-viewer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner, Switch } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

type Selection =
  | { kind: "change"; id: string }
  | { kind: "field"; field: DetectedField }
  | { kind: "area"; page: number; rect: number[]; text: string; columns?: number; loading?: boolean }
  | null;

type ViewMode = "original" | "preview" | "compare";

export default function SingleEditorPage() {
  const { documentId } = useParams<{ documentId: string }>();
  const { can } = useAuth();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [fields, setFields] = useState<DetectedField[]>([]);
  const [lines, setLines] = useState<TextLine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [ocr, setOcr] = useState<{ done: number; total: number } | null>(null);
  const ocrBusy = ocr !== null;
  const detailRef = useRef<HTMLDivElement>(null);
  // Below the lg breakpoint the panels are stacked: bring the editor panel into
  // view when a field, line or area is picked, so it's obvious what to do next.
  useEffect(() => {
    if (!selection || window.matchMedia("(min-width: 1024px)").matches) return;
    detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selection]);
  const [view, setView] = useState<ViewMode>("original");
  const [page, setPage] = useState(0);
  const [results, setResults] = useState<ChangeResult[]>([]);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);
  const [startKey, setStartKey] = useState(0);

  const item: JobItem | undefined = job?.items[0];
  const ia = useMemo(() => (job && item ? itemApi(job.id, item.id) : null), [job, item]);
  const changes = useMemo(() => item?.changes ?? [], [item]);
  const key = useMemo(() => changesKey(changes), [changes]);
  const completed = job?.status === "completed";

  // start or resume an editing job for this document
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const d = await api.get<DocumentDetail>(`/documents/${documentId}`);
        if (cancelled) return;
        setDoc(d);
        if (!can("editor")) return;
        const j = await api.post<JobDetail>("/jobs", { kind: "single", document_ids: [documentId] });
        if (cancelled) return;
        setJob(j);
        const it = j.items[0];
        const [f, t] = await Promise.all([
          api.get<DetectedField[]>(`/jobs/${j.id}/items/${it.id}/fields`),
          api.get<{ lines: TextLine[] }>(`/documents/${documentId}/text?version_id=${it.base_version_id}`),
        ]);
        if (!cancelled) {
          setFields(f);
          setLines(t.lines);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not open the editor");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [documentId, can, startKey]);

  // refresh preview results whenever the change set changes
  useEffect(() => {
    if (!ia || !changes.length || completed) {
      setResults([]);
      return;
    }
    let cancelled = false;
    const t = setTimeout(() => {
      api.get<ChangeResult[]>(ia.resultsUrl(key)).then((r) => !cancelled && setResults(r)).catch(() => undefined);
    }, 150);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [ia, key, changes.length, completed]);

  const updateItem = useCallback((it: JobItem) => setJob((j) => (j ? { ...j, items: [it] } : j)), []);

  const runOcr = useCallback(async (start: boolean) => {
    setOcr({ done: 0, total: 0 });
    try {
      await driveOcr(documentId, { start, onProgress: (p) => setOcr({ done: p.pages_done, total: p.pages_total }) });
      toast.success("OCR finished — detected fields are ready to edit");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "OCR failed");
    } finally {
      setOcr(null);
      setJob(null);
      setSelection(null);
      setStartKey((k) => k + 1);
    }
  }, [documentId]);
  // Scanned PDF waiting for OCR (e.g. just uploaded): run it from here.
  const waitingForOcr = !!doc && doc.status === "analysing" && doc.needs_ocr && !doc.ocr_done && !isStaleAnalysis(doc);
  useEffect(() => {
    if (waitingForOcr && can("editor")) runOcr(false); // joins a run already in progress in this tab
  }, [waitingForOcr, can, documentId, runOcr]);
  const run = async (fn: () => Promise<JobItem>, success?: string) => {
    setBusy(true);
    try {
      const it = await fn();
      updateItem(it);
      if (success) toast.success(success);
      return it;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Action failed");
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!job || !item) return;
    setSaving(true);
    try {
      const j = await api.post<JobDetail>(`/jobs/${job.id}/items/${item.id}/commit`);
      setJob(j);
      setDoc(await api.get<DocumentDetail>(`/documents/${documentId}`));
      setView("compare");
      toast.success("Edited PDF saved as a new version");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Saving failed");
    } finally {
      setSaving(false);
    }
  };

  const resultFor = (id: string) => results.find((r) => r.id === id);
  const activeChange = selection?.kind === "change" ? changes.find((c) => c.id === selection.id) : undefined;

  // ---- highlights
  const originalHighlights: Highlight[] = useMemo(() => {
    const hs: Highlight[] = changes.map((c) => ({
      id: `c:${c.id}`,
      page: c.page,
      rect: c.rect,
      tone: changeTone(c),
      label: `${c.original_text} → ${c.new_text}`,
      active: activeChange?.id === c.id,
    }));
    const changed = new Set(changes.map((c) => `${c.page}:${c.rect.join(",")}`));
    fields.filter((f) => !changed.has(`${f.page}:${f.rect.join(",")}`)).forEach((f) =>
      hs.push({ id: `f:${f.id}`, page: f.page, rect: f.rect, tone: "field", label: `${f.label}: ${f.value}`, active: selection?.kind === "field" && selection.field.id === f.id }),
    );
    if (selection?.kind === "area") hs.push({ id: "area", page: selection.page, rect: selection.rect, tone: "info", active: true });
    return hs;
  }, [changes, fields, selection, activeChange]);

  const previewHighlights: Highlight[] = useMemo(
    () =>
      results
        .filter((r) => r.inserted_rect)
        .map((r) => {
          const c = changes.find((x) => x.id === r.id);
          return { id: `c:${r.id}`, page: c?.page ?? 0, rect: r.inserted_rect!, tone: c ? changeTone(c) : "info", label: c?.new_text, active: activeChange?.id === r.id };
        }),
    [results, changes, activeChange],
  );

  const onHighlight = (hid: string) => {
    if (hid.startsWith("c:")) setSelection({ kind: "change", id: hid.slice(2) });
    else if (hid.startsWith("f:")) {
      const f = fields.find((x) => x.id === hid.slice(2));
      if (f) setSelection({ kind: "field", field: f });
    }
  };

  const onSelectArea = (p: number, rect: number[]) => {
    // Quick preview from the text index, then the exact text the server will edit:
    // only what is inside the box, with its lines and columns kept apart.
    const inside = lines.filter((l) => l.page === p && l.bbox[0] < rect[2] && l.bbox[2] > rect[0] && l.bbox[1] < rect[3] && l.bbox[3] > rect[1]);
    setSelection({ kind: "area", page: p, rect, text: inside.map((l) => l.text).join("\n"), loading: !!ia });
    ia?.regionText(p, rect)
      .then((r) => setSelection((cur) => (cur?.kind === "area" && cur.rect === rect ? { ...cur, text: r.text, columns: r.columns, loading: false } : cur)))
      .catch(() => setSelection((cur) => (cur?.kind === "area" && cur.rect === rect ? { ...cur, loading: false } : cur)));
  };

  if (error) return <ErrorBox message={error} onRetry={() => { setError(null); setStartKey((k) => k + 1); }} />;
  if (!doc) return <div className="flex h-96 items-center justify-center"><Spinner className="h-6 w-6" /></div>;
  if (!can("editor")) return <Notice variant="warning">Your role does not allow editing documents.</Notice>;

  const scannedWithoutOcr = doc.needs_ocr && !doc.ocr_done;
  const pending = changes.filter((c) => c.status === "pending").length;
  const approved = changes.filter((c) => c.status === "approved").length;
  const originalSrc = item ? fileUrl(doc.id, { versionId: item.base_version_id ?? undefined }) : null;
  const previewSrc = ia ? ia.previewUrl(key) : null;
  const resultVersion = item?.result_version_id ? doc.versions.find((v) => v.id === item.result_version_id) : undefined;

  return (
    <div className="mx-auto max-w-[1600px]">
      {/* header */}
      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="min-w-0 flex-1">
          <Link href={`/documents/${doc.id}`} className="mb-1 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> Document details</Link>
          <h1 className="truncate text-[22px] font-bold tracking-[-0.02em] sm:text-[26px]">{doc.filename}</h1>
          <div className="mt-0.5 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            {doc.company?.name ?? "Unassigned"}, {doc.page_count} {doc.page_count === 1 ? "page" : "pages"} <StatusBadge status={doc.status} />
          </div>
        </div>
        <div className="sticky top-14 z-10 -mx-4 flex items-center gap-2 border-b bg-background/95 px-4 py-2 backdrop-blur md:static md:mx-0 md:border-0 md:bg-transparent md:p-0">
          <div className="grid flex-1 grid-cols-3 rounded-xl border bg-card p-1 md:inline-flex md:flex-none" role="tablist" aria-label="View">
            {([["original", "Original", "Original", Eye], ["preview", "Edited preview", "Preview", FileSearch], ["compare", "Side by side", "Compare", Columns2]] as const).map(([v, label, short, Icon]) => (
              <Button key={v} role="tab" aria-selected={view === v} size="sm" variant="ghost" className={cn("h-8 gap-1.5 px-2 md:h-7 md:px-3", view === v && "bg-accent text-accent-foreground")} onClick={() => setView(v)} disabled={v !== "original" && !changes.length && !completed}>
                <Icon /> <span className="lg:hidden">{short}</span><span className="hidden lg:inline">{label}</span>
              </Button>
            ))}
          </div>
          {!completed && (
            <Button onClick={save} loading={saving} disabled={!approved || pending > 0} title={pending ? "Approve or reject all pending changes first" : undefined}>
              <Save /> <span className="hidden sm:inline">Save edited PDF</span><span className="sm:hidden">Save</span>
            </Button>
          )}
        </div>
      </div>

      {scannedWithoutOcr && (
        <Notice variant="warning" className="mb-3">
          This PDF is scanned and has no selectable text. {doc.status === "analysing" && !isStaleAnalysis(doc) && !ocrBusy ? "OCR is running…" : (
            <Button size="sm" variant="outline" className="ml-2 h-7" loading={ocrBusy} onClick={() => runOcr(true)}>
              <ScanLine /> {ocrBusy ? (ocr!.total ? `OCR page ${Math.min(ocr!.done + 1, ocr!.total)} of ${ocr!.total}…` : "Running OCR…") : isStaleAnalysis(doc) ? "Retry OCR" : "Run OCR"}
            </Button>
          )} You can still select an area manually; replacements on scanned pages are placed as overlays.
        </Notice>
      )}
      {doc.ocr_done && (
        <Notice className="mb-3">Text on this document was recognised with OCR ({doc.ocr_summary?.average_confidence}% average confidence). Check every detected value; replacements are placed as overlays.</Notice>
      )}

      {completed && item && (
        <Card className="mb-4 border-success/40 bg-success/5 p-4">
          <div className="flex flex-col gap-3 md:flex-row md:items-center">
            <CheckCircle2 className="h-6 w-6 text-success" />
            <div className="flex-1">
              <div className="font-medium">Saved as version {resultVersion?.version_number}. The original PDF is unchanged.</div>
              {item.status === "requires_review" && <div className="text-sm text-amber-700 dark:text-amber-300">Some changes were flagged while saving. Check the result.</div>}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => download(fileUrl(doc.id, { versionId: item.result_version_id!, download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Download edited PDF</Button>
              <Button variant="outline" onClick={() => download(fileUrl(doc.id, { which: "original", download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Original</Button>
              <Button onClick={() => { setJob(null); setSelection(null); setView("original"); setStartKey((k) => k + 1); }}><Pencil /> Edit again</Button>
            </div>
          </div>
          {item.validation && <div className="mt-3"><ValidationList issues={item.validation} compact /></div>}
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[300px_minmax(0,1fr)_340px]">
        {/* left panel */}
        <Card className="order-3 flex max-h-[70dvh] flex-col overflow-hidden lg:order-2 lg:max-h-[calc(100dvh-170px)] xl:order-1">
          <Tabs defaultValue="fields" className="flex min-h-0 flex-1 flex-col">
            <TabsList className="m-2 grid h-auto grid-cols-4 overflow-visible">
              <TabsTrigger value="fields" title="Detected fields" className="h-auto flex-col gap-0.5 px-1 py-1.5 text-[11px]"><ListChecks className="!size-4" /> Fields</TabsTrigger>
              <TabsTrigger value="text" title="All text" className="h-auto flex-col gap-0.5 px-1 py-1.5 text-[11px]"><Type className="!size-4" /> Text</TabsTrigger>
              <TabsTrigger value="replace" title="Search and replace" className="h-auto flex-col gap-0.5 px-1 py-1.5 text-[11px]"><Replace className="!size-4" /> Replace</TabsTrigger>
              <TabsTrigger value="changes" title="Changes" className="h-auto flex-col gap-0.5 px-1 py-1.5 text-[11px]">
                <span className={cn("flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold tabular-nums", changes.length ? "bg-highlight text-highlight-foreground" : "bg-foreground/10")}>{changes.length}</span> Changes
              </TabsTrigger>
            </TabsList>
            <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
              <TabsContent value="fields" className="mt-0">
                <FieldPanel fields={fields} changes={changes} selectedId={selection?.kind === "field" ? selection.field.id : null} onSelect={(f) => { setSelection({ kind: "field", field: f }); setPage(f.page); }} />
              </TabsContent>
              <TabsContent value="text" className="mt-0">
                <TextPanel lines={lines} onSelect={(l) => { setPage(l.page); setSelection({ kind: "area", page: l.page, rect: [l.bbox[0] - 0.5, l.bbox[1] - 0.5, l.bbox[2] + 0.5, l.bbox[3] + 0.5], text: l.text }); }} />
              </TabsContent>
              <TabsContent value="replace" className="mt-0">
                <FindReplacePanel disabled={completed || !ia} onSubmit={async (body) => { const it = await run(() => ia!.findReplace(body)); if (it) toast.success(`${it.changes.length - changes.length} match(es) added for review`); }} />
              </TabsContent>
              <TabsContent value="changes" className="mt-0">
                <ChangeList changes={changes} activeId={activeChange?.id} readOnly={completed} onSelect={(c) => { setSelection({ kind: "change", id: c.id }); setPage(c.page); }} onDecide={(c, s) => run(() => ia!.update(c.id, { status: s }))} />
              </TabsContent>
            </div>
          </Tabs>
        </Card>

        {/* viewer */}
        <div className="order-1 min-w-0 space-y-2 lg:row-span-2 xl:order-2 xl:row-span-1">
          {changes.length > 0 && !completed && (
            <Card className="px-3 py-2">
              <DecisionBar
                changes={changes}
                busy={busy}
                onApproveUnflagged={() => run(() => ia!.decide("approved", { only_unflagged: true }))}
                onApproveAll={() => run(() => ia!.decide("approved"))}
                onRejectAll={() => run(() => ia!.decide("rejected", { change_ids: changes.filter((c) => c.status === "pending").map((c) => c.id) }))}
              />
            </Card>
          )}
          {view === "compare" ? (
            <CompareViewer
              minHeight={680}
              left={{ src: originalSrc, title: "Original", highlights: originalHighlights.filter((h) => h.id.startsWith("c:")), onHighlightClick: onHighlight }}
              right={{
                src: completed && item?.result_version_id ? fileUrl(doc.id, { versionId: item.result_version_id }) : previewSrc,
                reloadKey: completed ? item?.result_version_id ?? "" : key,
                title: completed ? "Saved result" : "Edited preview",
                highlights: previewHighlights,
                onHighlightClick: onHighlight,
              }}
            />
          ) : view === "preview" ? (
            <PdfViewer src={previewSrc} reloadKey={key} title="Edited preview (pending + approved changes)" highlights={previewHighlights} onHighlightClick={onHighlight} page={page} onPageChange={setPage} minHeight={720} />
          ) : (
            <PdfViewer
              src={originalSrc}
              title="Original"
              highlights={originalHighlights}
              onHighlightClick={onHighlight}
              selectable={!completed}
              onSelectArea={onSelectArea}
              page={page}
              onPageChange={setPage}
              minHeight={720}
            />
          )}
          <div className="flex flex-wrap gap-3 px-1 text-[11px] text-muted-foreground">
            <Legend className="border-sky-500 bg-sky-400/20" label="Detected field" />
            <Legend className="border-amber-500 bg-amber-400/25" label="Pending change" />
            <Legend className="border-red-500 bg-red-500/20" label="Needs review" />
            <Legend className="border-emerald-600 bg-emerald-500/25" label="Approved" />
            <Legend className="border-dashed border-zinc-400" label="Rejected" />
          </div>
        </div>

        {/* right panel */}
        <Card ref={detailRef} className="order-2 scroll-mt-32 p-4 lg:order-3 lg:max-h-[calc(100dvh-170px)] lg:overflow-y-auto md:scroll-mt-6">
          {!item ? (
            <Spinner />
          ) : selection?.kind === "change" && activeChange ? (
            <ChangeDetail jobId={job!.id} itemId={item.id} change={activeChange} result={resultFor(activeChange.id)} onUpdated={updateItem} readOnly={completed} />
          ) : selection?.kind === "field" ? (
            <FieldEditor
              field={selection.field}
              existing={changes.find((c) => (c as Change & { field_id?: string }).field_id === selection.field.id)}
              disabled={completed}
              onSubmit={async (value) => {
                const it = await run(() => ia!.addField(selection.field.id, value), "Change added. Review it before saving");
                const created = it?.changes.find((c) => (c as Change & { field_id?: string }).field_id === selection.field.id);
                if (created) setSelection({ kind: "change", id: created.id });
              }}
            />
          ) : selection?.kind === "area" ? (
            <AreaEditor
              selection={selection}
              disabled={completed}
              scanned={doc.is_scanned}
              onSubmit={async (value, mode) => {
                const before = new Set(changes.map((c) => c.id));
                const it = await run(() => ia!.addRegion(selection.page, selection.rect, value, mode), "Change added. Review it before saving");
                const created = it?.changes.find((c) => !before.has(c.id));
                if (created) setSelection({ kind: "change", id: created.id });
              }}
            />
          ) : (
            <div className="space-y-4 text-sm">
              <div className="font-semibold">How to edit</div>
              <ol className="list-decimal space-y-2 pl-4 text-muted-foreground">
                <li>Click a <span className="text-sky-600">detected field</span> on the page or in the <b>Fields</b> tab.</li>
                <li>Or use <b>All text</b> to pick any line, or <b>Select area</b> in the viewer when detection fails.</li>
                <li>Use <b>Search & replace</b> for repeated text.</li>
                <li>Check the <b>Edited preview</b> or <b>Side by side</b> view.</li>
                <li>Approve or reject every change, then <b>Save edited PDF</b>.</li>
              </ol>
              <div className="font-semibold">Invoice checks</div>
              <ValidationList issues={doc.validation} compact />
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function Legend({ className, label }: { className: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`inline-block h-3 w-4 rounded-[2px] border-[1.5px] ${className}`} />
      {label}
    </span>
  );
}

const GROUPS: { title: string; types: string[] }[] = [
  { title: "Invoice", types: ["invoice_number", "invoice_date", "due_date", "reference", "payment_terms"] },
  { title: "Parties", types: ["company_name", "customer_name", "address", "postal_code", "city", "email", "phone"] },
  { title: "Registration & bank", types: ["vat_number", "kvk_number", "iban", "bic"] },
  { title: "Amounts", types: ["subtotal", "vat_percentage", "vat_amount", "total"] },
];

function FieldPanel({ fields, changes, selectedId, onSelect }: { fields: DetectedField[]; changes: Change[]; selectedId: string | null; onSelect: (f: DetectedField) => void }) {
  if (!fields.length)
    return <p className="py-6 text-center text-sm text-muted-foreground">No fields could be detected reliably. Use the All text tab or select an area on the page.</p>;
  const changedIds = new Set(changes.map((c) => (c as Change & { field_id?: string }).field_id).filter(Boolean));
  const rows = [...new Set(fields.filter((f) => f.group).map((f) => f.group!))];
  const Row = ({ f }: { f: DetectedField }) => (
    <button
      onClick={() => onSelect(f)}
      className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent ${selectedId === f.id ? "bg-accent" : ""}`}
    >
      <span className="w-28 shrink-0 truncate text-xs text-muted-foreground">{f.label}</span>
      <span className="min-w-0 flex-1 truncate">{f.value}</span>
      {changedIds.has(f.id) && <Badge variant="warning" className="px-1.5">edited</Badge>}
      {f.confidence < 0.7 && <Badge variant="muted" className="px-1.5">{Math.round(f.confidence * 100)}%</Badge>}
    </button>
  );
  return (
    <div className="space-y-3">
      {GROUPS.map((g) => {
        const fs = fields.filter((f) => !f.group && g.types.includes(f.field_type));
        if (!fs.length) return null;
        return (
          <div key={g.title}>
            <div className="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{g.title}</div>
            {fs.map((f) => <Row key={f.id} f={f} />)}
          </div>
        );
      })}
      {rows.length > 0 && (
        <div>
          <div className="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Line items</div>
          {rows.map((r) => (
            <div key={r} className="mb-1 rounded-md border">
              {fields.filter((f) => f.group === r).map((f) => <Row key={f.id} f={f} />)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function TextPanel({ lines, onSelect }: { lines: TextLine[]; onSelect: (l: TextLine) => void }) {
  const [q, setQ] = useState("");
  const filtered = lines.filter((l) => l.text && l.text.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="space-y-2">
      <div className="relative">
        <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input className="h-8 pl-8 text-xs" placeholder="Filter text…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {!lines.length && <p className="py-6 text-center text-sm text-muted-foreground">No selectable text on this document.</p>}
      <ul className="space-y-0.5">
        {filtered.slice(0, 400).map((l) => (
          <li key={l.index}>
            <button className="flex w-full gap-2 rounded px-2 py-1 text-left text-xs hover:bg-accent" onClick={() => onSelect(l)}>
              <span className="w-6 shrink-0 text-muted-foreground">p{l.page + 1}</span>
              <span className="min-w-0 flex-1 break-words">{l.text}</span>
              {l.source === "ocr" && <span className="text-[10px] text-amber-600">OCR {l.confidence ? `${Math.round(l.confidence)}%` : ""}</span>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FindReplacePanel({ onSubmit, disabled }: { onSubmit: (b: { find: string; replace: string; case_sensitive: boolean; whole_word: boolean }) => Promise<void>; disabled?: boolean }) {
  const [find, setFind] = useState("");
  const [replace, setReplace] = useState("");
  const [cs, setCs] = useState(false);
  const [ww, setWw] = useState(true);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="space-y-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await onSubmit({ find, replace, case_sensitive: cs, whole_word: ww });
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="space-y-1.5"><Label className="text-xs">Find</Label><Input value={find} onChange={(e) => setFind(e.target.value)} placeholder="ABC Company B.V." required /></div>
      <div className="space-y-1.5"><Label className="text-xs">Replace with</Label><Input value={replace} onChange={(e) => setReplace(e.target.value)} placeholder="XYZ Company B.V." /></div>
      <label className="flex items-center justify-between text-xs">Case-sensitive <Switch checked={cs} onCheckedChange={setCs} /></label>
      <label className="flex items-center justify-between text-xs">Whole words only <Switch checked={ww} onCheckedChange={setWw} /></label>
      <Button type="submit" size="sm" className="w-full" loading={busy} disabled={disabled}><Plus /> Find matches</Button>
      <p className="text-[11px] text-muted-foreground">Every match is added as a separate change so you can preview and approve each one. Ambiguous matches are flagged for review.</p>
    </form>
  );
}

function FieldEditor({ field, existing, onSubmit, disabled }: { field: DetectedField; existing?: Change; onSubmit: (v: string) => Promise<void>; disabled?: boolean }) {
  const [value, setValue] = useState(field.value);
  const [busy, setBusy] = useState(false);
  useEffect(() => setValue(existing?.new_text ?? field.value), [field.id, field.value, existing?.new_text]);
  const financial = ["subtotal", "vat_amount", "total", "vat_percentage", "line_item_amount", "line_item_unit_price", "line_item_quantity"].includes(field.field_type);
  return (
    <form
      className="space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await onSubmit(value);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <div className="text-sm font-semibold">{field.label}</div>
        <div className="text-xs text-muted-foreground">Page {field.page + 1} · confidence {Math.round(field.confidence * 100)}%{field.source === "ocr" ? " · OCR" : ""}</div>
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">Original value</Label>
        <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm">{field.value}</div>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="replacement" className="text-xs text-muted-foreground">Replacement value</Label>
        <Input id="replacement" value={value} onChange={(e) => setValue(e.target.value)} autoFocus disabled={disabled} />
      </div>
      {financial && <Notice variant="warning">This is a financial value. Totals and VAT are not recalculated automatically — update related amounts yourself and check the validation after saving.</Notice>}
      {field.confidence < 0.7 && <Notice variant="warning">This field was detected with low confidence. Verify that the highlighted text is the correct value.</Notice>}
      <Button type="submit" className="w-full" loading={busy} disabled={disabled || value === field.value}>{existing ? "Update change" : "Add change"}</Button>
    </form>
  );
}

function AreaEditor({ selection, onSubmit, disabled, scanned }: { selection: { page: number; rect: number[]; text: string; columns?: number; loading?: boolean }; onSubmit: (v: string, mode: string) => Promise<void>; disabled?: boolean; scanned: boolean }) {
  const [value, setValue] = useState(selection.text);
  const [overlay, setOverlay] = useState(scanned);
  const [busy, setBusy] = useState(false);
  useEffect(() => setValue(selection.text), [selection]);
  return (
    <form
      className="space-y-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await onSubmit(value, overlay ? "overlay" : "auto");
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <div className="text-sm font-semibold">Selected area</div>
        <div className="text-xs text-muted-foreground">Page {selection.page + 1}</div>
      </div>
      <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">Text in this area</Label>
        <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm break-words whitespace-pre-wrap">{selection.loading ? <span className="text-muted-foreground">Reading the selected text…</span> : selection.text || <span className="text-muted-foreground">No selectable text found — the replacement will be added as an overlay.</span>}</div>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="area-text" className="text-xs text-muted-foreground">Replacement text</Label>
        <Textarea id="area-text" value={value} onChange={(e) => setValue(e.target.value)} autoFocus disabled={disabled || selection.loading}
          rows={Math.min(10, Math.max(2, value.split("\n").length + 1))} className="font-mono text-xs whitespace-pre" />
        <p className="text-[11px] text-muted-foreground">
          Each line and column stays exactly where it is; only the values you change are rewritten.
          {(selection.columns ?? 0) > 1 ? " Keep the line breaks and the spaces between columns." : " Longer text wraps within the original lines."}
        </p>
      </div>
      <label className="flex items-center justify-between text-xs">Use overlay instead of native replacement <Switch checked={overlay} onCheckedChange={setOverlay} /></label>
      <Button type="submit" className="w-full" loading={busy} disabled={disabled || selection.loading || value === selection.text}>Add change</Button>
    </form>
  );
}
