import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";

import { activeRuns, type RunQuery } from "../api/queries";
import { useListAddress } from "../components/listAddress";
import { when } from "../format";
import { NewReport } from "./reports/NewReport";
import { RunHistory } from "./reports/RunHistory";

const CHECKS = [
  ["verified", "Verified"],
  ["flagged", "Reviewed, items to check"],
  ["skipped", "Not checked"],
] as const satisfies readonly (readonly [NonNullable<RunQuery["verification_status"]>, string])[];

const CONTROL = "h-8 rounded-md border border-line bg-surface px-2.5 outline-none focus-visible:border-accent";

/** Reports under way. Asked for again while there are any, so that the list empties by itself. */
function UnderWay() {
  const { data = [] } = useQuery({
    ...activeRuns,
    refetchInterval: (query) => (query.state.data?.length ? 5000 : false),
  });
  if (data.length === 0) return null;
  return (
    <section aria-label="Under way" className="rounded-lg border border-line bg-surface px-4 py-3">
      <h2 className="mb-1.5 text-[13.5px] font-semibold">Under way</h2>
      <ul className="grid gap-1">
        {data.map((run) => (
          <li key={run.run_id} className="flex flex-wrap items-baseline gap-x-3">
            <Link
              to={`/reports/${encodeURIComponent(run.run_id)}`}
              className="font-semibold hover:text-accent hover:underline"
            >
              {run.tickers.join(" vs ")}
            </Link>
            <span className="text-muted">Started {when(run.started_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Start a report, follow the ones under way and open the saved ones. */
export function ReportsPage() {
  useListAddress();
  const [params, setParams] = useSearchParams();
  const ticker = params.get("ticker") ?? "";
  const status = CHECKS.find(([id]) => id === params.get("check"))?.[0];
  const rawPage = Number(params.get("page"));
  const page = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 1;

  const change = (patch: Record<string, string>, replace = false) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        for (const [name, value] of Object.entries({ page: "", ...patch })) {
          if (value) next.set(name, value);
          else next.delete(name);
        }
        return next;
      },
      { replace },
    );

  return (
    <div className="grid grid-cols-1 gap-3.5">
      <NewReport tickers={params.get("tickers") ?? ""} question={params.get("question") ?? ""} />
      <UnderWay />
      <div className="flex flex-wrap items-center gap-3">
        <input
          type="search"
          aria-label="Reports on a ticker"
          placeholder="Ticker"
          value={ticker}
          onChange={(event) => change({ ticker: event.target.value.toUpperCase().trim() }, true)}
          className={`${CONTROL} w-32`}
        />
        <select
          aria-label="How the check ended"
          value={status ?? ""}
          onChange={(event) => change({ check: event.target.value })}
          className={CONTROL}
        >
          <option value="">Any check result</option>
          {CHECKS.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <RunHistory
        filter={{ ticker: ticker || undefined, verification_status: status }}
        page={page}
        onPage={(next) => change({ page: next > 1 ? String(next) : "" })}
      />
    </div>
  );
}
