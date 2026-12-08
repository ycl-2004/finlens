# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-08T23:56:35.429806+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker Parallelism Benchmark**: Serial P95 `13.5 ms` vs Parallel Fan-out P95 `9.6 ms` (**`1.40x` speedup**)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **1.99%** | 97.14% | 100.00% | 42.22% | 100.00% | 2745 / 3955 ms | `$0.00038` | 0 |
| `tools_parallel` | **100.00%** | 0.00% | 100.00% | 77.78% | 100.00% | 17877 / 42689 ms | `$0.00265` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 80.00% | 100.00% | 20953 / 49499 ms | `$0.00349` | 22 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 3.66% | 0.00% | 1.45% | 42.22% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 77.78% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 80.00% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q004`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '0.09x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q011`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q018`: disabled: Unbacked prose figure '$195' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q019`: disabled: Unbacked prose figure '$396.19' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '2.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q027`: disabled: Unbacked prose figure '101%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '193.1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '201.1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q030`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '39%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q038`: disabled: Unbacked prose figure '$3.85' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q038`: disabled: Unbacked prose figure '$3.04' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '2.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '3.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '44%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '0.92%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '10.9%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q049`: disabled: Unbacked prose figure '0.75%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '1.04%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '0.27%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q055`: disabled: Unbacked prose figure '3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q055`: disabled: Unbacked prose figure '44%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$52.6' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$709.51' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$31.77' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q061`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q061`: disabled: Unbacked prose figure '34%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '$8.27' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '1.65x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Unbacked prose figure '$1,000,000' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Unbacked prose figure '$47,700' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q080`: disabled: Unbacked prose figure '-0.02x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q084`: disabled: Unbacked prose figure '$195' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q089`: disabled: Unbacked prose figure '10.9%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q092`: disabled: Unbacked prose figure '$16.0B' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q012`: flagged: Unbacked prose figure '69.6%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q024`: flagged: Unbacked prose figure '50x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q025`: flagged: Unbacked prose figure '2%' not matched to verified ledger or retrieved SEC filings.
