import { queryOptions } from "@tanstack/react-query";

import { answer, api } from "./client";
import type { components, operations } from "./schema";

export type RunStatus = components["schemas"]["ReportStatus"];
export type RunQuery = NonNullable<operations["list_runs_api_runs_get"]["parameters"]["query"]>;

/** Requests more than one page reads, so that they share one cached answer. */

export const health = queryOptions({
  queryKey: ["health"],
  queryFn: () => answer(api.GET("/health")),
});

export const marketStatus = queryOptions({
  queryKey: ["companies", "refresh", "status"],
  queryFn: () => answer(api.GET("/api/companies/refresh/status")),
});

/** Every key of a report starts with "runs", so that a finished run refreshes all of them at once. */
export const runStatus = (id: string) =>
  queryOptions({
    queryKey: ["runs", id, "status"],
    queryFn: () => answer(api.GET("/api/runs/{run_id}/status", { params: { path: { run_id: id } } })),
  });

export const savedRun = (id: string) =>
  queryOptions({
    queryKey: ["runs", id, "report"],
    queryFn: () => answer(api.GET("/api/runs/{run_id}", { params: { path: { run_id: id } } })),
  });

export const activeRuns = queryOptions({
  queryKey: ["runs", "active"],
  queryFn: () => answer(api.GET("/api/runs/active")),
});

/** One page of the history. The number of matches and where they were read from come in headers. */
export const runHistory = (query: RunQuery) =>
  queryOptions({
    queryKey: ["runs", "history", query],
    queryFn: async () => {
      const call = api.GET("/api/runs", { params: { query } });
      const items = await answer(call);
      const { headers } = (await call).response;
      return {
        items,
        total: Number(headers.get("X-Total-Count") ?? items.length),
        fromMemory: headers.get("X-Run-Source") === "memory",
      };
    },
  });

/** What a report costs and how long it takes, as last measured. */
export const reportEstimate = queryOptions({
  queryKey: ["report-estimate"],
  queryFn: () => answer(api.GET("/api/llmops/report-estimate")),
  staleTime: Infinity,
});
