# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-15T00:28:45.601136+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `23.4 ms` vs together P95 `10.1 ms` (`2.32x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **5.50%** | 97.46% | 100.00% | 51.11% | 99.00% | 4372 / 8735 ms | `$0.00062` | 0 |
| `tools_parallel` | **100.00%** | 0.25% | 99.83% | 93.33% | 100.00% | 28268 / 69379 ms | `$0.00319` | 0 |
| `full_verified` | **100.00%** | 0.03% | 100.00% | 91.11% | 100.00% | 36722 / 100700 ms | `$0.00487` | 26 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 9.88% | 0.00% | 4.35% | 51.11% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 93.33% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 91.11% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q002`: disabled: Unbacked prose figure '88.07%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q006`: disabled: Unbacked prose figure '71.17%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q007`: disabled: Numeric mismatch on 'JNJ:dist_from_52w_high_pct' (Distance from 52W High): reported 5.78 pct vs verified -5.78 pct (rel_err=200.00%, abs_diff=11.5600).
- `tools_parallel` `Q007`: disabled: Numeric mismatch on 'JNJ:max_drawdown_pct' (Max Drawdown): reported 10.96 pct vs verified -10.96 pct (rel_err=200.00%, abs_diff=21.9200).
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '0.4x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$355,533M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$4.8B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q019`: disabled: Numeric mismatch on 'META:ev_ebitda' (EV/EBITDA (FY2025)): reported 36.56 multiple vs verified 16.55 multiple (rel_err=120.91%, abs_diff=20.0100).
- `tools_parallel` `Q019`: disabled: Unbacked prose figure '16.33%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '1.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q023`: disabled: Unbacked prose figure '2.12%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q023`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q024`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q026`: disabled: Fabricated or unretrieved citation chunk_id 'GOOGL:10-Q:2026-10-29:Item1:001:000' for statement 'Property and equipment, net rose to $372,827 million as of September 30, 2026 fr'.
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '-6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q035`: disabled: Unbacked prose figure '30%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q036`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$355.53B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$123.30B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$35.93B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '2.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '37.73%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '3.34%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q045`: disabled: Unbacked prose figure '$8.27' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q045`: disabled: Unbacked prose figure '$50' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '20.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '56.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q047`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q047`: disabled: Unbacked prose figure '0.557%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '$22' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '$23' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1.26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '1.36%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '16%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q058`: disabled: Unbacked prose figure '$2.1B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '1.26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:max_drawdown_pct' (max_drawdown_pct): reported 37.73 pct vs verified -37.73 pct (rel_err=200.00%, abs_diff=75.4600).
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:dist_from_52w_high_pct' (dist_from_52w_high_pct): reported 33.99 pct vs verified -33.99 pct (rel_err=200.00%, abs_diff=67.9800).
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:var_95_historical_pct' (var_95_historical_pct): reported 7.41 pct vs verified -7.41 pct (rel_err=200.00%, abs_diff=14.8200).
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:var_95_parametric_pct' (var_95_parametric_pct): reported 7.58 pct vs verified -7.58 pct (rel_err=200.00%, abs_diff=15.1600).
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:cvar_95_pct' (cvar_95_pct): reported 10.32 pct vs verified -10.32 pct (rel_err=200.00%, abs_diff=20.6400).
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:dcf_upside_pct' (dcf_upside_pct): reported 88.07 pct vs verified -88.07 pct (rel_err=200.00%, abs_diff=176.1400).
- `tools_parallel` `Q061`: disabled: Unbacked prose figure '13x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Unbacked prose figure '1.84%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '1.44x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '35%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '3.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '2.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '33.99%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q074`: disabled: Unbacked prose figure '18.48%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q076`: disabled: Unbacked prose figure '1.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q077`: disabled: Unbacked prose figure '10.96%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q092`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q039`: flagged: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q043`: flagged: Numeric mismatch on 'LLY:max_drawdown_pct' (max_drawdown_pct): reported 23.05 pct vs verified -23.05 pct (rel_err=200.00%, abs_diff=46.1000).
- `full_verified` `Q056`: flagged: Unbacked prose figure '1.00%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q056`: flagged: Unbacked prose figure '1.36%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q059`: flagged: Unbacked prose figure '19.64%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q059`: flagged: Unbacked prose figure '95.47%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q062`: flagged: Unbacked prose figure '2.12%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q069`: flagged: Unbacked prose figure '12.71%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q069`: flagged: Unbacked prose figure '2.96%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q069`: flagged: Unbacked prose figure '2.01%' not matched to verified ledger or retrieved SEC filings.
