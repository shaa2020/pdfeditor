"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Check, Copy, FileMinus, Lock, ShieldCheck, ShieldX } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export type SealInfo = { sealed_at: string; sha256: string; certificate_sha256: string; sealed_by_id: string | null };

type SealCheck = {
  ok: boolean; file_found: boolean; hash_matches: boolean; sha256: string;
  signature: { ok: boolean; intact: boolean; whole_file: boolean; signer: string | null; problem: string | null } | null;
};

/** A small switch-like button: off while the invoice can still change, on (and stuck on) once it is sealed. */
export function SealSwitch({ sealed, disabled, onClick }: { sealed: boolean; disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={sealed}
      aria-label={sealed ? "Invoice sealed" : "Seal invoice"}
      title={sealed ? "Sealed for good. Corrections go on a credit note or a corrected copy." : "Finalise, sign and lock this invoice"}
      disabled={sealed || disabled}
      onClick={onClick}
      className={cn(
        "inline-flex h-10 items-center gap-2 rounded-xl border px-3 text-sm font-medium transition-colors",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-success focus-visible:ring-offset-2",
        sealed
          ? "cursor-default border-success bg-success text-white"
          : "border-success/50 text-success hover:bg-success/10 disabled:cursor-not-allowed disabled:opacity-50",
      )}
    >
      <ShieldCheck className="h-4 w-4" />
      {sealed ? "Sealed" : "Seal invoice"}
      <span aria-hidden className={cn("relative h-4 w-7 rounded-full transition-colors", sealed ? "bg-white/35" : "bg-success/20")}>
        <span className={cn("absolute top-0.5 h-3 w-3 rounded-full transition-all", sealed ? "left-3.5 bg-white" : "left-0.5 bg-success")} />
      </span>
    </button>
  );
}

const VISIBILITY_KEY = "docuflow.sealVisibility";
const DEFAULT_VISIBILITY = 60;

/** The stamp as it will be printed on the PDF, at the chosen visibility. */
export function StampPreview({ visibility }: { visibility: number }) {
  return (
    <div className="flex items-end justify-end rounded-lg border bg-white p-3 pt-8" aria-hidden>
      <div className="space-y-1 self-start">
        <div className="h-1.5 w-28 rounded bg-slate-200" /><div className="h-1.5 w-20 rounded bg-slate-200" /><div className="h-1.5 w-24 rounded bg-slate-200" />
      </div>
      <div className="ml-auto rounded-[5px] border-[1.5px] border-[#15803d] bg-[#f0fdf4] p-[3px]" style={{ opacity: visibility / 100 }}>
        <div className="rounded-[3px] border-[0.5px] border-[#15803d] px-2 pb-1 pt-1 text-[#15803d]">
          <p className="flex items-center gap-1 text-[15px] font-bold leading-none"><Check className="h-4 w-4" strokeWidth={3} />SEALED</p>
          <p className="mt-1 text-[8px] font-bold leading-none tracking-[0.35em]">VERIFIED</p>
          <p className="mt-0.5 text-[7px] leading-none">{new Date().toLocaleDateString("nl-NL")} UTC</p>
        </div>
      </div>
    </div>
  );
}

