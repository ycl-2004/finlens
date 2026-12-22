import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { type Api, refused, showPage } from "../test/page";
import { ReportPage } from "./ReportPage";

const RISK = "NVDA:10-K:2026-02-25:Item1A:000";
const SALES = "NVDA:10-Q:2026-12-09:Item2:017";
const UNUSED = "NVDA:10-K:2026-02-25:Item7:010";

const chunk = (chunk_id: string, content: string) => {
  const [ticker, filing_type, filing_date, section] = chunk_id.split(":");
  return {
    chunk: { chunk_id, ticker, cik: "0001045810", filing_type, filing_date, section, chunk_index: 0, content, token_count: 9 },
    rrf_score: 0.1,
  };
};

const REPORT = {
  run_id: "r1",
  mode: "single_stock",
  tickers: ["NVDA"],
  as_of_date: "2026-12-20",
  executive_summary: `Revenue reached $215.94B [${SALES}].`,
  report_markdown: `## Growth\n\n| Metric | FY |\n|---|---|\n| Gross margin | 71.07% |\n\n- Export controls [${RISK}]\n- Invented [NVDA:10-K:2020-01-01:Item9:999]\n\n<img src=x onerror=alert(1)> [site](https://example.com) ![chart](https://example.com/c.png)`,
  numeric_claims: [
    { claim_text: "Revenue was $215.94B", metric_name: "revenue", reported_value: 215.94, unit: "USD_B", source_metric_id: "NVDA:revenue_usd" },
    { claim_text: "Calmar was poor", metric_name: "calmar", reported_value: -0.64, unit: "ratio", source_metric_id: "NVDA:calmar_ratio" },
  ],
  citation_claims: [{ statement: "Export controls limit sales.", chunk_id: RISK }],
  verification: {
    status: "verified",
    numeric_pass_rate: 1,
    citation_pass_rate: 1,
    unverified_numeric: [],
    unverified_prose_numeric: [],
    unverified_citations: [],
    revision_feedback: "",
  },
  revision_count: 1,
  disclaimer: "Not advice.",
};
const RUN = {
  run_id: "r1",
  created_at: "2026-12-20T10:00:00+00:00",
  query: "How is NVDA growing?",
  enable_verifier: true,
  refresh_count: 0,
  report: REPORT,
  ground_truth_metrics: {
    "NVDA:revenue_usd": {
      name: "revenue_usd",
      value: 215_938_000_000,
      unit: "USD",
      period: "FY2026",
      provenance: { source: "sec_xbrl", identifier: "CIK0001045810:Revenues:FY2026", as_of_date: "2026-01-25", formula: null },
    },
  },
  retrieved_chunks: [chunk(UNUSED, "Networking grew."), chunk(RISK, "Export controls apply."), chunk(SALES, "Sales rose.")],
  trace_events: [{ node: "planner", status: "completed", latency_ms: 1442.6, summary: "Mode=single_stock", details: {} }],
  worker_notes: ["NVIDIA CORP latest annual FY2026"],
  errors: [],
};
const STATUS = { run_id: "r1", tickers: ["NVDA"], query: RUN.query, refresh: false, state: "completed", archived: true };
const FRESH = {
  run_id: "r1",
  report_updated_at: RUN.created_at,
  catalog_as_of_date: "2026-12-20",
  companies: [
    {
      ticker: "NVDA",
      reported_fy_end: "2026-01-25",
      reported_quarter_end: "2026-10-25",
      last_price_date: "2026-12-18",
      catalog_fy_end: "2027-01-31",
      newer_annual_available: true,
    },
  ],
};
const ESTIMATE = { avg_cost_usd: 0.004657, is_peak_price: false, typical_seconds: 22, slow_seconds: 63, measured_on: "2026-12-18" };

/** The API holding one report whose status and content a test can change while the page is open. */
function archive(changes: { status?: object; run?: object | Response } = {}) {
  const state = { status: { ...STATUS, ...changes.status } as object, run: (changes.run ?? RUN) as object };
  const posts: string[] = [];
  const api: Api = ({ pathname }, request) => {
    if (request.method === "POST") posts.push(pathname);
    if (pathname.endsWith("/refresh")) {
      state.status = { ...STATUS, refresh: true, state: "running", started_at: new Date().toISOString() };
      return Response.json(state.status, { status: 202 });
    }
    if (pathname.endsWith("/cancel")) return (state.status = { ...state.status, state: "cancelled" });
    if (pathname.endsWith("/status")) return state.status instanceof Response ? state.status.clone() : state.status;
    if (pathname.endsWith("/freshness")) return FRESH;
    if (pathname.endsWith("/report-estimate")) return ESTIMATE;
    return state.run instanceof Response ? state.run.clone() : state.run;
  };
  return { api, state, posts };
}

