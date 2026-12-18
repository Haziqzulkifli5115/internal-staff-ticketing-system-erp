"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import DocumentPreview from "@/components/DocumentPreview";
import Shell from "@/components/Shell";
import { IconArchive, IconCheck, IconClose, IconDownload, IconEye, IconMore, IconRetry } from "@/components/icons";
import { Empty, ErrorBox, SensitivityBadge, Spinner } from "@/components/ui";
import { api, downloadFile } from "@/lib/api";
import { isDeptStaff, useAuth } from "@/lib/auth";
import { Doc, formatTime } from "@/lib/types";

function UploadForm({ onDone }: { onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [sensitivity, setSensitivity] = useState("department");
  const [technical, setTechnical] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      setError(new Error("The file is larger than 20 MB."));
      return;
    }
    const form = new FormData();
    form.append("file", file);
    form.append("title", title);
    if (description) form.append("description", description);
    form.append("sensitivity", sensitivity);
    form.append("is_technical", String(technical));
    setBusy(true);
    setError(null);
    try {
      await api("/documents", { method: "POST", form });
      setFile(null); setTitle(""); setDescription(""); setTechnical(false);
      (e.target as HTMLFormElement).reset();
      onDone();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card form" onSubmit={submit}>
      <h3>Upload a document for your department</h3>
      <ErrorBox error={error} />
      <div className="row">
        <label>File (PDF, Word, .txt, .md, max 20 MB)
          <input type="file" required accept=".pdf,.docx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </label>
        <label>Title
          <input required minLength={3} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
      </div>
      <label>Description (optional)
        <input maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <div className="row">
        <label>Who may read it
          <select value={sensitivity} onChange={(e) => setSensitivity(e.target.value)}>
            <option value="general">General: everyone</option>
            <option value="department">Department: our department and management</option>
            <option value="confidential">Confidential: our reps and head, and management</option>
            <option value="restricted">Restricted: named people only</option>
          </select>
        </label>
        <label className="check"><input type="checkbox" checked={technical} onChange={(e) => setTechnical(e.target.checked)} />
          Technical (engineers of every department may read it)</label>
      </div>
      <p className="hint">Your department head approves it before the AI can use it.</p>
      <button className="button primary" disabled={busy || !file}>{busy ? "Uploading..." : "Upload"}</button>
    </form>
  );
}

function useEscape(onClose: () => void, enabled = true) {
  useEffect(() => {
    if (!enabled) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose, enabled]);
}

function RejectDialog({ doc, onCancel, onDone }: { doc: Doc; onCancel: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { field.current?.focus(); }, []);
  useEscape(onCancel, !busy);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api(`/documents/${doc.id}/reject`, { method: "POST", json: { reason: reason.trim() } });
      onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onCancel(); }}>
      <form className="modal" role="dialog" aria-modal="true" aria-labelledby="reject-title" onSubmit={submit}>
        <h3 id="reject-title">Reject this document?</h3>
        <p className="muted">{doc.uploaded_by_name} sees your reason and can upload a corrected version. The AI will not use it.</p>
        <ErrorBox error={error} />
        <label>Reason
          <textarea ref={field} rows={3} required minLength={5} maxLength={1000} value={reason}
                    placeholder="For example: the prices in section 3 are out of date"
                    onChange={(e) => setReason(e.target.value)} />
        </label>
        <div className="modal-actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="button danger" disabled={busy || reason.trim().length < 5}>
            {busy ? "Rejecting…" : "Reject document"}
          </button>
        </div>
      </form>
    </div>
  );
}

function ArchiveDialog({ doc, onCancel, onDone }: { doc: Doc; onCancel: () => void; onDone: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => { cancel.current?.focus(); }, []);
  useEscape(onCancel, !busy);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await api(`/documents/${doc.id}/archive`, { method: "POST" });
      onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onCancel(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="archive-title">
        <h3 id="archive-title">Archive this document?</h3>
        <p className="muted">&ldquo;{doc.title}&rdquo; is taken out of use: the AI stops using it. It stays under Archived, and
          past answers that cited it keep their sources.</p>
        <ErrorBox error={error} />
        <div className="modal-actions">
          <button ref={cancel} type="button" className="button" onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="button" className="button danger" onClick={confirm} disabled={busy}>
            {busy ? "Archiving…" : "Archive"}
          </button>
        </div>
      </div>
    </div>
  );
}

