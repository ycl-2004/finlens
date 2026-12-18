# FinLens Architecture

## Layering & Dependency Direction

1. **`domain/` (Pure Core)**: Pydantic v2 contracts (`schemas.py`), financial ratios (`ratios.py`), DCF valuation (`valuation.py`), risk metrics (`risk.py`), AST-whitelisted safe expression evaluation (`safe_expr.py`), the deterministic Dual-Layer Verifier (`verifier.py`), total debt from printed balance sheet lines (`balance_sheet.py`), share-class ticker canonicalization (`tickers.py`), coverage and screening metrics (`screener.py`), and archive query semantics (`history.py`). Zero external I/O, zero LLM calls.
2. **`providers/` (External Adapters)**: Async SEC EDGAR XBRL client (`sec_edgar.py`), statements as printed in a filing's pages or SEC's Financial Statement Data Sets (`sec_statements.py`), SEC 10-K/10-Q/8-K filing text client (`sec_filings.py`), `yfinance` market data adapter (`market_data.py`), and FRED 10Y Treasury adapter (`fred.py`) behind `Protocol` interfaces (`protocols.py`). The bulk adapter (`screening.py`) joins Nasdaq classifications and market caps to the SEC directory and reuses the SEC parsers for each CIK. `companyfacts` holds standard tags only, so the newest annual total debt is read from the printed balance sheet: from the filing's page for one company, and from the data sets for the bulk import, which turns to the filing's page for the companies the data sets cannot settle.
3. **`storage/` (Persistence)**: PostgreSQL 16 + `pgvector` repositories for the atomically refreshed company snapshot (`company_repo.py`), filing chunks (`filing_repo.py`), LLM call logs (`llmops_repo.py`) and the analysis run archive (`run_repo.py`).
4. **`rag/` & `agents/`**: Section-aware SEC filing chunking, hybrid `pgvector` + FTS/BM25 RRF retrieval, and the LangGraph planner → parallel workers → synthesizer → verifier loop.
5. **`api/` & `cli/`**: Thin FastAPI REST/SSE and Typer CLI entrypoints. The API also serves the built web client: its files under `/assets`, and `index.html` for every other address outside `/api`.
6. **`web/` (Browser client)**: Vite, React and TypeScript, outside the Python package. It reaches the system only through the API, with request and response types generated from the API's OpenAPI contract (`web/src/api/openapi.json`), and formats figures without computing any.

## Market updates

`finlens serve` enables the FastAPI lifespan scheduler. `agents/catalog.py` calculates each daily deadline in UTC and reads the durable check time from `company_refresh`. The scheduler, manual API and CLI share one importer. The stored fingerprint of the source directories starts with a hash of the code that computes the index, so a changed rule makes the next check, including the one at startup, recompute it. A PostgreSQL session advisory lock excludes competing imports and releases on disconnect. Downloads and computation run off the API event loop. The importer validates the directory, Nasdaq rows and SEC archive before replacing `company_screen` and its metadata in one transaction. Readers see a consistent snapshot across count and page queries.

A live single-company snapshot shares the financial and risk workers with reports. The runtime joins concurrent requests for the same symbol and releases the task on completion. Yahoo caches have a five-minute default TTL and hold at most 128 entries each. A manual snapshot invalidates the requested symbols and SPY in the price, quote and consensus caches. It also invalidates the rate cache. Filing ingestion checks each form independently and replaces superseded chunks of that form.

## Company research

`domain/charts.py` formats statement history and rebases adjusted closes on the first date shared with SPY. Annual and quarterly series travel through the graph reducers, streaming state and archive JSON. `agents/market.py` handles selectable price windows independently of the one-year risk calculation. Consensus calls use the Yahoo adapter only when requested. Filing browsing and keyword search use one PostgreSQL snapshot and require no embeddings or ingestion.

The forward, three-scenario and reverse endpoints all use `domain/valuation.py` and its unrounded projection function. Scenario overrides preserve the company, balance sheet, starting FCF, share count and horizon. `domain/attribution.py` assigns each clause and table cell of a comparison to a company, for the verifier and the benchmark scorer alike.

## Report lifecycle

`agents/reports.py` tracks running jobs in the local server process. Synchronous requests, background jobs and SSE subscribers share execution. Every joined retry key points to the same job while it is retained. A refresh must preserve filing coverage for each previously covered issuer and cannot regress annual, quarterly or trading dates. A report enters the saving phase before persistence, after which cancellation is refused. One report ID identifies one question, analysis mode and ordered ticker group. An explicit refresh rebuilds those inputs from the saved payload. `domain/history.py` checks identity, data periods, evidence and verification before publication. The database update checks the previous timestamp to guard against stale writers. A successful update replaces the report and trace in one row. The runtime then updates its cached copy. The API does not create a version history or refresh reports on a timer.

The [API reference and refresh examples](../README.md#refresh-and-retention) describe observable states, costs and restart behavior.
