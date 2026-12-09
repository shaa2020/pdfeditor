"use client";
import { AuditCalculation } from "@/components/editor/calculation-table";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { FilePen, History, Layers, ShieldCheck } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { qs } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { AuditEntry, DocumentItem, Job, PageResult } from "@/lib/types";
import { EmptyState, JobStatusBadge, PageHeader, StatusBadge } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

function Pager({ page, total, size, onPage }: { page: number; total: number; size: number; onPage: (p: number) => void }) {
  if (total <= size) return null;
  return (
    <div className="flex items-center justify-between p-3 text-sm text-muted-foreground">
      <span>{(page - 1) * size + 1}–{Math.min(page * size, total)} of {total}</span>
      <div className="flex gap-2">
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <Button size="sm" variant="outline" disabled={page * size >= total} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </div>
  );
}

function JobsTab() {
  const [kind, setKind] = useState("");
  const [page, setPage] = useState(1);
  const { data } = useFetch<PageResult<Job>>(`/jobs${qs({ kind, page, page_size: 25 })}`);
  return (
    <div className="space-y-3">
      <NativeSelect className="w-48" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}>
        <option value="">All editing jobs</option>
        <option value="single">Single document edits</option>
        <option value="bulk">Bulk batches</option>
      </NativeSelect>
      {!data ? <Skeleton className="h-48" /> : !data.items.length ? <EmptyState icon={History} title="No editing jobs yet" /> : (
        <div className="overflow-hidden rounded-2xl border bg-card max-md:overflow-visible max-md:border-0 max-md:bg-transparent">
          <Table stacked>
            <THead><TR><TH>Job</TH><TH>Type</TH><TH>Company</TH><TH>Documents</TH><TH>Status</TH><TH>Created</TH><TH>Finished</TH></TR></THead>
            <TBody>
              {data.items.map((j) => (
                <TR key={j.id}>
                  <TD className="font-medium">
                    {j.kind === "bulk" ? <Link className="hover:text-primary" href={`/bulk/${j.id}`}>{j.name}</Link> : j.name}
                  </TD>
                  <TD data-label="Type">{j.kind === "bulk" ? <Badge variant="secondary"><Layers /> Bulk</Badge> : <Badge variant="outline"><FilePen /> Single</Badge>}</TD>
                  <TD data-label="Company">{j.company?.name ?? ""}</TD>
                  <TD data-label="Documents" className="tabular-nums">{j.counts.completed}/{j.counts.total}{j.counts.failed ? <span className="text-destructive"> · {j.counts.failed} failed</span> : null}</TD>
                  <TD data-label="Status"><JobStatusBadge status={j.status} /></TD>
                  <TD data-label="Created" className="whitespace-nowrap">{formatDate(j.created_at, true)}</TD>
                  <TD data-label="Finished" className="whitespace-nowrap max-md:hidden">{formatDate(j.finished_at, true)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <Pager page={page} total={data.total} size={25} onPage={setPage} />
        </div>
      )}
    </div>
  );
}

function EditedTab() {
  const [page, setPage] = useState(1);
  const { data } = useFetch<PageResult<DocumentItem>>(`/documents${qs({ edited: true, sort: "-last_edited_at", page, page_size: 25 })}`);
  return !data ? <Skeleton className="h-48" /> : !data.items.length ? <EmptyState icon={FilePen} title="No edited documents yet" /> : (
    <div className="overflow-hidden rounded-2xl border bg-card max-md:overflow-visible max-md:border-0 max-md:bg-transparent">
      <Table stacked>
        <THead><TR><TH>Document</TH><TH>Company</TH><TH>Last edited</TH><TH>Status</TH><TH /></TR></THead>
        <TBody>
          {data.items.map((d) => (
            <TR key={d.id}>
              <TD className="font-medium"><Link className="hover:text-primary" href={`/documents/${d.id}`}>{d.filename}</Link></TD>
              <TD data-label="Company">{d.company?.name ?? "Unassigned"}</TD>
              <TD data-label="Last edited" className="whitespace-nowrap">{formatDate(d.last_edited_at, true)}</TD>
              <TD data-label="Status"><StatusBadge status={d.status} /></TD>
              <TD className="text-right max-md:!block max-md:pt-2"><Button asChild size="sm" variant="outline" className="max-md:w-full"><Link href={`/documents/${d.id}`}>Versions & compare</Link></Button></TD>
            </TR>
          ))}
        </TBody>
      </Table>
      <Pager page={page} total={data.total} size={25} onPage={setPage} />
    </div>
  );
}

function AuditTab() {
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const { data } = useFetch<PageResult<AuditEntry>>(`/audit${qs({ action, page, page_size: 50 })}`);
  return (
    <div className="space-y-3">
      <NativeSelect className="w-56" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }}>
        <option value="">All actions</option>
        <option value="document">Documents</option>
        <option value="company">Companies</option>
        <option value="job">Editing jobs</option>
        <option value="user">Users & sign-ins</option>
        <option value="template">Rule templates</option>
      </NativeSelect>
      {!data ? <Skeleton className="h-48" /> : (
        <div className="overflow-hidden rounded-2xl border bg-card max-md:overflow-visible max-md:border-0 max-md:bg-transparent">
          <Table stacked>
            <THead><TR><TH>When</TH><TH>User</TH><TH>Action</TH><TH>Details</TH></TR></THead>
            <TBody>
              {data.items.map((a) => (
                <TR key={a.id}>
                  <TD className="whitespace-nowrap text-xs max-md:!text-[13px] max-md:text-muted-foreground">{formatDate(a.created_at, true)}</TD>
                  <TD data-label="User" className="whitespace-nowrap">{a.user_name}</TD>
                  <TD data-label="Action"><code className="rounded bg-muted px-1.5 py-0.5 text-xs">{a.action}</code></TD>
                  <TD className="text-sm max-md:!block max-md:!text-left">{a.summary}<AuditCalculation details={a.details} filename={`calculation_${a.created_at.slice(0, 10)}.csv`} /></TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <Pager page={page} total={data.total} size={50} onPage={setPage} />
        </div>
      )}
    </div>
  );
}

function HistoryContent() {
  const params = useSearchParams();
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Editing history" description="Every editing operation, saved version and user action is recorded." />
      <Tabs defaultValue={params.get("tab") ?? "jobs"}>
        <TabsList>
          <TabsTrigger value="jobs"><History /> Editing jobs</TabsTrigger>
          <TabsTrigger value="edited"><FilePen /> Edited documents</TabsTrigger>
          <TabsTrigger value="audit"><ShieldCheck /> Audit log</TabsTrigger>
        </TabsList>
        <TabsContent value="jobs"><JobsTab /></TabsContent>
        <TabsContent value="edited"><EditedTab /></TabsContent>
        <TabsContent value="audit"><AuditTab /></TabsContent>
      </Tabs>
    </div>
  );
}

export default function HistoryPage() {
  return (
    <Suspense>
      <HistoryContent />
    </Suspense>
  );
}
