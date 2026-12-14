"use client";
import { useState } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, Info, X, type LucideIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { STATUS_META, JOB_STATUS } from "@/lib/format";
import type { ValidationIssue } from "@/lib/types";
import { cn } from "@/lib/utils";

export function PageHeader({ title, description, actions, children }: { title: string; description?: React.ReactNode; actions?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-col gap-4 sm:mb-7 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {children}
        <h1 className="text-[26px] font-bold leading-tight tracking-[-0.025em] break-words sm:text-[32px]">{title}</h1>
        {description && <p className="mt-1.5 max-w-[62ch] text-[15px] leading-relaxed text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 [&>*]:flex-1 sm:[&>*]:flex-none">{actions}</div>}
    </div>
  );
}

export function EmptyState({ icon: Icon, title, description, action, className }: { icon: LucideIcon; title: string; description?: string; action?: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center justify-center rounded-2xl border border-dashed bg-card/50 px-6 py-12 text-center sm:py-14", className)}>
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-accent text-primary">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="text-[15px] font-semibold">{title}</h3>
      {description && <p className="mt-1 max-w-sm text-sm text-muted-foreground">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const meta = (STATUS_META as Record<string, { label: string; variant: "default" }>)[status] ?? { label: status, variant: "muted" };
  return <Badge variant={meta.variant} className={className}>{meta.label}</Badge>;
}

export function JobStatusBadge({ status }: { status: string }) {
  const meta = JOB_STATUS[status] ?? { label: status, variant: "muted" as const };
  return <Badge variant={meta.variant}>{meta.label}</Badge>;
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="flex-1">{message}</div>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

const NOTICE_STYLES = {
  info: "border-primary/25 bg-primary/5 text-foreground [&_svg.notice-icon]:text-primary",
  warning: "border-warning/40 bg-warning/10 text-foreground [&_svg.notice-icon]:text-amber-600",
  error: "border-destructive/30 bg-destructive/5 text-foreground [&_svg.notice-icon]:text-destructive",
  success: "border-success/30 bg-success/5 text-foreground [&_svg.notice-icon]:text-success",
};
const NOTICE_ICONS = { info: Info, warning: AlertTriangle, error: AlertCircle, success: CheckCircle2 };
type NoticeVariant = keyof typeof NOTICE_STYLES;

function DismissButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label="Hide"
      title="Hide"
      className="-my-1.5 -mr-1.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground md:h-7 md:w-7"
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); onClick(); }}
    >
      <X className="h-4 w-4" />
    </button>
  );
}

/** A message box. `dismissible` adds a button to hide it (it comes back on the next visit). */
export function Notice({ variant = "info", children, className, dismissible }: { variant?: NoticeVariant; children: React.ReactNode; className?: string; dismissible?: boolean }) {
  const [hidden, setHidden] = useState(false);
  if (hidden) return null;
  const Icon = NOTICE_ICONS[variant];
  return (
    <div className={cn("flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-sm", NOTICE_STYLES[variant], className)}>
      <Icon className="notice-icon mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
      {dismissible && <DismissButton onClick={() => setHidden(true)} />}
    </div>
  );
}

export type NoticeItem = { variant: NoticeVariant; message: React.ReactNode; key?: string };

/**
 * Several messages folded into one line ("2 to fix, 3 to check · Show"), so warnings never take
 * over the screen. Tap to read them; the cross hides the group until the messages change.
 */
