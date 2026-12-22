# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-22T03:09:14.326107+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `21.1 ms` vs together P95 `8.5 ms` (`2.47x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **8.45%** | 11.23% | 100.00% | 62.22% | 100.00% | 3393 / 6018 ms | `$0.00125` | 0 |
| `tools_parallel` | **100.00%** | 0.10% | 100.00% | 84.44% | 100.00% | 22427 / 49746 ms | `$0.01160` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 93.33% | 100.00% | 25559 / 64170 ms | `$0.01163` | 17 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 374 | 16 | 316 | 17 | 25 |
| `tools_parallel` | 3980 | 3975 | 1 | 4 | 0 |
| `full_verified` | 4033 | 4033 | 0 | 0 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 15.29% | 0.00% | 6.41% | 62.22% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 84.44% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 93.33% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q007`: disabled: Unit mismatch on 'JNJ:rd_intensity_pct': reported unit 'ratio' vs verified unit 'pct'.
- `tools_parallel` `Q007`: disabled: Unbacked prose figure '11.57%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:max_drawdown_pct' (max drawdown): reported 18.48 pct vs verified -18.48 pct (rel_err=200.00%, abs_diff=36.9600).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:var_95_parametric_pct' (95% parametric VaR (1-day)): reported 2.36 pct vs verified -2.36 pct (rel_err=200.00%, abs_diff=4.7200).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:dist_from_52w_high_pct' (distance from 52-week high): reported 3.34 pct vs verified -3.34 pct (rel_err=200.00%, abs_diff=6.6800).
- `tools_parallel` `Q013`: disabled: Unbacked prose figure '20.85%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '$14.43B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q020`: disabled: Unbacked prose figure '61.62%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '$3.40T' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '3.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '$900' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '$1,056' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q055`: disabled: Unbacked prose figure '$14.02B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '95%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q061`: disabled: Unbacked prose figure '40%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q071`: disabled: Unbacked prose figure '10.83%' for META not matched to verified ledger or retrieved SEC filings. It is backed for GOOGL.
- `tools_parallel` `Q071`: disabled: Unbacked prose figure '5.91%' for META not matched to verified ledger or retrieved SEC filings. It is backed for GOOGL.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '$14.92B' for COST not matched to verified ledger or retrieved SEC filings. It is backed for WMT.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '$713.16B' for COST not matched to verified ledger or retrieved SEC filings. It is backed for WMT.
- `tools_parallel` `Q080`: disabled: Unbacked prose figure '1.039x' for NVDA not matched to verified ledger or retrieved SEC filings. It is backed for AVGO.
- `tools_parallel` `Q082`: disabled: Numeric mismatch on 'CRM:ttm_revenue_usd' (total cost of revenues): reported 2581.0 USD_M vs verified 45309000000.0 USD (rel_err=94.30%, abs_diff=42728000000.0000).
- `tools_parallel` `Q083`: disabled: Unbacked prose figure '6.05%' for MSFT not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q085`: disabled: Unbacked prose figure '8.66%' for GOOGL not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q091`: disabled: Unbacked prose figure '6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$148,072M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$112,476M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$40,271M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$46,986M' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q053`: flagged: Unbacked prose figure '8.66%' not matched to verified ledger or retrieved SEC filings.
