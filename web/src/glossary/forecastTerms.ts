/**
 * Plain-Chinese glossary entries for the Forecasts tab, merged into `TERMS` by `./terms.ts`.
 * Every `calc` follows `src/finlens/domain/valuation.py`.
 */

import type { components } from "../api/schema";
import type { GlossaryEntry } from "./companyTerms";

export const FORECAST_TERMS = {
  card_reverse_dcf: {
    en: "Reverse DCF",
    zh: "反向现金流折现",
    what: "平常的估值是先猜增长率，再算一股值多少。这里反过来：拿现在的股价倒推，公司的现金流每年要增长多少，才配得上这个价。",
    read: "拿倒推出来的增长率，和公司过去的增长、你自己的判断比。觉得公司做不到，股价就偏贵；觉得能轻松超过，股价就偏便宜。",
    calc: "固定 Base 这一列的折现率、永续增长率和预测年数，求出让每股估值正好等于股价的年增长率，只在 −50% 到 100% 之间找。",
  },
  revenue_cagr: {
    en: "Past revenue growth",
    zh: "过去的营收复合增速",
    what: "过去几年营收平均每年增长多少，把中间的起伏抹平了算。",
    read: "这是营收的增速，不是现金流的，只用来对照股价隐含的增长现不现实。公司越大，越难一直保持过去的速度。",
    calc: "（最近一年营收 ÷ 最早一年营收）开年数次方 − 1。",
  },
  card_scenarios: {
    en: "Scenarios",
    zh: "三种情景",
    what: "同一家公司、同样的起点，换三套假设各算一遍，看估值落在多宽的范围里。",
    read: "重点看范围，不是看哪一个数准。范围很宽，说明估值主要由假设决定。数字都可以改，改完自动重算。三列各算各的：改 Base 不会带动 Bear 和 Bull。改过的格子显示成蓝色。",
    parts: ["case_bear", "case_base", "case_bull"],
  },
  case_bear: {
    en: "Bear",
    zh: "悲观",
    what: "增长更慢、风险更高。默认比 Base 少 3 个百分点增长、多 1 个百分点折现率。",
  },
  case_base: {
    en: "Base",
    zh: "基准",
    what: "系统按公司历史数据给的起点，不是预测。增长率最高只给到 18%，所以高增长公司的估值常常低于股价。",
  },
  case_bull: {
    en: "Bull",
    zh: "乐观",
    what: "增长更快、风险更低。默认比 Base 多 3 个百分点增长、少 1 个百分点折现率。",
  },
  fcf_growth_rate: {
    en: "FCF growth, a year",
    zh: "自由现金流年增长率",
    what: "预测期里，公司每年能自由支配的现金比上一年多多少。每年用同一个数。",
    read: "这是最影响结果的假设之一。很少有公司能连续多年保持 20% 以上。",
    calc: "默认值 = 过去几年营收复合增速的一半，限制在 4%–18%；算不出历史增速时用 10%。",
  },
  wacc: {
    en: "WACC",
    zh: "折现率",
    what: "把将来的钱换算成今天的钱时，每年打的折扣，也就是投资人要求的年回报。明年的 110 块按 10% 折现，等于今天的 100 块。",
    read: "风险越高的公司，折现率越高，算出来的估值越低。差 1 个百分点，估值就会差很多。",
    calc: "默认值 = 10 年期美国国债收益率 + 调整后 Beta × 5%，限制在 7%–14.5%；缺 Beta 时按 1.1 算。调整后 Beta = 2/3 × 原始 Beta + 1/3。严格说这是股权成本，不是把债务成本也加权进去的 WACC。",
  },
  terminal_growth_rate: {
    en: "Terminal growth",
    zh: "永续增长率",
    what: "预测期结束以后，假设公司的现金流永远按这个速度增长。",
    read: "不应该高过整个经济的长期增速，一般取 2%–3%。它必须小于折现率，否则算出来是无穷大。",
    calc: "默认 2.5%。",
  },
  projection_years: {
    en: "Years projected",
    zh: "预测年数",
    what: "逐年预测现金流的年数。这几年用上面的增长率，之后用永续增长率。",
    read: "年数越多，增长率的影响越大。可以填 3 到 10。",
  },
  value_per_share: {
    en: "Value per share",
    zh: "每股估值",
    what: "按这一列的假设，一股今天值多少钱。",
    read: "假设变一点，它就变很多，所以只能当参照，不是目标价。",
    calc: "（企业价值 + 现金 − 总债务）÷ 股数。结果为负时按 0 算。",
  },
  value_vs_price: {
    en: "Value vs price",
    zh: "估值相对股价",
    what: "每股估值比现在的股价高或低多少。",
    read: "负数表示：按这套假设，股价比算出来的价值贵。也可能是假设太保守，先看上面的反向现金流折现。",
    calc: "（每股估值 − 股价）÷ 股价。",
  },
  dcf_enterprise_value: {
    en: "Enterprise value",
    zh: "企业价值",
    what: "整门生意今天值多少，还没加上公司手里的现金，也没扣掉欠的债。",
    calc: "预测期内每年现金流的现值之和 + 预测期之后的现值。",
  },
  pv_terminal_value: {
    en: "of which after the last year",
    zh: "其中预测期之后的部分",
    what: "企业价值里，来自预测期结束以后的那一部分。",
    read: "它往往占一大半。占得越多，估值就越依赖对很远将来的假设。",
    calc: "最后一年现金流 ×（1 + 永续增长率）÷（折现率 − 永续增长率），再折现到今天。",
  },
  card_sensitivity: {
    en: "Sensitivity of the Base case",
    zh: "基准情景的敏感度",
    what: "只动折现率和永续增长率，每股估值会变成多少。行是折现率，列是永续增长率，正中间就是 Base 那一列的结果。",
    read: "相邻两格差得越多，说明估值越不牢靠。带底色的格子表示不低于现在的股价。",
    calc: "折现率上下各 0.5 和 1 个百分点，永续增长率上下各 0.25 和 0.5 个百分点。算不出来的格子显示 —。",
  },
  card_starting_figures: {
    en: "Starting figures",
    zh: "起点数据",
    what: "三种情景共用的公司数据，来自 SEC 财报和 Yahoo 报价，不能在这里改。每个数后面的小字是它的日期或期间：现金和债务是上一财年末的，股价是现在的。",
  },
  base_fcf: {
    en: "Free cash flow",
    zh: "起点自由现金流",
    what: "公司最近一年实际剩下、可以自由支配的现金，预测从它开始往后推。",
    read: "如果这一年有一次性的大额投入或收入，起点就会偏低或偏高，后面每一年都跟着偏。",
    calc: "最近四个季度的经营现金流 − 资本开支。凑不齐四个季度时用上一财年。",
  },
  live_shares: {
    en: "Shares",
    zh: "股数",
    what: "公司现在的总股数，用来把公司的价值分到每一股。",
    calc: "取自 Yahoo Finance 的全部股份类别合计股数；没有时用市值 ÷ 股价，再没有时用最新年报的稀释股数。",
  },
} as const satisfies Record<string, GlossaryEntry>;

type Skip = NonNullable<components["schemas"]["ForecastSeed"]["skip"]>;

/** Why a company has no DCF, from the code the API gives. */
export const SKIP_TEXT: Record<Skip, string> = {
  financial_sector:
    "Yahoo 把这家公司归在金融行业（银行、保险，也包括 Visa、Mastercard 这类支付公司），系统对整个金融行业都不做现金流折现。可以看 Overview 里的 P/E、P/B 和 ROE。",
  missing_debt_or_cash: "最新年报里缺总债务或现金。当成 0 来算，每股估值就是错的，所以不算。",
  ttm_fcf_not_positive:
    "最近四个季度的自由现金流不是正数。模型是从现在的现金流往后推的，起点不是正数，就推不出有意义的估值。",
  no_fcf_or_shares: "缺自由现金流或股数，或者上一财年的自由现金流不是正数。",
  no_quote: "暂时拿不到 Yahoo 的报价。它限流后要等 60 秒，之后点右上角的 Refresh data 再试。",
  no_annual_statement: "SEC 没有这家公司可用的年报数据。",
};
