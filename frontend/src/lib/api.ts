// API client. Requests go to same-origin /api/* (proxied to FastAPI by next.config rewrites).
// The session is an httpOnly cookie; mutating requests carry X-Requested-With for CSRF protection.

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

const BASE = "/api/v1";

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
  }
  return status === 0 ? "Network error — is the API running?" : `Request failed (${status})`;
}

async function handle<T>(res: Response): Promise<T> {
  const ct = res.headers.get("content-type") ?? "";
  const body = ct.includes("application/json") ? await res.json().catch(() => null) : null;
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      // Full reload on session expiry is deliberate: it discards all cached client state.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`);
    }
    throw new ApiError(res.status, messageFrom(body, res.status), body);
  }
  return body as T;
}

export async function fetcher<T = unknown>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path.startsWith("/api") ? path : BASE + path, { credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "Network error — is the API running?");
  }
  return handle<T>(res);
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Requested-With": "FinRegAI" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Network error — is the API running?");
  }
  return handle<T>(res);
}

export const api = {
  get: fetcher,
  post: <T = unknown>(path: string, body?: unknown) => send<T>("POST", path, body ?? {}),
  patch: <T = unknown>(path: string, body: unknown) => send<T>("PATCH", path, body),
  put: <T = unknown>(path: string, body: unknown) => send<T>("PUT", path, body),
  del: <T = unknown>(path: string) => send<T>("DELETE", path),
  async upload<T = unknown>(path: string, form: FormData): Promise<T> {
    let res: Response;
    try {
      res = await fetch(BASE + path, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-Requested-With": "FinRegAI" },
        body: form,
      });
    } catch {
      throw new ApiError(0, "Network error — is the API running?");
    }
    return handle<T>(res);
  },
  /** Same-origin download link (cookie-authenticated GET). */
  href: (path: string) => BASE + path,
};

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}
