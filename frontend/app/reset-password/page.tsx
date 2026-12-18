"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import AuthFrame from "@/components/AuthFrame";

function ResetForm() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";
  const welcome = params.get("welcome") === "1";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError(new Error("The two passwords are not the same."));
      return;
    }
    try {
      await api("/auth/reset-password", { method: "POST", json: { token, new_password: password } });
      setDone(true);
    } catch (err) {
      setError(err);
    }
  }

  return (
    <form className="card auth-card" onSubmit={submit}>
      <h2>{welcome ? "Choose your password" : "Choose a new password"}</h2>
      {welcome && !done && <p className="muted">IT has created your PartsDesk account. Choose a password to start using it.</p>}
      {done ? <p>{welcome ? "Your password is set. You can log in now." : "Password changed. All your devices were logged out."}</p> : (
        <>
          <ErrorBox error={error} />
          <label>New password
            <input type="password" autoComplete="new-password" required minLength={12} maxLength={128}
                   value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <label>New password again
            <input type="password" autoComplete="new-password" required value={confirm}
                   onChange={(e) => setConfirm(e.target.value)} />
          </label>
          <button className="button primary">Change password</button>
        </>
      )}
      <div className="auth-links"><Link href="/login">Go to log in</Link></div>
    </form>
  );
}

export default function ResetPasswordPage() {
  return <AuthFrame><Suspense fallback={<Spinner />}><ResetForm /></Suspense></AuthFrame>;
}
