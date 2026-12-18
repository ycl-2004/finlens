import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom has no layout: the note of a term measures its label with this, and gets nothing to measure
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

afterEach(cleanup);
