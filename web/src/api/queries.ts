import { queryOptions } from "@tanstack/react-query";

import { answer, api } from "./client";

/** Requests more than one page reads, so that they share one cached answer. */

export const health = queryOptions({
  queryKey: ["health"],
  queryFn: () => answer(api.GET("/health")),
});

export const marketStatus = queryOptions({
  queryKey: ["companies", "refresh", "status"],
  queryFn: () => answer(api.GET("/api/companies/refresh/status")),
});
