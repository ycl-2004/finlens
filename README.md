# FinLens

Verifiable US equity financial analysis multi-agent system grounded in **SEC EDGAR XBRL (`10-K` / `10-Q` / derived `Q4` / `TTM`)**, **deterministic Python finance & risk math**, **hybrid SEC filing RAG (`pgvector` + BM25 RRF)**, and a **zero-LLM Dual-Layer Verifier**.

## 100-Question S&P 500 3-Way Ablation Benchmark

Evaluated across **100 ground-truth questions spanning 15 S&P 500 leaders** (`NVDA`, `AMD`, `AAPL`, `MSFT`, `GOOGL`, `META`, `AMZN`, `AVGO`, `COST`, `WMT`, `LLY`, `JNJ`, `V`, `MA`, `CRM`) on a frozen live SEC EDGAR + `yfinance` + FRED snapshot using `deepseek-flash` (DeepSeek V4.1 Flash):

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation Faithfulness | Filing Keyword Recall | Tool Success | P95 Latency | Avg Cost / Query | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` (Naive LLM + RAG) | **2.49%** | 95.35% | 100.00% | 40.00% | 100.00% | 5,599 ms | `$0.00350` | 0 |
| `tools_parallel` (+ XBRL/Risk Engine + Parallel Graph) | **100.00%** | 0.00% | 100.00% | 80.00% | 100.00% | 36,826 ms | `$0.01979` | 0 |
| `full_verified` (+ Dual-Layer Verifier Loop) | **100.00%** | 0.00% | 100.00% | **84.45%** | 100.00% | 39,509 ms | `$0.02014` | **2** |

- **Parallel Worker Speedup**: Serial P95 `301.9 ms` → Parallel Fan-out P95 `91.3 ms` (**`3.31x` speedup**).
- **Category Breakdown (`full_verified` vs `baseline`)**: Fundamentals & TTM (40Q): `100.00%` vs `4.88%` | Quant Risk (25Q): `100.00%` vs `0.00%` | Peer Compare (20Q): `100.00%` vs `1.45%` | Filing RAG Recall (15Q): `84.45%` vs `40.00%`.
- Full report: [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md).

## Architecture Highlights

- **100% Real Authoritative US Data**: Official SEC EDGAR XBRL (`10-K` annual, `10-Q` standalone, 6M/9M cash-flow de-accumulation, derived `Q4`, and `TTM`), SEC `10-K`/`10-Q`/`8-K` text filings, `yfinance` market OHLCV & `SPY` benchmark, and Federal Reserve FRED `DGS10` risk-free rate.
- **Zero LLM Arithmetic**: Ratios, 5Y DCF + 25-cell WACC × Terminal Growth sensitivity grid, Annualized Volatility, 95% Historical/Parametric VaR, Max Drawdown, date-aligned Beta, Sharpe Ratio, and AST-whitelisted expression evaluation execute in pure Python (`domain/`), enforced by CI AST boundary tests.
- **Dual-Layer Deterministic Verifier**: Audits every numeric claim (`<=0.5%` / `<=0.05pp` with `USD`↔`USD_B` normalization) and SEC `chunk_id` citation at `$0` LLM cost, auto-revising up to 2 times and explicitly flagging unverified claims.
- **Single-DB Lean Stack**: PostgreSQL 16 + `pgvector` (`localhost:5433` via Docker Compose) storing provider caches, hybrid HNSW vector + GIN `tsvector` filing indexes, and LLMOps call logs.

## Quickstart

```bash
cp .env.example .env
uv sync --extra dev

# Offline $0 quality gate
uv run ruff check .
uv run mypy src tests
uv run pytest tests/unit -v

# Start isolated PostgreSQL + pgvector on port 5433
docker compose up -d && uv run finlens db-init

# Live deterministic snapshot, Multi-Agent analysis, peer comparison, and 100Q ablation eval
uv run finlens snapshot NVDA
uv run finlens analyze NVDA
uv run finlens compare NVDA AMD
uv run finlens eval --modes baseline,tools_parallel,full_verified --limit 100
uv run finlens serve   # FastAPI REST + SSE at http://127.0.0.1:8000/docs
```
