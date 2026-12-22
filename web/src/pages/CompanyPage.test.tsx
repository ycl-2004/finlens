import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { type Api, refused, showPage } from "../test/page";
import { CompanyPage } from "./CompanyPage";

const DETAIL = {
  ticker: "NVDA",
  cik: "0001045810",
  company_name: "NVIDIA CORP",
  tickers: ["NVDA"],
  matched_ticker: "NVDA",
  sector: "Technology",
  industry: "Semiconductors",
  coverage: "full",
  reasons: [],
  latest_fy_end: "2026-01-25",
  ttm_available: true,
  as_of_date: "2026-12-18",
  metrics: { market_cap_usd: 3_389_279_961_088 },
  metric_details: {},
  warnings: [],
};

const metric = (name: string, value: number, unit: string, period: string, formula?: string) => ({
  name,
  value,
  unit,
  period,
  provenance: {
    source: formula ? "computed" : "yfinance",
    identifier: `src:${name}`,
    as_of_date: "2026-12-18",
    formula: formula ?? null,
  },
});

const SNAPSHOT = {
  ticker: "NVDA",
  fetched_at: "2026-12-19T10:00:00Z",
  annual_history: {
    NVDA: [
      {
        ticker: "NVDA",
        cik: "0001045810",
        fiscal_year: 2022,
        period_end: "2022-01-30",
        filed_date: "2025-02-26",
        revenue: 26_914_000_000,
        revenue_b: 26.91,
        net_income: 9_752_000_000,
        net_income_b: 9.75,
        free_cash_flow: 8_132_000_000,
        fcf_b: 8.13,
        operating_cash_flow: 9_108_000_000,
        capex: 976_000_000,
        diluted_shares: 25_350_000_000,
        eps_diluted: 0.385,
        gross_margin_pct: 64.93,
        operating_margin_pct: 37.31,
        net_margin_pct: 36.23,
        fcf_margin_pct: 30.21,
        source_tags: { diluted_shares: "WeightedAverageNumberOfDilutedSharesOutstanding(split_adj:10x)" },
      },
      {
        ticker: "NVDA",
        cik: "0001045810",
        fiscal_year: 2026,
        period_end: "2026-01-25",
        filed_date: "2026-02-25",
        revenue: 215_938_000_000,
        revenue_b: 215.94,
        net_income: 120_067_000_000,
        net_income_b: 120.07,
        free_cash_flow: 96_676_000_000,
        fcf_b: 96.68,
        operating_cash_flow: 102_718_000_000,
        capex: 6_042_000_000,
        diluted_shares: 24_514_000_000,
        eps_diluted: 4.9,
        gross_margin_pct: 71.07,
        operating_margin_pct: 60.38,
        net_margin_pct: 55.6,
        fcf_margin_pct: 44.77,
        source_tags: { diluted_shares: "WeightedAverageNumberOfDilutedSharesOutstanding" },
      },
    ],
  },
  quarterly_history: {
    NVDA: [
      {
        ticker: "NVDA",
        cik: "0001045810",
        fiscal_year: 2026,
        fiscal_quarter: "Q4",
        is_derived_q4: true,
        period_end: "2026-01-25",
        filed_date: "2026-02-25",
        revenue: 68_127_000_000,
        revenue_b: 68.13,
        net_income: 42_960_000_000,
        net_income_b: 42.96,
        free_cash_flow: 34_904_000_000,
        fcf_b: 34.9,
        cash_and_equivalents: 10_605_000_000,
        total_debt: 8_468_000_000,
        gross_margin_pct: 75.0,
        operating_margin_pct: 65.02,
        net_margin_pct: 63.06,
        fcf_margin_pct: 51.23,
        source_tags: {},
      },
    ],
  },
  price_series: {
    NVDA: [
      { date: "2026-11-06", close: 184.68, sma50: 180.1, drawdown_pct: -3.69, stock_index: 102.44, spy_index: 101.47, excess_return_pp: 0.97 },
      { date: "2026-11-09", close: 189.29, sma50: 180.5, drawdown_pct: -1.28, stock_index: 105.0, spy_index: 101.96, excess_return_pp: 3.04 },
    ],
  },
  ground_truth_metrics: {
    "NVDA:current_price_usd": metric("current_price_usd", 189.29, "USD", "SPOT"),
    "NVDA:market_cap_usd": metric("market_cap_usd", 3_389_279_961_088, "USD", "SPOT"),
    "NVDA:ttm_revenue_usd": metric("ttm_revenue_usd", 361_807_000_000, "USD", "TTM_FY2027Q3", "sum(last_4_quarters.revenue)"),
    "NVDA:ttm_pe_ratio": metric("ttm_pe_ratio", 14.98, "multiple", "TTM", "market_cap / ttm_net_income"),
    "NVDA:ev_ebitda": metric("ev_ebitda", 25.1, "multiple", "FY2026", "enterprise_value / ebitda"),
    "NVDA:beta": metric("beta", 1.72, "ratio", "250D", "cov / var"),
    "NVDA:annualized_volatility_pct": metric("annualized_volatility_pct", 44.1, "pct", "250D", "std * sqrt(252)"),
    "NVDA:roe_pct": metric("roe_pct", 101.49, "pct", "FY2026", "net_income / avg_equity"),
  },
  dcf_results: {},
  worker_notes: ["Risk-free rate from FRED DGS10."],
  errors: [],
};

