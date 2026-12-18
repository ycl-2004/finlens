import type { components } from "../../api/schema";
import type { TermKey } from "../../glossary/terms";

export type Company = components["schemas"]["CompanyMatch"];
export type Coverage = Company["coverage"];
export const COVERAGE = ["full", "partial", "stale", "none"] as const satisfies readonly Coverage[];
export const PAGE_SIZE = 50;

/**
 * The screening figures shown as columns, in order. Each is labelled and explained by its glossary entry.
 * A label says TTM where the figure covers the last four quarters; the others are of the last fiscal year.
 */
export const METRIC_COLUMNS = [
  "market_cap_usd",
  "ttm_pe_ratio",
  "ttm_revenue_usd",
  "revenue_yoy_pct",
  "gross_margin_pct",
  "net_margin_pct",
  "roe_pct",
  "debt_to_equity",
] as const satisfies readonly TermKey[];

type Order = "asc" | "desc";
export type Sort = { by: string; order: Order };

/** What the page shows, kept in the address so that a reload or a shared link shows the same. */
export type View = {
  q: string;
  coverage: Coverage[];
  sector: string;
  industry: string;
  /** `null`: the usual order for the search, see `sortOf`. */
  sort: Sort | null;
  page: number;
};

const SORTABLE: readonly string[] = ["relevance", "ticker", "company_name", ...METRIC_COLUMNS];
const isCoverage = (value: string): value is Coverage => (COVERAGE as readonly string[]).includes(value);

export function readView(params: URLSearchParams): View {
  const by = params.get("sort");
  const page = Number(params.get("page"));
  return {
    q: params.get("q") ?? "",
    coverage: params.getAll("coverage").filter(isCoverage),
    sector: params.get("sector") ?? "",
    industry: params.get("industry") ?? "",
    sort: by !== null && SORTABLE.includes(by) ? { by, order: params.get("order") === "desc" ? "desc" : "asc" } : null,
    page: Number.isInteger(page) && page > 0 ? page : 1,
  };
}

export function writeView(view: View): URLSearchParams {
  const params = new URLSearchParams();
  if (view.q) params.set("q", view.q);
  for (const level of view.coverage) params.append("coverage", level);
  if (view.sector) params.set("sector", view.sector);
  if (view.industry) params.set("industry", view.industry);
  if (view.sort) {
    params.set("sort", view.sort.by);
    params.set("order", view.sort.order);
  }
  if (view.page > 1) params.set("page", String(view.page));
  return params;
}

/** Largest companies first; best match first once something is typed. */
export const sortOf = (view: View): Sort =>
  view.sort ?? (view.q ? { by: "relevance", order: "asc" } : { by: "market_cap_usd", order: "desc" });

/** A second click on the sorted column turns the order round. Figures start with the largest, names with A. */
export function nextSort(view: View, by: string, numeric: boolean): Sort {
  const now = sortOf(view);
  if (now.by === by) return { by, order: now.order === "asc" ? "desc" : "asc" };
  return { by, order: numeric ? "desc" : "asc" };
}
