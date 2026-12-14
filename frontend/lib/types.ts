export interface Source {
  kind: "document" | "erp";
  document_id: string | null;
  document_title: string | null;
  erp_doctype: string | null;
  erp_name: string | null;
  snippet: string | null;
}

export interface Message {
  id: string;
  author_type: "requester" | "staff" | "ai" | "system";
  author_name: string | null;
  body: string;
  is_internal: boolean;
  created_at: string;
  sources: Source[];
}

export interface Ticket {
  id: string;
  ticket_no: string;
  subject: string;
  question: string;
  status: string;
  priority: string | null;
  category: string | null;
  department_code: string | null;
  department_name: string | null;
  requester_id: string;
  requester_name: string;
  requester_department: string;
  assigned_to_name: string | null;
  ai_confidence: number | null;
  answer_accepted: boolean | null;
  sla_due_at: string | null;
  escalation_level: number;
  created_at: string;
  updated_at: string;
}

export interface TicketDetail extends Ticket {
  messages: Message[];
}

export interface Doc {
  id: string;
  title: string;
  description: string | null;
  department_code: string;
  sensitivity: string;
  is_technical: boolean;
  status: string;
  processing_state: string;
  processing_error: string | null;
  chunk_count: number;
  warnings: string[];
  file_name: string | null;
  file_size_bytes: number | null;
  uploaded_by_name: string | null;
  approved_by_name: string | null;
  created_at: string;
}

export interface Department {
  code: string;
  name: string;
}

/** PostgreSQL text timestamps ("2026-12-14 04:06:00.12+00") to a Date. */
export function parseTime(value: string | null): Date | null {
  if (!value) return null;
  const iso = value.replace(" ", "T").replace(/([+-]\d{2})$/, "$1:00");
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

const formatter = new Intl.DateTimeFormat("en-MY", {
  timeZone: "Asia/Kuala_Lumpur",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatTime(value: string | null): string {
  const date = parseTime(value);
  return date ? formatter.format(date) : "";
}

export function isOverdue(ticket: Ticket): boolean {
  const due = parseTime(ticket.sla_due_at);
  return !!due && due.getTime() < Date.now() && !["resolved", "closed", "ai_answered"].includes(ticket.status);
}

export const STATUS_LABEL: Record<string, string> = {
  new: "AI is working",
  ai_answered: "Answered by AI",
  escalated: "With department",
  in_progress: "In progress",
  waiting_on_requester: "Waiting for you",
  resolved: "Resolved",
  closed: "Closed",
};
