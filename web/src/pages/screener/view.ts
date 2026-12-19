import type { components } from "../../api/schema";
import type { Unit } from "../../format";
import type { TermKey } from "../../glossary/terms";

export type Company = components["schemas"]["CompanyMatch"];
export type Coverage = Company["coverage"];
export const COVERAGE = ["full", "partial", "stale", "none"] as const satisfies readonly Coverage[];
export const PAGE_SIZE = 50;

/** Default 8 screening columns shown at rest. Labels say TTM for 4-quarter figures, else last FY. */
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

export type ScreenMetricKey =
  | (typeof METRIC_COLUMNS)[number]
  | "pe_ratio"
  | "ps_ratio"
  | "revenue_usd"
  | "net_income_usd"
  | "free_cash_flow_usd"
  | "operating_margin_pct"
  | "ttm_net_income_usd"
  | "ttm_gross_margin_pct";

export type MetricSpec = {
  key: ScreenMetricKey;
  unit: Unit;
  group: "Size" | "Valuation" | "Scale" | "Growth & Margins" | "Returns & Leverage";
  defaultScale?: "B" | "M";
};

/** All 16 backend `SCREEN_METRICS` in display order, matching `src/finlens/domain/screener.py`. */
export const ALL_SCREEN_METRICS: readonly MetricSpec[] = [
  { key: "market_cap_usd", unit: "USD", group: "Size", defaultScale: "B" },
  { key: "ttm_pe_ratio", unit: "multiple", group: "Valuation" },
  { key: "pe_ratio", unit: "multiple", group: "Valuation" },
  { key: "ps_ratio", unit: "multiple", group: "Valuation" },
  { key: "ttm_revenue_usd", unit: "USD", group: "Scale", defaultScale: "B" },
  { key: "revenue_usd", unit: "USD", group: "Scale", defaultScale: "B" },
  { key: "ttm_net_income_usd", unit: "USD", group: "Scale", defaultScale: "B" },
  { key: "net_income_usd", unit: "USD", group: "Scale", defaultScale: "B" },
  { key: "free_cash_flow_usd", unit: "USD", group: "Scale", defaultScale: "B" },
  { key: "revenue_yoy_pct", unit: "pct", group: "Growth & Margins" },
  { key: "ttm_gross_margin_pct", unit: "pct", group: "Growth & Margins" },
  { key: "gross_margin_pct", unit: "pct", group: "Growth & Margins" },
  { key: "operating_margin_pct", unit: "pct", group: "Growth & Margins" },
  { key: "net_margin_pct", unit: "pct", group: "Growth & Margins" },
  { key: "roe_pct", unit: "pct", group: "Returns & Leverage" },
  { key: "debt_to_equity", unit: "ratio", group: "Returns & Leverage" },
];

export const SCREEN_METRIC_UNITS: Record<ScreenMetricKey, Unit> = Object.fromEntries(
  ALL_SCREEN_METRICS.map((m) => [m.key, m.unit]),
) as Record<ScreenMetricKey, Unit>;

export const FILTER_OPS = ["lt", "lte", "eq", "gte", "gt"] as const;
export type FilterOp = (typeof FILTER_OPS)[number];

export type NumericFilter = {
  metric: ScreenMetricKey;
  op: FilterOp;
  value: number;
};

type Order = "asc" | "desc";
export type Sort = { by: string; order: Order };

/** What the screener shows, kept in the URL so a reload or bookmark opens the exact same view. */
export type View = {
  q: string;
  coverage: Coverage[];
  sector: string;
  industry: string;
  ttmOnly: boolean;
  filters: NumericFilter[];
  /** `null`: default order for the current query, see `sortOf`. */
  sort: Sort | null;
  page: number;
};

const ALL_METRIC_KEYS: readonly string[] = ALL_SCREEN_METRICS.map((m) => m.key);
const SORTABLE: readonly string[] = ["relevance", "ticker", "company_name", ...ALL_METRIC_KEYS];
const isMetric = (value: string): value is ScreenMetricKey => ALL_METRIC_KEYS.includes(value);
const isOp = (value: string): value is FilterOp => (FILTER_OPS as readonly string[]).includes(value);

function parseFilters(raw: string[]): NumericFilter[] {
  const out: NumericFilter[] = [];
  for (const spec of raw) {
    if (out.length >= 32) break;
    const parts = spec.split(":");
    if (parts.length !== 3) continue;
    const [metric, op, numStr] = parts;
    if (!metric || !op || !numStr || !numStr.trim()) continue;
    const value = Number(numStr);
    if (!isMetric(metric) || !isOp(op) || !Number.isFinite(value)) continue;
    out.push({ metric, op, value });
  }
  return out;
}

