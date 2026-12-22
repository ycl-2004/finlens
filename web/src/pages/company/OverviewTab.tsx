import { useQuery } from "@tanstack/react-query";

import { answer, api, ApiError } from "../../api/client";
import type { components } from "../../api/schema";
import { ConsensusCard } from "./ConsensusCard";
import { KpiStrip } from "./KpiStrip";
import { MetricTableCard, QUALITY_METRICS, RISK_METRICS, riskWindowLabel, VALUATION_METRICS } from "./MetricTables";
import { PriceCard, type PricePeriod } from "./PriceCard";
import { StatementCharts } from "./StatementCharts";

/** What the reader picked on this tab. The page keeps it while another tab is open. */
export type OverviewView = { selected: string | null; period: PricePeriod; expanded: boolean };
export const OVERVIEW_START: OverviewView = { selected: null, period: "1y", expanded: false };

type Props = {
  ticker: string;
  snapshot: components["schemas"]["LiveSnapshot"];
  /** Yahoo gave no prices. The estimates come from the same source, so they wait for a retry. */
  yahooOutage: boolean;
  view: OverviewView;
  onView: (view: OverviewView) => void;
};

/** Key figures, charts and metric tables of one company, from its live snapshot. */
export function OverviewTab({ ticker, snapshot, yahooOutage, view, onView }: Props) {
  const annual = snapshot.annual_history[ticker] ?? [];
  const quarterly = snapshot.quarterly_history[ticker] ?? [];
  const basePrices = snapshot.price_series[ticker] ?? [];
  const metrics = snapshot.ground_truth_metrics;
  const select = (selected: string) => onView({ ...view, selected });

  // The snapshot holds one year of prices: only another window needs a request
  const pricesQuery = useQuery({
    queryKey: ["companies", ticker, "prices", view.period],
    queryFn: () =>
      answer(api.GET("/api/companies/{ticker}/prices", { params: { path: { ticker }, query: { period: view.period } } })),
    enabled: view.period !== "1y",
    staleTime: 5 * 60_000,
  });

  const consensusQuery = useQuery({
    queryKey: ["companies", ticker, "consensus"],
    queryFn: () => answer(api.GET("/api/companies/{ticker}/consensus", { params: { path: { ticker } } })),
    enabled: !yahooOutage,
    staleTime: 5 * 60_000,
  });

  const activePrices = view.period === "1y" ? basePrices : (pricesQuery.data?.points ?? basePrices);
  const priceWarnings = view.period === "1y" ? [] : (pricesQuery.data?.warnings ?? []);
  const priceError =
    view.period !== "1y" && pricesQuery.isError
      ? pricesQuery.error instanceof ApiError
        ? pricesQuery.error.message
        : "Unable to load selected price window."
      : null;

  const dataNotes = [...snapshot.worker_notes, ...snapshot.errors];

  const notes =
    dataNotes.length > 0 ? (
      <article className="min-w-0 rounded-lg border border-line bg-surface px-4 py-3">
        <h2 className="mb-1.5 text-[13.5px] font-semibold">Notes from the data layer</h2>
        <ul className="list-disc space-y-1 pl-4 text-[12px] text-muted">
          {dataNotes.map((note, idx) => (
            <li key={idx}>{note}</li>
          ))}
        </ul>
      </article>
    ) : null;

  return (
    <>
      {/* Without statements most of the page is dashes: the reason comes first */}
      {annual.length === 0 ? notes : null}
      <KpiStrip
        ticker={ticker}
        metrics={metrics}
        annual={annual}
        quarterly={quarterly}
        selected={view.selected}
        onSelect={select}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-12">
        <PriceCard
          ticker={ticker}
          period={view.period}
          onPeriodChange={(period) => onView({ ...view, period })}
          points={activePrices}
          loading={view.period !== "1y" && pricesQuery.isFetching}
          error={priceError}
          warnings={priceWarnings}
          onRetry={() => void pricesQuery.refetch()}
          expanded={view.expanded}
          onToggleExpand={() => onView({ ...view, expanded: !view.expanded })}
        />
        <MetricTableCard
          span={view.expanded ? "lg:col-span-12" : "lg:col-span-4"}
          title="Risk"
          term="card_risk"
          sub={riskWindowLabel(ticker, metrics)}
          subTerm="window_trading_days"
          ticker={ticker}
          metrics={metrics}
          annual={annual}
          quarterly={quarterly}
          rows={RISK_METRICS}
          selected={view.selected}
          onSelect={select}
        />

        <StatementCharts annual={annual} quarterly={quarterly} />

        <MetricTableCard
          span="lg:col-span-6 xl:col-span-4"
          title="Quality"
          term="card_quality"
          ticker={ticker}
          metrics={metrics}
          annual={annual}
          quarterly={quarterly}
          rows={QUALITY_METRICS}
          selected={view.selected}
          onSelect={select}
        />
        <MetricTableCard
          span="lg:col-span-6 xl:col-span-4"
          title="Valuation"
          term="card_valuation"
          ticker={ticker}
          metrics={metrics}
          annual={annual}
          quarterly={quarterly}
          rows={VALUATION_METRICS}
          selected={view.selected}
          onSelect={select}
        />
        <ConsensusCard
          consensus={consensusQuery.data}
          loading={consensusQuery.isPending && !yahooOutage}
          error={
            consensusQuery.isError
              ? consensusQuery.error instanceof ApiError
                ? consensusQuery.error.message
                : "Analyst estimates unavailable."
              : null
          }
          skippedForOutage={yahooOutage && !consensusQuery.data}
          onRetry={() => void consensusQuery.refetch()}
        />

        {annual.length > 0 && notes ? <div className="min-w-0 lg:col-span-12">{notes}</div> : null}
      </div>
    </>
  );
}
