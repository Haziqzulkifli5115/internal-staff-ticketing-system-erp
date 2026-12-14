"use client";

import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import TicketTable from "@/components/TicketTable";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Ticket } from "@/lib/types";

const FILTERS: { key: string; label: string; statuses: string[] }[] = [
  { key: "open", label: "Needs action", statuses: ["escalated", "in_progress"] },
  { key: "waiting", label: "Waiting for requester", statuses: ["waiting_on_requester"] },
  { key: "ai", label: "Answered by AI", statuses: ["ai_answered"] },
  { key: "done", label: "Resolved", statuses: ["resolved", "closed"] },
];

export default function QueuePage() {
  const { user } = useAuth();
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [filter, setFilter] = useState("open");
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    const load = () => api<Ticket[]>("/tickets?scope=department&limit=200").then(setTickets).catch(setError);
    load();
    const timer = setInterval(load, 30_000);   // new escalations appear without reloading
    return () => clearInterval(timer);
  }, []);

  const statuses = FILTERS.find((f) => f.key === filter)!.statuses;
  const shown = (tickets ?? []).filter((t) => statuses.includes(t.status))
    .sort((a, b) => (a.sla_due_at ?? "9").localeCompare(b.sla_due_at ?? "9"));

  return (
    <Shell title={`${user?.department_name ?? ""} queue`}>
      <div className="tabs">
        {FILTERS.map((f) => (
          <button key={f.key} className={f.key === filter ? "tab active" : "tab"} onClick={() => setFilter(f.key)}>
            {f.label} ({(tickets ?? []).filter((t) => f.statuses.includes(t.status)).length})
          </button>
        ))}
      </div>
      <ErrorBox error={error} />
      {tickets ? <TicketTable tickets={shown} showRequester /> : !error && <Spinner />}
    </Shell>
  );
}