export const serializeFilters = (filters: readonly NumericFilter[]): string[] =>
  filters.map((f) => `${f.metric}:${f.op}:${f.value}`);

export function readView(params: URLSearchParams): View {
  const by = params.get("sort");
  const page = Number(params.get("page"));
  const rawCoverage = params.getAll("coverage");
  return {
    q: params.get("q") ?? "",
    coverage: COVERAGE.filter((c) => rawCoverage.includes(c)),
    sector: params.get("sector") ?? "",
    industry: params.get("industry") ?? "",
    ttmOnly: params.get("ttm") === "true",
    filters: parseFilters(params.getAll("filter")),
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
  if (view.ttmOnly) params.set("ttm", "true");
  for (const spec of serializeFilters(view.filters)) params.append("filter", spec);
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

/** A second click on the sorted column reverses direction. Numbers start high-to-low, names A-to-Z. */
export function nextSort(view: View, by: string, numeric: boolean): Sort {
  const now = sortOf(view);
  if (now.by === by) return { by, order: now.order === "asc" ? "desc" : "asc" };
  return { by, order: numeric ? "desc" : "asc" };
}

/** Default 8 columns plus any additional metric currently sorted or filtered on. */
export function activeMetricColumns(view: View, sort: Sort): ScreenMetricKey[] {
  const cols: ScreenMetricKey[] = [...METRIC_COLUMNS];
  const push = (key: string) => {
    if (isMetric(key) && !cols.includes(key)) cols.push(key);
  };
  push(sort.by);
  for (const f of view.filters) push(f.metric);
  return cols;
}

/**
 * Transparent, editable filter presets that exclude ratios blown up by near-zero denominators
 * (e.g. SPACs with tiny equity topping ROE sorts). Values are never capped silently.
 */
export function thinBasePreset(sortBy: string): NumericFilter[] | null {
  switch (sortBy) {
    case "roe_pct":
      return [
        { metric: "revenue_usd", op: "gte", value: 10_000_000 },
        { metric: "market_cap_usd", op: "gte", value: 100_000_000 },
        { metric: "roe_pct", op: "lte", value: 200 },
      ];
    case "debt_to_equity":
      return [
        { metric: "revenue_usd", op: "gte", value: 10_000_000 },
        { metric: "market_cap_usd", op: "gte", value: 100_000_000 },
        { metric: "debt_to_equity", op: "lte", value: 20 },
      ];
    case "revenue_yoy_pct":
      return [
        { metric: "revenue_usd", op: "gte", value: 10_000_000 },
        { metric: "revenue_yoy_pct", op: "lte", value: 500 },
      ];
    case "pe_ratio":
      return [
        { metric: "net_income_usd", op: "gte", value: 1_000_000 },
        { metric: "pe_ratio", op: "lte", value: 200 },
      ];
    case "ttm_pe_ratio":
      return [
        { metric: "ttm_net_income_usd", op: "gte", value: 1_000_000 },
        { metric: "ttm_pe_ratio", op: "lte", value: 200 },
      ];
    case "ps_ratio":
      return [
        { metric: "revenue_usd", op: "gte", value: 10_000_000 },
        { metric: "ps_ratio", op: "lte", value: 100 },
      ];
    case "gross_margin_pct":
    case "operating_margin_pct":
    case "net_margin_pct":
      return [{ metric: "revenue_usd", op: "gte", value: 10_000_000 }];
    case "ttm_gross_margin_pct":
      return [{ metric: "ttm_revenue_usd", op: "gte", value: 10_000_000 }];
    default:
      return null;
  }
}

/** Merge preset conditions into current filters without duplicating an existing bound on the same metric+op. */
export function mergeFilters(current: readonly NumericFilter[], additions: readonly NumericFilter[]): NumericFilter[] {
  const next = [...current];
  for (const add of additions) {
    const idx = next.findIndex((f) => f.metric === add.metric && f.op === add.op);
    if (idx === -1) next.push(add);
  }
  return next.slice(0, 32);
}

export function isPresetActive(current: readonly NumericFilter[], preset: readonly NumericFilter[]): boolean {
  return preset.every((p) => current.some((c) => c.metric === p.metric && c.op === p.op));
}
