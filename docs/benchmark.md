# Benchmark

[← README](../README.md)

The verified workflow matched **213 of 213 requested values (100%)**. Of 100 reports, 82 passed on the first attempt, 17 passed after revisions and 1 still had a finding after two revisions. The score covers requested numbers. Verification also checks the other figures and citations in each report.

On 2026-12-22, `deepseek-flash` answered 100 questions in each of three modes using the same snapshot of that day, taken from SEC, `yfinance` and FRED. It covers 15 S&P 500 companies (`NVDA`, `AMD`, `AAPL`, `MSFT`, `GOOGL`, `META`, `AMZN`, `AVGO`, `COST`, `WMT`, `LLY`, `JNJ`, `V`, `MA`, `CRM`). Retrieval runs in memory: the same vector search and rank fusion as with the database, with BM25 in place of PostgreSQL's `ts_rank_cd`. Peer comparisons require visible answers attributed to the correct tickers.

| Mode | Numerical accuracy | Numeric hallucination | Citation ID validity | Filing keyword recall | Run success | P95 latency | Verifier repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` with retrieval only | **8.45%** | 11.23% | 100.00% | 62.22% | 100.00% | 6,018 ms | 0 |
| `tools_parallel` with XBRL and risk tools | **100.00%** | 0.10% | 100.00% | 84.44% | 100.00% | 49,746 ms | 0 |
| `full_verified` with verification and revisions | **100.00%** | 0.00% | 100.00% | 93.33% | 100.00% | 64,170 ms | **17** (99 verified, 1 flagged) |

- **By category.** The verified workflow matched 85/85 fundamentals and TTM targets, 50/50 risk targets and 78/78 peer targets. The remaining 15 questions measure filing keyword recall. [Results for every mode](../evals/results/latest_ablation.md#accuracy-breakdown-by-question-category) include the category breakdown.
- **Report review.** The one flagged report states no wrong figure. Q053 says that `GOOGL` had “a negative annualized return of 8.66%, a maximum drawdown of 34.65%”, and the verifier of that run read the first figure as a drawdown. Two more drafts were misread in part: in the comparisons Q075 and Q076, “V outpaced MA, delivering a 22.88% annualized return” and “a 15.16 pp lead over JNJ, 44.70% FY2025 revenue growth” were read for the company named last. The verifier now reads all three; replayed on the 121 recorded drafts, it flags no report. It sent back 22 drafts of 18 reports, 21 for prose figures and 2 for structured claims (one for both). Among them were real errors: a market cap of `AAPL` ten times too small, a VaR given to `AMD` that belongs to `NVDA`, an FCF margin of `MA` that was wrong by 8 points, a price “61.62% above” a DCF value when the value is 61.62% below the price, and slips in the last digits. The others are the report's own figures (thresholds such as “above 59%”, “roughly 1.8x the pace”, “a $2.07 loss per $100”), five omitted minus signs of loss metrics in one report, and amounts from filing tables that print them without `%` or `$`. All 20 peer comparisons passed.
- **Interpretation.** Verification matches figures and citations, not the reasoning built on them: a report that calls the lower of two correct ratios the stronger one passes. The reports of this run were not read for such errors.
- **Citation ID validity** counts structured citations. All 682 structured IDs in the verified workflow matched retrieved excerpts, and no final report carried an inline citation outside its retrieval results. In `tools_parallel`, all 687 matched.
- **Filing keyword recall** counts how many of each filing question's three theme keywords the report mentions. It shows whether a report covers the themes of the filing, not how well retrieval works: the benchmark retrieves from a frozen sample of 30 chunks per company, and four of those picked at random already carry 47% of the keywords. All three modes see whole retrieved chunks.
- **Adversarial verifier suite**: the verifier catches 40 of 40 injected errors with no LLM calls, in under 0.1 ms per case: 10 numeric drifts of 1% to 15%, 8 unit or scale errors, 6 sign flips, 8 figures that appear only in prose, 6 fabricated citations, and 2 empty-claim evasions. It runs offline from `src/finlens/evals/adversarial_verifier.py`.
- **Scope**: the 85 numeric questions ask for 213 values: annual revenue, net income, margins, free cash flow, ROE and debt-to-equity; revenue growth year over year and quarter over quarter; TTM revenue and gross margin; P/E, P/S and P/FCF; volatility, beta, VaR, drawdown, annualized return and the Sharpe ratio. No question asks for a DCF value, an EV multiple or the Sortino ratio. Accuracy is scored on the values FinLens can compute from the frozen data: one question also asks for the annual gross margin of `V` and `MA`, which file no cost of revenue, and those two values are not among the 213.
- **Numeric hallucination** is the share of a report's distinct structured numeric claims that neither source of evidence stands behind: the claim does not equal the computed figure it names, and the retrieved filing text does not print the figures it states. All three modes get the same audit after the run:

  | Mode | Claims | Equal the computed figure | Printed in the retrieved filings | Contradict the computed figure | In neither source |
  | :--- | :---: | :---: | :---: | :---: | :---: |
  | `baseline` | 374 | 16 | 316 | 17 | 25 |
  | `tools_parallel` | 3,980 | 3,975 | 1 | 4 | 0 |
  | `full_verified` | 4,033 | 4,033 | 0 | 0 | 0 |

  The four contradictions of `tools_parallel` are three loss metrics of `MA` without their minus sign and an R&D share of `JNJ` given as a ratio instead of a percentage. No verifier runs in that mode.

  A structured claim that copies a dollar figure from the computed figures and labels it millions or billions is given the right unit before any check, in both graph modes. The filing check only establishes that the amount appears in the retrieved text. Verifying the metric and period requires additional evidence.
- **Source check**: expected answers are computed from the same snapshot the system reads, so accuracy says nothing about the snapshot itself. `finlens check-sources` compares it with the 10-K and 10-Q pages, where it finds lines by their printed label instead of their XBRL tag, and with Nasdaq's closing prices and the Treasury's 10-year yield. On 2026-12-22, 916 of 920 statement figures, 3,999 of 4,000 closing prices and the yield agreed ([`evals/results/source_check.md`](../evals/results/source_check.md)). What differs:
  - Total debt of `GOOGL` and `AMZN` in two years each: the balance sheet folds the part due within a year into accrued liabilities, and the snapshot includes it.
  - One `SPY` close, by 0.2%. Nasdaq's figure is the odd one: the fund's own net asset value that day was $708.53, against $708.72 in the snapshot and $710.14 at Nasdaq.
  - The share count behind Yahoo's market cap: `LLY` is 50 million shares (5%) below the count on its 10-Q cover, probably the shares in its employee benefit trust, and `V` is 4% above the plain sum of its share classes, which convert at different rates.
  - Not covered: the filing excerpts, and the dividend adjustment of prices other than `SPY`. The four dividends implied by the `SPY` prices add up to the $7.58 per unit in its annual report.
- **Run success** means a report was produced and no data tool failed.
- **Time and cost.** At concurrency 8, all 300 runs took 14 minutes 14 seconds. The project estimates $2.45 in model usage ($0.12, $1.16 and $1.16 respectively) from token counts and its configured pricing table. The run fell in DeepSeek's peak hours, when prices double; the same tokens cost $1.22 off-peak.
- Full report, including every failed graph run and each verifier finding behind a flag: [`evals/results/latest_ablation.md`](../evals/results/latest_ablation.md).

## Run it yourself

Benchmark inputs are committed under `evals/dataset/`: a frozen data snapshot of the 15 companies (`eval_snapshot_15.json`) and the 100 golden questions (`sp500_golden_100.jsonl`).

```bash
# All three modes over 100 questions require LLM_API_KEY. Allow about 20 minutes and $1.50, twice that in DeepSeek's peak hours.
uv run finlens eval --modes baseline,tools_parallel,full_verified --limit 100
```

Only a run of all three modes over every question replaces `evals/results/latest_ablation.*`. A run with fewer modes or a lower `--limit` is written to `partial_ablation.*` beside it, which git ignores.

Two flags update the dataset before the run, and the full benchmark still runs afterwards:

- `--refresh-dataset` recomputes the expected answers offline from the frozen snapshot. Use it after changing a formula.
- `--rebuild-dataset` refetches live SEC and market data and rewrites both dataset files, for a new point in time. It stops and keeps the old files if a price history comes back empty. Run `finlens check-sources` afterwards (about 2 minutes, free).
