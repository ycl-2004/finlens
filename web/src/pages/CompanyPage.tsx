import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { answer, api, ApiError } from "../api/client";
import type { components } from "../api/schema";
import { ApiUnreachable, Notice } from "../components/Notice";
import { TabPanel, Tabs } from "../components/Tabs";
import type { Draft } from "./company/assumptions";
import { CompanyHeader } from "./company/CompanyHeader";
import { FilingsTab } from "./company/FilingsTab";
import { ForecastTab } from "./company/ForecastTab";
import { OVERVIEW_START, OverviewTab } from "./company/OverviewTab";
import { ReportsTab } from "./company/ReportsTab";

const TABS = [
  ["overview", "Overview"],
  ["forecasts", "Forecasts"],
  ["filings", "Filings"],
  ["reports", "Reports"],
] as const;
type Tab = (typeof TABS)[number][0];

const FILING_PARAMS = ["filing_type", "section", "q", "page"];
// 422: the text in the address cannot be a ticker at all
const missing = (error: unknown) => error instanceof ApiError && (error.status === 404 || error.status === 422);

/** Company research workspace: overview, forecasts, the local SEC filing browser and the reports. */
export function CompanyPage() {
  const { ticker = "" } = useParams();
  // Written BRK/B in some places; the SEC and this app write BRK-B
  const symbol = ticker.trim().toUpperCase().replaceAll("/", "-");
  if (!symbol) {
    return (
      <Notice>
        Missing ticker symbol. <Link className="underline" to="/">Back to Companies</Link>
      </Notice>
    );
  }
  // Keyed, so that what the reader picked or typed for one company never carries over to the next
  return <Workspace key={symbol} symbol={symbol} />;
}

/**
 * The SEC lists shares, preferred shares, notes and warrants of a company alike, and nothing in the free
 * data says which one a ticker is.
 */
function OtherSecurity({ ticker, main }: { ticker: string; main: components["schemas"]["CompanyDetail"] | undefined }) {
  if (!main || main.ticker === ticker || !main.tickers.includes(ticker)) return null;
  return (
    <Notice>
      {ticker} is another ticker of {main.company_name}, not the main one. If it is a preferred share, a note or a
      warrant, the market cap, the multiples and the DCF below do not apply to it.{" "}
      <Link className="font-medium underline" to={`/companies/${encodeURIComponent(main.ticker)}`}>
        Open {main.ticker}
      </Link>
    </Notice>
  );
}

function Workspace({ symbol }: { symbol: string }) {
  const [params, setParams] = useSearchParams();
  const tab: Tab = TABS.find(([id]) => id === params.get("tab"))?.[0] ?? "overview";
  const queryClient = useQueryClient();
  // Kept here, so that a visit to another tab does not lose them
  const [view, setView] = useState(OVERVIEW_START);
  const [draft, setDraft] = useState<Draft | null>(null);

  // The local index answers at once; the snapshot neither waits for it nor needs it
  const detail = useQuery({
    queryKey: ["companies", symbol, "detail"],
    queryFn: () => answer(api.GET("/api/companies/{ticker}", { params: { path: { ticker: symbol } } })),
  });

  // Live SEC, Yahoo and FRED data: free, no LLM
  const snapshot = useQuery({
    queryKey: ["companies", symbol, "snapshot"],
    queryFn: () => answer(api.POST("/api/companies/{ticker}/snapshot", { params: { path: { ticker: symbol } } })),
    staleTime: 5 * 60_000,
  });

  const data = snapshot.data;
  // The index answers for the whole company under its main ticker, also when asked for another one
  const listed = detail.data?.tickers.includes(symbol) ? symbol : detail.data?.ticker;
  const ticker = data?.ticker ?? listed ?? symbol;
  const yahooOutage =
    data !== undefined &&
    (data.price_series[ticker] ?? []).length === 0 &&
    [...data.errors, ...data.worker_notes].some((msg) => /yahoo|quote|price/i.test(msg));

  const switchTab = (next: Tab) =>
    setParams((prev) => {
      const updated = new URLSearchParams(prev);
      if (next === "overview") updated.delete("tab");
      else updated.set("tab", next);
      if (next !== "filings") for (const name of FILING_PARAMS) updated.delete(name);
      return updated;
    });

  const refreshData = () => {
    for (const part of ["snapshot", "prices", "consensus"]) {
      void queryClient.invalidateQueries({ queryKey: ["companies", part === "snapshot" ? symbol : ticker, part] });
    }
  };

  if (snapshot.isError && !(snapshot.error instanceof ApiError) && !detail.data) {
    return <ApiUnreachable />;
  }
  if (snapshot.isError && missing(snapshot.error) && (!detail.data || missing(detail.error))) {
    return (
      <Notice>
        Unknown ticker <code>{symbol}</code>. <Link className="underline" to="/">Back to Companies</Link>
      </Notice>
    );
  }

  return (
    <div className="grid gap-3.5">
      <CompanyHeader
        ticker={ticker}
        company={detail.data}
        fetchedAt={data?.fetched_at}
        refreshing={snapshot.isFetching}
        onRefresh={refreshData}
      />

      <OtherSecurity ticker={ticker} main={detail.data} />

      <Tabs name="company" label="Company sections" tabs={TABS} active={tab} onPick={switchTab} />

      <TabPanel name="company" active={tab}>
        {tab === "filings" ? (
          <FilingsTab ticker={ticker} />
        ) : tab === "reports" ? (
          <ReportsTab ticker={ticker} />
        ) : (
          <>
            {snapshot.isError ? (
              <Notice>
                {snapshot.error instanceof ApiError ? snapshot.error.message : "Failed to load company snapshot."}
              </Notice>
            ) : null}
            {yahooOutage && tab === "overview" ? (
              <Notice>
                Yahoo Finance quotes or price history were unavailable. SEC financial statements remain shown below; retry
                after Yahoo&apos;s 60-second cooldown.
              </Notice>
            ) : null}
            {snapshot.isPending ? (
              <p className="py-10 text-center text-muted">Fetching SEC financials and market history for {symbol}…</p>
            ) : data === undefined ? null : tab === "forecasts" ? (
              <ForecastTab ticker={ticker} snapshot={data} draft={draft} onDraft={setDraft} />
            ) : (
              <OverviewTab ticker={ticker} snapshot={data} yahooOutage={yahooOutage} view={view} onView={setView} />
            )}
          </>
        )}
      </TabPanel>
    </div>
  );
}
