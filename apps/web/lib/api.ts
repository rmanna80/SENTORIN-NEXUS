"use client";
import { useAuth } from "./store";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const API_URL = API_BASE + "/api/v1";

export class ApiError extends Error {
  status: number;
  details: unknown;
  constructor(status: number, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

type Opts = { method?: string; body?: unknown; form?: FormData; params?: Record<string, string | number | boolean | undefined | null>; headers?: Record<string, string> };

function url(path: string, params?: Opts["params"]) {
  const u = new URL(API_URL + path);
  for (const [k, v] of Object.entries(params || {})) if (v !== undefined && v !== null && v !== "") u.searchParams.set(k, String(v));
  return u.toString();
}

async function raw(path: string, opts: Opts = {}): Promise<Response> {
  const { csrf, user } = useAuth.getState();
  const headers: Record<string, string> = { "X-Nexus-Client": "web", ...(opts.headers || {}) };
  const method = opts.method || (opts.form || opts.body !== undefined ? "POST" : "GET");
  if (csrf && method !== "GET" && method !== "HEAD") headers["X-CSRF-Token"] = csrf;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(url(path, opts.params), { method, headers, body, cache: "no-store", credentials: "include" });
  } catch {
    throw new ApiError(0, `Cannot reach the NEXUS API at ${API_BASE}. Check that the API is running and that its terminal shows no start-up error.`);
  }
  if (res.status === 401 && user) useAuth.getState().clear();
  if (!res.ok) {
    let message = res.statusText;
    let details: unknown;
    try {
      const j = await res.json();
      const m = j?.error?.message;
      message = typeof m === "string" ? m : m?.message || message;
      details = j?.error?.details ?? m;
    } catch { /* non-JSON error body */ }
    throw new ApiError(res.status, message, details);
  }
  return res;
}

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const res = await raw(path, opts);
  return res.json() as Promise<T>;
}

/** Authenticated binary fetch (images, media, exports). Returns an object URL plus response headers. */
export async function apiBlob(path: string, opts: Opts = {}): Promise<{ url: string; blob: Blob; headers: Headers }> {
  const res = await raw(path, opts);
  const blob = await res.blob();
  return { url: URL.createObjectURL(blob), blob, headers: res.headers };
}

export async function download(path: string, fallbackName: string, opts: Opts = {}) {
  const { url: href, headers } = await apiBlob(path, opts);
  const cd = headers.get("content-disposition") || "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] || fallbackName;
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 5000);
}
