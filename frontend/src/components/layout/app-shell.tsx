"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronRight, LogOut, Monitor, Moon, MoreHorizontal, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useAuth } from "@/components/auth-provider";
import { Brand, BrandMark, isActive, NAV, RailNav, SETTINGS_ITEM, SidebarLink, SidebarNav } from "@/components/layout/sidebar";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/misc";
import type { User } from "@/lib/types";
import { cn } from "@/lib/utils";

function initials(user: User) {
  const source = (user.full_name || user.email).trim();
  const parts = source.split(/[\s@.]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?";
}

function Avatar({ user, className }: { user: User; className?: string }) {
  return (
    <span className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-highlight text-xs font-bold text-highlight-foreground", className)}>
      {initials(user)}
    </span>
  );
}

function ThemeChoice() {
  const { theme, setTheme } = useTheme();
  const options = [
    { value: "light", label: "Light", icon: Sun },
    { value: "dark", label: "Dark", icon: Moon },
    { value: "system", label: "Auto", icon: Monitor },
  ];
  return (
    <div className="grid grid-cols-3 gap-1 rounded-lg bg-muted p-1" role="radiogroup" aria-label="Theme">
      {options.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={theme === value}
          onClick={(e) => {
            e.preventDefault();
            setTheme(value);
          }}
          className={cn(
            "flex items-center justify-center gap-1 rounded-md py-1.5 text-xs font-medium text-muted-foreground transition",
            theme === value && "bg-card text-foreground shadow-sm",
          )}
        >
          <Icon className="h-3.5 w-3.5" /> {label}
        </button>
      ))}
    </div>
  );
}

function AccountMenu({ user, trigger, side = "bottom", align = "end" }: { user: User; trigger: React.ReactNode; side?: "top" | "bottom" | "right"; align?: "start" | "end" }) {
  const { logout } = useAuth();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent side={side} align={align} className="w-64">
        <DropdownMenuLabel className="flex items-center gap-2.5 py-2">
          <Avatar user={user} />
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-foreground">{user.full_name || user.email}</div>
            <div className="truncate text-xs font-normal">{user.email} · <span className="capitalize">{user.role}</span></div>
          </div>
        </DropdownMenuLabel>
        <div className="px-2 pb-2"><ThemeChoice /></div>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/settings"><SETTINGS_ITEM.icon /> Settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem onClick={logout}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// Phone tab bar: what customers do most. Everything else is under More.
const TABS = ["/", "/invoices", "/documents", "/editor"];

function BottomTabs({ onMore, moreActive }: { onMore: () => void; moreActive: boolean }) {
  const pathname = usePathname();
  const items = TABS.map((href) => NAV.find((n) => n.href === href)!);
  return (
    <nav
      aria-label="Main"
      className="safe-bottom fixed inset-x-0 bottom-0 z-30 border-t border-border/70 bg-card/80 backdrop-blur-xl backdrop-saturate-150 md:hidden"
    >
      <ul className="mx-auto grid max-w-lg grid-cols-5">
        {items.map((item) => {
          const active = isActive(pathname, item.href) && !moreActive;
          const Icon = item.icon;
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn("flex h-[52px] flex-col items-center justify-center gap-0.5 text-[10.5px] font-medium tracking-[0.01em] transition-colors active:opacity-60", active ? "text-primary" : "text-muted-foreground")}
              >
                <Icon className="h-6 w-6" strokeWidth={active ? 2.3 : 1.8} aria-hidden />
                {item.short}
              </Link>
            </li>
          );
        })}
        <li>
          <button
            type="button"
            onClick={onMore}
            aria-haspopup="dialog"
            className={cn("flex h-[52px] w-full flex-col items-center justify-center gap-0.5 text-[10.5px] font-medium tracking-[0.01em] transition-colors active:opacity-60", moreActive ? "text-primary" : "text-muted-foreground")}
          >
            <MoreHorizontal className="h-6 w-6" strokeWidth={moreActive ? 2.3 : 1.8} aria-hidden />
            More
          </button>
        </li>
      </ul>
    </nav>
  );
}

