"use client";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, Check, CheckCheck, RotateCcw, Trash2, X } from "lucide-react";
import type { Change, ChangeResult, JobItem } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Notice } from "@/components/common";
import { cn } from "@/lib/utils";
import { itemApi } from "./item-actions";

const SOURCE_LABEL: Record<string, string> = { field: "Field", rule: "Rule", manual: "Manual area", find_replace: "Find & replace" };

export function ChangeStatusBadge({ change }: { change: Change }) {
  if (change.status === "approved") return <Badge variant="success"><Check /> Approved</Badge>;
  if (change.status === "rejected") return <Badge variant="muted"><X /> Rejected</Badge>;
  return change.needs_review ? <Badge variant="destructive"><AlertTriangle /> Review</Badge> : <Badge variant="warning">Pending</Badge>;
}

/** Compact list of changes grouped by page. */
export function ChangeList({
  changes,
  activeId,
  onSelect,
  onDecide,
  readOnly,
}: {
  changes: Change[];
  activeId?: string | null;
  onSelect: (c: Change) => void;
  onDecide?: (c: Change, status: "approved" | "rejected") => void;
  readOnly?: boolean;
}) {
  if (!changes.length) return <p className="px-1 py-6 text-center text-sm text-muted-foreground">No changes yet.</p>;
  const pages = [...new Set(changes.map((c) => c.page))].sort((a, b) => a - b);
  return (
    <div className="space-y-3">
      {pages.map((p) => (
        <div key={p}>
          <div className="mb-1 px-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Page {p + 1}</div>
          <ul className="space-y-1.5">
            {changes.filter((c) => c.page === p).map((c) => (
              <li
                key={c.id}
                className={cn(
                  "cursor-pointer rounded-lg border p-2 text-xs transition-colors hover:bg-muted/50",
                  activeId === c.id && "border-primary ring-1 ring-primary/40",
                  c.status === "rejected" && "opacity-60",
                )}
                onClick={() => onSelect(c)}
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="truncate text-muted-foreground">{c.field_label ?? SOURCE_LABEL[c.source] ?? c.source}{c.rule_find ? ` · “${c.rule_find}”` : ""}</span>
                  <ChangeStatusBadge change={c} />
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  <span className="max-w-full truncate rounded bg-destructive/10 px-1 text-destructive line-through">{c.original_text || "(empty)"}</span>
                  <span className="text-muted-foreground">→</span>
                  <span className="max-w-full truncate rounded bg-success/12 px-1 text-success">{c.new_text || "(remove)"}</span>
                </div>
                {!readOnly && onDecide && c.status === "pending" && (
                  <div className="mt-1.5 flex gap-1">
                    <Button size="sm" variant="outline" className="h-6 px-2 text-[11px]" onClick={(e) => { e.stopPropagation(); onDecide(c, "approved"); }}><Check className="!size-3" /> Approve</Button>
                    <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px]" onClick={(e) => { e.stopPropagation(); onDecide(c, "rejected"); }}><X className="!size-3" /> Reject</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** Detailed view of one change: original vs replacement, approval and positioning controls. */
export function ChangeDetail({
  jobId,
  itemId,
  change,
  result,
  onUpdated,
  readOnly,
}: {
  jobId: string;
  itemId: string;
  change: Change;
  result?: ChangeResult;
  onUpdated: (item: JobItem) => void;
  readOnly?: boolean;
}) {
  const ia = itemApi(jobId, itemId);
  const [text, setText] = useState(change.new_text);
  const [busy, setBusy] = useState(false);
  useEffect(() => setText(change.new_text), [change.id, change.new_text]);

  const run = async (fn: () => Promise<JobItem>) => {
    setBusy(true);
    try {
      onUpdated(await fn());
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Update failed");
    } finally {
      setBusy(false);
    }
  };
  const warnings = [...(change.review_reasons ?? []), ...change.warnings.filter((w) => !(change.review_reasons ?? []).includes(w))];
  const resultWarnings = (result?.warnings ?? []).filter((w) => !warnings.includes(w));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="text-sm font-semibold">{change.field_label ?? SOURCE_LABEL[change.source] ?? "Change"}</div>
        <ChangeStatusBadge change={change} />
      </div>
      <div className="text-xs text-muted-foreground">Page {change.page + 1}{change.ocr ? " · OCR text" : ""}{change.confidence != null ? ` · confidence ${Math.round(change.confidence)}%` : ""}</div>

      <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">Original value</Label>
        <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm break-words whitespace-pre-wrap">{change.original_text || <span className="text-muted-foreground">(empty area)</span>}</div>
        {change.context && change.context !== change.original_text && (
          <div className="text-[11px] text-muted-foreground break-words">Context: {change.context.replace("[[", "«").replace("]]", "»")}</div>
        )}
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="new-text" className="text-xs text-muted-foreground">Replacement value</Label>
        {change.source === "manual" ? (
          <div className="space-y-2">
            <Textarea id="new-text" value={text} onChange={(e) => setText(e.target.value)} disabled={readOnly}
              rows={Math.min(10, Math.max(2, text.split("\n").length + 1))} className="font-mono text-xs whitespace-pre" />
            {!readOnly && text !== change.new_text && (
              <Button size="sm" className="h-9 w-full" loading={busy} onClick={() => run(() => ia.update(change.id, { new_text: text }))}>Save</Button>
            )}
          </div>
        ) : (
          <div className="flex gap-2">
            <Input id="new-text" value={text} onChange={(e) => setText(e.target.value)} disabled={readOnly} />
            {!readOnly && text !== change.new_text && (
              <Button size="sm" className="h-9" loading={busy} onClick={() => run(() => ia.update(change.id, { new_text: text }))}>Save</Button>
            )}
          </div>
        )}
      </div>

      {warnings.length > 0 && (
        <Notice variant={change.needs_review ? "warning" : "info"}>
          <ul className="list-disc space-y-0.5 pl-4 text-xs">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </Notice>
      )}
      {result && (
        <div className="rounded-lg border p-3 text-xs">
          <div className="mb-1 font-medium">Preview result</div>
          {result.error ? (
            <div className="text-destructive">{result.error}</div>
          ) : (
            <div className="space-y-0.5 text-muted-foreground">
              <div>Method: <span className="text-foreground">{result.mode_used === "native" ? "Native text replacement" : "Overlay"}</span></div>
              <div>Font: <span className="text-foreground">{result.font_used}{result.final_size ? ` · ${result.final_size}pt` : ""}</span>{result.font_substituted && <Badge variant="warning" className="ml-1">substituted</Badge>}</div>
              <div>Verification: {result.verified ? <span className="text-success">no unrelated text changed</span> : <span className="text-destructive">needs manual review</span>}</div>
            </div>
          )}
          {resultWarnings.length > 0 && <ul className="mt-1 list-disc pl-4 text-amber-700 dark:text-amber-300">{resultWarnings.map((w) => <li key={w}>{w}</li>)}</ul>}
        </div>
      )}

      {!readOnly && (
        <>
          <details className="rounded-lg border p-3 text-sm">
            <summary className="cursor-pointer text-xs font-medium">Adjust position & style</summary>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <Label className="text-xs">Alignment</Label>
                <NativeSelect className="h-8 text-xs" value={change.align} onChange={(e) => run(() => ia.update(change.id, { align: e.target.value as Change["align"] }))}>
                  <option value="auto">Automatic</option>
                  <option value="left">Left</option>
                  <option value="right">Right</option>
                  <option value="center">Center</option>
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label className="text-xs">Method</Label>
                <NativeSelect className="h-8 text-xs" value={change.mode} onChange={(e) => run(() => ia.update(change.id, { mode: e.target.value as Change["mode"] }))}>
                  <option value="auto">Automatic</option>
                  <option value="native">Native replacement</option>
                  <option value="overlay">Overlay</option>
                </NativeSelect>
              </div>
              <NumberField label="Font size (pt)" value={change.font_size ?? 0} placeholder={String(Math.round((change.style?.size ?? 10) * 10) / 10)} step={0.5} onCommit={(v) => run(() => ia.update(change.id, { font_size: v || 0 }))} />
              <div />
              <NumberField label="Move right (pt)" value={change.dx} step={0.5} onCommit={(v) => run(() => ia.update(change.id, { dx: v }))} />
              <NumberField label="Move down (pt)" value={change.dy} step={0.5} onCommit={(v) => run(() => ia.update(change.id, { dy: v }))} />
            </div>
          </details>
          <div className="flex flex-wrap gap-2">
            {change.status !== "approved" && (
              <Button size="sm" variant="success" loading={busy} onClick={() => run(() => ia.update(change.id, { status: "approved" }))}><Check /> Approve</Button>
            )}
            {change.status !== "rejected" && (
              <Button size="sm" variant="outline" loading={busy} onClick={() => run(() => ia.update(change.id, { status: "rejected" }))}><X /> Reject</Button>
            )}
            {change.status !== "pending" && (
              <Button size="sm" variant="ghost" onClick={() => run(() => ia.update(change.id, { status: "pending" }))}><RotateCcw /> Undo decision</Button>
            )}
            <Button size="sm" variant="ghost" className="ml-auto text-destructive" onClick={() => run(() => ia.remove(change.id))}><Trash2 /> Remove</Button>
          </div>
        </>
      )}
    </div>
  );
}

function NumberField({ label, value, onCommit, step = 1, placeholder }: { label: string; value: number; onCommit: (v: number) => void; step?: number; placeholder?: string }) {
  const [v, setV] = useState(value ? String(value) : "");
  useEffect(() => setV(value ? String(value) : ""), [value]);
  return (
    <div className="space-y-1">
      <Label className="text-xs">{label}</Label>
      <Input
        className="h-8 text-xs"
        type="number"
        step={step}
        value={v}
        placeholder={placeholder ?? "0"}
        onChange={(e) => setV(e.target.value)}
        onBlur={() => Number(v || 0) !== value && onCommit(Number(v || 0))}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      />
    </div>
  );
}

export function DecisionBar({ changes, onApproveUnflagged, onApproveAll, onRejectAll, busy }: { changes: Change[]; onApproveUnflagged: () => void; onApproveAll: () => void; onRejectAll: () => void; busy?: boolean }) {
  const pending = changes.filter((c) => c.status === "pending");
  const flagged = pending.filter((c) => c.needs_review);
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <Badge variant="warning">{pending.length} pending</Badge>
      {flagged.length > 0 && <Badge variant="destructive">{flagged.length} need review</Badge>}
      <Badge variant="success">{changes.filter((c) => c.status === "approved").length} approved</Badge>
      <Badge variant="muted">{changes.filter((c) => c.status === "rejected").length} rejected</Badge>
      <div className="flex-1" />
      {pending.length > flagged.length && <Button size="sm" variant="outline" disabled={busy} onClick={onApproveUnflagged}><CheckCheck /> Approve unflagged</Button>}
      {pending.length > 0 && <Button size="sm" variant="outline" disabled={busy} onClick={onApproveAll}><Check /> Approve all</Button>}
      {pending.length > 0 && <Button size="sm" variant="ghost" disabled={busy} onClick={onRejectAll}><X /> Reject all</Button>}
    </div>
  );
}
