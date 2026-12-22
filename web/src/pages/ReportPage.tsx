import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { runStatus, type RunStatus, savedRun } from "../api/queries";
import { listAddress } from "../components/listAddress";
import { ApiUnreachable, Notice } from "../components/Notice";
import { Reader } from "./reports/Reader";
import { ReportHeader } from "./reports/ReportHeader";
import { RunProgress } from "./reports/RunProgress";

/** One report: its progress while it is written, then the reader. Opening it never calls the model. */
export function ReportPage() {
  const { runId = "" } = useParams();
  // Keyed, so that a source picked in one report is not looked for in the next
  return <Report key={runId} id={runId} />;
}

function Failure({ status }: { status: RunStatus }) {
  const stopped = status.state === "cancelled";
  if (status.refresh) {
    return (
      <Notice>
        {stopped ? "The new version was stopped." : `The new version was not published. ${status.error ?? ""}`} The
        version below is the earlier one.
      </Notice>
    );
  }
  const again = new URLSearchParams({ tickers: status.tickers.join(" "), question: status.query });
  return (
    <Notice>
      {stopped ? "This report was stopped before it was finished." : (status.error ?? "This report failed.")}{" "}
      <Link className="font-medium underline" to={`/reports?${again.toString()}`}>
        Back to the form
      </Link>
    </Notice>
  );
}

function Report({ id }: { id: string }) {
  const statusQuery = useQuery(runStatus(id));
  const status = statusQuery.data;
  const active = status?.state === "running" || status?.state === "saving";
  // A report being written again stays readable in its earlier version
  const run = useQuery({ ...savedRun(id), enabled: status?.state === "completed" || status?.refresh === true });

  if (statusQuery.isError) {
    if (!(statusQuery.error instanceof ApiError)) return <ApiUnreachable />;
    return (
      <Notice>
        {statusQuery.error.status === 404
          ? "There is no report at this address. One that was still being written is lost when the API stops."
          : statusQuery.error.message}{" "}
        <Link className="underline" to="/reports">
          All reports
        </Link>
      </Notice>
    );
  }
  if (!status) return <p className="py-8 text-muted">Loading report…</p>;

  const saved = run.data;
  const report = saved?.report;
  return (
    <div className="grid gap-3.5">
      <header>
        <Link to={listAddress("/reports")} className="text-[12px] text-muted hover:text-ink">
          ← Reports
        </Link>
        <h1 className="mt-0.5 flex flex-wrap items-baseline gap-x-2 text-[22px] font-semibold tracking-[-0.01em]">
          {status.tickers.map((ticker, index) => (
            <span key={ticker} className="flex items-baseline gap-x-2">
              {index > 0 ? <span className="text-[15px] font-normal text-faint">vs</span> : null}
              <Link to={`/companies/${encodeURIComponent(ticker)}`} className="hover:text-accent hover:underline">
                {ticker}
              </Link>
            </span>
          ))}
        </h1>
        <p className="mt-0.5 max-w-[90ch] text-muted">{status.query}</p>
      </header>

      {active ? <RunProgress status={status} /> : null}
      {status.state === "failed" || status.state === "cancelled" ? <Failure status={status} /> : null}
      {status.archived === false ? (
        <Notice>This report is not in the database and is lost when the API stops. Download it to keep it.</Notice>
      ) : null}

      {run.isError ? (
        <Notice>{run.error.message}</Notice>
      ) : saved && report ? (
        <>
          <ReportHeader run={saved} report={report} busy={active} />
          <Reader run={saved} report={report} />
        </>
      ) : saved ? (
        <Notice>This run was saved without a report.</Notice>
      ) : run.isFetching ? (
        <p className="py-8 text-muted">Loading report…</p>
      ) : null}
    </div>
  );
}
