"use client";

import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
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

export default function DocumentsPage() {
  const { user } = useAuth();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(
    () => api<Doc[]>(`/documents?limit=200${status ? `&status=${status}` : ""}`).then(setDocs).catch(setError),
    [status],
  );
  useEffect(() => { load(); }, [load]);

  // Refresh while something is still being read
  useEffect(() => {
    if (!docs?.some((d) => d.processing_state === "pending" || d.processing_state === "processing")) return;
    const timer = setTimeout(load, 3000);
    return () => clearTimeout(timer);
  }, [docs, load]);

  const isHead = (d: Doc) => user?.role === "dept_head" && user.department_code === d.department_code;
  const act = (path: string, json?: unknown) => api(path, { method: "POST", json }).then(load).catch(setError);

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
          <thead><tr><th>Title</th><th>Dept</th><th>Who may read</th><th>State</th><th>Uploaded</th><th></th></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>
                  <strong>{d.title}</strong>{d.is_technical && <span className="badge">technical</span>}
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
                  <button className="link-button" onClick={() => downloadFile(`/documents/${d.id}/file`, d.file_name ?? "document").catch(setError)}>
                    Download
                  </button>
                  {isHead(d) && ["pending_approval", "draft", "rejected"].includes(d.status) && d.processing_state === "ready" && (
                    <button className="link-button" onClick={() => act(`/documents/${d.id}/approve`)}>Approve</button>
                  )}
                  {isHead(d) && ["pending_approval", "draft"].includes(d.status) && (
                    <button className="link-button" onClick={() => {
                      const reason = window.prompt("Why is it rejected? The uploader will see this.");
                      if (reason && reason.trim().length >= 5) act(`/documents/${d.id}/reject`, { reason: reason.trim() });
                    }}>Reject</button>
                  )}
                  {isHead(d) && d.status !== "archived" && (
                    <button className="link-button" onClick={() => window.confirm("Take this document out of use?") && act(`/documents/${d.id}/archive`)}>
                      Archive
                    </button>
                  )}
                  {isDeptStaff(user) && user?.department_code === d.department_code && d.processing_state === "failed" && (
                    <button className="link-button" onClick={() => act(`/documents/${d.id}/reprocess`)}>Try again</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Shell>
  );
}
