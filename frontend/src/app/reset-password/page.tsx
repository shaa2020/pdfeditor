"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { AuthHeading, AuthShell } from "@/components/auth-shell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";

function ResetForm() {
  const router = useRouter();
  const token = useSearchParams().get("token") || "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!token) {
    return (
      <div className="w-full max-w-sm">
        <AuthHeading title="This link is incomplete">Open the link from the email again, or ask for a new one.</AuthHeading>
        <Button asChild size="lg" className="w-full"><Link href="/forgot-password">Ask for a new link</Link></Button>
      </div>
    );
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords are different.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/password/reset", { token, password });
      router.replace("/login?reset=1");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The password could not be changed");
      setBusy(false);
    }
  };

  return (
    <div className="w-full max-w-sm">
      <AuthHeading title="Choose a new password">You’ll be signed out on every device, then you can sign in with the new password.</AuthHeading>
      <form onSubmit={submit} className="space-y-4">
        {error && (
          <div className="space-y-2">
            <ErrorBox message={error} />
            {error.includes("expired") && <Link href="/forgot-password" className="text-sm text-primary hover:underline">Ask for a new link</Link>}
          </div>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="password">New password</Label>
          <Input id="password" type="password" required minLength={10} autoFocus value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          <p className="text-xs text-muted-foreground">At least 10 characters, with letters and numbers.</p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="confirm">Repeat the new password</Label>
          <Input id="confirm" type="password" required minLength={10} value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
        </div>
        <Button type="submit" size="lg" className="w-full" loading={busy}>Change password</Button>
      </form>
    </div>
  );
}

export default function ResetPasswordPage() {
  return (
    <AuthShell>
      <ResetForm />
    </AuthShell>
  );
}
