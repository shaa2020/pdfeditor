"use client";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Calculator, Check, CheckCheck, CheckSquare, ClipboardList, Eraser, Grid3x3, Layers, Image as ImageIcon, ListPlus, Move, RotateCcw, Stamp, Square, Trash2, Type, UserCheck, X } from "lucide-react";
import type { Change, ChangeResult, JobItem, MarkKind, StampColor, StyleOverride } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Notice, NoticeGroup } from "@/components/common";
import { cn } from "@/lib/utils";
import { itemApi } from "./item-actions";
import { StyleControls } from "./page-tools";

const SOURCE_LABEL: Record<string, string> = {
  field: "Field", rule: "Rule", manual: "Selected text", find_replace: "Find & replace", insert: "Added text",
  whiteout: "White-out", stamp: "Stamp", image: "Image", add_line: "New line", move_area: "Moved area",
  mark: "Mark", comb: "Letter boxes", form: "Form field",
};
const isForm = (c: Change) => c.kind === "form_fill" || c.kind === "form_flatten";
export const MARK_LABEL: Record<MarkKind, string> = { check: "Tick", cross: "Cross", dot: "Dot", circle: "Circle", strike: "Strike-through" };
const isGraphic = (c: Change) => !!c.kind && c.kind !== "text" && c.kind !== "add_line";
const isAddedLine = (c: Change) => c.kind === "add_line";
const lineSummary = (c: Change) => {
  const v = c.line_values;
  if (!v || !(v.description || v.amount)) return c.new_text;
  const calc = v.quantity && v.unit_price ? `${v.quantity} × ${v.unit_price} = ` : "";
  return `${v.description} · ${calc}${v.amount}`;
};
export const changeTitle = (c: Change) => c.field_label ?? SOURCE_LABEL[c.source] ?? "Change";

