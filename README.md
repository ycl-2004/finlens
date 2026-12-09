# FinLens

Verifiable US equity financial analysis multi-agent system grounded in **SEC EDGAR XBRL (`10-K` / `10-Q` / derived `Q4` / `TTM`)**, **deterministic Python finance & risk math**, **hybrid SEC filing RAG (`pgvector` + BM25 RRF)**, and a **zero-LLM Dual-Layer Verifier**.

## 100-Question S&P 500 3-Way Ablation & 40-Case Adversarial Verifier Benchmark

Evaluated across **100 ground-truth questions spanning 15 S&P 500 leaders** (`NVDA`, `AMD`, `AAPL`, `MSFT`, `GOOGL`, `META`, `AMZN`, `AVGO`, `COST`, `WMT`, `LLY`, `JNJ`, `V`, `MA`, `CRM`) on a frozen live SEC EDGAR + `yfinance` + FRED snapshot (in-memory hybrid vector + BM25 RRF; PostgreSQL `pgvector` + GIN `tsvector` used in production runtime) using `deepseek-flash` (DeepSeek V4.1 Flash):

| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P95 Latency | Verifier Repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` (RAG-only, no XBRL/risk tools) | **1.99%** | 97.14% | 100.00% | 42.22% | 100.00% | 3,955 ms | 0 |
| `tools_parallel` (+ XBRL/Risk Engine + Parallel Graph) | **100.00%** | 0.00% | 100.00% | 77.78% | 100.00% | 42,689 ms | 0 |
| `full_verified` (+ Dual-Layer Verifier Loop) | **100.00%** | 0.00% | 100.00% | 80.00% | 100.00% | 49,499 ms | **22** (97 verified, 3 flagged) |

- **Category Breakdown (`full_verified` vs `baseline`)**: Fundamentals & TTM (40Q): `100.00%` vs `3.66%` | Quant Risk (25Q): `100.00%` vs `0.00%` | Peer Compare (20Q): `100.00%` vs `1.45%` | Filing RAG Recall (15Q): `80.00%` vs `42.22%`.
- **40-Case Adversarial Verifier Stress Suite** (`$0.00` LLM cost, `0.02 ms` avg latency): **`40/40 (100.0%)` catch recall** across `10/10` numeric drift (1%–15%), `8/8` unit/scale errors, `6/6` sign flips, `8/8` **unlisted prose-only hallucinations**, `6/6` fabricated structured & inline citations, and `2/2` empty-claims evasions (vs `0/40` when Verifier is disabled).
- Full report: [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md), which also lists every graph-mode failed run and each verifier finding behind a flag.

## Architecture Highlights

- **100% Real Authoritative US Data**: Official SEC EDGAR XBRL (`10-K` annual, `10-Q` standalone, 6M/9M cash-flow de-accumulation, derived `Q4`, and `TTM`), SEC `10-K`/`10-Q`/`8-K` text filings, `yfinance` market OHLCV & `SPY` benchmark, and Federal Reserve FRED `DGS10` risk-free rate.
- **Zero LLM Arithmetic**: Ratios, 5Y DCF + 25-cell WACC × Terminal Growth sensitivity grid, Annualized Volatility, 95% Historical/Parametric VaR, Max Drawdown, date-aligned Beta, Sharpe Ratio, and AST-whitelisted expression evaluation execute in pure Python (`domain/`), enforced by CI AST boundary tests.
- **Dual-Layer Deterministic Verifier**: Audits every numeric claim (`<=0.5%` / `<=0.05pp` with `USD`↔`USD_B` normalization), every prose figure (against the verified ledger, or the retrieved filing text read at its table's declared scale) and SEC `chunk_id` citation at `$0` LLM cost, auto-revising up to 2 times and explicitly flagging unverified claims.
- **Single-DB Lean Stack**: PostgreSQL 16 + `pgvector` (`localhost:5433` via Docker Compose) storing hybrid HNSW vector + GIN `tsvector` filing indexes and LLMOps call logs.

## Quickstart

```bash
cp .env.example .env
uv sync --extra dev

# Offline $0 quality gate (same steps as CI)
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest tests/unit -v

# Start isolated PostgreSQL + pgvector on port 5433
docker compose up -d && uv run finlens db-init

# Live deterministic snapshot, Multi-Agent analysis, peer comparison, and 100Q ablation eval
uv run finlens snapshot NVDA
uv run finlens ingest NVDA     # index recent 10-K/10-Q/8-K text into pgvector
uv run finlens analyze NVDA
uv run finlens compare NVDA AMD
uv run finlens eval --modes baseline,tools_parallel,full_verified --limit 100
# Inputs are committed under evals/dataset/ (frozen snapshot + golden questions).
# After a formula change: --refresh-dataset (offline recompute from the snapshot).
# New point in time: --rebuild-dataset (live SEC + market fetch; rewrites both files).
uv run finlens serve   # FastAPI REST + SSE at http://127.0.0.1:8000/docs
```
