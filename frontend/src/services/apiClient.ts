import type { ApiErrorBody } from "../types/api";

/** Error raised for any non-2xx API response or network failure. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId?: string;

  constructor(message: string, code: string, status: number, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

const BASE = "/api";

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { signal, headers: { Accept: "application/json" } });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError("Backend non raggiungibile. Verificare che il server FastAPI sia avviato.",
      "BACKEND_UNREACHABLE", 0);
  }
  if (!res.ok) {
    let body: ApiErrorBody | null = null;
    try {
      body = (await res.json()) as ApiErrorBody;
    } catch {
      /* non-JSON error (e.g. proxy error when the backend is down) */
    }
    if (body?.error) {
      throw new ApiError(body.error.message, body.error.code, res.status, body.error.request_id);
    }
    const code = res.status >= 500 ? "BACKEND_UNREACHABLE" : "HTTP_ERROR";
    throw new ApiError(
      res.status >= 500 ? "Backend non raggiungibile o in errore." : `Errore HTTP ${res.status}`,
      code, res.status);
  }
  return (await res.json()) as T;
}
