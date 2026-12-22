/**
 * What each term on a page means, in plain Chinese, for a reader who is new to finance.
 * Labels stay in English; these notes appear beside a label on hover or keyboard focus.
 * `calc` says how the API computes the figure and must follow the formula in `src/finlens/domain`.
 */

import type { components } from "../api/schema";
import { COMPANY_TERMS, type GlossaryEntry } from "./companyTerms";
import { FORECAST_TERMS } from "./forecastTerms";
import { LEDGER_TERMS } from "./ledgerTerms";
import { REPORT_TERMS } from "./reportTerms";

export type Entry = GlossaryEntry;

const CORE_TERMS = {
  ticker: {
    en: "Ticker",
    zh: "股票代码",
    what: "交易所里代表一只股票的字母缩写，比如 NVDA 是英伟达。一家公司发行了几类股票时会有几个代码，这里一家公司只占一行。",
  },
  sector: {
    en: "Sector",
    zh: "行业大类",
    what: "Nasdaq 给公司划的行业大类。Unclassified 表示它没有给出分类。",
  },
  coverage: {
    en: "Coverage",
    zh: "数据覆盖度",
    what: "这家公司的财务数据，系统里有多完整。右边各列能不能算出来，取决于它。",
    parts: ["coverage_full", "coverage_partial", "coverage_stale", "coverage_none"],
  },
  coverage_full: {
    en: "Full",
    zh: "完整",
    what: "核心科目齐全，有至少 3 年年报，也能算出近十二个月的数。",
  },
  coverage_partial: {
    en: "Partial",
    zh: "部分",
    what: "能用，但缺一部分：少了某些科目、年报不足 3 年，或者凑不齐最近四个季度。",
  },
  coverage_stale: {
    en: "Stale",
    zh: "过期",
    what: "最新一份年报已经超过 18 个月，财务指标不再计算，只留市值。",
  },
  coverage_none: {
    en: "None",
    zh: "没有",
    what: "没有可用的年报数据：SEC 没有它的结构化财务数据，或者它按外国公司的格式（20-F、40-F）或国际会计准则申报。只留市值。",
  },
  market_cap_usd: {
    en: "Market cap",
    zh: "市值",
    what: "按现在的股价把整家公司的股票全买下来要花的钱，等于股价 × 总股数。",
    read: "用来看公司有多大。B 是十亿美元，T 是万亿美元。",
    calc: "取自行情数据：筛选器用 Nasdaq 的，公司页用 Yahoo Finance 的；Yahoo 没给时用股价 × 稀释股数。",
  },
  ttm_pe_ratio: {
    en: "P/E (TTM)",
    zh: "市盈率",
    what: "市值 ÷ 近十二个月净利润。可以理解成：公司每赚 1 块钱，市场愿意付多少块；或者按现在的利润，多少年能赚回买下它的钱。",
    read: "越高说明市场预期它增长越快，也可能只是贵。没有绝对标准，要和同行、和它自己的过去比。亏损的公司没有 P/E。",
    calc: "市值 ÷ 最近 4 个季度净利润之和。净利润不是正数时不算。",
  },
  ttm_revenue_usd: {
    en: "Revenue (TTM)",
    zh: "近十二个月营收",
    what: "公司最近四个季度卖产品和服务收到的钱，还没扣任何成本。",
    read: "看生意的体量。TTM（Trailing Twelve Months）是最近 12 个月，比「上一财年」的数更新。",
    calc: "最近 4 个季度的营收相加，数据来自公司交给 SEC 的财报。",
  },
  revenue_yoy_pct: {
    en: "Revenue growth (FY)",
    zh: "营收同比增长",
    what: "最近一个财年的营收，比前一个财年多了百分之几。",
    read: "正数是增长，负数是下滑。增长快的公司，估值倍数通常也高。",
    calc: "（本财年营收 − 上财年营收）÷ 上财年营收。",
  },
  gross_margin_pct: {
    en: "Gross margin (FY)",
    zh: "毛利率",
    what: "每卖 100 块，只扣掉生产成本后还剩多少。",
    read: "越高说明产品越能卖出价钱。不同行业差别很大，同行之间比才有意义。",
    calc: "上一财年毛利润 ÷ 营收。营收不是正数时不算。",
  },
  net_margin_pct: {
    en: "Net margin (FY)",
    zh: "净利率",
    what: "每卖 100 块，扣掉所有成本、利息和税之后，最后归股东的有多少。",
    read: "越高越赚钱，负数表示亏损。",
    calc: "上一财年净利润 ÷ 营收。营收不是正数时不算。",
  },
  roe_pct: {
    en: "ROE (FY)",
    zh: "净资产收益率",
    what: "股东放在公司里的每 100 块钱，一年赚回多少。",
    read: "越高说明用股东的钱越有效率。但借债多、回购多也会把它推高，要和债务指标一起看。",
    calc: "上一财年净利润 ÷ 年初和年末股东权益的平均值；年初没有数或不是正数时，只用年末的。年末股东权益不是正数时不算。",
  },
  debt_to_equity: {
    en: "Debt/equity (FY)",
    zh: "债务权益比",
    what: "公司借的钱是股东的钱的多少倍。",
    read: "0.5 表示股东每出 1 块，公司另借了 0.5 块。越高杠杆越大，生意变差或利率上升时越吃力。",
    calc: "上一财年末的总债务 ÷ 股东权益。股东权益不是正数时不算。",
  },
} as const satisfies Record<string, Entry>;

