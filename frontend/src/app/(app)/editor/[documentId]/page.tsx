"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { ArrowLeft, Calculator, CheckSquare, ClipboardList, CalendarDays, Circle as CircleIcon, X as XIcon, ListPlus, CheckCircle2, ChevronDown, Columns2, Columns3, GitCompareArrows, Send, ShieldAlert, ShieldCheck, Download, Eye, FileSearch, ListChecks, ChevronLeft, ChevronRight, Crop, Expand, ImagePlus, Keyboard, Maximize2, Minimize2, MoveHorizontal, Move, PenLine, Redo2, Square, Stamp, Undo2, ZoomIn, ZoomOut, Pencil, Plus, Replace, Save, ScanLine, Search, Type, X } from "lucide-react";
import { api, download, fileUrl } from "@/lib/api";
import { isStaleAnalysis } from "@/lib/format";
import { driveOcr } from "@/lib/ocr";
import type { FormBlank, FormField, FormInfo, MarkKind, ApprovalState, Change, ChangeResult, DetectedField, DocumentDetail, ItemCalculation, JobDetail, JobItem, StampColor, StyleOverride, TextLine, TotalsProposal } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useAuth } from "@/components/auth-provider";
import { ErrorBox, Notice, StatusBadge, ValidationList } from "@/components/common";
import { ChangeDetail, ChangeList, DecisionBar, changeTitle, moveParts, moveTitle } from "@/components/editor/change-panels";
import { InlineEditor, MoveBar, ShortcutsDialog, SignatureDialog, StyleControls, downscaleImage, intToHex } from "@/components/editor/page-tools";
import { changeTone, changesKey, itemApi } from "@/components/editor/item-actions";
import { FormPanel, blankChange, fieldValue, formHighlights, todayText } from "@/components/editor/form-panel";
import { CalcNotes, CalculationTable } from "@/components/editor/calculation-table";
import { TableColumnsDialog } from "@/components/editor/table-columns-dialog";
import { AddLineDialog } from "@/components/editor/add-line-dialog";
import { InvoiceCalculator, PickBanner, type PickTarget, type Picked } from "@/components/editor/invoice-calculator";
import { ApprovalBanner, InvoiceChecks, SendForApprovalHint, checkCounts, useItemChecks } from "@/components/editor/review-panels";
import { PageCompare, type CompareMode } from "@/components/pdf/page-compare";
import { PageThumbnails, type PageMark } from "@/components/pdf/page-thumbnails";
import { PdfViewer, type Highlight, type OverlayContext, type ZoomState } from "@/components/pdf/pdf-viewer";
import { Badge } from "@/components/ui/badge";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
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

/** Page tools: drag to select text, click to add text, drag to white-out or place an image/stamp. */
type Tool = "area" | "move" | "text" | "whiteout" | "stamp" | "image" | "mark";
type PendingGraphic =
  | { kind: "stamp"; text: string; color: StampColor }
  | { kind: "image"; dataUrl: string; aspect: number; label: string; cover: boolean }
  | { kind: "mark"; mark: MarkKind }
  | { kind: "text"; text: string };
/** Text being edited directly on the page. */
type Inline = { page: number; rect: number[]; text: string; multiline?: boolean } & (
  | { mode: "field"; field: DetectedField }
  | { mode: "line"; line: TextLine }
  | { mode: "change"; change: Change }
  | { mode: "insert"; x: number; y: number }
  | { mode: "form"; formField: FormField }
  | { mode: "blank"; blank: FormBlank }
);

