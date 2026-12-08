"use client";
import { NativeSelect } from "@/components/ui/input";
import { useFetch } from "@/hooks/use-fetch";
import type { Company } from "@/lib/types";

export function CompanySelect({
  value,
  onChange,
  allowNone = true,
  noneLabel = "No company (unassigned)",
  className,
  disabled,
  id,
}: {
  value: string | null;
  onChange: (id: string | null) => void;
  allowNone?: boolean;
  noneLabel?: string;
  className?: string;
  disabled?: boolean;
  id?: string;
}) {
  const { data } = useFetch<Company[]>("/companies");
  return (
    <NativeSelect id={id} className={className} value={value ?? ""} disabled={disabled} onChange={(e) => onChange(e.target.value || null)}>
      {allowNone && <option value="">{noneLabel}</option>}
      {!allowNone && !value && <option value="">Select a company…</option>}
      {(data ?? []).map((c) => (
        <option key={c.id} value={c.id}>{c.name}</option>
      ))}
    </NativeSelect>
  );
}
