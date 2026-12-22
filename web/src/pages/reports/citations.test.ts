import { expect, test } from "vitest";

import { linkSources, numberSources, sourceOf } from "./citations";

const A = "NVDA:10-K:2026-02-25:Item1A:000";
const B = "BRK-B:10-Q:2026-11-02:Item2:014";
const C = "MA:8-K:2026-10-29:Item5.02:001";

test("excerpts are numbered in reading order, and one cited twice keeps its number", () => {
  const numbers = numberSources(`Summary [${B}].`, `Text [${A}] and again [${B}], then [${C}].`);
  expect([...numbers]).toEqual([
    [B, 1],
    [A, 2],
    [C, 3],
  ]);
});

test("a cited ID becomes a link that leads back to the same excerpt", () => {
  const text = `Risks [${A}]. See [${B}; ${C}] and [a note].`;
  const linked = linkSources(text, numberSources(text));
  const links = [...linked.matchAll(/\[(\d)\]\((\S+?)\)/g)].map(([, number, href]) => [number, sourceOf(href)]);
  expect(links).toEqual([
    ["1", A],
    ["2", B],
    ["3", C],
  ]);
  expect(linked).toContain("[a note]");
  expect(linked).not.toContain(`[${A}]`);
});

test("any other link is no source", () => {
  expect(sourceOf("https://example.com/#source-x")).toBeNull();
  expect(sourceOf(undefined)).toBeNull();
});
