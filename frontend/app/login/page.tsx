"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import AuthFrame from "@/components/AuthFrame";
import { Logo } from "@/components/icons";
import { ErrorBox, Spinner } from "@/components/ui";
import { canOpen, homeFor, lastUserId, rememberUser, useAuth } from "@/lib/auth";

function LoginForm() {
  const { user, login } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const next = params.get("next");

  useEffect(() => {
    if (!user) return;
    const previous = lastUserId();
    const samePerson = previous === null || previous === user.id;
    const safe = !!next && next.startsWith("/") && !next.startsWith("//");
    rememberUser(user);
    router.replace(safe && samePerson && canOpen(next, user) ? next : homeFor(user));
  }, [user, router, next]);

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
    <form className="auth-card" onSubmit={submit}>
      <div className="brand big"><span className="brand-mark"><Logo size={22} /></span> PartsDesk</div>
      <h2>Log in</h2>
      <p className="muted">Use your Tekmotif company e-mail.</p>
      <ErrorBox error={error} />
      <label>Company e-mail
        <input type="email" autoComplete="username" required maxLength={254} value={email}
               placeholder="name@tekmotif.test" onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>Password
        <input type="password" autoComplete="current-password" required maxLength={128} value={password}
               onChange={(e) => setPassword(e.target.value)} />
      </label>
      <button className="button primary full" disabled={busy}>{busy ? "Logging in..." : "Log in"}</button>
      <div className="auth-links">
        <Link href="/forgot-password">Forgot password?</Link>
      </div>
      <p className="hint">No account yet? Accounts are created by the IT department. Ask IT to add you.</p>
    </form>
  );
}

export default function LoginPage() {
  return <AuthFrame><Suspense fallback={<Spinner />}><LoginForm /></Suspense></AuthFrame>;
}
