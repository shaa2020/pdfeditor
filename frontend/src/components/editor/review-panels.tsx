"use client";
import { useEffect, useState } from "react";
import { BadgeCheck, CircleSlash, Clock, Globe2, RefreshCw, ShieldAlert, ShieldCheck, Undo2, UserCheck } from "lucide-react";
import { CalculationTable } from "@/components/editor/calculation-table";
import type { CalculationRow, ApprovalState, Change, ItemChecks, ValidationIssue, ViesResult } from "@/lib/types";
import { timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Spinner } from "@/components/ui/misc";
import type { itemApi } from "./item-actions";

type ItemApi = ReturnType<typeof itemApi>;

/** Live invoice checks on the document as it will be after the current edits, with an EU VIES lookup. */
export function useItemChecks(ia: ItemApi | null, key: string, enabled: boolean) {
  const [checks, setChecks] = useState<ItemChecks | null>(null);
  const [vies, setVies] = useState<{ loading: boolean; results: ViesResult[] | null }>({ loading: false, results: null });
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    if (!ia || !enabled) return;
    let cancelled = false;
    const t1 = setTimeout(() => ia.checks().then((c) => !cancelled && setChecks(c)).catch(() => undefined), 200);
    // VIES answers slowly: ask after the plain checks, and keep showing the last answer meanwhile
    const t2 = setTimeout(() => {
      setVies((v) => ({ ...v, loading: true }));
      ia.checks(true)
        .then((c) => {
          if (cancelled) return;
          setChecks(c);
          setVies({ loading: false, results: c.vies });
        })
        .catch(() => !cancelled && setVies((v) => ({ ...v, loading: false })));
    }, 900);
    return () => {
      cancelled = true;
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [ia, key, enabled, nonce]);
  return { checks, vies, recheck: () => setNonce((n) => n + 1) };
}

export function checkCounts(issues: ValidationIssue[] | undefined) {
  return {
    errors: issues?.filter((i) => i.severity === "error").length ?? 0,
    warnings: issues?.filter((i) => i.severity === "warning").length ?? 0,
  };
}

const ORDER = { error: 0, warning: 1, info: 2 } as const;

export function InvoiceChecks({ checks, vies, onRecheck }: { checks: ItemChecks | null; vies: { loading: boolean; results: ViesResult[] | null }; onRecheck: () => void }) {
  if (!checks) return <div className="flex justify-center py-8"><Spinner /></div>;
  const issues = [...checks.issues].sort((a, b) => ORDER[a.severity] - ORDER[b.severity]);
  const { errors, warnings } = checkCounts(issues);
  const viesIssues = new Set(["vies_invalid", "vies_name_mismatch"]);
  return (
    <div className="space-y-4 text-sm">
      <div className={cn("flex items-start gap-3 rounded-xl border p-3", errors ? "border-destructive/30 bg-destructive/5" : warnings ? "border-warning/40 bg-warning/10" : "border-success/30 bg-success/5")}>
        {errors || warnings ? <ShieldAlert className={cn("mt-0.5 h-5 w-5 shrink-0", errors ? "text-destructive" : "text-amber-600")} /> : <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-success" />}
        <div className="min-w-0 flex-1">
          <div className="font-semibold">
            {errors ? `${errors} problem${errors === 1 ? "" : "s"} to fix` : warnings ? `${warnings} thing${warnings === 1 ? "" : "s"} to check` : "All checks passed"}
            {errors > 0 && warnings > 0 && <span className="font-normal text-muted-foreground">, {warnings} to check</span>}
          </div>
          <div className="text-xs text-muted-foreground">{checks.edited ? "Checked on the document as it will be after your edits." : "Checked on the document as it is now."}</div>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onRecheck} aria-label="Run the checks again" title="Run the checks again"><RefreshCw /></Button>
      </div>

      {issues.filter((i) => !viesIssues.has(i.code)).length > 0 && (
        <ul className="space-y-2">
          {issues.filter((i) => !viesIssues.has(i.code)).map((i, idx) => (
            <li key={idx}><Notice variant={i.severity === "error" ? "error" : i.severity === "warning" ? "warning" : "info"}>{i.message}</Notice></li>
          ))}
        </ul>
      )}

      <div>
        <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-muted-foreground"><Globe2 className="h-3.5 w-3.5" /> VAT number in the EU register (VIES)</div>
        {vies.results === null ? (
          <div className="flex items-center gap-2 rounded-lg border px-3 py-2.5 text-xs text-muted-foreground">{vies.loading ? <><Spinner className="h-3.5 w-3.5" /> Asking VIES…</> : "No EU VAT number to look up."}</div>
        ) : vies.results.length === 0 ? (
          <div className="rounded-lg border px-3 py-2.5 text-xs text-muted-foreground">No valid EU VAT number found on this invoice.</div>
        ) : (
          <ul className="space-y-2">
            {vies.results.map((r) => (
              <li key={r.vat} className={cn("rounded-lg border px-3 py-2.5", r.status === "invalid" && "border-destructive/30 bg-destructive/5")}>
                <div className="flex items-center gap-2">
                  {r.status === "valid" ? <BadgeCheck className="h-4 w-4 text-success" /> : r.status === "invalid" ? <CircleSlash className="h-4 w-4 text-destructive" /> : <Clock className="h-4 w-4 text-muted-foreground" />}
                  <span className="font-mono text-xs font-medium">{r.vat}</span>
                  <span className={cn("ml-auto text-xs font-medium", r.status === "valid" ? "text-success" : r.status === "invalid" ? "text-destructive" : "text-muted-foreground")}>
                    {r.status === "valid" ? "Registered" : r.status === "invalid" ? "Not registered" : "No answer"}
                  </span>
                </div>
                {r.status === "valid" && (r.name || r.address) && (
                  <div className="mt-1 pl-6 text-xs">
                    {r.name && <div className="font-medium">{r.name}</div>}
                    {r.address && <div className="text-muted-foreground">{r.address}</div>}
                  </div>
                )}
                {r.status !== "valid" && r.message && <div className="mt-1 pl-6 text-xs text-muted-foreground">{r.message}</div>}
              </li>
            ))}
            {issues.filter((i) => i.code === "vies_name_mismatch").map((i, idx) => <li key={`m${idx}`}><Notice>{i.message}</Notice></li>)}
          </ul>
        )}
      </div>
    </div>
  );
}

