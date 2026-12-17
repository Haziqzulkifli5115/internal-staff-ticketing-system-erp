"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, PriorityBadge, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { isDeptStaff, useAuth } from "@/lib/auth";
import { Department, Message, TicketDetail, formatTime, isOverdue, parseTime } from "@/lib/types";

const AUTHOR: Record<string, string> = { ai: "PartsDesk AI", system: "PartsDesk" };

function Sources({ message }: { message: Message }) {
  if (message.sources.length === 0) return null;
  return (
    <div className="sources">
      <div className="sources-title">Based on {message.sources.length} source{message.sources.length > 1 ? "s" : ""}</div>
      {message.sources.map((s, i) => (
        <div key={i} className="source">
          <span className="balloon" aria-hidden="true">{i + 1}</span>
          <div>
            <div className="source-title">
              {s.kind === "document" ? s.document_title : <>ERP {s.erp_doctype} <span className="code">{s.erp_name}</span></>}
              <span className="muted"> {s.kind === "document" ? "document" : "live record"}</span>
            </div>
            {s.snippet && <div className="source-snippet">{s.snippet}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

export default function TicketPage() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const router = useRouter();
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [reply, setReply] = useState("");
  const [internal, setInternal] = useState(false);
  const [resolve, setResolve] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api<TicketDetail>(`/tickets/${id}`).then(setTicket).catch(setError), [id]);

  useEffect(() => {
    load();
    api<Department[]>("/auth/departments").then((d) => setDepartments(d.filter((x) => x.code !== "MGT"))).catch(() => {});
  }, [load]);

  useEffect(() => {
    if (ticket?.status !== "new") return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      tries += 1;
      load();
      timer = setTimeout(tick, tries < 60 ? 2000 : 15000);
    };
    timer = setTimeout(tick, 2000);
    return () => clearTimeout(timer);
  }, [ticket?.status, load]);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (!ticket) {
    return <Shell title="Ticket">{error ? <ErrorBox error={error} /> : <Spinner />}</Shell>;
  }

  const isRequester = user?.id === ticket.requester_id && !isDeptStaffFor(ticket);
  function isDeptStaffFor(t: TicketDetail) {
    return isDeptStaff(user) && user?.department_code === t.department_code;
  }
  const staff = isDeptStaffFor(ticket);
  const canAnswerBack = ["ai_answered", "waiting_on_requester", "resolved"].includes(ticket.status);

  const sendReply = () => act(async () => {
    await api(`/tickets/${id}/messages`, { method: "POST", json: { body: reply, internal, resolve } });
    setReply(""); setInternal(false); setResolve(false);
  });
  const change = (body: Record<string, string>) => act(() => api(`/tickets/${id}`, { method: "PATCH", json: body }));

  return (
    <Shell title={ticket.subject}>
      <div className="ticket-fields">
        <div><span className="tb-cap">Ticket</span><span className="tb-value code">{ticket.ticket_no}</span></div>
        <div><span className="tb-cap">Status</span><span><StatusBadge status={ticket.status} /></span></div>
        <div><span className="tb-cap">Priority</span><span>{ticket.priority ? <PriorityBadge priority={ticket.priority} /> : "Not set yet"}</span></div>
        <div><span className="tb-cap">Department</span><span className="tb-value">{ticket.department_name ?? "Being sorted"}</span></div>
        <div><span className="tb-cap">Asked by</span><span className="tb-value">{ticket.requester_name}, {ticket.requester_department}</span></div>
        <div><span className="tb-cap">Handled by</span><span className="tb-value">{ticket.assigned_to_name ?? "Not assigned"}</span></div>
        <div>
          <span className="tb-cap">Reply by</span>
          <span className={isOverdue(ticket) ? "tb-value late" : "tb-value"}>
            {ticket.sla_due_at ? `${formatTime(ticket.sla_due_at)}${isOverdue(ticket) ? ", late" : ""}` : "No deadline"}
          </span>
        </div>
      </div>
      <ErrorBox error={error} />

      <div className="thread">
        <div className="message requester">
          <div className="message-head"><strong>{ticket.requester_name}</strong> <span className="muted">{formatTime(ticket.created_at)}</span></div>
          <div className="message-body">{ticket.question}</div>
        </div>
        {ticket.status === "new" && (
          <div className="message ai" role="status">
            <div className="ai-working">
              <span className="gauge" aria-hidden="true"><span /></span>
              <span>PartsDesk is checking the documents and the ERP for you.</span>
            </div>
            {Date.now() - (parseTime(ticket.created_at)?.getTime() ?? Date.now()) > 60_000 && (
              <p className="hint">This is taking longer than usual: the assistant is busy. Your question is saved and
                will be handled shortly; you will get an e-mail, so you can leave this page.</p>
            )}
          </div>
        )}
        {ticket.messages.map((m) => (
          <div key={m.id} className={`message ${m.author_type}${m.is_internal ? " internal" : ""}`}>
            <div className="message-head">
              <strong>{m.author_name ?? AUTHOR[m.author_type] ?? m.author_type}</strong>
              {m.is_internal && <span className="badge">internal note</span>}
              <span className="muted">{formatTime(m.created_at)}</span>
              {staff && m.author_type === "staff" && !m.is_internal && (
                <button className="link-button" disabled={busy}
                        onClick={() => act(() => api(`/tickets/${id}/messages/${m.id}/save-as-knowledge`, { method: "POST" }))}>
                  Save as knowledge
                </button>
              )}
            </div>
            <div className="message-body">{m.body}</div>
            <Sources message={m} />
          </div>
        ))}
      </div>

      {isRequester && canAnswerBack && (
        <div className="solve-bar">
          <span>Did this solve it?</span>
          <button className="button primary" disabled={busy}
                  onClick={() => act(() => api(`/tickets/${id}/accept`, { method: "POST" }))}>Yes, thanks</button>
          <button className="button" disabled={busy}
                  onClick={() => {
                    const reason = window.prompt("What is missing? A person from the department will follow up.");
                    if (reason && reason.trim().length >= 3) {
                      act(() => api(`/tickets/${id}/escalate`, { method: "POST", json: { reason: reason.trim() } }));
                    }
                  }}>No, I want a person</button>
        </div>
      )}

      {(isRequester || staff) && ticket.status !== "closed" && ticket.status !== "new" && (
        <div className="card form">
          <label>{staff ? "Reply to the requester" : "Add a message"}
            <textarea rows={4} maxLength={10000} value={reply} onChange={(e) => setReply(e.target.value)} />
          </label>
          {staff && (
            <div className="row">
              <label className="check"><input type="checkbox" checked={internal}
                onChange={(e) => setInternal(e.target.checked)} /> Internal note (only {ticket.department_name} staff)</label>
              <label className="check"><input type="checkbox" checked={resolve} disabled={internal}
                onChange={(e) => setResolve(e.target.checked)} /> This resolves it</label>
            </div>
          )}
          <button className="button primary" disabled={busy || reply.trim().length === 0} onClick={sendReply}>Send</button>
        </div>
      )}

      {staff && (
        <div className="card form">
          <h3>Handle this ticket</h3>
          <div className="row">
            <label>Priority
              <select value={ticket.priority ?? ""} disabled={busy} onChange={(e) => change({ priority: e.target.value })}>
                {["low", "medium", "high", "critical"].map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </label>
            <label>Status
              <select value={ticket.status} disabled={busy} onChange={(e) => change({ status: e.target.value })}>
                <option value={ticket.status} disabled>{ticket.status}</option>
                {["in_progress", "waiting_on_requester", "resolved", "closed"].map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
            <label>Send to another department
              <select value="" disabled={busy} onChange={(e) => {
                const code = e.target.value;
                if (code && window.confirm("Send this ticket to another department? You will no longer see it.")) {
                  setBusy(true);
                  api(`/tickets/${id}`, { method: "PATCH", json: { department_code: code } })
                    .then(() => router.push("/queue"))
                    .catch((err) => { setError(err); setBusy(false); });
                }
              }}>
                <option value="">Keep in {ticket.department_name}</option>
                {departments.filter((d) => d.code !== ticket.department_code)
                  .map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
              </select>
            </label>
          </div>
          <button className="button" disabled={busy}
                  onClick={() => user && change({ assign_to_email: user.email })}>Assign to me</button>
        </div>
      )}
    </Shell>
  );
}
