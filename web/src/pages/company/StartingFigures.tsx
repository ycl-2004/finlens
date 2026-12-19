import type { components } from "../../api/schema";
import { compactShares, figure } from "../../format";
import { Term } from "../../glossary/Term";
import type { TermKey } from "../../glossary/terms";

type Inputs = components["schemas"]["DCFInputs"];

const ROWS: readonly (readonly [TermKey, string, (base: Inputs) => string])[] = [
  ["base_fcf", "Free cash flow", (base) => figure(base.base_fcf, "USD")],
  ["cash", "Cash", (base) => figure(base.cash_and_equivalents, "USD")],
  ["total_debt", "Total debt", (base) => figure(base.total_debt, "USD")],
  ["live_shares", "Shares", (base) => compactShares(base.diluted_shares)],
  ["current_price_usd", "Price", (base) => figure(base.current_price, "USD")],
];

/** The company's own figures under all three cases, and the defaults that stand in for missing ones. */
export function StartingFigures({ base, notes }: { base: Inputs; notes: readonly string[] }) {
  return (
    <article className="rounded-lg border border-line bg-surface px-4 py-3.5 lg:col-span-12">
      <h2 className="text-[13.5px] font-semibold">
        <Term k="card_starting_figures">Starting figures, the same for all three</Term>
      </h2>
      <dl className="mt-2 flex flex-wrap gap-x-8 gap-y-2">
        {ROWS.map(([term, label, show]) => (
          <div key={term}>
            <dt className="text-[12px] text-muted">
              <Term k={term}>{label}</Term>
            </dt>
            <dd className="font-semibold tabular-nums">{show(base)}</dd>
          </div>
        ))}
      </dl>
      {notes.length > 0 ? (
        <ul className="mt-2.5 list-disc space-y-1 pl-4 text-[12px] text-muted">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}