/**
 * What saving needs when financial edits require a second person: shown above the pages
 * while edits wait, after they were sent back, or as a note when nobody else can approve.
 */
export function ApprovalBanner({
  state,
  changes,
  busy,
  onApprove,
  onReturn,
  onWithdraw,
  calculation = [],
}: {
  state: ApprovalState | null;
  changes: Change[];
  calculation?: CalculationRow[];
  busy: boolean;
  onApprove: (note: string) => void;
  onReturn: (note: string) => void;
  onWithdraw: () => void;
}) {
  const [note, setNote] = useState("");
  const [returning, setReturning] = useState(false);
  if (!state?.approval) return null;
  const a = state.approval;
  const financial = changes.filter((c) => a.financial_ids.includes(c.id));
  const others = changes.filter((c) => c.status === "approved").length - financial.length;

  if (state.waiting && state.can_decide) {
    return (
      <div className="rounded-xl border border-primary/30 bg-primary/5 p-3 text-sm">
        <div className="flex items-start gap-3">
          <UserCheck className="mt-0.5 h-5 w-5 shrink-0 text-primary" />
          <div className="min-w-0 flex-1">
            <div className="font-semibold">{a.submitted_by_name ?? "Someone"} asks you to approve these edits</div>
            <div className="text-xs text-muted-foreground">
              Sent {timeAgo(a.submitted_at)}. {financial.length} financial change{financial.length === 1 ? "" : "s"}
              {others > 0 ? ` and ${others} other${others === 1 ? "" : "s"}` : ""}. Check them on the pages below; nothing is saved until you approve.
            </div>
            <ul className="mt-2 space-y-1">
              {financial.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-1 text-xs">
                  <span className="text-muted-foreground">{c.field_label ?? (c.field_type ? c.field_type.replace(/_/g, " ") : `Page ${c.page + 1}`)}:</span>
                  <span className="rounded bg-destructive/10 px-1 text-destructive line-through">{c.original_text || "(empty)"}</span>
                  <span className="text-muted-foreground">→</span>
                  <span className="rounded bg-success/12 px-1 font-medium text-success">{c.new_text || "(deleted)"}</span>
                </li>
              ))}
            </ul>
            {calculation.length > 0 && <CalculationTable className="mt-3" rows={calculation} layout="table" title="How the figures follow" />}
            {returning && (
              <Textarea className="mt-2 text-xs" rows={2} autoFocus placeholder="What should be changed? (shown to the sender)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
            )}
          </div>
        </div>
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          {returning ? (
            <>
              <Button size="sm" variant="ghost" onClick={() => setReturning(false)}>Cancel</Button>
              <Button size="sm" variant="outline" loading={busy} onClick={() => onReturn(note)}><Undo2 /> Send back</Button>
            </>
          ) : (
            <>
              <Button size="sm" variant="outline" onClick={() => setReturning(true)}><Undo2 /> Send back…</Button>
              <Button size="sm" loading={busy} onClick={() => onApprove(note)}><BadgeCheck /> Approve and save</Button>
            </>
          )}
        </div>
      </div>
    );
  }
  if (state.waiting) {
    return (
      <div className="flex flex-col gap-2 rounded-xl border border-primary/30 bg-primary/5 px-3 py-2.5 text-sm sm:flex-row sm:items-center">
        <Clock className="h-4 w-4 shrink-0 text-primary max-sm:hidden" />
        <div className="min-w-0 flex-1">
          <span className="font-medium">Waiting for a second approval. </span>
          <span className="text-muted-foreground">
            You sent {financial.length} financial change{financial.length === 1 ? "" : "s"} {timeAgo(a.submitted_at)}. Another editor has to approve before the PDF is saved.
          </span>
        </div>
        {state.can_withdraw && <Button size="sm" variant="outline" loading={busy} onClick={onWithdraw}><Undo2 /> Withdraw to edit</Button>}
      </div>
    );
  }
  if (a.status === "returned") {
    return (
      <Notice variant="warning">
        <span className="font-medium">{a.decided_by_name ?? "The reviewer"} sent these edits back{a.note ? ":" : "."}</span> {a.note && <q className="italic">{a.note}</q>}{" "}
        <span className="text-muted-foreground">Change what is needed, then send them again.</span>
      </Notice>
    );
  }
  return null;
}

export function SendForApprovalHint({ state }: { state: ApprovalState | null }) {
  if (!state || state.waiting) return null;
  if (state.required)
    return (
      <Notice>
        <span className="font-medium">{state.financial_ids.length} financial change{state.financial_ids.length === 1 ? " needs" : "s need"} a second approval.</span>{" "}
        Saving sends them to another editor; the PDF is saved once they approve.
      </Notice>
    );
  if (state.paused_reason && state.financial_ids.length) return <Notice variant="info">{state.paused_reason}</Notice>;
  return null;
}
