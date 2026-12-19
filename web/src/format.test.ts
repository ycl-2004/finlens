import { expect, test } from "vitest";

import { calendarDayGap, compactShares, DASH, dollarScale, figure, pp, weekdayDate, when } from "./format";

test("a figure is written in the unit the API names for it", () => {
  expect(figure(3_389_279_961_088, "USD")).toBe("$3.39T");
  expect(figure(361_807_000_000, "USD")).toBe("$361.81B");
  expect(figure(48_300_000, "USD")).toBe("$48.3M");
  expect(figure(141.22, "USD")).toBe("$141.22");
  expect(figure(361.807, "USD_B")).toBe("$361.81B");
  expect(figure(14.981, "multiple")).toBe("14.98x");
  expect(figure(101.485082, "pct")).toBe("101.49%");
  expect(figure(0.0482, "ratio")).toBe("0.05");
  expect(figure(24_510_000_000, "shares")).toBe("24,510,000,000");
});

test("a loss keeps its sign, as a minus and not a hyphen", () => {
  expect(figure(-46_892_000_000, "USD")).toBe("−$46.89B");
  expect(figure(-21.82, "pct")).toBe("−21.82%");
});

test("a figure the API does not have is a dash, and zero is zero", () => {
  expect(figure(null, "pct")).toBe(DASH);
  expect(figure(undefined, "USD")).toBe(DASH);
  expect(figure(12, undefined)).toBe(DASH);
  expect(figure(Number.NaN, "pct")).toBe(DASH);
  expect(figure(Number.POSITIVE_INFINITY, "USD")).toBe(DASH);
  expect(figure(0, "pct")).toBe("0.00%");
});

test("negative zero and scaling boundaries format cleanly", () => {
  expect(figure(-0.001, "pct")).toBe("0.00%");
  expect(figure(-0.001, "USD")).toBe("$0.00");
  expect(figure(999_999_999_999, "USD")).toBe("$1.00T");
  expect(figure(999_999_999, "USD")).toBe("$1.00B");
  expect(pp(3.04, true)).toBe("+3.04 pp");
  expect(pp(-1.28, true)).toBe("−1.28 pp");
  expect(compactShares(24_514_000_000)).toBe("24.51B");
  expect(compactShares(794_000_000)).toBe("794.0M");
  expect(dollarScale([45_000_000, 12_000_000]).suffix).toBe("M");
  expect(weekdayDate("2026-11-06")).toBe("Fri 2026-11-06");
  expect(weekdayDate("2026-11-09")).toBe("Mon 2026-11-09");
  expect(calendarDayGap("2026-11-06", "2026-11-09")).toBe(3);
  expect(when("not-a-date")).toBe(DASH);
});
