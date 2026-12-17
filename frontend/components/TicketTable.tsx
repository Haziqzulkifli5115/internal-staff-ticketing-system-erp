"use client";

import Link from "next/link";
import { Ticket, formatTime, isOverdue } from "@/lib/types";
import { Empty, PriorityBadge, StatusBadge } from "./ui";

export default function TicketTable({ tickets, showRequester = false }: { tickets: Ticket[]; showRequester?: boolean }) {
  if (tickets.length === 0) return <Empty>No tickets here.</Empty>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Ticket</th><th>Subject</th>{showRequester && <th>From</th>}<th>Department</th>
          <th>Priority</th><th>Status</th><th>Reply by</th>
        </tr>
      </thead>
      <tbody>
        {tickets.map((t) => (
          <tr key={t.id} className={isOverdue(t) ? "overdue" : undefined}>
            <td className="num"><Link href={`/tickets/${t.id}`}>{t.ticket_no}</Link></td>
            <td><Link href={`/tickets/${t.id}`}>{t.subject}</Link></td>
            {showRequester && <td>{t.requester_name} <span className="muted">({t.requester_department})</span></td>}
            <td>{t.department_name ?? <span className="muted">sorting...</span>}</td>
            <td><PriorityBadge priority={t.priority} /></td>
            <td><StatusBadge status={t.status} /></td>
            <td>{isOverdue(t) ? <strong className="text-danger">{formatTime(t.sla_due_at)} (late)</strong>
                 : formatTime(t.sla_due_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
