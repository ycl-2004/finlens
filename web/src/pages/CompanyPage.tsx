import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { answer, api, ApiError } from "../api/client";
import type { components } from "../api/schema";
import { ApiUnreachable, Notice } from "../components/Notice";
import { when } from "../format";
import { Term } from "../glossary/Term";
import { reasonText, TERMS } from "../glossary/terms";
import { ConsensusCard } from "./company/ConsensusCard";
import { FilingsTab } from "./company/FilingsTab";
import { KpiStrip } from "./company/KpiStrip";
import { MetricTableCard, QUALITY_METRICS, RISK_METRICS, riskWindowLabel, VALUATION_METRICS } from "./company/MetricTables";
import { PriceCard, type PricePeriod } from "./company/PriceCard";
import { StatementCharts } from "./company/StatementCharts";

type CompanyDetail = components["schemas"]["CompanyDetail"];

const BADGE: Record<CompanyDetail["coverage"], string> = {
  full: "border-line text-ink",
  partial: "border-caution-line bg-caution-surface text-caution",
  stale: "border-line text-faint",
  none: "border-line text-faint",
};

/** Company research workspace (Slice 2): Overview charts/metrics + local SEC Filings browser. */
export function CompanyPage() {
  const { ticker: rawParam = "" } = useParams();
  const routeTicker = decodeURIComponent(rawParam).trim().toUpperCase();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "filings" ? "filings" : "overview";

  const queryClient = useQueryClient();
  const [selectedMetric, setSelectedMetric] = useState<string | null>(null);
  const [pricePeriod, setPricePeriod] = useState<PricePeriod>("1y");
  const [priceExpanded, setPriceExpanded] = useState(false);

  // Stage 1: instant local company directory metadata (never blocks Stage 2 if 503/404)
  const detail = useQuery({
    queryKey: ["companies", routeTicker, "detail"],
    queryFn: () => answer(api.GET("/api/companies/{ticker}", { params: { path: { ticker: routeTicker } } })),
    enabled: Boolean(routeTicker),
  });

  // Stage 2: live SEC + Yahoo + FRED snapshot (free, no LLM; cached 5 min, refreshed on button click)
  const snapshot = useQuery({
    queryKey: ["companies", routeTicker, "snapshot"],
    queryFn: () => answer(api.POST("/api/companies/{ticker}/snapshot", { params: { path: { ticker: routeTicker } } })),
    enabled: Boolean(routeTicker),
    staleTime: 5 * 60_000,
  });

  const ticker = snapshot.data?.ticker ?? detail.data?.ticker ?? routeTicker;
  const snapData = snapshot.data;
  const annual = snapData?.annual_history[ticker] ?? [];
  const quarterly = snapData?.quarterly_history[ticker] ?? [];
  const basePrices = snapData?.price_series[ticker] ?? [];
  const metrics = snapData?.ground_truth_metrics ?? {};
  const yahooOutage =
    Boolean(snapData) &&
    basePrices.length === 0 &&
    [...(snapData?.errors ?? []), ...(snapData?.worker_notes ?? [])].some((msg) => /yahoo|quote|price/i.test(msg));

  // Stage 3a: selectable price window (only calls /prices when leaving snapshot's 1Y window)
  const pricesQuery = useQuery({
    queryKey: ["companies", ticker, "prices", pricePeriod],
    queryFn: () =>
      answer(api.GET("/api/companies/{ticker}/prices", { params: { path: { ticker }, query: { period: pricePeriod } } })),
    enabled: tab === "overview" && pricePeriod !== "1y" && Boolean(ticker),
    staleTime: 5 * 60_000,
  });

  // Stage 3b: on-demand Yahoo analyst estimates (serialized after Stage 2 settles without Yahoo outage)
  const consensusQuery = useQuery({
    queryKey: ["companies", ticker, "consensus"],
    queryFn: () => answer(api.GET("/api/companies/{ticker}/consensus", { params: { path: { ticker } } })),
    enabled: tab === "overview" && snapshot.isSuccess && !yahooOutage && Boolean(ticker),
    staleTime: 5 * 60_000,
  });

  const switchTab = (next: "overview" | "filings") => {
    setParams(
      (prev) => {
        const updated = new URLSearchParams(prev);
        if (next === "filings") updated.set("tab", "filings");
        else {
          updated.delete("tab");
          updated.delete("filing_type");
          updated.delete("section");
          updated.delete("q");
          updated.delete("page");
        }
        return updated;
      },
      { replace: false },
    );
  };

  const refreshData = () => {
    void queryClient.invalidateQueries({ queryKey: ["companies", routeTicker, "snapshot"] });
    if (pricePeriod !== "1y") {
      void queryClient.invalidateQueries({ queryKey: ["companies", ticker, "prices", pricePeriod] });
    }
    void queryClient.invalidateQueries({ queryKey: ["companies", ticker, "consensus"] });
  };

  if (!routeTicker) {
    return (
      <Notice>
        Missing ticker symbol. <Link className="underline" to="/">Back to Companies</Link>
      </Notice>
    );
  }

  // Only show hard network/404 failure if snapshot itself failed (and catalog didn't find the company either)
  const bothNotFound =
    snapshot.isError &&
    snapshot.error instanceof ApiError &&
    snapshot.error.status === 404 &&
    (!detail.data || (detail.isError && detail.error instanceof ApiError && detail.error.status === 404));

  if (snapshot.isError && !(snapshot.error instanceof ApiError) && !detail.data) {
    return <ApiUnreachable />;
  }
  if (bothNotFound) {
    return (
      <Notice>
        Unknown ticker <code>{routeTicker}</code>. <Link className="underline" to="/">Back to Companies</Link>
      </Notice>
    );
  }

  const company = detail.data;
  const activePrices = pricePeriod === "1y" ? basePrices : (pricesQuery.data?.points ?? basePrices);
  const priceWarnings = pricePeriod === "1y" ? [] : (pricesQuery.data?.warnings ?? []);
  const priceError =
    pricePeriod !== "1y" && pricesQuery.isError
      ? pricesQuery.error instanceof ApiError
        ? pricesQuery.error.message
        : "Unable to load selected price window."
      : null;

  const dataNotes = [...(snapData?.worker_notes ?? []), ...(snapData?.errors ?? [])];
  const covWhy =
    company && company.reasons.length > 0 ? (
      <div className="mt-1.5 text-[12px] text-muted">
        <span className="mr-2 text-[11.5px] text-faint">{company.ticker}</span>
        {company.reasons.map(reasonText).join("；")}。
      </div>
    ) : null;

  const otherClasses = company ? company.tickers.filter((t) => t !== company.ticker) : [];

  return (
    <div className="grid gap-3.5">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
          <Link to="/" className="text-[12px] text-muted hover:text-ink">
            ← Companies
          </Link>
          <h1 className="text-[22px] font-semibold tracking-[-0.01em]">{ticker}</h1>
          {company?.company_name ? <span className="text-[15px] text-muted">{company.company_name}</span> : null}
          {company ? (
            <Term k={`coverage_${company.coverage}`} extra={covWhy} asChild>
              <span
                tabIndex={0}
                className={`inline-block cursor-help rounded-full border px-2 text-[11.5px] leading-[18px] outline-none focus-visible:border-accent ${BADGE[company.coverage]}`}
              >
                {TERMS[`coverage_${company.coverage}`].en}
              </span>
            </Term>
          ) : null}
          {company?.sector ? (
            <span className="text-[12px] text-muted">
              {company.sector}
              {company.industry ? ` · ${company.industry}` : ""}
            </span>
          ) : null}
          {otherClasses.length > 0 ? (
            <span className="text-[11.5px] text-faint">Other classes: {otherClasses.join(", ")}</span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[12px] text-muted">
          {snapData ? <span>Fetched {when(snapData.fetched_at)} · SEC XBRL, Yahoo Finance, FRED</span> : null}
          <button
            type="button"
            disabled={snapshot.isFetching}
            onClick={refreshData}
            className="h-7 rounded-md border border-line bg-surface px-2.5 text-[12px] font-medium text-ink outline-none hover:bg-hover focus-visible:border-accent disabled:opacity-50"
          >
            {snapshot.isFetching ? "Refreshing…" : "Refresh data"}
          </button>
        </div>
      </div>

      <div role="tablist" aria-label="Company sections" className="flex gap-4 border-b border-line">
        {(
          [
            ["overview", "Overview"],
            ["filings", "Filings"],
          ] as const
        ).map(([id, label]) => {
          const active = tab === id;
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => switchTab(id)}
              className={`-mb-px border-b-2 pb-2 text-[13px] font-medium outline-none focus-visible:outline-2 focus-visible:outline-accent ${
                active ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>

      {tab === "filings" ? (
        <FilingsTab ticker={ticker} />
      ) : (
        <>
          {snapshot.isError ? (
            <Notice>
              {snapshot.error instanceof ApiError ? snapshot.error.message : "Failed to load company snapshot."}
            </Notice>
          ) : null}

          {yahooOutage ? (
            <Notice>
              Yahoo Finance quotes or price history were unavailable. SEC financial statements remain shown below; retry
              after Yahoo&apos;s 60-second cooldown.
            </Notice>
          ) : null}

          {snapshot.isPending ? (
            <p className="py-10 text-center text-muted">Fetching SEC financials and market history for {routeTicker}…</p>
          ) : snapData ? (
            <>
              <KpiStrip
                ticker={ticker}
                metrics={metrics}
                annual={annual}
                quarterly={quarterly}
                selected={selectedMetric}
                onSelect={setSelectedMetric}
              />

              <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-12">
                <PriceCard
                  ticker={ticker}
                  period={pricePeriod}
                  onPeriodChange={setPricePeriod}
                  points={activePrices}
                  loading={pricePeriod !== "1y" && pricesQuery.isFetching}
                  error={priceError}
                  warnings={priceWarnings}
                  onRetry={() => void pricesQuery.refetch()}
                  expanded={priceExpanded}
                  onToggleExpand={() => setPriceExpanded((v) => !v)}
                />
                <MetricTableCard
                  span={priceExpanded ? "lg:col-span-12" : "lg:col-span-4"}
                  title="Risk"
                  term="card_risk"
                  sub={riskWindowLabel(ticker, metrics)}
                  subTerm="window_trading_days"
                  ticker={ticker}
                  metrics={metrics}
                  annual={annual}
                  quarterly={quarterly}
                  rows={RISK_METRICS}
                  selected={selectedMetric}
                  onSelect={setSelectedMetric}
                />

                <StatementCharts annual={annual} quarterly={quarterly} />

                <MetricTableCard
                  span="lg:col-span-4"
                  title="Quality"
                  term="card_quality"
                  ticker={ticker}
                  metrics={metrics}
                  annual={annual}
                  quarterly={quarterly}
                  rows={QUALITY_METRICS}
                  selected={selectedMetric}
                  onSelect={setSelectedMetric}
                />
                <MetricTableCard
                  span="lg:col-span-4"
                  title="Valuation"
                  term="card_valuation"
                  ticker={ticker}
                  metrics={metrics}
                  annual={annual}
                  quarterly={quarterly}
                  rows={VALUATION_METRICS}
                  selected={selectedMetric}
                  onSelect={setSelectedMetric}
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

                {dataNotes.length > 0 ? (
                  <article className="min-w-0 rounded-lg border border-line bg-surface px-4 py-3 lg:col-span-12">
                    <h2 className="mb-1.5 text-[13.5px] font-semibold">Notes from the data layer</h2>
                    <ul className="list-disc space-y-1 pl-4 text-[12px] text-muted">
                      {dataNotes.map((note, idx) => (
                        <li key={idx}>{note}</li>
                      ))}
                    </ul>
                  </article>
                ) : null}
              </div>
            </>
          ) : null}
        </>
      )}
    </div>
  );
}
