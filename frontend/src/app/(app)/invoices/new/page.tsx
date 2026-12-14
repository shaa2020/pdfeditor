"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { PageHeader } from "@/components/common";
import { InvoiceForm } from "@/components/invoice-form";
import { Button } from "@/components/ui/button";

function NewInvoiceContent() {
  const router = useRouter();
  const type = useSearchParams().get("type") ?? undefined;
  const quote = type === "quote";
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={quote ? "New quote" : "New invoice"}
        description={quote ? "Fill in what you offer. Once the customer accepts, turn the quote into an invoice in one tap."
          : "Choose the invoice type, fill in the lines, then check the PDF before you issue it."}
        actions={<Button variant="outline" asChild><Link href="/invoices"><ArrowLeft /> Back to invoices</Link></Button>} />
      <InvoiceForm initialType={type} onSaved={(id) => router.push(`/invoices/${id}`)} />
    </div>
  );
}

export default function NewInvoicePage() {
  return <Suspense><NewInvoiceContent /></Suspense>;
}
