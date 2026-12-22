import { expect, test } from "vitest";

import { entryOf, reasonText, termOfMetric, TERMS } from "./terms";

test("every part an entry lists is an entry itself", () => {
  for (const [key, entry] of Object.entries(TERMS)) {
    for (const part of "parts" in entry ? entry.parts : []) {
      expect(entryOf(part), `${key} lists ${part}`).toBeDefined();
    }
  }
});

test("a coverage reason is said in words, and an unknown one is shown as it came", () => {
  expect(reasonText("missing:capex")).toBe("年报里缺资本开支");
  expect(reasonText("no_ttm")).toBe("凑不齐最近四个季度的数");
  expect(reasonText("ifrs_only")).toBe("按国际会计准则（IFRS）申报");
  expect(reasonText("missing:some_new_field")).toBe("年报里缺some_new_field");
  expect(reasonText("a_code_added_later")).toBe("a_code_added_later");
});

test("a metric is explained by its own entry, or by the one it shares with others", () => {
  expect(termOfMetric("ttm_pe_ratio")).toBe("ttm_pe_ratio");
  expect(termOfMetric("revenue_4y_cagr_pct")).toBe("revenue_cagr");
  expect(termOfMetric("peer_spread_roe_pp")).toBe("peer_spread");
  expect(termOfMetric("a_metric_added_later")).toBeUndefined();
});
