"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import TicketTable from "@/components/TicketTable";
import { ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { Ticket } from "@/lib/types";

export default function MyTicketsPage() {
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api<Ticket[]>("/tickets?scope=mine&limit=100").then(setTickets).catch(setError);
  }, []);

  return (
    <Shell title="My questions" actions={<Link className="button primary" href="/tickets/new">Ask a question</Link>}>
      <ErrorBox error={error} />
      {tickets ? <TicketTable tickets={tickets} /> : !error && <Spinner />}
    </Shell>
  );
}
