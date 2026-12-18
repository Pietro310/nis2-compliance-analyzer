import { systemService } from "../services/systemService";
import { useResource } from "./useResource";

export function useSystemStatus() {
  const { data, error, loading, refresh } = useResource((signal) => systemService.getStatus(signal), [],
    { intervalMs: 15_000 });
  return { status: data, error, loading, refresh };
}
