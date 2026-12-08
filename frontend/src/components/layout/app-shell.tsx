"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { LogOut, Monitor, Moon, MoreHorizontal, Sun } from "lucide-react";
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

const TABS = ["/", "/documents", "/editor", "/bulk"];

function BottomTabs({ onMore, moreActive }: { onMore: () => void; moreActive: boolean }) {
  const pathname = usePathname();
  const items = TABS.map((href) => NAV.find((n) => n.href === href)!);
  return (
    <nav
      aria-label="Main"
      className="safe-bottom fixed inset-x-0 bottom-0 z-30 border-t bg-card/95 backdrop-blur-md md:hidden"
    >
      <ul className="mx-auto grid max-w-md grid-cols-5">
        {items.map((item) => {
          const active = isActive(pathname, item.href) && !moreActive;
          const Icon = item.icon;
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn("flex h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium", active ? "text-foreground" : "text-muted-foreground")}
              >
                <span className={cn("flex h-7 w-12 items-center justify-center rounded-full transition-colors", active && "bg-highlight text-highlight-foreground")}>
                  <Icon className="h-[19px] w-[19px]" />
                </span>
                {item.short}
              </Link>
            </li>
          );
        })}
        <li>
          <button
            type="button"
            onClick={onMore}
            className={cn("flex h-16 w-full flex-col items-center justify-center gap-1 text-[11px] font-medium", moreActive ? "text-foreground" : "text-muted-foreground")}
          >
            <span className={cn("flex h-7 w-12 items-center justify-center rounded-full", moreActive && "bg-highlight text-highlight-foreground")}>
              <MoreHorizontal className="h-[19px] w-[19px]" />
            </span>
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
        <ul className="grid grid-cols-3 gap-2">
          {extra.map((item) => {
            const Icon = item.icon;
            const active = isActive(pathname, item.href);
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  onClick={() => onOpenChange(false)}
                  className={cn(
                    "flex flex-col items-center gap-2 rounded-xl border p-3 text-center text-[13px] font-medium",
                    active ? "border-primary/40 bg-accent text-accent-foreground" : "hover:bg-muted",
                  )}
                >
                  <Icon className="h-5 w-5" />
                  {item.short}
                </Link>
              </li>
            );
          })}
        </ul>
        <ThemeChoice />
        <button type="button" onClick={logout} className="flex h-11 items-center justify-center gap-2 rounded-xl border text-sm font-medium text-destructive hover:bg-destructive/5">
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
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between bg-sidebar px-4 md:hidden">
        <Link href="/" className="flex items-center gap-2" aria-label="DocuFlow home">
          <BrandMark className="h-7 w-7" />
          <span className="text-[15px] font-bold text-white">DocuFlow</span>
        </Link>
        <AccountMenu user={user} trigger={<button type="button" aria-label="Account" className="rounded-full p-1"><Avatar user={user} /></button>} />
      </header>

      <div className="md:pl-[84px] lg:pl-64">
        <main className="mx-auto w-full px-4 pb-28 pt-5 sm:px-6 md:pb-10 md:pt-8 lg:px-10">{children}</main>
      </div>

      <BottomTabs onMore={() => setMoreOpen(true)} moreActive={moreActive} />
      <MoreSheet open={moreOpen} onOpenChange={setMoreOpen} user={user} />
    </div>
  );
}
