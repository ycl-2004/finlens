# FinLens 3-Way Ablation Benchmark (100 S&P 500 Questions)

- **Generated**: `2026-12-15T05:14:21.249541+00:00`
- **Dataset**: `sp500_golden_100.jsonl` (`100` ground-truth questions across 15 S&P 500 issuers)
- **Models**: Fast=`deepseek-flash`, Strong=`deepseek-flash`
- **Worker fan-out on the in-memory snapshot (no network waits)**: one after another P95 `88.2 ms` vs together P95 `11.2 ms` (`7.87x`)

## Core 3-Way Ablation Results

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` | **9.91%** | 15.56% | 99.68% | 66.67% | 100.00% | 3153 / 5469 ms | `$0.00058` | 0 |
| `tools_parallel` | **100.00%** | 0.24% | 100.00% | 86.67% | 100.00% | 20484 / 38890 ms | `$0.00331` | 0 |
| `full_verified` | **100.00%** | 0.02% | 100.00% | 93.33% | 100.00% | 26702 / 75865 ms | `$0.00500` | 27 |

## Structured Numeric Claims by Evidence

Numeric Hallucination is the last two columns over the first: claims that neither the computed figures nor the retrieved filing text stand behind.

| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `baseline` | 392 | 16 | 315 | 19 | 42 |
| `tools_parallel` | 4122 | 4112 | 0 | 10 | 0 |
| `full_verified` | 4398 | 4397 | 0 | 1 | 0 |

## Accuracy Breakdown by Question Category

| Ablation Mode | Fundamentals & TTM (40Q) | Quant Risk (25Q) | Peer Compare (20Q) | Filing RAG Recall (15Q) |
| :--- | :---: | :---: | :---: | :---: |
| `baseline` | 17.65% | 0.00% | 7.79% | 66.67% |
| `tools_parallel` | 100.00% | 100.00% | 100.00% | 86.67% |
| `full_verified` | 100.00% | 100.00% | 100.00% | 93.33% |

## Failed Runs & Verifier Findings (graph modes)

- `tools_parallel` `Q008`: disabled: Unbacked prose figure '$210.49' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q008`: disabled: Unbacked prose figure '3.07%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q010`: disabled: Unbacked prose figure '$233,602M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q012`: disabled: Unbacked prose figure '$46.89B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q014`: disabled: Unbacked prose figure '46%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '37.79%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q016`: disabled: Unbacked prose figure '35.06%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q018`: disabled: Unbacked prose figure '0.09x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '20.3%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '56.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '18.8%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '47.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q022`: disabled: Unbacked prose figure '69.7%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q024`: disabled: Unbacked prose figure '-0.02x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q025`: disabled: Unbacked prose figure '8.16%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q030`: disabled: Unbacked prose figure '1.88%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q034`: disabled: Unbacked prose figure '76.27%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q035`: disabled: Unbacked prose figure '1.0x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '31.9%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '30.4%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q037`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q038`: disabled: Unbacked prose figure '0.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q039`: disabled: Unbacked prose figure '1.7x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$112.09B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$13,700M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$112,093M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q040`: disabled: Unbacked prose figure '$355,533M' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '1%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q041`: disabled: Unbacked prose figure '2.5%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '3.97%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q042`: disabled: Unbacked prose figure '69.85%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:market_cap_usd' (market_cap_usd): reported 676094279680.0 USD_B vs verified 676094279680.0 USD (rel_err=99999999900.00%, abs_diff=676094279003905720320.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:enterprise_value_usd' (enterprise_value_usd): reported 668764279680.0 USD_B vs verified 668764279680.0 USD (rel_err=99999999900.00%, abs_diff=668764279011235725312.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:ttm_net_income_usd' (ttm_net_income_usd): reported 7619000000.0 USD_B vs verified 7619000000.0 USD (rel_err=99999999900.00%, abs_diff=7618999992380999680.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:ttm_revenue_usd' (ttm_revenue_usd): reported 45436000000.0 USD_B vs verified 45436000000.0 USD (rel_err=99999999900.00%, abs_diff=45435999954563997696.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:ttm_free_cash_flow_usd' (ttm_free_cash_flow_usd): reported 7056000000.0 USD_B vs verified 7056000000.0 USD (rel_err=99999999900.00%, abs_diff=7055999992944000000.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:free_cash_flow_usd' (free_cash_flow_usd): reported 6735000000.0 USD_B vs verified 6735000000.0 USD (rel_err=99999999900.00%, abs_diff=6734999993265000448.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:revenue_usd' (revenue_usd): reported 34639000000.0 USD_B vs verified 34639000000.0 USD (rel_err=99999999900.00%, abs_diff=34638999965361000448.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:latest_quarter_revenue_usd' (latest_quarter_revenue_usd): reported 13377000000.0 USD_B vs verified 13377000000.0 USD (rel_err=99999999900.00%, abs_diff=13376999986623000576.0000).
- `tools_parallel` `Q044`: disabled: Numeric mismatch on 'AMD:net_debt_usd' (net_debt_usd): reported -7330000000.0 USD_B vs verified -7330000000.0 USD (rel_err=99999999900.00%, abs_diff=7329999992670000128.0000).
- `tools_parallel` `Q047`: disabled: Unbacked prose figure '2.11%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '$16.02' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q048`: disabled: Unbacked prose figure '70.0%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q054`: disabled: Unbacked prose figure '2.44%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q056`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '1.5x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q057`: disabled: Unbacked prose figure '3.52%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '24%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '3.24%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q059`: disabled: Unbacked prose figure '3.54%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q060`: disabled: Unbacked prose figure '2.16%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '39.26%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q062`: disabled: Unbacked prose figure '2x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q063`: disabled: Numeric mismatch on 'V:ev_ebitda' (EV/EBITDA): reported 36.65 multiple vs verified 27.39 multiple (rel_err=33.81%, abs_diff=9.2600).
- `tools_parallel` `Q076`: disabled: Unbacked prose figure '20%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q079`: disabled: Unbacked prose figure '8.24%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q081`: disabled: Unbacked prose figure '2x' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q088`: disabled: Unbacked prose figure '12.71%' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q088`: disabled: Fabricated inline prose citation '[AAPL:10-K:2026-11-03:Item7:001; AAPL:10-K:2026-11-03:Item7:000]' not in retrieved chunks.
- `tools_parallel` `Q089`: disabled: Unbacked prose figure '$313.08B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q089`: disabled: Unbacked prose figure '$2.70B' not matched to verified ledger or retrieved SEC filings.
- `tools_parallel` `Q096`: disabled: Unbacked prose figure '46%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q002`: flagged: Unbacked prose figure '7.62%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q007`: flagged: Unbacked prose figure '22.8%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q046`: flagged: Unbacked prose figure '$16.95B' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q073`: flagged: Numeric mismatch on 'COST:ev_sales' (EV/Sales): reported 1.52 multiple vs verified 1.47 multiple (rel_err=3.40%, abs_diff=0.0500).
- `full_verified` `Q096`: flagged: Unbacked prose figure '2.7%' not matched to verified ledger or retrieved SEC filings.
- `full_verified` `Q096`: flagged: Unbacked prose figure '3.52%' not matched to verified ledger or retrieved SEC filings.
