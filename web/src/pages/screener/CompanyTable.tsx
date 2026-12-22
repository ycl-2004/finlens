import type { ReactNode } from "react";
import { Link } from "react-router";

import { DASH, figure, type Unit } from "../../format";
import { Term } from "../../glossary/Term";
import { reasonText, type TermKey, TERMS } from "../../glossary/terms";
import { type Company, type ScreenMetricKey, type Sort } from "./view";

type Props = {
  companies: Company[];
  /** Ordered screening metrics to render as numeric columns. */
  columns: readonly ScreenMetricKey[];
  /** The unit of each screening figure, as the API names it. */
  units: Record<string, Unit> | undefined;
  sort: Sort;
  onSort: (by: string, numeric: boolean) => void;
};

const BADGE: Record<Company["coverage"], string> = {
  full: "border-line text-ink",
  partial: "border-caution-line bg-caution-surface text-caution",
  stale: "border-line text-faint",
  none: "border-line text-faint",
};

function Heading({
  label,
  term,
  by,
  numeric = false,
  sort,
  onSort,
}: {
  label: string;
  term?: TermKey;
  /** The API's name for this order; absent when the column cannot be sorted. */
  by?: string;
  numeric?: boolean;
  sort: Sort;
  onSort: Props["onSort"];
}) {
  const active = by !== undefined && sort.by === by;
  let content: ReactNode = label;
  if (by !== undefined) {
    const button = (
      <button
        type="button"
        onClick={() => onSort(by, numeric)}
        className={`relative rounded-sm text-inherit [text-align:inherit] outline-none decoration-faint decoration-dotted underline-offset-[3px] hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${active ? "text-ink" : ""}`}
      >
        {label}
        {/* Drawn in the cell's padding: sorting a column must not change its width */}
        {active ? (
          <span aria-hidden className="absolute top-1/2 left-full ml-0.5 -translate-y-1/2 text-[8px]">
            {sort.order === "asc" ? "▲" : "▼"}
          </span>
        ) : null}
      </button>
    );
    content = term ? (
      <Term k={term} asChild>
        {button}
      </Term>
    ) : (
      button
    );
  } else if (term) {
    content = <Term k={term}>{label}</Term>;
  }
  return (
    <th
      scope="col"
      aria-sort={active ? (sort.order === "asc" ? "ascending" : "descending") : undefined}
      className={`border-b border-line px-2 py-2 align-bottom font-medium text-muted first:pl-4 last:pr-4 ${numeric ? "min-w-[84px] text-right" : "text-left whitespace-nowrap"}`}
    >
      {content}
    </th>
  );
}

function CoverageBadge({ company }: { company: Company }) {
  const why = company.reasons.length ? (
    <div className="mt-1.5 text-[12px] text-muted">
      <span className="mr-2 text-[11.5px] text-faint">{company.ticker}</span>
      {company.reasons.map(reasonText).join("；")}。
    </div>
  ) : null;
  return (
    <Term k={`coverage_${company.coverage}`} extra={why} asChild>
      <span
        tabIndex={0}
        className={`inline-block cursor-help rounded-full border px-2 text-[11.5px] leading-[18px] outline-none focus-visible:border-accent ${BADGE[company.coverage]}`}
      >
        {TERMS[`coverage_${company.coverage}`].en}
      </span>
    </Term>
  );
}

/** The ticker a search matched when it is not the main one; otherwise how many others there are. */
function OtherTickers({ company }: { company: Company }) {
  const others = company.tickers.filter((ticker) => ticker !== company.ticker);
  if (others.length === 0) return null;
  const matched =
    company.matched_ticker && company.matched_ticker !== company.ticker ? company.matched_ticker : null;
  return (
    <span className="ml-1.5 text-[11.5px] text-faint" title={`Other tickers: ${others.join(", ")}`}>
      {matched ?? `+${others.length}`}
    </span>
  );
}

/** One row per company. Each ticker and name links to its company page; missing figures are dashes, never zeroes. */
export function CompanyTable({ companies, columns, units, sort, onSort }: Props) {
  const heading = { sort, onSort };
  return (
    <table className="w-full border-collapse text-[12.5px]">
      <thead>
        <tr>
          <Heading label="Ticker" term="ticker" by="ticker" {...heading} />
          <Heading label="Company" by="company_name" {...heading} />
          <Heading label="Sector" term="sector" {...heading} />
          <Heading label="Coverage" term="coverage" {...heading} />
          {columns.map((key) => (
            <Heading key={key} label={TERMS[key].en} term={key} by={key} numeric {...heading} />
          ))}
        </tr>
      </thead>
      <tbody>
        {companies.map((company) => {
          const target = `/companies/${encodeURIComponent(company.matched_ticker ?? company.ticker)}`;
          return (
            <tr key={company.cik} className="hover:bg-hover">
              <td className="border-b border-line/60 py-1.5 pr-2 pl-4 whitespace-nowrap">
                <Link
                  to={target}
                  className="rounded-sm font-semibold text-ink outline-none hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  {company.ticker}
                </Link>
                <OtherTickers company={company} />
              </td>
              <td className="max-w-[230px] truncate border-b border-line/60 px-2 py-1.5" title={company.company_name}>
                <Link
                  to={target}
                  className="rounded-sm text-ink outline-none hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  {company.company_name}
                </Link>
              </td>
              <td
                className="border-b border-line/60 px-2 py-1.5 whitespace-nowrap text-muted"
                title={company.industry ?? undefined}
              >
                {company.sector ?? DASH}
              </td>
              <td className="border-b border-line/60 px-2 py-1.5">
                <CoverageBadge company={company} />
              </td>
              {columns.map((key) => (
                <td
                  key={key}
                  className="border-b border-line/60 px-2 py-1.5 text-right whitespace-nowrap tabular-nums last:pr-4"
                >
                  {figure(company.metrics[key], units?.[key])}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
