"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ErrorBox } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, NativeSelect } from "@/components/ui/input";
import { api } from "@/lib/api";

export type CustomerRecord = {
  id: string; company_id: string; name: string; legal_name: string | null; email: string | null; phone: string | null;
  tax_number: string | null; address: string | null; postal_code: string | null; city: string | null; country: string | null;
  notes: string | null; is_business: boolean; is_archived: boolean;
};

const EMPTY = { name: "", legal_name: "", email: "", phone: "", tax_number: "", address: "", postal_code: "", city: "", country: "", notes: "", is_business: true };

/** Edit a saved customer. Draft invoices use the new details at once; issued ones keep what they were issued with. */
export function CustomerEditDialog({ customerId, open, onOpenChange, onSaved }: {
  customerId: string | null; open: boolean; onOpenChange: (o: boolean) => void; onSaved?: (c: CustomerRecord) => void;
}) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    if (!open || !customerId) return;
    setLoaded(false); setError(null);
    api.get<CustomerRecord>(`/invoice-customers/${customerId}`).then((c) => {
      setForm({ name: c.name, legal_name: c.legal_name ?? "", email: c.email ?? "", phone: c.phone ?? "", tax_number: c.tax_number ?? "",
        address: c.address ?? "", postal_code: c.postal_code ?? "", city: c.city ?? "", country: c.country ?? "", notes: c.notes ?? "", is_business: c.is_business });
      setLoaded(true);
    }).catch((e) => setError(e instanceof Error ? e.message : "Could not load the customer."));
  }, [open, customerId]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!customerId) return;
    setBusy(true); setError(null);
    try {
      const blank = (v: string) => v.trim() || null;
      const saved = await api.patch<CustomerRecord>(`/invoice-customers/${customerId}`, {
        name: form.name.trim(), legal_name: blank(form.legal_name), email: blank(form.email), phone: blank(form.phone),
        tax_number: blank(form.tax_number), address: blank(form.address), postal_code: blank(form.postal_code),
        city: blank(form.city), country: blank(form.country), notes: blank(form.notes), is_business: form.is_business,
      });
      toast.success("Customer saved");
      onSaved?.(saved);
      onOpenChange(false);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save the customer."); }
    finally { setBusy(false); }
  }

  const field = (key: keyof typeof EMPTY, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="grid gap-1 text-sm font-medium">{label}
      <Input value={form[key] as string} onChange={(e) => setForm({ ...form, [key]: e.target.value })} {...props} />
    </label>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Edit customer</DialogTitle>
          <DialogDescription>Draft invoices use these details straight away. Invoices already issued keep the details they were issued with.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          {error && <ErrorBox message={error} />}
          {!loaded && !error ? <p className="text-sm text-muted-foreground">Loading…</p> : (
            <div className="grid gap-3 sm:grid-cols-2">
              {field("name", "Display name *", { required: true, maxLength: 255 })}
              {field("legal_name", "Legal name", { maxLength: 255 })}
              <label className="grid gap-1 text-sm font-medium">Customer is
                <NativeSelect value={form.is_business ? "business" : "consumer"} onChange={(e) => setForm({ ...form, is_business: e.target.value === "business" })}>
                  <option value="business">A business</option><option value="consumer">A consumer (private person)</option>
                </NativeSelect>
              </label>
              {field("tax_number", "VAT number", { maxLength: 50, placeholder: form.is_business ? "For example NL123456789B01" : "Not needed for consumers" })}
              <div className="sm:col-span-2">{field("address", "Street and number", { maxLength: 255 })}</div>
              {field("postal_code", "Postal code", { maxLength: 30 })}
              {field("city", "City", { maxLength: 120 })}
              {field("country", "Country", { maxLength: 80, placeholder: "Netherlands" })}
              {field("email", "Email", { type: "email" })}
              {field("phone", "Phone", { maxLength: 50 })}
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" loading={busy} disabled={!loaded}>Save customer</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
