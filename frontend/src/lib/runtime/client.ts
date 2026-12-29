import { API_BASE } from "../config";
import { accessToken, supabase } from "../supabase";

/** Error for every v3 runtime call. status 0 = network failure. */
export class RuntimeError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfterSeconds: number | null;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, retryAfterSeconds: number | null = null, details: unknown = null) {
    super(message);
    this.name = "RuntimeError";
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
    this.details = details;
  }
}

/** Network, timeout, rate-limit and server failures may succeed later; validation/auth failures will not. */
export function isRetryable(e: unknown): boolean {
  if (!(e instanceof RuntimeError)) return true;
  return e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;
}

/** Supabase user id of the signed-in session; used to scope everything stored on the device. */
export async function currentAccount(): Promise<string> {
  if (!supabase) throw new RuntimeError(401, "session", "Sign in to use BiteMe.ai background features.");
  const { data, error } = await supabase.auth.getSession();
  const id = data.session?.user.id;
  if (error || !id) throw new RuntimeError(401, "session", "Your session has expired. Reload BiteMe.ai to continue.");
  return id;
}

function retryAfter(value: string | null): number | null {
  if (!value) return null;
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

async function errorFrom(res: Response): Promise<RuntimeError> {
  let code = `http_${res.status}`;
  let message = `Request failed (${res.status})`;
  let details: unknown = null;
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object") {
      const b = body as { error?: { code?: unknown; message?: unknown; details?: unknown }; detail?: unknown };
      if (b.error) {
        if (typeof b.error.code === "string") code = b.error.code;
        if (typeof b.error.message === "string") message = b.error.message;
        details = b.error.details ?? null;
      } else if (typeof b.detail === "string") {
        message = b.detail;
      } else if (b.detail && typeof b.detail === "object") {
        const d = b.detail as { code?: unknown };
        if (typeof d.code === "string") code = d.code;
        details = b.detail;
      }
    }
  } catch {
    /* body was not JSON */
  }
  return new RuntimeError(res.status, code, message, retryAfter(res.headers.get("Retry-After")), details);
}

/**
 * Authenticated request to `${API_BASE}/api${path}`. When `owner` is given the call is refused if the
 * signed-in account changed (prevents one account's queued writes being sent with another's token).
 */
export async function request(path: string, init: RequestInit = {}, owner?: string): Promise<Response> {
  const token = await accessToken();
  if (!token) throw new RuntimeError(401, "session", "Sign in to use BiteMe.ai background features.");
  if (owner && (await currentAccount()) !== owner) {
    throw new RuntimeError(401, "session_changed", "You signed in with a different account.");
  }
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body !== undefined && init.body !== null && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api${path}`, { ...init, headers });
  } catch (e) {
    if (init.signal?.aborted) throw e;
    throw new RuntimeError(0, "network", "Can't reach BiteMe.ai. Check your connection and try again.");
  }
  if (!res.ok) throw await errorFrom(res);
  return res;
}

export async function requestJson<T>(path: string, init: RequestInit = {}, owner?: string): Promise<T> {
  const res = await request(path, init, owner);
  return (await res.json()) as T;
}
