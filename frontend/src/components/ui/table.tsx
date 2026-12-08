import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * `stacked`: below the md breakpoint each row becomes a card. The first cell is the
 * row title; every other cell shows its `data-label` on the left and the value on the right.
 */
const STACKED = cn(
  "max-md:block max-md:[&_thead]:hidden max-md:[&_tbody]:block max-md:[&_tbody]:space-y-2",
  "max-md:[&_tbody_tr]:block max-md:[&_tbody_tr]:rounded-xl max-md:[&_tbody_tr]:border max-md:[&_tbody_tr]:bg-card max-md:[&_tbody_tr]:px-3 max-md:[&_tbody_tr]:py-2",
  "max-md:[&_tbody_tr:last-child]:border",
  "max-md:[&_tbody_td]:flex max-md:[&_tbody_td]:items-center max-md:[&_tbody_td]:justify-between max-md:[&_tbody_td]:gap-3 max-md:[&_tbody_td]:px-0 max-md:[&_tbody_td]:py-1.5 max-md:[&_tbody_td]:text-right",
  "max-md:[&_tbody_td]:before:content-[attr(data-label)] max-md:[&_tbody_td]:before:text-left max-md:[&_tbody_td]:before:text-[13px] max-md:[&_tbody_td]:before:font-normal max-md:[&_tbody_td]:before:text-muted-foreground",
  "max-md:[&_tbody_td:first-child]:block max-md:[&_tbody_td:first-child]:pb-1 max-md:[&_tbody_td:first-child]:text-left max-md:[&_tbody_td:first-child]:text-[15px] max-md:[&_tbody_td:first-child]:before:content-none",
  "max-md:[&_tbody_td:empty]:hidden max-md:[&_tbody_td]:max-w-none",
);

export function Table({ className, stacked, ...props }: React.HTMLAttributes<HTMLTableElement> & { stacked?: boolean }) {
  return (
    <div className="relative w-full overflow-x-auto">
      <table className={cn("w-full caption-bottom text-sm", stacked && STACKED, className)} {...props} />
    </div>
  );
}
export function THead({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <thead className={cn("[&_tr]:border-b bg-muted/50", className)} {...props} />;
}
export function TBody({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody className={cn("[&_tr:last-child]:border-0", className)} {...props} />;
}
export function TR({ className, ...props }: React.HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={cn("border-b transition-colors hover:bg-muted/40 data-[state=selected]:bg-accent", className)} {...props} />;
}
export function TH({ className, ...props }: React.ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th
      className={cn("h-10 px-3 text-left align-middle text-xs font-medium text-muted-foreground whitespace-nowrap [&_button]:inline-flex [&_button]:items-center [&_button]:gap-1 [&_button:hover]:text-foreground", className)}
      {...props}
    />
  );
}
export function TD({ className, ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-3 py-3 align-middle", className)} {...props} />;
}
