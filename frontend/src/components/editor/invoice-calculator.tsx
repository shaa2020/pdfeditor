"use client";

import { useEffect, useMemo, useState } from "react";
import { Calculator, Link2, Lock, LockOpen, MousePointerClick, Plus, RotateCcw, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/misc";
import { formatLike, parseAmount, parsePercent, round2 } from "@/lib/money";
import type { CalcCell, CalcCellOut, CalcLineColumn, CalcSheet, CalcTotalName, DetectedField, JobItem, TextLine } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { itemApi } from "./item-actions";

/**
 * The invoice calculator: every figure of the invoice in one small sheet. Change any cell and
 * the figures that follow from it update as you type. A figure you type into a calculated cell
 * is kept (locked) until you unlock it. Nothing is checked against the original: the sheet is
 * what counts. "Apply to PDF" writes every changed figure into the document for review.
 */

type Col = CalcLineColumn | CalcTotalName;
type Key = `${string}:${Col}`;

interface Cell {
  /** where it is on the PDF (null: not on the PDF yet, link it by clicking the page) */
  src: CalcCell | null;
  text: string;
  /** the value when the calculator opened (to know what changed) */
  start: string;
  locked: boolean;
  /** set when the calculator worked this figure out */
  reason: string | null;
}

export interface PickTarget {
  row: string;
  col: Col;
  label: string;
}

export interface Picked extends PickTarget {
  line?: TextLine;
  field?: DetectedField;
}

const COMPUTED: Col[] = ["amount", "subtotal", "vat_amount", "total"];
const LINE_COLS: CalcLineColumn[] = ["description", "quantity", "unit_price", "amount"];
const TOTALS: { name: CalcTotalName; label: string }[] = [
  { name: "subtotal", label: "Subtotal" },
  { name: "vat_rate", label: "VAT rate" },
  { name: "vat_amount", label: "VAT" },
  { name: "total", label: "Total" },
];

const k = (row: string, col: Col): Key => `${row}:${col}`;

/** the sheet's layout as last applied in this browser: linked cells and added lines that the PDF can't hold */
interface SavedCell { src: CalcCell | null; text: string; locked: boolean; reason: string | null }
interface Saved { rows: { key: string; unit: string | null }[]; other: string; cells: Partial<Record<Key, SavedCell>> }
function loadSaved(key: string): Saved | null {
  try {
    const v = JSON.parse(localStorage.getItem(key) ?? "null");
    return v && Array.isArray(v.rows) && v.cells ? (v as Saved) : null;
  } catch {
    return null;
  }
}

function fromSheet(sheet: CalcSheet) {
  const cells: Record<Key, Cell> = {};
  const put = (row: string, col: Col, src: CalcCell | null) => {
    const text = src?.value ?? "";
    cells[k(row, col)] = { src, text, start: text, locked: !!src?.locked, reason: null };
  };
  for (const line of sheet.lines) for (const col of LINE_COLS) put(line.key, col, line.cells[col]);
  for (const t of TOTALS) put("totals", t.name, sheet.totals[t.name]);
  return cells;
}

/** pick the figure out of a clicked piece of text: the money amount, the percentage or the number */
function figureIn(text: string, col: Col): string | null {
  const all = [...text.matchAll(/(?:[€$£]\s?)?-?\d[\d.,]*(?:\s?(?:kg|g|l|uur|uren|st|stuks|%))?/gi)].map((m) => m[0].trim());
  if (!all.length) return null;
  const want = col === "vat_rate" ? /%/ : col === "quantity" ? /kg|uur|uren|st|^\d/i : /[€$£]|,\d{2}$|\.\d{2}$/;
  return all.find((x) => want.test(x)) ?? all[0];
}

export function InvoiceCalculator({
  open,
  hidden,
  ia,
  run,
  onClose,
  onPick,
  picked,
  onApplied,
}: {
  open: boolean;
  /** kept mounted but out of sight while the user clicks a number on the page */
  hidden: boolean;
  ia: ReturnType<typeof itemApi>;
  run: (fn: () => Promise<JobItem>) => Promise<JobItem | undefined>;
  onClose: () => void;
  onPick: (target: PickTarget) => void;
  picked: Picked | null;
  onApplied: (item: JobItem, count: number) => void;
}) {
  const [sheet, setSheet] = useState<CalcSheet | null>(null);
  const [cells, setCells] = useState<Record<Key, Cell>>({});
  const [rows, setRows] = useState<{ key: string; unit: string | null }[]>([]);
  const [other, setOther] = useState({ text: "", start: "" });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const storeKey = `docuflow:calculator:${ia.fieldsUrl}`;

  // load (again) each time it opens, so it starts from the edits made elsewhere
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setSheet(null);
    setError("");
    ia.calculator()
      .then((s) => {
        if (cancelled) return;
        const c = fromSheet(s);
        let rowList = s.lines.map((l) => ({ key: l.key, unit: l.unit }));
        const saved = loadSaved(storeKey);
        if (saved) {
          // what was linked or added last time (the PDF only holds the figures that changed)
          rowList = [...saved.rows.filter((r) => r.key in Object.fromEntries(rowList.map((x) => [x.key, 1])) || r.key.startsWith("extra_")), ...rowList.filter((r) => !saved.rows.some((x) => x.key === r.key))];
          for (const [key, sc] of Object.entries(saved.cells) as [Key, SavedCell][]) {
            const cur = c[key];
            if (cur?.src) {
              if (cur.text === sc.text) c[key] = { ...cur, locked: sc.locked, reason: sc.reason };
            } else {
              const text = sc.src && sc.text !== sc.src.original ? sc.src.original : sc.text; // a change undone elsewhere
              c[key] = { src: sc.src, text, start: sc.src ? text : "", locked: sc.locked, reason: sc.src ? null : sc.reason };
            }
          }
          for (const r of rowList) for (const col of LINE_COLS) c[k(r.key, col)] ??= { src: null, text: "", start: "", locked: false, reason: null };
        }
        setSheet(s);
        setCells(c);
        setRows(rowList);
        // a discount or charge that isn't a line: whatever makes the original subtotal add up
        // (with no lines read at all, that is the whole subtotal: an added line then adds to it)
        const amounts = s.lines.map((l) => parseAmount(l.cells.amount?.original, s.decimal));
        const sub = parseAmount(s.totals.subtotal?.original, s.decimal);
        const gap = sub !== null && amounts.every((a) => a !== null) ? round2(sub - amounts.reduce((x, a) => x + a!, 0)) : 0;
        const sample = s.totals.subtotal?.original ?? s.lines.find((l) => l.cells.amount)?.cells.amount?.original ?? "€ 0,00";
        const otherText = saved ? saved.other : Math.abs(gap) >= 0.01 ? formatLike(sample, gap, s.decimal) : "";
        setOther({ text: otherText, start: otherText });
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Could not open the calculator"));
    return () => {
      cancelled = true;
    };
  }, [open, ia, storeKey]);

  const hint = sheet?.decimal ?? ",";
  const moneySample = useMemo(() => {
    for (const c of Object.values(cells)) if (c.src && /[€$£]/.test(c.src.original)) return c.src.original;
    return hint === "," ? "€ 0,00" : "€ 0.00";
  }, [cells, hint]);

  const lineNo = (key: string) => rows.findIndex((r) => r.key === key) + 1;
  const labelOf = (row: string, col: Col) => {
    if (row === "totals") return TOTALS.find((t) => t.name === col)!.label;
    const unit = rows.find((r) => r.key === row)?.unit;
    const desc = cells[k(row, "description")]?.text;
    const name = col === "unit_price" ? (unit ? `price per ${unit === "uur" ? "hour" : unit}` : "price") : col === "quantity" ? (unit === "kg" ? "weight" : unit === "uur" ? "hours" : "quantity") : col;
    return `Line ${lineNo(row)} ${name}${desc && col !== "description" ? ` (${desc})` : ""}`;
  };

  /** recalculate everything downstream of the edited cell; locked cells keep their value */
  const recalc = (next: Record<Key, Cell>, from: { row: string; col: Col | "other" }, otherText = other.text) => {
    const num = (key: Key) => parseAmount(next[key]?.text, hint);
    const fmt = (key: Key, v: number) => formatLike(next[key]?.src?.original || next[key]?.text || moneySample, v, hint);
    const set = (key: Key, v: number, reason: string) => {
      const c = next[key];
      if (!c || c.locked) return;
      const text = fmt(key, v);
      next[key] = { ...c, text, reason };
    };
    let subDirty = from.col === "other";
    if (from.row !== "totals" && (from.col === "quantity" || from.col === "unit_price")) {
      const q = num(k(from.row, "quantity")), p = num(k(from.row, "unit_price"));
      if (q !== null && p !== null) set(k(from.row, "amount"), round2(q * p), `${next[k(from.row, "quantity")].text} × ${next[k(from.row, "unit_price")].text}`);
      subDirty = true;
    }
    if (from.row !== "totals" && from.col === "amount") subDirty = true;
    if (subDirty) {
      const amounts = rows.map((r) => num(k(r.key, "amount"))).filter((a): a is number => a !== null);
      const extra = parseAmount(otherText, hint) ?? 0;
      set(k("totals", "subtotal"), round2(amounts.reduce((a, b) => a + b, 0) + extra), `Sum of ${amounts.length} line${amounts.length === 1 ? "" : "s"}${extra ? ` ${extra < 0 ? "−" : "+"} ${otherText.replace("-", "")}` : ""}`);
    }
    const vatDirty = subDirty || (from.row === "totals" && (from.col === "subtotal" || from.col === "vat_rate"));
    if (vatDirty) {
      const sub = num(k("totals", "subtotal"));
      const rate = parsePercent(next[k("totals", "vat_rate")]?.text) ?? (() => {
        const s0 = parseAmount(next[k("totals", "subtotal")]?.start, hint), v0 = parseAmount(next[k("totals", "vat_amount")]?.start, hint);
        return s0 && v0 !== null ? Math.round((v0 / s0) * 1000) / 10 : null;
      })();
      if (sub !== null && rate !== null) set(k("totals", "vat_amount"), round2((sub * rate) / 100), `${String(rate).replace(".", hint)}% of ${next[k("totals", "subtotal")].text}`);
    }
    if (vatDirty || (from.row === "totals" && from.col === "vat_amount")) {
      const sub = num(k("totals", "subtotal")), vat = num(k("totals", "vat_amount")) ?? 0;
      if (sub !== null) set(k("totals", "total"), round2(sub + vat), `${next[k("totals", "subtotal")].text} + ${next[k("totals", "vat_amount")]?.text ?? "0"}`);
    }
    return next;
  };

  const edit = (row: string, col: Col, text: string) => {
    const next = { ...cells };
    const c = next[k(row, col)] ?? { src: null, text: "", start: "", locked: false, reason: null };
    // typing into a calculated figure keeps your figure
    next[k(row, col)] = { ...c, text, reason: null, locked: COMPUTED.includes(col) ? true : c.locked };
    setCells(recalc(next, { row, col }));
  };

  const toggleLock = (row: string, col: Col) => {
    const key = k(row, col);
    const c = cells[key];
    if (!c) return;
    let next = { ...cells, [key]: { ...c, locked: !c.locked } };
    if (c.locked) {
      // unlocked: work it out again from the figures above it
      const from = col === "amount" ? { row, col: "quantity" as Col } : col === "subtotal" ? { row: rows[0]?.key ?? "x", col: "amount" as Col } : col === "vat_amount" ? { row: "totals", col: "subtotal" as Col } : { row: "totals", col: "vat_amount" as Col };
      next = recalc(next, from);
    }
    setCells(next);
  };

  const reset = (row: string, col: Col) => {
    const c = cells[k(row, col)];
    if (!c) return;
    setCells(recalc({ ...cells, [k(row, col)]: { ...c, text: c.src?.original ?? "", locked: false, reason: null } }, { row, col }));
  };

  const addLine = () => {
    const n = rows.filter((r) => r.key.startsWith("extra_")).length + 1;
    const key = `extra_${n}`;
    setRows((r) => [...r, { key, unit: null }]);
    setCells((c) => {
      const next = { ...c };
      for (const col of LINE_COLS) next[k(key, col)] = { src: null, text: "", start: "", locked: false, reason: null };
      return next;
    });
  };

  // a number clicked on the page links the cell to it
  useEffect(() => {
    if (!picked) return;
    const key = k(picked.row, picked.col);
    let src: CalcCell | null = null;
    if (picked.field) {
      src = { field_id: picked.field.id, page: picked.field.page, rect: picked.field.rect, original: picked.field.value, value: picked.field.value, line_text: null, locked: false };
    } else if (picked.line) {
      const fig = picked.col === "description" ? picked.line.text.trim() : figureIn(picked.line.text, picked.col);
      if (!fig) {
        toast.error("No number found in the text you clicked. Click the figure itself.");
        return;
      }
      src = { field_id: null, page: picked.line.page, rect: picked.line.bbox, original: fig, value: fig, line_text: picked.line.text, locked: false };
    }
    if (!src) return;
    // an amount linked from the page is no longer part of "other"
    if (picked.col === "amount" && !cells[key]?.src) {
      const orig = parseAmount(src.original, hint);
      setOther((o) => {
        const cur = parseAmount(o.text, hint);
        if (orig === null || cur === null) return o;
        const left = round2(cur - orig);
        return { ...o, text: Math.abs(left) >= 0.005 ? formatLike(src!.original, left, hint) : "" };
      });
    }
    setCells((c) => {
      const prev = c[key];
      const typed = prev && prev.text && prev.text !== prev.start ? prev.text : null;
      const text = typed ? formatLike(src!.original, parseAmount(typed, hint) ?? 0, hint) : src!.original;
      return { ...c, [key]: { src, text, start: src!.original, locked: prev?.locked ?? false, reason: prev?.reason ?? null } };
    });
    toast.success(`Linked ${picked.label} to “${src.original}” on the page`);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per click on the page
  }, [picked, hint]);

  const changed = Object.entries(cells).filter(([, c]) => c.text !== c.start);
  const writable = changed.filter(([, c]) => c.src);
  const unlinked = changed.filter(([, c]) => !c.src && c.text);

  const apply = async () => {
    setSaving(true);
    const out: CalcCellOut[] = writable.map(([key, c]) => {
      const [row, col] = key.split(":") as [string, Col];
      return {
        row, col, field_id: c.src!.field_id, page: c.src!.page, rect: c.src!.rect, line_text: c.src!.line_text,
        original: c.src!.original, value: c.text, label: labelOf(row, col),
        computed: !!c.reason && !c.locked, locked: c.locked, reason: c.reason,
      };
    });
    const item = await run(() => ia.applyCalculator(out));
    setSaving(false);
    if (item) {
      const keep: Saved = { rows, other: other.text, cells: {} };
      for (const [key, c] of Object.entries(cells) as [Key, Cell][]) if (c.src || c.text) keep.cells[key] = { src: c.src, text: c.text, locked: c.locked, reason: c.reason };
      try { localStorage.setItem(storeKey, JSON.stringify(keep)); } catch { /* storage full or blocked: only the layout is lost */ }
      onApplied(item, out.length);
    }
  };

  if (!open) return null;
  return (
    <div className={cn("fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center sm:p-4", hidden && "hidden")} role="dialog" aria-modal="true" aria-label="Invoice calculator">
      <div className="flex max-h-[100dvh] w-full max-w-4xl flex-col overflow-hidden rounded-t-2xl bg-card shadow-xl sm:max-h-[92vh] sm:rounded-2xl">
        <div className="flex items-start gap-3 border-b px-4 py-3 sm:px-5">
          <Calculator className="mt-0.5 h-5 w-5 shrink-0 text-primary" />
          <div className="min-w-0 flex-1">
            <h2 className="font-semibold">Invoice calculator</h2>
            <p className="text-xs text-muted-foreground">Change any figure; the figures below it follow. A figure you type over stays as you typed it (<Lock className="inline h-3 w-3" />). Nothing changes in the PDF until you apply.</p>
          </div>
          <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-5">
          {error ? <p className="py-8 text-center text-sm text-destructive">{error}</p> : !sheet ? (
            <div className="flex justify-center py-10"><Spinner /></div>
          ) : (
            <>
              {!rows.length && (
                <p className="mb-3 rounded-lg border border-dashed px-3 py-2 text-sm text-muted-foreground">
                  No line items were read from this invoice. Add a line and click <Link2 className="inline h-3.5 w-3.5" /> next to a cell, then click that number on the page.
                </p>
              )}
              {/* lines */}
              <div className="hidden grid-cols-[28px_minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)] gap-2 px-1 pb-1 text-xs font-medium text-muted-foreground md:grid">
                <span>#</span><span>Description</span><span className="text-right">Quantity</span><span className="text-right">Price</span><span className="text-right">Amount</span>
              </div>
              <ol className="space-y-2 md:space-y-1">
                {rows.map((r, i) => (
                  <li key={r.key} className="grid grid-cols-2 gap-2 rounded-xl border p-2 md:grid-cols-[28px_minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)] md:items-center md:rounded-none md:border-0 md:p-0 md:px-1">
                    <span className="hidden text-xs text-muted-foreground md:block">{i + 1}</span>
                    {LINE_COLS.map((col) => (
                      <CellInput key={col} cell={cells[k(r.key, col)]} label={labelOf(r.key, col)} shortLabel={{ description: `Line ${i + 1}`, quantity: r.unit === "kg" ? "Weight" : "Quantity", unit_price: r.unit ? `Price per ${r.unit === "uur" ? "hour" : r.unit}` : "Price", amount: "Amount" }[col]}
                        className={col === "description" ? "col-span-2 md:col-span-1" : ""} text={col === "description" ? "left" : "right"} computed={col === "amount"}
                        onChange={(v) => edit(r.key, col, v)} onLock={() => toggleLock(r.key, col)} onReset={() => reset(r.key, col)}
                        onLink={() => onPick({ row: r.key, col, label: labelOf(r.key, col) })} />
                    ))}
                  </li>
                ))}
              </ol>
              <Button size="sm" variant="ghost" className="mt-2" onClick={addLine}><Plus /> Add a line</Button>

              {/* totals */}
              <div className="mt-3 ml-auto grid max-w-md gap-1.5 border-t pt-3">
                <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,11rem)] items-center gap-2">
                  <span className="text-sm text-muted-foreground" title="Whatever is in the subtotal but not in the lines above: a discount, a charge, or lines that weren't read">{rows.length ? "Discount / other" : "Lines on the invoice"}</span>
                  <input className="h-9 rounded-lg border border-dashed bg-transparent px-2.5 text-right text-sm focus-visible:border-primary focus-visible:outline-none" value={other.text} placeholder="—"
                    aria-label="Discount or other amount (not on the PDF)" onChange={(e) => { const t = e.target.value; setOther((o) => ({ ...o, text: t })); setCells((c) => recalc({ ...c }, { row: "totals", col: "other" }, t)); }} />
                </div>
                {TOTALS.map((t) => (
                  <div key={t.name} className="grid grid-cols-[minmax(0,1fr)_minmax(0,11rem)] items-center gap-2">
                    <span className={cn("text-sm", t.name === "total" ? "font-semibold" : "text-muted-foreground")}>{t.label}</span>
                    <CellInput cell={cells[k("totals", t.name)]} label={t.label} text="right" computed={COMPUTED.includes(t.name)} strong={t.name === "total"}
                      onChange={(v) => edit("totals", t.name, v)} onLock={() => toggleLock("totals", t.name)} onReset={() => reset("totals", t.name)}
                      onLink={() => onPick({ row: "totals", col: t.name, label: t.label })} />
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        <div className="flex flex-col gap-2 border-t bg-muted/30 px-4 py-3 sm:flex-row sm:items-center sm:px-5">
          <p className="min-w-0 flex-1 text-xs text-muted-foreground">
            {writable.length ? `${writable.length} figure${writable.length === 1 ? "" : "s"} will be changed in the PDF.` : "No figures changed yet."}
            {unlinked.length > 0 && <span className="text-amber-700 dark:text-amber-300"> {unlinked.length} figure{unlinked.length === 1 ? " counts" : "s count"} toward the totals but {unlinked.length === 1 ? "isn't" : "aren't"} on the PDF: to change {unlinked.length === 1 ? "it" : "them"} on the page too, click <Link2 className="inline h-3 w-3" /> and then the number on the page.</span>}
          </p>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={onClose}>Cancel</Button>
            <Button loading={saving} disabled={!writable.length} onClick={apply}>Apply to PDF</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function CellInput({
  cell,
  label,
  shortLabel,
  className,
  text,
  computed,
  strong,
  onChange,
  onLock,
  onReset,
  onLink,
}: {
  cell: Cell | undefined;
  label: string;
  shortLabel?: string;
  className?: string;
  text: "left" | "right";
  computed?: boolean;
  strong?: boolean;
  onChange: (v: string) => void;
  onLock: () => void;
  onReset: () => void;
  onLink: () => void;
}) {
  const value = cell?.text ?? "";
  const linked = !!cell?.src;
  const changed = !!cell && cell.text !== cell.start;
  const edited = !!cell?.src && cell.text !== cell.src.original;
  return (
    <label className={cn("block min-w-0", className)}>
      {shortLabel && <span className="mb-0.5 block text-[11px] text-muted-foreground md:hidden">{shortLabel}</span>}
      <span className="relative flex items-center">
        <input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label={label}
          title={cell?.reason ?? (edited ? `Was ${cell!.src!.original}` : undefined)}
          className={cn(
            "h-9 w-full min-w-0 rounded-lg border bg-card px-2.5 text-sm focus-visible:border-primary focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-ring/20",
            text === "right" && "text-right",
            !linked && "border-dashed bg-transparent",
            changed && "border-highlight bg-highlight/15",
            strong && "font-semibold",
            (computed || !linked || edited) && (text === "right" ? "pl-7" : "pr-7"),
          )}
        />
        <span className={cn("absolute flex", text === "right" ? "left-1" : "right-1")}>
          {!linked ? (
            <button type="button" onClick={onLink} className="rounded p-1 text-primary hover:bg-primary/10" aria-label={`Link ${label} to a number on the page`} title="Not on the PDF: click, then click the number on the page">
              <Link2 className="h-3.5 w-3.5" />
            </button>
          ) : computed ? (
            <button type="button" onClick={onLock} className={cn("rounded p-1 hover:bg-accent", cell?.locked ? "text-primary" : "text-muted-foreground/60")} aria-label={cell?.locked ? `Unlock ${label}: calculate it` : `Lock ${label}: keep this figure`} title={cell?.locked ? "Kept as typed. Click to calculate it again" : "Calculated. Click to keep this figure"}>
              {cell?.locked ? <Lock className="h-3.5 w-3.5" /> : <LockOpen className="h-3.5 w-3.5" />}
            </button>
          ) : edited ? (
            <button type="button" onClick={onReset} className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label={`Put ${label} back to ${cell!.src!.original}`} title={`Back to ${cell!.src!.original}`}>
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </span>
      </span>
      {cell?.reason && !cell.locked && <span className="mt-0.5 block truncate text-right text-[10px] text-muted-foreground" title={cell.reason}>{cell.reason}</span>}
    </label>
  );
}

export function PickBanner({ target, onCancel }: { target: PickTarget; onCancel: () => void }) {
  return (
    <div className="fixed inset-x-0 top-3 z-50 mx-auto flex w-fit max-w-[95vw] items-center gap-3 rounded-full border border-primary/40 bg-card px-4 py-2 text-sm shadow-lg">
      <MousePointerClick className="h-4 w-4 shrink-0 text-primary" />
      <span>Click the number for <b>{target.label}</b> on the page</span>
      <Button size="sm" variant="ghost" className="md:h-7" onClick={onCancel}>Cancel</Button>
    </div>
  );
}
