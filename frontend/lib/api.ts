// Talks to the PartsDesk API.
//
// The access token lives only in memory (never localStorage), so a malicious script cannot read it from
// storage. Staying logged in is done by the refresh cookie, which is httpOnly: page scripts cannot read it.
// When the access token expires (15 minutes) the next call gets a 401, refreshes once, and retries.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Role = "staff" | "engineer" | "dept_rep" | "dept_head" | "management" | "admin";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  department_code: string;
  department_name: string;
}

export interface Session {
  access_token: string;
  expires_in: number;
  user: User;
}

export class ApiError extends Error {
  status: number;
  problems: { field: string; problem: string }[];
  constructor(status: number, message: string, problems: { field: string; problem: string }[] = []) {
    super(message);
    this.status = status;
    this.problems = problems;
  }
}

let accessToken: string | null = null;
let refreshing: Promise<Session | null> | null = null;
let onLoggedOut: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function whenLoggedOut(callback: () => void) {
  onLoggedOut = callback;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Get a new access token from the refresh cookie. Only one refresh runs at a time. */
export function refreshSession(): Promise<Session | null> {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        let resp = await fetch(`${API_URL}/auth/refresh`, { method: "POST", credentials: "include" });
        if (resp.status === 401) {
          // Another tab may have just refreshed and set a new cookie; try once more with it
          await sleep(400);
          resp = await fetch(`${API_URL}/auth/refresh`, { method: "POST", credentials: "include" });
        }
        if (!resp.ok) {
          accessToken = null;
          return null;
        }
        const session = (await resp.json()) as Session;
        accessToken = session.access_token;
        return session;
      } catch {
        return null;
      } finally {
        setTimeout(() => {
          refreshing = null;
        }, 0);
      }
    })();
  }
  return refreshing;
}

async function readError(resp: Response): Promise<ApiError> {
  try {
    const body = await resp.json();
    const detail = typeof body.detail === "string" ? body.detail : "Something went wrong.";
    return new ApiError(resp.status, detail, Array.isArray(body.problems) ? body.problems : []);
  } catch {
    return new ApiError(resp.status, resp.status >= 500 ? "The server had a problem. Try again." : "Request failed.");
  }
}

interface Options {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  json?: unknown;
  form?: FormData;
  retry?: boolean;
}

export async function api<T>(path: string, { method = "GET", json, form, retry = true }: Options = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (json !== undefined) headers["Content-Type"] = "application/json";

  let resp: Response;
  try {
    resp = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      credentials: "include",
      body: form ?? (json !== undefined ? JSON.stringify(json) : undefined),
    });
  } catch {
    throw new ApiError(0, "Cannot reach PartsDesk. Check your connection, or whether the API is running.");
  }

  if (resp.status === 401 && retry && !path.startsWith("/auth/login") && !path.startsWith("/auth/refresh")) {
    const session = await refreshSession();
    if (session) return api<T>(path, { method, json, form, retry: false });
    onLoggedOut?.();
  }
  if (!resp.ok) throw await readError(resp);
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

/** Download a file that needs the login token (e.g. an approved document). */
export async function downloadFile(path: string, fileName: string) {
  const resp = await fetch(`${API_URL}${path}`, {
    headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    credentials: "include",
  });
  if (!resp.ok) throw await readError(resp);
  const url = URL.createObjectURL(await resp.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
