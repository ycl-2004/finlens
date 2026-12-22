import { useState } from "react";

import type { components } from "../../api/schema";
import { DASH, figure } from "../../format";
import { Term } from "../../glossary/Term";
import { metricPeriodLabel, termOfMetric, TERMS } from "../../glossary/terms";

type Schemas = components["schemas"];

const HEAD = "border-b border-line px-2 py-2 font-medium whitespace-nowrap text-muted first:pl-4 last:pr-4";
const CELL = "border-b border-line/60 px-2 py-1.5 align-top first:pl-4 last:pr-4";

function Metric({ id, extra }: { id: string; extra?: string | null }) {
  const [company = "", name = ""] = id.split(":");
  const term = termOfMetric(name);
  return (
    <>
      <span className="mr-1.5 font-medium">{company.replace("_vs_", " vs ")}</span>
      {term ? (
        <Term
          k={term}
          extra={extra ? <p className="mt-1.5 font-mono text-[11.5px] break-words text-muted">{extra}</p> : undefined}
        >
          {TERMS[term].en}
        </Term>
      ) : (
        <code className="font-mono text-[11.5px]">{name || id}</code>
      )}
    </>
  );
}

type Props = {
  claims: readonly Schemas["NumericClaim"][];
  ledger: Readonly<Record<string, Schemas["MetricValue"]>>;
};

/** Every figure the writer listed, beside the computed figure it names and where that one comes from. */
export function FiguresTable({ claims, ledger }: Props) {
  const [text, setText] = useState("");
  const wanted = text.trim().toLowerCase();
  const shown = claims.filter((claim) => {
    const term = termOfMetric(claim.source_metric_id.split(":")[1] ?? "");
    return [claim.source_metric_id, claim.claim_text, term ? TERMS[term].en : ""].some((part) =>
      part.toLowerCase().includes(wanted),
    );
  });
  if (claims.length === 0) {
    return <p className="rounded-lg border border-line bg-surface px-4 py-4 text-muted">The writer listed no figures.</p>;
  }
  return (
    <section className="rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center gap-3 px-4 py-2.5">
        <input
          type="search"
          aria-label="Find a figure"
          placeholder="Find a figure"
          value={text}
          onChange={(event) => setText(event.target.value)}
          className="h-8 w-56 rounded-md border border-line bg-surface px-2.5 outline-none focus-visible:border-accent"
        />
        <p aria-live="polite" className="text-muted">
          {wanted ? `${shown.length} of ${claims.length} figures` : `${claims.length} figures`}
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[12.5px]">
          <thead>
            <tr className="text-left">
              <th className={HEAD}>Figure</th>
              <th className={`${HEAD} text-right`}>In the report</th>
              <th className={`${HEAD} text-right`}>Computed</th>
              <th className={HEAD}>Period</th>
              <th className={HEAD}>Source</th>
              <th className={`${HEAD} w-1/3`}>
                <Term k="figure_note">Writer&apos;s note (not checked)</Term>
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((claim, index) => {
              const computed = ledger[claim.source_metric_id];
              return (
                <tr key={index} className="hover:bg-hover">
                  <td className={CELL}>
                    <Metric id={claim.source_metric_id} extra={computed?.provenance.formula} />
                  </td>
                  <td className={`${CELL} text-right whitespace-nowrap tabular-nums`}>
                    {figure(claim.reported_value, claim.unit)}
                  </td>
                  <td className={`${CELL} text-right whitespace-nowrap tabular-nums`}>
                    {computed ? figure(computed.value, computed.unit) : DASH}
                  </td>
                  <td className={`${CELL} whitespace-nowrap text-muted`}>
                    {computed ? metricPeriodLabel(computed) : DASH}
                  </td>
                  <td className={`${CELL} max-w-[260px] font-mono text-[11px] break-all text-muted`}>
                    {computed?.provenance.identifier ?? "No such computed figure"}
                  </td>
                  <td className={`${CELL} text-muted`}>{claim.claim_text}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
