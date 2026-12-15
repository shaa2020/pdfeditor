"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
  can: (role: "viewer" | "editor" | "admin") => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const LEVEL = { viewer: 0, editor: 1, admin: 2 } as const;
/** Pages anyone can open without signing in. */
const PUBLIC_PATHS = ["/login", "/signup", "/forgot-password", "/reset-password", "/pay", "/verify"];
const isPublic = (path: string) => PUBLIC_PATHS.some((p) => path === p || path.startsWith(`${p}/`));

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();
  const pathname = usePathname();

  const refresh = useCallback(async () => {
    try {
      // Always answers 200, so signed-out visitors on /login see no error in the console.
      setUser((await api.get<{ user: User | null }>("/auth/session")).user);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      if (!isPublic(window.location.pathname)) router.replace(`/login?next=${encodeURIComponent(window.location.pathname)}`);
    };
    window.addEventListener("auth:expired", onExpired);
    return () => window.removeEventListener("auth:expired", onExpired);
  }, [router]);

  useEffect(() => {
    if (!loading && !user && !isPublic(pathname)) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [loading, user, pathname, router]);

  const logout = useCallback(async () => {
    await api.post("/auth/logout").catch(() => undefined);
    setUser(null);
    router.replace("/login");
  }, [router]);

  const can = useCallback((role: keyof typeof LEVEL) => !!user && LEVEL[user.role] >= LEVEL[role], [user]);

  return <AuthContext.Provider value={{ user, loading, refresh, logout, can }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