function KindIcon({ change }: { change: Change }) {
  const cls = "h-3.5 w-3.5 shrink-0";
  if (change.kind === "image") return <ImageIcon className={cls} />;
  if (change.kind === "stamp") return <Stamp className={cls} />;
  if (change.kind === "whiteout") return <Square className={cls} />;
  if (change.kind === "move_area") return <Move className={cls} />;
  if (change.kind === "mark") return <CheckSquare className={cls} />;
  if (change.kind === "comb") return <Grid3x3 className={cls} />;
  if (change.kind === "form_fill") return <ClipboardList className={cls} />;
  if (change.kind === "form_flatten") return <Layers className={cls} />;
  if (change.kind === "add_line") return <ListPlus className={cls} />;
  if (change.auto === "totals") return <Calculator className={cls} />;
  if (change.source === "insert") return <Type className={cls} />;
  return null;
}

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
  secondApproval,
}: {
  changes: Change[];
  activeId?: string | null;
  onSelect: (c: Change) => void;
  onDecide?: (c: Change, status: "approved" | "rejected") => void;
  readOnly?: boolean;
  /** mark financial changes as needing a second person's approval */
  secondApproval?: boolean;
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
                  <span className="flex min-w-0 items-center gap-1 truncate text-muted-foreground"><KindIcon change={c} />{changeTitle(c)}{c.rule_find ? ` · “${c.rule_find}”` : ""}</span>
                  <span className="flex shrink-0 items-center gap-1">
                    {secondApproval && c.financial && c.status !== "rejected" && (
                      <span className="inline-flex items-center gap-0.5 rounded bg-primary/10 px-1 py-px text-[10px] font-medium text-primary" title="Changes an amount, IBAN or VAT number: a second person has to approve it before it is saved">
                        <UserCheck className="!size-3" /> 2nd approval
                      </span>
                    )}
                    <ChangeStatusBadge change={c} />
                  </span>
                </div>
                {isAddedLine(c) ? (
                  <span className="max-w-full truncate rounded bg-success/12 px-1 text-success">+ {lineSummary(c)}</span>
                ) : isGraphic(c) ? (
                  <div className="text-muted-foreground">{c.kind === "move_area" ? (c.dx || c.dy ? "Everything in the box moved" : "Not moved yet") : c.kind === "form_flatten" ? "Values become part of the page" : c.kind === "form_fill" || c.kind === "comb" ? `“${c.new_text}”` : c.kind === "mark" ? "Drawn on the page" : c.kind === "whiteout" ? "Area covered" : c.kind === "stamp" ? `“${c.new_text}”` : c.cover ? "Replaces what is underneath" : "Placed on top"}</div>
                ) : c.source === "insert" ? (
                  <span className="max-w-full truncate rounded bg-success/12 px-1 text-success">+ {c.new_text}</span>
                ) : (
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="max-w-full truncate rounded bg-destructive/10 px-1 text-destructive line-through">{c.original_text || "(empty)"}</span>
                    <span className="text-muted-foreground">→</span>
                    <span className="max-w-full truncate rounded bg-success/12 px-1 text-success">{c.new_text || "(deleted)"}</span>
                  </div>
                )}
                {!readOnly && onDecide && c.status === "pending" && (
                  <div className="mt-1.5 flex gap-1">
                    <Button size="sm" variant="outline" className="md:h-6 md:px-2 md:text-[11px]" onClick={(e) => { e.stopPropagation(); onDecide(c, "approved"); }}><Check className="!size-3" /> Approve</Button>
                    <Button size="sm" variant="ghost" className="md:h-6 md:px-2 md:text-[11px]" onClick={(e) => { e.stopPropagation(); onDecide(c, "rejected"); }}><X className="!size-3" /> Reject</Button>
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
        <div className="flex items-center gap-1.5 text-sm font-semibold"><KindIcon change={change} />{changeTitle(change)}</div>
        <ChangeStatusBadge change={change} />
      </div>
      <div className="text-xs text-muted-foreground">Page {change.page + 1}{change.ocr ? " · OCR text" : ""}{change.confidence != null ? ` · confidence ${Math.round(change.confidence)}%` : ""}</div>

      {!readOnly && !isForm(change) && <MovePad title={moveTitle(change)} parts={moveParts(change)} busy={busy} onMove={(dx, dy, cell) => run(() => ia.update(change.id, cell ? { dx, dy, cell } : { dx, dy }))} />}

      {change.kind === "mark" && <MarkEditor change={change} readOnly={readOnly} onSave={(patch) => run(() => ia.update(change.id, patch))} />}
      {(change.kind === "comb" || change.kind === "form_fill") && (
        <FormValueEditor change={change} readOnly={readOnly} onSave={(v) => run(() => ia.update(change.id, { new_text: v }))} />
      )}
      {change.kind === "form_flatten" && (
        <p className="text-sm text-muted-foreground">The filled-in values are written onto the page, so nobody can change them in a PDF reader. The form fields themselves are removed.</p>
      )}
      {change.kind === "stamp" && <StampEditor change={change} readOnly={readOnly} onSave={(patch) => run(() => ia.update(change.id, patch))} />}
      {change.kind === "move_area" && (
        <p className="text-sm text-muted-foreground">Everything inside the box (text, lines and pictures) is cut out and drawn again where you move it. Use the arrows above.</p>
      )}
            {(change.kind === "image" || change.kind === "whiteout") && (
        <p className="text-sm text-muted-foreground">
          {change.kind === "whiteout" ? "Everything inside this box is covered with the page background, and text under it is removed." : change.cover ? "The image replaces what was underneath (for example an old logo)." : "The image is placed on top of the page."}
          {" "}Use the arrows above to move it.
        </p>
      )}
      {isAddedLine(change) && (
        <div className="space-y-2">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md border bg-muted/40 px-3 py-2 text-sm">
            {(change.values ? Object.entries(change.values) : ([["Description", "description"], ["Quantity", "quantity"], ["Price", "unit_price"], ["Amount", "amount"]] as const)
              .map(([label, k]) => [label, change.line_values?.[k] ?? ""] as [string, string]))
              .filter(([, v]) => v)
              .map(([label, v]) => (<div key={label} className="contents"><dt className="text-muted-foreground">{label}</dt><dd className="font-medium">{v}</dd></div>))}
          </dl>
          <p className="text-xs text-muted-foreground">Written under the table&apos;s line in the same font and columns; the content below moves down. To change it, delete it and add the line again.</p>
        </div>
      )}
      {!isGraphic(change) && !isAddedLine(change) && (<>
      {change.source !== "insert" && <div className="space-y-1.5">
        <Label className="text-xs text-muted-foreground">Original value</Label>
        <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm break-words whitespace-pre-wrap">{change.original_text || <span className="text-muted-foreground">(empty area)</span>}</div>
        {change.context && change.context !== change.original_text && (
          <div className="text-[11px] text-muted-foreground break-words">Context: {change.context.replace("[[", "«").replace("]]", "»")}</div>
        )}
      </div>}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <Label htmlFor="new-text" className="text-xs text-muted-foreground">{change.source === "insert" ? "Text" : "Replacement value"}</Label>
          {!readOnly && change.source !== "insert" && change.new_text !== "" && (
            <button type="button" className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-destructive" onClick={() => run(() => ia.update(change.id, { new_text: "" }))}><Eraser className="h-3 w-3" /> Delete this text</button>
          )}
        </div>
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
      {!readOnly && (
        <div className="space-y-1.5">
          <Label className="text-xs text-muted-foreground">Text style</Label>
          <StyleControls
            value={{ ...(change.style_override ?? {}), color: change.style_override?.color ?? change.style?.color, size: change.style_override?.size ?? change.font_size ?? undefined }}
            fallbackFont={change.style?.font?.split("+").pop()}
            onChange={(patch) => {
              const next: StyleOverride = { ...(change.style_override ?? {}), ...patch };
              (Object.keys(next) as (keyof StyleOverride)[]).forEach((k) => next[k] === undefined && delete next[k]);
              run(() => ia.update(change.id, { style_override: next }));
            }}
            onReset={change.style_override ? () => run(() => ia.update(change.id, { style_override: {}, font_size: 0 })) : undefined}
          />
          <p className="text-[11px] text-muted-foreground">Leave these alone to keep the original look. {result?.font_used ? `Now written in ${result.font_used}.` : ""}</p>
        </div>
      )}
      </>)}

      {warnings.length > 0 && (
        warnings.length === 1
          ? <Notice dismissible variant={change.needs_review ? "warning" : "info"}><span className="text-xs">{warnings[0]}</span></Notice>
          : <NoticeGroup className="text-xs" items={warnings.map((w) => ({ variant: change.needs_review ? "warning" as const : "info" as const, message: w, key: w }))} />
      )}
      {result && (
        <div className="rounded-lg border p-3 text-xs">
          <div className="mb-1 font-medium">Preview result</div>
          {result.error ? (
            <div className="text-destructive">{result.error}</div>
          ) : (
            <div className="space-y-0.5 text-muted-foreground">
              <div>Method: <span className="text-foreground">{result.mode_used === "native" ? "Native text replacement" : "Overlay"}</span></div>
{result.font_used &&               <div>Font: <span className="text-foreground">{result.font_used}{result.final_size ? ` · ${result.final_size}pt` : ""}</span>{result.font_substituted && <Badge variant="warning" className="ml-1">substituted</Badge>}</div>}
              <div>Verification: {result.verified ? <span className="text-success">no unrelated text changed</span> : <span className="text-destructive">needs manual review</span>}</div>
            </div>
          )}
          {resultWarnings.length > 0 && <ul className="mt-1 list-disc pl-4 text-amber-700 dark:text-amber-300">{resultWarnings.map((w) => <li key={w}>{w}</li>)}</ul>}
        </div>
      )}

      {!readOnly && (
        <>
          {!isAddedLine(change) && <details className="rounded-lg border p-3 text-sm">
            <summary className="cursor-pointer text-xs font-medium">{isGraphic(change) ? "Exact position" : "Alignment and exact position"}</summary>
            <div className="mt-3 grid grid-cols-2 gap-2">
              {!isGraphic(change) && (<>
              <div className="space-y-1">
                <Label className="text-xs">Alignment</Label>
                <NativeSelect className="md:h-8 md:text-xs" value={change.align} onChange={(e) => run(() => ia.update(change.id, { align: e.target.value as Change["align"] }))}>
                  <option value="auto">Automatic</option>
                  <option value="left">Left</option>
                  <option value="right">Right</option>
                  <option value="center">Center</option>
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label className="text-xs">Method</Label>
                <NativeSelect className="md:h-8 md:text-xs" value={change.mode} onChange={(e) => run(() => ia.update(change.id, { mode: e.target.value as Change["mode"] }))}>
                  <option value="auto">Automatic</option>
                  <option value="native">Native replacement</option>
                  <option value="overlay">Overlay</option>
                </NativeSelect>
              </div>
              </>)}
              <NumberField label="Right (pt, minus = left)" value={change.dx} step={0.5} onCommit={(v) => run(() => ia.update(change.id, { dx: v }))} />
              <NumberField label="Down (pt, minus = up)" value={change.dy} step={0.5} onCommit={(v) => run(() => ia.update(change.id, { dy: v }))} />
            </div>
          </details>}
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

/** The movable parts of a change: the whole thing, plus each column of an added line. */
export type MovePart = { key: string | null; label: string; dx: number; dy: number };
export function moveParts(c: Change): MovePart[] {
  const whole: MovePart = { key: null, label: isAddedLine(c) ? "Whole line" : "All", dx: c.dx || 0, dy: c.dy || 0 };
  if (!isAddedLine(c) || !c.cells?.length) return [whole];
  const byText = Object.fromEntries(Object.entries(c.values ?? {}).map(([label, v]) => [v, label]));
  return [whole, ...c.cells.filter((x) => x.text.trim()).map((x) => ({
    key: x.column, label: x.label || byText[x.text] || x.column, dx: x.dx || 0, dy: x.dy || 0,
  }))];
}

export const moveTitle = (c: Change) =>
  isAddedLine(c) ? "Move this line" : c.kind === "image" ? "Move this image" : c.kind === "stamp" ? "Move this stamp"
    : c.kind === "whiteout" ? "Move this box" : c.kind === "mark" ? "Move this mark" : c.kind === "comb" ? "Move these letters" : c.kind === "move_area" ? "Move this area" : "Move this text";

export const clampOffset = (v: number) => Math.max(-200, Math.min(200, Math.round(v * 10) / 10));

function MovePad({ title, parts, busy, onMove }: { title: string; parts: MovePart[]; busy?: boolean; onMove: (dx: number, dy: number, cell?: string) => void }) {
  const [step, setStep] = useState(1);
  const [partKey, setPartKey] = useState<string | null>(null);
  const part = parts.find((p) => p.key === partKey) ?? parts[0];
  const { dx, dy } = part;
  const move = (x: number, y: number) => onMove(x, y, part.key ?? undefined);
  const nudge = (x: number, y: number) => move(clampOffset(dx + x * step), clampOffset(dy + y * step));
  const arrow = (label: string, Icon: typeof ArrowUp, x: number, y: number, area: string) => (
    <Button type="button" size="icon" variant="outline" className={cn("size-10", area)} aria-label={label} title={label} disabled={busy} onClick={() => nudge(x, y)}>
      <Icon />
    </Button>
  );
  return (
    <div className="space-y-2 rounded-lg border p-3">
      <div className="flex items-center justify-between gap-2">
        <Label className="text-xs font-medium">{title}</Label>
        <div className="flex rounded-md border p-0.5 text-xs" role="group" aria-label="Step size">
          {[1, 5].map((s) => (
            <button key={s} type="button" aria-pressed={step === s} onClick={() => setStep(s)}
              className={cn("rounded px-2 py-1", step === s ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
              {s} pt
            </button>
          ))}
        </div>
      </div>
      {parts.length > 1 && (
        <div className="space-y-1">
          <div className="text-xs text-muted-foreground">What to move</div>
          <div className="flex flex-wrap gap-1" role="group" aria-label="What to move">
            {parts.map((p) => (
              <button key={p.key ?? "all"} type="button" aria-pressed={p === part} onClick={() => setPartKey(p.key)}
                className={cn("rounded-md border px-2.5 py-1.5 text-xs", p === part ? "border-primary bg-primary text-primary-foreground" : "hover:bg-accent")}>
                {p.label}{p !== part && (p.dx || p.dy) ? " (moved)" : ""}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="flex items-center gap-4">
        <div className="grid grid-cols-3 grid-rows-3 gap-1">
          {arrow("Move up", ArrowUp, 0, -1, "col-start-2 row-start-1")}
          {arrow("Move left", ArrowLeft, -1, 0, "col-start-1 row-start-2")}
          {arrow("Move right", ArrowRight, 1, 0, "col-start-3 row-start-2")}
          {arrow("Move down", ArrowDown, 0, 1, "col-start-2 row-start-3")}
        </div>
        <div className="space-y-2 text-xs text-muted-foreground">
          <div>
            {dx === 0 && dy === 0 ? "In its original place." : (
              <>
                {dx !== 0 && <div>{Math.abs(dx)} pt {dx > 0 ? "right" : "left"}</div>}
                {dy !== 0 && <div>{Math.abs(dy)} pt {dy > 0 ? "down" : "up"}</div>}
              </>
            )}
          </div>
          {(dx !== 0 || dy !== 0) && (
            <Button type="button" size="sm" variant="ghost" className="-ml-2 h-7" disabled={busy} onClick={() => move(0, 0)}><RotateCcw /> Reset</Button>
          )}
        </div>
      </div>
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

const STAMP_COLORS: StampColor[] = ["red", "green", "blue", "black"];
const STAMP_SWATCH: Record<StampColor, string> = { red: "#cc1c1c", green: "#0d8040", blue: "#1a40b3", black: "#1a1a1a" };

function StampEditor({ change, readOnly, onSave }: { change: Change; readOnly?: boolean; onSave: (patch: { new_text?: string; stamp_color?: StampColor }) => void }) {
  const [text, setText] = useState(change.new_text);
  useEffect(() => setText(change.new_text), [change.id, change.new_text]);
  return (
    <div className="space-y-2">
      <Label htmlFor="stamp-text" className="text-xs text-muted-foreground">Stamp text</Label>
      <div className="flex gap-2">
        <Input id="stamp-text" value={text} maxLength={40} disabled={readOnly} onChange={(e) => setText(e.target.value.toUpperCase())} />
        {!readOnly && text && text !== change.new_text && <Button size="sm" className="h-9" onClick={() => onSave({ new_text: text })}>Save</Button>}
      </div>
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        Colour
        {STAMP_COLORS.map((c) => (
          <button key={c} type="button" disabled={readOnly} aria-label={c} onClick={() => onSave({ stamp_color: c })}
            className={cn("h-6 w-6 rounded-full border-2", (change.stamp_color ?? "red") === c ? "border-foreground" : "border-transparent")} style={{ background: STAMP_SWATCH[c] }} />
        ))}
      </div>
    </div>
  );
}

const MARKS: MarkKind[] = ["check", "cross", "dot", "circle", "strike"];

function MarkEditor({ change, readOnly, onSave }: { change: Change; readOnly?: boolean; onSave: (patch: { mark?: MarkKind; stamp_color?: StampColor }) => void }) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
        Mark
        {MARKS.map((m) => (
          <Button key={m} type="button" size="sm" variant={(change.mark ?? "check") === m ? "default" : "outline"} className="h-7 px-2 text-xs" disabled={readOnly} onClick={() => onSave({ mark: m })}>
            {MARK_LABEL[m]}
          </Button>
        ))}
      </div>
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        Colour
        {STAMP_COLORS.map((c) => (
          <button key={c} type="button" disabled={readOnly} aria-label={c} onClick={() => onSave({ stamp_color: c })}
            className={cn("h-6 w-6 rounded-full border-2", (change.stamp_color ?? "black") === c ? "border-foreground" : "border-transparent")} style={{ background: STAMP_SWATCH[c] }} />
        ))}
      </div>
    </div>
  );
}

function FormValueEditor({ change, readOnly, onSave }: { change: Change; readOnly?: boolean; onSave: (value: string) => void }) {
  const [text, setText] = useState(change.new_text);
  useEffect(() => setText(change.new_text), [change.id, change.new_text]);
  const tick = change.kind === "form_fill" && change.field_type === "checkbox";
  if (tick) {
    const on = change.new_text !== "Off" && change.new_text !== "";
    return (
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" className="size-4 accent-primary" checked={on} disabled={readOnly} onChange={(e) => onSave(e.target.checked ? "Yes" : "Off")} />
        Ticked
      </label>
    );
  }
  if (change.kind === "form_fill" && change.field_type === "radio") {
    return <p className="text-sm">Chosen option: <b>{change.new_text}</b>. Pick another one in the <b>Form</b> tab.</p>;
  }
  return (
    <div className="space-y-1.5">
      <Label htmlFor="form-value" className="text-xs text-muted-foreground">{change.kind === "comb" ? `Text (one character per box, ${change.comb_cells ?? ""} boxes)` : "Value"}</Label>
      <div className="flex gap-2">
        <Input id="form-value" value={text} maxLength={change.kind === "comb" ? change.comb_cells : 1000} disabled={readOnly} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && text !== change.new_text) onSave(text); }} />
        {!readOnly && text !== change.new_text && <Button size="sm" className="h-9" onClick={() => onSave(text)}>Save</Button>}
      </div>
    </div>
  );
}
