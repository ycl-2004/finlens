import { expect, test } from "vitest";

import { entryOf, reasonText, TERMS } from "./terms";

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
