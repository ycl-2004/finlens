import { useMemo } from "react";

import { dollarScale, figure, num, pct } from "../../format";
import {
  type AnnualRow,
  buildMarginOption,
  buildMoneyBarOption,
  buildPairBarOption,
  buildSharesOption,
  ChartCard,
  formatQuarterLabel,
  MARGIN_KEYS,
  type QuarterlyRow,
  type TableColumn,
} from "./chartOptions";

type Props = {
  annual: readonly AnnualRow[];
  quarterly: readonly QuarterlyRow[];
};

const MONEY_COLS: readonly TableColumn[] = [
  { label: "Period" },
  { label: "Period end", term: "fiscal_year" },
  { label: "Revenue", term: "revenue" },
  { label: "Net income", term: "net_income" },
  { label: "Free cash flow", term: "free_cash_flow" },
];

const MARGIN_COLS: readonly TableColumn[] = [
  { label: "Period" },
  { label: "Gross margin", term: "gross_margin" },
  { label: "Operating margin", term: "operating_margin" },
  { label: "Net margin", term: "net_margin" },
  { label: "FCF margin", term: "fcf_margin" },
];

function moneyRows(cats: string[], rows: readonly (AnnualRow | QuarterlyRow)[]): string[][] {
  return rows.map((r, i) => [
    cats[i] ?? "",
    r.period_end,
    figure(r.revenue, "USD"),
    figure(r.net_income, "USD"),
    figure(r.free_cash_flow, "USD"),
  ]);
}

function marginRows(cats: string[], rows: readonly (AnnualRow | QuarterlyRow)[]): string[][] {
  return rows.map((r, i) => [cats[i] ?? "", ...MARGIN_KEYS.map(([key]) => pct(r[key]))]);
}

