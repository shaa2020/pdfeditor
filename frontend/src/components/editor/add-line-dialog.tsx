"use client";
import { useEffect, useMemo, useState } from "react";
import type { JobItem, LineInfo } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Notice } from "@/components/common";
import { formatLike, parseAmount } from "@/lib/money";
import type { itemApi } from "./item-actions";

type Ia = ReturnType<typeof itemApi>;

/** Add a line under the invoice's last line, written like it; the totals follow. */
export function AddLineDialog({
  open,
  onOpenChange,
  ia,
  onAdded,
  onSetColumns,
  fieldsKey,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  ia: Ia;
  onAdded: (item: JobItem) => void;
  /** opens the line-item columns dialog, for invoices whose lines were not recognised */
  onSetColumns?: () => void;
  /** changes when the detected fields are reloaded */
  fieldsKey?: number;
}) {
  const [info, setInfo] = useState<LineInfo | null>(null);
  const [description, setDescription] = useState("");
  const [quantity, setQuantity] = useState("");
  const [price, setPrice] = useState("");
  const [amount, setAmount] = useState("");
  const [amountTyped, setAmountTyped] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setDescription(""); setQuantity(""); setPrice(""); setAmount(""); setAmountTyped(false); setError("");
    ia.lineInfo().then(setInfo).catch(() => setInfo({ available: false }));
  }, [open, ia, fieldsKey]);

  const ex = info?.available ? info.example : undefined;
  const has = (col: string) => !info?.available || info.columns.includes(col);
  // quantity x price, written like the last line's amount, while the amount is not typed by hand
  const computed = useMemo(() => {
    const q = parseAmount(quantity, ex?.amount), p = parseAmount(price, ex?.amount);
    if (q == null || p == null) return "";
    return formatLike(ex?.amount || ex?.unit_price || "0.00", Math.round(q * p * 100) / 100, ex?.amount);
  }, [quantity, price, ex]);
  const shownAmount = amountTyped ? amount : computed;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const it = await ia.addLine({ description, quantity, unit_price: price, amount: amountTyped ? amount : "" });
      onAdded(it);
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The line could not be added");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add a line</DialogTitle>
          <DialogDescription>
            The new line goes under the last line, in the same font and columns. Everything below the table moves down to make room, and the totals are recalculated.
          </DialogDescription>
        </DialogHeader>
        {info && !info.available ? (
          <div className="space-y-3">
            <Notice variant="warning">No invoice lines were recognised on this document yet, so DocuFlow doesn&apos;t know where to put a new line.</Notice>
            {onSetColumns && (
              <p className="text-sm text-muted-foreground">
                Show DocuFlow the table&apos;s columns (description, quantity, price, amount) and the lines are read again. Then come back to Add line.
              </p>
            )}
          </div>
        ) : (
          <form id="add-line" onSubmit={submit} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="al-desc">Description</Label>
              <Input id="al-desc" autoFocus value={description} onChange={(e) => setDescription(e.target.value)} placeholder={ex?.description || "Article"} />
            </div>
            <div className="grid grid-cols-3 gap-2">
              {has("quantity") && (
                <div className="space-y-1.5">
                  <Label htmlFor="al-qty">Quantity</Label>
                  <Input id="al-qty" inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} placeholder={ex?.quantity || "1"} />
                </div>
              )}
              {has("unit_price") && (
                <div className="space-y-1.5">
                  <Label htmlFor="al-price">Price</Label>
                  <Input id="al-price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} placeholder={ex?.unit_price || "0.00"} />
                </div>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="al-amount">Amount</Label>
                <Input id="al-amount" inputMode="decimal" value={shownAmount}
                  onChange={(e) => { setAmount(e.target.value); setAmountTyped(e.target.value !== ""); }}
                  placeholder={ex?.amount || "Quantity × price"} />
              </div>
            </div>
            <p className="text-xs text-muted-foreground">
              Type plain numbers; they are written like the line above{ex?.unit_price ? ` (for example ${ex.unit_price})` : ""}. The amount is quantity × price unless you type it.
            </p>
            {error && <Notice variant="error">{error}</Notice>}
          </form>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          {info?.available === false && onSetColumns && <Button onClick={onSetColumns}>Set the table columns</Button>}
          {info?.available !== false && (
            <Button type="submit" form="add-line" loading={saving} disabled={!description.trim() || !shownAmount.trim()}>Add line</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
