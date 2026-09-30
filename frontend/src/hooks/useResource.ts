import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../services/apiClient";

interface Options<T> {
  /** Poll every `intervalMs` while this returns true (e.g. a job is running). */
  pollWhile?: (data: T) => boolean;
  /** Poll unconditionally at this interval. */
  intervalMs?: number;
}

/** Load a resource, expose loading/error state, refresh on demand, optional polling. */
export function useResource<T>(fetcher: (signal: AbortSignal) => Promise<T>, deps: unknown[], options: Options<T> = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const controller = useRef<AbortController | null>(null);
  const optionsRef = useRef(options);
  optionsRef.current = options;

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(fetcher, deps);

  const refresh = useCallback(async () => {
    controller.current?.abort();
    const ctrl = new AbortController();
    controller.current = ctrl;
    setLoading(true);
    try {
      setData(await load(ctrl.signal));
      setError(null);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
    } finally {
      if (controller.current === ctrl) setLoading(false);
    }
  }, [load]);

  useEffect(() => {
    void refresh();
    return () => controller.current?.abort();
  }, [refresh]);

  const { pollWhile, intervalMs } = options;
  const shouldPoll = intervalMs != null || (data != null && pollWhile != null && pollWhile(data));
  useEffect(() => {
    if (!shouldPoll) return;
    const id = window.setInterval(() => void refresh(), intervalMs ?? 2000);
    return () => window.clearInterval(id);
  }, [shouldPoll, intervalMs, refresh]);

  return { data, error, loading, refresh, setData };
}
