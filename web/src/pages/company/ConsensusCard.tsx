import type { components } from "../../api/schema";
import { DASH, figure, num } from "../../format";
import { Term } from "../../glossary/Term";

type Consensus = components["schemas"]["AnalystConsensus"];

const PERIOD_LABELS: Record<string, string> = {
  "0q": "Current quarter",
  "+1q": "Next quarter",
  "0y": "Current year",
  "+1y": "Next year",
};

type Props = {
  consensus: Consensus | undefined;
  loading: boolean;
  error: string | null;
  skippedForOutage: boolean;
  onRetry: () => void;
};

/** Unofficial Yahoo analyst price targets (range bar) and forward EPS estimates. */
export function ConsensusCard({ consensus, loading, error, skippedForOutage, onRetry }: Props) {
  const targets = consensus?.price_targets ?? null;
  const eps = consensus?.eps_estimates ?? [];

  const points = targets
    ? [targets.low, targets.high, targets.current, targets.mean].filter((v): v is number => v != null)
    : [];
  const lo = points.length >= 2 ? Math.min(...points) : 0;
  const hi = points.length >= 2 ? Math.max(...points) : 1;
  // Pure CSS layout position along the target-price track, not a financial computation
  const at = (value: number) => `${((value - lo) / (hi - lo || 1)) * 100}%`;

  const currencies = [...new Set(eps.map((e) => e.currency).filter((c): c is string => Boolean(c)))];
  const nonUsdCurrency = currencies.find((c) => c.toUpperCase() !== "USD");

  return (
    <article className="min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-2.5 lg:col-span-12 xl:col-span-4">
      <header className="mb-2 flex items-baseline justify-between gap-2.5">
        <h2 className="text-[13.5px] font-semibold">
          <Term k="card_estimates" side="top">
            Analyst estimates
          </Term>
        </h2>
        <span className="inline-block rounded-full border border-line px-2 py-0.5 text-[11px] whitespace-nowrap text-muted">
          Unofficial · Yahoo
        </span>
      </header>

      {skippedForOutage ? (
        <div className="py-6 text-[12px] text-muted">
          <p>Skipped while Yahoo Finance quotes are unavailable (60-second cooldown).</p>
          <button type="button" onClick={onRetry} className="mt-2 text-accent hover:underline">
            Try loading estimates
          </button>
        </div>
      ) : loading && !consensus ? (
        <p className="py-8 text-center text-[12px] text-muted">Loading analyst estimates…</p>
      ) : error ? (
        <div className="py-6 text-[12px] text-caution">
          <p>{error}</p>
          <button type="button" onClick={onRetry} className="mt-2 font-medium underline">
            Retry
          </button>
        </div>
      ) : consensus ? (
        <>
          <p className="mt-1 text-[11.5px] text-muted">
            <Term k="price_target">12-month price targets</Term>
            {targets?.median != null ? `, median ${figure(targets.median, "USD")}` : ""}
          </p>

          {targets && points.length >= 2 ? (
            <div className="relative mx-10 mt-4 h-[44px]" role="img" aria-label="Analyst price target range">
              <div className="absolute top-[30px] right-0 left-0 h-1 rounded-full bg-hairline" />
              {targets.low != null && targets.high != null ? (
                <div
                  className="absolute top-[30px] h-1 rounded-full bg-[#9dc8f7]"
                  style={{ left: at(targets.low), width: `calc(${at(targets.high)} - ${at(targets.low)})` }}
                />
              ) : null}
              {[targets.low, targets.mean, targets.high].map((value, index) =>
                value == null ? null : (
                  <div
                    key={index}
                    className="absolute top-6 h-4 w-0.5 -translate-x-px bg-ink"
                    style={{ left: at(value) }}
                  />
                ),
              )}
              {targets.current == null ? null : (
                <>
                  <div
                    className="absolute top-6 h-4 w-0.5 -translate-x-px bg-series-2"
                    style={{ left: at(targets.current) }}
                  />
                  <div
                    className="absolute top-1 -translate-x-1/2 text-[11px] whitespace-nowrap text-muted"
                    style={{ left: at(targets.current) }}
                  >
                    Price <b className="font-semibold text-ink">{figure(targets.current, "USD")}</b>
                  </div>
                </>
              )}
            </div>
          ) : (
            <p className="py-2 text-[12px] text-muted">No target range reported.</p>
          )}
          {/* In a row of their own: at their places on the bar, close targets would print over each other */}
          {targets && points.length >= 2 ? (
            <dl className="mb-2 flex justify-between gap-2 text-[11px] text-muted">
              {(["low", "mean", "high"] as const).map((name) => (
                <div key={name} className="flex gap-1">
                  <dt className="capitalize">{name}</dt>
                  <dd className="font-semibold tabular-nums text-ink">{figure(targets[name], "USD")}</dd>
                </div>
              ))}
            </dl>
          ) : null}

          {eps.length > 0 ? (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full border-collapse text-[12px]">
                <thead>
                  <tr>
                    <th className="border-b border-hairline py-1.5 pr-2 pl-0 text-left font-medium text-muted">
                      <Term k="eps">EPS estimate</Term>
                    </th>
                    <th className="border-b border-hairline px-2 py-1.5 text-right font-medium text-muted">Mean</th>
                    <th className="border-b border-hairline px-2 py-1.5 text-right font-medium text-muted">Low</th>
                    <th className="border-b border-hairline px-2 py-1.5 text-right font-medium text-muted">High</th>
                    <th className="border-b border-hairline py-1.5 pr-0 pl-2 text-right font-medium text-muted">
                      Analysts
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {eps.map((row) => (
                    <tr key={row.period} className="hover:bg-hover">
                      <td className="border-b border-hairline py-1.5 pr-2 pl-0 text-left whitespace-nowrap">
                        {PERIOD_LABELS[row.period] ?? row.period}
                      </td>
                      <td className="border-b border-hairline px-2 py-1.5 text-right tabular-nums">
                        {nonUsdCurrency ? num(row.mean) : figure(row.mean, "USD")}
                      </td>
                      <td className="border-b border-hairline px-2 py-1.5 text-right tabular-nums">
                        {nonUsdCurrency ? num(row.low) : figure(row.low, "USD")}
                      </td>
                      <td className="border-b border-hairline px-2 py-1.5 text-right tabular-nums">
                        {nonUsdCurrency ? num(row.high) : figure(row.high, "USD")}
                      </td>
                      <td className="border-b border-hairline py-1.5 pr-0 pl-2 text-right tabular-nums">
                        {row.analysts != null ? num(row.analysts, 0) : DASH}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {nonUsdCurrency ? (
            <p className="mt-1.5 text-[11.5px] text-muted">EPS estimates are quoted in {nonUsdCurrency}.</p>
          ) : null}
          {consensus.warnings.length > 0 ? (
            <p className="mt-1.5 text-[11.5px] text-muted">{consensus.warnings.join(" ")}</p>
          ) : null}
        </>
      ) : null}
    </article>
  );
}
