# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-15T02:58:54.299289+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `41.8 ms` vs together P95 `12.2 ms` (`3.41x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **8.61%** | 15.36% | 100.00% | 55.56% | 100.00% | 4801 / 10534 ms | `$0.00058` | 0 |
| `tools_parallel` | **100.00%** | 0.03% | 100.00% | 84.45% | 100.00% | 29566 / 88602 ms | `$0.00326` | 0 |
| `full_verified` | **100.00%** | 0.03% | 100.00% | 86.67% | 100.00% | 31632 / 96869 ms | `$0.00503` | 23 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 384 | 19 | 306 | 26 | 33 |
| `tools_parallel` | 3668 | 3666 | 1 | 1 | 0 |
| `full_verified` | 3875 | 3874 | 0 | 1 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 13.41% | 2.00% | 7.79% | 55.56% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 84.45% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 86.67% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q002`: disabled: Unbacked prose figure '1.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q003`: disabled: Unbacked prose figure '50.08%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '−6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q007`: disabled: Unbacked prose figure '73.49%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Numeric mismatch on 'AAPL:revenue_usd' (Services Revenue (FY2026)): reported 123301000000.0 USD vs verified 478834000000.0 USD (rel_err=74.25%, abs_diff=355533000000.0000).
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '5.55%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q017`: disabled: Unbacked prose figure '$404.55B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q017`: disabled: Unbacked prose figure '$36.31B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q017`: disabled: Unbacked prose figure '$20.42B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q018`: disabled: Unbacked prose figure '50.08%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q020`: disabled: Unbacked prose figure '40x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q020`: disabled: Unbacked prose figure '60x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q026`: disabled: Unbacked prose figure '$0.18' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q029`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q032`: disabled: Unbacked prose figure '7.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '69.6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '31.9%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '30.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$416,161 million' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$112,093 million' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$73,733 million' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '2.45%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '2.16%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q046`: disabled: Unbacked prose figure '2.12%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q047`: disabled: Unbacked prose figure '42%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q047`: disabled: Unbacked prose figure '$314.17' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '5.05%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '2x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q050`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q050`: disabled: Unbacked prose figure '0.95%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q051`: disabled: Unbacked prose figure '$21' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q052`: disabled: Unbacked prose figure '56.63%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '3.34%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '3.63%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '1.26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '1.34%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$4,885M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$9,792M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$8,437M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$7,548M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$10,692M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '$8,941M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '$13.2B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q061`: disabled: Numeric mismatch on 'AMD:max_drawdown_pct' (Max drawdown (250D)): reported 37.73 pct vs verified -37.73 pct (rel_err=200.00%, abs_diff=75.4600).
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '2%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Unbacked prose figure '1.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '31%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '2.45%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '3.30%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '35%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q074`: disabled: Unbacked prose figure '60%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q076`: disabled: Fabricated inline prose citation '[LLY:10-Q:2026-10-29:Item2:000; JNJ:10-Q:2026-10-21:General:000]' not in retrieved chunks.
- `tools_parallel` `Q078`: disabled: Unbacked prose figure '3x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q079`: disabled: Unbacked prose figure '1.34x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q079`: disabled: Unbacked prose figure '8.24%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q085`: disabled: Unbacked prose figure '0.675x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q001`: flagged: Unit mismatch on 'NVDA:interest_coverage': reported unit 'multiple' vs verified unit 'ratio'.
- `full_verified` `Q017`: flagged: Unbacked prose figure '12.71%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q020`: flagged: Unbacked prose figure '39%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q020`: flagged: Unbacked prose figure '$3,103' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q034`: flagged: Unbacked prose figure '56%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q041`: flagged: Unbacked prose figure '48.25%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q044`: flagged: Unbacked prose figure '37.73%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q045`: flagged: Unbacked prose figure '$8' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q045`: flagged: Unbacked prose figure '$8.20' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q045`: flagged: Unbacked prose figure '$49.74' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q053`: flagged: Unbacked prose figure '1.00x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q053`: flagged: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q053`: flagged: Unbacked prose figure '1.26%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '$2.70' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '$100' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '$1,000,000' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '$27,000' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '1.5x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q057`: flagged: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