function MoreSheet({ open, onOpenChange, user }: { open: boolean; onOpenChange: (o: boolean) => void; user: User }) {
  const pathname = usePathname();
  const { logout } = useAuth();
  const extra = NAV.filter((n) => !TABS.includes(n.href));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="gap-3">
        <DialogTitle className="sr-only">More</DialogTitle>
        <div className="flex items-center gap-3 rounded-xl bg-muted/60 p-3">
          <Avatar user={user} className="h-10 w-10 text-sm" />
          <div className="min-w-0">
            <div className="truncate font-semibold">{user.full_name || user.email}</div>
            <div className="truncate text-xs text-muted-foreground">{user.email} · <span className="capitalize">{user.role}</span></div>
          </div>
        </div>
        <ul className="divide-y overflow-hidden rounded-xl border bg-card">
          {extra.map((item) => {
            const Icon = item.icon;
            const active = isActive(pathname, item.href);
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  onClick={() => onOpenChange(false)}
                  aria-current={active ? "page" : undefined}
                  className={cn("flex min-h-12 items-center gap-3 px-3.5 text-[16px] active:bg-muted", active && "font-semibold text-primary")}
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary"><Icon className="h-[18px] w-[18px]" aria-hidden /></span>
                  <span className="flex-1">{item.label}</span>
                  <ChevronRight className="h-4 w-4 text-muted-foreground/60" aria-hidden />
                </Link>
              </li>
            );
          })}
        </ul>
        <ThemeChoice />
        <button type="button" onClick={logout} className="flex h-12 items-center justify-center gap-2 rounded-xl border bg-card text-[16px] font-medium text-destructive active:bg-destructive/5">
          <LogOut className="h-4 w-4" /> Sign out
        </button>
      </DialogContent>
    </Dialog>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const pathname = usePathname();
  const [moreOpen, setMoreOpen] = useState(false);

  useEffect(() => setMoreOpen(false), [pathname]);

  if (loading || !user) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner className="h-6 w-6" />
      </div>
    );
  }

  const moreActive = !TABS.some((t) => isActive(pathname, t));

  return (
    <div className="min-h-dvh">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col bg-sidebar lg:flex">
        <div className="px-6 pb-6 pt-5"><Brand /></div>
        <SidebarNav />
        <div className="mt-auto space-y-1 border-t border-sidebar-border p-3">
          <SidebarLink item={SETTINGS_ITEM} active={isActive(pathname, SETTINGS_ITEM.href)} />
          <AccountMenu
            user={user}
            side="top"
            align="start"
            trigger={
              <button type="button" className="flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-white/[0.05]">
                <Avatar user={user} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-sidebar-active">{user.full_name || user.email}</span>
                  <span className="block truncate text-xs capitalize text-sidebar-muted">{user.role}</span>
                </span>
                <MoreHorizontal className="h-4 w-4 text-sidebar-muted" />
              </button>
            }
          />
        </div>
      </aside>

      {/* Tablet rail */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[84px] flex-col items-center bg-sidebar py-4 md:flex lg:hidden">
        <div className="mb-5"><Brand compact /></div>
        <RailNav />
        <div className="mt-auto">
          <AccountMenu user={user} side="right" align="end" trigger={<button type="button" aria-label="Account" className="rounded-full p-1 hover:bg-white/10"><Avatar user={user} /></button>} />
        </div>
      </aside>

      {/* Phone top bar */}
      <header className="safe-top sticky top-0 z-20 border-b border-border/70 bg-background/80 backdrop-blur-xl backdrop-saturate-150 md:hidden">
        <div className="flex h-12 items-center justify-between pl-4 pr-1.5">
          <Link href="/" className="flex h-11 items-center gap-2" aria-label="DocuFlow home">
            <BrandMark className="h-7 w-7" />
            <span className="text-[17px] font-semibold tracking-[-0.01em]">DocuFlow</span>
          </Link>
          <AccountMenu user={user} trigger={<button type="button" aria-label="Account" className="flex h-11 w-11 items-center justify-center rounded-full active:opacity-60"><Avatar user={user} /></button>} />
        </div>
      </header>

      <div className="md:pl-[84px] lg:pl-64">
        <main className="mx-auto w-full min-w-0 px-4 pb-[calc(env(safe-area-inset-bottom)+6rem)] pt-4 sm:px-6 md:pb-10 md:pt-8 lg:px-10">{children}</main>
      </div>

      <BottomTabs onMore={() => setMoreOpen(true)} moreActive={moreActive} />
      <MoreSheet open={moreOpen} onOpenChange={setMoreOpen} user={user} />
    </div>
  );
}
