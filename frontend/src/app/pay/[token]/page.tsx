"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { Check, CheckCircle2, Clock, Copy, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/misc";

type PayInfo = {
  seller: string; invoice_number: string | null; currency: string; amount: string; total: string;
  due_date: string; language: string; state: "open" | "paid" | "unavailable";
  online?: boolean;
  bank?: { name: string; iban: string; bic: string | null; reference: string | null } | null;
};

const WORDS = {
  nl: {
    invoice: "Factuur", from: "van", due: "Te betalen", payBy: "Uiterlijk", pay: "Betaal met iDEAL",
    secure: "Je betaalt veilig via Mollie, rechtstreeks aan", paid: "Betaald, bedankt!",
    paidText: "We hebben je betaling ontvangen. Je hoeft niets meer te doen.",
    checking: "We controleren je betaling…", checkingText: "Dit duurt meestal een paar seconden.",
    unavailable: "Deze factuur kan niet online worden betaald.", unavailableText: "Neem contact op met",
    missing: "Deze betaallink bestaat niet.", error: "Er ging iets mis. Probeer het opnieuw.",
    transfer: "Of maak het bedrag over", transferOnly: "Maak het bedrag over naar",
    name: "Naam", amount: "Bedrag", reference: "Omschrijving", copy: "Kopieer", copied: "Gekopieerd",
    transferNote: "Vermeld de omschrijving, zodat je betaling herkend wordt.",
  },
  en: {
    invoice: "Invoice", from: "from", due: "Amount due", payBy: "Pay by", pay: "Pay with iDEAL",
    secure: "You pay securely through Mollie, directly to", paid: "Paid, thank you!",
    paidText: "We've received your payment. There's nothing else you need to do.",
    checking: "Checking your payment…", checkingText: "This usually takes a few seconds.",
    unavailable: "This invoice can't be paid online.", unavailableText: "Please contact",
    missing: "This payment link doesn't exist.", error: "Something went wrong. Please try again.",
    transfer: "Or transfer the amount", transferOnly: "Transfer the amount to",
    name: "Name", amount: "Amount", reference: "Reference", copy: "Copy", copied: "Copied",
    transferNote: "Include the reference so your payment can be matched.",
  },
};

function money(value: string, currency: string, lang: string) {
  try { return new Intl.NumberFormat(lang === "nl" ? "nl-NL" : "en-GB", { style: "currency", currency }).format(Number(value)); }
  catch { return `${currency} ${value}`; }
}

function CopyRow({ label, value, copyValue, w }: { label: string; value: string; copyValue?: string; w: (typeof WORDS)["nl"] }) {
  const [done, setDone] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(copyValue ?? value); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked */ }
  }
  return (
    <div className="flex items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <dt className="text-xs text-muted-foreground">{label}</dt>
        <dd className="break-all font-medium tabular-nums">{value}</dd>
      </div>
      <button type="button" onClick={copy} className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={`${w.copy} ${label}`}>
        {done ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}{done ? w.copied : w.copy}
      </button>
    </div>
  );
}

