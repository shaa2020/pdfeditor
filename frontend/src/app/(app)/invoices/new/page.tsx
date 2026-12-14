"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { PageHeader } from "@/components/common";
import { InvoiceForm } from "@/components/invoice-form";
import { Button } from "@/components/ui/button";

export default function NewInvoicePage() {
  const router = useRouter();
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="New invoice" description="Choose the invoice type, fill in the lines, then check the PDF before you issue it."
        actions={<Button variant="outline" asChild><Link href="/invoices"><ArrowLeft /> Back to invoices</Link></Button>} />
      <InvoiceForm onSaved={(id) => router.push(`/invoices/${id}`)} />
    </div>
  );
}
