import { useEffect, useState } from "react";

import { count } from "../../format";
import { Term } from "../../glossary/Term";
import { TERMS } from "../../glossary/terms";
import { formatFilterChip, MetricFiltersPanel } from "./MetricFiltersPanel";
import { COVERAGE, type NumericFilter, type View } from "./view";

type Counts = Record<string, number> | undefined;

type Props = {
  view: View;
  /** `typing`: replace the address entry, so that Back does not step through every keystroke. */
  change: (patch: Partial<View>, typing?: boolean) => void;
  /** Companies per choice, each counted without that control's own choice. */
  coverage: Counts;
  sectors: Counts;
  industries: Counts;
  metricCounts: Counts;
};

const CONTROL = "h-8 rounded-md border border-line bg-surface px-2.5 outline-none focus-visible:border-accent";

function Choice({
  label,
  all,
  value,
  counts,
  onChange,
}: {
  label: string;
  all: string;
  value: string;
  counts: Counts;
  onChange: (value: string) => void;
}) {
  // The chosen value stays listed while its count is loading or zero
  const names = Object.keys(counts ?? {});
  if (value && !names.includes(value)) names.push(value);
  names.sort((a, b) => (counts?.[b] ?? 0) - (counts?.[a] ?? 0) || a.localeCompare(b));
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className={`${CONTROL} max-w-[230px]`}
    >
      <option value="">{all}</option>
      {names.map((name) => (
        <option key={name} value={name}>
          {name} ({count(counts?.[name] ?? 0)})
        </option>
      ))}
    </select>
  );
}

/** Search box, coverage levels, sector, industry, TTM toggle and 16-metric numeric filters. */
export function Filters({ view, change, coverage, sectors, industries, metricCounts }: Props) {
  const [text, setText] = useState(view.q);
  const [metricsOpen, setMetricsOpen] = useState(false);
  const typed = text.trim();

  // The address changed from outside the box (Back, Clear): show what it says
  useEffect(() => {
    setText((now) => (now.trim() === view.q ? now : view.q));
  }, [view.q]);
  // Search a moment after the typing stops
  useEffect(() => {
    if (typed === view.q) return;
    const timer = setTimeout(() => change({ q: typed }, true), 250);
    return () => clearTimeout(timer);
  }, [typed, view.q, change]);

  const toggle = (level: (typeof COVERAGE)[number]) =>
    change({ coverage: COVERAGE.filter((c) => (c === level ? !view.coverage.includes(c) : view.coverage.includes(c))) });

  const removeFilter = (index: number) =>
    change({ filters: view.filters.filter((_, i) => i !== index) });

  const filtered = Boolean(
    view.q || view.coverage.length || view.sector || view.industry || view.ttmOnly || view.filters.length,
  );

  const chipKey = (f: NumericFilter, i: number) => `${f.metric}:${f.op}:${f.value}:${i}`;

  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <input
          type="search"
          aria-label="Search companies"
          placeholder="Search ticker or company"
          maxLength={120}
          value={text}
          onChange={(event) => setText(event.target.value)}
          className={`${CONTROL} w-56`}
        />
        <div role="group" aria-label="Coverage" className="flex flex-wrap items-center gap-1.5">
          <span className="mr-0.5 text-muted">
            <Term k="coverage">Coverage</Term>
          </span>
          {COVERAGE.map((level) => {
            const on = view.coverage.includes(level);
            return (
              <button
                key={level}
                type="button"
                aria-pressed={on}
                onClick={() => toggle(level)}
                className={`h-8 rounded-md border px-2.5 outline-none focus-visible:border-accent ${
                  on ? "border-accent bg-accent/10 text-ink" : "border-line bg-surface text-muted hover:text-ink"
                }`}
              >
                {TERMS[`coverage_${level}`].en}{" "}
                <span className="ml-0.5 tabular-nums text-faint">{coverage ? count(coverage[level] ?? 0) : ""}</span>
              </button>
            );
          })}
        </div>
        <Choice
          label="Sector"
          all="All sectors"
          value={view.sector}
          counts={sectors}
          onChange={(sector) => change({ sector, industry: "" })}
        />
        <Choice
          label="Industry"
          all="All industries"
          value={view.industry}
          counts={industries}
          onChange={(industry) => change({ industry })}
        />
        <button
          type="button"
          aria-pressed={view.ttmOnly}
          onClick={() => change({ ttmOnly: !view.ttmOnly })}
          className={`h-8 rounded-md border px-2.5 outline-none focus-visible:border-accent ${
            view.ttmOnly ? "border-accent bg-accent/10 text-ink" : "border-line bg-surface text-muted hover:text-ink"
          }`}
        >
          TTM only
        </button>
        <button
          type="button"
          aria-expanded={metricsOpen}
          onClick={() => setMetricsOpen((open) => !open)}
          className={`h-8 rounded-md border px-2.5 outline-none focus-visible:border-accent ${
            metricsOpen || view.filters.length > 0
              ? "border-accent bg-accent/10 text-ink"
              : "border-line bg-surface text-muted hover:text-ink"
          }`}
        >
          Metrics{view.filters.length > 0 ? ` (${view.filters.length})` : ""}
        </button>
        {filtered ? (
          <button
            type="button"
            onClick={() => {
              setText("");
              change({ q: "", coverage: [], sector: "", industry: "", ttmOnly: false, filters: [] });
            }}
            className="text-accent outline-none hover:underline focus-visible:underline"
          >
            Clear
          </button>
        ) : null}
      </div>

      {view.filters.length > 0 ? (
        <div aria-label="Active metric filters" className="flex flex-wrap items-center gap-1.5">
          {view.filters.map((f, index) => (
            <span
              key={chipKey(f, index)}
              className="inline-flex items-center gap-1.5 rounded-full border border-accent/30 bg-accent/8 px-2.5 py-0.5 text-[12px] text-ink"
            >
              <span className="tabular-nums">{formatFilterChip(f)}</span>
              <button
                type="button"
                aria-label={`Remove ${formatFilterChip(f)}`}
                onClick={() => removeFilter(index)}
                className="rounded-full px-0.5 text-muted outline-none hover:text-ink focus-visible:outline-2 focus-visible:outline-accent"
              >
                ×
              </button>
            </span>
          ))}
        </div>
      ) : null}

      {metricsOpen ? (
        <MetricFiltersPanel
          key={view.filters.map((f) => `${f.metric}:${f.op}:${f.value}`).join("|")}
          filters={view.filters}
          metricCounts={metricCounts}
          onChange={(next) => change({ filters: next })}
          onClose={() => setMetricsOpen(false)}
        />
      ) : null}
    </div>
  );
}
