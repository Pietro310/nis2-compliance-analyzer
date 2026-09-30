import type { SystemStatus } from "../types/system";
import { apiGet } from "./apiClient";

export const systemService = {
  getStatus: (signal?: AbortSignal) => apiGet<SystemStatus>("/system/status", signal),
};
