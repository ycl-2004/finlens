/**
 * Plain-Chinese glossary entries for the report pages, merged into `TERMS` by `./terms.ts`.
 * What a check counts follows `src/finlens/domain/verifier.py`.
 */

import type { GlossaryEntry } from "./companyTerms";

export const REPORT_TERMS = {
  card_new_report: {
    en: "New report",
    zh: "生成报告",
    what: "让 AI 根据这家公司的财报、股价和财报原文写一份研究报告。数字由程序算好交给它，它只负责写，写完再由程序逐个核对。",
    read: "要花钱：调用 DeepSeek 模型，按用量计费。点按钮之前不会产生费用。",
  },
  report_cost: {
    en: "Cost and time",
    zh: "费用和耗时",
    what: "写一份报告大概花多少钱、等多久。是最近一次基准测试 100 份报告的实测值，不是报价。",
    read: "工作日 09:00–12:00 和 14:00–18:00（北京时间）是 DeepSeek 的高峰时段，价钱是平时的两倍。回答太长或核对没通过时要重写，会贵到两三倍，也更久；比较好几家公司时更容易这样，比较三家的一份约 $0.02，高峰时段约 $0.04。第一次写某家公司，还要先下载它的财报并建索引，不花钱：一般多等半分钟左右，大银行的年报特别长，要一分多钟。",
  },
  check_verified: {
    en: "Verified",
    zh: "核对通过",
    what: "报告里的金额、百分比、倍数，都能在系统算出的数或财报原文里找到依据；引用的财报段落也都真实存在。",
    read: "只说明数字和引用没错，不说明观点一定对。「谁最高、谁领先」这类比较的话程序不核对，要自己对着数字看一眼。",
  },
  check_flagged: {
    en: "Reviewed, items to check",
    zh: "已审阅，有待核对的地方",
    what: "程序核对过，但有几处数字或引用找不到依据，重写之后仍然如此。具体是哪几处，列在报告开头。",
    read: "其余的数字都有依据。列出来的几处不一定错，但引用之前要自己查一下。",
  },
  check_skipped: {
    en: "Not checked",
    zh: "没有核对",
    what: "生成这份报告时关掉了核对，数字和引用都没有验证过。",
  },
  check_unknown: {
    en: "Unknown",
    zh: "没有核对结果",
    what: "存档里没有这份报告的核对结果。",
  },
  numeric_pass_rate: {
    en: "Figures backed",
    zh: "数字通过率",
    what: "报告里的数字，有百分之几找得到依据。",
    calc: "核对通过的数字条数 ÷（列进数字清单的条数 + 正文里找不到依据的数字 + 完全没有数据的公司）。",
  },
  citation_pass_rate: {
    en: "Citations backed",
    zh: "引用通过率",
    what: "报告引用的财报段落，有百分之几真的是系统检索出来的原文，而不是模型编的编号。",
    calc: "存在的引用条数 ÷（引用总条数 + 正文里编造的引用编号）。",
  },
  revision_count: {
    en: "Rewrites",
    zh: "重写次数",
    what: "核对没通过、把问题退回给模型重写的次数，最多 2 次。",
    read: "0 表示第一稿就通过。重写过不代表报告更差，但会多花一点钱。",
  },
  report_dates: {
    en: "Data used",
    zh: "用到的数据截止日",
    what: "这份报告写的时候，手上最新的年报、季报和股价分别到哪一天。",
    read: "报告不会自动更新。公司出了新年报，这里会提示，要不要重新生成由你决定。",
  },
  findings: {
    en: "To check",
    zh: "待核对",
    what: "程序没找到依据的数字和引用，原文是英文。",
    read: "常见的不是错误：换了一种说法、多做了一步换算，或者四舍五入得太粗，程序都认不出来。",
    parts: ["finding_figures", "finding_text", "finding_citations"],
  },
  finding_figures: {
    en: "Figure list",
    zh: "数字清单",
    what: "模型列出的数字，和系统算出的数对不上，或者那家公司根本没有数据。",
  },
  finding_text: {
    en: "Report text",
    zh: "正文",
    what: "正文里写了、但在系统算出的数和财报原文里都找不到的数字。",
  },
  finding_citations: {
    en: "Citations",
    zh: "引用",
    what: "引用了没有检索到的段落编号，或者整份报告没有列出引用。",
  },
  report_sources: {
    en: "Sources",
    zh: "引用来源",
    what: "写报告时交给模型的财报原文段落。正文里的编号点一下，就会翻到对应的那段。",
    read: "段落取自公司交给 SEC 的 10-K（年报）、10-Q（季报）和 8-K（重大事项）。表格在这里会被压成一行文字。程序只核对这一段真实存在，不核对它是不是支持报告里的那句话。",
  },
  report_figures: {
    en: "Figures",
    zh: "数字清单",
    what: "模型说它在报告里用到的数字，每条都写明对应系统算出的哪个数。",
    read: "「In the report」是模型写的，「Computed」是系统算的。两边可以差一点点：0.5% 以内，百分比在 0.05 个百分点以内，算一致。",
  },
  figure_note: {
    en: "Writer's note",
    zh: "模型写的说明",
    what: "模型自己写的一句话，说这个数讲的是什么。",
    read: "程序不核对这一句，只核对左边两列的数。它和「Computed」对不上时，以「Computed」为准。",
  },
  report_steps: {
    en: "Steps",
    zh: "生成步骤",
    what: "这份报告是怎么一步步写出来的：先定计划，同时去取财务、财报原文和股价数据，然后写稿、核对。",
  },
  step_planner: { en: "Plan", zh: "定计划", what: "模型读你的问题，决定要回答哪几点、去财报里搜什么。" },
  step_fundamentals: {
    en: "Financials",
    zh: "财务数据",
    what: "从 SEC 取财报数字，算出各种比率和现金流折现估值。不用模型。",
  },
  step_filing_rag: {
    en: "Filing excerpts",
    zh: "财报原文",
    what: "在财报原文里搜出和问题最相关的段落。第一次遇到这家公司时要先下载并建索引，需要半分钟到两分钟。不用模型。",
  },
  step_quant_risk: {
    en: "Prices and risk",
    zh: "股价和风险",
    what: "取过去一年的股价，算出波动、回撤等风险指标。不用模型。",
  },
  step_synthesizer: { en: "Write", zh: "写稿", what: "模型根据算好的数字和找到的段落写报告。最花时间，也最花钱。" },
  step_verifier: {
    en: "Check",
    zh: "核对",
    what: "程序逐个核对数字和引用，不用模型。没通过就退回重写，最多两次。",
  },
  regenerate: {
    en: "Regenerate",
    zh: "重新生成",
    what: "用同样的问题和最新的数据再写一份，替换现在这份。要再花一次钱。",
    read: "新的一份没通过核对，或者数据比现在的旧，就不会替换，现在这份会保留。",
  },
} as const satisfies Record<string, GlossaryEntry>;
