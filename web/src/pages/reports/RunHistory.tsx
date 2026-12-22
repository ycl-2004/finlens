import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { ApiError } from "../../api/client";
import { runHistory, type RunQuery } from "../../api/queries";
import { ApiUnreachable, Notice } from "../../components/Notice";
import { Pager } from "../../components/Pager";
import { count, when } from "../../format";
import { Term } from "../../glossary/Term";
import { CheckBadge } from "./CheckBadge";

const PAGE_SIZE = 25;
const HEAD = "border-b border-line px-2 py-2 text-left font-medium whitespace-nowrap text-muted first:pl-4 last:pr-4";
const CELL = "border-b border-line/60 px-2 py-1.5 align-top first:pl-4 last:pr-4";

type Props = {
  filter: Pick<RunQuery, "ticker" | "verification_status">;
  page: number;
  onPage: (page: number) => void;
};

/** Saved reports, newest first. Opening one reads the archive and never calls the model. */
export function RunHistory({ filter, page, onPage }: Props) {
  const found = useQuery({
    ...runHistory({ ...filter, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  if (found.isError) {
    return found.error instanceof ApiError ? <Notice>{found.error.message}</Notice> : <ApiUnreachable />;
  }
  if (!found.data) return <p className="py-6 text-muted">Loading reports…</p>;

  const { items, total, fromMemory } = found.data;
  const filtered = Boolean(filter.ticker || filter.verification_status);
  return (
    <div className="grid grid-cols-1 gap-3">
      {fromMemory ? (
        <Notice>
          The report archive is not available, so this lists only the reports made since the API started. Start PostgreSQL
          with <code>docker compose up -d --wait</code>.
        </Notice>
      ) : null}
      <section className="rounded-lg border border-line bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          <p aria-live="polite">
            <span className="font-semibold">{count(total)}</span> {total === 1 ? "report" : "reports"}
          </p>
          <Pager label="Report pages" page={page} size={PAGE_SIZE} shown={items.length} total={total} onPage={onPage} />
        </div>
        {items.length === 0 ? (
          <p className="border-t border-line/60 px-4 py-6 text-center text-muted">
            {total > 0 ? "No reports on this page." : filtered ? "No saved report matches." : "No reports yet."}
          </p>
        ) : (
          <div className={`overflow-x-auto ${found.isPlaceholderData ? "opacity-60" : ""}`}>
            <table className="w-full border-collapse text-[12.5px]">
              <thead>
                <tr>
                  <th className={HEAD}>Companies</th>
                  <th className={`${HEAD} w-full`}>Question</th>
                  <th className={HEAD}>Check</th>
                  <th className={`${HEAD} text-right`}>
                    <Term k="revision_count">Rewrites</Term>
                  </th>
                  <th className={HEAD}>Written</th>
                </tr>
              </thead>
              <tbody>
                {items.map((run) => (
                  <tr key={run.run_id} className="hover:bg-hover">
                    <td className={`${CELL} whitespace-nowrap`}>
                      <Link
                        to={`/reports/${encodeURIComponent(run.run_id)}`}
                        className="rounded-sm font-semibold text-ink outline-none hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                      >
                        {run.tickers.join(" vs ")}
                      </Link>
                    </td>
                    <td className={`${CELL} text-muted`}>
                      <span className="line-clamp-2">{run.query}</span>
                    </td>
                    <td className={CELL}>
                      <CheckBadge status={run.verification_status} />
                    </td>
                    <td className={`${CELL} text-right tabular-nums`}>{run.revision_count}</td>
                    <td className={`${CELL} whitespace-nowrap text-muted`}>{when(run.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
