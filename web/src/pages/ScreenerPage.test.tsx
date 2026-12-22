import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { type Api, refused, showPage } from "../test/page";
import { ScreenerPage } from "./ScreenerPage";

const UNITS = {
  market_cap_usd: "USD",
  pe_ratio: "multiple",
  ttm_pe_ratio: "multiple",
  ps_ratio: "multiple",
  revenue_usd: "USD",
  net_income_usd: "USD",
  free_cash_flow_usd: "USD",
  gross_margin_pct: "pct",
  operating_margin_pct: "pct",
  net_margin_pct: "pct",
  revenue_yoy_pct: "pct",
  roe_pct: "pct",
  debt_to_equity: "ratio",
  ttm_revenue_usd: "USD",
  ttm_net_income_usd: "USD",
  ttm_gross_margin_pct: "pct",
};
const NO_FIGURES = Object.fromEntries(Object.keys(UNITS).map((key) => [key, null]));

let nextCik = 1;
const company = (ticker: string, name: string, rest: object) => ({
  ticker,
  cik: String(nextCik++).padStart(10, "0"),
  company_name: name,
  tickers: [ticker],
  sector: "Technology",
  industry: "Semiconductors",
  coverage: "full",
  reasons: [],
  latest_fy_end: "2026-01-25",
  ttm_available: true,
  as_of_date: "2026-12-15",
  metrics: NO_FIGURES,
  ...rest,
});
const COMPANIES = [
  company("NVDA", "NVIDIA CORP", {
    metrics: {
      ...NO_FIGURES,
      market_cap_usd: 3_389_279_961_088,
      ttm_pe_ratio: 14.98,
      ttm_revenue_usd: 361_807_000_000,
      revenue_yoy_pct: 65.47,
      gross_margin_pct: 71.07,
      operating_margin_pct: 60.38,
      net_margin_pct: 55.6,
      roe_pct: 101.485,
      debt_to_equity: 0.0482,
    },
  }),
  company("TSM", "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", {
    coverage: "none",
    reasons: ["us_gaap_20f_40f"],
    metrics: { ...NO_FIGURES, market_cap_usd: 1_100_000_000_000 },
  }),
  company("ACME", "ACME HOLDINGS INC", {
    tickers: ["ACME", "ACMEW"],
    coverage: "partial",
    reasons: ["missing:capex", "no_ttm"],
  }),
];
const COUNTS = {
  total: 7944,
  ticker_count: 8101,
  as_of_date: "2026-12-15",
  coverage: { full: 2249, partial: 2586, stale: 183, none: 2926 },
  sectors: { Finance: 1326, Technology: 712 },
  industries: { "Major Banks": 300, Semiconductors: 120 },
  metric_units: UNITS,
  metric_counts: { market_cap_usd: 5200, ttm_pe_ratio: 2400, operating_margin_pct: 3800 },
};
const MISSING = "Run finlens refresh-companies to build the company index.";

const index: Api = (url) => {
  if (url.pathname === "/api/companies/categories") return COUNTS;
  if (url.pathname === "/api/companies") {
    return {
      items: COMPANIES,
      total: 7944,
      offset: Number(url.searchParams.get("offset") ?? 0),
      limit: 50,
      as_of_date: "2026-12-15",
    };
  }
  throw new Error(`no stand-in for ${url.pathname}`);
};
const market = (companies: number, refresh: object = {}) => ({
  snapshot: { as_of_date: companies ? "2026-12-15" : null, companies, checked_at: null },
  refresh: { state: "idle", stage: null, trigger: null, started_at: null, finished_at: null, error: null, ...refresh },
  scheduled: true,
  next_scheduled_at: null,
  due: !companies,
});

const searches = (requests: URL[]) => requests.filter((url) => url.pathname === "/api/companies");
const counts = (requests: URL[]) => requests.filter((url) => url.pathname === "/api/companies/categories");
const cells = (ticker: string) =>
  within(screen.getByText(ticker).closest("tr") as HTMLElement)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);

test("lists the companies with their figures, largest first, and links rows to company pages", async () => {
  const { requests } = showPage(<ScreenerPage />, index);

  expect(await screen.findByText("NVIDIA CORP")).toBeTruthy();
  expect(cells("NVDA").slice(4)).toEqual(["$3.39T", "14.98x", "$361.81B", "65.47%", "71.07%", "55.60%", "101.49%", "0.05"]);
  expect(screen.getByRole("link", { name: "NVDA" }).getAttribute("href")).toBe("/companies/NVDA");
  // A figure the index does not have is a dash; other share classes are counted, not listed
  expect(cells("TSM").slice(3)).toEqual(["None", "$1.10T", "—", "—", "—", "—", "—", "—", "—"]);
  expect(cells("ACME")[0]).toBe("ACME+1");
  expect(screen.getByTitle("Other tickers: ACMEW")).toBeTruthy();
  expect(screen.getByText("7,944").parentElement?.textContent).toBe("7,944 companiesPrices as of 2026-12-15");

  const [first] = searches(requests);
  expect(first?.search).toBe("?sort_by=market_cap_usd&order=desc&limit=50&offset=0");
});

