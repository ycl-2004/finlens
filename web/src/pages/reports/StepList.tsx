import { seconds } from "../../format";
import { Term } from "../../glossary/Term";
import type { Step } from "./steps";

const MARK: Record<Step["state"], string> = { waiting: "○", running: "●", done: "✓", failed: "!" };
const LOOK: Record<Step["state"], string> = {
  waiting: "text-faint",
  running: "animate-pulse text-accent",
  done: "text-accent",
  failed: "text-caution",
};
const SAID: Record<Step["state"], string> = {
  waiting: "not started",
  running: "working",
  done: "done",
  failed: "had errors",
};

/** The steps of a run with what each reported. `live` marks the ones under way; a run that is over has none. */
export function StepList({ steps, live }: { steps: readonly Step[]; live: boolean }) {
  return (
    <ol className="grid gap-1.5">
      {steps.map(({ key, term, label, state: stage, event }) => {
        const state = stage === "running" && !live ? "waiting" : stage;
        return (
          <li key={key} className="flex items-baseline gap-2.5">
            <span aria-hidden className={`w-3 shrink-0 text-center text-[12px] ${LOOK[state]}`}>
              {MARK[state]}
            </span>
            <span className={`w-32 shrink-0 font-medium ${state === "waiting" ? "text-faint" : ""}`}>
              <Term k={term}>{label}</Term>
              <span className="sr-only">, {SAID[state]}</span>
            </span>
            <span className="w-14 shrink-0 text-right text-[12px] text-muted tabular-nums">
              {event ? seconds(event.latency_ms) : ""}
            </span>
            <span className="min-w-0 text-[12px] break-words text-muted">
              {event?.summary ?? (state === "running" ? "Working…" : "")}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
