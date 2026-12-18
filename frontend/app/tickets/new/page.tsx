"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import PartsScene from "@/components/PartsScene";
import { useErpConnected } from "@/lib/features";
import Shell from "@/components/Shell";
import { IconSend } from "@/components/icons";
import { ErrorBox, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Department, Ticket, parseTime } from "@/lib/types";

const EXAMPLES = [
  { label: "Stock of a part", subject: "M10 hex bolt (RM-FST-M10B)", question: "How many M10 hex bolts do we have in stock now?" },
  { label: "Next delivery", subject: "Brake caliper bracket FG-BR-220", question: "When is the next delivery for the FG-BR-220 brackets?" },
  { label: "Leave policy", subject: "Annual leave", question: "How many days of annual leave do I get?" },
];

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-MY", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Kuala_Lumpur" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

function RecentQuestions() {
  const [tickets, setTickets] = useState<Ticket[] | null>(null);

  useEffect(() => {
    api<Ticket[]>("/tickets?scope=mine&limit=30").then(setTickets).catch(() => setTickets([]));
  }, []);

  const startOfToday = new Date();
  startOfToday.setHours(0, 0, 0, 0);
  const weekAgo = startOfToday.getTime() - 6 * 86_400_000;
  const groups: { label: string; items: Ticket[] }[] = [
    { label: "Today", items: [] }, { label: "This week", items: [] }, { label: "Earlier", items: [] },
  ];
  for (const t of tickets ?? []) {
    const when = parseTime(t.created_at)?.getTime() ?? 0;
    groups[when >= startOfToday.getTime() ? 0 : when >= weekAgo ? 1 : 2].items.push(t);
  }

  return (
    <table className="parts-list">
      <caption>
        <Link href="/tickets" className="button small">See all</Link>
        <h2>Your recent questions</h2>
      </caption>
      <thead><tr><th scope="col">No.</th><th scope="col">Subject</th><th scope="col">Status</th></tr></thead>
      <tbody>
        {tickets === null && <tr className="empty-row"><td colSpan={3}>Loading...</td></tr>}
        {tickets?.length === 0 && <tr className="empty-row"><td colSpan={3}>Nothing yet. Questions you ask appear here.</td></tr>}
        {groups.filter((g) => g.items.length > 0).map((g) => [
          <tr key={g.label} className="group"><td colSpan={3}>{g.label}</td></tr>,
          ...g.items.map((t) => (
            <tr key={t.id}>
              <td>{t.ticket_no.replace(/^TK-0*/, "")}</td>
              <td><Link href={`/tickets/${t.id}`} title={t.subject}>{t.subject}</Link></td>
              <td><StatusBadge status={t.status} /></td>
            </tr>
          )),
        ])}
      </tbody>
    </table>
  );
}

export default function NewTicketPage() {
  const router = useRouter();
  const { user } = useAuth();
  const formRef = useRef<HTMLFormElement>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [subject, setSubject] = useState("");
  const [question, setQuestion] = useState("");
  const [hint, setHint] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Department[]>("/auth/departments").then((d) => setDepartments(d.filter((x) => x.code !== "MGT"))).catch(() => {});
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const ticket = await api<Ticket>("/tickets", {
        method: "POST",
        json: { subject, question, ...(hint ? { department_hint: hint } : {}) },
      });
      router.push(`/tickets/${ticket.id}`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  const firstName = user?.full_name.split(/\s+/)[0] ?? "";
  const erp = useErpConnected();

  return (
    <Shell title="Ask a question" hideTitle aside={<RecentQuestions />}>
      <div className="ask">
        <div className="ask-top">
          <div className="ask-greeting">
            <h1>{greeting()}, {firstName}. What do you need to know?</h1>
            <p>Answers come from approved company documents{erp ? " and live ERP data" : ""}, with the sources shown.
              Anything urgent, confidential or unclear goes to the right department.</p>
          </div>
          <PartsScene className="compact" />
        </div>

        <ErrorBox error={error} />
        <form ref={formRef} className="composer" onSubmit={submit}>
          <label className="composer-row">
            <span>Subject</span>
            <input className="composer-subject" required minLength={3} maxLength={200} value={subject}
                   onChange={(e) => setSubject(e.target.value)}
                   placeholder="The part, product or topic, e.g. Brake caliper bracket FG-BR-220" />
          </label>
          <label className="composer-row">
            <span>Question</span>
            <textarea className="composer-text" required minLength={5} maxLength={5000} rows={4} value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) formRef.current?.requestSubmit();
                      }}
                      placeholder="Ask in your own words. Add order numbers or other details if you have them." />
          </label>
          <div className="composer-bar">
            <label className="chip-select">Department
              <select value={hint} onChange={(e) => setHint(e.target.value)}>
                <option value="">Let PartsDesk decide</option>
                {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
              </select>
            </label>
            <span className="hint">{question.length} / 5000, Ctrl+Enter sends</span>
            <button className="send" disabled={busy} aria-label={busy ? "Sending" : "Send question"} title="Send question">
              {busy ? <span className="spinner-dot" /> : <IconSend size={20} />}
            </button>
          </div>
        </form>

        <div className="examples">
          <span>Try one:</span>
          {EXAMPLES.map((x) => (
            <button key={x.label} type="button" className="chip"
                    onClick={() => { setSubject(x.subject); setQuestion(x.question); }}>
              {x.label}
            </button>
          ))}
        </div>
      </div>
    </Shell>
  );
}
