import type { ReactNode } from "react";

import type { components } from "../../api/schema";
import { Chart, type ChartOption } from "../../components/Chart";
import { compactShares, count, DASH, type DollarScale, num, pct, scaledUsd } from "../../format";
import { Term } from "../../glossary/Term";
import type { TermKey } from "../../glossary/terms";

export type AnnualRow = components["schemas"]["AnnualPoint"];
export type QuarterlyRow = components["schemas"]["QuarterlyPoint"];

export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"] as const;
export const INK = "#1a1f36";
export const MUTED = "#5b6478";
export const BORDER = "#e3e8ee";
export const HAIRLINE = "#eef1f4";
export const AXIS = "#d5dbe1";
export const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", sans-serif';

export const axisCommon = {
  axisLine: { lineStyle: { color: AXIS } },
  axisTick: { show: false },
  axisLabel: { color: MUTED, fontSize: 11 },
  splitLine: { lineStyle: { color: HAIRLINE } },
};

export const legendStyle = {
  top: 0,
  left: 0,
  icon: "roundRect",
  itemWidth: 10,
  itemHeight: 10,
  itemGap: 14,
  textStyle: { color: MUTED, fontSize: 11 },
};

export const axisTooltip = (pointer: "line" | "shadow", fmt: (value: number) => string) => ({
  trigger: "axis",
  axisPointer: {
    type: pointer,
    lineStyle: { color: AXIS },
    shadowStyle: { color: "rgba(26,31,54,0.04)" },
  },
  valueFormatter: (value: unknown) => (typeof value === "number" ? fmt(value) : DASH),
  backgroundColor: "#ffffff",
  borderColor: BORDER,
  borderWidth: 1,
  padding: [8, 10],
  textStyle: { color: INK, fontSize: 12, fontFamily: FONT },
  extraCssText: "box-shadow:0 4px 12px rgba(26,31,54,.08);border-radius:6px;",
});

export const barSeries = (name: string, data: (number | null)[], colorIndex: number) => ({
  name,
  type: "bar",
  data,
  barMaxWidth: 16,
  barGap: "14%",
  itemStyle: { color: SERIES[colorIndex], borderRadius: [4, 4, 0, 0] },
});

export const lineSeries = (
  name: string,
  data: (number | null)[],
  colorIndex: number,
  fmt: (value: number) => string,
  extra: Record<string, unknown> = {},
) => ({
  name,
  type: "line",
  data,
  showSymbol: false,
  symbolSize: 7,
  lineStyle: { width: 2, color: SERIES[colorIndex] },
  itemStyle: { color: SERIES[colorIndex] },
  endLabel: {
    show: true,
    color: INK,
    fontSize: 11,
    formatter: (params: { seriesName: string; value: unknown }) =>
      typeof params.value === "number" ? `${params.seriesName ? `${params.seriesName} ` : ""}${fmt(params.value)}` : "",
  },
  labelLayout: { moveOverlap: "shiftY" },
  emphasis: { disabled: true },
  ...extra,
});

type Figures = "revenue" | "net_income" | "free_cash_flow" | "cash_and_equivalents" | "total_debt";
type Margins = (typeof MARGIN_KEYS)[number][0];
/** What the charts draw of a statement. A quarter that the filings skip has a label and no figure. */
export type StatementRow = Partial<Pick<QuarterlyRow, Figures | Margins>>;
type Quarter = StatementRow & Pick<QuarterlyRow, "fiscal_year" | "fiscal_quarter" | "is_derived_q4">;

/** The quarters in order, with an empty one for each that is missing between two others. */
export function withMissingQuarters(rows: readonly QuarterlyRow[]): Quarter[] {
  const place = (row: Pick<Quarter, "fiscal_year" | "fiscal_quarter">) =>
    row.fiscal_year * 4 + Number(row.fiscal_quarter.slice(1)) - 1;
  return rows.flatMap((row, index) => {
    const before = rows[index - 1];
    const missing = before ? Math.max(0, place(row) - place(before) - 1) : 0;
    const empty = Array.from({ length: missing }, (_, step): Quarter => {
      const at = place(row) - missing + step;
      const quarter = `Q${(at % 4) + 1}` as QuarterlyRow["fiscal_quarter"];
      return { fiscal_year: Math.floor(at / 4), fiscal_quarter: quarter, is_derived_q4: false };
    });
    return [...empty, row];
  });
}

