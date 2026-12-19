import { Link } from "react-router";

import type { components } from "../../api/schema";
import { when } from "../../format";
import { Term } from "../../glossary/Term";
import { reasonText, TERMS } from "../../glossary/terms";

type CompanyDetail = components["schemas"]["CompanyDetail"];

const BADGE: Record<CompanyDetail["coverage"], string> = {
  full: "border-line text-ink",
  partial: "border-caution-line bg-caution-surface text-caution",
  stale: "border-line text-faint",
  none: "border-line text-faint",
};

type Props = {
  ticker: string;
  /** The company's row in the local index, if it has one. */
  company: CompanyDetail | undefined;
  fetchedAt: string | undefined;
  refreshing: boolean;
  onRefresh: () => void;
};

/** Who the company is, how complete its data is, and when that data was fetched. */
export function CompanyHeader({ ticker, company, fetchedAt, refreshing, onRefresh }: Props) {
  const covWhy =
    company && company.reasons.length > 0 ? (
      <div className="mt-1.5 text-[12px] text-muted">
        <span className="mr-2 text-[11.5px] text-faint">{company.ticker}</span>
        {company.reasons.map(reasonText).join("；")}。
      </div>
    ) : null;

  const otherClasses = company ? company.tickers.filter((t) => t !== company.ticker) : [];

  return (
    <div className="flex flex-wrap items-baseline justify-between gap-3">
      <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <Link to="/" className="text-[12px] text-muted hover:text-ink">
          ← Companies
        </Link>
        <h1 className="text-[22px] font-semibold tracking-[-0.01em]">{ticker}</h1>
        {company?.company_name ? <span className="text-[15px] text-muted">{company.company_name}</span> : null}
        {company ? (
          <Term k={`coverage_${company.coverage}`} extra={covWhy} asChild>
            <span
              tabIndex={0}
              className={`inline-block cursor-help rounded-full border px-2 text-[11.5px] leading-[18px] outline-none focus-visible:border-accent ${BADGE[company.coverage]}`}
            >
              {TERMS[`coverage_${company.coverage}`].en}
            </span>
          </Term>
        ) : null}
        {company?.sector ? (
          <span className="text-[12px] text-muted">
            {company.sector}
            {company.industry ? ` · ${company.industry}` : ""}
          </span>
        ) : null}
        {otherClasses.length > 0 ? (
          <span className="text-[11.5px] text-faint">Other classes: {otherClasses.join(", ")}</span>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[12px] text-muted">
        {fetchedAt ? <span>Fetched {when(fetchedAt)} · SEC XBRL, Yahoo Finance, FRED</span> : null}
        <button
          type="button"
          disabled={refreshing}
          onClick={onRefresh}
          className="h-7 rounded-md border border-line bg-surface px-2.5 text-[12px] font-medium text-ink outline-none hover:bg-hover focus-visible:border-accent disabled:opacity-50"
        >
          {refreshing ? "Refreshing…" : "Refresh data"}
        </button>
      </div>
    </div>
  );
}
