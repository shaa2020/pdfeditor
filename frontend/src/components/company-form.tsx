"use client";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type { Company, CompanyInput } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";
import { useCatalog } from "@/lib/invoicing";
import { InvoiceDesignPicker } from "@/components/invoice-design-picker";

// Legal entities have an RSIN (the backend warns when it is missing for these).
const LEGAL_ENTITIES = new Set(["bv", "nv", "stichting", "vereniging", "cooperatie"]);

const FIELDS: { key: keyof CompanyInput; label: string; placeholder?: string; span?: boolean; type?: string }[] = [
  { key: "name", label: "Company name *", placeholder: "ABC Company B.V.", span: true },
  { key: "legal_name", label: "Legal name", placeholder: "ABC Company Besloten Vennootschap", span: true },
  { key: "kvk_number", label: "Chamber of Commerce (KVK)", placeholder: "12345678" },
  { key: "vat_number", label: "VAT number", placeholder: "NL123456789B01" },
  { key: "address", label: "Address", placeholder: "Keizersgracht 100", span: true },
  { key: "postal_code", label: "Postal code", placeholder: "1015 AA" },
  { key: "city", label: "City", placeholder: "Amsterdam" },
  { key: "country", label: "Country", placeholder: "Netherlands" },
  { key: "email", label: "Email", placeholder: "info@company.nl", type: "email" },
  { key: "phone", label: "Phone", placeholder: "+31 20 123 4567" },
  { key: "website", label: "Website", placeholder: "www.company.nl", span: true },
];

