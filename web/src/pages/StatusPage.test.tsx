import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { StatusPage } from "./StatusPage";

const MARKET = {
  snapshot: { as_of_date: "2026-12-18", companies: 5412, checked_at: "2026-12-18T22:00:00Z" },
  refresh: { state: "running", stage: "prices", trigger: "manual", started_at: null, finished_at: null, error: null },
  scheduled: true,
  next_scheduled_at: null,
  due: false,
};

function show(fetch: (request: Request) => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(fetch));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <StatusPage />
    </QueryClientProvider>,
  );
}

test("shows the API version and the state of the company index", async () => {
  show(async (request) =>
    Response.json(new URL(request.url).pathname === "/health" ? { status: "ok", version: "9.9.9" } : MARKET),
  );

  expect(await screen.findByText("9.9.9")).toBeTruthy();
  expect(await screen.findByText("5,412")).toBeTruthy();
  expect(screen.getByText("running \u00b7 prices")).toBeTruthy();
  expect(screen.getAllByText("\u2014").length).toBe(1); // no scheduled refresh: a dash, not a date
});

test("says how to start the API when it does not answer", async () => {
  show(async () => {
    throw new TypeError("fetch failed");
  });

  expect((await screen.findByRole("alert")).textContent).toContain("uv run finlens serve");
});
