"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { ROLE_LABEL, useAuth } from "@/lib/auth";
import { Department, formatTime } from "@/lib/types";

interface AdminUser {
  id: string; email: string; full_name: string; role: string; department_code: string;
  is_active: boolean; email_verified: boolean; locked: boolean; last_login_at: string | null;
}
interface UserPage { users: AdminUser[]; total: number; limit: number; offset: number }
interface Summary { department: string; status: string; tickets: number }

const PAGE_SIZES = [10, 20, 50];

function pageNumbers(current: number, last: number): (number | "gap")[] {
  const wanted = new Set([1, last, current - 1, current, current + 1].filter((n) => n >= 1 && n <= last));
  const sorted = [...wanted].sort((a, b) => a - b);
  const out: (number | "gap")[] = [];
  sorted.forEach((n, i) => {
    if (i > 0 && n - sorted[i - 1] > 1) out.push("gap");
    out.push(n);
  });
  return out;
}

function DeactivateDialog({ person, onCancel, onDone }: {
  person: AdminUser;
  onCancel: () => void;
  onDone: () => void;
}) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const field = useRef<HTMLInputElement>(null);

  useEffect(() => {
    field.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onCancel(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onCancel, busy]);

  async function confirm(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api(`/admin/users/${person.id}/deactivate`, { method: "POST", json: { password } });
      onDone();
    } catch (err) {
      setError(err);
      setPassword("");
      setBusy(false);
      field.current?.focus();
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onCancel(); }}>
      <form className="modal" role="dialog" aria-modal="true" aria-labelledby="deactivate-title" onSubmit={confirm}>
        <h3 id="deactivate-title">Deactivate {person.full_name}?</h3>
        <p className="muted">
          {person.email} will be logged out everywhere and cannot log in until an admin reactivates the account.
          Their tickets and documents stay.
        </p>
        <ErrorBox error={error} />
        <label>Your admin password, to confirm
          <input ref={field} type="password" autoComplete="current-password" required maxLength={128}
                 value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <div className="modal-actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="button danger" disabled={busy || password.length === 0}>
            {busy ? "Checking..." : "Deactivate"}
          </button>
        </div>
      </form>
    </div>
  );
}

