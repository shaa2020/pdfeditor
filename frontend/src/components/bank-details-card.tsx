"use client";

import { useState } from "react";
import { Landmark } from "lucide-react";
import { toast } from "sonner";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";

export type BankState = {
  iban: string | null; bic: string | null; account_holder: string | null; payment_qr: boolean; payee: string;
  company_iban: string | null; company_account_holder: string | null; default_holder: string; outdated: boolean;
};

function groupIban(iban: string) {
  return iban.replace(/(.{4})/g, "$1 ").trim();
}

/** Shows which bank details the invoice PDF carries, and lets the user add or update them in place. */
export function BankDetailsCard({ invoiceId, bank, issued, canEdit, currency, onSaved }: {
  invoiceId: string; bank: BankState; issued: boolean; canEdit: boolean; currency: string; onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const initial = () => ({ iban: bank.company_iban ?? bank.iban ?? "", bic: bank.bic ?? "", account_holder: bank.company_account_holder ?? bank.account_holder ?? bank.default_holder ?? "", payment_qr: bank.payment_qr !== false });
  const [form, setForm] = useState(initial);

  async function save(body?: unknown) {
    setBusy(true); setError(null);
    try {
      await api.put(`/invoices/${invoiceId}/bank-details`, body);
      toast.success(issued ? "Bank details are on the invoice now" : "Bank details saved");
      setEditing(false); onSaved();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save"); }
    finally { setBusy(false); }
  }

  const missing = !bank.iban;
  return (
    <Card className={missing ? "border-warning/60" : undefined}>
      <CardHeader><CardTitle className="flex items-center gap-2"><Landmark className="h-4 w-4" /> Bank details</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        {missing && !editing && <Notice variant="warning">No bank account on this invoice, so the PDF has no payment box and no QR code. Add your IBAN and they appear straight away.</Notice>}
        {!missing && !editing && <div>
          <p className="font-medium tabular-nums">{groupIban(bank.iban!)}</p>
          <p className="text-sm">In the name of <span className="font-medium">{bank.payee}</span></p>
          <p className="text-xs text-muted-foreground">{bank.bic ? `BIC ${bank.bic} · ` : ""}{bank.payment_qr !== false ? (currency === "EUR" ? "Payment QR code on the invoice" : "QR code only on invoices in euros") : "QR code switched off"}</p>
        </div>}
        {bank.outdated && !editing && issued && <Notice variant="info">
          This invoice still has the bank details from when it was issued.{bank.company_iban && bank.company_iban !== bank.iban ? ` Your business now uses ${groupIban(bank.company_iban)}.` : ""}{bank.company_account_holder && bank.company_account_holder !== bank.account_holder ? ` Account holder now: ${bank.company_account_holder}.` : ""}
        </Notice>}
        {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
        {editing ? (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void save({ iban: form.iban, bic: form.bic || null, account_holder: form.account_holder, payment_qr: form.payment_qr }); }}>
            <label className="grid gap-1.5 font-medium">Account holder name
              <Input autoComplete="off" required minLength={2} maxLength={70} placeholder="Exactly as your bank shows it" value={form.account_holder} onChange={(e) => setForm({ ...form, account_holder: e.target.value })} />
              <span className="text-xs font-normal text-muted-foreground">Use the exact name on the account, as in your banking app. Banks check it against the IBAN when a customer pays, and warn them if it doesn&apos;t match.</span>
            </label>
            <label className="grid gap-1.5 font-medium">IBAN<Input autoComplete="off" required placeholder="NL91 ABNA 0417 1643 00" value={form.iban} onChange={(e) => setForm({ ...form, iban: e.target.value.toUpperCase() })} /></label>
            <label className="grid gap-1.5 font-medium"><span>BIC <span className="font-normal text-muted-foreground">(optional)</span></span><Input autoComplete="off" placeholder="ABNANL2A" value={form.bic} onChange={(e) => setForm({ ...form, bic: e.target.value.toUpperCase() })} /></label>
            <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5 h-4 w-4" checked={form.payment_qr} onChange={(e) => setForm({ ...form, payment_qr: e.target.checked })} />
              <span>Show a payment QR code<span className="block text-xs text-muted-foreground">Customers scan it in their banking app to pay the right amount with the invoice number filled in.</span></span></label>
            <p className="text-xs text-muted-foreground">Saved for the whole business, so new invoices get them too.{issued ? " This invoice is updated as well." : ""}</p>
            <div className="flex gap-2">
              <Button type="submit" size="sm" loading={busy}>Save bank details</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
            </div>
          </form>
        ) : canEdit && <div className="flex flex-wrap gap-2">
          {bank.outdated && issued && bank.company_iban && <Button size="sm" loading={busy} onClick={() => save()}>Use current bank details</Button>}
          <Button size="sm" variant={missing ? "default" : "outline"} onClick={() => { setForm(initial()); setEditing(true); }}>
            {missing ? "Add bank details" : "Change"}
          </Button>
        </div>}
      </CardContent>
    </Card>
  );
}
