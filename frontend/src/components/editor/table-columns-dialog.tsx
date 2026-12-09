"use client";

import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { NativeSelect } from "@/components/ui/input";
import { Spinner } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { ColumnRole, DocumentDetail, HeaderCell, TextLine } from "@/lib/types";
import { cn } from "@/lib/utils";

const ROLES: { value: ColumnRole; label: string }[] = [
  { value: "description", label: "Description" },
  { value: "quantity", label: "Quantity / weight / hours" },
  { value: "unit_price", label: "Price per unit (per kg, per hour…)" },
  { value: "amount", label: "Line amount" },
  { value: "vat_rate", label: "VAT rate" },
  { value: "ignore", label: "Ignore" },
];

interface Row {
  key: string;
  page: number;
  cells: TextLine[];
  rect: number[];
  score: number;
}

/** Rows of text with 3+ separate cells: the line-item table's header is one of them. */
function headerCandidates(lines: TextLine[]): Row[] {
  const rows: Row[] = [];
  const sorted = [...lines].filter((l) => l.text.trim()).sort((a, b) => a.page - b.page || a.bbox[1] - b.bbox[1]);
  for (const l of sorted) {
    const cy = (l.bbox[1] + l.bbox[3]) / 2;
    const row = rows.find((r) => r.page === l.page && Math.abs((r.rect[1] + r.rect[3]) / 2 - cy) < 3);
    if (row) {
      row.cells.push(l);
      row.rect = [Math.min(row.rect[0], l.bbox[0]), Math.min(row.rect[1], l.bbox[1]), Math.max(row.rect[2], l.bbox[2]), Math.max(row.rect[3], l.bbox[3])];
    } else rows.push({ key: `${l.page}:${l.index}`, page: l.page, cells: [l], rect: [...l.bbox], score: 0 });
  }
  return rows
    .filter((r) => r.cells.length >= 3)
    .map((r) => {
      r.cells.sort((a, b) => a.bbox[0] - b.bbox[0]);
      // headers are words, not figures, and are usually set in bold
      const words = r.cells.filter((c) => !/\d/.test(c.text)).length;
      const bold = r.cells.filter((c) => ((c.style?.flags ?? 0) & 16) !== 0 || /bold/i.test(c.style?.font ?? "")).length;
      r.score = words * 2 + bold - r.page * 10;
      return r;
    })
    .slice(0, 40);
}

export function TableColumnsDialog({
  open,
  onOpenChange,
  documentId,
  companyName,
  lines,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  documentId: string;
  companyName: string | null;
  lines: TextLine[];
  onSaved: (doc: DocumentDetail) => void;
}) {
  const candidates = useMemo(() => headerCandidates(lines), [lines]);
  const best = useMemo(() => [...candidates].sort((a, b) => b.score - a.score)[0]?.key ?? "", [candidates]);
  const [rowKey, setRowKey] = useState("");
  const [cells, setCells] = useState<HeaderCell[] | null>(null);
  const [roles, setRoles] = useState<Record<string, ColumnRole>>({});
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) setRowKey((k) => k || best);
  }, [open, best]);

  const row = candidates.find((r) => r.key === rowKey);
  useEffect(() => {
    if (!open || !row) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    const pad = 2;
    api
      .post<{ cells: HeaderCell[] }>(`/documents/${documentId}/table-columns/cells`, {
        page: row.page,
        rect: [row.rect[0] - pad, row.rect[1] - pad, row.rect[2] + pad, row.rect[3] + pad],
      })
      .then((r) => {
        if (cancelled) return;
        setCells(r.cells);
        setRoles(Object.fromEntries(r.cells.map((c) => [c.text, c.role])));
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Could not read the header row"))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [open, row, documentId]);

  const assigned = Object.values(roles).filter((r) => r !== "ignore");
  const duplicate = ROLES.find((r) => r.value !== "ignore" && assigned.filter((a) => a === r.value).length > 1);
  const missing = !assigned.includes("description") ? "the description column" : !assigned.includes("amount") && !assigned.includes("unit_price") ? "the amount or price column" : "";

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      const d = await api.put<DocumentDetail>(`/documents/${documentId}/table-columns`, { columns: roles });
      const n = d.fields.filter((f) => f.field_type === "line_item_amount").length;
      toast.success(n ? `Found ${n} line item${n === 1 ? "" : "s"}. These columns are remembered for ${companyName}.` : "Columns saved, but no line items were found below this row.");
      onSaved(d);
      onOpenChange(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the columns");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Set the line-item columns</DialogTitle>
          <DialogDescription>
            Pick the table&apos;s header row, then say what each column holds. DocuFlow reads every invoice from {companyName ?? "this company"} with these columns from now on.
          </DialogDescription>
        </DialogHeader>
        {!companyName ? (
          <Notice variant="warning">Choose the company for this document first (on the document page). Column names are remembered per company.</Notice>
        ) : !candidates.length ? (
          <Notice variant="warning">No row with three or more columns of text was found. If the document is scanned, run OCR first.</Notice>
        ) : (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="header-row" className="text-xs font-medium text-muted-foreground">Header row</label>
              <NativeSelect id="header-row" value={rowKey} onChange={(e) => setRowKey(e.target.value)}>
                {candidates.map((r) => (
                  <option key={r.key} value={r.key}>
                    {lines.some((l) => l.page > 0) ? `Page ${r.page + 1}: ` : ""}{r.cells.map((c) => c.text.trim()).join("  |  ")}
                  </option>
                ))}
              </NativeSelect>
            </div>
            {loading ? (
              <div className="flex justify-center py-6"><Spinner /></div>
            ) : cells && (
              <ul className="divide-y rounded-xl border">
                {cells.map((c) => (
                  <li key={c.text} className="grid items-center gap-2 px-3 py-2 sm:grid-cols-[minmax(0,1fr)_260px]">
                    <span className="truncate text-sm font-medium" title={c.text}>&ldquo;{c.text}&rdquo;</span>
                    <NativeSelect aria-label={`Column ${c.text}`} value={roles[c.text] ?? "ignore"} onChange={(e) => setRoles((r) => ({ ...r, [c.text]: e.target.value as ColumnRole }))}
                      className={cn((roles[c.text] ?? "ignore") === "ignore" && "text-muted-foreground")}>
                      {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                    </NativeSelect>
                  </li>
                ))}
              </ul>
            )}
            {cells && !loading && (duplicate || missing) && (
              <p className="text-xs text-amber-700 dark:text-amber-300">
                {duplicate ? `${duplicate.label} is chosen for more than one column.` : `Mark ${missing}.`}
              </p>
            )}
            {error && <Notice variant="error">{error}</Notice>}
          </div>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button loading={saving} disabled={!companyName || !cells || loading || !!duplicate || !!missing} onClick={save}>Save columns</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
