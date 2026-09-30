import { apiGet } from "../services/apiClient";
import { useResource } from "./useResource";

export interface Features {
  debug_rag: boolean;
}

export function useFeatures(): Features {
  const { data } = useResource((s) => apiGet<Features>("/system/features", s), []);
  return data ?? { debug_rag: false };
}