/** The seven SEC statement charts: 5Y & 8Q money, 5Y & 8Q margins, cash/debt, OCF/capex, and diluted shares. */
export function StatementCharts({ annual, quarterly }: Props) {
  const fyLabels = useMemo(() => annual.map((r) => `FY${r.fiscal_year}`), [annual]);
  const qLabels = useMemo(() => quarterly.map(formatQuarterLabel), [quarterly]);

  const fyScale = useMemo(
    () => dollarScale(annual.flatMap((r) => [r.revenue, r.net_income, r.free_cash_flow])),
    [annual],
  );
  const qScale = useMemo(
    () => dollarScale(quarterly.flatMap((r) => [r.revenue, r.net_income, r.free_cash_flow])),
    [quarterly],
  );
  const cashDebtScale = useMemo(
    () => dollarScale(quarterly.flatMap((r) => [r.cash_and_equivalents, r.total_debt])),
    [quarterly],
  );
  const ocfCapexScale = useMemo(
    () => dollarScale(annual.flatMap((r) => [r.operating_cash_flow, r.capex])),
    [annual],
  );

  const fyMoneyOpt = useMemo(
    () => (annual.length ? buildMoneyBarOption(fyLabels, annual, fyScale) : undefined),
    [annual, fyLabels, fyScale],
  );
  const qMoneyOpt = useMemo(
    () => (quarterly.length ? buildMoneyBarOption(qLabels, quarterly, qScale) : undefined),
    [quarterly, qLabels, qScale],
  );
  const fyMarginOpt = useMemo(
    () => (annual.length ? buildMarginOption(fyLabels, annual) : undefined),
    [annual, fyLabels],
  );
  const qMarginOpt = useMemo(
    () => (quarterly.length ? buildMarginOption(qLabels, quarterly) : undefined),
    [quarterly, qLabels],
  );
  const cashDebtOpt = useMemo(() => {
    if (!quarterly.length) return undefined;
    const cash = quarterly.map((r) => r.cash_and_equivalents ?? null);
    const debt = quarterly.map((r) => r.total_debt ?? null);
    if (cash.every((v) => v == null) && debt.every((v) => v == null)) return undefined;
    return buildPairBarOption(qLabels, ["Cash and equivalents", cash], ["Total debt", debt], cashDebtScale);
  }, [quarterly, qLabels, cashDebtScale]);

  const ocfCapexOpt = useMemo(() => {
    if (!annual.length) return undefined;
    const ocf = annual.map((r) => r.operating_cash_flow ?? null);
    const capex = annual.map((r) => r.capex ?? null);
    if (ocf.every((v) => v == null) && capex.every((v) => v == null)) return undefined;
    return buildPairBarOption(fyLabels, ["Operating cash flow", ocf], ["Capital expenditure", capex], ocfCapexScale);
  }, [annual, fyLabels, ocfCapexScale]);

  const sharesOpt = useMemo(() => {
    const values = annual.map((r) => r.diluted_shares ?? null);
    if (!values.some((v) => v != null)) return undefined;
    return buildSharesOption(fyLabels, values);
  }, [annual, fyLabels]);

  const splitAdjustedYears = annual
    .filter((r) => (r.source_tags?.diluted_shares ?? "").includes("split_adj:"))
    .map((r) => `FY${r.fiscal_year}`);
  const hasDerivedQ4 = quarterly.some((r) => r.is_derived_q4);

  return (
    <>
      <ChartCard
        span="lg:col-span-6"
        title="Revenue, net income and free cash flow"
        term="card_money"
        sub={`fiscal years, ${fyScale.label}`}
        subTerm="fiscal_year"
        option={fyMoneyOpt}
        height={230}
        empty={!fyMoneyOpt ? "No annual SEC statements available." : undefined}
        columns={MONEY_COLS}
        rows={moneyRows(fyLabels, annual)}
      />
      <ChartCard
        span="lg:col-span-6"
        title="Last eight quarters"
        term="card_quarters"
        sub={`single quarters, ${qScale.label}`}
        subTerm="single_quarter"
        option={qMoneyOpt}
        height={230}
        empty={!qMoneyOpt ? "No quarterly SEC statements available." : undefined}
        note={hasDerivedQ4 ? "* Fourth quarter derived as the fiscal year minus the first three quarters." : undefined}
        columns={MONEY_COLS}
        rows={moneyRows(qLabels, quarterly)}
      />
      <ChartCard
        span="lg:col-span-6"
        title="Margins by fiscal year"
        term="card_margins"
        option={fyMarginOpt}
        height={220}
        empty={!fyMarginOpt ? "No annual margin history available." : undefined}
        columns={MARGIN_COLS}
        rows={marginRows(fyLabels, annual)}
      />
      <ChartCard
        span="lg:col-span-6"
        title="Margins, last eight quarters"
        term="card_margins"
        option={qMarginOpt}
        height={220}
        empty={!qMarginOpt ? "No quarterly margin history available." : undefined}
        columns={MARGIN_COLS}
        rows={marginRows(qLabels, quarterly)}
      />
      <ChartCard
        span="lg:col-span-4"
        title="Cash and total debt"
        term="card_cash_debt"
        sub={`quarter end, ${cashDebtScale.label}`}
        subTerm="quarter_end"
        option={cashDebtOpt}
        height={210}
        empty={!cashDebtOpt ? "Cash and debt history unavailable." : undefined}
        columns={[
          { label: "Quarter" },
          { label: "Cash and equivalents", term: "cash" },
          { label: "Total debt", term: "total_debt" },
        ]}
        rows={quarterly.map((r, i) => [qLabels[i] ?? "", figure(r.cash_and_equivalents, "USD"), figure(r.total_debt, "USD")])}
      />
      <ChartCard
        span="lg:col-span-4"
        title="Operating cash flow and capex"
        term="card_ocf_capex"
        sub={`fiscal years, ${ocfCapexScale.label}`}
        subTerm="fiscal_year"
        option={ocfCapexOpt}
        height={210}
        empty={!ocfCapexOpt ? "Cash flow history unavailable." : undefined}
        columns={[
          { label: "Fiscal year", term: "fiscal_year" },
          { label: "Operating cash flow", term: "operating_cash_flow" },
          { label: "Capital expenditure", term: "capex" },
        ]}
        rows={annual.map((r, i) => [fyLabels[i] ?? "", figure(r.operating_cash_flow, "USD"), figure(r.capex, "USD")])}
      />
      <ChartCard
        span="lg:col-span-4"
        title="Diluted shares"
        term="diluted_shares"
        sub="fiscal years"
        subTerm="fiscal_year"
        option={sharesOpt}
        height={210}
        empty={!sharesOpt ? "Diluted share history unavailable." : undefined}
        note={
          splitAdjustedYears.length
            ? `Split-adjusted to latest share basis: ${splitAdjustedYears.join(", ")}.`
            : undefined
        }
        columns={[
          { label: "Fiscal year", term: "fiscal_year" },
          { label: "Diluted shares", term: "diluted_shares" },
          { label: "Diluted EPS" },
        ]}
        rows={annual.map((r, i) => [fyLabels[i] ?? "", num(r.diluted_shares, 0), figure(r.eps_diluted, "USD")])}
      />
    </>
  );
}
