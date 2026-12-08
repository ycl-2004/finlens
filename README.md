# FinLens

Verifiable US equity financial analysis multi-agent system grounded in **SEC EDGAR XBRL**, **deterministic Python finance math**, **hybrid SEC filing RAG**, and a **dual-layer numeric & citation Verifier**.

## Architecture Highlights

- **100% Real Authoritative US Data**: Official SEC EDGAR XBRL (`companyfacts`), SEC 10-K/10-Q/8-K filings, `yfinance` market OHLCV & `SPY` benchmark, and Federal Reserve FRED `DGS10` risk-free rate.
- **Zero LLM Arithmetic**: Ratios, DCF + WACC × Terminal Growth sensitivity grids, Annualized Volatility, 95% VaR, Max Drawdown, Beta, and Sharpe Ratio execute inside a pure-Python `domain/` layer with explicit `Provenance`.
- **Single-DB Lean Stack**: PostgreSQL 16 + `pgvector` (isolated on `localhost:5433` via Docker Compose) storing provider caches, filing vector/BM25 indexes, and LLMOps call logs.
- **Model-Agnostic OpenAI-Compatible Client**: Defaults to **DeepSeek** (`deepseek-chat` + `deepseek-reasoner`) with local `BAAI/bge-small-en-v1.5` (384-dim) embeddings.

## Quickstart (Phase 1)

```bash
cp .env.example .env
uv sync --extra dev

# Offline $0 quality gate
uv run ruff check .
uv run mypy src tests
uv run pytest tests/unit -v

# Start isolated PostgreSQL + pgvector on port 5433
docker compose up -d

# Live deterministic snapshot smoke test (requires SEC_USER_AGENT in .env)
uv run finlens snapshot NVDA
```
