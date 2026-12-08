# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-08T22:57:52.296395+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker Parallelism Benchmark**: Serial P95 `525.0 ms` vs Parallel Fan-out P95 `32.6 ms` (**`16.09x` speedup**)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **2.49%** | 96.94% | 100.00% | 42.22% | 100.00% | 2758 / 3980 ms | `$0.00037` | 0 |
| `tools_parallel` | **100.00%** | 0.00% | 100.00% | 71.11% | 99.00% | 16892 / 35184 ms | `$0.00246` | 0 |
| `full_verified` | **100.00%** | 0.04% | 100.00% | 86.67% | 100.00% | 30271 / 70797 ms | `$0.00465` | 36 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 4.88% | 0.00% | 1.45% | 42.22% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 71.11% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 86.67% |
