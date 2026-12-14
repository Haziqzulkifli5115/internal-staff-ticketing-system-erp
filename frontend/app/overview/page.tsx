"use client";

import { useEffect, useMemo, useState } from "react";
import Shell from "@/components/Shell";
import TicketTable from "@/components/TicketTable";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { Ticket, isOverdue } from "@/lib/types";

/** Management sees every department; a department head sees their own. */
export default function OverviewPage() {
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api<Ticket[]>("/tickets?scope=all&limit=200").then(setTickets).catch(setError);
  }, []);

  const stats = useMemo(() => {
    const all = tickets ?? [];
    const byDept = new Map<string, { open: number; overdue: number; ai: number; total: number }>();
    for (const t of all) {
      const key = t.department_name ?? "Not sorted yet";
      const row = byDept.get(key) ?? { open: 0, overdue: 0, ai: 0, total: 0 };
      row.total += 1;
      if (["escalated", "in_progress", "waiting_on_requester"].includes(t.status)) row.open += 1;
      if (isOverdue(t)) row.overdue += 1;
      if (t.status === "ai_answered" || (t.status === "resolved" && t.answer_accepted && t.ai_confidence !== null)) row.ai += 1;
      byDept.set(key, row);
    }
    const answeredByAi = all.filter((t) => t.status === "ai_answered" || (t.answer_accepted && t.ai_confidence !== null)).length;
    return { byDept: [...byDept.entries()].sort(), total: all.length, answeredByAi,
             overdue: all.filter(isOverdue), open: all.filter((t) => ["escalated", "in_progress"].includes(t.status)).length };
  }, [tickets]);

  return (
    <Shell title="Overview">
      <ErrorBox error={error} />
      {!tickets ? <Spinner /> : (
        <>
          <div className="stats">
            <div className="stat"><div className="stat-value">{stats.total}</div><div className="stat-label">tickets (latest 200)</div></div>
            <div className="stat"><div className="stat-value">{stats.total ? Math.round((100 * stats.answeredByAi) / stats.total) : 0}%</div><div className="stat-label">answered by the AI</div></div>
            <div className="stat"><div className="stat-value">{stats.open}</div><div className="stat-label">with departments now</div></div>
            <div className={stats.overdue.length ? "stat danger" : "stat"}><div className="stat-value">{stats.overdue.length}</div><div className="stat-label">past their deadline</div></div>
          </div>
          <table className="table compact">
            <thead><tr><th>Department</th><th>Total</th><th>Open</th><th>Late</th><th>Answered by AI</th></tr></thead>
            <tbody>
              {stats.byDept.map(([name, r]) => (
                <tr key={name}><td>{name}</td><td>{r.total}</td><td>{r.open}</td>
                  <td className={r.overdue ? "text-danger" : undefined}>{r.overdue}</td><td>{r.ai}</td></tr>
              ))}
            </tbody>
          </table>
          <h2>Past their deadline</h2>
          <TicketTable tickets={stats.overdue} showRequester />
        </>
      )}
    </Shell>
  );
}
