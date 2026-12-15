"use client";

import { useRef, useState } from "react";
import { CheckCircle2, FileQuestion, FileUp, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/misc";

type Result = {
  result: "authentic" | "modified" | "unrecognised" | "not_sealed" | "not_pdf";
  message: string; sha256?: string;
  invoice?: { number: string; kind: string; seller: string | null; invoice_date: string; total: string; currency: string; sealed_at: string };
};

const KIND: Record<string, string> = { invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note" };

function money(value: string, currency: string) {
  try { return new Intl.NumberFormat("nl-NL", { style: "currency", currency }).format(Number(value)); }
  catch { return `${currency} ${value}`; }
}

export default function VerifyPage() {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [over, setOver] = useState(false);

  async function check(file: File) {
    setName(file.name); setResult(null); setError(null);
    if (file.size > 4 * 1024 * 1024) { setError("That file is too large to be an invoice from this app."); return; }
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/seal/verify", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The file could not be checked. Try again.");
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The file could not be checked. Try again.");
    } finally { setBusy(false); }
  }

  const good = result?.result === "authentic";
  const bad = result?.result === "modified";

  return (
    <main className="safe-top flex min-h-dvh items-start justify-center bg-background px-4 py-10 sm:items-center">
      <div className="w-full max-w-md space-y-4">
        <div>
          <h1 className="text-xl font-semibold">Check a sealed invoice</h1>
          <p className="mt-1 text-sm text-muted-foreground">Choose the PDF you received. You&apos;ll see whether it is the sealed original, unchanged. The file is only checked, not kept.</p>
        </div>
        <button
          type="button"
          onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files[0]; if (f) void check(f); }}
          className={`flex w-full flex-col items-center gap-2 rounded-2xl border-2 border-dashed p-8 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${over ? "border-primary bg-primary/5" : "hover:bg-muted/50"}`}
        >
          {busy ? <Spinner /> : <FileUp className="h-8 w-8 text-muted-foreground" />}
          <span className="font-medium">{busy ? "Checking…" : name ?? "Choose or drop a PDF"}</span>
          {!busy && name && <span className="text-xs text-muted-foreground">Choose another file</span>}
        </button>
        <input ref={input} type="file" accept="application/pdf,.pdf" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) void check(f); e.target.value = ""; }} />
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        {result && (
          <div role="status" className={`rounded-2xl border p-5 ${good ? "border-success/40 bg-success/5" : bad ? "border-destructive/40 bg-destructive/5" : "bg-card"}`}>
            <div className="flex items-start gap-3">
              {good ? <CheckCircle2 className="h-6 w-6 shrink-0 text-success" /> : bad ? <ShieldAlert className="h-6 w-6 shrink-0 text-destructive" /> : <FileQuestion className="h-6 w-6 shrink-0 text-muted-foreground" />}
              <div className="min-w-0">
                <p className={`font-semibold ${good ? "text-success" : bad ? "text-destructive" : ""}`}>
                  {good ? "Authentic and unchanged" : bad ? "Changed after sealing" : result.result === "not_pdf" ? "Not a PDF" : "Not a sealed invoice"}
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{result.message}</p>
              </div>
            </div>
            {result.invoice && <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 border-t pt-4 text-sm">
              <dt className="text-muted-foreground">{KIND[result.invoice.kind] ?? "Document"}</dt><dd className="font-medium">{result.invoice.number}</dd>
              <dt className="text-muted-foreground">From</dt><dd>{result.invoice.seller}</dd>
              <dt className="text-muted-foreground">Date</dt><dd>{new Date(`${result.invoice.invoice_date}T12:00:00`).toLocaleDateString("nl-NL")}</dd>
              <dt className="text-muted-foreground">Total</dt><dd className="tabular-nums">{money(result.invoice.total, result.invoice.currency)}</dd>
              <dt className="text-muted-foreground">Sealed</dt><dd>{new Date(result.invoice.sealed_at).toLocaleString("nl-NL")}</dd>
            </dl>}
            {result.sha256 && <p className="mt-3 break-all text-[11px] text-muted-foreground">SHA-256: {result.sha256}</p>}
          </div>
        )}
        {result && <Button variant="outline" className="w-full" onClick={() => input.current?.click()}>Check another file</Button>}
      </div>
    </main>
  );
}
