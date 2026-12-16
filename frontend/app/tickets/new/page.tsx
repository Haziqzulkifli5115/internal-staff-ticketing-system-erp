"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Shell from "@/components/Shell";
import { IconBuilding, IconChat, IconSend, IconSpark } from "@/components/icons";
import { ErrorBox, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Department, Ticket, parseTime } from "@/lib/types";

/** Example questions under the box: one click fills in the subject and the question. */
const EXAMPLES = [
  { label: "Stock of a part", subject: "M10 hex bolt (RM-FST-M10B)", question: "How many M10 hex bolts do we have in stock now?" },
  { label: "Next delivery", subject: "Brake caliper bracket FG-BR-220", question: "When is the next delivery for the FG-BR-220 brackets?" },
  { label: "Leave policy", subject: "Annual leave", question: "How many days of annual leave do I get?" },
];

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-MY", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Kuala_Lumpur" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

/** Right-hand panel: the requester's own questions, newest first, grouped by day. */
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
    <>
      <div className="side-head">
        <h2>Recent questions</h2>
        <Link href="/tickets" className="button small">See all</Link>
      </div>
      {tickets === null && <p className="muted">Loading...</p>}
      {tickets?.length === 0 && <p className="muted">Nothing yet. Your questions will show here.</p>}
      {groups.filter((g) => g.items.length > 0).map((g) => (
        <section key={g.label} className="history-group">
          <h3>{g.label}</h3>
          {g.items.map((t) => (
            <Link key={t.id} href={`/tickets/${t.id}`} className="history-item">
              <span className="history-icon"><IconChat size={15} /></span>
              <span className="history-text">
                <span className="history-subject">{t.subject}</span>
                <StatusBadge status={t.status} />
              </span>
            </Link>
          ))}
        </section>
      ))}
    </>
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

  return (
    <Shell title="Ask a question" hideTitle aside={<RecentQuestions />}>
      <div className="hero">
        <div className="orb" aria-hidden="true" />
        <h1 className="hero-title">{greeting()}, {firstName}!<br />What do you need to know?</h1>
        <p className="hero-sub">
          Answers come from approved company documents and live ERP data, with sources. Anything urgent,
          confidential or unclear goes to the right department.
        </p>

        <form ref={formRef} className="composer" onSubmit={submit}>
          <ErrorBox error={error} />
          <input className="composer-subject" required minLength={3} maxLength={200} value={subject}
                 onChange={(e) => setSubject(e.target.value)} aria-label="Subject: the part, product or topic"
                 placeholder="Subject: the part, product or topic (e.g. Brake caliper bracket FG-BR-220)" />
          <div className="composer-text-wrap">
            <IconSpark size={16} className="composer-spark" />
            <textarea className="composer-text" required minLength={5} maxLength={5000} rows={4} value={question}
                      onChange={(e) => setQuestion(e.target.value)} aria-label="Your question"
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) formRef.current?.requestSubmit();
                      }}
                      placeholder="Ask your question. Add order numbers or other details if you have them." />
          </div>
          <div className="composer-bar">
            <label className="chip-select" title="Which department, if you know">
              <IconBuilding size={15} />
              <select value={hint} onChange={(e) => setHint(e.target.value)} aria-label="Department (optional)">
                <option value="">Let the AI decide</option>
                {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
              </select>
            </label>
            <span className="hint">{question.length} / 5000 · Ctrl+Enter to send</span>
            <button className="send" disabled={busy} aria-label={busy ? "Sending" : "Send"} title="Send">
              {busy ? <span className="spinner-dot" /> : <IconSend size={18} />}
            </button>
          </div>
        </form>

        <div className="examples">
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
