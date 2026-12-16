"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Logo } from "@/components/icons";
import { ErrorBox, Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

function LoginForm() {
  const { user, login } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  // Only go back to pages on this site (never to an address someone put in the link)
  const next = params.get("next");
  const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";

  useEffect(() => {
    if (user) router.replace(target);
  }, [user, router, target]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card auth-card" onSubmit={submit}>
      <div className="brand big"><span className="brand-mark"><Logo size={20} /></span> PartsDesk</div>
      <p className="muted">Tekmotif Auto Components internal help desk</p>
      <ErrorBox error={error} />
      <label>Company e-mail
        <input type="email" autoComplete="username" required maxLength={254} value={email}
               onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>Password
        <input type="password" autoComplete="current-password" required maxLength={128} value={password}
               onChange={(e) => setPassword(e.target.value)} />
      </label>
      <button className="button primary" disabled={busy}>{busy ? "Logging in..." : "Log in"}</button>
      <div className="auth-links">
        <Link href="/forgot-password">Forgot password?</Link>
        <Link href="/register">Create an account</Link>
      </div>
    </form>
  );
}

export default function LoginPage() {
  return <div className="center-page"><Suspense fallback={<Spinner />}><LoginForm /></Suspense></div>;
}
