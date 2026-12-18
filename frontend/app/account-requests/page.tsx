"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Shell from "@/components/Shell";
import { Empty, ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { canReviewAccounts, ROLE_LABEL, useAuth } from "@/lib/auth";
import { Department, formatTime } from "@/lib/types";

interface AccountRequest {
  id: string;
  kind: "signup" | "password_reset";
  status: "pending" | "approved" | "rejected";
  requested_at: string;
  decided_at: string | null;
  decided_by_name: string | null;
  reason: string | null;
  user_id: string;
  full_name: string;
  email: string;
  department_name: string;
  email_verified: boolean;
}

const KIND_LABEL = { signup: "New account", password_reset: "Password reset" };

function AddPersonForm({ isAdmin }: { isAdmin: boolean }) {
  const [departments, setDepartments] = useState<Department[]>([]);
  const [form, setForm] = useState({ full_name: "", email: "", department_code: "", role: "staff" });
  const [error, setError] = useState<unknown>(null);
  const [added, setAdded] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Department[]>("/auth/departments").then(setDepartments).catch(() => {});
  }, []);

  const set = (key: keyof typeof form) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [key]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setAdded("");
    try {
      await api("/people", { method: "POST", json: { ...form, full_name: form.full_name.trim(), email: form.email.trim() } });
      setAdded(`${form.full_name.trim()} was added. They have been e-mailed a link to choose their password (valid for 3 days).`);
      setForm({ full_name: "", email: "", department_code: form.department_code, role: "staff" });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card form" onSubmit={submit}>
      <h3>Add a person</h3>
      <p className="hint">Check the person against the staff list first. IT never sees or sets the password: they choose it from the e-mail.</p>
      <ErrorBox error={error} />
      {added && <div className="alert alert-ok" role="status">{added}</div>}
      <div className="row">
        <label>Full name
          <input required minLength={2} maxLength={100} value={form.full_name} onChange={set("full_name")} />
        </label>
        <label>Company e-mail
          <input type="email" required maxLength={254} placeholder="name@tekmotif.test" value={form.email} onChange={set("email")} />
        </label>
      </div>
      <div className="row">
        <label>Department
          <select required value={form.department_code} onChange={set("department_code")}>
            <option value="">Choose...</option>
            {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </label>
        <label>Role
          <select value={form.role} onChange={set("role")}>
            {Object.entries(ROLE_LABEL).filter(([key]) => isAdmin || key !== "admin")
              .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
      </div>
      <div><button className="button primary" disabled={busy}>{busy ? "Adding..." : "Add and send invitation"}</button></div>
    </form>
  );
}

function DeclineDialog({ request, onCancel, onDone }: {
  request: AccountRequest;
  onCancel: () => void;
  onDone: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    field.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onCancel(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onCancel, busy]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api(`/account-requests/${request.id}/reject`, { method: "POST", json: { reason: reason.trim() } });
      onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onCancel(); }}>
      <form className="modal" role="dialog" aria-modal="true" aria-labelledby="decline-title" onSubmit={submit}>
        <h3 id="decline-title">Decline this {request.kind === "signup" ? "account" : "reset"}?</h3>
        <p className="muted">
          {request.full_name} ({request.email}) gets an e-mail with your reason.
          {request.kind === "signup" ? " The account stays switched off." : " Their password stays the same."}
        </p>
        <ErrorBox error={error} />
        <label>Reason
          <textarea ref={field} rows={3} required minLength={5} maxLength={500} value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="e.g. Not a Tekmotif employee, or please contact IT in person" />
        </label>
        <div className="modal-actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="button danger" disabled={busy || reason.trim().length < 5}>
            {busy ? "Declining..." : "Decline"}
          </button>
        </div>
      </form>
    </div>
  );
}

