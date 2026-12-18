"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import Shell from "@/components/Shell";
import { ErrorBox, PriorityBadge, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { isDeptStaff, useAuth } from "@/lib/auth";
import { Department, Message, TicketDetail, formatTime, isOverdue, parseTime } from "@/lib/types";

const AUTHOR: Record<string, string> = { ai: "PartsDesk AI", system: "PartsDesk" };

const HANDLER_STATUS: Record<string, string> = {
  new: "AI is working",
  ai_answered: "Answered by AI",
  escalated: "Waiting for the department",
  in_progress: "In progress",
  waiting_on_requester: "Waiting for the requester",
  resolved: "Resolved",
};

function cleanSnippet(text: string, title?: string | null): string {
  const lines = text.split("\n")
    .map((line) => line.replace(/^\s{0,3}#{1,6}\s+/, "").replace(/^\s*[-*]\s+/, "").replace(/\*\*|__|`/g, "").trim())
    .filter((line) => line.length > 0);
  if (title && lines.length > 1 && lines[0].toLowerCase() === title.trim().toLowerCase()) lines.shift();
  return lines.join(" ").replace(/\s+/g, " ").trim();
}

function SourceSnippet({ text, title }: { text: string; title?: string | null }) {
  const [open, setOpen] = useState(false);
  const clean = cleanSnippet(text, title);
  const long = clean.length > 260;
  return (
    <div className="source-snippet">
      {open || !long ? clean : `${clean.slice(0, 260).replace(/\s+\S*$/, "")}...`}
      {long && (
        <button className="link-button small" onClick={() => setOpen((o) => !o)}>{open ? "Show less" : "Show more"}</button>
      )}
    </div>
  );
}

function MessageBody({ message }: { message: Message }) {
  const refs = [...new Set(message.body.match(/\[[DE]\d+\]/g) ?? [])]
    .sort((a, b) => (a[1] === b[1] ? Number(a.slice(2, -1)) - Number(b.slice(2, -1)) : a[1] === "D" ? -1 : 1));
  const numbered = message.author_type === "ai" && refs.length > 0 && refs.length === message.sources.length
    && message.sources.every((s) => s.used);
  if (!numbered) return <div className="message-body">{message.body.replace(/ ?\[[DE]\d+\]/g, "")}</div>;
  const parts = message.body.split(/(\[[DE]\d+\])/g);
  return (
    <div className="message-body">
      {parts.map((part, i) => refs.includes(part)
        ? <span key={i} className="balloon inline" title={`Source ${refs.indexOf(part) + 1}`}>{refs.indexOf(part) + 1}</span>
        : part)}
    </div>
  );
}

function ThanksDialog({ onClose }: { onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal thanks" role="dialog" aria-modal="true" aria-labelledby="thanks-title">
        <h3 id="thanks-title">Glad that helped.</h3>
        <p>Thank you for asking PartsDesk. Whenever you have another question about a part, an order or a policy, just ask.</p>
        <div className="modal-actions">
          <button ref={closeRef} className="button" onClick={onClose}>Close</button>
          <Link className="button primary" href="/tickets/new">Ask another question</Link>
        </div>
      </div>
    </div>
  );
}

function AssignDialog({ takeOver, current, moves, busy, onConfirm, onClose }: {
  takeOver: boolean; current: string | null; moves: boolean; busy: boolean;
  onConfirm: () => void; onClose: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancelRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="assign-title">
        <h3 id="assign-title">{takeOver ? "Take over this ticket?" : "Handle this ticket?"}</h3>
        <p>
          {takeOver
            ? <>{current} is handling this ticket now. If you take over, it becomes yours and {current} is no longer the handler.</>
            : <>You will become the handler. Your colleagues will see that it is taken.</>}
          {moves && <> The status changes to <strong>In progress</strong>, so the person who asked knows someone is on it.</>}
        </p>
        <div className="modal-actions">
          <button ref={cancelRef} className="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="button primary" onClick={onConfirm} disabled={busy}>
            {takeOver ? "Yes, take over" : "Yes, assign to me"}
          </button>
        </div>
      </div>
    </div>
  );
}

function Sources({ message }: { message: Message }) {
  if (message.sources.length === 0) return null;
  const checkedOnly = message.sources.every((s) => !s.used);
  const n = message.sources.length;
  return (
    <div className={checkedOnly ? "sources checked" : "sources"}>
      <div className="sources-title">
        {checkedOnly
          ? `Checked by the AI before passing this on, not used in an answer (${n}). Only your department sees this list.`
          : `Based on ${n} source${n > 1 ? "s" : ""}`}
      </div>
      {message.sources.map((s, i) => (
        <div key={i} className="source">
          <span className="balloon" aria-hidden="true">{i + 1}</span>
          <div>
            <div className="source-title">
              {s.kind === "document" ? s.document_title : <>ERP {s.erp_doctype} <span className="code">{s.erp_name}</span></>}
              <span className="muted"> {s.kind === "document" ? "document" : "live record"}</span>
            </div>
            {s.snippet && <SourceSnippet text={s.snippet} title={s.document_title} />}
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
  const [thanks, setThanks] = useState(false);
  const [handled, setHandled] = useState("");
  const [confirmAssign, setConfirmAssign] = useState(false);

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

  async function act(fn: () => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await load();
      return true;
    } catch (err) {
      setError(err);
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (!ticket) {
    return <Shell title="Ticket">{error ? <ErrorBox error={error} /> : <Spinner />}</Shell>;
  }

  const isRequester = user?.id === ticket.requester_id;
  function isDeptStaffFor(t: TicketDetail) {
    return isDeptStaff(user) && user?.department_code === t.department_code;
  }
  const staff = isDeptStaffFor(ticket) && !isRequester;
  const canAnswerBack = ["ai_answered", "waiting_on_requester", "resolved"].includes(ticket.status);
  const declined = ticket.category === "not a work question";

  const sendReply = () => act(async () => {
    await api(`/tickets/${id}/messages`, { method: "POST", json: { body: reply, internal, resolve } });
    setReply(""); setInternal(false); setResolve(false);
  });
  const change = (body: Record<string, string>, done: string) =>
    act(() => api(`/tickets/${id}`, { method: "PATCH", json: body })).then((ok) => { if (ok) setHandled(done); });
  const mine = !!user && ticket.assigned_to === user.id;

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
            <MessageBody message={m} />
            <Sources message={m} />
          </div>
        ))}
      </div>

      {isRequester && declined && ticket.status === "resolved" && (
        <div className="solve-bar quiet">
          <span>Is this about your work after all?</span>
          <button className="button" disabled={busy}
                  onClick={() => {
                    const reason = window.prompt("How is this about your work? A person from the department will follow up.");
                    if (reason && reason.trim().length >= 3) {
                      act(() => api(`/tickets/${id}/escalate`, { method: "POST", json: { reason: reason.trim() } }));
                    }
                  }}>Ask a person</button>
          <Link className="button primary" href="/tickets/new">Ask a work question</Link>
        </div>
      )}

      {isRequester && canAnswerBack && !ticket.answer_accepted && !declined && (
        <div className="solve-bar">
          <span>Did this solve it?</span>
          <button className="button primary" disabled={busy}
                  onClick={() => act(() => api(`/tickets/${id}/accept`, { method: "POST" })).then((ok) => ok && setThanks(true))}>Yes, thanks</button>
          <button className="button" disabled={busy}
                  onClick={() => {
                    const reason = window.prompt("What is missing? A person from the department will follow up.");
                    if (reason && reason.trim().length >= 3) {
                      act(() => api(`/tickets/${id}/escalate`, { method: "POST", json: { reason: reason.trim() } }));
                    }
                  }}>No, I want a person</button>
        </div>
      )}

      {((isRequester && ["escalated", "in_progress", "waiting_on_requester"].includes(ticket.status))
        || (staff && ticket.status !== "new")) && (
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
          <p className="hint">Changes are saved as soon as you choose them.</p>
          {handled && <div className="alert alert-ok" role="status">{handled}</div>}
          <div className="handler">
            {mine ? (
              <span><strong>You are handling this ticket.</strong> Colleagues in {ticket.department_name} can see that it is taken.</span>
            ) : (
              <>
                <span>{ticket.assigned_to_name ? <>Handled by <strong>{ticket.assigned_to_name}</strong>.</> : "Nobody is handling this ticket yet."}</span>
                <button className="button primary" disabled={busy}
                        onClick={() => setConfirmAssign(true)}>
                  {ticket.assigned_to_name ? "Take over" : "Assign to me"}
                </button>
              </>
            )}
          </div>
          <div className="row">
            <label>Priority
              <select value={ticket.priority ?? ""} disabled={busy}
                      onChange={(e) => change({ priority: e.target.value }, `Priority changed to ${e.target.value}.`)}>
                {["low", "medium", "high", "critical"].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}
              </select>
              <span className="hint">How urgent it is. Critical: safety or a stopped line.</span>
            </label>
            <label>Status
              <select value={ticket.status} disabled={busy}
                      onChange={(e) => change({ status: e.target.value }, `Status changed to ${HANDLER_STATUS[e.target.value].toLowerCase()}.`)}>
                <option value={ticket.status} disabled>{HANDLER_STATUS[ticket.status] ?? ticket.status}</option>
                {["in_progress", "waiting_on_requester", "resolved"].filter((st) => st !== ticket.status)
                  .map((st) => <option key={st} value={st}>{HANDLER_STATUS[st]}</option>)}
              </select>
              <span className="hint">Resolved is the last step: the ticket is done.</span>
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
              <span className="hint">If it landed in the wrong place. They are notified.</span>
            </label>
          </div>
        </div>
      )}
      {thanks && <ThanksDialog onClose={() => setThanks(false)} />}
      {confirmAssign && staff && (
        <AssignDialog takeOver={!!ticket.assigned_to_name} current={ticket.assigned_to_name}
                      moves={ticket.status === "escalated"} busy={busy}
                      onClose={() => setConfirmAssign(false)}
                      onConfirm={() => {
                        if (!user) return;
                        change({ assign_to_email: user.email }, "You are now handling this ticket.")
                          .finally(() => setConfirmAssign(false));
                      }} />
      )}
    </Shell>
  );
}
