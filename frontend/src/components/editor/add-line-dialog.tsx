"use client";
import { useEffect, useMemo, useState } from "react";
import type { JobItem, LineAnchor, LineColumn, LineInfo } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Notice } from "@/components/common";
import { formatLike, parseAmount } from "@/lib/money";
import type { itemApi } from "./item-actions";

type Ia = ReturnType<typeof itemApi>;

/** Add a line under a table's line, written like it; the totals follow. */
export function AddLineDialog({
  open,
  onOpenChange,
  ia,
  onAdded,
  anchor,
  fieldsKey,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  ia: Ia;
  onAdded: (item: JobItem) => void;
  /** a row the user pointed at (Select area): the new line goes under it */
  anchor?: LineAnchor | null;
  /** changes when the detected fields are reloaded */
  fieldsKey?: number;
}) {
  const [info, setInfo] = useState<LineInfo | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [amountTyped, setAmountTyped] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setInfo(null); setValues({}); setAmountTyped(false); setError("");
    (anchor ? ia.lineInfoAt(anchor) : ia.lineInfo())
      .then((r) => {
        setInfo(r);
        // columns that are not figures or the description (a VAT code, a unit) start as on the line above
        if (r.available) setValues(Object.fromEntries(r.columns.filter((c) => !c.role).map((c) => [c.key, c.example])));
      })
      .catch((e) => setInfo({ available: false, reason: e instanceof Error ? e.message : undefined }));
  }, [open, ia, anchor, fieldsKey]);

  const columns: LineColumn[] = info?.available ? info.columns : [];
  const byRole = (role: string) => columns.find((c) => c.role === role);
  const amountCol = byRole("amount");
  const canCompute = !!(byRole("quantity") && byRole("unit_price") && amountCol);
  // quantity x price, written like the line's amount, while the amount is not typed by hand
  const computed = useMemo(() => {
    if (!canCompute || !amountCol) return "";
    const q = parseAmount(values.quantity, amountCol.example), p = parseAmount(values.unit_price, amountCol.example);
    if (q == null || p == null) return "";
    return formatLike(amountCol.example || "0.00", Math.round(q * p * 100) / 100, amountCol.example);
  }, [values.quantity, values.unit_price, canCompute, amountCol]);
  const shown = (c: LineColumn) => (c.role === "amount" && canCompute && !amountTyped ? computed : values[c.key] ?? "");
  const filled = columns.some((c) => c.role !== null && shown(c).trim()) || columns.some((c) => !c.role && (values[c.key] ?? "") !== c.example && values[c.key]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const sent = { ...values };
      if (amountCol && canCompute && !amountTyped) delete sent[amountCol.key]; // worked out on the server
      onAdded(await ia.addLine({ values: sent, anchor: anchor ?? undefined }));
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The line could not be added");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{anchor ? "Add a line under this one" : "Add a line"}</DialogTitle>
          <DialogDescription>
            The new line is written {anchor ? "under the line you selected" : "under the last line of the table"} in the same font and columns. Everything below it moves down to make room, and the totals are updated.
          </DialogDescription>
        </DialogHeader>
        {!info ? (
          <p className="py-6 text-center text-sm text-muted-foreground">Reading the table…</p>
        ) : !info.available ? (
          <div className="space-y-3">
            <Notice variant="warning">{info.reason ?? "No table lines were found on this document."}</Notice>
            {!info.reason?.includes("bank statement") && (
              <p className="text-sm text-muted-foreground">
                Point at the line to copy instead: choose <b>Select area</b> in the toolbar (or press S), drag over that line on the page, then click <b>Add a line under this one</b>.
              </p>
            )}
          </div>
        ) : (
          <form id="add-line" onSubmit={submit} className="space-y-3">
            <div className="grid grid-cols-2 gap-x-2 gap-y-3 sm:grid-cols-3">
              {columns.map((c, i) => (
                <div key={c.key} className={c.role === "description" ? "col-span-2 space-y-1.5 sm:col-span-3" : "space-y-1.5"}>
                  <Label htmlFor={`al-${c.key}`} className="truncate">{c.label}</Label>
                  <Input id={`al-${c.key}`} autoFocus={i === 0} inputMode={c.role && c.role !== "description" ? "decimal" : undefined}
                    value={shown(c)} placeholder={c.example}
                    onChange={(e) => {
                      setValues((v) => ({ ...v, [c.key]: e.target.value }));
                      if (c.role === "amount") setAmountTyped(e.target.value !== "");
                    }} />
                </div>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              The grey text is the line it copies. Type plain numbers; they are written like that line.
              {canCompute ? " The amount is quantity × price unless you type it." : ""} Leave a column empty to leave it blank.
            </p>
            {error && <Notice variant="error">{error}</Notice>}
          </form>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          {info?.available && <Button type="submit" form="add-line" loading={saving} disabled={!filled}>Add line</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
