"use client";

import { ApiError } from "@/lib/api";
import { STATUS_LABEL } from "@/lib/types";

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge status-${status}`}>{STATUS_LABEL[status] ?? status}</span>;
}

export function PriorityBadge({ priority }: { priority: string | null }) {
  if (!priority) return null;
  return <span className={`badge priority-${priority}`}>{priority}</span>;
}

export function SensitivityBadge({ level }: { level: string }) {
  return <span className={`badge sens-${level}`}>{level}</span>;
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="spinner" role="status">
      <span className="spinner-dot" /> {label}
    </div>
  );
}

/** Shows an API error the way the user can act on it, including which fields were wrong. */
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const err = error instanceof ApiError ? error : null;
  const message = err?.message ?? (error instanceof Error ? error.message : "Something went wrong.");
  return (
    <div className="alert alert-error" role="alert">
      {message}
      {err && err.problems.length > 0 && (
        <ul>
          {err.problems.map((p, i) => (
            <li key={i}>
              {p.field ? <strong>{p.field}: </strong> : null}
              {p.problem}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}
