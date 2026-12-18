# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-18T13:59:35.344873+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `13.9 ms` vs together P95 `9.5 ms` (`1.47x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **9.39%** | 10.81% | 100.00% | 60.00% | 100.00% | 3059 / 5286 ms | `$0.00057` | 0 |
| `tools_parallel` | **100.00%** | 0.33% | 100.00% | 86.67% | 100.00% | 19780 / 38066 ms | `$0.00345` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 88.89% | 100.00% | 23823 / 68896 ms | `$0.00479` | 23 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 370 | 22 | 308 | 17 | 23 |
| `tools_parallel` | 3994 | 3981 | 0 | 13 | 0 |
| `full_verified` | 4185 | 4185 | 0 | 0 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 16.47% | 2.00% | 6.41% | 60.00% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 86.67% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 88.89% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q003`: disabled: Unbacked prose figure '40x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q003`: disabled: Unbacked prose figure '50x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '3.05%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:dist_from_52w_high_pct' (dist_from_52w_high_pct): reported 3.07 pct vs verified -3.07 pct (rel_err=200.00%, abs_diff=6.1400).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:max_drawdown_pct' (max_drawdown_pct): reported 18.48 pct vs verified -18.48 pct (rel_err=200.00%, abs_diff=36.9600).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:var_95_historical_pct' (var_95_historical_pct): reported 2.12 pct vs verified -2.12 pct (rel_err=200.00%, abs_diff=4.2400).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:var_95_parametric_pct' (var_95_parametric_pct): reported 2.33 pct vs verified -2.33 pct (rel_err=200.00%, abs_diff=4.6600).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:cvar_95_pct' (cvar_95_pct): reported 3.14 pct vs verified -3.14 pct (rel_err=200.00%, abs_diff=6.2800).
- `tools_parallel` `Q008`: disabled: Numeric mismatch on 'MA:equity_yield_spread_vs_10y_pct' (equity_yield_spread_vs_10y_pct): reported 1.92 pct vs verified -1.92 pct (rel_err=200.00%, abs_diff=3.8400).
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '$0.75B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '$0.26B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '$0.80B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$11.77B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$11.77B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q015`: disabled: Unbacked prose figure '50%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q018`: disabled: Fabricated inline prose citation '[MSFT:10-Q:2026-10-28:Item2:000; MSFT:10-K:2026-07-29:Item1:000]' not in retrieved chunks.
- `tools_parallel` `Q024`: disabled: Unbacked prose figure '-0.02x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q028`: disabled: Unbacked prose figure '47.04%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q028`: disabled: Unbacked prose figure '47.04%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q031`: disabled: Numeric mismatch on 'CRM:dist_from_52w_high_pct' (Distance from 52-Week High): reported 37.79 pct vs verified -37.79 pct (rel_err=200.00%, abs_diff=75.5800).
- `tools_parallel` `Q031`: disabled: Numeric mismatch on 'CRM:price_vs_sma200_pct' (Price vs SMA200): reported 16.46 pct vs verified -16.46 pct (rel_err=200.00%, abs_diff=32.9200).
- `tools_parallel` `Q031`: disabled: Numeric mismatch on 'CRM:max_drawdown_pct' (Max Drawdown (250D)): reported 43.33 pct vs verified -43.33 pct (rel_err=200.00%, abs_diff=86.6600).
- `tools_parallel` `Q031`: disabled: Numeric mismatch on 'CRM:var_95_parametric_pct' (VaR 95% Parametric (1D)): reported 5.18 pct vs verified -5.18 pct (rel_err=200.00%, abs_diff=10.3600).
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q036`: disabled: Unbacked prose figure '0.10%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Fabricated inline prose citation '[NVDA:10-Q:2026-12-09:Item2:002; NVDA:10-Q:2026-12-09:Item2:003]' not in retrieved chunks.
- `tools_parallel` `Q050`: disabled: Numeric mismatch on 'MSFT:max_drawdown_pct' (Max Drawdown (250D)): reported 27.38 pct vs verified -27.38 pct (rel_err=200.00%, abs_diff=54.7600).
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1.00x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1.00x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '1.31x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Unbacked prose figure '1.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q065`: disabled: Numeric mismatch on 'COST:max_drawdown_pct' (Maximum drawdown (250D)): reported 18.2 pct vs verified -18.2 pct (rel_err=200.00%, abs_diff=36.4000).
- `tools_parallel` `Q075`: disabled: Unbacked prose figure '20%' for MA not matched to verified ledger or retrieved SEC filings. It is backed for V.
- `tools_parallel` `Q077`: disabled: Unbacked prose figure '40%' for LLY not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q081`: disabled: Unbacked prose figure '1%' for NVDA not matched to verified ledger or retrieved SEC filings. It is backed for AVGO.
- `tools_parallel` `Q082`: disabled: Numeric mismatch on 'MSFT:annualized_return_pct' (gross_margin_pct): reported 67.944093 pct vs verified -9.14 pct (rel_err=843.37%, abs_diff=77.0841).
- `tools_parallel` `Q092`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$18,194M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$13,744M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$9,874M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$5,898M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$18,084M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$6,521M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$32,188M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$24,675M' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q025`: flagged: Unbacked prose figure '50.08%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q025`: flagged: Unbacked prose figure '50.08%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q056`: flagged: Unbacked prose figure '47.5%' not matched to verified ledger or retrieved SEC filings.
