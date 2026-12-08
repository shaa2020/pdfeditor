"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FilePen, FileText, Search } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { qs } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { DocumentItem, PageResult } from "@/lib/types";
import { EmptyState, PageHeader, StatusBadge } from "@/components/common";
import { CompanySelect } from "@/components/company-select";
import { UploadDropzone } from "@/components/upload-dropzone";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/misc";

export default function EditorStartPage() {
  const router = useRouter();
  const [company, setCompany] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  const { data, loading } = useFetch<PageResult<DocumentItem>>(`/documents${qs({ q: debounced, company_id: company, page_size: 12, sort: "-created_at" })}`);

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Single PDF Editor" description="Upload a PDF or pick an existing document to edit it independently." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Upload a new PDF</CardTitle>
            <CardDescription>The original file is always kept unchanged; edits are saved as new versions.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1.5">
              <Label>Company (optional)</Label>
              <CompanySelect value={company} onChange={setCompany} />
            </div>
            <UploadDropzone
              multiple={false}
              companyId={company}
              onUploaded={(results) => {
                const ok = results.find((r) => r.ok && r.document);
                if (ok?.document) router.push(`/editor/${ok.document.id}`);
              }}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Or select an existing document</CardTitle>
            <CardDescription>{company ? "Showing documents of the selected company." : "Showing documents of all companies."}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input className="pl-9" placeholder="Search documents…" value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            {loading && !data ? (
              <Skeleton className="h-64" />
            ) : data?.items.length ? (
              <ul className="max-h-[420px] divide-y overflow-y-auto rounded-lg border">
                {data.items.map((d) => (
                  <li key={d.id}>
                    <Link href={`/editor/${d.id}`} className="flex items-center gap-3 px-3 py-2.5 hover:bg-muted/50">
                      <FileText className="h-4 w-4 shrink-0 text-primary" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-medium">{d.filename}</div>
                        <div className="truncate text-xs text-muted-foreground">{d.company?.name ?? "Unassigned"} · {d.invoice_number ?? "no invoice no."} · {formatDate(d.created_at)}</div>
                      </div>
                      <StatusBadge status={d.status} />
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState icon={FilePen} title="No documents" description="Upload a PDF to start editing." />
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
