# Development

[← README](../README.md)

- [Requirements and settings](#requirements-and-settings)
- [Quality gate](#quality-gate)
- [Web client](#web-client)
- [Engineering standards](#engineering-standards)
- [Status and evidence](#status-and-evidence)

## Requirements and settings

Settings are read from `.env`; [`.env.example`](../.env.example) lists all of them with their defaults.

| Requirement | Used for | Notes |
| :--- | :--- | :--- |
| Python 3.12 and [uv](https://docs.astral.sh/uv/) | Everything | `requires-python = ">=3.12,<3.13"` |
| `SEC_USER_AGENT` | All SEC calls | SEC requires an app name and a contact email, for example `FinLens you@example.com` |
| `LLM_API_KEY` | `analyze`, `compare`, `eval`, API analysis routes | Defaults to DeepSeek (`deepseek-flash`) through its OpenAI-compatible API; any compatible endpoint works via `LLM_BASE_URL` |
| [Node.js](https://nodejs.org) 24, or 22 from 22.22 on, with npm | The web client | Only to build or change `web/`; the CLI and the API do without |
| Docker | `db-init`, `refresh-companies`, `ingest`, `analyze`, `compare`, `serve` | `snapshot` and `eval` run without the database; so do the tools of `mcp` that read live data |
| `FRED_API_KEY` (optional) | 10-year Treasury rate for the DCF | Without it, FinLens uses a fixed 4.25% rate and labels it as a fallback in the output |

Embeddings run locally with `BAAI/bge-small-en-v1.5` (384 dimensions), so no embedding API key is needed. `fastembed` downloads the model once into `~/.cache/fastembed`.

## Quality gate

The offline tests need no API key and no database:

```bash
uv sync --extra dev
uv run pytest tests/unit
```

The same steps run in CI on every push to `main` and on pull requests:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest tests/unit -v

cd web
npm ci
npm run typecheck
npm test
npm run build
```

A second CI job starts PostgreSQL with pgvector and runs `tests/integration`, without the tests that reach outside services (`test_live_providers.py`) or download the embedding model (`test_local_embeddings_pgvector.py`). Locally the same tests need the database of `docker compose up -d --wait`; they work in a database of their own, `finlens_integration_test`, and are skipped while PostgreSQL does not answer:

```bash
uv run pytest tests/integration --ignore=tests/integration/test_live_providers.py
```

## Web client

`web/` is a Vite, React and TypeScript application. During development it runs beside the API and forwards `/api` and `/health` to it:

```bash
uv run finlens serve            # the API, on http://127.0.0.1:8000
# in a second terminal
cd web && npm ci
npm run dev                     # the client, on http://localhost:5173
```

`npm run build` writes `web/dist`. `finlens serve` then serves the client itself at `http://127.0.0.1:8000`, and the dev server is not needed.

The client has five pages: the company screener at `/`, the company research page at `/companies/:ticker` (Overview, Forecasts, Filings and Reports tabs), the reports at `/reports`, one report at `/reports/:id`, and the state of the API and of the company index at `/status`. The screener searches by ticker or name, filters by coverage, sector, industry, TTM availability and all 16 numeric screening metrics (with an explicit one-click thin-base ratio outlier preset when sorting descending on ratios), and links every row to its company page. A ticker that is not the company's main one opens with a note: the SEC lists preferred shares, notes and warrants beside the shares, and market cap and multiples mean nothing for those. Searching, filtering and sorting run in the API; the address holds every choice, so a view survives a reload and can be bookmarked. While the company index is missing, the page says so, offers to build it, and allows jumping directly to any ticker via `/companies/:ticker`.

The Forecasts tab opens on the growth that the current price assumes (reverse DCF), then shows bear, base and bull side by side and the sensitivity of the base case. Growth, WACC, terminal growth and the number of years are fields: the API recalculates 300 ms after the last change, and nothing is sent while a field is outside the limits. Edits last until the page is left. A company the model does not suit gets the reason instead.

A report starts from `/reports` or from a company's Reports tab, for one ticker or a comparison of up to four. Only the Generate and Regenerate buttons call the model, and both show the cost and duration beside them. A ticker that the company index does not know is refused before anything is paid for. While a report is written, its page lists the steps as they end; it can be left, reloaded or stopped. A saved report shows how the check ended, what is left to check, how far its data reaches and whether a newer annual report is out. Its text sits beside the filing excerpts: a click on a citation opens the excerpt it names, and a citation of an excerpt that was never retrieved is marked. The Figures tab puts every figure the writer listed next to the computed one and its source; the Steps tab shows what each agent did. A report written while a data source failed says which one above its text. The report's Markdown is rendered without raw HTML, links or images.

Every finance term on a page carries a note that opens while the pointer rests on its label or the label has keyboard focus; at rest the page shows nothing extra. Labels are English and the notes are Chinese. The notes live in `web/src/glossary/`, where `terms.ts` merges the files of the single pages, one entry per term, and an entry's `calc` line must follow the formula in `src/finlens/domain`.

The client's request and response types are generated, never written by hand. After changing a route or a response model, run `npm run gen:api` in `web/`: it writes the API contract to `src/api/openapi.json` and the types to `src/api/schema.d.ts`. A unit test fails while the committed contract differs from the API, and CI fails while the types differ from the contract. TypeScript stays on 5.x because `openapi-typescript` needs its compiler API.

## Engineering standards

### Layout and dependency direction

```text
src/finlens/
├── config.py          # Typed Pydantic Settings (env loading)
├── domain/            # Pure Python only: schemas, ratios, DCF valuation, risk, balance sheet lines, stock split restatement, charts, safe_expr, verifier, attribution, tickers, screening and history queries
├── providers/         # External I/O adapters behind Protocols (SEC EDGAR, Nasdaq, yfinance, FRED)
├── storage/           # PostgreSQL + pgvector persistence (company snapshot, filings, LLMOps calls, run archive)
├── rag/               # Hybrid retrieval: pgvector + full-text search (BM25 without a database), fused with RRF
├── agents/            # LangGraph multi-agent orchestration + Verifier node
├── evals/             # Golden dataset builder, source check, 3-way ablation runner, adversarial verifier suite
├── api/               # FastAPI REST + SSE routes
├── mcp/               # MCP server: the runtime as tools for an AI agent, over stdio
└── cli/               # Typer CLI commands
```

`tests/unit/test_architecture_boundaries.py` enforces the first two rules; the third is checked in review:

- `domain/` never imports `providers`, `storage`, `rag`, `agents`, `api`, `cli`, or any network, database or LLM SDK (`httpx`, `requests`, `psycopg`, `yfinance`, `openai`, `langchain`, `langgraph`).
- `providers/` and `storage/` may import `domain/` and `config.py`, never `agents/`, `api/` or `cli/`.
- `api/`, `cli/` and `mcp/` only compose; business logic lives in `domain/` or `agents/`.

### Numeric integrity

- **Zero LLM arithmetic**: ratios, DCF valuations, sensitivity grids, volatility, VaR, drawdown, Beta and Sharpe are computed in `domain/`.
- **Explicit provenance**: every reported figure carries a `Provenance` record (`source`, `identifier`, `as_of_date`, optional `formula`) naming where that exact value came from.
- **No silent fallbacks**: a missing value is `None` with a warning, never `0.0`; a default used in place of a missing input (such as beta 1.1 in the DCF WACC) is stated in the ledger. Warnings from `domain/` reach the report's worker notes and the `snapshot` output.
- **Strict contracts**: Pydantic v2 models use `ConfigDict(extra="forbid")` and explicit units (`USD`, `USD_M`, `USD_B`, `ratio`, `pct`, `shares`, `multiple`, `days`).
- **No arithmetic in the web client**: `web/` formats the figures the API returns and computes none of its own.

### Before every commit

- The offline quality gate passes: `ruff check`, `ruff format --check`, `mypy src tests`, `pytest tests/unit`; after a change under `web/`, also `npm run typecheck`, `npm test` and `npm run build` there.
- `tests/unit/` stays deterministic and offline, using recorded fixtures in `tests/fixtures/`.
- Conventional Commits (`feat(domain): ...`, `fix(rag): ...`, `test(unit): ...`, `chore(ci): ...`).
- Never commit `.env`, API keys, or scratch artifacts.

## Status and evidence

As of 2026-12-22:

| Area | State | Evidence |
| :--- | :--- | :--- |
| CLI and REST/SSE API | Implemented | Offline unit tests; PostgreSQL integration tests; live `snapshot`, `ingest`, `analyze`, `compare` and API runs on 2026-12-15 |
| Quality gate | Passing | GitHub Actions on every push to `main`: ruff, format check, mypy, pytest, the web client's checks, and the integration tests on PostgreSQL with pgvector |
| Benchmark | Run 2026-12-22 | [`evals/results/latest_ablation.md`](../evals/results/latest_ablation.md) |
| Benchmark source check | Run 2026-12-22 | [`evals/results/source_check.md`](../evals/results/source_check.md) |
| SEC coverage | Counted 2026-12-22 | [SEC data coverage](data-coverage.md) |
| Company discovery and screening | Implemented | Local bulk import and PostgreSQL API integration tests |
| Market and report updates | Implemented | Live market import and single-company snapshot, simulated scheduled checks and PostgreSQL report refresh with replayed model responses |
| Company charts, filing browser and forecasts | Implemented | NVDA live snapshot, prices and consensus, PostgreSQL filing search, offline valuation and verification tests |
| Web UI | Company screener (with 16-metric numeric filters and thin-base outlier presets), company page (overview charts with daily zoom/keyboard inspection, DCF forecasts, the local filing browser and its reports), reports pages (start, live progress, reader with sources and figures, history) and status page | 74 Vitest unit tests; unit test of the API serving a built client; every page opened at 1440 and 390 pixels in headless Chrome on the 7,935-company index on 2026-12-22, with no error and nothing wider than the screen; the screener and the company page driven in Chromium (`ego-browser`) on live NVDA data on 2026-12-19; the forecasts of NVDA, KO, TSLA, JPM and AMZN driven in headless Chrome on live data, with every value per share equal to the API's, on 2026-12-19; six real reports started from the page and read in headless Chrome on 2026-12-22 (`KO` and its rewrite, `V` against `MA`, `JPM`, `NVDA` against `AMD` and `AVGO`, `TSLA`), all verified, in 83 to 153 seconds, indexing included, and for about $0.013 to $0.042 each at DeepSeek's peak prices, estimated from the logged token counts; a seventh stopped midway |
| MCP server and draft check | Implemented | 14 offline unit tests on the benchmark's frozen figures; stdio sessions with the installed command on 2026-12-22: a screen, saved reports and filing excerpts read from the local database, and on live `NVDA` data the snapshot (77 figures), statement history, prices, DCF cases, filing search and draft checks, which passed a correct English text, a Chinese one and a cited excerpt and reported a wrong figure, an excerpt that does not exist and an earlier year's figure whose year was not named; `POST /api/drafts/check` on live `NVDA` and `AMD` data; the verifier replayed on the 321 recorded calls of the published benchmark run with no result changed |
| Packaged release | None | Run from source |
