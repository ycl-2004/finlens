import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import contract from "../../api/openapi.json";
import type { components } from "../../api/schema";
import { type Api, refused, showPage } from "../../test/page";
import { CompanyPage } from "../CompanyPage";
import { type Draft, draftOf, RATE_LIMITS, rateProblem, RATES, requestOf, YEAR_LIMITS, yearsProblem } from "./assumptions";

type Schemas = components["schemas"];

const BASE: Schemas["DCFInputs"] = {
  ticker: "NVDA",
  as_of_date: "2026-12-18",
  base_fcf: 148_700_000_000,
  wacc: 0.145,
  terminal_growth_rate: 0.025,
  projection_years: 5,
  cash_and_equivalents: 60_000_000_000,
  total_debt: 8_500_000_000,
  diluted_shares: 24_300_000_000,
  current_price: 141.22,
  fcf_growth_rate: 0.18,
  growth_stages: null,
};
const SEED: Schemas["DCFScenarios"] = {
  base: BASE,
  bear: { fcf_growth_rate: 0.15, wacc: 0.155 },
  bull: { fcf_growth_rate: 0.21, wacc: 0.135 },
};

const snapshot = (forecast: Schemas["ForecastSeed"]) => ({
  ticker: "NVDA",
  fetched_at: "2026-12-19T10:00:00Z",
  annual_history: {},
  quarterly_history: {},
  price_series: { NVDA: [{ date: "2026-12-18", close: 141.22 }] },
  ground_truth_metrics: {
    "NVDA:revenue_4y_cagr_pct": {
      name: "revenue_4y_cagr_pct",
      value: 68.3,
      unit: "pct",
      period: "FY2022-FY2026",
      provenance: { source: "computed", identifier: "x", as_of_date: "2026-01-25", formula: null },
    },
  },
  dcf_results: {},
  forecasts: { NVDA: forecast },
  worker_notes: [],
  errors: [],
});

const result = (inputs: Schemas["DCFInputs"], value: number): Schemas["DCFResult"] => ({
  ticker: "NVDA",
  as_of_date: "2026-12-18",
  inputs,
  projected_fcfs: [],
  pv_projected_fcfs: 1,
  terminal_value: 1,
  pv_terminal_value: 1_500_000_000_000,
  enterprise_value: 2_270_000_000_000,
  equity_value: 1,
  implied_share_price: value,
  upside_pct: -32.33,
  sensitivity_grid: [
    { wacc: 0.135, terminal_growth_rate: 0.025, implied_share_price: 150.5 },
    { wacc: 0.145, terminal_growth_rate: 0.025, implied_share_price: value },
    { wacc: 0.145, terminal_growth_rate: 0.03, implied_share_price: 98.1 },
  ],
});

function forecastApi(forecast: Schemas["ForecastSeed"], reverse: Partial<Schemas["ReverseDCFResult"]> = {}) {
  const sent: { path: string; body: Promise<Schemas["DCFScenarios"]> }[] = [];
  const api: Api = (url, request) => {
    if (url.pathname.endsWith("/snapshot")) return snapshot(forecast);
    if (url.pathname.startsWith("/api/valuation/")) {
      sent.push({ path: url.pathname, body: request.clone().json() });
      if (url.pathname.endsWith("/reverse")) {
        return { inputs: BASE, implied_growth_rate: 0.29023, matched_price: 141.22, warning: null, ...reverse };
      }
      return { bear: result(BASE, 78.48), base: result(BASE, 95.56), bull: result(BASE, 117.3) };
    }
    return refused(404, "Not in catalog.");
  };
  return { api, sent: (path: string) => sent.filter((s) => s.path.endsWith(path)) };
}

const open = (api: Api) => showPage(<CompanyPage />, api, "/companies/NVDA?tab=forecasts", "/companies/:ticker");

test("the limits of the fields are those of the API contract", () => {
  const { properties } = contract.components.schemas.DCFInputs;
  for (const rate of RATES) {
    const spec = properties[rate] as Record<string, unknown>;
    const bounds = (Array.isArray(spec.anyOf) ? spec.anyOf[0] : spec) as Record<string, number | undefined>;
    const { min, max, minAllowed } = RATE_LIMITS[rate];
    expect(bounds[minAllowed ? "minimum" : "exclusiveMinimum"], rate).toBeCloseTo(min / 100);
    expect(bounds.exclusiveMaximum, rate).toBeCloseTo(max / 100);
  }
  expect(properties.projection_years).toMatchObject({ minimum: YEAR_LIMITS.min, maximum: YEAR_LIMITS.max });
});

