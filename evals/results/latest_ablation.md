# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-10T22:06:29.301462+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker Parallelism Benchmark**: Serial P95 `25.3 ms` vs Parallel Fan-out P95 `11.9 ms` (**`2.12x` speedup**)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **5.97%** | 95.24% | 100.00% | 44.44% | 100.00% | 2802 / 4318 ms | `$0.00056` | 0 |
| `tools_parallel` | **100.00%** | 0.08% | 100.00% | 93.33% | 100.00% | 19258 / 43984 ms | `$0.00328` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 91.11% | 100.00% | 28547 / 59576 ms | `$0.00456` | 31 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 10.98% | 0.00% | 4.35% | 44.44% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 93.33% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 91.11% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q001`: disabled: Unbacked prose figure '-0.02x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '56.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '18.8%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '47.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '20.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q015`: disabled: Unbacked prose figure '14%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q018`: disabled: Unbacked prose figure '3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q024`: disabled: Unbacked prose figure '$55 million' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q025`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q026`: disabled: Unbacked prose figure '$6.4B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q027`: disabled: Numeric mismatch on 'V:operating_income_usd' (Litigation provision (nine months, from 10-Q)): reported 1290000000.0 USD vs verified 28110000000.0 USD (rel_err=95.41%, abs_diff=26820000000.0000).
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '14%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q032`: disabled: Unbacked prose figure '$0.28' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q032`: disabled: Unbacked prose figure '$1.17B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q033`: disabled: Unbacked prose figure '70%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q033`: disabled: Unbacked prose figure '2.7x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '45%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Numeric mismatch on 'AVGO:ev_sales' (EV/Sales): reported 23.18 multiple vs verified 23.9 multiple (rel_err=3.01%, abs_diff=0.7200).
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '1x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$7.5B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q043`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q043`: disabled: Unbacked prose figure '0.56%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q045`: disabled: Unbacked prose figure '26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '1.36%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '39.26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '2.1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q049`: disabled: Unbacked prose figure '49.63%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '0.27%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '1.4x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '9.55%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q064`: disabled: Unbacked prose figure '$2.04' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q064`: disabled: Unbacked prose figure '$22' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q065`: disabled: Unbacked prose figure '$3.07' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q066`: disabled: Unbacked prose figure '70%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '3.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '2.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q070`: disabled: Unbacked prose figure '84.66%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '1.8x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '$0.68' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '$1.02' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '$1.00' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q072`: disabled: Unbacked prose figure '3.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q073`: disabled: Numeric mismatch on 'WMT:ttm_pe_ratio' (P/E (TTM)): reported 45.47 multiple vs verified 47.68 multiple (rel_err=4.64%, abs_diff=2.2100).
- `tools_parallel` `Q077`: disabled: Unbacked prose figure '25.62%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q079`: disabled: Unbacked prose figure '-0.02x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q080`: disabled: Unbacked prose figure '3.4x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q091`: disabled: Unbacked prose figure '$0.44B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q091`: disabled: Unbacked prose figure '6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$22.65B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '$1.75B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q098`: disabled: Unbacked prose figure '60%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q025`: flagged: Unbacked prose figure '2%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q026`: flagged: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '$31.77' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
