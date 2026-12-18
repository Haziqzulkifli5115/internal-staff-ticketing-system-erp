"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, refreshSession, Session, setAccessToken, User, whenLoggedOut } from "./api";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<User>;
  logout: (everywhere?: boolean) => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

const LAST_USER = "partsdesk-last-user";
const KEEP_ON_LOGOUT = ["partsdesk-theme"];

export function rememberUser(user: User | null) {
  try {
    if (user) sessionStorage.setItem(LAST_USER, user.id);
  } catch {
  }
}

export function lastUserId(): string | null {
  try {
    return sessionStorage.getItem(LAST_USER);
  } catch {
    return null;
  }
}

function clearBrowserSession() {
  try {
    sessionStorage.clear();
  } catch {
  }
  try {
    for (const key of Object.keys(localStorage)) {
      if (!KEEP_ON_LOGOUT.includes(key)) localStorage.removeItem(key);
    }
  } catch {
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    whenLoggedOut(() => {
      setAccessToken(null);
      setUser(null);
    });
    refreshSession().then((session) => {
      setUser(session?.user ?? null);
      rememberUser(session?.user ?? null);
      setLoading(false);
    });
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const session = await api<Session>("/auth/login", { method: "POST", json: { email, password } });
    setAccessToken(session.access_token);
    setUser(session.user);
    return session.user;
  }, []);

  const logout = useCallback(async (everywhere = false) => {
    try {
      await api(`/auth/logout${everywhere ? "?everywhere=true" : ""}`, { method: "POST", retry: false });
    } catch {
    }
    setAccessToken(null);
    clearBrowserSession();
    window.location.replace("/login");
  }, []);

  const value = useMemo(() => ({ user, loading, login, logout }), [user, loading, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export const isDeptStaff = (user: User | null) => !!user && (user.role === "dept_rep" || user.role === "dept_head");

export const canReviewAccounts = (user: User | null) =>
  !!user && (user.role === "admin" || (user.department_code === "IT" && (user.role === "dept_rep" || user.role === "dept_head")));

export function homeFor(user: User): string {
  if (user.role === "admin") return "/admin";
  if (user.role === "management") return "/overview";
  if (isDeptStaff(user)) return "/queue";
  return "/tickets";
}

export function canOpen(path: string, user: User): boolean {
  const page = path.split(/[?#]/)[0];
  if (page === "/admin" || page.startsWith("/admin/")) return user.role === "admin";
  if (page === "/account-requests") return canReviewAccounts(user);
  if (user.role === "admin") return false;
  if (page === "/queue") return isDeptStaff(user);
  if (page === "/overview") return user.role === "management" || user.role === "dept_head";
  return page === "/tickets" || page.startsWith("/tickets/") || page === "/documents";
}

export const ROLE_LABEL: Record<string, string> = {
  staff: "Staff",
  engineer: "Engineer",
  dept_rep: "Department Rep",
  dept_head: "Department Head",
  management: "Management",
  admin: "System Admin",
};
