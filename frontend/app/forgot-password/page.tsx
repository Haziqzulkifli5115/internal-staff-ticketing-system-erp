"use client";

import Link from "next/link";
import { useState } from "react";
import { ErrorBox } from "@/components/ui";
import { api } from "@/lib/api";
import AuthFrame from "@/components/AuthFrame";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const resp = await api<{ message: string }>("/auth/forgot-password", { method: "POST", json: { email } });
      setMessage(resp.message);
    } catch (err) {
      setError(err);
    }
  }

  return (
    <AuthFrame>
      <form className="card auth-card" onSubmit={submit}>
        <h2>Reset your password</h2>
        {!message && <p className="muted">For security, IT checks every reset request. Once approved, the reset link is e-mailed to you.</p>}
        {message ? <p>{message}</p> : (
          <>
            <ErrorBox error={error} />
            <label>Company e-mail
              <input type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
            <button className="button primary">Send reset link</button>
          </>
        )}
        <div className="auth-links"><Link href="/login">Back to log in</Link></div>
      </form>
    </AuthFrame>
  );
}