/** Names the series that have no value at all, which a chart would otherwise leave out without a word. */
export function missingNote(series: readonly (readonly [string, readonly (number | null | undefined)[]])[]) {
  const names = series.filter(([, values]) => values.every((value) => value == null)).map(([name]) => name);
  return names.length > 0 && names.length < series.length ? `Not available: ${names.join(", ")}.` : undefined;
}

export const formatQuarterLabel = (row: Pick<Quarter, "fiscal_year" | "fiscal_quarter" | "is_derived_q4">) =>
  `${row.fiscal_quarter} FY${String(row.fiscal_year).slice(2)}${row.is_derived_q4 ? "*" : ""}`;

const moneyTick = (scale: DollarScale) => (value: number) =>
  `${value < 0 ? "−" : ""}$${count(Math.abs(value))}${scale.suffix}`;

const scaled = (value: number | null | undefined, divisor: number) =>
  value == null ? null : Number((value / divisor).toFixed(2));

export function buildMoneyBarOption(
  categories: string[],
  rows: readonly StatementRow[],
  scale: DollarScale,
): ChartOption {
  const fmt = (value: number) => scaledUsd(value, scale);
  return {
    textStyle: { fontFamily: FONT },
    grid: { left: 4, right: 8, top: 30, bottom: 4, containLabel: true },
    legend: legendStyle,
    tooltip: axisTooltip("shadow", fmt),
    xAxis: {
      type: "category",
      data: categories,
      ...axisCommon,
      splitLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, interval: 0, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      ...axisCommon,
      axisLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, formatter: moneyTick(scale) },
    },
    series: [
      barSeries("Revenue", rows.map((r) => scaled(r.revenue, scale.divisor)), 0),
      barSeries("Net income", rows.map((r) => scaled(r.net_income, scale.divisor)), 1),
      barSeries("Free cash flow", rows.map((r) => scaled(r.free_cash_flow, scale.divisor)), 2),
    ],
  };
}

export const MARGIN_KEYS = [
  ["gross_margin_pct", "Gross"],
  ["operating_margin_pct", "Operating"],
  ["net_margin_pct", "Net"],
  ["fcf_margin_pct", "FCF"],
] as const;

export function buildMarginOption(categories: string[], rows: readonly StatementRow[]): ChartOption {
  const newest = new Map<string, string>(MARGIN_KEYS.map(([key, label]) => [label, pct(rows.at(-1)?.[key])]));
  return {
    textStyle: { fontFamily: FONT },
    grid: { left: 4, right: 8, top: 30, bottom: 4, containLabel: true },
    // The newest value stands in the legend: beside the line ends, near margins print over each other
    // and one row, because a second would cover the plot of a narrow card
    legend: { ...legendStyle, type: "scroll", formatter: (name: string) => `${name} ${newest.get(name)}` },
    tooltip: axisTooltip("line", (value) => pct(value)),
    xAxis: {
      type: "category",
      data: categories,
      boundaryGap: false,
      ...axisCommon,
      splitLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, interval: 0, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      ...axisCommon,
      axisLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, formatter: "{value}%" },
    },
    series: MARGIN_KEYS.map(([key, label], index) =>
      lineSeries(label, rows.map((r) => r[key] ?? null), index, (value) => pct(value), { endLabel: { show: false } }),
    ),
  };
}

export function buildPairBarOption(
  categories: string[],
  first: [string, (number | null)[]],
  second: [string, (number | null)[]],
  scale: DollarScale,
): ChartOption {
  const fmt = (value: number) => scaledUsd(value, scale);
  return {
    textStyle: { fontFamily: FONT },
    grid: { left: 4, right: 8, top: 30, bottom: 4, containLabel: true },
    legend: legendStyle,
    tooltip: axisTooltip("shadow", fmt),
    xAxis: {
      type: "category",
      data: categories,
      ...axisCommon,
      splitLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, interval: 0, rotate: categories.length > 6 ? 40 : 0 },
    },
    yAxis: {
      type: "value",
      ...axisCommon,
      axisLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, formatter: moneyTick(scale) },
    },
    series: [
      barSeries(first[0], first[1].map((v) => scaled(v, scale.divisor)), 0),
      barSeries(second[0], second[1].map((v) => scaled(v, scale.divisor)), 1),
    ],
  };
}

