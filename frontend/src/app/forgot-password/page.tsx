"use client";
import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { AuthHeading, AuthShell } from "@/components/auth-shell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";

function ForgotForm() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ message: string }>("/auth/password/forgot", { email });
      setSent(r.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The request could not be sent");
    } finally {
      setBusy(false);
    }
  };

  if (sent) {
    return (
      <div className="w-full max-w-sm">
        <AuthHeading title="Check your email">{sent} The link works once, for one hour.</AuthHeading>
        <p className="mb-6 text-sm text-muted-foreground">No email after a few minutes? Check your spam folder, or ask your administrator to set a new password for you.</p>
        <Button asChild size="lg" variant="outline" className="w-full"><Link href="/login">Back to sign in</Link></Button>
      </div>
    );
  }

  return (
    <div className="w-full max-w-sm">
      <AuthHeading title="Reset your password">Enter the email you sign in with. We’ll send you a link to choose a new password.</AuthHeading>
      <form onSubmit={submit} className="space-y-4">
        {error && <ErrorBox message={error} />}
        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </div>
        <Button type="submit" size="lg" className="w-full" loading={busy}>Send reset link</Button>
        <p className="text-center text-sm">
          <Link href="/login" className="tap text-primary hover:underline">Back to sign in</Link>
        </p>
      </form>
    </div>
  );
}

export default function ForgotPasswordPage() {
  return (
    <AuthShell>
      <ForgotForm />
    </AuthShell>
  );
}