const CONSENSUS = {
  ticker: "NVDA",
  fetched_at: "2026-12-19T10:00:01Z",
  price_targets: { current: 189.29, low: 150, mean: 220, median: 215, high: 280 },
  eps_estimates: [{ period: "0q", mean: 1.25, low: 1.1, high: 1.4, analysts: 38, currency: "USD", methodology: null }],
  warnings: [],
};

const FILINGS = {
  ticker: "NVDA",
  items: [
    {
      chunk_id: "NVDA:10-K:2026-02-25:Item1A:000",
      ticker: "NVDA",
      cik: "0001045810",
      filing_type: "10-K",
      filing_date: "2026-02-25",
      section: "Item1A",
      chunk_index: 0,
      content: "Supply chain concentration and export restrictions may impact revenue.",
      token_count: 142,
    },
  ],
  total: 1,
  indexed_total: 349,
  available_filing_types: ["10-K", "10-Q"],
  available_sections: ["Item1", "Item1A", "Item7"],
  filing_dates: { "10-K": "2026-02-25", "10-Q": "2026-12-09" },
  offset: 0,
  limit: 20,
};

const fullApi: Api = (url, request) => {
  if (url.pathname === "/api/companies/NVDA" && request.method === "GET") return DETAIL;
  if (url.pathname === "/api/companies/NVDA/snapshot" && request.method === "POST") return SNAPSHOT;
  if (url.pathname === "/api/companies/NVDA/consensus") return CONSENSUS;
  if (url.pathname === "/api/companies/NVDA/prices") {
    return { ticker: "NVDA", period: url.searchParams.get("period"), base_date: "2026-11-06", points: SNAPSHOT.price_series.NVDA, warnings: [] };
  }
  if (url.pathname === "/api/companies/NVDA/filings") {
    if (url.searchParams.get("q") === "missing") return { ...FILINGS, items: [], total: 0 };
    return FILINGS;
  }
  throw new Error(`unexpected ${request.method} ${url.pathname}`);
};

test("loads overview in stages, inspects provenance on click, switches price period on demand, and shows split note", async () => {
  const user = userEvent.setup();
  const { requests } = showPage(<CompanyPage />, fullApi, "/companies/nvda", "/companies/:ticker");

  expect(await screen.findByText("NVIDIA CORP")).toBeTruthy();
  expect((await screen.findAllByText("$189.29")).length).toBeGreaterThanOrEqual(1);
  expect(screen.getByText("Split-adjusted to latest share basis: FY2022.")).toBeTruthy();
  expect(screen.getByText("trailing 250 trading days")).toBeTruthy();
  expect(await screen.findByText("Unofficial · Yahoo")).toBeTruthy();
  expect(await screen.findByText("Current quarter")).toBeTruthy();

  // Does not call /prices on initial 1Y load
  expect(requests.some((u) => u.pathname.endsWith("/prices"))).toBe(false);

  // Clicking a KPI displays its formula and source in the provenance line
  await user.click(screen.getByRole("button", { name: /P\/E \(TTM\)/ }));
  expect(screen.getByText(/market_cap \/ ttm_net_income/)).toBeTruthy();

  // Selecting 5Y fetches /prices on demand
  await user.click(screen.getByRole("button", { name: "5Y" }));
  await waitFor(() =>
    expect(requests.some((u) => u.pathname === "/api/companies/NVDA/prices" && u.searchParams.get("period") === "5y")).toBe(true),
  );
});

