"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, refreshSession, Session, setAccessToken, User, whenLoggedOut } from "./api";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: (everywhere?: boolean) => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    whenLoggedOut(() => {
      setAccessToken(null);
      setUser(null);
    });
    // Still logged in from before? The refresh cookie says so.
    refreshSession().then((session) => {
      setUser(session?.user ?? null);
      setLoading(false);
    });
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const session = await api<Session>("/auth/login", { method: "POST", json: { email, password } });
    setAccessToken(session.access_token);
    setUser(session.user);
  }, []);

  const logout = useCallback(async (everywhere = false) => {
    try {
      await api(`/auth/logout${everywhere ? "?everywhere=true" : ""}`, { method: "POST", retry: false });
    } catch {
      // already logged out on the server
    }
    setAccessToken(null);
    setUser(null);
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
export const ROLE_LABEL: Record<string, string> = {
  staff: "Staff",
  engineer: "Engineer",
  dept_rep: "Department Rep",
  dept_head: "Department Head",
  management: "Management",
  admin: "System Admin",
};
