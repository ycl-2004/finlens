import { expect, test } from "vitest";

import { nextSort, readView, sortOf, writeView } from "./view";

const read = (query: string) => readView(new URLSearchParams(query));

test("with nothing chosen the largest companies come first, and a search ranks by match", () => {
  expect(sortOf(read(""))).toEqual({ by: "market_cap_usd", order: "desc" });
  expect(sortOf(read("q=nvid"))).toEqual({ by: "relevance", order: "asc" });
  expect(sortOf(read("q=nvid&sort=roe_pct&order=desc"))).toEqual({ by: "roe_pct", order: "desc" });
});

test("the address holds every choice and nothing that is the default", () => {
  expect(writeView(read("")).toString()).toBe("");
  const query = "q=bank&coverage=full&coverage=partial&sector=Finance&industry=Major+Banks&sort=roe_pct&order=desc&page=3";
  expect(writeView(read(query)).toString()).toBe(query);
});

test("values the API would refuse are left out", () => {
  const view = read("coverage=full&coverage=everything&sort=drop+table&page=-2");
  expect(view.coverage).toEqual(["full"]);
  expect(view.sort).toBeNull();
  expect(view.page).toBe(1);
});

test("a second click on the sorted column turns the order round", () => {
  expect(nextSort(read(""), "market_cap_usd", true)).toEqual({ by: "market_cap_usd", order: "asc" });
  expect(nextSort(read(""), "roe_pct", true)).toEqual({ by: "roe_pct", order: "desc" });
  expect(nextSort(read(""), "ticker", false)).toEqual({ by: "ticker", order: "asc" });
  expect(nextSort(read("sort=ticker&order=asc"), "ticker", false)).toEqual({ by: "ticker", order: "desc" });
});
