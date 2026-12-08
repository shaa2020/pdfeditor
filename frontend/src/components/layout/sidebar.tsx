"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Building2, FileStack, FileText, History, LayoutDashboard, Layers, Settings, FilePen } from "lucide-react";
import { cn } from "@/lib/utils";

export const NAV = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/companies", label: "Companies", icon: Building2 },
  { href: "/documents", label: "All Documents", icon: FileStack },
  { href: "/editor", label: "Single PDF Editor", icon: FilePen },
  { href: "/bulk", label: "Bulk Editor", icon: Layers },
  { href: "/history", label: "Editing History", icon: History },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav className="flex flex-col gap-0.5 px-3">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
              active ? "bg-primary/10 text-primary" : "text-sidebar-foreground hover:bg-accent hover:text-accent-foreground",
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-6 py-5">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
        <FileText className="h-4 w-4" />
      </div>
      <div className="leading-tight">
        <div className="text-sm font-semibold">DocuFlow</div>
        <div className="text-[11px] text-muted-foreground">PDF & Invoice Manager</div>
      </div>
    </div>
  );
}
