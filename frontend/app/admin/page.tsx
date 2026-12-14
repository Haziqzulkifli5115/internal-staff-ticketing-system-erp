"use client";

import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { ROLE_LABEL, useAuth } from "@/lib/auth";
import { Department, formatTime } from "@/lib/types";

interface AdminUser {
  id: string; email: string; full_name: string; role: string; department_code: string;
  is_active: boolean; email_verified: boolean; locked: boolean; last_login_at: string | null;
}
interface Summary { department: string; status: string; tickets: number }

export default function AdminPage() {
  const { user } = useAuth();
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [summary, setSummary] = useState<Summary[]>([]);
  const [search, setSearch] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    const q = search.trim() ? `&search=${encodeURIComponent(search.trim())}` : "";
    api<AdminUser[]>(`/admin/users?limit=200${q}`).then(setUsers).catch(setError);
  }, [search]);

  useEffect(() => {
    if (user?.role !== "admin") return;
    load();
    api<Department[]>("/auth/departments").then(setDepartments).catch(() => {});
    api<Summary[]>("/admin/ticket-summary").then(setSummary).catch(() => {});
  }, [user, load]);

  if (user && user.role !== "admin") return <Shell title="Users and roles"><ErrorBox error={new Error("Only the system admin can open this page.")} /></Shell>;

  const change = (id: string, body: Record<string, unknown>) =>
    api(`/admin/users/${id}`, { method: "PATCH", json: body }).then(load).catch(setError);

  return (
    <Shell title="Users and roles">
      <form className="row" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <input placeholder="Search name or e-mail" maxLength={100} value={search} onChange={(e) => setSearch(e.target.value)} />
        <button className="button">Search</button>
      </form>
      <ErrorBox error={error} />
      {!users ? <Spinner /> : (
        <table className="table">
          <thead><tr><th>Name</th><th>Role</th><th>Department</th><th>State</th><th>Last login</th><th></th></tr></thead>
          <tbody>
            {users.map((u) => (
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
                  {u.id !== user?.id && (
                    <button className="link-button" onClick={() => change(u.id, { is_active: !u.is_active })}>
                      {u.is_active ? "Deactivate" : "Reactivate"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <h2>Tickets per department (counts only)</h2>
      <table className="table compact">
        <thead><tr><th>Department</th><th>Status</th><th>Tickets</th></tr></thead>
        <tbody>{summary.map((s, i) => <tr key={i}><td>{s.department}</td><td>{s.status}</td><td>{s.tickets}</td></tr>)}</tbody>
      </table>
    </Shell>
  );
}
