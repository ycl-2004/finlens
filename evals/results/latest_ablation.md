# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-18T22:22:59.587775+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `28.8 ms` vs together P95 `12.1 ms` (`2.39x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **8.45%** | 11.85% | 100.00% | 57.78% | 100.00% | 2834 / 4725 ms | `$0.00057` | 0 |
| `tools_parallel` | **99.06%** | 0.00% | 99.84% | 91.11% | 100.00% | 18578 / 37844 ms | `$0.00343` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 88.89% | 100.00% | 22338 / 62532 ms | `$0.00466` | 26 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 363 | 25 | 295 | 21 | 22 |
| `tools_parallel` | 3837 | 3837 | 0 | 0 | 0 |
| `full_verified` | 3938 | 3938 | 0 | 0 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 15.29% | 0.00% | 6.41% | 57.78% |
| `tools_parallel` | 100.00% | 100.00% | 97.44% | 91.11% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 88.89% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q002`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q002`: disabled: Fabricated or unretrieved citation chunk_id 'AMD:10-Q:2026-11-04:Item1:001' for statement 'The interim cash flow statement shows net cash provided by operating activities '.
- `tools_parallel` `Q002`: disabled: Fabricated inline prose citation '[AMD:10-Q:2026-11-04:Item1:001]' not in retrieved chunks.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q007`: disabled: Unbacked prose figure '100%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '60%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '4.600%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '1x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q023`: disabled: Unbacked prose figure '$3,878B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q023`: disabled: Unbacked prose figure '$5,349B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q023`: disabled: Unbacked prose figure '$1,405B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q026`: disabled: Unbacked prose figure '45%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q031`: disabled: Unbacked prose figure '25.25x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q031`: disabled: Unbacked prose figure '$0.70B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q031`: disabled: Unbacked prose figure '$0.20B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q033`: disabled: Unbacked prose figure '59%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '69.6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '69.6%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '31.9%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '30.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '56.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '18.8%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '69.7%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '60%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q039`: disabled: Unbacked prose figure '$115.84M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '1.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q043`: disabled: Unbacked prose figure '5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '0%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '100%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q053`: disabled: Unbacked prose figure '5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '1.99%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '2x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q066`: disabled: Unbacked prose figure '1.0x' for AMD not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q078`: disabled: Unbacked prose figure '3.74%' for AMZN not matched to verified ledger or retrieved SEC filings. It is backed for WMT.
- `tools_parallel` `Q100`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q043`: flagged: Unbacked prose figure '46%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q043`: flagged: Unbacked prose figure '16%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q043`: flagged: Unbacked prose figure '51%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q075`: flagged: Unbacked prose figure '3.14%' for V not matched to verified ledger or retrieved SEC filings. It is backed for MA.
