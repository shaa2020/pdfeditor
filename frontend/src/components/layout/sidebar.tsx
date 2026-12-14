"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Building2, FilePen, FileStack, FileText, History, LayoutDashboard, Layers, Package, Receipt, Settings, UserCheck, Users, type LucideIcon } from "lucide-react";
import { api } from "@/lib/api";
import type { WaitingApproval } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface NavItem {
  href: string;
  label: string;
  short: string;
  icon: LucideIcon;
}

export const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Invoicing",
    items: [
      { href: "/invoices", label: "Invoices", short: "Invoices", icon: FileText },
      { href: "/customers", label: "Customers", short: "Customers", icon: Users },
      { href: "/products", label: "Products & services", short: "Products", icon: Package },
      { href: "/expenses", label: "Expenses & VAT", short: "Expenses", icon: Receipt },
    ],
  },
  {
    label: "Library",
    items: [
      { href: "/", label: "Dashboard", short: "Home", icon: LayoutDashboard },
      { href: "/companies", label: "Companies", short: "Companies", icon: Building2 },
      { href: "/documents", label: "All documents", short: "Documents", icon: FileStack },
    ],
  },
  {
    label: "Editing",
    items: [
      { href: "/editor", label: "Edit one PDF", short: "Edit", icon: FilePen },
      { href: "/bulk", label: "Bulk editor", short: "Bulk", icon: Layers },
      { href: "/approvals", label: "Approvals", short: "Approvals", icon: UserCheck },
      { href: "/history", label: "Editing history", short: "History", icon: History },
    ],
  },
];

export const SETTINGS_ITEM: NavItem = { href: "/settings", label: "Settings", short: "Settings", icon: Settings };

export const NAV: NavItem[] = [...NAV_GROUPS.flatMap((g) => g.items), SETTINGS_ITEM];

/** Edits other people sent that wait for your approval; refreshed on navigation and every minute. */
export function useApprovalCount() {
  const pathname = usePathname();
  const [count, setCount] = useState(0);
  useEffect(() => {
    let cancelled = false;
    const load = () => api.get<WaitingApproval[]>("/approvals").then((w) => !cancelled && setCount(w.filter((x) => !x.mine).length)).catch(() => undefined);
    load();
    const t = setInterval(load, 60_000);
    const onChange = () => load();
    window.addEventListener("approvals-changed", onChange);
    return () => {
      cancelled = true;
      clearInterval(t);
      window.removeEventListener("approvals-changed", onChange);
    };
  }, [pathname]);
  return count;
}

export function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

/** Full sidebar navigation (desktop). */
export function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const approvals = useApprovalCount();
  return (
    <nav className="flex flex-col gap-6 px-3" aria-label="Main">
      {NAV_GROUPS.map((group) => (
        <div key={group.label}>
          <div className="mb-1.5 px-3 text-xs font-medium text-sidebar-muted">{group.label}</div>
          <ul className="flex flex-col gap-0.5">
            {group.items.map((item) => (
              <li key={item.href}>
                <SidebarLink item={item} active={isActive(pathname, item.href)} onNavigate={onNavigate} badge={item.href === "/approvals" ? approvals : 0} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export function SidebarLink({ item, active, onNavigate, badge = 0 }: { item: NavItem; active: boolean; onNavigate?: () => void; badge?: number }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex items-center gap-3 rounded-lg px-3 py-2 text-[14px] font-medium transition-colors",
        active ? "bg-white/[0.07] text-sidebar-active" : "text-sidebar-foreground hover:bg-white/[0.04] hover:text-sidebar-active",
      )}
    >
      {active && <span aria-hidden className="absolute -left-3 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full bg-highlight" />}
      <Icon className={cn("h-[18px] w-[18px] shrink-0", active ? "text-highlight" : "text-sidebar-muted group-hover:text-sidebar-foreground")} />
      {item.label}
      {badge > 0 && <span className="ml-auto rounded-full bg-highlight px-1.5 text-[11px] font-semibold tabular-nums text-highlight-foreground" aria-label={`${badge} waiting`}>{badge}</span>}
    </Link>
  );
}

/** Compact icon rail (tablet). */
export function RailNav() {
  const pathname = usePathname();
  const approvals = useApprovalCount();
  return (
    <nav className="flex flex-col items-center gap-1 px-2" aria-label="Main">
      {NAV.map((item) => {
        const active = isActive(pathname, item.href);
        const Icon = item.icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex w-full flex-col items-center gap-1 rounded-xl py-2 text-[11px] font-medium transition-colors",
              active ? "bg-white/[0.08] text-sidebar-active" : "text-sidebar-muted hover:bg-white/[0.04] hover:text-sidebar-active",
            )}
          >
            <span className="relative">
              <Icon className={cn("h-5 w-5", active && "text-highlight")} />
              {item.href === "/approvals" && approvals > 0 && <span className="absolute -right-1.5 -top-1 h-2.5 w-2.5 rounded-full border-2 border-sidebar bg-highlight" aria-label={`${approvals} waiting`} />}
            </span>
            {item.short}
          </Link>
        );
      })}
    </nav>
  );
}

export function BrandMark({ className }: { className?: string }) {
  // A folded page with a highlighter stroke across it.
  return (
    <svg viewBox="0 0 32 32" className={cn("h-8 w-8", className)} aria-hidden>
      <rect width="32" height="32" rx="8" fill="#2f45c5" />
      <path d="M10 7h8.5L23 11.5V25H10z" fill="#fff" />
      <path d="M18.5 7v4.5H23" fill="#c9d0f5" />
      <rect x="8.5" y="16" width="16" height="4" rx="1.2" fill="#f5d84a" transform="rotate(-6 16.5 18)" />
      <path d="M13 22.5h7" stroke="#18203a" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  );
}

export function Brand({ compact }: { compact?: boolean }) {
  return (
    <Link href="/" className="flex items-center gap-2.5" aria-label="DocuFlow home">
      <BrandMark />
      {!compact && (
        <div className="leading-tight">
          <div className="text-[15px] font-bold tracking-[-0.01em] text-sidebar-active">DocuFlow</div>
          <div className="text-[11px] text-sidebar-muted">PDF & invoice desk</div>
        </div>
      )}
    </Link>
  );
}

