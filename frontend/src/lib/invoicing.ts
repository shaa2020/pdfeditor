"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** One of the Dutch invoice types: a preset of document kind, VAT treatment and required fields. */
export interface InvoiceTypeDef {
  key: string;
  number: number;
  nl: string;
  en: string;
  group: string;
  kind: "invoice" | "credit_note" | "debit_note" | "proforma" | "quote";
  treatments: string[];
  default_treatment: string;
  requires: string[];
  paid_on_issue: string | null;
  simplified: boolean;
  full_only: boolean;
  deducts_advances: boolean;
  default_unit: string;
  columns: [string, string] | null;
  hint_nl: string;
  hint_en: string;
  available: boolean;
  planned_reason: string;
}

type Labelled = { key: string; nl: string; en: string };
export interface Catalog {
  groups: Labelled[];
  types: InvoiceTypeDef[];
  treatments: (Labelled & { charges_vat: boolean })[];
  vat_codes: Labelled[];
  exemption_bases: Labelled[];
  zero_rate_bases: Labelled[];
  payment_methods: string[];
  legal_forms: Labelled[];
}

export interface Finding { severity: "error" | "warning"; code: string; field: string; message: string }
export interface ComplianceResult { ok: boolean; errors: Finding[]; warnings: Finding[] }

let catalogPromise: Promise<Catalog> | null = null;

/** The invoice type catalog, fetched once per page load. */
export function useCatalog() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    catalogPromise ??= api.get<Catalog>("/invoice-types").catch((e) => { catalogPromise = null; throw e; });
    catalogPromise.then((c) => active && setCatalog(c)).catch((e) => active && setError(e instanceof Error ? e.message : "Could not load invoice types."));
    return () => { active = false; };
  }, []);
  return { catalog, error };
}

/** "Uren|Hours" → "Hours" (the interface is in English; the PDF uses the invoice's language). */
export const columnLabel = (pair: string | undefined, fallback: string) => pair?.split("|")[1] || fallback;

export const KIND_LABEL: Record<string, string> = {
  invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note", proforma: "Pro forma", quote: "Quote",
};

export const PAYMENT_LABEL: Record<string, string> = {
  bank_transfer: "Bank transfer", cash: "Cash", card: "Card / PIN", ideal: "iDEAL (online)", online: "Online payment", other: "Other",
};

export interface InvoiceDesign { key: string; name: string; description: string; accent: string }

let designsPromise: Promise<InvoiceDesign[]> | null = null;

/** The invoice designs a business can choose from, fetched once per page load. */
export function useInvoiceDesigns() {
  const [designs, setDesigns] = useState<InvoiceDesign[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    designsPromise ??= api.get<InvoiceDesign[]>("/invoice-designs").catch((e) => { designsPromise = null; throw e; });
    designsPromise.then((d) => active && setDesigns(d)).catch((e) => active && setError(e instanceof Error ? e.message : "Could not load invoice designs."));
    return () => { active = false; };
  }, []);
  return { designs, error };
}