test("keeps SEC statements visible when Yahoo fails and skips consensus during outage", async () => {
  const { requests } = showPage(
    <CompanyPage />,
    (url, request) => {
      if (url.pathname === "/api/companies/NVDA") return refused(503, "Catalog not built yet.");
      if (url.pathname === "/api/companies/NVDA/snapshot" && request.method === "POST") {
        return { ...SNAPSHOT, price_series: {}, errors: ["Yahoo Finance rate limited. Retry later."] };
      }
      throw new Error(`unexpected ${url.pathname}`);
    },
    "/companies/NVDA",
    "/companies/:ticker",
  );

  expect(await screen.findByText(/Yahoo Finance quotes or price history were unavailable/)).toBeTruthy();
  expect(screen.getByText("Revenue, net income and free cash flow")).toBeTruthy();
  expect(screen.getByText(/Skipped while Yahoo Finance quotes are unavailable/)).toBeTruthy();
  expect(requests.some((u) => u.pathname.endsWith("/consensus"))).toBe(false);
});

test("filings tab distinguishes unindexed tickers from zero search matches and filters forms/sections", async () => {
  const user = userEvent.setup();
  const { requests, unmount } = showPage(<CompanyPage />, fullApi, "/companies/NVDA?tab=filings", "/companies/:ticker");

  expect(await screen.findByText(/Supply chain concentration/)).toBeTruthy();
  expect(screen.getByTitle("NVDA:10-K:2026-02-25:Item1A:000")).toBeTruthy();

  await user.click(within(screen.getByRole("group", { name: "Filing type" })).getByRole("button", { name: /10-K/ }));
  await waitFor(() =>
    expect(requests.some((u) => u.pathname === "/api/companies/NVDA/filings" && u.searchParams.get("filing_type") === "10-K")).toBe(true),
  );

  await user.type(screen.getByRole("searchbox", { name: "Search filing text" }), "missing");
  expect(await screen.findByText(/^No filing excerpts match these filters\./)).toBeTruthy();
  unmount();

  showPage(
    <CompanyPage />,
    (url) => {
      if (url.pathname === "/api/companies/ACME") return refused(404, "Not in catalog.");
      if (url.pathname === "/api/companies/ACME/snapshot") return { ...SNAPSHOT, ticker: "ACME", annual_history: {}, quarterly_history: {}, price_series: {} };
      if (url.pathname === "/api/companies/ACME/filings") {
        return { ticker: "ACME", items: [], total: 0, indexed_total: 0, available_filing_types: [], available_sections: [], filing_dates: {}, offset: 0, limit: 20 };
      }
      return CONSENSUS;
    },
    "/companies/ACME?tab=filings",
    "/companies/:ticker",
  );
  expect(await screen.findByText(/uv run finlens ingest ACME/)).toBeTruthy();
});

test("another security of a company points to its main ticker", async () => {
  const api: Api = (url, request) =>
    url.pathname === "/api/companies/NVDA-PA"
      ? { ...DETAIL, tickers: ["NVDA", "NVDA-PA"], matched_ticker: "NVDA-PA" }
      : url.pathname.endsWith("/snapshot")
        ? { ...SNAPSHOT, ticker: "NVDA-PA" }
        : fullApi(url, request);
  showPage(<CompanyPage />, api, "/companies/nvda-pa", "/companies/:ticker");
  expect((await screen.findByRole("alert")).textContent).toContain("NVDA-PA is another ticker of NVIDIA CORP");
  expect(screen.getByRole("link", { name: "Open NVDA" }).getAttribute("href")).toBe("/companies/NVDA");
  expect(screen.getByText("Other tickers: NVDA")).toBeTruthy();
});

test("another security keeps its own name while its figures are not there", async () => {
  const api: Api = (url) =>
    url.pathname === "/api/companies/NVDA-PA"
      ? { ...DETAIL, tickers: ["NVDA", "NVDA-PA"], matched_ticker: "NVDA-PA" }
      : refused(503, "SEC is down");
  showPage(<CompanyPage />, api, "/companies/NVDA-PA", "/companies/:ticker");
  expect(await screen.findByText(/NVDA-PA is another ticker of NVIDIA CORP/)).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("NVDA-PA");
});

test("an address that is no ticker says so instead of leaving the page blank", async () => {
  const api: Api = () => refused(422, "String should match pattern");
  showPage(<CompanyPage />, api, "/companies/%25", "/companies/:ticker");
  expect((await screen.findByRole("alert")).textContent).toContain("Unknown ticker %");
});