export function CompanyFormDialog({
  open,
  onOpenChange,
  company,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  company?: Company | null;
  onSaved: (c: Company) => void;
}) {
  const [form, setForm] = useState<CompanyInput>({ name: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [logo, setLogo] = useState<File | null>(null);
  const { catalog } = useCatalog();

  useEffect(() => {
    if (open) {
      setForm(company ? { ...company } : { name: "", country: "Netherlands" });
      setError(null);
      setLogo(null);
    }
  }, [open, company]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const payload = {
        ...Object.fromEntries(FIELDS.map((f) => [f.key, (form[f.key] as string | null | undefined) || null])),
        iban: form.iban?.replace(/\s/g, "") || null,
        bic: form.bic?.replace(/\s/g, "") || null,
        account_holder: form.account_holder?.trim() || null,
        name: form.name,
        legal_form: form.legal_form || null,
        rsin: form.rsin?.trim() || null,
        kor_enabled: !!form.kor_enabled,
        payment_qr: form.payment_qr !== false,
        payment_qr_kind: form.payment_qr_kind === "bank" ? "bank" : "link",
        invoice_template: form.invoice_template ?? "classic",
        invoice_language: form.invoice_language ?? "nl",
        reminders_enabled: !!form.reminders_enabled,
        reminder_days: (form.reminder_days ?? "7,14,30").trim() || "7,14,30",
      };
      let saved = company
        ? await api.put<Company>(`/companies/${company.id}`, payload)
        : await api.post<Company>("/companies", payload);
      if (logo) {
        const fd = new FormData();
        fd.append("file", logo);
        const res = await fetch(`/api/companies/${saved.id}/logo`, { method: "POST", body: fd, credentials: "same-origin" });
        if (!res.ok) toast.error((await res.json()).detail ?? "Logo upload failed");
        else saved = await res.json();
      }
      toast.success(company ? "Company updated" : "Company created");
      onSaved(saved);
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Saving failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{company ? "Edit company" : "Add company"}</DialogTitle>
          <DialogDescription>Company details are used to organise documents and to recognise them on invoices.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          {error && <ErrorBox message={error} />}
          <div className="grid gap-3 sm:grid-cols-2">
            {FIELDS.map((f) => (
              <div key={f.key} className={f.span ? "space-y-1.5 sm:col-span-2" : "space-y-1.5"}>
                <Label htmlFor={`c-${f.key}`}>{f.label}</Label>
                <Input
                  id={`c-${f.key}`}
                  type={f.type ?? "text"}
                  placeholder={f.placeholder}
                  required={f.key === "name"}
                  value={(form[f.key] as string | null | undefined) ?? ""}
                  onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                />
              </div>
            ))}
            <div className="space-y-1.5">
              <Label htmlFor="c-legal_form">Legal form</Label>
              <NativeSelect id="c-legal_form" value={form.legal_form ?? ""} onChange={(e) => setForm({ ...form, legal_form: e.target.value || null })}>
                <option value="">Not set</option>
                {catalog?.legal_forms.map((f) => <option key={f.key} value={f.key}>{f.en}</option>)}
              </NativeSelect>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="c-rsin">RSIN{LEGAL_ENTITIES.has(form.legal_form ?? "") ? "" : " (legal entities only)"}</Label>
              <Input id="c-rsin" inputMode="numeric" placeholder="123456789" maxLength={9} value={form.rsin ?? ""}
                onChange={(e) => setForm({ ...form, rsin: e.target.value.replace(/\D/g, "") })} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="c-lang">Invoice language</Label>
              <NativeSelect id="c-lang" value={form.invoice_language ?? "nl"} onChange={(e) => setForm({ ...form, invoice_language: e.target.value as "nl" | "en" })}>
                <option value="nl">Dutch</option>
                <option value="en">English</option>
              </NativeSelect>
            </div>
            <label className="flex items-start gap-2.5 rounded-lg border p-3 text-sm sm:col-span-2">
              <input type="checkbox" className="mt-0.5 h-4 w-4" checked={!!form.kor_enabled} onChange={(e) => setForm({ ...form, kor_enabled: e.target.checked })} />
              <span><span className="font-medium">Registered for the small business scheme (KOR)</span>
                <span className="block text-xs text-muted-foreground">Invoices then charge no VAT and carry the KOR exemption wording. Only tick this if the Belastingdienst has confirmed your KOR registration.</span></span>
            </label>
            <fieldset className="space-y-3 rounded-lg border p-3 sm:col-span-2">
              <legend className="px-1 text-sm font-medium">Bank details</legend>
              <p className="text-xs text-muted-foreground">Printed in the payment box of every invoice, with a QR code customers can scan to pay. Without an IBAN, invoices have no payment details.</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="c-holder">Account holder name</Label>
                  <Input id="c-holder" autoComplete="off" maxLength={70} placeholder={form.legal_name || form.name || "Exactly as your bank shows it"} value={form.account_holder ?? ""} onChange={(e) => setForm({ ...form, account_holder: e.target.value })} />
                  <p className="text-xs text-muted-foreground">The exact name on the bank account, as in your banking app. Printed as &quot;in the name of&quot; on invoices and in the QR code. Left empty, the legal name is used.</p>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="c-iban">IBAN</Label>
                  <Input id="c-iban" autoComplete="off" placeholder="NL91 ABNA 0417 1643 00" value={form.iban ?? ""} onChange={(e) => setForm({ ...form, iban: e.target.value.toUpperCase() })} />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="c-bic">BIC (optional)</Label>
                  <Input id="c-bic" autoComplete="off" placeholder="ABNANL2A" value={form.bic ?? ""} onChange={(e) => setForm({ ...form, bic: e.target.value.toUpperCase() })} />
                </div>
              </div>
            <label className="flex items-start gap-2.5 text-sm">
              <input type="checkbox" className="mt-0.5 h-4 w-4" checked={form.payment_qr !== false} onChange={(e) => setForm({ ...form, payment_qr: e.target.checked })} />
              <span><span className="font-medium">Show a payment QR code on invoices</span>
                <span className="block text-xs text-muted-foreground">Customers scan it with their banking app to pay the amount due to your IBAN, with the invoice number as reference. Needs an IBAN; only for invoices in euros. Your IBAN is always printed as well.</span></span>
            </label>
            {form.payment_qr !== false && (
              <div className="ml-6 space-y-2 text-sm" role="radiogroup" aria-label="Kind of QR code">
                <label className="flex items-start gap-2.5">
                  <input type="radio" name="qr-kind" className="mt-0.5 h-4 w-4" checked={form.payment_qr_kind !== "bank"} onChange={() => setForm({ ...form, payment_qr_kind: "link" })} />
                  <span><span className="font-medium">Pay link (recommended)</span>
                    <span className="block text-xs text-muted-foreground">Works with any phone camera. Opens a payment page with your bank details to copy, and iDEAL when online payments are connected.</span></span>
                </label>
                <label className="flex items-start gap-2.5">
                  <input type="radio" name="qr-kind" className="mt-0.5 h-4 w-4" checked={form.payment_qr_kind === "bank"} onChange={() => setForm({ ...form, payment_qr_kind: "bank" })} />
                  <span><span className="font-medium">Banking app code (EPC / GiroCode)</span>
                    <span className="block text-xs text-muted-foreground">Fills in a bank transfer directly, but many Dutch banking apps can&apos;t read it.</span></span>
                </label>
              </div>
            )}
            </fieldset>
            <div className="rounded-lg border p-3 text-sm sm:col-span-2">
              <label className="flex items-start gap-2.5">
                <input type="checkbox" className="mt-0.5 h-4 w-4" checked={!!form.reminders_enabled} onChange={(e) => setForm({ ...form, reminders_enabled: e.target.checked })} />
                <span><span className="font-medium">Send payment reminders automatically</span>
                  <span className="block text-xs text-muted-foreground">When an invoice is still unpaid after its due date, the customer gets a friendly reminder email with the invoice attached, once a day at most.</span></span>
              </label>
              {form.reminders_enabled && (
                <div className="mt-3 space-y-1.5 pl-6">
                  <Label htmlFor="c-rdays">Days after the due date</Label>
                  <Input id="c-rdays" inputMode="numeric" placeholder="7,14,30" value={form.reminder_days ?? "7,14,30"}
                    onChange={(e) => setForm({ ...form, reminder_days: e.target.value.replace(/[^\d,\s]/g, "") })} />
                  <p className="text-xs text-muted-foreground">Up to 5 days, separated by commas. 7,14,30 sends a reminder a week, two weeks and a month after the due date.</p>
                </div>
              )}
            </div>
            {company && <OnlinePayments company={company} onChange={onSaved} />}
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="c-logo">Company logo</Label>
              <Input id="c-logo" type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={(e) => setLogo(e.target.files?.[0] ?? null)} />
              <p className="text-xs text-muted-foreground">PNG, JPEG, GIF or WebP, max 2 MB.</p>
            </div>
            <fieldset className="space-y-2 sm:col-span-2">
              <legend className="text-sm font-medium">Invoice design</legend>
              <p className="text-xs text-muted-foreground">How this business&apos;s invoice PDFs look. Only the look changes: every design carries the same details, VAT breakdown and payment QR code. Your logo replaces the sample name.</p>
              <InvoiceDesignPicker value={form.invoice_template ?? "classic"} onChange={(key) => setForm({ ...form, invoice_template: key })} />
            </fieldset>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" loading={busy}>{company ? "Save changes" : "Create company"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function OnlinePayments({ company, onChange }: { company: Company; onChange: (c: Company) => void }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [state, setState] = useState({ on: !!company.online_payments, mode: company.online_payments_mode ?? null });
  useEffect(() => { setState({ on: !!company.online_payments, mode: company.online_payments_mode ?? null }); }, [company]);

  const update = (on: boolean, mode: "test" | "live" | null) => {
    setState({ on, mode });
    onChange({ ...company, online_payments: on, online_payments_mode: mode });
  };
  const connect = async () => {
    setBusy(true);
    try {
      const res = await api.put<{ online_payments: boolean; mode: "test" | "live" }>(`/companies/${company.id}/online-payments`, { api_key: key.trim() });
      update(true, res.mode);
      setKey("");
      toast.success(res.mode === "test" ? "Mollie connected in test mode" : "Mollie connected");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not connect Mollie");
    } finally { setBusy(false); }
  };
  const disconnect = async () => {
    setBusy(true);
    try {
      await api.delete(`/companies/${company.id}/online-payments`);
      update(false, null);
      toast.success("Online payments turned off");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not disconnect");
    } finally { setBusy(false); }
  };

  return (
    <div className="space-y-2 rounded-lg border p-3 text-sm sm:col-span-2">
      <p className="font-medium">Online payments with iDEAL</p>
      {state.on ? (
        <>
          <p className="text-xs text-muted-foreground">
            Mollie is connected{state.mode === "test" ? " in test mode: payments are not real" : ""}. Every invoice in euros gets a pay button in the PDF and the email, and paid invoices are marked paid automatically.
          </p>
          <Button type="button" size="sm" variant="outline" onClick={disconnect} loading={busy}>Turn off online payments</Button>
        </>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">
            Customers pay with one tap and the invoice is marked paid by itself. You need a Mollie account: copy the API key from Mollie (Developers, API keys) and paste it here. A key starting with test_ lets you try it without real money.
          </p>
          <div className="flex gap-2 max-sm:flex-col">
            <Input type="password" autoComplete="off" placeholder="live_… or test_…" value={key} onChange={(e) => setKey(e.target.value)} aria-label="Mollie API key" />
            <Button type="button" size="sm" className="shrink-0" onClick={connect} loading={busy} disabled={!key.trim()}>Connect Mollie</Button>
          </div>
        </>
      )}
    </div>
  );
}

export function CompanyLogo({ company, size = 40 }: { company: Pick<Company, "id" | "name" | "has_logo" | "updated_at">; size?: number }) {
  if (company.has_logo)
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={`/api/companies/${company.id}/logo?v=${encodeURIComponent(company.updated_at)}`}
        alt=""
        className="shrink-0 rounded-lg border bg-white object-contain p-0.5"
        style={{ width: size, height: size }}
      />
    );
  const initials = company.name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  return (
    <div className="flex shrink-0 items-center justify-center rounded-lg bg-primary/10 text-sm font-semibold text-primary" style={{ width: size, height: size }}>
      {initials}
    </div>
  );
}