export function NoticeGroup({ items, className, defaultOpen = false, label }: { items: NoticeItem[]; className?: string; defaultOpen?: boolean; label?: string }) {
  const sig = items.map((i) => i.key ?? String(i.message)).join("\n");
  const [hiddenSig, setHiddenSig] = useState<string | null>(null);
  if (!items.length || hiddenSig === sig) return null;
  const errors = items.filter((i) => i.variant === "error").length;
  const warnings = items.filter((i) => i.variant === "warning").length;
  const worst: NoticeVariant = errors ? "error" : warnings ? "warning" : items[0].variant;
  const Icon = NOTICE_ICONS[worst];
  const summary = label ?? [
    errors ? `${errors} to fix` : null,
    warnings ? `${warnings} to check` : null,
    items.length - errors - warnings ? `${items.length - errors - warnings} note${items.length - errors - warnings === 1 ? "" : "s"}` : null,
  ].filter(Boolean).join(", ");
  return (
    <details className={cn("group rounded-lg border text-sm", NOTICE_STYLES[worst], className)} open={defaultOpen || undefined}>
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2.5 px-3 py-1.5 md:min-h-10 [&::-webkit-details-marker]:hidden">
        <Icon className="notice-icon h-4 w-4 shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{summary}</span>
          <span className="text-muted-foreground"> · <span className="group-open:hidden">Show</span><span className="hidden group-open:inline">Hide</span></span>
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden />
        <DismissButton onClick={() => setHiddenSig(sig)} />
      </summary>
      <ul className="max-h-72 space-y-1.5 overflow-y-auto border-t border-current/10 px-3 pb-2.5 pt-2">
        {items.map((i, idx) => {
          const ItemIcon = NOTICE_ICONS[i.variant];
          return (
            <li key={i.key ?? idx} className={cn("flex items-start gap-2", NOTICE_STYLES[i.variant], "border-0 bg-transparent")}>
              <ItemIcon className="notice-icon mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 flex-1">{i.message}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

const SEVERITY_ORDER = { error: 0, warning: 1, info: 2 } as const;

export function issuesToNotices(issues: ValidationIssue[]): NoticeItem[] {
  return [...issues]
    .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
    .map((i, idx) => ({ variant: i.severity === "error" ? "error" : i.severity === "warning" ? "warning" : "info", message: i.message, key: `${i.code}:${i.message}:${idx}` }));
}

export function ValidationList({ issues, compact }: { issues: ValidationIssue[] | null | undefined; compact?: boolean }) {
  if (!issues) return null;
  const relevant = compact ? issues.filter((i) => i.severity !== "info") : issues;
  if (!relevant.length)
    return (
      <Notice variant="success">All invoice checks passed: required fields present, dates valid and totals consistent.</Notice>
    );
  return <NoticeGroup items={issuesToNotices(relevant)} />;
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = "Confirm",
  destructive,
  requireText,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: React.ReactNode;
  confirmLabel?: string;
  destructive?: boolean;
  requireText?: string;
  onConfirm: () => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) setTyped(""); onOpenChange(o); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          {description && <DialogDescription asChild><div>{description}</div></DialogDescription>}
        </DialogHeader>
        {requireText && (
          <div className="space-y-2">
            <p className="text-sm">Type <span className="font-semibold">{requireText}</span> to confirm.</p>
            <Input value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus />
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button
            variant={destructive ? "destructive" : "default"}
            loading={busy}
            disabled={!!requireText && typed !== requireText}
            onClick={async () => {
              setBusy(true);
              try {
                await onConfirm();
                setTyped("");
                onOpenChange(false);
              } finally {
                setBusy(false);
              }
            }}
          >
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function StatCard({ label, value, icon: Icon, hint, tone = "primary" }: { label: string; value: React.ReactNode; icon: LucideIcon; hint?: string; tone?: "primary" | "success" | "warning" | "muted" }) {
  const tones = {
    primary: "bg-primary/10 text-primary",
    success: "bg-success/12 text-success",
    warning: "bg-warning/18 text-amber-600",
    muted: "bg-muted text-muted-foreground",
  };
  return (
    <div className="rounded-xl border bg-card p-4 shadow-xs">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">{label}</span>
        <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", tones[tone])}>
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

/** A small page glyph for document rows. Edited documents carry the highlighter stroke. */
export function DocGlyph({ edited, className }: { edited?: boolean; className?: string }) {
  return (
    <span className={cn("relative flex h-10 w-8 shrink-0 items-start justify-center rounded-[5px] border bg-card pt-2 shadow-[0_1px_0_var(--border)]", className)} aria-hidden>
      <span className="absolute right-0 top-0 h-2.5 w-2.5 rounded-bl-[4px] border-b border-l bg-muted" />
      <span className="flex w-4 flex-col gap-[3px]">
        <span className="h-[2px] w-3 rounded bg-foreground/25" />
        <span className={cn("h-[3px] w-4 rounded-[1px]", edited ? "bg-highlight" : "bg-foreground/15")} />
        <span className="h-[2px] w-4 rounded bg-foreground/15" />
        <span className="h-[2px] w-2.5 rounded bg-foreground/15" />
      </span>
    </span>
  );
}
