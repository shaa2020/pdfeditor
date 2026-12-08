"use client";
import Link from "next/link";
import { Building2, CheckCircle2, Clock, FilePen, FileStack, FileText, Layers, Plus, Receipt, Upload, AlertTriangle } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { PageHeader, StatCard, StatusBadge, EmptyState, ErrorBox } from "@/components/common";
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
          <Link href={`/documents/${d.id}`} className="flex items-center gap-3 py-2.5 hover:opacity-80">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/8 text-primary">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{d.filename}</div>
              <div className="truncate text-xs text-muted-foreground">
                {d.company?.name ?? "Unassigned"} · {d.page_count} p · {formatBytes(d.file_size)}
              </div>
            </div>
            <div className="hidden flex-col items-end gap-1 sm:flex">
              <StatusBadge status={d.status} />
              <span className="text-[11px] text-muted-foreground">{timeAgo(editedTime && d.last_edited_at ? d.last_edited_at : d.created_at)}</span>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function DashboardPage() {
  const { data, error, loading, reload } = useFetch<Dashboard>("/dashboard");
  const s = data?.stats;
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Dashboard" description="Overview of companies, documents and editing activity." />

      <div className="mb-6 flex flex-wrap gap-2">
        <Button asChild><Link href="/editor"><FilePen /> Edit Single PDF</Link></Button>
        <Button asChild variant="outline"><Link href="/bulk"><Layers /> Bulk PDF Editing</Link></Button>
        <Button asChild variant="outline"><Link href="/companies?new=1"><Plus /> Add Company</Link></Button>
        <Button asChild variant="outline"><Link href="/documents?upload=1"><Upload /> Upload Documents</Link></Button>
        <Button asChild variant="ghost"><Link href="/documents"><FileStack /> View All Documents</Link></Button>
      </div>

      {error && <ErrorBox message={error} onRetry={() => reload()} />}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {loading && !s
          ? Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-[104px] rounded-xl" />)
          : s && (
              <>
                <StatCard label="Companies" value={s.companies} icon={Building2} />
                <StatCard label="PDF documents" value={s.documents} icon={FileStack} />
                <StatCard label="Invoices" value={s.invoices} icon={Receipt} />
                <StatCard label="Edited documents" value={s.edited} icon={CheckCircle2} tone="success" />
                <StatCard label="Pending editing jobs" value={s.pending_jobs} icon={Clock} tone="warning" hint={s.processing_items ? `${s.processing_items} document(s) processing` : undefined} />
              </>
            )}
      </div>

      {s && s.needs_review > 0 && (
        <Link href="/documents?status=requires_review" className="mt-4 flex items-center gap-2 rounded-lg border border-warning/40 bg-warning/10 px-4 py-2.5 text-sm hover:bg-warning/15">
          <AlertTriangle className="h-4 w-4 text-amber-600" />
          {s.needs_review} document(s) require manual review.
        </Link>
      )}

      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Recently uploaded</CardTitle>
            <Link href="/documents" className="text-xs text-primary hover:underline">View all</Link>
          </CardHeader>
          <CardContent>{data ? <DocList docs={data.recent_uploads} empty="No documents uploaded yet." /> : <Skeleton className="h-40" />}</CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Recently edited</CardTitle>
            <Link href="/documents?edited=true" className="text-xs text-primary hover:underline">View all</Link>
          </CardHeader>
          <CardContent>{data ? <DocList docs={data.recent_edits} empty="No documents edited yet." editedTime /> : <Skeleton className="h-40" />}</CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Recent activity</CardTitle>
            <Link href="/history?tab=audit" className="text-xs text-primary hover:underline">Audit log</Link>
          </CardHeader>
          <CardContent>
            {!data ? (
              <Skeleton className="h-40" />
            ) : data.activity.length === 0 ? (
              <EmptyState icon={Clock} title="No activity yet" className="border-0 py-6" />
            ) : (
              <ol className="relative space-y-3 border-l pl-4">
                {data.activity.map((a) => (
                  <li key={a.id} className="text-sm">
                    <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full border-2 border-card bg-primary/60" />
                    <div className="leading-snug">{a.summary}</div>
                    <div className="text-xs text-muted-foreground">{a.user_name} · {timeAgo(a.created_at)}</div>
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