const STAMPS: { text: string; color: StampColor }[] = [
  { text: "PAID", color: "green" }, { text: "APPROVED", color: "green" }, { text: "RECEIVED", color: "blue" },
  { text: "COPY", color: "black" }, { text: "VOID", color: "red" }, { text: "OVERDUE", color: "red" },
];
const FINANCIAL = new Set(["subtotal", "vat_amount", "total", "vat_percentage", "line_item_amount", "line_item_unit_price", "line_item_quantity"]);
const isTextChange = (c: Change) => !c.kind || c.kind === "text";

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
  const [tab, setTab] = useState("edit");
  // Below the lg breakpoint the panels are stacked: bring the editor panel into
  // view when a field, line or area is picked, so it's obvious what to do next.
  const [inline, setInline] = useState<Inline | null>(null);
  useEffect(() => {
    if (selection) setTab("edit");
    if (!selection || inline || window.matchMedia("(min-width: 1024px)").matches) return;
    detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection]);
  const [split, setSplit] = useState(true); // desktop: original and preview side by side
  const [single, setSingle] = useState<"original" | "preview">("original"); // phones, or one large page
  const [focus, setFocus] = useState(false);
  const [compare, setCompare] = useState(false); // before/after on one page: overlay slider or differences
  const [compareMode, setCompareMode] = useState<CompareMode>("slider");
  const [originalPdf, setOriginalPdf] = useState<PDFDocumentProxy | null>(null);
  const [previewPdf, setPreviewPdf] = useState<PDFDocumentProxy | null>(null);
  const [approval, setApproval] = useState<ApprovalState | null>(null);
  const [zoom, setZoom] = useState<ZoomState>({ mode: "fit-width", scale: 1 });
  const [tool, setTool] = useState<Tool | null>(null);
  const [placing, setPlacing] = useState<PendingGraphic | null>(null);
  const [insertStyle, setInsertStyle] = useState<StyleOverride>({ font: "Helvetica", size: 10, color: 0 });
  const [viewInfo, setViewInfo] = useState({ numPages: 0, scale: 1 });
  const [signatureOpen, setSignatureOpen] = useState(false);
  const [signTarget, setSignTarget] = useState<{ page: number; rect: number[] } | null>(null);
  const [formInfo, setFormInfo] = useState<FormInfo | null>(null);
  const [formLoading, setFormLoading] = useState(false);
  const [formFocus, setFormFocus] = useState<{ page: number; rect: number[] } | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [proposals, setProposals] = useState<TotalsProposal[]>([]);
  const [calc, setCalc] = useState<ItemCalculation | null>(null);
  const [columnsOpen, setColumnsOpen] = useState(false);
  const [calcOpen, setCalcOpen] = useState(false);
  const [addLineOpen, setAddLineOpen] = useState(false);
  const [lineAnchor, setLineAnchor] = useState<{ page: number; rect: number[] } | null>(null);
  const [calcPick, setCalcPick] = useState<PickTarget | null>(null);
  const [calcPicked, setCalcPicked] = useState<Picked | null>(null);
  const [totalsDismissed, setTotalsDismissed] = useState("");
  const imageInput = useRef<HTMLInputElement>(null);
  const imageCover = useRef(false);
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
  const awaiting = job?.status === "awaiting_approval";
  const locked = completed || awaiting; // nothing can be edited: saved, or waiting for a second approval
  // ---- undo / redo: every change to the change list is recorded; undo restores the previous list
  const changesRef = useRef<Change[]>([]);
  useEffect(() => {
    changesRef.current = changes;
  }, [changes]);
  const history = useRef<{ undo: Change[][]; redo: Change[][] }>({ undo: [], redo: [] });
  const [historyLen, setHistoryLen] = useState({ undo: 0, redo: 0 });
  const syncHistory = () => setHistoryLen({ undo: history.current.undo.length, redo: history.current.redo.length });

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
        history.current = { undo: [], redo: [] };
        setHistoryLen({ undo: 0, redo: 0 });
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

  // form fields and blanks: looked up the first time the Form tab is opened
  useEffect(() => setFormInfo(null), [ia]);
  const loadForm = useCallback(async () => {
    if (!ia) return;
    setFormLoading(true);
    try {
      setFormInfo(await ia.form());
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not read the form");
    } finally {
      setFormLoading(false);
    }
  }, [ia]);
  useEffect(() => {
    if (tab === "form" && ia && !formInfo && !formLoading) loadForm();
  }, [tab, ia, formInfo, formLoading, loadForm]);
  useEffect(() => {
    if (!formFocus) return;
    const t = setTimeout(() => setFormFocus(null), 2500);
    return () => clearTimeout(t);
  }, [formFocus]);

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

  const updateItem = useCallback((it: JobItem, opts?: { fromHistory?: boolean }) => {
    if (!opts?.fromHistory && JSON.stringify(changesRef.current) !== JSON.stringify(it.changes)) {
      history.current.undo.push(changesRef.current);
      if (history.current.undo.length > 100) history.current.undo.shift();
      history.current.redo = [];
    }
    changesRef.current = it.changes;
    setJob((j) => (j ? { ...j, items: [it] } : j));
    setHistoryLen({ undo: history.current.undo.length, redo: history.current.redo.length });
  }, []);
  const travel = async (from: "undo" | "redo") => {
    const h = history.current;
    const target = h[from].pop();
    if (!target || !ia || locked) {
      if (target) h[from].push(target);
      return;
    }
    const current = changesRef.current;
    try {
      const it = await ia.replace(target);
      (from === "undo" ? h.redo : h.undo).push(current);
      updateItem(it, { fromHistory: true });
      setSelection((sel) => (sel?.kind === "change" && !it.changes.some((c) => c.id === sel.id) ? null : sel));
      setInline(null);
      toast(from === "undo" ? "Undone" : "Redone", { duration: 1200 });
    } catch (e) {
      h[from].push(target);
      toast.error(e instanceof Error ? e.message : "Could not undo");
    }
    syncHistory();
  };
  const undo = () => travel("undo");
  const redo = () => travel("redo");

  // say so whenever figures were recalculated, so it's clear the totals followed the edit
  const autoSeen = useRef<string | null>(null);
  const autoKey = changes.filter((c) => c.auto === "totals").map((c) => `${c.field_id}:${c.new_text}`).sort().join("|");
  useEffect(() => {
    if (!item) return;
    const prev = autoSeen.current;
    autoSeen.current = autoKey;
    if (prev === null || !autoKey || prev === autoKey) return;
    const before = new Set(prev.split("|"));
    const fresh = changes.filter((c) => c.auto === "totals" && !before.has(`${c.field_id}:${c.new_text}`));
    if (fresh.length) toast.success(`Recalculated: ${fresh.map((c) => `${c.field_label ?? "figure"} ${c.new_text}`).join(", ")}`, { duration: 6000 });
  }, [autoKey, item, changes]);
  // any text edit can change a figure (edits on the page too), so the record follows all of them
  const calcKey = changes.filter((c) => (c.kind ?? "text") === "text" || c.kind === "add_line").map((c) => `${c.id}:${c.new_text}:${c.status}`).join("|");
  useEffect(() => {
    if (!ia || !calcKey) {
      setProposals([]);
      setCalc(null);
      return;
    }
    let cancelled = false;
    ia.calculation().then((r) => {
      if (cancelled) return;
      setCalc(r);
      setProposals(locked ? [] : r.outdated);
    }).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [ia, calcKey, locked]);

  // what saving needs (second approval of financial edits)
  useEffect(() => {
    if (!ia || completed) {
      setApproval(null);
      return;
    }
    let cancelled = false;
    ia.approval().then((a) => !cancelled && setApproval(a)).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [ia, key, job?.status, completed]);
  const { checks, vies, recheck } = useItemChecks(ia, key, !!item && !completed);
  const checkTotals = checkCounts(checks?.issues);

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
      setInline(null);
      setTool(null);
      if (j.status === "awaiting_approval") {
        toast.success("Sent for a second approval. The PDF is saved once another editor approves it.");
        window.dispatchEvent(new Event("approvals-changed"));
        return;
      }
      setDoc(await api.get<DocumentDetail>(`/documents/${documentId}`));
      setSplit(true);
      setSingle("preview");
      toast.success("Edited PDF saved as a new version");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Saving failed");
    } finally {
      setSaving(false);
    }
  };

  const decideApproval = async (decision: "approve" | "return" | "withdraw", note = "") => {
    if (!ia) return;
    setSaving(true);
    try {
      const j = decision === "withdraw" ? await ia.withdraw() : await ia.decideApproval(decision, note);
      setJob(j);
      window.dispatchEvent(new Event("approvals-changed"));
      if (decision === "approve") {
        setDoc(await api.get<DocumentDetail>(`/documents/${documentId}`));
        setSplit(true);
        setSingle("preview");
        toast.success("Approved and saved as a new version");
      } else toast.success(decision === "return" ? "Sent back to the editor" : "Withdrawn. You can edit again.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Action failed");
    } finally {
      setSaving(false);
    }
  };

  const resultFor = (id: string) => results.find((r) => r.id === id);
  const activeChange = selection?.kind === "change" ? changes.find((c) => c.id === selection.id) : undefined;
  const [moveClosed, setMoveClosed] = useState<string | null>(null);
  const moveBar = (ctx: OverlayContext) => {
    const c = activeChange;
    if (!c || !ia || locked || savedSrc || moveClosed === c.id || ctx.page !== c.page || c.kind === "form_fill" || c.kind === "form_flatten") return null;
    const dx = c.dx || 0, dy = c.dy || 0;
    const rect = resultFor(c.id)?.inserted_rect ?? [c.rect[0] + dx, c.rect[1] + dy, c.rect[2] + dx, c.rect[3] + dy];
    return (
      <MoveBar ctx={ctx} rect={rect} label={moveTitle(c).replace(" this", "")} parts={moveParts(c)} busy={busy}
        onMove={(nx, ny, cell) => run(() => ia.update(c.id, cell ? { dx: nx, dy: ny, cell } : { dx: nx, dy: ny }))} onClose={() => setMoveClosed(c.id)} />
    );
  };

  // ---- highlights
  const originalHighlights: Highlight[] = useMemo(() => {
    const hs: Highlight[] = changes.map((c) => ({
      id: `c:${c.id}`,
      page: c.page,
      rect: c.rect,
      tone: changeTone(c),
      label: isTextChange(c) ? `${c.original_text} → ${c.new_text}` : changeTitle(c),
      active: activeChange?.id === c.id,
    }));
    if (tab === "form") {
      hs.push(...formHighlights(formInfo, changes));
      if (formFocus) hs.push({ id: "form-focus", page: formFocus.page, rect: formFocus.rect, tone: "info", active: true });
      if (selection?.kind === "area") hs.push({ id: "area", page: selection.page, rect: selection.rect, tone: "info", active: true });
      return hs;
    }
    const changed = new Set(changes.map((c) => `${c.page}:${c.rect.join(",")}`));
    fields.filter((f) => !changed.has(`${f.page}:${f.rect.join(",")}`)).forEach((f) =>
      hs.push({ id: `f:${f.id}`, page: f.page, rect: f.rect, tone: "field", label: `${f.label}: ${f.value}`, active: selection?.kind === "field" && selection.field.id === f.id }),
    );
    if (selection?.kind === "area") hs.push({ id: "area", page: selection.page, rect: selection.rect, tone: "info", active: true });
    return hs;
  }, [changes, fields, selection, activeChange, tab, formInfo, formFocus]);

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

  const editChangeInline = (c: Change) => {
    if (locked || !isTextChange(c)) return;
    setInline({ mode: "change", change: c, page: c.page, rect: c.rect, text: c.new_text, multiline: c.new_text.includes("\n") || c.original_text.includes("\n") });
  };
  const fillForm = (name: string, value: string) => (ia ? run(() => ia.formFill([{ name, value }])) : undefined);
  const fillBlank = (b: FormBlank, value: string) =>
    !ia ? undefined : run(() => api.post<JobItem>(`${ia.base}/changes/fill-blank`, { page: b.page, rect: b.rect, kind: b.kind, value, font_size: b.font_size, cells: b.cells ?? null, label: b.label }));
  const onFormClick = (hid: string) => {
    if (!formInfo || locked) return;
    if (hid.startsWith("ff:")) {
      const f = formInfo.fields.find((x) => `ff:${x.xref}` === hid);
      if (!f) return;
      if (f.type === "checkbox") fillForm(f.name, fieldValue(f, changes) !== "Off" && fieldValue(f, changes) ? "Off" : "Yes");
      else if (f.type === "radio") { if (f.on_state) fillForm(f.name, f.on_state); }
      else if (f.type === "signature") { setSignTarget({ page: f.page, rect: f.rect }); setSignatureOpen(true); }
      else if (f.type === "text" || (f.type === "combobox" && f.editable_choice)) {
        setInline({ mode: "form", formField: f, page: f.page, rect: f.rect, text: fieldValue(f, changes), multiline: f.multiline });
      } else document.getElementById(`form-field-${f.xref}-in`)?.focus();
      return;
    }
    const b = formInfo.blanks.find((x) => `fb:${x.id}` === hid);
    if (!b) return;
    if (b.kind === "checkbox") fillBlank(b, blankChange(b, changes) ? "" : "x");
    else setInline({ mode: "blank", blank: b, page: b.page, rect: b.rect, text: blankChange(b, changes)?.new_text ?? "", multiline: b.kind === "box" && b.rect[3] - b.rect[1] > 30 });
  };
  const onHighlight = (hid: string) => {
    if (hid.startsWith("ff:") || hid.startsWith("fb:")) return onFormClick(hid);
    if (hid.startsWith("c:")) {
      const c = changes.find((x) => x.id === hid.slice(2));
      setSelection({ kind: "change", id: hid.slice(2) });
      if (c) editChangeInline(c);
      else setInline(null);
    } else if (hid.startsWith("f:")) {
      const f = fields.find((x) => x.id === hid.slice(2));
      if (!f) return;
      if (calcPick) {
        setCalcPicked({ ...calcPick, field: f });
        setCalcPick(null);
        return;
      }
      setSelection({ kind: "field", field: f });
      if (!locked) setInline({ mode: "field", field: f, page: f.page, rect: f.rect, text: f.value });
    }
  };
  const onTextTarget = (tid: string) => {
    const l = lines.find((x) => `l:${x.index}` === tid);
    if (!l || locked) return;
    if (calcPick) {
      setCalcPicked({ ...calcPick, line: l });
      setCalcPick(null);
      return;
    }
    const rect = [l.bbox[0] - 0.5, l.bbox[1] - 0.5, l.bbox[2] + 0.5, l.bbox[3] + 0.5];
    setSelection({ kind: "area", page: l.page, rect, text: l.text });
    setInline({ mode: "line", line: l, page: l.page, rect, text: l.text });
  };

  const submitInline = async (text: string, del = false) => {
    const cur = inline;
    if (!cur || !ia) return;
    const value = del ? "" : text;
    let it: JobItem | undefined;
    if (cur.mode === "field") {
      const existing = changes.find((c) => c.field_id === cur.field.id);
      if (value === (existing?.new_text ?? cur.field.value)) return setInline(null);
      it = await run(() => ia.addField(cur.field.id, value));
      const created = it?.changes.find((c) => c.field_id === cur.field.id);
      if (created) setSelection({ kind: "change", id: created.id });
    } else if (cur.mode === "line") {
      if (value === cur.text) return setInline(null);
      const before = new Set(changes.map((c) => c.id));
      it = await run(() => ia.addRegion(cur.page, cur.rect, value));
      const created = it?.changes.find((c) => !before.has(c.id));
      if (created) setSelection({ kind: "change", id: created.id });
    } else if (cur.mode === "form") {
      if (value === fieldValue(cur.formField, changes)) return setInline(null);
      it = await fillForm(cur.formField.name, value);
    } else if (cur.mode === "blank") {
      if (value === (blankChange(cur.blank, changes)?.new_text ?? "")) return setInline(null);
      it = await fillBlank(cur.blank, value);
    } else if (cur.mode === "change") {
      if (value === cur.change.new_text) return setInline(null);
      it = await run(() => ia.update(cur.change.id, { new_text: value }));
    } else {
      if (!value.trim()) return setInline(null);
      const before = new Set(changes.map((c) => c.id));
      it = await run(() => ia.insertText({ page: cur.page, x: cur.x, y: cur.y, text: value, font: insertStyle.font ?? "Helvetica", size: insertStyle.size ?? 10, color: insertStyle.color ?? 0, bold: !!insertStyle.bold, italic: !!insertStyle.italic }));
      const created = it?.changes.find((c) => !before.has(c.id));
      if (created) setSelection({ kind: "change", id: created.id });
    }
    if (it) setInline(null);
  };

  // ---- page tools
  const startTool = (t: Tool) => {
    if (locked) return;
    setInline(null);
    setCompare(false);
    if (!split && single === "preview") setSingle("original");
    setTool((cur) => (cur === t && t !== "image" && t !== "stamp" && t !== "mark" ? null : t));
  };
  // pick up everything in a box, then move it with the arrows
  const startMove = async (p: number, rect: number[]) => {
    if (!ia) return;
    const before = new Set(changes.map((c) => c.id));
    const it = await run(() => ia.moveArea(p, rect), "Area picked up. Use the arrows to move it");
    const created = it?.changes.find((c) => !before.has(c.id));
    if (created) { setSelection({ kind: "change", id: created.id }); setMoveClosed(null); }
  };
  const placeGraphic = async (p: number, rect: number[]) => {
    if (!ia) return;
    if (tool === "move") await startMove(p, rect);
    else if (tool === "whiteout") await run(() => ia.whiteout(p, rect), "White-out added. Review it before saving");
    else if (tool === "stamp" && placing?.kind === "stamp") await run(() => ia.stamp(p, rect, placing.text, placing.color), "Stamp added. Review it before saving");
    else if (tool === "image" && placing?.kind === "image") await run(() => ia.image(p, rect, placing.dataUrl, { cover: placing.cover, label: placing.label }), `${placing.label} added. Review it before saving`);
    else if (tool === "mark" && placing?.kind === "mark") await run(() => ia.mark(p, rect, placing.mark));
    setPlacing(null);
  };
  const onArea = (p: number, rect: number[]) => {
    if (tool === "area" || tool === null) onSelectArea(p, rect);
    else if (tool === "text" && placing?.kind === "text") { insertPreset(p, rect[0], rect[3] - (rect[3] - rect[1]) * 0.2); setPlacing(null); }
    else if (tool === "text") setInline({ mode: "insert", page: p, x: rect[0], y: rect[3], rect: [rect[0], rect[1], Math.max(rect[2], rect[0] + 120), rect[3]], text: "" });
    else placeGraphic(p, rect);
    setTool(null);
  };
  const onPoint = (p: number, x: number, y: number) => {
    const size = insertStyle.size ?? 10;
    if (tool === "text" && placing?.kind === "text") { insertPreset(p, x, y + size * 0.35); setPlacing(null); }
    else if (tool === "mark" && placing?.kind === "mark") {
      const m = placing.mark;
      const [w, h] = m === "circle" ? [44, 18] : m === "strike" ? [60, 8] : [11, 11];
      placeGraphic(p, [x - w / 2, y - h / 2, x + w / 2, y + h / 2]);
    }
    else if (tool === "text") setInline({ mode: "insert", page: p, x, y: y + size * 0.35, rect: [x, y - size * 0.65, x + 140, y + size * 0.45], text: "" });
    else if (tool === "stamp") placeGraphic(p, [x - 70, y - 25, x + 70, y + 25]);
    else if (tool === "image" && placing?.kind === "image") {
      const w = 150, h = w / placing.aspect;
      placeGraphic(p, [x - w / 2, y - h / 2, x + w / 2, y + h / 2]);
    }
    setTool(null);
  };
  const insertPreset = async (p: number, x: number, y: number) => {
    if (!ia || placing?.kind !== "text") return;
    const before = new Set(changes.map((c) => c.id));
    const it = await run(() => ia.insertText({ page: p, x, y, text: placing.text, font: insertStyle.font ?? "Helvetica", size: insertStyle.size ?? 10, color: insertStyle.color ?? 0, bold: !!insertStyle.bold, italic: !!insertStyle.italic }));
    const created = it?.changes.find((c) => !before.has(c.id));
    if (created) setSelection({ kind: "change", id: created.id });
  };
  const startMark = (mark: MarkKind) => { setPlacing({ kind: "mark", mark }); startTool("mark"); };
  const startPreset = (text: string) => { if (!text) return; setPlacing({ kind: "text", text }); startTool("text"); };
  const toolHint: Record<Tool, string> = {
    area: "Drag a box over the text you want to replace.",
    move: "Drag a box around what you want to move.",
    text: placing?.kind === "text" ? `Click where “${placing.text}” should go.` : "Click where the new text should start.",
    mark: placing?.kind === "mark" && placing.mark === "circle" ? "Drag a box around the answer to circle it." : placing?.kind === "mark" && placing.mark === "strike" ? "Drag over the words to strike them through." : "Click the box to mark it, or drag to choose the size.",
    whiteout: "Drag a box over what you want to hide. Text under it is removed.",
    stamp: `Click or drag where the “${placing?.kind === "stamp" ? placing.text : ""}” stamp should go.`,
    image: `Drag a box (or click) where the ${placing?.kind === "image" ? placing.label.toLowerCase() : "image"} should go. It keeps its proportions.`,
  };
  const pickImage = (cover: boolean) => {
    imageCover.current = cover;
    imageInput.current?.click();
  };
  const onImageFile = async (file: File | undefined) => {
    if (!file) return;
    if (!/^image\/(png|jpeg)$/.test(file.type)) return toast.error("Choose a PNG or JPEG image.");
    try {
      const img = await downscaleImage(file);
      setPlacing({ kind: "image", dataUrl: img.dataUrl, aspect: img.width / img.height, label: imageCover.current ? "Logo" : "Image", cover: imageCover.current });
      startTool("image");
    } catch {
      toast.error("This image could not be read.");
    }
  };
  const onSignature = (dataUrl: string) => {
    setSignatureOpen(false);
    const target = signTarget;
    setSignTarget(null);
    if (target && ia) {
      run(() => ia.image(target.page, target.rect, dataUrl, { label: "Signature" }), "Signature added. Review it before saving");
      return;
    }
    const img = new Image();
    img.onload = () => {
      setPlacing({ kind: "image", dataUrl, aspect: img.width / img.height, label: "Signature", cover: false });
      startTool("image");
    };
    img.src = dataUrl;
  };

  // ---- keyboard shortcuts
  const ordered = useMemo(() => [...changes].sort((a, b) => a.page - b.page || a.rect[1] - b.rect[1] || a.rect[0] - b.rect[0]), [changes]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      const mod = e.ctrlKey || e.metaKey;
      const dialogOpen = !!document.querySelector('[role="dialog"], [role="menu"]');
      if (mod && !typing && !dialogOpen && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if (mod && !typing && !dialogOpen && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
        return;
      }
      if (typing || mod || e.altKey || dialogOpen) return;
      const active = selection?.kind === "change" ? changes.find((c) => c.id === selection.id) : undefined;
      const go = (step: number) => {
        if (!ordered.length) return;
        const i = active ? ordered.findIndex((c) => c.id === active.id) : -1;
        const next = ordered[(i + step + ordered.length) % ordered.length];
        setInline(null);
        setSelection({ kind: "change", id: next.id });
        setPage(next.page);
      };
      switch (e.key) {
        case "Escape":
          if (inline) setInline(null);
          else if (tool) setTool(null);
          else if (selection) setSelection(null);
          else if (focus && !document.fullscreenElement) setFocus(false);
          else return;
          break;
        case "j": case "ArrowDown":
          if (e.key === "ArrowDown" && !active) return;
          go(1);
          break;
        case "k": case "ArrowUp":
          if (e.key === "ArrowUp" && !active) return;
          go(-1);
          break;
        case "a":
          if (!active || locked) return;
          run(() => ia!.update(active.id, { status: "approved" }));
          break;
        case "r":
          if (!active || locked) return;
          run(() => ia!.update(active.id, { status: "rejected" }));
          break;
        case "e": case "Enter":
          if (!active) return;
          editChangeInline(active);
          break;
        case "Delete": case "Backspace":
          if (!active || locked) return;
          run(() => ia!.remove(active.id));
          setSelection(null);
          break;
        case "t": startTool("text"); break;
        case "s": startTool("area"); break;
        case "w": startTool("whiteout"); break;
        case "m": startTool("move"); break;
        case "?": setShortcutsOpen(true); break;
        default:
          return;
      }
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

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

  const total = changes.length;
  const flagged = changes.filter((c) => c.status === "pending" && c.needs_review).length;
  const savedSrc = completed && item?.result_version_id ? fileUrl(doc.id, { versionId: item.result_version_id }) : null;
  const rightSrc = savedSrc ?? (total ? previewSrc : originalSrc);
  const marks: Record<number, PageMark> = {};
  for (const c of changes) {
    const tone = changeTone(c);
    const m = (marks[c.page] ??= { count: 0, tone });
    m.count += 1;
    const rank = { flagged: 3, pending: 2, approved: 1, rejected: 0, diff: 0 };
    if (rank[tone] > rank[m.tone]) m.tone = tone;
  }
  const showThumbs = (originalPdf?.numPages ?? 0) > 1;
  const textTargets = lines.filter((l) => l.text.trim()).map((l) => ({ id: `l:${l.index}`, page: l.page, rect: l.bbox }));
  const paneHeight = focus ? "lg:h-[calc(100dvh-160px)]" : "lg:h-[calc(100dvh-258px)]";
  const zoomBy = (f: number) => setZoom({ mode: "custom", scale: Math.max(0.25, Math.min(5, viewInfo.scale * f)) });
  const canSelect = !locked && !compare && (split || single === "original");
  const comparable = !!(originalPdf && (savedSrc || total) && previewPdf);
  const toolBtn = (t: Tool, Icon: typeof Crop, label: string, title: string, key: string) => (
    <Button variant={tool === t ? "default" : "ghost"} size="sm" className="md:h-7 gap-1.5 md:px-2" onClick={() => startTool(t)} title={`${title} (${key})`} aria-pressed={tool === t}>
      <Icon /> <span className="hidden 2xl:inline">{label}</span>
    </Button>
  );
  const toolbar = (
    <div className="flex flex-wrap items-center gap-1 rounded-xl border bg-card px-2 py-1">
      <Button variant="ghost" size="icon-sm" onClick={() => setPage(Math.max(0, page - 1))} disabled={page <= 0} aria-label="Previous page"><ChevronLeft /></Button>
      <span className="min-w-14 text-center text-xs tabular-nums text-muted-foreground">{viewInfo.numPages ? `${page + 1} / ${viewInfo.numPages}` : "–"}</span>
      <Button variant="ghost" size="icon-sm" onClick={() => setPage(Math.min(viewInfo.numPages - 1, page + 1))} disabled={page >= viewInfo.numPages - 1} aria-label="Next page"><ChevronRight /></Button>
      <div className="mx-1 h-5 w-px bg-border" />
      <Button variant="ghost" size="icon-sm" onClick={() => zoomBy(1 / 1.2)} aria-label="Zoom out" title="Zoom out"><ZoomOut /></Button>
      <span className="hidden w-11 text-center text-xs tabular-nums text-muted-foreground sm:inline">{Math.round(viewInfo.scale * 100)}%</span>
      <Button variant="ghost" size="icon-sm" onClick={() => zoomBy(1.2)} aria-label="Zoom in" title="Zoom in"><ZoomIn /></Button>
      <Button variant={zoom.mode === "fit-width" ? "secondary" : "ghost"} size="icon-sm" onClick={() => setZoom({ mode: "fit-width", scale: 1 })} aria-label="Fit to width" title="Fit to width"><MoveHorizontal /></Button>
      <Button variant={zoom.mode === "fit-page" ? "secondary" : "ghost"} size="icon-sm" className="max-sm:hidden" onClick={() => setZoom({ mode: "fit-page", scale: 1 })} aria-label="Fit to page" title="Fit whole page"><Expand /></Button>
      <div className="flex-1" />
      {!locked && (
        <>
          <Button variant="ghost" size="icon-sm" onClick={undo} disabled={!historyLen.undo || busy} aria-label="Undo" title="Undo (Ctrl+Z)"><Undo2 /></Button>
          <Button variant="ghost" size="icon-sm" onClick={redo} disabled={!historyLen.redo || busy} aria-label="Redo" title="Redo (Ctrl+Shift+Z)"><Redo2 /></Button>
          <div className="mx-1 h-5 w-px bg-border" />
          <Button variant="ghost" size="sm" className="md:h-7 gap-1 md:px-2" onClick={() => setCalcOpen(true)} disabled={!ia} title="Invoice calculator: change any figure, totals follow">
            <Calculator /> <span className="hidden sm:inline">Calculator</span>
          </Button>
          <Button variant="ghost" size="sm" className="md:h-7 gap-1 md:px-2" onClick={() => { setLineAnchor(null); setAddLineOpen(true); }} disabled={!ia} title="Add a line under the table's last line; the totals follow">
            <ListPlus /> <span className="hidden sm:inline">Add line</span>
          </Button>
        </>
      )}
      {canSelect && (
        <>
          <div className="mx-1 h-5 w-px bg-border" />
          {toolBtn("area", Crop, "Select area", "Drag over text to replace it", "S")}
          {toolBtn("move", Move, "Move", "Drag a box around any part of the page to move it", "M")}
          {toolBtn("text", Type, "Add text", "Click anywhere to add new text", "T")}
          {toolBtn("whiteout", Square, "White-out", "Hide part of the page", "W")}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant={tool === "image" || tool === "stamp" || tool === "mark" ? "default" : "ghost"} size="sm" className="md:h-7 gap-1 md:px-2" title="Insert an image, signature or stamp">
                <ImagePlus /> <span className="hidden 2xl:inline">Insert</span> <ChevronDown className="!size-3 opacity-60" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuItem onSelect={() => pickImage(false)}><ImagePlus /> Image…</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => pickImage(true)}><Replace /> Replace logo…</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setSignatureOpen(true)}><PenLine /> Signature…</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuLabel>Forms</DropdownMenuLabel>
              <DropdownMenuItem onSelect={() => startMark("check")}><CheckSquare /> Tick</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => startMark("cross")}><XIcon /> Cross</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => startMark("circle")}><CircleIcon /> Circle an answer</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => startPreset(todayText())}><CalendarDays /> Today&apos;s date</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => { setTab("form"); detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }}><ClipboardList /> Fill in form…</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuLabel>Stamps</DropdownMenuLabel>
              {STAMPS.map((st) => (
                <DropdownMenuItem key={st.text} onSelect={() => { setPlacing({ kind: "stamp", ...st }); startTool("stamp"); }}>
                  <Stamp className={cn(st.color === "green" && "text-success", st.color === "red" && "text-destructive", st.color === "blue" && "text-primary")} /> {st.text}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </>
      )}
      <Button variant="ghost" size="icon-sm" className="max-md:hidden" onClick={() => setShortcutsOpen(true)} aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)"><Keyboard /></Button>
    </div>
  );
  const insertColor = intToHex(insertStyle.color);
  const showOriginal = compare ? "hidden" : split ? (single === "original" ? "" : "max-lg:hidden") : single === "original" ? "" : "hidden";
  const showPreview = compare ? "hidden" : split ? (single === "preview" ? "" : "max-lg:hidden") : single === "preview" ? "" : "hidden";
  const openChanges = () => setTab("changes");

  const originalPane = (
    <PdfViewer
      className={cn(paneHeight, showOriginal)}
      hideToolbar
      src={originalSrc}
      selecting={tool !== null}
      onSelectingChange={(on) => !on && setTool(null)}
      selectHint={tool ? toolHint[tool] : undefined}
      onPickPoint={tool === "text" || tool === "stamp" || tool === "image" || tool === "mark" ? onPoint : undefined}
      textTargets={locked ? undefined : textTargets}
      onTextTargetClick={onTextTarget}
      renderOverlay={(ctx) =>
        inline && ctx.page === inline.page ? (
          <InlineEditor
            ctx={ctx}
            rect={inline.rect}
            initial={inline.text}
            multiline={inline.multiline}
            busy={busy}
            placeholder={inline.mode === "insert" ? "Type the new text" : inline.mode === "form" || inline.mode === "blank" ? "Type your answer" : undefined}
            submitLabel={inline.mode === "insert" ? "Add" : inline.mode === "form" || inline.mode === "blank" ? "Fill in" : "Save"}
            fontColor={inline.mode === "insert" ? insertColor : undefined}
            fontSize={inline.mode === "blank" ? inline.blank.font_size : inline.mode === "form" ? inline.formField.font_size || 11 : undefined}
            onSubmit={(t) => submitInline(t)}
            onCancel={() => setInline(null)}
            onDelete={inline.mode === "insert" ? undefined : () => submitInline("", true)}
            onMore={inline.mode === "insert" || inline.mode === "form" || inline.mode === "blank" ? undefined : () => { setInline(null); setTab("edit"); detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
            toolbar={inline.mode === "insert" ? <StyleControls compact value={insertStyle} onChange={(p) => setInsertStyle((s) => ({ ...s, ...p }))} /> : undefined}
          />
        ) : null
      }
      onViewInfo={compare ? undefined : setViewInfo}
      onDocument={setOriginalPdf}
      title={<span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-muted-foreground/50" /> Original</span>}
      highlights={originalHighlights}
      onHighlightClick={onHighlight}
      selectable={!locked}
      onSelectArea={onArea}
      page={page}
      onPageChange={setPage}
      zoom={zoom}
      onZoomChange={setZoom}
      minHeight={520}
      titleExtra={!locked && !total ? <span className="hidden truncate text-xs text-muted-foreground xl:inline">Click any text to edit it</span> : undefined}
    />
  );
  const previewPane = (
    <PdfViewer
      className={cn(paneHeight, showPreview)}
      hideToolbar
      src={rightSrc}
      onViewInfo={!compare && (split || single === "preview") ? setViewInfo : undefined}
      onDocument={setPreviewPdf}
      reloadKey={savedSrc ? item?.result_version_id ?? "" : key}
      title={
        <span className="inline-flex items-center gap-1.5">
          <span className={cn("h-2 w-2 rounded-full", savedSrc ? "bg-success" : total ? "bg-highlight" : "bg-muted-foreground/30")} />
          {savedSrc ? "Saved result" : "Edited preview"}
          {!savedSrc && total > 0 && <Badge variant="muted" className="px-1.5 py-0 text-[10px]">Live</Badge>}
        </span>
      }
      highlights={savedSrc ? [] : previewHighlights}
      onHighlightClick={onHighlight}
      renderOverlay={moveBar}
      page={page}
      onPageChange={setPage}
      zoom={zoom}
      onZoomChange={setZoom}
      minHeight={520}
      titleExtra={!savedSrc && !total ? <span className="hidden truncate text-xs text-muted-foreground xl:inline">Edits appear here as you add them</span> : undefined}
    />
  );

  return (
    <div className={cn("mx-auto max-w-[1800px]", focus && "fixed inset-0 z-50 max-w-none overflow-y-auto bg-background p-3 sm:p-4")}>
      {/* header */}
      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center">
        <div className="min-w-0 flex-1">
          {!focus && <Link href={`/documents/${doc.id}`} className="tap mb-1 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" /> Document details</Link>}
          <h1 className={cn("truncate font-bold tracking-[-0.02em]", focus ? "text-lg" : "text-[22px] sm:text-[26px]")}>{doc.filename}</h1>
          <div className="mt-0.5 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            {doc.company?.name ?? "Unassigned"}, {doc.page_count} {doc.page_count === 1 ? "page" : "pages"} <StatusBadge status={doc.status} />
          </div>
        </div>
        <div className="sticky top-[calc(3rem+env(safe-area-inset-top))] z-10 -mx-4 flex flex-wrap items-center gap-2 border-b bg-background/95 px-4 py-2 backdrop-blur md:static md:mx-0 md:border-0 md:bg-transparent md:p-0">
          {/* phones and tablets: one page at a time */}
          <div className={cn("grid flex-1 rounded-xl border bg-card p-1 lg:hidden", comparable ? "grid-cols-3" : "grid-cols-2")} role="tablist" aria-label="View">
            {([["original", "Original", Eye], ["preview", savedSrc ? "Saved" : "Preview", FileSearch], ...(comparable ? [["compare", "Compare", GitCompareArrows]] : [])] as [string, string, typeof Eye][]).map(([v, label, Icon]) => {
              const active = v === "compare" ? compare : !compare && single === v;
              return (
                <Button key={v} role="tab" aria-selected={active} size="sm" variant="ghost" className={cn("h-10 gap-1.5 px-1", active && "bg-accent text-accent-foreground")} onClick={() => { if (v === "compare") setCompare(true); else { setCompare(false); setSingle(v as "original" | "preview"); } }}>
                  <Icon /> {label}
                  {v === "preview" && total > 0 && !savedSrc && <span className="rounded-full bg-highlight px-1.5 text-[10px] font-semibold text-highlight-foreground">{total}</span>}
                </Button>
              );
            })}
          </div>
          {/* desktop: side by side, or one large page */}
          <div className="hidden rounded-xl border bg-card p-1 lg:inline-flex" role="tablist" aria-label="Layout">
            {([["split", "Side by side", Columns2], ["original", "Original", Eye], ["preview", savedSrc ? "Saved result" : "Preview", FileSearch], ["compare", "Compare", GitCompareArrows]] as const).map(([v, label, Icon]) => {
              const active = v === "compare" ? compare : !compare && (v === "split" ? split : !split && single === v);
              return (
                <Button key={v} role="tab" aria-selected={active} size="sm" variant="ghost" className={cn("h-7 gap-1.5 px-3 2xl:px-3 xl:px-2", active && "bg-accent text-accent-foreground")}
                  disabled={v === "compare" && !comparable}
                  title={v === "compare" ? (comparable ? "Wipe between before and after, or show only what changed" : "Make a change first to compare") : undefined}
                  onClick={() => { if (v === "compare") { setCompare(true); setTool(null); setInline(null); } else { setCompare(false); if (v === "split") setSplit(true); else { setSplit(false); setSingle(v); } } }}>
                  <Icon /> <span className={cn(v !== "split" && "max-xl:hidden")}>{label}</span>
                </Button>
              );
            })}
          </div>
          {checks && !completed && (checkTotals.errors > 0 || checkTotals.warnings > 0) && (
            <button type="button" onClick={() => setTab("checks")} className={cn("hidden items-center gap-1.5 rounded-xl border bg-card px-3 py-1.5 text-xs font-medium hover:bg-accent sm:inline-flex", checkTotals.errors && "border-destructive/40")} title="Invoice checks">
              <ShieldAlert className={cn("h-3.5 w-3.5", checkTotals.errors ? "text-destructive" : "text-amber-600")} />
              {checkTotals.errors ? `${checkTotals.errors} to fix` : `${checkTotals.warnings} to check`}
            </button>
          )}
          {total > 0 && !locked && (
            <button type="button" onClick={openChanges} className="hidden items-center gap-1.5 rounded-xl border bg-card px-3 py-1.5 text-xs font-medium hover:bg-accent sm:inline-flex" title="Review changes">
              {pending > 0 ? <span className="h-2 w-2 rounded-full bg-highlight" /> : <CheckCircle2 className="h-3.5 w-3.5 text-success" />}
              {pending > 0 ? `${pending} to review` : `${approved} approved`}
              {flagged > 0 && <span className="text-destructive">· {flagged} flagged</span>}
            </button>
          )}
          <Button variant="outline" size="icon" className="hidden lg:inline-flex" onClick={() => setFocus((f) => !f)} aria-label={focus ? "Exit focus mode" : "Focus mode"} title={focus ? "Exit focus mode (Esc)" : "Focus mode: hide the menu and use the whole screen"}>
            {focus ? <Minimize2 /> : <Maximize2 />}
          </Button>
          {!locked && (
            approval?.required ? (
              <Button onClick={save} loading={saving} disabled={!approved || pending > 0} title={pending ? "Approve or reject all pending changes first" : "Financial changes need a second person: send them to another editor for approval"}>
                <Send /> <span className="hidden sm:inline">Send for approval</span><span className="sm:hidden">Send</span>
              </Button>
            ) : (
              <Button onClick={save} loading={saving} disabled={!approved || pending > 0} title={pending ? "Approve or reject all pending changes first" : undefined}>
                <Save /> <span className="hidden sm:inline">Save edited PDF</span><span className="sm:hidden">Save</span>
              </Button>
            )
          )}
        </div>
      </div>

      {scannedWithoutOcr && (
        <Notice dismissible variant="warning" className="mb-3">
          This PDF is scanned and has no selectable text. {doc.status === "analysing" && !isStaleAnalysis(doc) && !ocrBusy ? "OCR is running…" : (
            <Button size="sm" variant="outline" className="ml-2 md:h-7" loading={ocrBusy} onClick={() => runOcr(true)}>
              <ScanLine /> {ocrBusy ? (ocr!.total ? `OCR page ${Math.min(ocr!.done + 1, ocr!.total)} of ${ocr!.total}…` : "Running OCR…") : isStaleAnalysis(doc) ? "Retry OCR" : "Run OCR"}
            </Button>
          )} You can still select an area manually; replacements on scanned pages are placed as overlays.
        </Notice>
      )}
      {doc.ocr_done && !focus && (
        <Notice dismissible className="mb-3">Text on this document was recognised with OCR ({doc.ocr_summary?.average_confidence}% average confidence). Check every detected value; replacements are placed as overlays.</Notice>
      )}

      {completed && item && (
        <Card className="mb-3 border-success/40 bg-success/5 p-4">
          <div className="flex flex-col gap-3 md:flex-row md:items-center">
            <CheckCircle2 className="h-6 w-6 text-success" />
            <div className="flex-1">
              <div className="font-medium">Saved as version {resultVersion?.version_number}. The original PDF is unchanged.</div>
              {(resultVersion?.approvals?.length ?? 0) > 1 && (
                <div className="text-sm text-muted-foreground">
                  Edited by {resultVersion!.approvals![0].name}, approved by {resultVersion!.approvals![1].name}.
                </div>
              )}
              {item.status === "requires_review" && <div className="text-sm text-amber-700 dark:text-amber-300">Some changes were flagged while saving. Check the result.</div>}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => download(fileUrl(doc.id, { versionId: item.result_version_id!, download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Download edited PDF</Button>
              <Button variant="outline" onClick={() => download(fileUrl(doc.id, { which: "original", download: true }), doc.filename).catch((e) => toast.error(e.message))}><Download /> Original</Button>
              <Button onClick={() => { setJob(null); setSelection(null); setSplit(true); setSingle("original"); setStartKey((k) => k + 1); }}><Pencil /> Edit again</Button>
            </div>
          </div>
          {resultVersion?.calculation?.length ? (
            <CalculationTable className="mt-3" rows={resultVersion.calculation} layout="table" title="Calculation record"
              csv={{ path: `/documents/${doc.id}/versions/${resultVersion.id}/calculation.csv`, filename: `${doc.filename.replace(/\.pdf$/i, "")}_v${resultVersion.version_number}_calculation.csv` }} />
          ) : null}
          {item.validation && <div className="mt-3"><ValidationList issues={item.validation} compact /></div>}
        </Card>
      )}

      <input ref={imageInput} type="file" accept="image/png,image/jpeg" className="hidden" onChange={(e) => { onImageFile(e.target.files?.[0]); e.target.value = ""; }} />
      <SignatureDialog open={signatureOpen} onOpenChange={(o) => { setSignatureOpen(o); if (!o) setSignTarget(null); }} onDone={onSignature} />
      <ShortcutsDialog open={shortcutsOpen} onOpenChange={setShortcutsOpen} />
      {ia && !locked && (
        <AddLineDialog open={addLineOpen} onOpenChange={setAddLineOpen} ia={ia} fieldsKey={fields.length} anchor={lineAnchor}
          onAdded={(it) => {
            const before = new Set(changes.map((c) => c.id));
            updateItem(it);
            toast.success("Line added. Use the arrows to move it if needed");
            const added = it.changes.find((c) => c.kind === "add_line" && !before.has(c.id));
            if (added) { setSelection({ kind: "change", id: added.id }); setPage(added.page); setSingle("preview"); setMoveClosed(null); }
            else setTab("changes");
          }} />
      )}
      {ia && !locked && (
        <InvoiceCalculator open={calcOpen} hidden={!!calcPick} ia={ia} run={(fn) => run(fn)} picked={calcPicked}
          onClose={() => { setCalcOpen(false); setCalcPick(null); setCalcPicked(null); }}
          onPick={(t) => { setCalcPicked(null); setCalcPick(t); setTool(null); setInline(null); setCompare(false); }}
          onApplied={(_, n) => { toast.success(`${n} figure${n === 1 ? "" : "s"} from the calculator added for review`); setCalcOpen(false); setCalcPicked(null); setTab("changes"); }} />
      )}
      {calcPick && <PickBanner target={calcPick} onCancel={() => setCalcPick(null)} />}
      <TableColumnsDialog open={columnsOpen} onOpenChange={setColumnsOpen} documentId={doc.id} companyName={doc.company?.name ?? null} lines={lines}
        onSaved={(d) => { setDoc(d); if (ia) api.get<DetectedField[]>(ia.fieldsUrl).then(setFields).catch(() => undefined); }} />
      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_320px] 2xl:grid-cols-[minmax(0,1fr)_380px]">
        {/* pages */}
        <div className="min-w-0 space-y-2">
          <ApprovalBanner state={approval} changes={changes} calculation={calc?.rows} busy={saving} onApprove={(n) => decideApproval("approve", n)} onReturn={(n) => decideApproval("return", n)} onWithdraw={() => decideApproval("withdraw")} />
          {toolbar}
          {proposals.length > 0 && totalsDismissed !== calcKey && !locked && (
            <div className="flex flex-col gap-2 rounded-xl border border-highlight/60 bg-highlight/10 px-3 py-2 text-sm sm:flex-row sm:items-center">
              <Calculator className="h-4 w-4 shrink-0 text-highlight-foreground max-sm:hidden" />
              <div className="min-w-0 flex-1">
                <span className="font-medium">The totals no longer add up. </span>
                <span className="text-muted-foreground">
                  {proposals.map((p, i) => <span key={p.field_id}>{i ? ", " : ""}{p.label} <span className="line-through">{p.old}</span> → <b className="text-foreground" title={p.reason}>{p.new}</b></span>)}
                </span>
                {proposals[0]?.reason && <span className="block text-xs text-muted-foreground">{proposals.map((p) => p.reason).join(" · ")}</span>}
              </div>
              <div className="flex shrink-0 gap-1">
                <Button size="sm" loading={busy} onClick={async () => { const it = await run(() => ia!.applyTotals()); if (it) { toast.success(`${proposals.length} updated total(s) added for review`); setTab("changes"); } }}><Calculator /> Update totals</Button>
                <Button size="sm" variant="outline" onClick={() => setCalcOpen(true)}>Calculator</Button>
                <Button size="icon-sm" variant="ghost" className="md:h-8 md:w-8" aria-label="Dismiss" onClick={() => setTotalsDismissed(calcKey)}><X /></Button>
              </div>
            </div>
          )}
          {!locked && (calc?.notes?.length ?? 0) > 0 && <CalcNotes notes={calc!.notes!} onOpenCalculator={() => setCalcOpen(true)} />}
          {showThumbs && <PageThumbnails orientation="horizontal" className="lg:hidden" pdf={originalPdf} page={page} onPage={setPage} marks={marks} />}
          <div className="flex gap-3">
            {showThumbs && <PageThumbnails className={cn("hidden w-[100px] shrink-0 lg:block", paneHeight)} pdf={originalPdf} page={page} onPage={setPage} marks={marks} />}
            <div className={cn("grid min-w-0 flex-1 gap-3", split && !compare && "lg:grid-cols-2")}>
              {originalPane}
              {previewPane}
              {compare && (
                <PageCompare
                  className={paneHeight}
                  before={originalPdf}
                  after={previewPdf}
                  page={page}
                  mode={compareMode}
                  onModeChange={setCompareMode}
                  zoom={zoom}
                  onViewInfo={setViewInfo}
                  beforeLabel="Original"
                  afterLabel={savedSrc ? "Saved" : "Edited"}
                  minHeight={520}
                />
              )}
            </div>
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 px-1 text-[11px] text-muted-foreground">
            <Legend className="border-sky-500 bg-sky-400/20" label="Detected field" />
            <Legend className="border-amber-500 bg-amber-400/25" label="Pending change" />
            <Legend className="border-red-500 bg-red-500/20" label="Needs review" />
            <Legend className="border-emerald-600 bg-emerald-500/25" label="Approved" />
            <Legend className="border-dashed border-zinc-400" label="Rejected" />
          </div>
        </div>

        {/* tools */}
        <Card ref={detailRef} className={cn("flex scroll-mt-32 flex-col overflow-hidden md:scroll-mt-6 lg:sticky lg:top-4", focus ? "lg:h-[calc(100dvh-84px)]" : "lg:h-[calc(100dvh-182px)]")}>
          <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
            <TabsList className="m-2 mb-0 grid h-auto shrink-0 grid-cols-7 overflow-visible">
              {([["edit", "Edit", Pencil], ["form", "Form", ClipboardList], ["fields", "Fields", ListChecks], ["text", "Text", Type], ["replace", "Replace", Replace]] as const).map(([v, label, Icon]) => (
                <TabsTrigger key={v} value={v} className="h-auto min-w-0 flex-col gap-0.5 px-1 py-1.5 text-[11px] max-md:h-auto max-md:min-h-12 max-md:text-[11px]"><Icon className="!size-4" /> {label}</TabsTrigger>
              ))}
              <TabsTrigger value="checks" className="relative h-auto min-w-0 flex-col gap-0.5 px-1 py-1.5 text-[11px] max-md:h-auto max-md:min-h-12 max-md:text-[11px]">
                {checkTotals.errors || checkTotals.warnings ? <ShieldAlert className={cn("!size-4", checkTotals.errors ? "text-destructive" : "text-amber-600")} /> : <ShieldCheck className="!size-4" />} Checks
              </TabsTrigger>
              <TabsTrigger value="changes" className="h-auto min-w-0 flex-col gap-0.5 px-1 py-1.5 text-[11px] max-md:h-auto max-md:min-h-12 max-md:text-[11px]">
                <span className={cn("flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold tabular-nums", total ? "bg-highlight text-highlight-foreground" : "bg-foreground/10")}>{total}</span> Changes
              </TabsTrigger>
            </TabsList>
            <div className="min-h-0 flex-1 overflow-y-auto p-4 pt-3">
              <TabsContent value="edit" className="mt-0">
                {!item ? (
                  <Spinner />
                ) : selection?.kind === "change" && activeChange ? (
                  <ChangeDetail jobId={job!.id} itemId={item.id} change={activeChange} result={resultFor(activeChange.id)} onUpdated={updateItem} readOnly={locked} />
                ) : selection?.kind === "field" ? (
                  <FieldEditor
                    field={selection.field}
                    existing={changes.find((c) => (c as Change & { field_id?: string }).field_id === selection.field.id)}
                    disabled={locked}
                    onSubmit={async (value) => {
                      const it = await run(() => ia!.addField(selection.field.id, value), "Change added. Review it before saving");
                      const created = it?.changes.find((c) => (c as Change & { field_id?: string }).field_id === selection.field.id);
                      if (created) setSelection({ kind: "change", id: created.id });
                    }}
                  />
                ) : selection?.kind === "area" ? (
                  <AreaEditor
                    selection={selection}
                    disabled={locked}
                    scanned={doc.is_scanned}
                    onAddLine={() => { setLineAnchor({ page: selection.page, rect: selection.rect }); setAddLineOpen(true); }}
                    onMove={() => startMove(selection.page, selection.rect)}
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
                    <ol className="space-y-3">
                      {[
                        ["Pick what to change", <>Click a <span className="font-medium text-sky-600 dark:text-sky-400">highlighted value</span> on the page, choose one under <b>Fields</b> or <b>Text</b>, or drag with <b>Select area</b>.</>],
                        ["Type the new value", "Font, size, colour and position are copied from the original."],
                        ["Check the preview", "The edited page updates next to the original as you go."],
                        ["Approve and save", <>Approve or reject each change, then <b>Save edited PDF</b>. The original is kept.</>],
                      ].map(([t, d], i) => (
                        <li key={i} className="flex gap-3">
                          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">{i + 1}</span>
                          <div><div className="font-medium">{t}</div><div className="text-muted-foreground">{d}</div></div>
                        </li>
                      ))}
                    </ol>
                    {!locked && ia && (
                      <button type="button" onClick={() => setTab("form")} className="flex w-full items-center gap-2 rounded-lg border p-3 text-left hover:bg-accent">
                        <ClipboardList className="h-4 w-4 text-primary" />
                        <span className="flex-1"><span className="font-medium">Fill in a form</span><span className="block text-xs text-muted-foreground">Type in the form&apos;s fields or blank lines, tick boxes, sign, or fill it with your saved details</span></span>
                      </button>
                    )}
                    {!locked && ia && (
                      <button type="button" onClick={() => setCalcOpen(true)} className="flex w-full items-center gap-2 rounded-lg border p-3 text-left hover:bg-accent">
                        <Calculator className="h-4 w-4 text-primary" />
                        <span className="flex-1"><span className="font-medium">Change amounts, prices or weights</span><span className="block text-xs text-muted-foreground">Open the calculator: edit any figure and the totals follow</span></span>
                      </button>
                    )}
                    <button type="button" onClick={() => setTab("checks")} className="flex w-full items-center gap-2 rounded-lg border p-3 text-left hover:bg-accent">
                      {checkTotals.errors || checkTotals.warnings ? <ShieldAlert className={cn("h-4 w-4", checkTotals.errors ? "text-destructive" : "text-amber-600")} /> : <ShieldCheck className="h-4 w-4 text-success" />}
                      <span className="flex-1">
                        <span className="font-medium">Invoice checks</span>{" "}
                        <span className="text-muted-foreground">{!checks ? "running…" : checkTotals.errors ? `${checkTotals.errors} to fix` : checkTotals.warnings ? `${checkTotals.warnings} to check` : "all passed"}</span>
                      </span>
                      <ChevronRight className="h-4 w-4 text-muted-foreground" />
                    </button>
                  </div>
                )}
              </TabsContent>
              <TabsContent value="form" className="mt-0">
                <FormPanel
                  ia={ia}
                  info={formInfo}
                  loading={formLoading}
                  changes={changes}
                  locked={locked}
                  busy={busy}
                  run={run}
                  onReload={loadForm}
                  onFocusSpot={(p, rect) => { setPage(p); setFormFocus({ page: p, rect }); }}
                  onPlaceMark={startMark}
                  onPlaceText={startPreset}
                  onSign={(p, rect) => { setSignTarget(p >= 0 ? { page: p, rect } : null); setSignatureOpen(true); }}
                />
              </TabsContent>
              <TabsContent value="fields" className="mt-0">
                <FieldPanel onSetColumns={can("editor") && !locked ? () => setColumnsOpen(true) : undefined} fields={fields} changes={changes} selectedId={selection?.kind === "field" ? selection.field.id : null} onSelect={(f) => { setSelection({ kind: "field", field: f }); setPage(f.page); }} />
              </TabsContent>
              <TabsContent value="text" className="mt-0">
                <TextPanel lines={lines} onSelect={(l) => { setPage(l.page); setSelection({ kind: "area", page: l.page, rect: [l.bbox[0] - 0.5, l.bbox[1] - 0.5, l.bbox[2] + 0.5, l.bbox[3] + 0.5], text: l.text }); }} />
              </TabsContent>
              <TabsContent value="replace" className="mt-0">
                <FindReplacePanel disabled={locked || !ia} onSubmit={async (body) => { const it = await run(() => ia!.findReplace(body)); if (it) { toast.success(`${it.changes.length - changes.length} match(es) added for review`); setTab("changes"); } }} />
              </TabsContent>
              <TabsContent value="checks" className="mt-0">
                {completed && item?.validation ? <ValidationList issues={item.validation} /> : <InvoiceChecks checks={checks} vies={vies} onRecheck={recheck} />}
              </TabsContent>
              <TabsContent value="changes" className="mt-0 space-y-3">
                {!locked && <SendForApprovalHint state={approval} />}
                {total > 0 && !locked && (
                  <DecisionBar
                    changes={changes}
                    busy={busy}
                    onApproveUnflagged={() => run(() => ia!.decide("approved", { only_unflagged: true }))}
                    onApproveAll={() => run(() => ia!.decide("approved"))}
                    onRejectAll={() => run(() => ia!.decide("rejected", { change_ids: changes.filter((c) => c.status === "pending").map((c) => c.id) }))}
                  />
                )}
                {calc && (calc.rows.length > 0 || (!locked && (calc.notes?.length ?? 0) > 0)) && <CalculationTable rows={calc.rows} notes={locked ? [] : calc.notes} title={locked ? "Calculation" : "Calculation so far"} />}
                <ChangeList changes={changes} activeId={activeChange?.id} readOnly={locked} secondApproval={!!approval?.enabled && !approval?.paused_reason} onSelect={(c) => { setSelection({ kind: "change", id: c.id }); setPage(c.page); }} onDecide={(c, s) => run(() => ia!.update(c.id, { status: s }))} />
              </TabsContent>
            </div>
          </Tabs>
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

function FieldPanel({ fields, changes, selectedId, onSelect, onSetColumns }: { fields: DetectedField[]; changes: Change[]; selectedId: string | null; onSelect: (f: DetectedField) => void; onSetColumns?: () => void }) {
  const setColumns = onSetColumns && (
    <button type="button" onClick={onSetColumns} className="flex w-full items-center gap-2 rounded-lg border border-dashed px-3 py-2 text-left text-xs text-muted-foreground hover:bg-accent hover:text-foreground">
      <Columns3 className="h-4 w-4 shrink-0" />
      <span><span className="font-medium text-foreground">Line items not right?</span> Set the columns once; DocuFlow remembers them for this company.</span>
    </button>
  );
  if (!fields.length)
    return <div className="space-y-3"><p className="py-6 text-center text-sm text-muted-foreground">No fields could be detected reliably. Use the All text tab or select an area on the page.</p>{setColumns}</div>;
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
      {setColumns}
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
        <Input className="pl-8 md:h-8 md:text-xs" placeholder="Filter text…" value={q} onChange={(e) => setQ(e.target.value)} />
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
  const financial = FINANCIAL.has(field.field_type);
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
      {financial && <Notice dismissible variant="warning">This is a financial value. When you add the change, the line amount, subtotal, VAT and total are recalculated automatically and shown in the live preview. The Changes tab shows how each figure follows.</Notice>}
      {field.confidence < 0.7 && <Notice dismissible variant="warning">This field was detected with low confidence. Verify that the highlighted text is the correct value.</Notice>}
      <Button type="submit" className="w-full" loading={busy} disabled={disabled || value === field.value}>{existing ? "Update change" : "Add change"}</Button>
    </form>
  );
}

function AreaEditor({ selection, onSubmit, onAddLine, onMove, disabled, scanned }: { selection: { page: number; rect: number[]; text: string; columns?: number; loading?: boolean }; onSubmit: (v: string, mode: string) => Promise<void>; onAddLine?: () => void; onMove?: () => void; disabled?: boolean; scanned: boolean }) {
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
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-semibold">Selected area</div>
          <div className="text-xs text-muted-foreground">Page {selection.page + 1}</div>
        </div>
        {onMove && !disabled && <Button type="button" size="sm" variant="outline" onClick={onMove}><Move /> Move this area</Button>}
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
      {onAddLine && !disabled && selection.text.trim() && (
        <div className="space-y-1.5 border-t pt-3">
          <Button type="button" variant="outline" className="w-full" onClick={onAddLine}><ListPlus /> Add a line under this one</Button>
          <p className="text-[11px] text-muted-foreground">For a table: a new line is written under the selected line in the same font and columns, and what is below moves down.</p>
        </div>
      )}
    </form>
  );
}