/** Asks before sealing: it is permanent. */
export function SealDialog({ invoiceId, open, onOpenChange, draft, title, onSealed }: {
  invoiceId: string; open: boolean; onOpenChange: (open: boolean) => void; draft: boolean; title: string; onSealed: () => void;
}) {
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [visibility, setVisibility] = useState(DEFAULT_VISIBILITY);

  // Remember the last visibility chosen on this device.
  useEffect(() => {
    const saved = Number(window.localStorage.getItem(VISIBILITY_KEY));
    if (saved >= 20 && saved <= 100) setVisibility(saved);
  }, []);

  async function seal() {
    setBusy(true); setError(null);
    try {
      window.localStorage.setItem(VISIBILITY_KEY, String(visibility));
      await api.post(`/invoices/${invoiceId}/seal`, { confirm: true, visibility });
      toast.success("Invoice sealed");
      onOpenChange(false);
      onSealed();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The invoice could not be sealed.");
    } finally { setBusy(false); }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!busy) { onOpenChange(o); setAgreed(false); setError(null); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><ShieldCheck className="h-5 w-5 text-success" /> Seal this {title.toLowerCase()}?</DialogTitle>
          <DialogDescription>Sealing makes this the final version, for good.</DialogDescription>
        </DialogHeader>
        <ul className="space-y-2 text-sm">
          {draft && <li className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-success" /> It is checked and issued first, and gets its invoice number.</li>}
          <li className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-success" /> The final PDF gets a green “Sealed” stamp and a digital signature, and is stored with its SHA-256 fingerprint.</li>
          <li className="flex gap-2"><Lock className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" /> It can never be edited, deleted, voided or unsealed. You can still record payments and send it.</li>
          <li className="flex gap-2"><FileMinus className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" /> To correct it later, make a credit note or a corrected copy. Both link back to this one.</li>
        </ul>
        <div className="space-y-2">
          <div className="flex items-center justify-between text-sm">
            <label htmlFor="seal-visibility" className="font-medium">Stamp visibility</label>
            <span className="tabular-nums text-muted-foreground">{visibility}%</span>
          </div>
          <input id="seal-visibility" type="range" min={20} max={100} step={5} value={visibility} onChange={(e) => setVisibility(Number(e.target.value))}
            className="w-full accent-[var(--success)]" aria-valuetext={`${visibility} percent`} />
          <div className="flex justify-between text-xs text-muted-foreground"><span>Faint</span><span>Solid</span></div>
          <StampPreview visibility={visibility} />
          <p className="text-xs text-muted-foreground">Bottom right of the last page. The stamp is fixed once sealed; how light it is doesn&apos;t affect the signature.</p>
        </div>
        <label className="flex items-start gap-2.5 rounded-lg border p-3 text-sm">
          <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[var(--success)]" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
          I understand that sealing can&apos;t be undone.
        </label>
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>Cancel</Button>
          <Button className="bg-success text-white hover:bg-success/90" onClick={seal} loading={busy} disabled={!agreed}><ShieldCheck /> Seal {title.toLowerCase()}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Shows that the invoice is sealed, its fingerprint, and checks the stored file on request. */
export function SealCard({ invoiceId, seal, canCorrect, canCredit, canCopy, busy, onCredit, onCopy }: {
  invoiceId: string; seal: SealInfo; canCorrect: boolean; canCredit: boolean; canCopy: boolean; busy: boolean; onCredit: () => void; onCopy: () => void;
}) {
  const [check, setCheck] = useState<SealCheck | null>(null);
  const [checking, setChecking] = useState(false);

  async function runCheck() {
    setChecking(true);
    try { setCheck(await api.get<SealCheck>(`/invoices/${invoiceId}/seal`)); }
    catch (e) { toast.error(e instanceof Error ? e.message : "Could not check the seal"); }
    finally { setChecking(false); }
  }

  const when = new Date(seal.sealed_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  return (
    <Card className="border-success/40">
      <CardHeader><CardTitle className="flex items-center gap-2 text-success"><ShieldCheck className="h-5 w-5" /> Sealed</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="text-muted-foreground">Sealed on {when}. This PDF is final and signed; it can&apos;t be changed.</p>
        <div>
          <p className="text-xs text-muted-foreground">SHA-256 fingerprint</p>
          <div className="mt-1 flex items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-2 py-1 text-xs" title={seal.sha256}>{seal.sha256}</code>
            <Button size="icon-sm" variant="ghost" aria-label="Copy fingerprint" onClick={() => { void navigator.clipboard.writeText(seal.sha256).then(() => toast.success("Fingerprint copied")); }}><Copy /></Button>
          </div>
        </div>
        <Button size="sm" variant="outline" className="w-full" onClick={runCheck} loading={checking}><ShieldCheck /> Check integrity</Button>
        {check && (check.ok
          ? <p className="flex gap-2 rounded-lg bg-success/10 p-2.5 text-success" role="status"><Check className="mt-0.5 h-4 w-4 shrink-0" /> The stored PDF is exactly as sealed and its signature is intact.</p>
          : <p className="flex gap-2 rounded-lg bg-destructive/10 p-2.5 text-destructive" role="alert"><ShieldX className="mt-0.5 h-4 w-4 shrink-0" />
            {!check.file_found ? "The sealed PDF can't be found in storage." : !check.hash_matches ? "The stored PDF no longer matches its fingerprint." : check.signature?.problem || "The signature doesn't check out."}</p>)}
        {canCorrect && (canCredit || canCopy) && <div className="space-y-2 border-t pt-3">
          <p className="text-xs text-muted-foreground">Need a correction? Make a new document linked to this one.</p>
          <div className="flex flex-wrap gap-2">
            {canCredit && <Button size="sm" variant="outline" onClick={onCredit} loading={busy}><FileMinus /> Credit note</Button>}
            {canCopy && <Button size="sm" variant="outline" onClick={onCopy} loading={busy}><Copy /> Corrected copy</Button>}
          </div>
        </div>}
        <p className="text-xs text-muted-foreground">Anyone with the PDF can check it at <Link className="text-primary hover:underline" href="/verify">/verify</Link>.</p>
      </CardContent>
    </Card>
  );
}
