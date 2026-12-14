import { Suspense } from "react";
import Link from "next/link";
import { BrandMark } from "@/components/layout/sidebar";

/** Two-panel layout shared by sign in, sign up and password reset. */
export function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr] lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:grid-rows-1">
      <aside className="relative flex flex-col overflow-hidden bg-sidebar px-6 py-6 text-white sm:px-10 lg:px-14 lg:py-12">
        <Link href="/login" className="flex min-h-11 items-center gap-2.5 self-start">
          <BrandMark />
          <span className="text-[17px] font-bold tracking-[-0.01em]">DocuFlow</span>
        </Link>
        <div className="hidden flex-1 flex-col justify-center lg:flex">
          <h2 className="max-w-[16ch] text-[44px] font-bold leading-[1.05] tracking-[-0.035em]">Fix an invoice without retyping it.</h2>
          <p className="mt-4 max-w-[46ch] text-[16px] leading-relaxed text-sidebar-foreground">
            Change names, amounts and dates in your PDFs, one at a time or hundreds at once. Create and send your own invoices too. You approve every edit, and the original is always kept.
          </p>
          <InvoiceSketch />
        </div>
        <p className="hidden text-xs text-sidebar-muted lg:block">Each business gets its own private workspace.</p>
      </aside>
      <main className="flex items-start justify-center px-6 py-10 sm:items-center sm:px-10">
        <Suspense>{children}</Suspense>
      </main>
    </div>
  );
}

/** Title and one line of help above an auth form. */
export function AuthHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="mb-7">
      <h1 className="text-[28px] font-bold leading-tight tracking-[-0.025em]">{title}</h1>
      {children && <p className="mt-1.5 text-[15px] text-muted-foreground">{children}</p>}
    </div>
  );
}

/** A small drawing of an invoice with one line corrected: the edit is struck and highlighted. */
function InvoiceSketch() {
  return (
    <div aria-hidden className="mt-12 w-full max-w-[420px] rotate-[-2deg] rounded-xl bg-white p-6 text-[#18203a] shadow-[0_30px_60px_-20px_rgb(0_0_0/0.6)]">
      <div className="flex items-start justify-between">
        <div className="space-y-1.5">
          <div className="h-2.5 w-24 rounded bg-[#2f45c5]" />
          <div className="h-1.5 w-32 rounded bg-[#18203a]/15" />
        </div>
        <div className="text-[13px] font-bold tracking-wide">Invoice</div>
      </div>
      <div className="mt-6 space-y-2 text-[12px]">
        <div className="flex justify-between"><span className="text-[#5d6580]">Bill to</span><span className="relative font-medium"><span className="text-[#5d6580] line-through decoration-[#c8332b]">Old Street 12</span></span></div>
        <div className="flex justify-end"><span className="marker font-semibold">Canal Road 48</span></div>
        <div className="flex justify-between"><span className="text-[#5d6580]">Invoice no.</span><span className="font-medium">INV-2026-014</span></div>
      </div>
      <div className="mt-5 space-y-2 border-t border-[#e2e5ec] pt-4">
        {[["w-36", "€ 1,250.00"], ["w-28", "€ 340.00"], ["w-32", "€ 95.50"]].map(([w, amount]) => (
          <div key={amount} className="flex items-center justify-between">
            <div className={`h-1.5 ${w} rounded bg-[#18203a]/15`} />
            <span className="text-[12px]">{amount}</span>
          </div>
        ))}
      </div>
      <div className="mt-4 flex items-center justify-between border-t border-[#e2e5ec] pt-3 text-[13px] font-bold">
        <span>Total</span>
        <span>€ 1,685.50</span>
      </div>
    </div>
  );
}
