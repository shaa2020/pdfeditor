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
  { key: "iban", label: "IBAN", placeholder: "NL91ABNA0417164300" },
  { key: "bic", label: "BIC (optional)", placeholder: "ABNANL2A" },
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
        name: form.name,
        legal_form: form.legal_form || null,
        rsin: form.rsin?.trim() || null,
        kor_enabled: !!form.kor_enabled,
        payment_qr: form.payment_qr !== false,
        invoice_template: form.invoice_template ?? "classic",
        invoice_language: form.invoice_language ?? "nl",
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
            <label className="flex items-start gap-2.5 rounded-lg border p-3 text-sm sm:col-span-2">
              <input type="checkbox" className="mt-0.5 h-4 w-4" checked={form.payment_qr !== false} onChange={(e) => setForm({ ...form, payment_qr: e.target.checked })} />
              <span><span className="font-medium">Show a payment QR code on invoices</span>
                <span className="block text-xs text-muted-foreground">Customers scan it with their banking app to pay the amount due to your IBAN, with the invoice number as reference. Needs an IBAN; only for invoices in euros. Not every banking app reads these codes, so your IBAN is always printed as well.</span></span>
            </label>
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