function MoreMenu({ items }: { items: { label: string; icon: React.ReactNode; onClick: () => void }[] }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useEscape(close, open);
  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);
  if (items.length === 0) return null;
  return (
    <div className="more" ref={box}>
      <button className="icon-button" aria-label="More actions" aria-haspopup="menu" aria-expanded={open}
              title="More actions" onClick={() => setOpen((o) => !o)}>
        <IconMore />
      </button>
      {open && (
        <div className="more-menu" role="menu">
          {items.map((item) => (
            <button key={item.label} role="menuitem" onClick={() => { setOpen(false); item.onClick(); }}>
              {item.icon}{item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function DocumentsPage() {
  const { user } = useAuth();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [previewing, setPreviewing] = useState<Doc | null>(null);
  const [rejecting, setRejecting] = useState<Doc | null>(null);
  const [archiving, setArchiving] = useState<Doc | null>(null);
  const [working, setWorking] = useState<string | null>(null);

  const load = useCallback(
    () => api<Doc[]>(`/documents?limit=200${status ? `&status=${status}` : ""}`).then(setDocs).catch(setError),
    [status],
  );
  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!docs?.some((d) => d.processing_state === "pending" || d.processing_state === "processing")) return;
    const timer = setTimeout(load, 3000);
    return () => clearTimeout(timer);
  }, [docs, load]);

  const closePreview = useCallback(() => setPreviewing(null), []);
  const isHead = (d: Doc) => user?.role === "dept_head" && user.department_code === d.department_code;
  const act = (id: string, path: string) => {
    setWorking(id);
    setError(null);
    return api(path, { method: "POST" }).then(load).catch(setError).finally(() => setWorking(null));
  };
  const decided = () => { setRejecting(null); setArchiving(null); load(); };

  return (
    <Shell title="Documents">
      {isDeptStaff(user) && <UploadForm onDone={load} />}
      <div className="tabs">
        {[["", "All I can see"], ["pending_approval", "Waiting for approval"], ["approved", "Approved"],
          ["rejected", "Rejected"], ["archived", "Archived"]].map(([key, label]) => (
          <button key={key} className={status === key ? "tab active" : "tab"} onClick={() => setStatus(key)}>{label}</button>
        ))}
      </div>
      <ErrorBox error={error} />
      {!docs ? <Spinner /> : docs.length === 0 ? <Empty>No documents.</Empty> : (
        <table className="table">
          <thead><tr><th>Title</th><th>Dept</th><th>Who may read</th><th>State</th><th>Uploaded</th><th className="actions-head"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>
                  <button className="doc-title" onClick={() => setPreviewing(d)}>{d.title}</button>
                  {d.is_technical && <span className="badge">technical</span>}
                  {d.warnings.map((w, i) => <div key={i} className="alert alert-warn small">{w}</div>)}
                  {d.processing_error && <div className="alert alert-error small">{d.processing_error}</div>}
                </td>
                <td>{d.department_code}</td>
                <td><SensitivityBadge level={d.sensitivity} /></td>
                <td>
                  <span className={`badge doc-${d.status}`}>{d.status.replace("_", " ")}</span>
                  {d.processing_state !== "ready" && <div className="muted small">{d.processing_state}</div>}
                </td>
                <td className="small">{d.uploaded_by_name}<br /><span className="muted">{formatTime(d.created_at)}</span></td>
                <td className="actions-cell">
                  <div className="row-actions">
                    <div className="row-actions-group">
                      <button className="tool-button" onClick={() => setPreviewing(d)}>
                        <IconEye size={16} />Preview
                      </button>
                      <button className="tool-button"
                              onClick={() => downloadFile(`/documents/${d.id}/file`, d.file_name ?? "document").catch(setError)}>
                        <IconDownload size={16} />Download
                      </button>
                    </div>
                    {isHead(d) && ["pending_approval", "draft", "rejected"].includes(d.status) && (
                      <div className="row-actions-group decision">
                        {d.processing_state === "ready" && (
                          <button className="button small primary" disabled={working === d.id}
                                  onClick={() => act(d.id, `/documents/${d.id}/approve`)}>
                            <IconCheck size={16} />{working === d.id ? "Approving…" : "Approve"}
                          </button>
                        )}
                        {d.status !== "rejected" && (
                          <button className="button small reject" disabled={working === d.id} onClick={() => setRejecting(d)}>
                            <IconClose size={16} />Reject
                          </button>
                        )}
                      </div>
                    )}
                    <MoreMenu items={[
                      ...(isDeptStaff(user) && user?.department_code === d.department_code && d.processing_state === "failed"
                        ? [{ label: "Try processing again", icon: <IconRetry size={16} />,
                             onClick: () => act(d.id, `/documents/${d.id}/reprocess`) }] : []),
                      ...(isHead(d) && d.status !== "archived"
                        ? [{ label: "Archive", icon: <IconArchive size={16} />, onClick: () => setArchiving(d) }] : []),
                    ]} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {previewing && <DocumentPreview doc={previewing} onClose={closePreview} />}
      {rejecting && <RejectDialog doc={rejecting} onCancel={() => setRejecting(null)} onDone={decided} />}
      {archiving && <ArchiveDialog doc={archiving} onCancel={() => setArchiving(null)} onDone={decided} />}
    </Shell>
  );
}
