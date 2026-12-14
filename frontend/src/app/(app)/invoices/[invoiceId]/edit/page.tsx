"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { ErrorBox, PageHeader } from "@/components/common";
import { InvoiceForm, type DraftInvoice } from "@/components/invoice-form";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/misc";
import { useFetch } from "@/hooks/use-fetch";

export default function EditInvoicePage() {
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const { data: invoice, error } = useFetch<DraftInvoice>(params.invoiceId ? `/invoices/${params.invoiceId}` : null);

  if (error) return <div className="mx-auto max-w-7xl"><ErrorBox message={error} /></div>;
  if (!invoice) return <div className="mx-auto max-w-7xl space-y-3"><Skeleton className="h-14" /><Skeleton className="h-96" /></div>;
  const back = <Button variant="outline" asChild><Link href={`/invoices/${invoice.id}`}><ArrowLeft /> Back to invoice</Link></Button>;
  if (invoice.status !== "draft") return <div className="mx-auto max-w-7xl space-y-4">
    <ErrorBox message="Issued invoices are locked. Duplicate it, or create a credit note to correct it." />{back}
  </div>;

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={invoice.document_kind === "credit_note" ? "Edit credit note draft" : "Edit draft"}
        description="Drafts can change freely. Issuing assigns the number and locks the document." actions={back} />
      <InvoiceForm draft={invoice} onSaved={(id) => router.push(`/invoices/${id}`)} />
    </div>
  );
}
