import { expect, test } from "vitest";

import { DASH, figure } from "./format";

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
  expect(figure(0, "pct")).toBe("0.00%");
});
