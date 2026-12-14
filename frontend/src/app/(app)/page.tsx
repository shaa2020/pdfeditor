"use client";
import Link from "next/link";
import { AlertTriangle, Clock, FilePen, Layers, Plus, Upload } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { DocGlyph, EmptyState, ErrorBox } from "@/components/common";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/misc";
import { formatBytes, timeAgo } from "@/lib/format";
import type { AuditEntry, DocumentItem } from "@/lib/types";

interface Dashboard {
  stats: { companies: number; documents: number; invoices: number; edited: number; pending_jobs: number; processing_items: number; needs_review: number };
  recent_uploads: DocumentItem[];
  recent_edits: DocumentItem[];
  activity: AuditEntry[];
}

function DocList({ docs, empty, editedTime }: { docs: DocumentItem[]; empty: string; editedTime?: boolean }) {
  if (!docs.length) return <p className="py-6 text-center text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="divide-y">
      {docs.map((d) => (
        <li key={d.id}>
          <Link href={`/documents/${d.id}`} className="group -mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-muted/60">
            <DocGlyph edited={d.is_edited} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{d.filename}</div>
              <div className="truncate text-xs text-muted-foreground">
                {d.company?.name ?? "Unassigned"}, {d.page_count} p, {formatBytes(d.file_size)}
              </div>
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1">
              <span className="text-xs text-muted-foreground">{timeAgo(editedTime && d.last_edited_at ? d.last_edited_at : d.created_at)}</span>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

function Figure({ label, value, href, marked }: { label: string; value: number; href: string; marked?: boolean }) {
  return (
    <Link href={href} className="group flex flex-col gap-1 px-4 py-4 transition-colors hover:!bg-muted/60 sm:px-5">
      <span className="text-[13px] text-muted-foreground group-hover:text-foreground">{label}</span>
      <span className="text-[28px] font-bold leading-none tracking-[-0.03em]">
        <span className={marked && value > 0 ? "marker" : undefined}>{value.toLocaleString()}</span>
      </span>
    </Link>
  );
}

function ActionTile({ href, icon: Icon, title, body, primary }: { href: string; icon: typeof FilePen; title: string; body: string; primary?: boolean }) {
  return (
    <Link
      href={href}
      className={
        primary
          ? "group relative flex items-start gap-4 overflow-hidden rounded-2xl bg-primary p-5 text-primary-foreground transition hover:bg-primary/95"
          : "group flex items-start gap-4 rounded-2xl border bg-card p-5 transition hover:border-primary/40"
      }
    >
      <span className={primary ? "flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-white/15" : "flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent text-primary"}>
        <Icon className="h-5 w-5" />
      </span>
      <span className="min-w-0">
        <span className="block text-[16px] font-semibold">{title}</span>
        <span className={primary ? "mt-0.5 block text-sm text-primary-foreground/80" : "mt-0.5 block text-sm text-muted-foreground"}>{body}</span>
      </span>
    </Link>
  );
}

export default function DashboardPage() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useFetch<Dashboard>("/dashboard");
  const s = data?.stats;
  const firstName = (user?.full_name || "").split(" ")[0];
  const attention = s ? s.needs_review + s.pending_jobs : 0;
  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-6 sm:mb-8">
        <h1 className="text-[28px] font-bold leading-tight tracking-[-0.03em] sm:text-[36px]">
          {greeting()}{firstName ? `, ${firstName}` : ""}
        </h1>
        <p className="mt-1.5 text-[15px] text-muted-foreground">
          {!s
            ? "Loading your desk…"
            : attention === 0
              ? "Nothing is waiting for you. Upload invoices or start an edit."
              : [
                  s.needs_review > 0 && `${s.needs_review} document${s.needs_review === 1 ? "" : "s"} need${s.needs_review === 1 ? "s" : ""} a manual check`,
                  s.pending_jobs > 0 && `${s.pending_jobs} editing job${s.pending_jobs === 1 ? " is" : "s are"} still open`,
                ].filter(Boolean).join(" and ") + "."}
        </p>
      </div>

      {error && <ErrorBox message={error} onRetry={() => reload()} />}

      <div className="grid gap-3 sm:grid-cols-2">
        <ActionTile primary href="/editor" icon={FilePen} title="Edit one PDF" body="Change names, amounts or dates in a single document." />
        <ActionTile href="/bulk" icon={Layers} title="Bulk edit" body="Apply the same replacement across many invoices at once." />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm"><Link href="/documents?upload=1"><Upload /> Upload documents</Link></Button>
        <Button asChild variant="outline" size="sm"><Link href="/companies?new=1"><Plus /> Add company</Link></Button>
      </div>

      <section aria-label="Totals" className="mt-6 overflow-hidden rounded-2xl border bg-card">
        {loading && !s ? (
          <Skeleton className="h-[86px] rounded-none" />
        ) : (
          s && (
            <div className="grid grid-cols-2 gap-px bg-border sm:grid-cols-3 lg:grid-cols-5 [&>*]:bg-card [&>*:last-child]:col-span-2 lg:[&>*:last-child]:col-span-1">
              <Figure label="Companies" value={s.companies} href="/companies" />
              <Figure label="Documents" value={s.documents} href="/documents" />
              <Figure label="Invoices" value={s.invoices} href="/documents?category=sales_invoice" />
              <Figure label="Edited" value={s.edited} href="/documents?edited=true" marked />
              <Figure label="Open jobs" value={s.pending_jobs} href="/history" />
            </div>
          )
        )}
      </section>

      {s && s.needs_review > 0 && (
        <Link href="/documents?status=requires_review" className="mt-3 flex items-center gap-3 rounded-2xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm transition hover:bg-warning/15">
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
          <span className="flex-1"><b className="font-semibold">{s.needs_review} document{s.needs_review === 1 ? "" : "s"}</b> could not be edited automatically and need a manual check.</span>
          <span className="hidden font-medium text-amber-700 sm:inline dark:text-amber-300">Review</span>
        </Link>
      )}

      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Recently uploaded</CardTitle>
            <Link href="/documents" className="tap text-[13px] font-medium text-primary hover:underline">See all</Link>
          </CardHeader>
          <CardContent>{data ? <DocList docs={data.recent_uploads.slice(0, 5)} empty="No documents uploaded yet." /> : <Skeleton className="h-40" />}</CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Recently edited</CardTitle>
            <Link href="/documents?edited=true" className="tap text-[13px] font-medium text-primary hover:underline">See all</Link>
          </CardHeader>
          <CardContent>{data ? <DocList docs={data.recent_edits.slice(0, 5)} empty="No documents edited yet." editedTime /> : <Skeleton className="h-40" />}</CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Activity</CardTitle>
            <Link href="/history?tab=audit" className="tap text-[13px] font-medium text-primary hover:underline">Audit log</Link>
          </CardHeader>
          <CardContent>
            {!data ? (
              <Skeleton className="h-40" />
            ) : data.activity.length === 0 ? (
              <EmptyState icon={Clock} title="No activity yet" className="border-0 bg-transparent py-6" />
            ) : (
              <ol className="space-y-3.5">
                {data.activity.slice(0, 6).map((a) => (
                  <li key={a.id} className="flex gap-3 text-sm">
                    <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-primary/50" />
                    <div className="min-w-0">
                      <div className="leading-snug">{a.summary}</div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{a.user_name}, {timeAgo(a.created_at)}</div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