test("fields hold percent, the request holds fractions on the company's own figures", () => {
  const draft = draftOf(SEED);
  expect(draft.base).toEqual({ fcf_growth_rate: "18", wacc: "14.5", terminal_growth_rate: "2.5" });
  expect(draft.bear).toEqual({ fcf_growth_rate: "15", wacc: "15.5", terminal_growth_rate: "2.5" });
  expect(requestOf(draft, SEED)).toEqual({
    base: BASE,
    bear: { fcf_growth_rate: 0.15, wacc: 0.155, terminal_growth_rate: 0.025 },
    bull: { fcf_growth_rate: 0.21, wacc: 0.135, terminal_growth_rate: 0.025 },
  });

  const wrong = (change: Partial<Draft["base"]>) => requestOf({ ...draft, base: { ...draft.base, ...change } }, SEED);
  for (const change of [{ wacc: "" }, { wacc: "abc" }, { wacc: "2" }, { wacc: "35" }, { fcf_growth_rate: "-50" }, { fcf_growth_rate: "100" }]) {
    expect(wrong(change), JSON.stringify(change)).toBeNull();
  }
  expect(wrong({ terminal_growth_rate: "0" })).not.toBeNull();
  expect(rateProblem({ fcf_growth_rate: "5", wacc: "3", terminal_growth_rate: "3" }, "terminal_growth_rate")).toBe("Must stay below WACC.");
  expect([yearsProblem("2"), yearsProblem("5.5"), yearsProblem("11")]).not.toContain(null);
  expect(yearsProblem("10")).toBeNull();
});

test("opens on what the price assumes, then the three cases and the grid", async () => {
  const { api, sent } = forecastApi({ scenarios: SEED, skip: null, notes: ["DCF uses a default."] });
  open(api);

  expect(await screen.findByText("29.0%")).toBeTruthy();
  expect(screen.getByText("revenue grew 68.30% a year")).toBeTruthy();
  const row = (await screen.findByText("$78.48")).closest("tr")!;
  expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["$78.48", "$95.56", "$117.30"]);
  expect(screen.getByText("DCF uses a default.")).toBeTruthy();

  const grid = screen.getByText("Sensitivity of the Base case").closest("article")!;
  expect(within(grid).getByText("$150.50").className).toContain("bg-accent");
  expect(within(grid).getByText("$95.56").getAttribute("aria-current")).toBe("true");
  expect(within(grid).getAllByText("—")).toHaveLength(1);
  expect(sent("/scenarios")).toHaveLength(1);
  expect(sent("/reverse")).toHaveLength(1);
});

test("recalculates once after typing, sends nothing while a field is wrong, and resets", async () => {
  const user = userEvent.setup();
  const { api, sent } = forecastApi({ scenarios: SEED, skip: null, notes: [] });
  open(api);
  await screen.findByText("$78.48");

  const wacc = screen.getByRole("textbox", { name: "Bear WACC, percent" });
  await user.clear(wacc);
  expect(screen.getByRole("alert").textContent).toBe("Bear WACC: Enter a number.");
  await new Promise((resolve) => setTimeout(resolve, 400));
  expect(sent("/scenarios")).toHaveLength(1);
  expect(screen.getByText("$78.48")).toBeTruthy();

  await user.type(wacc, "12.25");
  await waitFor(() => expect(sent("/scenarios")).toHaveLength(2));
  expect((await sent("/scenarios")[1]!.body).bear.wacc).toBe(0.1225);
  // Only Base feeds the reverse DCF
  expect(sent("/reverse")).toHaveLength(1);

  // A visit to another tab keeps what was typed
  await user.click(screen.getByRole("tab", { name: "Overview" }));
  await user.click(screen.getByRole("tab", { name: "Forecasts" }));
  expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Bear WACC, percent" }).value).toBe("12.25");

  await user.click(screen.getByRole("button", { name: "Reset to defaults" }));
  expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Bear WACC, percent" }).value).toBe("15.5");
});

test("says why a company has no DCF, and when no growth rate explains the price", async () => {
  const skipped = forecastApi({ scenarios: null, skip: "financial_sector", notes: ["FCFF DCF skipped."] });
  const { unmount } = open(skipped.api);
  expect(await screen.findByText("No DCF for NVDA")).toBeTruthy();
  expect(screen.getByText(/银行、保险/)).toBeTruthy();
  expect(skipped.sent("")).toHaveLength(0);
  unmount();

  open(forecastApi({ scenarios: SEED, skip: null, notes: [] }, { implied_growth_rate: null, matched_price: null, warning: "No growth explains it." }).api);
  expect(await screen.findByText("At $141.22: No growth explains it.")).toBeTruthy();
});

test("a wrong field left behind says what to do, and a failed calculation can be retried", async () => {
  const user = userEvent.setup();
  const { api, sent } = forecastApi({ scenarios: SEED, skip: null, notes: [] });
  let down = true;
  open((url, request) => {
    const answer = api(url, request);
    return down && url.pathname.endsWith("/scenarios") ? refused(503, "Calculation is down.") : answer;
  });

  expect((await screen.findByRole("alert")).textContent).toBe("Calculation is down. Retry");
  expect(screen.getByText("Not calculated.")).toBeTruthy();
  down = false;
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("$78.48")).toBeTruthy();
  expect(sent("/reverse")).toHaveLength(1);

  await user.clear(screen.getByRole("textbox", { name: "Years projected" }));
  await user.click(screen.getByRole("tab", { name: "Overview" }));
  await user.click(screen.getByRole("tab", { name: "Forecasts" }));
  expect(screen.getAllByText("Correct the marked fields to calculate.")).toHaveLength(2);
  expect(screen.getByRole("alert").textContent).toBe("Years projected: A whole number from 3 to 10.");
});
