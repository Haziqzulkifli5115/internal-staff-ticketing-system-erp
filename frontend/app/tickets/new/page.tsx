"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox } from "@/components/ui";
import { api } from "@/lib/api";
import { Department, Ticket } from "@/lib/types";

export default function NewTicketPage() {
  const router = useRouter();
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

  return (
    <Shell title="Ask a question">
      <form className="card form" onSubmit={submit}>
        <p className="muted">
          The AI assistant answers from approved company documents and live ERP data when it can, with its sources.
          If it cannot, or the question is urgent or confidential, it passes it to the right department.
        </p>
        <ErrorBox error={error} />
        <label>Subject: the part, product or topic
          <input required minLength={3} maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)}
                 placeholder="e.g. M10 hex bolt (RM-FST-M10B), Brake caliper bracket FG-BR-220, Annual leave" />
        </label>
        <label>Your question
          <textarea required minLength={5} maxLength={5000} rows={7} value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder={"e.g. When is the next delivery of these bolts from Fastenex, and how many do we have in stock now?\n\nAdd order numbers or other details if you have them."} />
        </label>
        <div className="hint">{question.length} / 5000</div>
        <label>Which department, if you know (optional)
          <select value={hint} onChange={(e) => setHint(e.target.value)}>
            <option value="">Let the AI decide</option>
            {departments.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </label>
        <button className="button primary" disabled={busy}>{busy ? "Sending..." : "Send"}</button>
      </form>
    </Shell>
  );
}
