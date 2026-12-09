"use client";
import Link from "next/link";
import { ArrowRight, Clock, UserCheck } from "lucide-react";
import { useFetch } from "@/hooks/use-fetch";
import { timeAgo } from "@/lib/format";
import type { WaitingApproval } from "@/lib/types";
import { EmptyState, ErrorBox, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/misc";

export default function ApprovalsPage() {
  const { data, error, reload } = useFetch<WaitingApproval[]>("/approvals");
  const settings = useFetch<{ enabled: boolean; approvers: number }>("/approvals/settings").data;
  const forMe = data?.filter((w) => !w.mine) ?? [];
  const mine = data?.filter((w) => w.mine) ?? [];
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        title="Approvals"
        description="Edits that change an amount, VAT figure, IBAN or VAT number are saved only after a second person approves them. Both names are kept in the document's history."
      />
      {settings && !settings.enabled && (
        <p className="mb-4 rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground">Second approval is switched off, so financial edits are saved directly. An admin can switch it on in Settings.</p>
      )}
      {error ? <ErrorBox message={error} onRetry={() => reload()} /> : !data ? <Skeleton className="h-40" /> : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 text-[15px] font-semibold">Waiting for you</h2>
            {forMe.length === 0 ? (
              <EmptyState icon={UserCheck} title="Nothing to approve" description="When another editor sends financial changes for approval, they show up here." />
            ) : (
              <ul className="space-y-3">{forMe.map((w) => <ApprovalRow key={w.item_id} w={w} />)}</ul>
            )}
          </section>
          {mine.length > 0 && (
            <section>
              <h2 className="mb-3 text-[15px] font-semibold">Sent by you</h2>
              <ul className="space-y-3">{mine.map((w) => <ApprovalRow key={w.item_id} w={w} />)}</ul>
            </section>
          )}
        </div>
      )}
    </div>
  );
}

function ApprovalRow({ w }: { w: WaitingApproval }) {
  return (
    <li className="rounded-2xl border bg-card p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link href={`/editor/${w.document.id}`} className="truncate font-semibold hover:text-primary">{w.document.filename}</Link>
            {w.document.company && <Badge variant="muted">{w.document.company.name}</Badge>}
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
            <Clock className="h-3.5 w-3.5" /> {w.mine ? "You sent" : `${w.submitted_by_name ?? "Someone"} sent`} {w.change_count} change{w.change_count === 1 ? "" : "s"}{w.submitted_at ? ` ${timeAgo(w.submitted_at)}` : ""}
          </div>
          <ul className="mt-2 space-y-1">
            {w.financial.slice(0, 4).map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-1 text-xs">
                <span className="text-muted-foreground">{c.label}:</span>
                <span className="rounded bg-destructive/10 px-1 text-destructive line-through">{c.from || "(empty)"}</span>
                <span className="text-muted-foreground">→</span>
                <span className="rounded bg-success/12 px-1 font-medium text-success">{c.to || "(deleted)"}</span>
              </li>
            ))}
            {w.financial.length > 4 && <li className="text-xs text-muted-foreground">and {w.financial.length - 4} more</li>}
          </ul>
        </div>
        <Button asChild variant={w.mine ? "outline" : "default"} className="shrink-0">
          <Link href={`/editor/${w.document.id}`}>{w.mine ? "Open" : "Review"} <ArrowRight /></Link>
        </Button>
      </div>
    </li>
  );
}
