import type { components } from "../../api/schema";
import { compactShares, figure } from "../../format";
import { Term } from "../../glossary/Term";
import { metricPeriodLabel, type TermKey } from "../../glossary/terms";

type Inputs = components["schemas"]["DCFInputs"];

const ROWS: readonly (readonly [TermKey, string, (base: Inputs) => string])[] = [
  ["base_fcf", "Free cash flow", (base) => figure(base.base_fcf, "USD")],
  ["cash", "Cash", (base) => figure(base.cash_and_equivalents, "USD")],
  ["total_debt", "Total debt", (base) => figure(base.total_debt, "USD")],
  ["live_shares", "Shares", (base) => compactShares(base.diluted_shares)],
  ["current_price_usd", "Price", (base) => figure(base.current_price, "USD")],
];

type Metrics = Record<string, components["schemas"]["MetricValue"]>;

/** Which date or period each figure is from. */
function periodsOf(base: Inputs, metrics: Metrics): Partial<Record<TermKey, string>> {
  const of = (name: string) => {
    const metric = metrics[`${base.ticker}:${name}`];
    return metric && metricPeriodLabel(metric);
  };
  return {
    base_fcf: of("ttm_free_cash_flow_usd") ?? of("free_cash_flow_usd"),
    cash: of("cash_and_equivalents_usd"),
    total_debt: of("total_debt_usd"),
    current_price_usd: of("current_price_usd"),
  };
}

/** The company's own figures under all three cases, and the defaults that stand in for missing ones. */
export function StartingFigures({
  base,
  notes,
  metrics,
}: {
  base: Inputs;
  notes: readonly string[];
  metrics: Metrics;
}) {
  const periods = periodsOf(base, metrics);
  return (
    <article className="rounded-lg border border-line bg-surface px-4 py-3.5 lg:col-span-12">
      <h2 className="text-[13.5px] font-semibold">
        <Term k="card_starting_figures">Starting figures, the same for all three</Term>
      </h2>
      <dl className="mt-2 flex flex-wrap gap-x-8 gap-y-2">
        {ROWS.map(([term, label, show]) => (
          <div key={term}>
            <dt className="text-[12px] text-muted">
              <Term k={term}>{label}</Term>
            </dt>
            <dd className="font-semibold tabular-nums">
              {show(base)}
              {periods[term] ? (
                <span className="ml-1.5 text-[11px] font-normal text-faint">{periods[term]}</span>
              ) : null}
            </dd>
          </div>
        ))}
      </dl>
      {notes.length > 0 ? (
        <ul className="mt-2.5 list-disc space-y-1 pl-4 text-[12px] text-muted">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}
