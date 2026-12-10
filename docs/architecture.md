# FinLens Architecture

## Layering & Dependency Direction

1. **`domain/` (Pure Core)**: Pydantic v2 contracts (`schemas.py`), financial ratios (`ratios.py`), DCF valuation (`valuation.py`), risk metrics (`risk.py`), AST-whitelisted safe expression evaluation (`safe_expr.py`), the deterministic Dual-Layer Verifier (`verifier.py`), and share-class ticker canonicalization (`tickers.py`). Zero external I/O, zero LLM calls.
2. **`providers/` (External Adapters)**: Async SEC EDGAR XBRL client (`sec_edgar.py`), SEC 10-K/10-Q/8-K filing text client (`sec_filings.py`), `yfinance` market data adapter (`market_data.py`), and FRED 10Y Treasury adapter (`fred.py`), behind `Protocol` interfaces (`protocols.py`).
3. **`storage/` (Persistence)**: PostgreSQL 16 + `pgvector` repositories for filing chunks (`filing_repo.py`), LLM call logs (`llmops_repo.py`) and the analysis run archive (`run_repo.py`).
4. **`rag/` & `agents/`**: Section-aware SEC filing chunking, hybrid `pgvector` + FTS/BM25 RRF retrieval, and the LangGraph planner → parallel workers → synthesizer → verifier loop.
5. **`api/` & `cli/`**: Thin FastAPI REST/SSE and Typer CLI entrypoints.
