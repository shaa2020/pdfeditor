"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Layers, Plus } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Job, PageResult } from "@/lib/types";
import { useAuth } from "@/components/auth-provider";
import { EmptyState, ErrorBox, JobStatusBadge, PageHeader } from "@/components/common";
import { CompanySelect } from "@/components/company-select";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress, Skeleton } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

export default function BulkListPage() {
  const router = useRouter();
  const { can } = useAuth();
  const { data, error, loading, reload } = useFetch<PageResult<Job>>("/jobs?kind=bulk&page_size=50");
  const [name, setName] = useState("");
  const [company, setCompany] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const job = await api.post<Job>("/jobs", { kind: "bulk", name, company_id: company });
      router.push(`/bulk/${job.id}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not create batch");
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Bulk editor" description="Apply the same find-and-replace rules to many PDFs at once. You preview and approve every change before it is written." />
      <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
        {can("editor") && (
          <Card className="h-fit">
            <CardHeader>
              <CardTitle>New batch</CardTitle>
              <CardDescription>Pick a company to keep other companies’ documents out of this batch.</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={create} className="space-y-3">
                <div className="space-y-1.5"><Label htmlFor="bname">Batch name</Label><Input id="bname" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. New company address 2026" /></div>
                <div className="space-y-1.5"><Label>Company</Label><CompanySelect value={company} onChange={setCompany} noneLabel="Any company (mixed)" /></div>
                <Button type="submit" className="w-full" loading={busy}><Plus /> Create batch</Button>
              </form>
            </CardContent>
          </Card>
        )}
        <div className="min-w-0">
          {error && <ErrorBox message={error} onRetry={() => reload()} />}
          {loading && !data ? (
            <Skeleton className="h-64" />
          ) : !data?.items.length ? (
            <EmptyState icon={Layers} title="No batches yet" description="Create a batch, upload PDFs and define replacement rules." />
          ) : (
            <div className="overflow-hidden rounded-2xl border bg-card max-md:border-0 max-md:bg-transparent">
              <Table stacked>
                <THead><TR><TH>Batch</TH><TH>Company</TH><TH>Documents</TH><TH>Progress</TH><TH>Status</TH><TH>Created</TH></TR></THead>
                <TBody>
                  {data.items.map((j) => (
                    <TR key={j.id} className="cursor-pointer" onClick={() => router.push(`/bulk/${j.id}`)}>
                      <TD className="font-medium"><Link href={`/bulk/${j.id}`} className="tap hover:text-primary">{j.name}</Link></TD>
                      <TD data-label="Company">{j.company?.name ?? <span className="text-muted-foreground">Mixed</span>}</TD>
                      <TD data-label="Documents" className="tabular-nums">{j.counts.total}</TD>
                      <TD data-label="Processed" className="w-40 max-md:w-auto">
                        <div className="flex items-center gap-2 max-md:w-40"><Progress value={j.counts.total ? (100 * j.counts.completed) / j.counts.total : 0} className="h-1.5" /><span className="text-xs tabular-nums text-muted-foreground">{j.counts.completed}/{j.counts.total}</span></div>
                      </TD>
                      <TD data-label="Status"><JobStatusBadge status={j.status} /></TD>
                      <TD data-label="Created" className="whitespace-nowrap">{formatDate(j.created_at, true)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
