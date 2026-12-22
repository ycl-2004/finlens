import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";

import type { components } from "../../api/schema";
import { Notice } from "../../components/Notice";
import { TabPanel, Tabs } from "../../components/Tabs";
import { count } from "../../format";
import { numberSources } from "./citations";
import { FiguresTable } from "./FiguresTable";
import { Findings } from "./Findings";
import { ReportText } from "./ReportText";
import { Sources } from "./Sources";
import { StepList } from "./StepList";
import { stepsOf } from "./steps";

type Schemas = components["schemas"];

const VIEWS = ["report", "figures", "steps"] as const;
type View = (typeof VIEWS)[number];

type Props = { run: Schemas["ReportRun"]; report: Schemas["EquityResearchReport"] };

/** A saved report: the memo beside its sources, the figures it lists, and how it was written. */
export function Reader({ run, report }: Props) {
  const [params, setParams] = useSearchParams();
  const view: View = VIEWS.find((id) => id === params.get("view")) ?? "report";
  const [selected, setSelected] = useState<string | null>(null);

  const chunks = useMemo(() => (run.retrieved_chunks ?? []).map((hit) => hit.chunk), [run]);
  const known = useMemo(() => new Set(chunks.map((chunk) => chunk.chunk_id)), [chunks]);
  const numbers = useMemo(() => numberSources(report.executive_summary, report.report_markdown), [report]);
  const claims = report.numeric_claims ?? [];
  // A failed rewrite by the writer is listed there too, but no data is missing for it (`data_tool_errors`)
  const errors = (run.errors ?? []).filter((error) => !error.startsWith("synthesizer("));
  const notes = [...(run.errors ?? []), ...(run.worker_notes ?? [])];
  const text = { numbers, known, selected, onSource: setSelected };
  // Some memos open with the summary itself; it is then not shown twice
  const summaryInMemo = report.report_markdown.includes(report.executive_summary.trim());

  return (
    <div className="grid gap-3.5">
      <Tabs
        name="report"
        label="Parts of the report"
        tabs={[
          ["report", "Report"],
          ["figures", `Figures (${count(claims.length)})`],
          ["steps", "Steps"],
        ]}
        active={view}
        onPick={(next) =>
          setParams((now) => {
            const updated = new URLSearchParams(now);
            if (next === "report") updated.delete("view");
            else updated.set("view", next);
            return updated;
          })
        }
      />
      <TabPanel name="report" active={view}>
        {view === "report" ? (
          <div className="grid grid-cols-1 items-start gap-3.5 lg:grid-cols-12">
            <div className="grid min-w-0 gap-3.5 lg:col-span-8">
              {errors.length > 0 ? (
                <Notice>
                  <p className="font-medium">Part of the data was missing when this report was written:</p>
                  <ul className="mt-0.5 list-disc pl-5 text-[12.5px] text-ink">
                    {errors.map((error, index) => (
                      <li key={index} className="break-words">
                        {error}
                      </li>
                    ))}
                  </ul>
                </Notice>
              ) : null}
              <Findings result={report.verification} />
              <article className="min-w-0 rounded-lg border border-line bg-surface px-5 py-4">
                {summaryInMemo ? null : (
                  <>
                    <h2 className="mb-1.5 text-[13.5px] font-semibold">Summary</h2>
                    <ReportText markdown={report.executive_summary} {...text} />
                    <hr className="my-4 border-line" />
                  </>
                )}
                <ReportText markdown={report.report_markdown} {...text} />
                <p className="mt-5 border-t border-hairline pt-3 text-[12px] text-faint">{report.disclaimer}</p>
              </article>
            </div>
            <div className="min-w-0 lg:sticky lg:top-4 lg:col-span-4">
              <Sources
                chunks={chunks}
                citations={report.citation_claims ?? []}
                numbers={numbers}
                selected={selected}
                onSelect={setSelected}
              />
            </div>
          </div>
        ) : view === "figures" ? (
          <FiguresTable claims={claims} ledger={run.ground_truth_metrics ?? {}} />
        ) : (
          <section className="rounded-lg border border-line bg-surface px-4 py-3.5">
            <StepList steps={stepsOf(run.trace_events ?? [])} live={false} />
            {notes.length > 0 ? (
              <>
                <h2 className="mt-4 mb-1.5 text-[13.5px] font-semibold">Notes from the data layer</h2>
                <ul className="list-disc space-y-1 pl-4 text-[12px] text-muted">
                  {notes.map((note, index) => (
                    <li key={index} className="break-words">
                      {note}
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
          </section>
        )}
      </TabPanel>
    </div>
  );
}
