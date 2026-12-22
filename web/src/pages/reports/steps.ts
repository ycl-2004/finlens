import type { components } from "../../api/schema";
import type { TermKey } from "../../glossary/terms";

export type TraceEvent = components["schemas"]["NodeTraceEvent"];
export type Step = {
  key: string;
  term: TermKey;
  label: string;
  state: "waiting" | "running" | "done" | "failed";
  /** What the step reported when it ended. */
  event?: TraceEvent;
};

const WORKERS = [
  ["fundamentals", "step_fundamentals", "Financials"],
  ["filing_rag", "step_filing_rag", "Filing excerpts"],
  ["quant_risk", "step_quant_risk", "Prices and risk"],
] as const satisfies readonly (readonly [string, TermKey, string])[];

const askedForRewrite = (check: TraceEvent | undefined) => check?.details?.status === "needs_revision";

/**
 * Where a report stands, from the events of the steps that have ended: a plan, three workers at the same
 * time, then a draft and its check, repeated while the check sends the draft back.
 */
export function stepsOf(events: readonly TraceEvent[]): Step[] {
  const ended = (node: string) => events.filter((event) => event.node === node);
  const step = (key: string, term: TermKey, label: string, event: TraceEvent | undefined, ready: boolean): Step => ({
    key,
    term,
    label,
    state: event ? (event.status === "error" ? "failed" : "done") : ready ? "running" : "waiting",
    event,
  });

  const plan = ended("planner")[0];
  const workers = WORKERS.map(([node, term, label]) => step(node, term, label, ended(node)[0], plan !== undefined));
  const steps = [step("planner", "step_planner", "Plan", plan, true), ...workers];

  const drafts = ended("synthesizer");
  const checks = ended("verifier");
  let ready = workers.every((worker) => worker.event !== undefined);
  for (let round = 0; round === 0 || askedForRewrite(checks[round - 1]); round++) {
    const again = round === 0 ? "" : ` ${round + 1}`;
    steps.push(step(`write-${round}`, "step_synthesizer", round === 0 ? "Write" : `Rewrite ${round}`, drafts[round], ready));
    steps.push(step(`check-${round}`, "step_verifier", `Check${again}`, checks[round], drafts[round] !== undefined));
    ready = checks[round] !== undefined;
  }
  return steps;
}
