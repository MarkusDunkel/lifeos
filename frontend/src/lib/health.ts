import { queryOptions } from "@tanstack/react-query";
import { api } from "./api";

/** `preview`: a pull request preview of the software factory (invented vault, no outside services). */
export type Health = { status: string; version: string; preview?: boolean };

export const healthQuery = queryOptions({
  queryKey: ["health"],
  queryFn: () => api<Health>("/api/health"),
  staleTime: Infinity,
});
