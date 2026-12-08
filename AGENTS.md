# FinLens Engineering & Architecture Standards

This file is the single source of truth for how code is organized, typed, tested, and committed in `finlens`.

## 1. Repository Layout & Unidirectional Dependency Rules

```text
src/finlens/
├── config.py          # Typed Pydantic Settings (env loading)
├── domain/            # PURE PYTHON ONLY: schemas, ratios, DCF valuation, risk, safe_expr, verifier, tickers
├── providers/         # External I/O adapters behind Protocols (SEC EDGAR, yfinance, FRED)
├── storage/           # PostgreSQL + pgvector persistence (filings, llmops)
├── rag/               # Hybrid pgvector + BM25 + RRF retrieval (Phase 2)
├── agents/            # LangGraph multi-agent orchestration + Verifier (Phase 2)
├── api/               # FastAPI REST + SSE routes (Phase 2)
└── cli/               # Typer CLI commands
```

### Hard Invariants (Enforced by `tests/unit/test_architecture_boundaries.py`)
- `domain/` MUST NEVER import `finlens.providers`, `finlens.storage`, `finlens.rag`, `finlens.agents`, `finlens.api`, `finlens.cli`, or any network/DB/LLM SDK (`httpx`, `requests`, `psycopg`, `yfinance`, `openai`, `langchain`, `langgraph`).
- `providers/` may import `domain/` and `config.py`, never `agents/` or `api/`.
- `storage/` may import `domain/` and `config.py`, never `agents/` or `api/`.
- `api/` and `cli/` are thin composition layers; business logic lives in `domain/` or `agents/`.

## 2. Data & Numeric Integrity Invariants
- **Zero LLM Arithmetic**: All financial ratios, DCF valuations, sensitivity grids, volatility, VaR, drawdown, Beta, and Sharpe calculations MUST execute in pure Python inside `domain/`.
- **Explicit Provenance**: Every reported financial figure must carry a `Provenance` record (`source`, `identifier`, `as_of_date`, and optional `formula`).
- **No Silent Zero Fallbacks**: Missing financial values must be represented as `None` with an explicit warning, never coerced silently to `0.0`.
- **Strict Pydantic v2 Contracts**: Internal contracts use `ConfigDict(extra="forbid")` and explicit units (`USD`, `USD_M`, `USD_B`, `ratio`, `pct`, `shares`, `multiple`, `days`).

## 3. Verification & Quality Gate (Required Before Every Commit)
Every phase and every PR must pass the offline `$0` quality gate:
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest tests/unit -v
```

## 4. Git & Delivery Discipline
- Conventional Commits: `feat(domain): ...`, `feat(providers): ...`, `test(unit): ...`, `chore(ci): ...`.
- Never commit `.env`, real API keys, or untracked scratch artifacts.
- Keep `tests/unit/` 100% deterministic and offline using recorded fixtures in `tests/fixtures/`.
