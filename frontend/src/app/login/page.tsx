"use client";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { BrandMark } from "@/components/layout/sidebar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, refresh } = useAuth();
  const [status, setStatus] = useState<{ has_users: boolean; registration_open: boolean } | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = params.get("next") || "/";
  const safeNext = next.startsWith("/") && !next.startsWith("//") ? next : "/";

  useEffect(() => {
    api.get<{ has_users: boolean; registration_open: boolean }>("/auth/status").then((s) => {
      setStatus(s);
      if (!s.has_users) setMode("register");
    }).catch(() => setError("The server is not reachable. Make sure the backend is running."));
  }, []);

  useEffect(() => {
    if (user) router.replace(safeNext);
  }, [user, router, safeNext]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await api.post("/auth/login", { email, password });
      else await api.post("/auth/register", { email, password, full_name: fullName });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="w-full max-w-sm">
      <div className="mb-7">
        <h1 className="text-[28px] font-bold leading-tight tracking-[-0.025em]">{mode === "login" ? "Sign in" : status?.has_users ? "Create an account" : "Set up DocuFlow"}</h1>
        <p className="mt-1.5 text-[15px] text-muted-foreground">
          {mode === "login" ? "Use your work email and password." : status?.has_users ? "You’ll get editor access once an admin approves you." : "This first account becomes the administrator."}
        </p>
      </div>
      <div>
        <form onSubmit={submit} className="space-y-4">
          {error && <ErrorBox message={error} />}
          {mode === "register" && (
            <div className="space-y-1.5">
              <Label htmlFor="name">Full name</Label>
              <Input id="name" value={fullName} onChange={(e) => setFullName(e.target.value)} autoComplete="name" />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <Input id="password" type="password" required minLength={mode === "register" ? 10 : 1} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} />
            {mode === "register" && <p className="text-xs text-muted-foreground">At least 10 characters, including letters and numbers.</p>}
          </div>
          <Button type="submit" size="lg" className="w-full" loading={busy}>
            {mode === "login" ? "Sign in" : "Create account"}
          </Button>
          {status?.registration_open && status.has_users && (
            <button type="button" className="w-full text-center text-sm text-primary hover:underline" onClick={() => setMode(mode === "login" ? "register" : "login")}>
              {mode === "login" ? "Create an account" : "I already have an account"}
            </button>
          )}
        </form>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <div className="grid min-h-dvh grid-rows-[auto_1fr] lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:grid-rows-1">
      <aside className="relative flex flex-col overflow-hidden bg-sidebar px-6 py-6 text-white sm:px-10 lg:px-14 lg:py-12">
        <div className="flex items-center gap-2.5">
          <BrandMark />
          <span className="text-[17px] font-bold tracking-[-0.01em]">DocuFlow</span>
        </div>
        <div className="hidden flex-1 flex-col justify-center lg:flex">
          <h2 className="max-w-[16ch] text-[44px] font-bold leading-[1.05] tracking-[-0.035em]">Fix an invoice without retyping it.</h2>
          <p className="mt-4 max-w-[46ch] text-[16px] leading-relaxed text-sidebar-foreground">
            Change names, amounts and dates in your PDFs, one at a time or hundreds at once. You approve every edit, and the original is always kept.
          </p>
          <InvoiceSketch />
        </div>
        <p className="hidden text-xs text-sidebar-muted lg:block">Internal tool. Access is limited to your organisation.</p>
      </aside>
      <main className="flex items-start justify-center px-6 py-10 sm:items-center sm:px-10">
        <Suspense>
          <LoginForm />
        </Suspense>
      </main>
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
