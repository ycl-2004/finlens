import { expect, test } from "vitest";

import { sectionName } from "./sections";

test("names a section by what its form puts there", () => {
  expect(sectionName("Item1", "10-K")).toBe("Item 1 · Business");
  expect(sectionName("Item1", "10-Q")).toBe("Item 1 · Financial statements or legal proceedings");
  expect(sectionName("Item5.02", "8-K")).toBe("Item 5.02 · Directors and officers");
});

test("without a form, gives a name only when the forms agree", () => {
  expect(sectionName("Item1A")).toBe("Item 1A · Risk factors");
  expect(sectionName("Item1")).toBe("Item 1");
  expect(sectionName("General")).toBe("General");
});
