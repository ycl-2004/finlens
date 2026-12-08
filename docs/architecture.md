# FinLens Architecture

## Layering & Dependency Direction

1. **`domain/` (Pure Core)**: Pydantic v2 contracts (`schemas.py`), financial ratios (`ratios.py`), DCF valuation (`valuation.py`), risk metrics (`risk.py`), and AST-whitelisted safe expression evaluation (`safe_expr.py`). Zero external I/O, zero LLM calls.
2. **`providers/` (External Adapters)**: Async SEC EDGAR XBRL client (`sec_edgar.py`), `yfinance` market data adapter (`market_data.py`), and FRED 10Y Treasury adapter (`fred.py`), all behind `Protocol` interfaces (`protocols.py`).
3. **`storage/` (Persistence)**: PostgreSQL 16 + `pgvector` repositories (`cache_repo.py`, `filing_repo.py`, `llmops_repo.py`).
4. **`rag/` & `agents/` (Phase 2)**: Section-aware SEC filing chunking, hybrid `pgvector` + FTS/BM25 RRF retrieval, LangGraph parallel fan-out, and Dual-Layer Verifier.
5. **`api/` & `cli/`**: Thin FastAPI REST/SSE and Typer CLI entrypoints.
