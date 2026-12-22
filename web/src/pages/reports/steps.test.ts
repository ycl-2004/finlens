import { expect, test } from "vitest";

import { stepsOf, type TraceEvent } from "./steps";

const ended = (node: string, details: Record<string, unknown> = {}, status: TraceEvent["status"] = "completed") => ({
  node,
  status,
  latency_ms: 1000,
  summary: node,
  details,
});
const WORKERS = [ended("quant_risk"), ended("fundamentals"), ended("filing_rag")];
const states = (events: TraceEvent[]) => stepsOf(events).map(({ label, state }) => `${label}: ${state}`);

test("the three workers start together once the plan is there", () => {
  expect(states([])).toEqual([
    "Plan: running",
    "Financials: waiting",
    "Filing excerpts: waiting",
    "Prices and risk: waiting",
    "Write: waiting",
    "Check: waiting",
  ]);
  expect(states([ended("planner")]).slice(0, 5)).toEqual([
    "Plan: done",
    "Financials: running",
    "Filing excerpts: running",
    "Prices and risk: running",
    "Write: waiting",
  ]);
});

test("writing waits for all three workers, whatever their order", () => {
  expect(states([ended("planner"), ...WORKERS.slice(0, 2)])[4]).toBe("Write: waiting");
  expect(states([ended("planner"), ...WORKERS])[4]).toBe("Write: running");
});

test("a draft that is sent back gets a rewrite and a second check", () => {
  const sentBack = [
    ended("planner"),
    ...WORKERS,
    ended("synthesizer"),
    ended("verifier", { status: "needs_revision" }),
  ];
  expect(states(sentBack).slice(4)).toEqual(["Write: done", "Check: done", "Rewrite 1: running", "Check 2: waiting"]);
  const passed = [...sentBack, ended("synthesizer"), ended("verifier", { status: "verified" })];
  expect(states(passed).slice(4)).toEqual(["Write: done", "Check: done", "Rewrite 1: done", "Check 2: done"]);
});

test("a step that ended with an error says so and does not hold up the next", () => {
  const events = [ended("planner"), ...WORKERS.slice(0, 2), ended("filing_rag", {}, "error")];
  expect(states(events).slice(2, 5)).toEqual(["Filing excerpts: failed", "Prices and risk: done", "Write: running"]);
});
