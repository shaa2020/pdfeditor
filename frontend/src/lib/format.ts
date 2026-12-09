import type { Category, DocumentStatus, ItemStatus } from "./types";

export function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / 1024 ** i).toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function formatDate(value: string | null | undefined, withTime = false): string {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}

export function timeAgo(value: string): string {
  const diff = (Date.now() - new Date(value).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} d ago`;
  return formatDate(value);
}

export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export const CATEGORY_LABELS: Record<Category, string> = {
  sales_invoice: "Sales invoice",
  purchase_invoice: "Purchase invoice",
  quotation: "Quotation",
  receipt: "Receipt",
  contract: "Contract",
  other: "Other PDF",
};

type Variant = "default" | "secondary" | "success" | "warning" | "destructive" | "muted" | "outline";

export const STATUS_META: Record<DocumentStatus | ItemStatus, { label: string; variant: Variant }> = {
  uploaded: { label: "Uploaded", variant: "muted" },
  analysing: { label: "Analysing", variant: "default" },
  ready: { label: "Ready for editing", variant: "secondary" },
  pending_approval: { label: "Changes pending approval", variant: "warning" },
  processing: { label: "Processing", variant: "default" },
  queued: { label: "Queued", variant: "default" },
  completed: { label: "Completed", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  requires_review: { label: "Requires manual review", variant: "warning" },
  no_changes: { label: "No changes", variant: "muted" },
  awaiting_approval: { label: "Waiting for second approval", variant: "warning" },
};

export const JOB_STATUS: Record<string, { label: string; variant: Variant }> = {
  draft: { label: "Draft", variant: "muted" },
  awaiting_approval: { label: "Waiting for second approval", variant: "warning" },
  processing: { label: "Processing", variant: "default" },
  completed: { label: "Completed", variant: "success" },
  completed_with_errors: { label: "Completed with errors", variant: "warning" },
};

export function colorToHex(color: number): string {
  return `#${(color ?? 0).toString(16).padStart(6, "0")}`;
}

/** OCR runs that have been "analysing" this long were interrupted (the backend allows a retry). */
export function isStaleAnalysis(doc: { status: string; updated_at: string }): boolean {
  return doc.status === "analysing" && Date.now() - new Date(doc.updated_at).getTime() > 10 * 60 * 1000;
}
