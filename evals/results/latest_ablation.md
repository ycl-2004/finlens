# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-08T06:54:51.607862+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker Parallelism Benchmark**: Serial P95 `301.9 ms` vs Parallel Fan-out P95 `91.3 ms` (**`3.31x` speedup**)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation Faithfulness | Filing Keyword Recall | Tool Success | P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **2.49%** | 95.35% | 100.00% | 40.00% | 100.00% | 5599 ms | `$0.00350` | 0 |
| `tools_parallel` | **100.00%** | 0.00% | 100.00% | 80.00% | 100.00% | 36826 ms | `$0.01979` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 84.45% | 100.00% | 39509 ms | `$0.02014` | 2 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 4.88% | 0.00% | 1.45% | 40.00% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 80.00% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 84.45% |