export default function AdminPage() {
  const { user } = useAuth();
  const [page, setPage] = useState<UserPage | null>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [summary, setSummary] = useState<Summary[]>([]);
  const [searchBox, setSearchBox] = useState("");
  const [search, setSearch] = useState("");
  const [pageSize, setPageSize] = useState(20);
  const [pageNo, setPageNo] = useState(1);
  const [toDeactivate, setToDeactivate] = useState<AdminUser | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    const q = new URLSearchParams({ limit: String(pageSize), offset: String((pageNo - 1) * pageSize) });
    if (search) q.set("search", search);
    api<UserPage>(`/admin/users?${q}`).then((p) => {
      const last = Math.max(1, Math.ceil(p.total / pageSize));
      if (pageNo > last) setPageNo(last);
      else setPage(p);
    }).catch(setError);
  }, [search, pageSize, pageNo]);

  useEffect(() => {
    if (user?.role !== "admin") return;
    load();
  }, [user, load]);

  useEffect(() => {
    if (user?.role !== "admin") return;
    api<Department[]>("/auth/departments").then(setDepartments).catch(() => {});
    api<Summary[]>("/admin/ticket-summary").then(setSummary).catch(() => {});
  }, [user]);

  if (user && user.role !== "admin") return <Shell title="Users and roles"><ErrorBox error={new Error("Only the system admin can open this page.")} /></Shell>;

  const change = (id: string, body: Record<string, unknown>) => {
    setNotice("");
    return api(`/admin/users/${id}`, { method: "PATCH", json: body }).then(load).catch(setError);
  };

  const total = page?.total ?? 0;
  const lastPage = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (pageNo - 1) * pageSize + 1;
  const to = Math.min(pageNo * pageSize, total);

  return (
    <Shell title="Users and roles">
      <form className="row" onSubmit={(e) => { e.preventDefault(); setPageNo(1); setSearch(searchBox.trim()); }}>
        <input placeholder="Search name or e-mail" maxLength={100} value={searchBox} onChange={(e) => setSearchBox(e.target.value)} />
        <button className="button">Search</button>
        {search && <button type="button" className="button" onClick={() => { setSearchBox(""); setSearch(""); setPageNo(1); }}>Clear</button>}
      </form>
      <ErrorBox error={error} />
      {notice && <div className="alert alert-ok" role="status">{notice}</div>}
      {!page ? <Spinner /> : (
        <>
          <table className="table">
            <thead><tr><th>Name</th><th>Role</th><th>Department</th><th>State</th><th>Last login</th><th></th></tr></thead>
            <tbody>
              {page.users.length === 0 && (
                <tr><td colSpan={6} className="muted">{search ? `No one matches "${search}".` : "No users yet."}</td></tr>
              )}
              {page.users.map((u) => (
                <tr key={u.id} className={u.is_active ? undefined : "inactive"}>
                  <td><strong>{u.full_name}</strong><div className="muted small">{u.email}</div></td>
                  <td>
                    <select value={u.role} disabled={u.id === user?.id} onChange={(e) => change(u.id, { role: e.target.value })}>
                      {Object.entries(ROLE_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                    </select>
                  </td>
                  <td>
                    <select value={u.department_code} onChange={(e) => change(u.id, { department_code: e.target.value })}>
                      {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
                    </select>
                  </td>
                  <td className="small">
                    {u.is_active ? "active" : "deactivated"}{!u.email_verified && " · not confirmed"}
                    {u.locked && <> · <strong className="text-danger">locked</strong></>}
                  </td>
                  <td className="small">{formatTime(u.last_login_at)}</td>
                  <td className="actions-cell">
                    {u.locked && <button className="link-button" onClick={() => api(`/admin/users/${u.id}/unlock`, { method: "POST" }).then(load).catch(setError)}>Unlock</button>}
                    {u.id !== user?.id && (u.is_active
                      ? <button className="link-button text-danger" onClick={() => { setError(null); setToDeactivate(u); }}>Deactivate</button>
                      : <button className="link-button" onClick={() => change(u.id, { is_active: true })}>Reactivate</button>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <nav className="pager" aria-label="Pages">
            <span className="muted small">{total === 0 ? "0 users" : `${from}–${to} of ${total} users`}</span>
            <div className="pager-pages">
              <button className="button small" disabled={pageNo <= 1} onClick={() => setPageNo(pageNo - 1)}>Previous</button>
              {pageNumbers(pageNo, lastPage).map((n, i) => n === "gap"
                ? <span key={`gap-${i}`} className="muted">…</span>
                : <button key={n} className={n === pageNo ? "page-btn active" : "page-btn"} aria-current={n === pageNo ? "page" : undefined}
                          onClick={() => setPageNo(n)}>{n}</button>)}
              <button className="button small" disabled={pageNo >= lastPage} onClick={() => setPageNo(pageNo + 1)}>Next</button>
            </div>
            <label className="pager-size">Per page
              <select value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPageNo(1); }}>
                {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
          </nav>
        </>
      )}

      <h2>Tickets per department (counts only)</h2>
      <table className="table compact">
        <thead><tr><th>Department</th><th>Status</th><th>Tickets</th></tr></thead>
        <tbody>{summary.map((s, i) => <tr key={i}><td>{s.department}</td><td>{s.status}</td><td>{s.tickets}</td></tr>)}</tbody>
      </table>

      {toDeactivate && (
        <DeactivateDialog person={toDeactivate} onCancel={() => setToDeactivate(null)}
                          onDone={() => { setNotice(`${toDeactivate.full_name} was deactivated.`); setToDeactivate(null); load(); }} />
      )}
    </Shell>
  );
}
