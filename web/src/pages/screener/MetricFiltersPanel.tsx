import { useState } from "react";

import { count, figure } from "../../format";
import { Term } from "../../glossary/Term";
import { TERMS } from "../../glossary/terms";
import {
  ALL_SCREEN_METRICS,
  type FilterOp,
  type MetricSpec,
  type NumericFilter,
  type ScreenMetricKey,
  SCREEN_METRIC_UNITS,
} from "./view";

const GROUPS: readonly MetricSpec["group"][] = [
  "Size",
  "Valuation",
  "Scale",
  "Growth & Margins",
  "Returns & Leverage",
];

const OP_SYMBOL: Record<FilterOp, string> = {
  lt: "<",
  lte: "≤",
  eq: "=",
  gte: "≥",
  gt: ">",
};

export function formatFilterChip(f: NumericFilter): string {
  const label = TERMS[f.metric].en;
  const val = figure(f.value, SCREEN_METRIC_UNITS[f.metric]);
  return `${label} ${OP_SYMBOL[f.op]} ${val}`;
}

function unitSuffix(spec: MetricSpec, scale: "B" | "M"): string {
  if (spec.unit === "USD") return `$${scale}`;
  if (spec.unit === "pct") return "%";
  if (spec.unit === "multiple") return "x";
  return "";
}

function toDisplay(value: number | undefined, spec: MetricSpec, scale: "B" | "M"): string {
  if (value === undefined) return "";
  if (spec.unit !== "USD") return String(value);
  const div = scale === "B" ? 1e9 : 1e6;
  return String(Number((value / div).toFixed(4)));
}

function fromDisplay(raw: string, spec: MetricSpec, scale: "B" | "M"): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return null;
  if (spec.unit !== "USD") return parsed;
  return parsed * (scale === "B" ? 1e9 : 1e6);
}

type Props = {
  filters: readonly NumericFilter[];
  metricCounts: Record<string, number> | undefined;
  onChange: (next: NumericFilter[]) => void;
  onClose: () => void;
};

/** Collapsible 16-metric range filter panel backed directly by API `filter=metric:op:value` params. */
export function MetricFiltersPanel({ filters, metricCounts, onChange, onClose }: Props) {
  const [scales, setScales] = useState<Partial<Record<ScreenMetricKey, "B" | "M">>>({});

  // Local draft strings keyed by `${metric}:gte` / `${metric}:lte`, seeded from active filters
  const [drafts, setDrafts] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const spec of ALL_SCREEN_METRICS) {
      const scale = spec.defaultScale ?? "B";
      const min = filters.find((f) => f.metric === spec.key && (f.op === "gte" || f.op === "gt"));
      const max = filters.find((f) => f.metric === spec.key && (f.op === "lte" || f.op === "lt"));
      if (min) init[`${spec.key}:gte`] = toDisplay(min.value, spec, scale);
      if (max) init[`${spec.key}:lte`] = toDisplay(max.value, spec, scale);
    }
    return init;
  });

  const scaleOf = (spec: MetricSpec): "B" | "M" => scales[spec.key] ?? spec.defaultScale ?? "B";

  const applyAll = () => {
    // Preserve any exotic `eq` filters set via URL while replacing gte/lte/gt/lt bounds from the form
    const kept = filters.filter((f) => f.op === "eq");
    const next: NumericFilter[] = [...kept];
    for (const spec of ALL_SCREEN_METRICS) {
      const sc = scaleOf(spec);
      const minVal = fromDisplay(drafts[`${spec.key}:gte`] ?? "", spec, sc);
      const maxVal = fromDisplay(drafts[`${spec.key}:lte`] ?? "", spec, sc);
      if (minVal !== null) next.push({ metric: spec.key, op: "gte", value: minVal });
      if (maxVal !== null) next.push({ metric: spec.key, op: "lte", value: maxVal });
    }
    onChange(next.slice(0, 32));
  };

  const resetAll = () => {
    setDrafts({});
    onChange([]);
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        applyAll();
      }}
      className="rounded-lg border border-line bg-surface px-4 py-3.5"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[13px] font-semibold">Numeric metric filters</h2>
          <p className="text-[12px] text-muted">
            Missing values fail numeric comparisons. Monetary inputs scale by $B or $M; percentages use percentage points.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {filters.length > 0 ? (
            <button
              type="button"
              onClick={resetAll}
              className="h-7 rounded-md border border-line px-2.5 text-[12px] text-muted hover:text-ink"
            >
              Reset metrics
            </button>
          ) : null}
          <button
            type="submit"
            className="h-7 rounded-md bg-accent px-3 text-[12px] font-medium text-white hover:brightness-95"
          >
            Apply filters
          </button>
          <button
            type="button"
            onClick={onClose}
            className="h-7 rounded-md border border-line px-2.5 text-[12px] text-muted hover:text-ink"
          >
            Done
          </button>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {GROUPS.map((group) => (
          <fieldset key={group} className="min-w-0">
            <legend className="mb-1.5 text-[11.5px] font-semibold tracking-wide text-muted uppercase">{group}</legend>
            <div className="space-y-1.5">
              {ALL_SCREEN_METRICS.filter((m) => m.group === group).map((spec) => {
                const sc = scaleOf(spec);
                const avail = metricCounts?.[spec.key];
                const suffix = unitSuffix(spec, sc);
                return (
                  <div key={spec.key} className="flex items-center justify-between gap-2 text-[12px]">
                    <div className="min-w-0 truncate">
                      <Term k={spec.key}>{TERMS[spec.key].en}</Term>
                      {avail !== undefined ? (
                        <span className="ml-1 text-[11px] tabular-nums text-faint">({count(avail)})</span>
                      ) : null}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`${TERMS[spec.key].en} minimum`}
                        placeholder="Min"
                        value={drafts[`${spec.key}:gte`] ?? ""}
                        onChange={(e) => setDrafts((d) => ({ ...d, [`${spec.key}:gte`]: e.target.value }))}
                        className="h-7 w-[68px] rounded border border-line bg-surface px-1.5 text-right tabular-nums outline-none focus-visible:border-accent"
                      />
                      <span className="text-faint">–</span>
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`${TERMS[spec.key].en} maximum`}
                        placeholder="Max"
                        value={drafts[`${spec.key}:lte`] ?? ""}
                        onChange={(e) => setDrafts((d) => ({ ...d, [`${spec.key}:lte`]: e.target.value }))}
                        className="h-7 w-[68px] rounded border border-line bg-surface px-1.5 text-right tabular-nums outline-none focus-visible:border-accent"
                      />
                      {spec.unit === "USD" ? (
                        <button
                          type="button"
                          title="Switch between billions ($B) and millions ($M)"
                          onClick={() => setScales((s) => ({ ...s, [spec.key]: sc === "B" ? "M" : "B" }))}
                          className="h-7 w-9 rounded border border-line bg-page text-[11px] font-medium text-muted hover:text-ink"
                        >
                          {suffix}
                        </button>
                      ) : (
                        <span className="inline-block w-9 text-center text-[11px] text-faint">{suffix || "ratio"}</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </fieldset>
        ))}
      </div>
    </form>
  );
}