function PayContent() {
  const { token } = useParams<{ token: string }>();
  const returned = useSearchParams().get("returned") === "1";
  const [info, setInfo] = useState<PayInfo | null>(null);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checks, setChecks] = useState(0);

  const load = useCallback(async (check: boolean) => {
    const res = await fetch(`/api/pay/${encodeURIComponent(token)}${check ? "?check=1" : ""}`);
    if (res.status === 404) { setMissing(true); return; }
    if (res.ok) setInfo(await res.json());
  }, [token]);

  useEffect(() => { load(returned); }, [load, returned]);

  // Back from the bank: ask a few times until the payment shows up.
  useEffect(() => {
    if (!returned || !info || info.state !== "open" || checks >= 6) return;
    const t = setTimeout(() => { setChecks((n) => n + 1); load(true); }, 2500);
    return () => clearTimeout(t);
  }, [returned, info, checks, load]);

  const lang = info?.language === "en" ? "en" : "nl";
  const w = WORDS[lang];

  async function pay() {
    setBusy(true); setError(null);
    try {
      const res = await fetch(`/api/pay/${encodeURIComponent(token)}/checkout`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.checkout_url) throw new Error(typeof data.detail === "string" ? data.detail : w.error);
      window.location.href = data.checkout_url;
    } catch (e) {
      setError(e instanceof Error ? e.message : w.error);
      setBusy(false);
    }
  }

  return (
    <main className="safe-top flex min-h-dvh items-start justify-center bg-background px-4 py-10 sm:items-center">
      <div className="w-full max-w-sm">
        {missing ? (
          <p className="rounded-2xl border bg-card p-6 text-center text-[15px]">{WORDS.nl.missing}<br /><span className="text-muted-foreground">{WORDS.en.missing}</span></p>
        ) : !info ? (
          <div className="flex justify-center py-20"><Spinner /></div>
        ) : (
          <div className="overflow-hidden rounded-3xl border bg-card shadow-sm">
            <div className="border-b px-6 pb-5 pt-6">
              <p className="text-[13px] text-muted-foreground">{w.invoice} {info.invoice_number} {w.from}</p>
              <h1 className="mt-0.5 text-lg font-semibold">{info.seller}</h1>
            </div>
            <div className="px-6 py-6">
              {info.state === "paid" ? (
                <div className="py-4 text-center">
                  <CheckCircle2 className="mx-auto h-12 w-12 text-success" />
                  <p className="mt-3 text-lg font-semibold">{w.paid}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{w.paidText}</p>
                </div>
              ) : info.state === "unavailable" ? (
                <div className="py-4 text-center">
                  <p className="font-medium">{w.unavailable}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{w.unavailableText} {info.seller}.</p>
                </div>
              ) : returned && checks < 6 ? (
                <div className="py-4 text-center">
                  <Clock className="mx-auto h-10 w-10 text-muted-foreground" />
                  <p className="mt-3 font-semibold">{w.checking}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{w.checkingText}</p>
                </div>
              ) : (
                <>
                  <p className="text-sm text-muted-foreground">{w.due}</p>
                  <p className="mt-1 text-4xl font-bold tracking-tight tabular-nums">{money(info.amount, info.currency, lang)}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{w.payBy} {new Date(`${info.due_date}T12:00:00`).toLocaleDateString(lang === "nl" ? "nl-NL" : "en-GB", { day: "numeric", month: "long", year: "numeric" })}</p>
                  {info.online !== false && (
                    <>
                      <Button size="lg" className="mt-6 w-full" onClick={pay} loading={busy}>{w.pay}</Button>
                      {error && <p className="mt-3 text-sm text-destructive" role="alert">{error}</p>}
                      <p className="mt-4 flex items-start gap-1.5 text-xs text-muted-foreground"><Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {w.secure} {info.seller}.</p>
                    </>
                  )}
                  {info.bank && (
                    <div className={info.online !== false ? "mt-6 border-t pt-5" : "mt-6"}>
                      <p className="text-sm font-medium">{info.online !== false ? w.transfer : w.transferOnly}</p>
                      <dl className="mt-1 divide-y">
                        <CopyRow w={w} label={w.name} value={info.bank.name} />
                        <CopyRow w={w} label="IBAN" value={info.bank.iban} copyValue={info.bank.iban.replace(/\s/g, "")} />
                        {info.bank.bic && <CopyRow w={w} label="BIC" value={info.bank.bic} />}
                        <CopyRow w={w} label={w.amount} value={money(info.amount, info.currency, lang)} copyValue={Number(info.amount).toFixed(2).replace(".", lang === "nl" ? "," : ".")} />
                        {info.bank.reference && <CopyRow w={w} label={w.reference} value={info.bank.reference} />}
                      </dl>
                      {info.bank.reference && <p className="mt-2 text-xs text-muted-foreground">{w.transferNote}</p>}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}

export default function PayPage() {
  return <Suspense><PayContent /></Suspense>;
}
