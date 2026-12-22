import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { answer, api } from "../../api/client";
import { runStatus } from "../../api/queries";
import type { components } from "../../api/schema";
import { PRIMARY, SECONDARY } from "../../components/buttons";
import { rateText, when } from "../../format";
import { Term } from "../../glossary/Term";
import { CheckBadge } from "./CheckBadge";
import { CostNote } from "./CostNote";
import { DataDates } from "./DataDates";
import { findingCount } from "./Findings";

type Schemas = components["schemas"];

function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <dt className="text-muted">{label}</dt>
      <dd className="font-medium tabular-nums">{children}</dd>
    </div>
  );
}

type Props = {
  run: Schemas["ReportRun"];
  report: Schemas["EquityResearchReport"];
  /** A new version is being written. */
  busy: boolean;
};

/** How the check of a saved report ended, how old its data is, and what can be done with it. */
export function ReportHeader({ run, report, busy }: Props) {
  const [asking, setAsking] = useState(false);
  const queryClient = useQueryClient();
  const check = report.verification;
  const checked = check.status !== "skipped";
  const path = { run_id: run.run_id };

  const regenerate = useMutation({
    mutationFn: () => answer(api.POST("/api/runs/{run_id}/refresh", { params: { path } })),
    onSuccess: () => {
      setAsking(false);
      void queryClient.invalidateQueries({ queryKey: runStatus(run.run_id).queryKey });
      void queryClient.invalidateQueries({ queryKey: ["runs", "active"] });
    },
  });

  return (
    <section aria-label="Status" className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2.5">
        <dl className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
          <CheckBadge status={check.status} findings={findingCount(check)} />
          {checked ? (
            <>
              <Fact label={<Term k="numeric_pass_rate">Figures backed</Term>}>{rateText(check.numeric_pass_rate)}</Fact>
              <Fact label={<Term k="citation_pass_rate">Citations backed</Term>}>
                {rateText(check.citation_pass_rate)}
              </Fact>
              <Fact label={<Term k="revision_count">Rewrites</Term>}>{report.revision_count}</Fact>
            </>
          ) : null}
          <Fact label="Written">{when(run.created_at)}</Fact>
        </dl>
        <div className="flex items-center gap-2">
          <a
            href={`/api/runs/${encodeURIComponent(run.run_id)}/export`}
            download
            className={`${SECONDARY} inline-flex items-center`}
          >
            Download Markdown
          </a>
          <button
            type="button"
            aria-expanded={asking}
            disabled={busy}
            onClick={() => setAsking((now) => !now)}
            className={SECONDARY}
          >
            Regenerate…
          </button>
        </div>
      </div>
      <div className="mt-2.5 border-t border-hairline pt-2.5">
        <DataDates runId={run.run_id} writtenAt={run.created_at} />
      </div>
      {asking && !busy ? (
        <div className="mt-2.5 grid gap-2 border-t border-hairline pt-2.5">
          <p>
            <Term k="regenerate">Write this report again</Term> with the same question and today&apos;s data. It replaces
            this version only if it passes the check.
          </p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <button
              type="button"
              disabled={regenerate.isPending}
              onClick={() => regenerate.mutate()}
              className={PRIMARY}
            >
              {regenerate.isPending ? "Starting…" : "Regenerate report"}
            </button>
            <CostNote again />
          </div>
          {regenerate.isError ? (
            <p role="alert" className="text-caution">
              {regenerate.error.message}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
