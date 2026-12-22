import { expect, test } from "vitest";

import { formatQuarterLabel, missingNote, type QuarterlyRow, withMissingQuarters } from "./chartOptions";

const quarter = (fiscal_year: number, fiscal_quarter: "Q1" | "Q2" | "Q3" | "Q4", revenue: number) =>
  ({ fiscal_year, fiscal_quarter, revenue, is_derived_q4: fiscal_quarter === "Q4" }) as QuarterlyRow;

test("a quarter the filings skip keeps its place on the axis, without a figure", () => {
  const rows = withMissingQuarters([quarter(2025, "Q3", 1), quarter(2026, "Q2", 2), quarter(2026, "Q3", 3)]);
  expect(rows.map(formatQuarterLabel)).toEqual(["Q3 FY25", "Q4 FY25", "Q1 FY26", "Q2 FY26", "Q3 FY26"]);
  expect(rows.map((row) => row.revenue ?? null)).toEqual([1, null, null, 2, 3]);
});

test("names the series without any value, unless there is nothing to tell apart", () => {
  expect(missingNote([["Revenue", [1, null]], ["Free cash flow", [null, undefined]]])).toBe(
    "Not available: Free cash flow.",
  );
  expect(missingNote([["Revenue", [1]]])).toBeUndefined();
  expect(missingNote([["Revenue", [null]]])).toBeUndefined();
});
