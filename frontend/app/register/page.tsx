"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorBox } from "@/components/ui";
import { api } from "@/lib/api";
import { Department } from "@/lib/types";
import AuthFrame from "@/components/AuthFrame";

export default function RegisterPage() {
  const [departments, setDepartments] = useState<Department[]>([]);
  const [form, setForm] = useState({ email: "", full_name: "", password: "", confirm: "", department_code: "" });
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Department[]>("/auth/departments").then(setDepartments).catch(setError);
  }, []);

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [key]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (form.password !== form.confirm) {
      setError(new Error("The two passwords are not the same."));
      return;
    }
    setBusy(true);
    try {
      const { confirm: _confirm, ...body } = form;
      const resp = await api<{ message: string }>("/auth/register", { method: "POST", json: body });
      setDone(resp.message);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <AuthFrame>
        <div className="card auth-card">
          <h2>Check your inbox</h2>
          <p>{done}</p>
          <p className="muted">The confirmation link works once and expires in 24 hours.</p>
          <Link href="/login">Back to log in</Link>
        </div>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame>
      <form className="card auth-card" onSubmit={submit}>
        <h2>Create your account</h2>
        <ErrorBox error={error} />
        <label>Full name
          <input required minLength={2} maxLength={100} value={form.full_name} onChange={set("full_name")} />
        </label>
        <label>Company e-mail
          <input type="email" required maxLength={254} placeholder="name@tekmotif.test" value={form.email}
                 onChange={set("email")} />
        </label>
        <label>Department
          <select required value={form.department_code} onChange={set("department_code")}>
            <option value="">Choose...</option>
            {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </label>
        <label>Password
          <input type="password" autoComplete="new-password" required minLength={12} maxLength={128}
                 value={form.password} onChange={set("password")} />
        </label>
        <p className="hint">At least 12 characters. Not your name or e-mail, and not a common password.</p>
        <label>Password again
          <input type="password" autoComplete="new-password" required value={form.confirm} onChange={set("confirm")} />
        </label>
        <button className="button primary" disabled={busy}>{busy ? "Creating..." : "Create account"}</button>
        <div className="auth-links"><Link href="/login">I already have an account</Link></div>
      </form>
    </AuthFrame>
  );
}
