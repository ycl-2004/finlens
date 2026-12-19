import type { components } from "../../api/schema";
import { figure, pct, rateText } from "../../format";
import { Term } from "../../glossary/Term";

type Schemas = components["schemas"];

type Props = {
  ticker: string;
  price: number | null;
  result: Schemas["ReverseDCFResult"] | undefined;
  /** The result belongs to assumptions that have changed since. */
  stale: boolean;
  /** Shown while there is no result. */
  waiting: string;
  metrics: Record<string, Schemas["MetricValue"]>;
};

/** The growth that today's price takes for granted, beside what the company did before. */
export function ReverseDcfCard({ ticker, price, result, stale, waiting, metrics }: Props) {
  const past = Object.entries(metrics).find(([key]) => /^revenue_\d+y_cagr_pct$/.test(key.slice(ticker.length + 1)));
  const pastYears = past ? /_(\d+)y_/.exec(past[0])?.[1] : undefined;

  return (
    <article className="rounded-lg border border-line bg-surface px-4 py-3.5 lg:col-span-12">
      <h2 className="text-[13.5px] font-semibold">
        <Term k="card_reverse_dcf">What the price assumes</Term>
      </h2>
      <div aria-live="polite" aria-busy={stale} className={stale ? "opacity-50" : undefined}>
        {price === null ? (
          <p className="mt-2 text-muted">No quote for {ticker}, so there is no price to explain.</p>
        ) : result === undefined ? (
          <p className="mt-2 text-muted">{waiting}</p>
        ) : result.implied_growth_rate === null ? (
          <p className="mt-2 text-[15px]">
            At {figure(price, "USD")}: {result.warning}
          </p>
        ) : (
          <p className="mt-2 text-[15px]">
            At {figure(price, "USD")}, the price assumes free cash flow grows{" "}
            <b className="text-[20px] font-semibold tracking-[-0.01em] tabular-nums">
              {rateText(result.implied_growth_rate)}
            </b>{" "}
            a year for {result.inputs.projection_years} years.
          </p>
        )}
      </div>
      <p className="mt-1.5 text-[12px] text-muted">
        {result ? (
          <>
            At the Base WACC of {rateText(result.inputs.wacc, 2)} and terminal growth of{" "}
            {rateText(result.inputs.terminal_growth_rate, 2)}.{" "}
          </>
        ) : null}
        {past ? (
          <>
            For comparison, <Term k="revenue_cagr">revenue grew {pct(past[1].value)} a year</Term> over the last{" "}
            {pastYears} fiscal years.
          </>
        ) : null}
      </p>
    </article>
  );
}
