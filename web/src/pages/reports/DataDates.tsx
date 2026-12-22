import { useQuery } from "@tanstack/react-query";

import { answer, api } from "../../api/client";
import { DASH } from "../../format";
import { Term } from "../../glossary/Term";

/** How far the report's data reaches, and whether a newer annual report is out. */
export function DataDates({ runId, writtenAt }: { runId: string; writtenAt: string | null | undefined }) {
  const { data, isError } = useQuery({
    queryKey: ["runs", runId, "freshness", writtenAt],
    queryFn: () => answer(api.GET("/api/runs/{run_id}/freshness", { params: { path: { run_id: runId } } })),
  });
  if (isError) return <p className="text-[12px] text-faint">Without the company index, newer filings are not checked.</p>;
  if (!data) return null;
  return (
    <ul className="grid gap-0.5 text-[12px] text-muted">
      {data.companies.map((company) => (
        <li key={company.ticker} className="flex flex-wrap gap-x-2.5 tabular-nums">
          <span className="font-medium text-ink">
            <Term k="report_dates">{company.ticker} data</Term>
          </span>
          <span>fiscal year to {company.reported_fy_end ?? DASH}</span>
          <span>quarter to {company.reported_quarter_end ?? DASH}</span>
          <span>prices to {company.last_price_date ?? DASH}</span>
          {company.newer_annual_available ? (
            <span className="font-medium text-caution">
              Newer annual report available, fiscal year to {company.catalog_fy_end}
            </span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
