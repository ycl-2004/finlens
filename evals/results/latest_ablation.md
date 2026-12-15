# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-15T07:22:39.946133+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `18.2 ms` vs together P95 `9.5 ms` (`1.91x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **9.39%** | 11.83% | 99.67% | 66.67% | 100.00% | 6280 / 12064 ms | `$0.00057` | 0 |
| `tools_parallel` | **100.00%** | 0.03% | 99.84% | 91.11% | 100.00% | 31294 / 66747 ms | `$0.00330` | 0 |
| `full_verified` | **100.00%** | 0.00% | 100.00% | 93.33% | 100.00% | 26785 / 74517 ms | `$0.00449` | 21 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 355 | 19 | 294 | 20 | 22 |
| `tools_parallel` | 3708 | 3706 | 1 | 1 | 0 |
| `full_verified` | 4385 | 4385 | 0 | 0 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 16.47% | 0.00% | 7.69% | 66.67% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 91.11% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 93.33% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q002`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q003`: disabled: Unbacked prose figure '46%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q004`: disabled: Unbacked prose figure '76.27%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$355.53B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$404.55B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$112.09B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '2.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q014`: disabled: Unbacked prose figure '$655M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q017`: disabled: Unit mismatch on 'AAPL:gross_margin_pct': reported unit 'USD' vs verified unit 'pct'.
- `tools_parallel` `Q017`: disabled: Unbacked prose figure '$355,533M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '$19' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Fabricated inline prose citation '[JNJ:10-Q:2026-10-Q:Item2:001]' not in retrieved chunks.
- `tools_parallel` `Q034`: disabled: Fabricated inline prose citation '[META:10-Q:2026-10-Q:Item1:000]' not in retrieved chunks.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$112.09B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$404.55B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$355,533M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '3.97%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q043`: disabled: Unbacked prose figure '$8,437M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q043`: disabled: Fabricated or unretrieved citation chunk_id 'LLY:10-Q:2026-02-12:General:001' for statement 'Risk factors include dependence on relatively few products or product classes fo'.
- `tools_parallel` `Q043`: disabled: Fabricated inline prose citation '[LLY:10-Q:2026-02-12:General:001]' not in retrieved chunks.
- `tools_parallel` `Q044`: disabled: Unbacked prose figure '3.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q045`: disabled: Unbacked prose figure '$8' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q050`: disabled: Unbacked prose figure '4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '$2.99' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '$15.97B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '1.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '1.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '6.6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '2.12%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '2.16%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '97.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '2%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q066`: disabled: Unbacked prose figure '6x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q067`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q074`: disabled: Unbacked prose figure '$73.94' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q074`: disabled: Unbacked prose figure '$22.13' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q085`: disabled: Unbacked prose figure '2.2x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q091`: disabled: Unbacked prose figure '38%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q092`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Numeric mismatch on 'LLY:annualized_return_pct' (annualized_volatility_pct): reported 35.21 pct vs verified 29.39 pct (rel_err=19.80%, abs_diff=5.8200).
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '16%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q054`: flagged: Unbacked prose figure '2.44%' not matched to verified ledger or retrieved SEC filings.
