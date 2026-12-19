import type { components } from "../../api/schema";
import { DASH, figure } from "../../format";
import { Term } from "../../glossary/Term";
import { metricPeriodLabel, periodNote, type TermKey } from "../../glossary/terms";

type MetricValue = components["schemas"]["MetricValue"];
type AnnualRow = components["schemas"]["AnnualPoint"];
type QuarterlyRow = components["schemas"]["QuarterlyPoint"];

export type MetricRowSpec = readonly [key: string, term: TermKey, label: string];

export const RISK_METRICS: readonly MetricRowSpec[] = [
  ["annualized_return_pct", "annualized_return_pct", "Annualized return"],
  ["annualized_volatility_pct", "annualized_volatility_pct", "Annualized volatility"],
  ["beta", "beta", "Beta vs SPY"],
  ["sharpe_ratio", "sharpe_ratio", "Sharpe ratio"],
  ["sortino_ratio", "sortino_ratio", "Sortino ratio"],
  ["max_drawdown_pct", "max_drawdown_pct", "Maximum drawdown"],
  ["var_95_historical_pct", "var_95_historical_pct", "VaR 95%, 1-day, historical"],
  ["cvar_95_pct", "cvar_95_pct", "CVaR 95%, 1-day"],
  ["dist_from_52w_high_pct", "dist_from_52w_high_pct", "Distance from 52-week high"],
  ["range_52w_position_pct", "range_52w_position_pct", "Position in 52-week range"],
  ["price_vs_sma200_pct", "price_vs_sma200_pct", "Price vs 200-day average"],
];

export const QUALITY_METRICS: readonly MetricRowSpec[] = [
  ["roe_pct", "roe_pct", "Return on equity"],
  ["roic_pct", "roic_pct", "Return on invested capital"],
  ["roa_pct", "roa_pct", "Return on assets"],
  ["debt_to_equity", "debt_to_equity", "Debt to equity"],
  ["net_debt_to_ebitda", "net_debt_to_ebitda", "Net debt to EBITDA"],
  ["interest_coverage", "interest_coverage", "Interest coverage"],
  ["current_ratio", "current_ratio", "Current ratio"],
  ["fcf_to_net_income", "fcf_to_net_income", "FCF to net income"],
  ["sbc_pct_of_revenue", "sbc_pct_of_revenue", "Stock comp, % of revenue"],
  ["rd_intensity_pct", "rd_intensity_pct", "R&D, % of revenue"],
  ["capex_intensity_pct", "capex_intensity_pct", "Capex, % of revenue"],
];

export const VALUATION_METRICS: readonly MetricRowSpec[] = [
  ["pe_ratio", "pe_ratio", "P/E, last fiscal year"],
  ["ttm_pe_ratio", "ttm_pe_ratio", "P/E, TTM"],
  ["ttm_ps_ratio", "ttm_ps_ratio", "P/S, TTM"],
  ["ttm_p_fcf_ratio", "ttm_p_fcf_ratio", "P/FCF, TTM"],
  ["ev_ebitda", "ev_ebitda", "EV/EBITDA"],
  ["ev_sales", "ev_sales", "EV/Sales"],
  ["pb_ratio", "pb_ratio", "P/B"],
  ["fcf_yield_pct", "fcf_yield_pct", "FCF yield"],
  ["earnings_yield_pct", "earnings_yield_pct", "Earnings yield"],
  ["dcf_implied_share_price_usd", "dcf_implied_share_price_usd", "DCF value per share, default inputs"],
  ["dcf_upside_pct", "dcf_upside_pct", "DCF value vs price"],
];

type Props = {
  span: string;
  title: string;
  term: TermKey;
  sub?: string;
  subTerm?: TermKey;
  ticker: string;
  metrics: Record<string, MetricValue>;
  annual: readonly AnnualRow[];
  quarterly: readonly QuarterlyRow[];
  rows: readonly MetricRowSpec[];
  selected: string | null;
  onSelect: (metricName: string) => void;
};

/** Clickable provenance table card with card-side glossary tooltips. */
export function MetricTableCard({
  span,
  title,
  term,
  sub,
  subTerm,
  ticker,
  metrics,
  annual,
  quarterly,
  rows,
  selected,
  onSelect,
}: Props) {
  return (
    <article className={`min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-2.5 ${span}`}>
      <header className="mb-2 flex items-baseline justify-between gap-2.5">
        <h2 className="text-[13.5px] font-semibold">
          <Term k={term} side="top">
            {title}
          </Term>
        </h2>
        {sub ? (
          <p className="text-right text-[12px] text-muted">
            {subTerm ? (
              <Term k={subTerm} side="top">
                {sub}
              </Term>
            ) : (
              sub
            )}
          </p>
        ) : null}
      </header>
      <table className="w-full border-collapse text-[12px]">
        <tbody>
          {rows.map(([key, termKey, label]) => {
            const mv = metrics[`${ticker}:${key}`];
            const active = selected === key;
            const pNote = mv ? periodNote(mv.period, annual, quarterly) : "";
            const extra =
              mv && pNote ? (
                <p className="mt-1.5 text-[12px] text-muted">
                  <span className="mr-2 text-[11.5px] text-faint">{metricPeriodLabel(mv)}</span>
                  {pNote}
                </p>
              ) : undefined;
            return (
              <Term key={key} k={termKey} side="right" sideOffset={24} extra={extra} asChild>
                <tr
                  tabIndex={0}
                  role="button"
                  aria-pressed={active}
                  onClick={() => mv && onSelect(key)}
                  onKeyDown={(event) => {
                    if (mv && (event.key === "Enter" || event.key === " ")) {
                      event.preventDefault();
                      onSelect(key);
                    }
                  }}
                  className={`group outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent ${
                    mv ? "cursor-pointer" : "cursor-help"
                  } ${active ? "bg-hover" : "hover:bg-hover"}`}
                >
                  <td className="border-b border-hairline py-1.5 pr-2 pl-0 text-left whitespace-nowrap decoration-faint decoration-dotted underline-offset-[3px] group-hover:underline">
                    {label}
                  </td>
                  <td className="border-b border-hairline px-2 py-1.5 text-right whitespace-nowrap tabular-nums">
                    {mv ? figure(mv.value, mv.unit) : DASH}
                  </td>
                  <td className="border-b border-hairline py-1.5 pr-0 pl-2 text-right text-[11px] whitespace-nowrap text-faint">
                    {mv ? metricPeriodLabel(mv) : ""}
                  </td>
                </tr>
              </Term>
            );
          })}
        </tbody>
      </table>
    </article>
  );
}

/** Extract trailing trading-day window label from live risk metrics (e.g. "trailing 250 trading days"). */
export function riskWindowLabel(ticker: string, metrics: Record<string, MetricValue>): string {
  const sample =
    metrics[`${ticker}:annualized_volatility_pct`] ??
    metrics[`${ticker}:max_drawdown_pct`] ??
    metrics[`${ticker}:beta`];
  const match = sample ? /^(\d+)D$/.exec(sample.period) : null;
  return match ? `trailing ${match[1]} trading days` : "trailing trading days";
}
