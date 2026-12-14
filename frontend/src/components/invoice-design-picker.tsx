"use client";
import { Check } from "lucide-react";
import { useInvoiceDesigns } from "@/lib/invoicing";
import { cn } from "@/lib/utils";

/** A grid of invoice designs to choose from, each shown as a preview of a sample invoice. */
export function InvoiceDesignPicker({ value, onChange, name = "invoice-design" }: {
  value: string;
  onChange: (key: string) => void;
  name?: string;
}) {
  const { designs, error } = useInvoiceDesigns();
  if (error) return <p className="text-sm text-destructive">{error}</p>;
  if (!designs) return <p className="text-sm text-muted-foreground">Loading designs…</p>;
  return (
    <div role="radiogroup" aria-label="Invoice design" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {designs.map((d) => {
        const selected = d.key === value;
        return (
          <label key={d.key}
            className={cn("group relative cursor-pointer overflow-hidden rounded-lg border bg-card text-left transition-colors",
              "focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2",
              selected ? "border-primary ring-1 ring-primary" : "hover:border-foreground/30")}>
            <input type="radio" name={name} value={d.key} checked={selected} onChange={() => onChange(d.key)} className="sr-only" />
            {/* eslint-disable-next-line @next/next/no-img-element -- small static previews, no optimisation needed */}
            <img src={`/invoice-designs/${d.key}.webp`} alt="" width={480} height={679} loading="lazy"
              className="aspect-[595/842] w-full border-b bg-white object-cover object-top" />
            <span className="block p-2.5">
              <span className="flex items-center gap-1.5 text-sm font-medium">
                <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: d.accent }} />
                {d.name}
              </span>
              <span className="mt-0.5 block text-xs leading-snug text-muted-foreground">{d.description}</span>
            </span>
            {selected && (
              <span className="absolute right-2 top-2 flex h-6 w-6 items-center justify-center rounded-full bg-primary text-primary-foreground shadow">
                <Check className="h-3.5 w-3.5" aria-hidden />
                <span className="sr-only">Selected</span>
              </span>
            )}
          </label>
        );
      })}
    </div>
  );
}