export const TERMS = {
  ...COMPANY_TERMS,
  ...FORECAST_TERMS,
  ...LEDGER_TERMS,
  ...REPORT_TERMS,
  ...CORE_TERMS,
} as const satisfies Record<string, Entry>;

export type TermKey = keyof typeof TERMS;

/** Metrics that share one entry, or whose name carries a number of years or a pair of companies. */
const METRIC_TERMS: readonly (readonly [RegExp, TermKey])[] = [
  [/^revenue_\d+y_cagr_pct$/, "revenue_cagr"],
  [/^peer_spread_/, "peer_spread"],
  [/^dcf_growth_assumption_pct$/, "fcf_growth_rate"],
  [/^dcf_wacc_pct$/, "wacc"],
  [/^dcf_enterprise_value_usd$/, "dcf_enterprise_value"],
];

/** The entry that explains a metric of the ledger ("ttm_pe_ratio"), if there is one. */
export const termOfMetric = (name: string): TermKey | undefined =>
  name in TERMS ? (name as TermKey) : METRIC_TERMS.find(([pattern]) => pattern.test(name))?.[1];

/** The entry a `parts` list names. */
export const entryOf = (key: string): Entry | undefined => (TERMS as Record<string, Entry>)[key];

const FIELDS: Record<string, string> = {
  revenue: "营收",
  operating_income: "营业利润",
  net_income: "净利润",
  operating_cash_flow: "经营现金流",
  capex: "资本开支",
  shareholders_equity: "股东权益",
  cash_and_equivalents: "现金",
  total_debt: "总债务",
};

const REASONS: Record<string, string> = {
  no_ttm: "凑不齐最近四个季度的数",
  under_3_years: "年报不足 3 年",
  latest_10k_older_than_18m: "最新一份年报已超过 18 个月",
  no_companyfacts: "SEC 没有它的结构化财务数据",
  no_us_gaap_facts: "没有按美国会计准则（US GAAP）报的数据",
  us_gaap_20f_40f: "按外国公司的格式（20-F、40-F）申报",
  us_gaap_no_10k_annual: "没有找到 10-K 年报",
  unreadable_facts: "SEC 数据里有无法解析的数字",
  ifrs_only: "按国际会计准则（IFRS）申报",
};

/** Why a company's coverage is short of full, from the code the API gives. An unknown code is shown as it is. */
export function reasonText(code: string): string {
  const field = code.startsWith("missing:") ? code.slice("missing:".length) : null;
  return field === null ? (REASONS[code] ?? code) : `年报里缺${FIELDS[field] ?? field}`;
}

type AnnualRow = components["schemas"]["AnnualPoint"];
type QuarterlyRow = components["schemas"]["QuarterlyPoint"];
type MetricValue = components["schemas"]["MetricValue"];

/** Display label for a metric's period (SPOT shows its as-of date). */
export const metricPeriodLabel = (mv: MetricValue) =>
  mv.period === "SPOT" ? mv.provenance.as_of_date : mv.period.replace(/_/g, " ");

/** Plain-Chinese explanation of the period a metric covers, shown under `calc` in tooltips. */
export function periodNote(
  period: string,
  annual: readonly AnnualRow[] = [],
  quarterly: readonly QuarterlyRow[] = [],
): string {
  const fyEnd = Object.fromEntries(annual.map((r) => [String(r.fiscal_year), r.period_end]));
  const qEnd = Object.fromEntries(quarterly.map((r) => [`${r.fiscal_year}${r.fiscal_quarter}`, r.period_end]));

  const ttmMatch = /^TTM_FY(\d{4})(Q\d)$/.exec(period);
  if (ttmMatch) {
    const [, yr, q] = ttmMatch;
    const end = qEnd[`${yr}${q}`];
    return `最近四个季度，截至 ${yr} 财年 ${q}${end ? `（${end}）` : ""}。`;
  }
  if (period === "TTM") return "最近四个季度（Trailing Twelve Months）。";
  const fyMatch = /^FY(\d{4})$/.exec(period);
  if (fyMatch && fyMatch[1]) {
    const end = fyEnd[fyMatch[1]];
    return `${fyMatch[1]} 财年${end ? `，截至 ${end}` : ""}。财年是公司自己的会计年度，不一定和日历年一致。`;
  }
  if (period === "SPOT") return "最近一个交易日。";
  if (period === "1D") return "一天之内的涨跌，按历史交易日收益率分布估计。";
  const daysMatch = /^(\d+)D$/.exec(period);
  if (daysMatch) return `过去 ${daysMatch[1]} 个交易日${Number(daysMatch[1]) >= 245 && Number(daysMatch[1]) <= 255 ? "，约一年" : ""}。`;
  const dcfMatch = /^DCF_(\d+)Y$/.exec(period);
  if (dcfMatch) return `预测期为 ${dcfMatch[1]} 年的现金流折现模型。`;
  return "";
}