class Stream extends EventTarget {
  static CLOSED = 2;
  static opened: Stream[] = [];
  readyState = 1;
  constructor(readonly url: string) {
    super();
    Stream.opened.push(this);
  }
  close() {
    this.readyState = Stream.CLOSED;
  }
  send(name: string, data: unknown) {
    act(() => void this.dispatchEvent(new MessageEvent(name, { data: JSON.stringify(data) })));
  }
  fail(readyState: number) {
    this.readyState = readyState;
    act(() => void this.dispatchEvent(new Event("error")));
  }
  open() {
    act(() => void this.dispatchEvent(new Event("open")));
  }
}
beforeEach(() => {
  Stream.opened = [];
  vi.stubGlobal("EventSource", Stream);
  Element.prototype.scrollIntoView = vi.fn();
});

const show = (api: Api, route = "/reports/r1") => showPage(<ReportPage />, api, route, "/reports/:runId");
const step = (name: string) => within(screen.getByText(name).closest("li")!);

test("a saved report shows its check, its dates and its text, and starts nothing", async () => {
  const { api, posts } = archive();
  show(api);
  expect(await screen.findByText("Verified")).toBeTruthy();
  expect(screen.getByText("How is NVDA growing?")).toBeTruthy();
  expect(screen.getByRole("cell", { name: "71.07%" })).toBeTruthy();
  expect(await screen.findByText(/Newer annual report available, fiscal year to 2027-01-31/)).toBeTruthy();
  expect(posts).toEqual([]);
  expect(Stream.opened).toEqual([]);
});

test("a report written without part of its data says so above the text", async () => {
  show(archive({ run: { ...RUN, errors: ["quant_risk(NVDA): Yahoo Finance rate limited. Retry later."] } }).api);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Part of the data was missing");
  expect(alert.textContent).toContain("Yahoo Finance rate limited");
});

test("a rewrite that failed is not missing data", async () => {
  show(archive({ run: { ...RUN, errors: ["synthesizer(attempt 2): Request timed out."] } }).api);
  await screen.findByText("Verified");
  expect(screen.queryByText(/Part of the data was missing/)).toBeNull();
});

test("HTML, web links and images that the model wrote are not followed or loaded", async () => {
  show(archive().api);
  const text = (await screen.findByText(/onerror=alert/)).closest("article")!;
  expect(text.querySelector("img")).toBeNull();
  expect(within(text).queryByRole("link")).toBeNull();
});

test("a citation opens the excerpt it names; one that was never retrieved is marked and opens nothing", async () => {
  const user = userEvent.setup();
  show(archive().api);
  const sources = within(await screen.findByRole("region", { name: "Sources" }));
  // Cited ones first, by their number in the text, then the one nobody cites
  const order = sources.getAllByRole("button").map((button) => button.textContent);
  expect(order[0]).toMatch(/^1NVDA 10-Q/);
  expect(order[1]).toMatch(/^2NVDA 10-K · Item 1A · Risk factors/);
  expect(order[2]).toMatch(/^–NVDA 10-K · Item 7 · .*not cited/);

  await user.click(screen.getByRole("button", { name: "Source 2" }));
  expect(sources.getByText(/The writer cites it for: Export controls limit sales\./)).toBeTruthy();
  expect(sources.getByText(RISK)).toBeTruthy();

  // The citation keeps the focus, so that Tab goes on from there
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Source 2" }));

  const invented = screen.getByRole("button", { name: /Source 3, not among/ });
  expect((invented as HTMLButtonElement).disabled).toBe(true);
});

test("a memo that opens with the summary does not show it twice", async () => {
  const report_markdown = `## Executive Summary\n\n${REPORT.executive_summary}\n\n${REPORT.report_markdown}`;
  show(archive({ run: { ...RUN, report: { ...REPORT, report_markdown } } }).api);
  expect(await screen.findByRole("heading", { name: "Executive Summary" })).toBeTruthy();
  expect(screen.getAllByText(/Revenue reached/)).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: "Summary" })).toBeNull();
});

test("a flagged report lists what to check, by kind", async () => {
  const verification = {
    ...REPORT.verification,
    status: "flagged",
    numeric_pass_rate: 0.9959,
    unverified_prose_numeric: ["Unbacked prose figure '$68.39B'"],
    unverified_citations: ["Fabricated citation X", "Fabricated citation Y"],
  };
  show(archive({ run: { ...RUN, report: { ...REPORT, verification } } }).api);
  expect(await screen.findByText(/Reviewed · 3 to check/)).toBeTruthy();
  expect(screen.getByText("99.6%")).toBeTruthy();
  const open = within(screen.getByRole("region", { name: "To check" }));
  expect(open.getByRole("heading", { name: "Report text (1)" })).toBeTruthy();
  expect(open.getByRole("heading", { name: "Citations (2)" })).toBeTruthy();
  expect(open.queryByText("Figure list")).toBeNull();
});

