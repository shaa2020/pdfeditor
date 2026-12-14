"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { AuthHeading, AuthShell } from "@/components/auth-shell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/common";
import { useAuthStatus } from "@/lib/auth-status";

function SignupForm() {
  const router = useRouter();
  const { user, refresh } = useAuth();
  const { status, error: statusError } = useAuthStatus();
  const [fullName, setFullName] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user) router.replace("/");
  }, [user, router]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/register", { email, password, full_name: fullName, workspace_name: workspace });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The account could not be created");
    } finally {
      setBusy(false);
    }
  };

  if (status && !status.registration_open) {
    return (
      <div className="w-full max-w-sm">
        <AuthHeading title="Sign-up is closed">
          New accounts are created by an administrator. Ask yours to add you under Settings, Users.
        </AuthHeading>
        <Button asChild size="lg" className="w-full"><Link href="/login">Go to sign in</Link></Button>
      </div>
    );
  }

  const firstRun = status ? !status.has_users : false;
  return (
    <div className="w-full max-w-sm">
      <AuthHeading title={firstRun ? "Set up DocuFlow" : "Create your account"}>
        {firstRun ? "This first account becomes the administrator." : "You get your own private workspace and are its administrator."}
      </AuthHeading>
      <form onSubmit={submit} className="space-y-4">
        {(error || statusError) && <ErrorBox message={(error || statusError)!} />}
        <div className="space-y-1.5">
          <Label htmlFor="name">Your name</Label>
          <Input id="name" required value={fullName} onChange={(e) => setFullName(e.target.value)} autoComplete="name" />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="workspace">Business name</Label>
          <Input id="workspace" value={workspace} onChange={(e) => setWorkspace(e.target.value)} autoComplete="organization" maxLength={200} />
          <p className="text-xs text-muted-foreground">Names your workspace. You can leave it empty.</p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="password">Password</Label>
          <Input id="password" type="password" required minLength={10} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          <p className="text-xs text-muted-foreground">At least 10 characters, with letters and numbers.</p>
        </div>
        <Button type="submit" size="lg" className="w-full" loading={busy}>Create account</Button>
        {!firstRun && (
          <p className="text-center text-sm text-muted-foreground">
            Already have an account? <Link href="/login" className="tap font-medium text-primary hover:underline">Sign in</Link>
          </p>
        )}
      </form>
    </div>
  );
}

export default function SignupPage() {
  return (
    <AuthShell>
      <SignupForm />
    </AuthShell>
  );
}