test("typing searches once the typing stops, ranks by match, and the address keeps the word", async () => {
  const user = userEvent.setup();
  const { requests, address } = showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");

  await user.type(screen.getByRole("searchbox", { name: "Search companies" }), "nvid");
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.get("q")).toBe("nvid"));
  expect(searches(requests).at(-1)?.searchParams.get("sort_by")).toBe("relevance");
  expect(searches(requests).filter((url) => url.searchParams.has("q")).length).toBe(1);
  expect(address()).toBe("/?q=nvid");
});

test("a search that matched another share class shows which one and links to it", async () => {
  showPage(
    <ScreenerPage />,
    (url, request) =>
      url.pathname === "/api/companies"
        ? { items: [{ ...COMPANIES[2], matched_ticker: "ACMEW" }], total: 1, offset: 0, limit: 50, as_of_date: "2026-12-15" }
        : index(url, request),
    "/?q=acmew",
  );
  await screen.findByText("ACME HOLDINGS INC");
  expect(cells("ACME")[0]).toBe("ACMEACMEW");
  expect(screen.getByRole("link", { name: "ACME" }).getAttribute("href")).toBe("/companies/ACMEW");
});

test("a column heading sorts by its figure, reverses on second click, and offers outlier exclusion on ratios", async () => {
  const user = userEvent.setup();
  const { requests, address } = showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");
  const sorted = () =>
    screen
      .getAllByRole("columnheader")
      .filter((th) => th.getAttribute("aria-sort"))
      .map((th) => `${th.textContent} ${th.getAttribute("aria-sort")}`);
  expect(sorted()).toEqual(["Market cap▼ descending"]);

  await user.click(screen.getByRole("button", { name: "ROE (FY)" }));
  await waitFor(() => expect(searches(requests).at(-1)?.search).toContain("sort_by=roe_pct&order=desc"));
  expect(sorted()).toEqual(["ROE (FY)▼ descending"]);

  // Ratio sort shows transparent one-click thin-base outlier exclusion
  await user.click(screen.getByRole("button", { name: "Exclude thin-base outliers" }));
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.getAll("filter")).toContain("roe_pct:lte:200"));
  expect(screen.getByText("ROE (FY) ≤ 200.00%")).toBeTruthy();

  await user.click(screen.getByRole("button", { name: "ROE (FY)" }));
  await waitFor(() => expect(searches(requests).at(-1)?.search).toContain("sort_by=roe_pct&order=asc"));
  expect(sorted()).toEqual(["ROE (FY)▲ ascending"]);
  expect(address()).toContain("sort=roe_pct&order=asc");
});

test("numeric filters, TTM toggle and dynamic extra columns update URL and API queries", async () => {
  const user = userEvent.setup();
  const { requests, address } = showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");

  await user.click(screen.getByRole("button", { name: "TTM only" }));
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.get("ttm_available")).toBe("true"));

  await user.click(screen.getByRole("button", { name: "Metrics" }));
  await user.type(screen.getByRole("textbox", { name: "Operating margin (FY) minimum" }), "30");
  await user.click(screen.getByRole("button", { name: "Apply filters" }));

  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.getAll("filter")).toEqual(["operating_margin_pct:gte:30"]));
  // Extra filtered metric is appended dynamically as a table column so values are immediately visible
  expect(screen.getByRole("columnheader", { name: "Operating margin (FY)" })).toBeTruthy();
  expect(cells("NVDA").at(-1)).toBe("60.38%");
  expect(address()).toBe("/?ttm=true&filter=operating_margin_pct%3Agte%3A30");

  await user.click(screen.getByRole("button", { name: "Remove Operating margin (FY) ≥ 30.00%" }));
  await waitFor(() => expect(address()).toBe("/?ttm=true"));
});

test("coverage, sector and industry narrow the list, and each control counts without its own choice", async () => {
  const user = userEvent.setup();
  const { requests, address } = showPage(<ScreenerPage />, index, "/?industry=Major+Banks");
  await screen.findByText("NVIDIA CORP");
  expect((await screen.findByRole("button", { name: "Partial 2,586" })).getAttribute("aria-pressed")).toBe("false");

  await user.click(screen.getByRole("button", { name: "Partial 2,586" }));
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.getAll("coverage")).toEqual(["partial"]));
  expect(screen.getByRole("button", { name: "Partial 2,586" }).getAttribute("aria-pressed")).toBe("true");

  await user.selectOptions(screen.getByRole("combobox", { name: "Sector" }), "Technology (712)");
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.get("sector")).toBe("Technology"));
  expect(searches(requests).at(-1)?.searchParams.has("industry")).toBe(false);
  expect(address()).toBe("/?coverage=partial&sector=Technology");

  const asked = counts(requests).map((url) => url.search);
  expect(asked).toContain("?sector=Technology");
  expect(asked).toContain("?coverage=partial");
  expect(asked).toContain("?coverage=partial&sector=Technology");

  await user.click(screen.getByRole("button", { name: "Clear" }));
  await waitFor(() => expect(address()).toBe("/"));
});

