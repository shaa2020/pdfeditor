"use client";

import { useState } from "react";
import { AlertTriangle, Calculator, ChevronDown, Download, PenLine, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { download } from "@/lib/api";
import type { CalculationRow, TotalsProposal } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * The calculation record: the figure the user changed, then every figure that follows
 * from it, each with old value, new value, difference and the formula with real numbers.
 *
 * `layout="list"` fits the 320px side panel (and phones); `layout="table"` is for wide places.
 */
export function CalculationTable({
  rows,
  outdated = [],
  notes = [],
  layout = "list",
  csv,
  className,
  title = "Calculation",
}: {
  rows: CalculationRow[];
  outdated?: TotalsProposal[];
  notes?: string[];
  layout?: "list" | "table";
  /** with a path the server builds the CSV; without, it is built here from the rows */
  csv?: { path?: string; filename: string };
  className?: string;
  title?: string | null;
}) {
  if (!rows.length && !outdated.length && !notes.length) return null;
  return (
    <section className={cn("space-y-2", className)} aria-label="Calculation record">
      {(title || csv) && (
        <div className="flex items-center justify-between gap-2">
          {title && <h3 className="text-sm font-semibold">{title}</h3>}
          {csv && (
            <Button size="sm" variant="outline" className="md:h-7 gap-1 md:px-2 md:text-xs" onClick={() => (csv.path ? download(csv.path, csv.filename) : saveCsv(rows, csv.filename))}>
              <Download className="!size-3.5" /> CSV
            </Button>
          )}
        </div>
      )}
      {layout === "table" ? <WideTable rows={rows} /> : <Chain rows={rows} />}
      {notes.length > 0 && <CalcNotes notes={notes} />}
      {outdated.length > 0 && (
        <div className="rounded-lg border border-dashed border-highlight bg-highlight/10 px-3 py-2 text-xs">
          <p className="font-medium">Not updated yet</p>
          <ul className="mt-1 space-y-0.5 text-muted-foreground">
            {outdated.map((p) => (
              <li key={p.field_id}>
                {p.label}: <span className="line-through">{p.old}</span> should be <b className="text-foreground">{p.new}</b> ({p.reason})
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Who({ row }: { row: CalculationRow }) {
  return row.by === "you" ? (
    <PenLine className="h-3.5 w-3.5 text-primary" aria-label="Edited by you" />
  ) : (
    <Calculator className="h-3.5 w-3.5 text-muted-foreground" aria-label="Calculated" />
  );
}

function Diff({ value }: { value: string | null }) {
  if (!value || value === "0") return null;
  return <span className="whitespace-nowrap rounded bg-muted px-1 text-[11px] font-medium">{value}</span>;
}

/** Narrow layout: a vertical chain, because each figure follows from the ones above it. */
function Chain({ rows }: { rows: CalculationRow[] }) {
  return (
    <ol className="relative space-y-0 rounded-xl border bg-card">
      {rows.map((r, i) => (
        <li key={r.field_id} className={cn("relative flex gap-2.5 px-3 py-2", i > 0 && "border-t border-dashed")}>
          <span className={cn("mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full", r.by === "you" ? "bg-highlight/70" : "bg-muted")}>
            <Who row={r} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate text-xs text-muted-foreground" title={r.label}>{r.label}</span>
              <Diff value={r.difference} />
            </div>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-x-1.5 text-sm">
              <span className="text-muted-foreground line-through decoration-muted-foreground/60">{r.old}</span>
              <span aria-hidden className="text-muted-foreground">→</span>
              <span className="font-semibold">{r.new}</span>
              {r.status === "rejected" && <span className="text-xs text-destructive">rejected</span>}
            </div>
            <p className={cn("mt-0.5 text-[11px]", r.by === "you" ? "text-primary" : "text-muted-foreground")}>{r.why}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function WideTable({ rows }: { rows: CalculationRow[] }) {
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <Table stacked>
        <THead>
          <TR>
            <TH>Figure</TH>
            <TH className="text-right">Old</TH>
            <TH className="text-right">New</TH>
            <TH className="text-right">Difference</TH>
            <TH>How</TH>
          </TR>
        </THead>
        <TBody>
          {rows.map((r) => (
            <TR key={r.field_id} className={cn(r.by === "you" && "bg-highlight/10")}>
              <TD className="py-2">
                <span className="inline-flex items-center gap-1.5"><Who row={r} /> {r.label}</span>
              </TD>
              <TD data-label="Old" className="py-2 text-right text-muted-foreground">{r.old}</TD>
              <TD data-label="New" className="py-2 text-right font-semibold">{r.new}</TD>
              <TD data-label="Difference" className="py-2 text-right">{r.difference && r.difference !== "0" ? r.difference : ""}</TD>
              <TD data-label="How" className={cn("py-2 text-xs", r.by === "you" ? "text-primary" : "text-muted-foreground")}>{r.why}</TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </div>
  );
}

function saveCsv(rows: CalculationRow[], filename: string) {
  const cell = (v: string) => (/[;"\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  const lines = [["Figure", "Old value", "New value", "Difference", "How", "Changed by", "Status"]];
  for (const r of rows) lines.push([r.label, r.old, r.new, r.difference ?? "", r.why, r.by === "you" ? "You" : "Calculated", r.status ?? ""]);
  const blob = new Blob(["\ufeff" + lines.map((l) => l.map(cell).join(";")).join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The calculation stored in an audit entry, folded away under its summary. */
export function AuditCalculation({ details, filename }: { details: Record<string, unknown> | null; filename: string }) {
  const rows = details?.calculation as CalculationRow[] | undefined;
  if (!Array.isArray(rows) || !rows.length) return null;
  return (
    <details className="group mt-1">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-primary">
        <Calculator className="h-3.5 w-3.5" /> Calculation: {rows.length} figure{rows.length === 1 ? "" : "s"}
      </summary>
      <CalculationTable className="mt-2 max-w-xl" rows={rows} title={null} csv={{ filename }} />
    </details>
  );
}

/**
 * Why some figures did not follow from the edits. Folded to one line by default so it never
 * pushes the page down; tap to see the list, or hide it until the next edit.
 */
export function CalcNotes({ notes, className, onOpenCalculator }: { notes: string[]; className?: string; onOpenCalculator?: () => void }) {
  const key = notes.join("\n");
  const [hiddenKey, setHiddenKey] = useState<string | null>(null);
  if (!notes.length || hiddenKey === key) return null;
  const count = notes.length;
  return (
    <details className={cn("group rounded-lg border border-warning/50 bg-warning/10 text-xs", className)} role="status">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 py-1.5 md:min-h-0 [&::-webkit-details-marker]:hidden">
        <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{count} {count === 1 ? "amount" : "amounts"} not recalculated</span>
          <span className="text-muted-foreground"> · <span className="group-open:hidden">Show</span><span className="hidden group-open:inline">Hide</span></span>
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden />
        <button
          type="button"
          aria-label="Dismiss"
          title="Hide until the next change"
          className="-mr-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground md:h-7 md:w-7"
          onClick={(e) => { e.preventDefault(); setHiddenKey(key); }}
        >
          <X className="h-4 w-4" />
        </button>
      </summary>
      <div className="border-t border-warning/40 px-3 pb-2 pt-1.5">
        <ul className="max-h-60 list-disc space-y-1 overflow-y-auto pl-4 text-muted-foreground">
          {notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
        <p className="mt-1.5 text-muted-foreground">
          These amounts aren&apos;t on a figure DocuFlow recognised (quantity, price, line amount, subtotal, VAT or total), so the totals didn&apos;t follow from them.
          Update these figures yourself if needed{onOpenCalculator ? <>, or <button type="button" className="tap font-medium text-primary underline-offset-2 hover:underline" onClick={onOpenCalculator}>open the calculator</button> to set every figure in one place</> : ""}.
        </p>
      </div>
    </details>
  );
}
