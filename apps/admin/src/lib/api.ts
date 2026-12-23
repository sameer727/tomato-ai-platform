/** Typed fetch helpers. All admin reads/writes go through here so auth and
 * error handling stay in one place; nothing invents data. */

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let authToken = localStorage.getItem("tomato_admin_token") || "";
let onUnauthorized: (() => void) | null = null;

export function setToken(token: string) {
  authToken = token;
  if (token) localStorage.setItem("tomato_admin_token", token);
  else localStorage.removeItem("tomato_admin_token");
}

export function getToken() {
  return authToken;
}

export function onAuthFailure(fn: () => void) {
  onUnauthorized = fn;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json", ...(init.headers as Record<string, string>) };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const res = await fetch(path, { ...init, headers });
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!res.ok) {
    if (res.status === 401 && path.startsWith("/api/admin/") && !path.endsWith("/auth/login")) {
      setToken("");
      onUnauthorized?.();
    }
    throw new ApiError(res.status, data?.error?.message || `Request failed (${res.status})`, data?.error?.code);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  put: <T>(path: string, body: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

export async function publicPost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data?.error?.message || `Request failed (${res.status})`, data?.error?.code);
  return data as T;
}

export async function publicGet<T>(path: string): Promise<T> {
  const res = await fetch(path);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data?.error?.message || `Request failed (${res.status})`, data?.error?.code);
  return data as T;
}

/** SSE reader for the gateway playground. Yields parsed chunks and a terminal event. */
export async function streamChat(body: unknown, apiKey: string, signal?: AbortSignal) {
  const res = await fetch("/v1/chat/completions", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
    body: JSON.stringify({ ...(body as object), stream: true, stream_options: { include_usage: true } }),
    signal,
  });
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, data?.error?.message || `Stream failed (${res.status})`, data?.error?.code);
  }
  return {
    headers: res.headers,
    reader: res.body.getReader(),
    decoder: new TextDecoder(),
  };
}