test("each listed figure stands beside the computed one, and a figure without one gets a dash", async () => {
  const user = userEvent.setup();
  const page = show(archive().api);
  await user.click(await screen.findByRole("tab", { name: "Figures (2)" }));
  expect(page.address()).toBe("/reports/r1?view=figures");
  const cells = (name: RegExp) =>
    within(screen.getByRole("row", { name })).getAllByRole("cell").map((cell) => cell.textContent);
  expect(cells(/Revenue was/).slice(1, 5)).toEqual(["$215.94B", "$215.94B", "FY2026", "CIK0001045810:Revenues:FY2026"]);
  expect(cells(/Calmar was/).slice(1, 5)).toEqual(["−0.64", "—", "—", "No such computed figure"]);
  await user.type(screen.getByRole("searchbox"), "calmar");
  expect(screen.getByText("1 of 2 figures")).toBeTruthy();
});

test("a running report shows its steps as they end, then the report", async () => {
  const { api, state } = archive({ status: { state: "running", started_at: new Date().toISOString() } });
  show(api);
  expect(await screen.findByText("Writing the report")).toBeTruthy();
  const [stream] = Stream.opened as [Stream];
  expect(stream.url).toBe("/api/runs/r1/stream");
  stream.open();
  stream.send("trace", { node: "planner", status: "completed", latency_ms: 1200, summary: "Planned", details: {} });
  expect(step("Plan").getByText("1.2 s")).toBeTruthy();
  expect(step("Financials").getByText("Working…")).toBeTruthy();

  // A dropped connection comes back by itself, and the server starts over from the first step
  stream.fail(0);
  expect(screen.getByText(/connection to the API was lost/)).toBeTruthy();
  stream.open();
  stream.send("trace", { node: "planner", status: "completed", latency_ms: 1200, summary: "Planned", details: {} });
  expect(screen.getAllByText("Planned")).toHaveLength(1);

  state.status = STATUS;
  stream.send("done", {});
  expect(await screen.findByText("Verified")).toBeTruthy();
  expect(stream.readyState).toBe(Stream.CLOSED);
  expect(Stream.opened).toHaveLength(1);
});

test("a run that failed says why and offers the same question again, without starting it", async () => {
  const { api, state, posts } = archive({ status: { state: "running" } });
  show(api);
  await screen.findByText("Writing the report");
  state.status = { ...STATUS, state: "failed", error: "LLM_API_KEY is required for report generation." };
  Stream.opened[0]!.send("error", { error: "LLM_API_KEY is required for report generation." });
  expect(await screen.findByText(/LLM_API_KEY is required/)).toBeTruthy();
  const again = screen.getByRole("link", { name: "Back to the form" });
  expect(again.getAttribute("href")).toBe("/reports?tickers=NVDA&question=How+is+NVDA+growing%3F");
  expect(posts).toEqual([]);
});

test("stopping a run asks the API to cancel it", async () => {
  const user = userEvent.setup();
  const { api, posts } = archive({ status: { state: "running" } });
  show(api);
  await user.click(await screen.findByRole("button", { name: "Stop" }));
  expect(await screen.findByText(/was stopped before it was finished/)).toBeTruthy();
  expect(posts).toEqual(["/api/runs/r1/cancel"]);
});

test("writing a report again takes a second click that names the cost, and keeps the old version in view", async () => {
  const user = userEvent.setup();
  const { api, state, posts } = archive();
  show(api);
  await user.click(await screen.findByRole("button", { name: "Regenerate…" }));
  expect(await screen.findByText(/about \$0\.005 of DeepSeek usage, 22 to 63/)).toBeTruthy();
  expect(posts).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Regenerate report" }));
  expect(await screen.findByText("Writing a new version")).toBeTruthy();
  expect(posts).toEqual(["/api/runs/r1/refresh"]);
  expect(screen.getByRole("cell", { name: "71.07%" })).toBeTruthy();

  state.status = { ...STATUS, refresh: true, state: "failed", error: "Incomplete or flagged analysis." };
  Stream.opened[0]!.send("error", { error: "Incomplete or flagged analysis." });
  expect(await screen.findByText(/was not published\. Incomplete or flagged analysis\./)).toBeTruthy();
  expect(screen.getByRole("cell", { name: "71.07%" })).toBeTruthy();
});

test("an unknown address, an unreadable report and a stopped API each say what is wrong", async () => {
  const unknown = archive();
  unknown.state.status = refused(404, "Report not found.");
  const first = show(unknown.api);
  expect(await screen.findByText(/no report at this address/)).toBeTruthy();
  first.unmount();

  const second = show(archive({ run: refused(409, "This report was saved in a form that this version cannot read.") }).api);
  expect(await screen.findByText(/cannot read/)).toBeTruthy();
  second.unmount();

  show(() => {
    throw new TypeError("Failed to fetch");
  });
  await waitFor(() => expect(screen.getByText(/API does not answer/)).toBeTruthy());
});
