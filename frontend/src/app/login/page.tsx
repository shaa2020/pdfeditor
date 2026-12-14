"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { AuthHeading, AuthShell } from "@/components/auth-shell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";
import { safeNextPath, useAuthStatus } from "@/lib/auth-status";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, refresh } = useAuth();
  const { status, error: statusError } = useAuthStatus();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = safeNextPath(params.get("next"));
  const resetDone = params.get("reset") === "1";

  useEffect(() => {
    if (status && !status.has_users) router.replace("/signup");
  }, [status, router]);

  useEffect(() => {
    if (user) router.replace(next);
  }, [user, router, next]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/login", { email, password });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="w-full max-w-sm">
      <AuthHeading title="Sign in">Use your email and password.</AuthHeading>
      <form onSubmit={submit} className="space-y-4">
        {resetDone && !error && (
          <p className="rounded-lg border border-success/30 bg-success/5 p-4 text-sm" role="status">
            Your password was changed. Sign in with the new one.
          </p>
        )}
        {(error || statusError) && <ErrorBox message={(error || statusError)!} />}
        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </div>
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between">
            <Label htmlFor="password">Password</Label>
            <Link href="/forgot-password" className="tap text-sm text-primary hover:underline">Forgot password?</Link>
          </div>
          <Input id="password" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </div>
        <Button type="submit" size="lg" className="w-full" loading={busy}>Sign in</Button>
        {status?.registration_open && (
          <p className="text-center text-sm text-muted-foreground">
            New to DocuFlow? <Link href="/signup" className="tap font-medium text-primary hover:underline">Create an account</Link>
          </p>
        )}
      </form>
    </div>
  );
}

export default function LoginPage() {
  return (
    <AuthShell>
      <LoginForm />
    </AuthShell>
  );
}
