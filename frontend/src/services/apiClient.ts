import type { ApiErrorBody } from "../types/api";

/** Error raised for any non-2xx API response or network failure. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId?: string;
  readonly details?: unknown;

  constructor(message: string, code: string, status: number, requestId?: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
    this.details = details;
  }

  /** Field-level validation messages returned by the backend, if any. */
  get fieldErrors(): { field: string; message: string }[] {
    const d = this.details as { errors?: { field: string; message: string }[] } | undefined;
    return d?.errors ?? [];
  }
}

const BASE = "/api";

async function request<T>(method: string, path: string, body?: BodyInit, json = false,
  signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      body,
      signal,
      headers: { Accept: "application/json", ...(json ? { "Content-Type": "application/json" } : {}) },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError("Backend non raggiungibile. Verificare che il server FastAPI sia avviato.",
      "BACKEND_UNREACHABLE", 0);
  }
  if (!res.ok) {
    let payload: ApiErrorBody | null = null;
    try {
      payload = (await res.json()) as ApiErrorBody;
    } catch {
      /* non-JSON error (e.g. proxy error when the backend is down) */
    }
    if (payload?.error) {
      throw new ApiError(payload.error.message, payload.error.code, res.status, payload.error.request_id,
        payload.error.details);
    }
    const code = res.status >= 500 ? "BACKEND_UNREACHABLE" : "HTTP_ERROR";
    throw new ApiError(
      res.status >= 500 ? "Backend non raggiungibile o in errore." : `Errore HTTP ${res.status}`,
      code, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const apiGet = <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, undefined, false, signal);
export const apiPostJson = <T>(path: string, data?: unknown) =>
  request<T>("POST", path, data === undefined ? undefined : JSON.stringify(data), true);
export const apiPatch = <T>(path: string, data: unknown) => request<T>("PATCH", path, JSON.stringify(data), true);
export const apiDelete = (path: string) => request<void>("DELETE", path);
export const apiPostForm = <T>(path: string, form: FormData) => request<T>("POST", path, form);
