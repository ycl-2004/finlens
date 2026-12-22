import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { type Api, refused, showPage } from "../test/page";
import { ReportsPage } from "./ReportsPage";

const row = (run_id: string, tickers: string[], verification_status: string) => ({
  run_id,
  created_at: "2026-12-20T10:00:00+00:00",
  query: `Question ${run_id}`,
  mode: tickers.length > 1 ? "peer_compare" : "single_stock",
  tickers,
  verification_status,
  revision_count: 1,
  refresh_count: 0,
});
const RUNS = [row("r1", ["NVDA"], "verified"), row("r2", ["NVDA", "AMD"], "flagged")];
const KNOWN = ["NVDA", "AMD", "V", "MA", "KO"];

function server({ total = RUNS.length, source = "postgres" } = {}) {
  const bodies: [string, unknown][] = [];
  const api: Api = async ({ pathname, searchParams }, request) => {
    if (request.method === "POST") {
      bodies.push([pathname, await request.json()]);
      return Response.json(
        { run_id: "new", tickers: [], query: "", refresh: false, state: "running" },
        { status: 202 },
      );
    }
    if (pathname === "/api/runs/active") return [];
    if (pathname === "/api/llmops/report-estimate") return refused(404, "No ablation report found yet.");
    if (pathname.startsWith("/api/companies/")) {
      return KNOWN.includes(pathname.split("/").at(-1)!) ? {} : refused(404, "Ticker not found.");
    }
    if (pathname !== "/api/runs") return { run_id: "new", tickers: [], query: "", refresh: false, state: "running" };
    const check = searchParams.get("verification_status");
    const items = RUNS.filter((run) => !check || run.verification_status === check);
    return Response.json(items, { headers: { "X-Total-Count": String(total), "X-Run-Source": source } });
  };
  return { api, bodies };
}

const generate = () => screen.getByRole("button", { name: /^Generate/ }) as HTMLButtonElement;

test("saved reports are listed with their check, and each opens at its own address", async () => {
  showPage(<ReportsPage />, server().api, "/reports", "/reports");
  const link = await screen.findByRole("link", { name: "NVDA vs AMD" });
  expect(link.getAttribute("href")).toBe("/reports/r2");
  const line = within(link.closest("tr")!);
  expect(line.getByText("Reviewed")).toBeTruthy();
  expect(line.getByText("Question r2")).toBeTruthy();
});

test("the filters and the page are in the address and in the request", async () => {
  const user = userEvent.setup();
  const page = showPage(<ReportsPage />, server({ total: 60 }).api, "/reports?page=2", "/reports");
  expect(await screen.findByText("26–27")).toBeTruthy();
  await user.selectOptions(screen.getByRole("combobox"), "flagged");
  // A new filter starts at the first page
  expect(page.address()).toBe("/reports?check=flagged");
  await waitFor(() => expect(screen.queryByRole("link", { name: "NVDA" })).toBeNull());
  await user.type(screen.getByRole("searchbox"), "amd");
  expect(page.address()).toBe("/reports?check=flagged&ticker=AMD");
  const last = page.requests.filter((url) => url.pathname === "/api/runs").at(-1)!;
  expect(last.search).toBe("?ticker=AMD&verification_status=flagged&limit=25&offset=0");
});

test("a list that comes from memory says that the archive is missing", async () => {
  showPage(<ReportsPage />, server({ source: "memory" }).api, "/reports", "/reports");
  expect(await screen.findByText(/only the reports made since the API started/)).toBeTruthy();
});

test("nothing is paid for until the button is clicked, and then once", async () => {
  const user = userEvent.setup();
  const { api, bodies } = server();
  const page = showPage(<ReportsPage />, api, "/reports", "/reports");
  expect(generate().disabled).toBe(true);
  await user.type(screen.getByLabelText("Tickers"), " nvda ");
  await user.type(screen.getByLabelText(/Question/), "How concentrated are its customers?");
  expect(bodies).toEqual([]);
  await user.click(generate());
  await waitFor(() => expect(page.address()).toBe("/reports/new"));
  expect(bodies).toEqual([
    [
      "/api/analyze",
      { ticker: "NVDA", query: "How concentrated are its customers?", mode: "single_stock", enable_verifier: true },
    ],
  ]);
});

test("several tickers make a comparison, five are too many", async () => {
  const user = userEvent.setup();
  const { api, bodies } = server();
  showPage(<ReportsPage />, api, "/reports?tickers=V+MA&question=Who+grows+faster%3F", "/reports");
  await user.type(screen.getByLabelText("Tickers"), ", v, NVDA AMD KO");
  expect(generate().disabled).toBe(true);
  expect(screen.getByText(/at most 4 companies/)).toBeTruthy();
  await user.clear(screen.getByLabelText("Tickers"));
  await user.type(screen.getByLabelText("Tickers"), "V, MA");
  await user.click(screen.getByRole("button", { name: "Generate comparison" }));
  await waitFor(() =>
    expect(bodies).toEqual([["/api/compare", { tickers: ["V", "MA"], query: "Who grows faster?", enable_verifier: true }]]),
  );
});

test("a mistyped ticker is refused before anything is paid for", async () => {
  const user = userEvent.setup();
  const { api, bodies } = server();
  const page = showPage(<ReportsPage />, api, "/reports", "/reports");
  await user.type(screen.getByLabelText("Tickers"), "NVDIA{Enter}");
  expect(await screen.findByText("NVDIA is not in the company index. Nothing was started.")).toBeTruthy();
  expect(bodies).toEqual([]);
  expect(page.address()).toBe("/reports");
});