export function buildSharesOption(categories: string[], rawShares: (number | null)[]): ChartOption {
  let peak = 0;
  for (const s of rawShares) {
    if (s != null && Number.isFinite(s)) peak = Math.max(peak, Math.abs(s));
  }
  const divisor = peak >= 1e9 ? 1e9 : peak >= 1e6 ? 1e6 : 1;
  const suffix = divisor === 1e9 ? "B" : divisor === 1e6 ? "M" : "";
  const fmtVal = (v: number) => (suffix ? `${num(v, suffix === "M" ? 1 : 2)}${suffix}` : compactShares(v));
  return {
    textStyle: { fontFamily: FONT },
    grid: { left: 4, right: 62, top: 14, bottom: 4, containLabel: true },
    tooltip: axisTooltip("line", fmtVal),
    xAxis: {
      type: "category",
      data: categories,
      boundaryGap: false,
      ...axisCommon,
      splitLine: { show: false },
    },
    yAxis: {
      type: "value",
      scale: true,
      ...axisCommon,
      axisLine: { show: false },
      axisLabel: { ...axisCommon.axisLabel, formatter: `{value}${suffix}` },
    },
    series: [
      lineSeries(
        "",
        rawShares.map((s) => (s == null ? null : Number((s / divisor).toFixed(3)))),
        0,
        fmtVal,
        { showSymbol: true },
      ),
    ],
  };
}

export type TableColumn = { label: string; term?: TermKey };

/** Collapsible data table under a chart card, matching the Stripe-clean tabular layout. */
export function DataTable({
  columns,
  rows,
  maxHeight = true,
}: {
  columns: readonly TableColumn[];
  rows: readonly (readonly string[])[];
  maxHeight?: boolean;
}) {
  return (
    <details className="mt-2.5 border-t border-hairline pt-1.5">
      <summary className="w-max cursor-pointer rounded-sm text-[12px] text-muted outline-none hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
        Data table
      </summary>
      <div className={maxHeight ? "mt-1.5 max-h-[260px] overflow-auto" : "mt-1.5 overflow-x-auto"}>
        <table className="w-full border-collapse text-[12px]">
          <thead>
            <tr>
              {columns.map((col, idx) => (
                <th
                  key={col.label}
                  scope="col"
                  className={`sticky top-0 border-b border-hairline bg-surface py-1.5 font-medium whitespace-nowrap text-muted ${
                    idx === 0 ? "pr-2 pl-0 text-left" : "px-2 text-right last:pr-0"
                  }`}
                >
                  {col.term ? <Term k={col.term}>{col.label}</Term> : col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIdx) => (
              <tr key={`${row[0]}-${rowIdx}`} className="hover:bg-hover">
                {row.map((cell, colIdx) => (
                  <td
                    key={colIdx}
                    className={`border-b border-hairline py-1.5 whitespace-nowrap tabular-nums ${
                      colIdx === 0 ? "pr-2 pl-0 text-left" : "px-2 text-right last:pr-0"
                    }`}
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export function ChartCard({
  span,
  title,
  term,
  sub,
  subTerm,
  option,
  height,
  empty,
  note,
  columns,
  rows,
  children,
}: {
  span: string;
  title: string;
  term?: TermKey;
  sub?: ReactNode;
  subTerm?: TermKey;
  option?: ChartOption;
  height?: number;
  empty?: string;
  note?: string;
  columns?: readonly TableColumn[];
  rows?: readonly (readonly string[])[];
  children?: ReactNode;
}) {
  return (
    <article className={`min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-2.5 ${span}`}>
      <header className="mb-2 flex items-baseline justify-between gap-2.5">
        <h2 className="text-[13.5px] font-semibold">
          {term ? (
            <Term k={term} side="top">
              {title}
            </Term>
          ) : (
            title
          )}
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
      {children}
      {option && height ? <Chart option={option} height={height} label={title} /> : null}
      {empty ? <p className="py-10 text-center text-[12px] text-muted">{empty}</p> : null}
      {note ? <p className="mt-1.5 text-[11.5px] text-muted">{note}</p> : null}
      {columns && rows && rows.length > 0 ? <DataTable columns={columns} rows={rows} /> : null}
    </article>
  );
}