export default function AccountRequestsPage() {
  const { user } = useAuth();
  const [state, setState] = useState<"pending" | "decided">("pending");
  const [rows, setRows] = useState<AccountRequest[] | null>(null);
  const [declining, setDeclining] = useState<AccountRequest | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(() => {
    setRows(null);
    api<AccountRequest[]>(`/account-requests?state=${state}`).then(setRows).catch(setError);
  }, [state]);

  useEffect(() => {
    if (canReviewAccounts(user)) load();
  }, [user, load]);

  async function approve(r: AccountRequest) {
    setBusyId(r.id);
    setError(null);
    setNotice("");
    try {
      await api(`/account-requests/${r.id}/approve`, { method: "POST" });
      setNotice(r.kind === "signup"
        ? `${r.full_name}'s account is approved. They have been told by e-mail.`
        : `A reset link has been e-mailed to ${r.full_name}. It works once, for 1 hour.`);
      load();
    } catch (err) {
      setError(err);
    } finally {
      setBusyId(null);
    }
  }

  const closeDecline = useCallback(() => setDeclining(null), []);

  return (
    <Shell title="Accounts">
      <AddPersonForm isAdmin={user?.role === "admin"} />
      <h2>Password reset requests</h2>
      <p className="muted">
        Resets wait here until IT checks that they are genuine. Decline anything unusual, such as a reset the person
        did not ask for.
      </p>
      <div className="tabs">
        <button className={state === "pending" ? "tab active" : "tab"} onClick={() => setState("pending")}>
          Waiting{state === "pending" && rows ? ` (${rows.length})` : ""}
        </button>
        <button className={state === "decided" ? "tab active" : "tab"} onClick={() => setState("decided")}>Decided</button>
      </div>
      <ErrorBox error={error} />
      {notice && <div className="alert alert-ok" role="status">{notice}</div>}
      {!rows ? <Spinner /> : rows.length === 0 ? (
        <Empty>{state === "pending" ? "Nothing is waiting for approval." : "No decisions yet."}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Person</th><th>Department</th><th>Request</th><th>Asked</th>
              {state === "pending" ? <><th>E-mail</th><th></th></> : <><th>Decision</th><th>By</th></>}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td><strong>{r.full_name}</strong><div className="muted small">{r.email}</div></td>
                <td>{r.department_name}</td>
                <td>{KIND_LABEL[r.kind]}</td>
                <td className="small">{formatTime(r.requested_at)}</td>
                {state === "pending" ? (
                  <>
                    <td>
                      {r.email_verified
                        ? <span className="badge doc-approved">confirmed</span>
                        : <span className="badge doc-pending_approval">not confirmed yet</span>}
                    </td>
                    <td className="actions-cell">
                      {r.user_id === user?.id ? <span className="muted small">Another reviewer decides this</span> : (
                        <>
                          <button className="button small primary" disabled={busyId === r.id || (r.kind === "signup" && !r.email_verified)}
                                  title={r.kind === "signup" && !r.email_verified ? "Approve after they confirm their e-mail" : undefined}
                                  onClick={() => approve(r)}>
                            {r.kind === "signup" ? "Approve" : "Approve and send link"}
                          </button>{" "}
                          <button className="button small" disabled={busyId === r.id}
                                  onClick={() => { setNotice(""); setDeclining(r); }}>Decline</button>
                        </>
                      )}
                    </td>
                  </>
                ) : (
                  <>
                    <td>
                      <span className={r.status === "approved" ? "badge doc-approved" : "badge doc-rejected"}>{r.status}</span>
                      {r.reason && <div className="muted small">{r.reason}</div>}
                    </td>
                    <td className="small">{r.decided_by_name ?? "-"}<div className="muted">{formatTime(r.decided_at)}</div></td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {declining && (
        <DeclineDialog request={declining} onCancel={closeDecline}
                       onDone={() => { setNotice(`${declining.full_name}'s request was declined. They have been told by e-mail.`); setDeclining(null); load(); }} />
      )}
    </Shell>
  );
}
