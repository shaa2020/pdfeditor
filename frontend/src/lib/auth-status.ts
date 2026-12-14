"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export interface AuthStatus {
  has_users: boolean;
  registration_open: boolean;
  email_enabled: boolean;
}

/** Whether sign-up is open and email works; `error` is set when the server can't be reached. */
export function useAuthStatus() {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<AuthStatus>("/auth/status").then(setStatus)
      .catch(() => setError("The server is not reachable. Make sure the backend is running."));
  }, []);
  return { status, error };
}

/** A `next` path from the URL that stays on this site. */
export function safeNextPath(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}