test("the next page asks for the next fifty, and out-of-range page offers jump back to page 1", async () => {
  const user = userEvent.setup();
  const { requests, address, unmount } = showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");
  expect(screen.getByRole("button", { name: "Previous" }).hasAttribute("disabled")).toBe(true);

  await user.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(searches(requests).at(-1)?.searchParams.get("offset")).toBe("50"));
  expect(address()).toBe("/?page=2");
  unmount();

  const pastEnd = showPage(
    <ScreenerPage />,
    (url, request) =>
      url.pathname === "/api/companies"
        ? { items: [], total: 7944, offset: 49900, limit: 50, as_of_date: "2026-12-15" }
        : index(url, request),
    "/?page=999",
  );
  expect(await screen.findByText("No companies on this page.")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Back to page 1" }));
  await waitFor(() => expect(pastEnd.address()).toBe("/"));
});

test("a heading explains its term, and a coverage level says why this company has it", async () => {
  const user = userEvent.setup();
  showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");
  expect(screen.queryByRole("tooltip")).toBeNull();

  await user.hover(screen.getByRole("button", { name: "Market cap" }));
  expect((await screen.findByRole("tooltip")).textContent).toContain("市值");
  await user.unhover(screen.getByRole("button", { name: "Market cap" }));

  await user.hover(within(screen.getByText("ACME").closest("tr") as HTMLElement).getByText("Partial"));
  await waitFor(() =>
    expect(screen.getByRole("tooltip").textContent).toContain("ACME年报里缺资本开支；凑不齐最近四个季度的数。"),
  );
});

test("without an index the page says so, offers to build it, follows the build, and allows direct ticker jump", async () => {
  const user = userEvent.setup();
  const posted: string[] = [];
  const { address } = showPage(<ScreenerPage />, (url, request) => {
    if (url.pathname === "/api/companies/refresh/status") return market(0);
    if (url.pathname === "/api/companies/refresh") {
      posted.push(request.method);
      return Response.json(
        market(0, { state: "running", stage: "downloading", started_at: "2026-12-19T07:00:00Z" }).refresh,
        { status: 202 },
      );
    }
    return refused(503, MISSING);
  });

  expect(await screen.findByText(MISSING)).toBeTruthy();
  await user.click(await screen.findByRole("button", { name: "Build the company index" }));
  expect((await screen.findByRole("status")).textContent).toContain(
    "Building the index: downloading the SEC and Nasdaq files (about 1.7 GB).",
  );
  expect(posted).toEqual(["POST"]);
  expect(screen.queryByRole("button", { name: "Build the company index" })).toBeNull();

  await user.type(screen.getByLabelText("Or open a company directly"), "nvda");
  await user.click(screen.getByRole("button", { name: "Open" }));
  await waitFor(() => expect(address()).toBe("/companies/NVDA"));
});

test("once the index is there the companies load without a reload", async () => {
  let asked = 0;
  showPage(<ScreenerPage />, (url, request) => {
    if (url.pathname === "/api/companies/refresh/status") return market(7944);
    if (url.pathname === "/api/companies" && (asked += 1) === 1) return refused(503, MISSING);
    return index(url, request);
  });

  expect(await screen.findByText("NVIDIA CORP")).toBeTruthy();
  expect(screen.queryByText(MISSING)).toBeNull();
});

test("a failed build shows its error and can be tried again; a stopped database is named with its remedy", async () => {
  const failed = showPage(<ScreenerPage />, (url) =>
    url.pathname === "/api/companies/refresh/status"
      ? market(0, { state: "failed", error: "ConnectError during downloading. Previous snapshot retained." })
      : refused(503, MISSING),
  );
  expect(await screen.findByText(/The last build failed: ConnectError during downloading/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  failed.unmount();

  showPage(<ScreenerPage />, () => refused(503, "Company database unavailable."));
  expect(await screen.findByText(/docker compose up -d --wait/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Build the company index" })).toBeNull();
});

test("says how to start the API when it does not answer", async () => {
  showPage(<ScreenerPage />, () => {
    throw new TypeError("fetch failed");
  });
  expect((await screen.findByRole("alert")).textContent).toContain("uv run finlens serve");
});

test("a metric field takes a number as people write it, and one that is no number holds the filter back", async () => {
  const user = userEvent.setup();
  const { requests, address } = showPage(<ScreenerPage />, index);
  await screen.findByText("NVIDIA CORP");
  await user.click(screen.getByRole("button", { name: "Metrics" }));
  const margin = screen.getByRole("textbox", { name: "Operating margin (FY) minimum" });

  await user.type(margin, "abc");
  await user.click(screen.getByRole("button", { name: "Apply filters" }));
  expect(margin.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByRole("alert").textContent).toContain("do not hold a number");
  expect(address()).toBe("/");

  await user.clear(margin);
  await user.type(margin, "15%");
  await user.type(screen.getByRole("textbox", { name: "Market cap minimum" }), "$2,500");
  await user.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() =>
    expect(searches(requests).at(-1)?.searchParams.getAll("filter")).toEqual([
      "market_cap_usd:gte:2500000000000",
      "operating_margin_pct:gte:15",
    ]),
  );
});
