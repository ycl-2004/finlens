import type { components } from "../../api/schema";
import { DASH, figure } from "../../format";
import { Term } from "../../glossary/Term";
import { metricPeriodLabel, periodNote, type TermKey } from "../../glossary/terms";

type MetricValue = components["schemas"]["MetricValue"];
type AnnualRow = components["schemas"]["AnnualPoint"];
type QuarterlyRow = components["schemas"]["QuarterlyPoint"];

type KpiSpec = { key: string; term: TermKey; label: string };

type Props = {
  ticker: string;
  metrics: Record<string, MetricValue>;
  annual: readonly AnnualRow[];
  quarterly: readonly QuarterlyRow[];
  selected: string | null;
  onSelect: (metricName: string) => void;
};

function periodExtra(mv: MetricValue | undefined, annual: readonly AnnualRow[], quarterly: readonly QuarterlyRow[]) {
  if (!mv) return undefined;
  const note = periodNote(mv.period, annual, quarterly);
  if (!note) return undefined;
  return (
    <p className="mt-1.5 text-[12px] text-muted">
      <span className="mr-2 text-[11.5px] text-faint">{metricPeriodLabel(mv)}</span>
      {note}
    </p>
  );
}

/** Six headline tiles plus the live provenance readout line below them. */
export function KpiStrip({ ticker, metrics, annual, quarterly, selected, onSelect }: Props) {
  const get = (name: string) => metrics[`${ticker}:${name}`];

  const tiles: KpiSpec[] = [
    { key: "current_price_usd", term: "current_price_usd", label: "Price" },
    { key: "market_cap_usd", term: "market_cap_usd", label: "Market cap" },
    get("ttm_revenue_usd")
      ? { key: "ttm_revenue_usd", term: "ttm_revenue_usd", label: "Revenue (TTM)" }
      : { key: "revenue_usd", term: "revenue_usd", label: "Revenue (FY)" },
    get("ttm_pe_ratio")
      ? { key: "ttm_pe_ratio", term: "ttm_pe_ratio", label: "P/E (TTM)" }
      : { key: "pe_ratio", term: "pe_ratio", label: "P/E (FY)" },
    { key: "ev_ebitda", term: "ev_ebitda", label: "EV/EBITDA" },
    { key: "beta", term: "beta", label: "Beta vs SPY" },
  ];

  const chosen = selected ? get(selected) : undefined;

  return (
    <div>
      <section
        aria-label="Key figures"
        className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 lg:grid-cols-6"
      >
        {tiles.map((tile) => {
          const mv = get(tile.key);
          const active = selected === tile.key;
          return (
            <Term key={tile.key} k={tile.term} extra={periodExtra(mv, annual, quarterly)} asChild>
              <button
                type="button"
                aria-pressed={active}
                disabled={!mv}
                onClick={() => onSelect(tile.key)}
                className={`group px-3.5 py-3 text-left transition-colors outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent disabled:cursor-default ${
                  active ? "bg-hover" : "bg-surface hover:bg-hover"
                }`}
              >
                <span className="block text-[12px] text-muted decoration-faint decoration-dotted underline-offset-[3px] group-hover:underline">
                  {tile.label}
                </span>
                <span className="mt-0.5 block text-[20px] font-semibold tracking-[-0.01em] tabular-nums">
                  {mv ? figure(mv.value, mv.unit) : DASH}
                </span>
                <span className="mt-0.5 block min-h-[16px] text-[11px] text-faint">
                  {mv ? metricPeriodLabel(mv) : ""}
                </span>
              </button>
            </Term>
          );
        })}
      </section>
      <div className="mt-2 mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-0.5">
        <p aria-live="polite" className="min-h-[18px] text-[12px] text-muted">
          {chosen && selected ? (
            <>
              <code className="font-mono text-[11.5px] text-ink">
                {ticker}:{selected}
              </code>{" "}
              = {figure(chosen.value, chosen.unit)} · {metricPeriodLabel(chosen)} · source{" "}
              <code className="font-mono text-[11.5px] text-ink">{chosen.provenance.identifier}</code> · as of{" "}
              {chosen.provenance.as_of_date}
              {chosen.provenance.formula ? (
                <>
                  {" "}
                  · formula <code className="font-mono text-[11.5px] text-ink">{chosen.provenance.formula}</code>
                </>
              ) : null}
            </>
          ) : (
            "Select a figure to see where it comes from."
          )}
        </p>
        <p lang="zh-CN" className="text-[12px] text-faint">名词解释：把鼠标停在指标名或卡片标题上</p>
      </div>
    </div>
  );
}
