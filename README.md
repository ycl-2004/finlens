<h1 align="center">FinLens</h1>

<p align="center">
  <strong>US equity analysis where every number is computed in Python, traced to its SEC source, and checked before the report goes out.</strong>
</p>

<p align="center">
  <a href="https://github.com/ycl-2004/finlens/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/ycl-2004/finlens/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB">
  <img alt="Status: source only" src="https://img.shields.io/badge/status-source%20only-111111">
  <img alt="Data: SEC EDGAR" src="https://img.shields.io/badge/data-SEC%20EDGAR-111111">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#benchmark">Benchmark</a> ·
  <a href="#sec-data-coverage">Data coverage</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#status">Status</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="docs/architecture.md">Architecture</a>
</p>

FinLens is a multi-agent system that answers questions about US-listed companies: fundamentals, valuation, risk, peer comparison, and what the filings say. Language models plan the work and write the report, but they never do the arithmetic. Ratios, a 5-year DCF, and risk statistics come from deterministic Python over SEC EDGAR XBRL data, and a rule-based verifier checks structured claims, recognizable figures in the text and citation IDs before returning the report.

It is built for developers and analysts who want LLM-written analysis they can audit: each figure carries its source, identifier, date, and formula, and anything the verifier cannot confirm is flagged rather than passed through.

> [!NOTE]
> FinLens is source only: there is no packaged release or hosted demo. It runs locally as a CLI, a REST/SSE API and a web client covering company screening (with 16-metric numeric filters), company overview charts, DCF forecasts, the local SEC filing browser and the reports. It is an engineering project, not investment advice.

## Quick start

The offline quality gate needs no API keys and no database:

```bash
git clone https://github.com/ycl-2004/finlens.git
cd finlens
uv sync --extra dev
uv run pytest tests/unit
```

Live analysis uses credentials in `.env` and a local PostgreSQL database. Company discovery only needs PostgreSQL and a valid `SEC_USER_AGENT` for the bulk refresh.

```bash
cp .env.example .env        # set SEC_USER_AGENT and LLM_API_KEY
docker compose up -d --wait # PostgreSQL 16 + pgvector on 127.0.0.1:5433, returns once it is healthy
uv run finlens db-init
(cd web && npm ci && npm run build)   # the web client that serve shows

uv run finlens snapshot NVDA          # SEC + market data and computed metrics, no LLM
uv run finlens ingest NVDA            # index recent 10-K / 10-Q / 8-K text for retrieval
uv run finlens analyze NVDA           # full multi-agent report with verification
uv run finlens compare NVDA AMD       # verified peer comparison, 2 to 4 tickers
uv run finlens serve                  # the web client at http://127.0.0.1:8000, API docs at /docs
```

Run the commands from the repository root. The first `serve` finds no company index and builds one, a download of about 1.7 GB that takes 9 to 12 minutes; until then the screener says so and every company page already opens by its ticker. `finlens refresh-companies` builds the same index without the server.

### Requirements

| Requirement | Used for | Notes |
| :--- | :--- | :--- |
| Python 3.12 and [uv](https://docs.astral.sh/uv/) | Everything | `requires-python = ">=3.12,<3.13"` |
| `SEC_USER_AGENT` | All SEC calls | SEC requires an app name and a contact email, for example `FinLens you@example.com` |
| `LLM_API_KEY` | `analyze`, `compare`, `eval`, API analysis routes | Defaults to DeepSeek (`deepseek-flash`) through its OpenAI-compatible API; any compatible endpoint works via `LLM_BASE_URL` |
| [Node.js](https://nodejs.org) 22.22 or newer, or 24, with npm | The web client | Only to build or change `web/`; the CLI and the API do without |
| Docker | `db-init`, `refresh-companies`, `ingest`, `analyze`, `compare`, `serve` | `snapshot` and `eval` run without the database |
| `FRED_API_KEY` (optional) | 10-year Treasury rate for the DCF | Without it, FinLens uses a fixed 4.25% rate and labels it as a fallback in the output |

Embeddings run locally with `BAAI/bge-small-en-v1.5` (384 dimensions), so no embedding API key is needed. Reports are written in English, whatever language the question is in: the verifier reads English prose.

## Why FinLens

- **No arithmetic by the model.** Ratios, DCF valuations, sensitivity grids, volatility, VaR, drawdown, beta, and Sharpe are computed in `src/finlens/domain/`, which a CI test keeps free of network, database, and LLM imports.
- **Every number has a source.** Each reported figure carries a provenance record: source, identifier (for SEC data, the company's CIK, XBRL tag, and period), as-of date, and formula.
- **Missing stays missing.** An absent value is `None` with a warning, never `0`. When a default stands in for a missing input, such as beta 1.1 in the WACC, the output says so.
- **Claims are checked, not trusted.** The verifier compares every numeric claim with the computed results and every citation with the retrieved filing chunks. It costs nothing to run and sends the report back for revision when something does not match.

## Features

**Company discovery.** Search by ticker or company name and filter by SEC coverage, sector, industry, TTM availability and 16 financial metrics. [Screening queries](#company-search-and-screening) run against a local snapshot.

**Fundamentals from SEC XBRL.** Five fiscal years of 10-K data, eight standalone quarters of 12 to 16 weeks from 10-Q filings (six- and nine-month cash flows are de-accumulated, Q4 is derived from the annual figure), and trailing twelve months. Historical rows retain their dates. If the most recent quarter predates the latest year-end, the system omits current quarterly and TTM metrics and explains the gap.

**Valuation.** Reports and snapshots share a five-year DCF. The [forecasting API](#forecasting) also supports staged growth, terminal growth or exit multiples, three scenarios and a reverse DCF, and the company page recalculates them as you change an assumption. All calculations run locally without an LLM.

**Company research.** Browse year and quarter trends, compare adjusted returns with SPY, search indexed filing text and inspect analyst targets and EPS estimates [without generating a report](#company-research-without-a-report).

**Risk.** Annualized volatility, 95% historical and parametric VaR, maximum drawdown, beta against `SPY` over the days both traded, and the Sharpe and Sortino ratios. A stock with less than about a year of prices gets no annualized return and none of the ratios built on it.

**Filing search.** Recent 10-K, 10-Q, and 8-K text is split by section and indexed in PostgreSQL with both vector (HNSW) and full-text (GIN) indexes. Retrieval merges the two rankings with reciprocal rank fusion (k = 60).

**Run archive and observability.** The CLI and API archive reports for listing, replay and Markdown export, and the web client reads them with every citation next to the excerpt it names. [Manual refresh](#refresh-and-retention) keeps the same report URL. Each LLM call is logged with model, token counts, latency, and estimated cost at DeepSeek's list prices, peak hours and cached input included.

### CLI

| Command | What it does |
| :--- | :--- |
| `finlens db-init` | Create the database schema and indexes |
| `finlens refresh-companies [--source-dir DIR]` | Build and publish the company directory, coverage and financial metrics in one transaction |
| `finlens snapshot TICKER` | Fetch SEC and market data and print the computed metrics, the DCF, and a note for each omitted metric or defaulted input; no LLM |
| `finlens ingest TICKER` | Download and index recent filing text; exits 1 when nothing was stored |
| `finlens analyze TICKER [-q QUESTION]` | Run the multi-agent analysis with verification (`--no-verify` to skip) |
| `finlens compare T1 T2 [T3 T4]` | Verified side-by-side comparison of 2 to 4 distinct tickers |
| `finlens serve` | Start the API on `127.0.0.1:8000`, serve the web client if it is built, and check for daily market updates |
| `finlens openapi FILE` | Write the API contract (OpenAPI JSON) that the web client's types are generated from |
| `finlens eval` | Run the ablation benchmark described below |
| `finlens check-sources` | Compare the benchmark's frozen figures with the printed filings, Nasdaq's prices and the Treasury's yields; no LLM |

### API

| Route | Purpose |
| :--- | :--- |
| `GET /api/companies` | Search, filter, sort and page through issuers |
| `GET /api/companies/categories` | Matching issuer and ticker counts, coverage tiers, sectors, industries, metric units and availability |
| `GET /api/companies/{ticker}` | Look up any share class and inspect periods, provenance and warnings |
| `GET /api/companies/refresh/status` | Published snapshot, last check, active stage, last attempt and next scheduled check |
| `POST /api/companies/refresh` | Start or join a market update in the background |
| `POST /api/companies/{ticker}/snapshot` | Fetch financial history, prices, metrics, the DCF and default bear, base and bull cases for one ticker without a model call |
| `GET /api/companies/{ticker}/prices` | Adjusted daily closes, drawdown, SMA50 and performance relative to SPY |
| `GET /api/companies/{ticker}/filings` | Page through stored filing chunks, filter or search in PostgreSQL |
| `GET /api/companies/{ticker}/consensus` | Fetch current analyst price targets and EPS estimates on demand |
| `POST /api/analyze`, `POST /api/analyze/stream` | Single-ticker analysis; the stream variant sends Server-Sent Events: `started`, one `trace` per agent step, then `result` (the whole run) and `done`, or `error` |
| `POST /api/compare`, `POST /api/compare/stream` | Peer comparison, 2 to 4 tickers |
| `POST /api/valuation/dcf` | Recompute the DCF and sensitivity grid from given inputs |
| `POST /api/valuation/dcf/scenarios` | Compare bear, base and bull forecasts against a shared balance sheet |
| `POST /api/valuation/dcf/reverse` | Solve for constant annual FCF growth implied by a supplied price |
| `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/stream` | List, open, and replay archived runs; a replay sends the saved `trace` events, then `report`, `result` and `done` |
| `GET /api/runs/active`, `GET /api/runs/{run_id}/status` | Recover running jobs and inspect progress, completion or failure |
| `GET /api/runs/{run_id}/freshness` | Compare each company's latest annual period in the report with the local screener |
| `POST /api/runs/{run_id}/refresh` | Manually regenerate the report with the original inputs and keep only its latest successful version |
| `POST /api/runs/{run_id}/cancel` | Cancel a running analysis or refresh before saving starts |
| `GET /api/runs/{run_id}/export` | Download the saved report as Markdown |
| `GET /api/llmops/metrics`, `GET /api/llmops/evals` | LLM call totals and the latest benchmark summary |
| `GET /api/llmops/report-estimate` | What one verified report costs and how long it takes, from the latest full benchmark |
| `GET /health` | Health check |

### Company search and screening

Run `uv run finlens db-init` to initialize or update the schema, then `uv run finlens serve`. The server imports a missing snapshot on startup. The bulk importer reads the [SEC ticker directory](https://www.sec.gov/files/company_tickers.json), [SEC bulk company facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), the last four published quarters of [SEC's Financial Statement Data Sets](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets) for the balance sheets as printed, the 10-K pages of companies whose debt those leave open, and the [Nasdaq stock screener](https://www.nasdaq.com/market-activity/stocks/screener). It processes one issuer at a time and publishes the results atomically. A failed import leaves the previous snapshot readable. Until the first snapshot is ready, search returns HTTP 503. Check `GET /api/companies/refresh/status` for progress.

For an offline import, pass `--source-dir DIR` with `company_tickers.json`, `companyfacts.zip`, `nasdaq.json` (the stock screener JSON response) and the data sets under their SEC names (`2026q3.zip`). An offline import reads no filings, so the debt that the data sets leave open comes from standard tags. `as_of_date` is the UTC collection date taken from the modification time of `nasdaq.json`. Preserve it when copying files. Nasdaq does not supply an exchange timestamp in this export. Each issuer's `latest_fy_end` and metric periods are separate from the collection date.

```http
GET /api/companies?q=apple&limit=10
GET /api/companies?q=brk.b
GET /api/companies/categories?sector=Technology&coverage=full&coverage=partial
GET /api/companies?industry=Semiconductors&ttm_available=true
GET /api/companies?filter=pe_ratio:lt:20&filter=gross_margin_pct:gt:60&sort_by=pe_ratio&order=asc
GET /api/companies/GOOG
GET /api/runs?ticker=AMD&mode=peer_compare&verification_status=verified&offset=0&limit=20
```

- Each CIK appears once. The first symbol in the SEC directory is `ticker`, the key used for Nasdaq classification and market cap. `tickers` includes every listed class. `matched_ticker` identifies the exact or prefix match, including dotted input such as `BRK.B`. Company-name-only matches have a null `matched_ticker`.
- Both list and category endpoints accept `q`, `coverage` (full, partial, stale, none), `sector`, `industry`, `ttm_available` and repeated `filter`. Multiple values of a single category are alternatives. All other conditions must hold together. Category counts cover the full filtered set. Use `Unclassified` to select missing classifications.
- Each numeric filter uses `metric:operator:value`. Operators are `lt`, `lte`, `eq`, `gte`, `gt`. Use `metric_units` and `metric_counts` from the categories endpoint to populate controls. Monetary amounts are in USD and percentages use percentage points. `pe_ratio` and `gross_margin_pct` use the latest fiscal year. `ttm_pe_ratio` and `ttm_gross_margin_pct` use four contiguous quarters ending on or after that year-end.
- Missing metrics are null, fail numeric comparisons and sort last. Market cap must be positive. P/E also requires positive earnings. Stale and unreadable annual filings contribute no financial ratios. A company can have full SEC coverage and still lack a Nasdaq quote or industry. The detail endpoint returns `metric_details` with the period, units and source of each available number.
- The list returns `items`, `total`, `limit` (1–100, default 25), `offset` and `as_of_date`. Default relevance ranks exact ticker, ticker prefix, then case-insensitive name substring. Ties use coverage and ticker. For explicit sorting, set `sort_by` to `ticker`, `company_name` or a metric and `order` to `asc` or `desc`.
- `GET /api/runs` returns an array, newest first. Filters include an exact `ticker` anywhere in a comparison, `mode` (single_stock, peer_compare, filing_diff) and `verification_status` (verified, flagged, skipped, needs_revision, unknown). `offset` defaults to 0 and `limit` to 50 (max 500). `X-Total-Count` gives the count before pagination. `X-Run-Source` is `postgres` or `memory`. The in-process fallback only includes recent local runs.

### Company research without a report

These requests do not call an LLM or save a report. Inspect `worker_notes`, `errors` and provider `warnings` before drawing a chart.

```http
POST /api/companies/NVDA/snapshot
GET /api/companies/NVDA/prices?period=5y
GET /api/companies/NVDA/filings?filing_type=10-K&section=Item1A&q=supply%20chain&limit=10
GET /api/companies/NVDA/consensus
```

- **Statements.** Snapshots and new reports include `annual_history[ticker]` (up to five years) and `quarterly_history[ticker]` (up to eight quarters), oldest first. Each row gives the period end, filing date, fiscal labels, SEC source tags and available statement amounts. Use `cash_and_equivalents` (cash plus the short-term investments the balance sheet lists among current assets), `total_assets`, `total_liabilities`, `total_debt`, `shareholders_equity`, `operating_cash_flow`, `capex`, `free_cash_flow`, `rd_expense` and `share_based_compensation` directly in USD, and in annual rows `depreciation_and_amortization`. EPS is per share, diluted shares are counts, `_b` denotes rounded USD billions and `_pct` denotes percentage points. Missing fields are null. `is_derived_q4` identifies a reconstructed quarter. Check individual `source_tags` for derived flows even when Q4 revenue is reported directly. Existing archives retain the fields available at publication.
- **Prices.** The snapshot and report keep a one-year `price_series[ticker]`. The separate chart accepts `1mo`, `3mo`, `6mo`, `ytd`, `1y` (default), `2y`, `5y`, `10y` or `max`. Each point includes adjusted `close`, `sma50`, `drawdown_pct`, `stock_index`, `spy_index` and `excess_return_pp`. Both indices start at 100 on the first common trading day. The difference in cumulative returns is in percentage points. Unmatched benchmark dates stay null. Changing the chart window leaves risk and valuation inputs unchanged.
- **Filing text.** The endpoint reads only indexed text. Supply `filing_type` (10-K, 10-Q, 8-K), `section`, `chunk_id`, PostgreSQL English web-search query `q`, `limit` (1–100, default 20) and `offset` as needed. The result includes `items`, `total`, `indexed_total` (total chunks stored for that ticker regardless of filters), `available_filing_types`, `available_sections`, `filing_dates`, `offset` and `limit`, so a client can distinguish unindexed tickers (`indexed_total == 0`) from queries with no matches. Use `finlens ingest TICKER` to populate the index.
- **Consensus.** The [Yahoo adapter](https://ranaroussi.github.io/yfinance/reference/yfinance.analysis.html) exposes low, mean, median and high targets alongside the current quote. EPS rows cover the current and next quarter (`0q`, `+1q`) and fiscal year (`0y`, `+1y`), including analyst count, currency and methodology when supplied. `fetched_at` is collection time. Check for missing estimates and currency differences before comparison. These figures stay outside the verified ledger. The endpoint provides no historical consensus series.

### Forecasting

Use `dcf_results[ticker].inputs` from the snapshot as a complete body for `POST /api/valuation/dcf`. The automatic model uses positive TTM free cash flow. If TTM FCF is unavailable, a positive fiscal-year substitute is disclosed. Zero or negative TTM FCF stops the automatic model. Cash and debt are mandatory, including explicit zeros. Rates are decimals, cash flows and balances are USD, shares are counts and prices are USD per share.

`forecasts[ticker]` says where a forecast starts. `scenarios` is a complete body for `POST /api/valuation/dcf/scenarios`: base is the automatic model, bear has 3 percentage points less growth and 1 point more WACC, bull the opposite. When the model does not apply, `scenarios` is null and `skip` gives the reason: `financial_sector`, `missing_debt_or_cash`, `ttm_fcf_not_positive`, `no_fcf_or_shares`, `no_quote` or `no_annual_statement`. `notes` lists each default used in place of a missing input.

For a comparison, send the following illustrative JSON to `POST /api/valuation/dcf/scenarios`. Each override inherits the base financials and replaces only the supplied assumptions. The response returns the full inputs, projected cash flows, price and sensitivity table under each of `bear`, `base` and `bull`.

```json
{
  "base": {
    "ticker": "ACME", "as_of_date": "2026-12-15", "current_price": 140,
    "base_fcf": 100000000, "cash_and_equivalents": 50000000,
    "total_debt": 20000000, "diluted_shares": 10000000,
    "projection_years": 5, "fcf_growth_rate": 0.08,
    "wacc": 0.10, "terminal_growth_rate": 0.025
  },
  "bear": {"wacc": 0.12, "exit_metric": "ev_fcf", "exit_multiple": 8},
  "bull": {
    "growth_stages": [{"years": 2, "growth_rate": 0.18}, {"years": 3, "growth_rate": 0.10}],
    "exit_metric": "ev_ebitda", "exit_multiple": 12, "terminal_ebitda": 230000000
  }
}
```

With these example inputs, the implied prices are $114.59 (bear), $175.02 (base) and $231.13 (bull). Each sensitivity table contains 25 cells. A perpetual-growth table can have fewer cells when a combination would imply negative growth or growth at least as high as WACC.

Choose a constant `fcf_growth_rate` or a chronological list of `growth_stages` covering exactly `projection_years` (3–10). Each year compounds on the previous FCF. The terminal value is discounted once from the final year. Exit multiples introduce a relative valuation assumption ([terminal value methods](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/valquestions/termvalapproaches.htm)).

| Terminal method | Input | Terminal value |
| :--- | :--- | :--- |
| Perpetual growth | `terminal_growth_rate` below WACC | Final FCF × (1 + growth) / (WACC − growth) |
| EV/FCF | `exit_metric: "ev_fcf"` and `exit_multiple` | Final projected FCF × multiple |
| EV/EBITDA | `exit_metric: "ev_ebitda"`, `exit_multiple` and `terminal_ebitda` | Supplied final-year EBITDA × multiple |

The growth model returns `sensitivity_grid`. Exit methods return `exit_sensitivity_grid` with WACC against 80%, 90%, 100%, 110% and 120% of the supplied multiple. Changing exit metrics requires a fresh multiple.

For `POST /api/valuation/dcf/reverse`, use the base object with a positive `current_price`. Omit stages. The solver replaces any supplied constant growth rate and holds the terminal assumptions fixed, including terminal EBITDA for EV/EBITDA. It returns `implied_growth_rate` and `matched_price`. If no solution fits the open interval from −50% to +100% annual growth, both values are null with a warning. Invalid assumptions return HTTP 422.

### Refresh and retention

**Market data.** While `finlens serve` is running, the scheduler checks the market every day at 10:00 UTC (18:00 in Taipei). Set `MARKET_REFRESH_HOUR_UTC` to an integer from 0 through 23 to change the hour. The next startup catches up once if a check was missed. A failed scheduled update is retried after about 30 minutes. The schedule covers the company directory, classifications, market caps and screening metrics. It never generates a report.

Use `POST /api/companies/refresh` or `uv run finlens refresh-companies` for an immediate check. The API returns HTTP 202 and a `Location` to poll. An import downloads about 1.7 GB into temporary storage, reads from the filings themselves the 10-K balance sheets that the data sets cannot settle (639 companies in under 3 minutes on 2026-12-15), and publishes one snapshot in PostgreSQL. If both directories match, the SEC confirms its archive is unchanged and the index was computed by the installed code, only `checked_at` advances. A change to the code in `domain/` or in the SEC parsers, comments aside, makes the next check recompute the index, and `finlens serve` runs that check at startup. The snapshot's `as_of_date` remains the collection date. In spring most 10-Ks are newer than the latest data set, so reading the filings can take up to 20 minutes (estimated from that run; running analyses share the limit of 8 requests per second). A second request in the same process joins active work. A competing process receives a `busy` outcome.

**Single company.** Call `POST /api/companies/NVDA/snapshot` to update charts and indicators from SEC, Yahoo and the configured rate source. This leaves the screener and report archive untouched. Concurrent requests for the same symbol share one fetch. Display `errors` and `worker_notes` alongside partial data. A quote outage leaves available SEC financials visible. The Yahoo adapter pauses new requests for 60 seconds after a timeout or explicit rate limit. When a valuation is available, send `dcf_results.NVDA.inputs` to `POST /api/valuation/dcf` for local recalculation.

**Reports.** New analysis and manual regeneration can incur model charges. Use this sequence for report pages.

1. Start a new analysis with `POST /api/analyze?background=true` or `POST /api/compare?background=true`. Both default to waiting for a result. A background request returns HTTP 202, a `run_id` and a status URL in `Location`.
2. Subscribe to `GET /api/runs/{run_id}/stream` or poll the status URL. Streaming a running job delivers its traces from the beginning. Closing the stream leaves the job running. After a page reload, `GET /api/runs/active` returns jobs in progress. A saved report can be reopened, replayed and exported without model calls.
3. Use `GET /api/runs/{run_id}/freshness` to check `newer_annual_available` per company. A null value means one or both fiscal periods are unavailable. The comparison covers annual period ends only. The report’s latest quarter end (`reported_quarter_end`, null when the quarters stop before the latest fiscal year), last trading day and the screener collection date are shown separately. Quarterly filings, amendments and price changes require a separate data check.
4. On an explicit user request, call `POST /api/runs/{run_id}/refresh`. This runs in the background by default. Add `?background=false` to wait. It preserves ticker order, question, analysis mode and verifier setting. The prior report stays readable until publication succeeds. Cancellation, worker errors, failed verification, loss of all retrieved excerpts for any previously covered issuer or a regression in annual, quarterly or price dates preserve the previous result. Provider calls already submitted may still be billed.
5. A successful refresh replaces the report and its trace together under the same `run_id`. `created_at` is the latest successful publication, `first_created_at` records the original date and `refresh_count` counts replacements. `revision_count` counts verifier revisions within a single analysis. Starting a separate analysis creates a separate report, even for the same ticker. LLM usage records remain available for cost accounting.

For network retries, reuse the same `Idempotency-Key` header on analysis, comparison or report refresh. The API retains every retry key attached to an identical active request and returns HTTP 409 if a retained key is reused for conflicting inputs. Job progress and keys are local to one API process, with the latest attempt per report and a target of 50 recent entries. A restart clears in-progress jobs and keys. Completed reports with `archived=true` survive in PostgreSQL. A new report with `archived=false` is only available from the bounded in-memory cache. Manual refresh checks the archive first and restores a memory-only report if the database has recovered.

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner]
    P --> F[Fundamentals<br/>SEC XBRL]
    P --> R[Filing search<br/>pgvector + full-text]
    P --> K[Quant risk<br/>prices + FRED]
    F --> S[Synthesizer<br/>LLM writes report]
    R --> S
    K --> S
    S --> V{Verifier<br/>no LLM}
    V -- mismatch, up to 2 revisions --> S
    V -- verified or flagged --> O[Report]
```

1. The planner reads the question and the three workers run in parallel. The workers call deterministic tools; they do not ask the model for numbers.
2. The synthesizer writes the report from the workers' results and must cite filing chunks by ID.
3. The verifier checks two layers. Structured claims must match the computed value within 0.5% (0.05 percentage points for percentages), with unit normalization such as USD vs USD billions. Figures in the prose must match either the verified results or the retrieved filing text, read at its table's declared scale; a percentage or a multiple must be the computed one rounded to the digits it prints. A figure stated as a fall is not backed by a positive change, nor one stated as a rise by a negative change. Citations must point to chunks that were actually retrieved.
4. On a mismatch, the report goes back to the synthesizer, up to two times. Whatever still fails is marked as unverified in the final report.
5. When a data tool fails, the synthesizer is told which one, and a company with no issuer-specific metrics (even if a Treasury rate is available) makes the report flagged without a revision round: a rewrite cannot supply missing data.

More detail: [`docs/architecture.md`](docs/architecture.md) and [`docs/adr/001-deterministic-domain.md`](docs/adr/001-deterministic-domain.md).

## Benchmark

The verified workflow matched **213 of 213 requested values (100%)**. Of 100 reports, 72 passed on the first attempt, 26 passed after revisions and 2 still had findings after two revisions. The score covers requested numbers. Verification also checks the other figures and citations in each report.

On 2026-12-18, `deepseek-flash` answered 100 questions in each of three modes using the same 2026-12-15 snapshot of SEC, `yfinance` and FRED data. It covers 15 S&P 500 companies (`NVDA`, `AMD`, `AAPL`, `MSFT`, `GOOGL`, `META`, `AMZN`, `AVGO`, `COST`, `WMT`, `LLY`, `JNJ`, `V`, `MA`, `CRM`). Retrieval runs in memory with the same hybrid ranking as the database. Peer comparisons require visible answers attributed to the correct tickers.

| Mode | Numerical accuracy | Numeric hallucination | Citation ID validity | Filing keyword recall | Run success | P95 latency | Verifier repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline` with retrieval only | **8.45%** | 11.85% | 100.00% | 57.78% | 100.00% | 4,725 ms | 0 |
| `tools_parallel` with XBRL and risk tools | **99.06%** | 0.00% | 99.84% | 91.11% | 100.00% | 37,844 ms | 0 |
| `full_verified` with verification and revisions | **100.00%** | 0.00% | 100.00% | 88.89% | 100.00% | 62,532 ms | **26** (98 verified, 2 flagged) |

- **By category.** The verified workflow matched 85/85 fundamentals and TTM targets, 50/50 risk targets and 78/78 peer targets. The remaining 15 questions measure filing keyword recall. [Results for every mode](evals/results/latest_ablation.md#accuracy-breakdown-by-question-category) include the category breakdown.
- **Scoring limitation.** The scorer expects a beta as a plain ratio. A report that writes it as `0.95x` shows the right number and still scores a miss, because the suffix reads as a multiple. Both misses of `tools_parallel` are of this kind: Q071 gives the betas of `GOOGL` and `META` as `1.26x` and `1.34x`. The verified workflow lost no target that way.
- **Report review.** Neither flagged report states a wrong figure. Q043 quotes growth rates of `LLY` from a filing table whose “Percent Change” column prints them without the percent sign (46, 16, 51), which the prose check cannot match. Q075 compares `V` and `MA` correctly, and the verifier misread two of its sentences in successive drafts: “…VaR of 1.88% (CVaR 2.94%) compares with 2.12% (CVaR 3.14%) for MA”, where it read 3.14% for `V`, and “each stock's 22.63% (V) and 23.20% (MA)”. Of the 35 drafts that did not pass, 29 had unbacked prose figures, 5 a structured-claim problem and 5 a citation problem; four had more than one kind. The prose figures are the report's own (thresholds such as “above 1.1x net income”, multiples of two figures such as “roughly 1.5x the VaR”, drafting notes left in the text) or percentages from such filing tables. The structured-claim problems are nine omitted minus signs of a loss metric, one wrong EV/EBITDA and one omitted claim list. Four prose findings in three drafts came from reading a peer comparison, in Q070 and Q075; 19 of the 20 peer comparisons passed.
- **Interpretation.** Verification matches figures and citations, not the reasoning built on them: a report that calls the lower of two correct ratios the stronger one passes. The reports of this run were not read for such errors.
- **Citation ID validity** counts structured citations. All 697 structured IDs in the verified workflow matched retrieved excerpts, and no final report carried an inline citation outside its retrieval results. In `tools_parallel`, 644 of 645 matched.
- **Filing keyword recall** counts how many of each filing question's three theme keywords the report mentions. It shows whether a report covers the themes of the filing, not how well retrieval works: the benchmark retrieves from a frozen sample of 30 chunks per company, and four of those picked at random already carry 47% of the keywords. All three modes see whole retrieved chunks.
- **Adversarial verifier suite**: the verifier catches 40 of 40 injected errors with no LLM calls, in under 0.1 ms per case: 10 numeric drifts of 1% to 15%, 8 unit or scale errors, 6 sign flips, 8 figures that appear only in prose, 6 fabricated citations, and 2 empty-claim evasions. It runs offline from `src/finlens/evals/adversarial_verifier.py`.
- **Scope**: the 85 numeric questions ask for 213 values: annual revenue, net income, margins, free cash flow, ROE and debt-to-equity; revenue growth year over year and quarter over quarter; TTM revenue and gross margin; P/E, P/S and P/FCF; volatility, beta, VaR, drawdown, annualized return and the Sharpe ratio. No question asks for a DCF value, an EV multiple or the Sortino ratio. Accuracy is scored on the values FinLens can compute from the frozen data: one question also asks for the annual gross margin of `V` and `MA`, which file no cost of revenue, and those two values are not among the 213.
- **Numeric hallucination** is the share of a report's distinct structured numeric claims that neither source of evidence stands behind: the claim does not equal the computed figure it names, and the retrieved filing text does not print the figures it states. All three modes get the same audit after the run:

  | Mode | Claims | Equal the computed figure | Printed in the retrieved filings | Contradict the computed figure | In neither source |
  | :--- | :---: | :---: | :---: | :---: | :---: |
  | `baseline` | 363 | 25 | 295 | 21 | 22 |
  | `tools_parallel` | 3,837 | 3,837 | 0 | 0 | 0 |
  | `full_verified` | 3,938 | 3,938 | 0 | 0 | 0 |

  A structured claim that copies a dollar figure from the computed figures and labels it millions or billions is given the right unit before any check, in both graph modes. The filing check only establishes that the amount appears in the retrieved text. Verifying the metric and period requires additional evidence.
- **Source check**: expected answers are computed from the same snapshot the system reads, so accuracy says nothing about the snapshot itself. `finlens check-sources` compares it with the 10-K and 10-Q pages, where it finds lines by their printed label instead of their XBRL tag, and with Nasdaq's closing prices and the Treasury's 10-year yield. On 2026-12-15, 916 of 920 statement figures, 4,015 of 4,016 closing prices and the yield agreed ([`evals/results/source_check.md`](evals/results/source_check.md)). What differs:
  - Total debt of `GOOGL` and `AMZN` in two years each: the balance sheet folds the part due within a year into accrued liabilities, and the snapshot includes it.
  - One `SPY` close, by 0.2%. Nasdaq's figure is the odd one: the fund's own net asset value that day was $708.53, against $708.72 in the snapshot and $710.14 at Nasdaq.
  - The share count behind Yahoo's market cap: `LLY` is 50 million shares (5%) below the count on its 10-Q cover, probably the shares in its employee benefit trust, and `V` is 4% above the plain sum of its share classes, which convert at different rates.
  - Not covered: the filing excerpts, and the dividend adjustment of prices other than `SPY`. The four dividends implied by the `SPY` prices add up to the $7.58 per unit in its annual report.
- **Run success** means a report was produced and no data tool failed.
- **Time and cost.** At concurrency 8, all 300 runs took 12 minutes 49 seconds. The project estimates $0.87 in model usage ($0.06, $0.34 and $0.47 respectively) from token counts and its configured pricing table.
- Full report, including every failed graph run and each verifier finding behind a flag: [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md).

## SEC data coverage

How many US-listed companies can FinLens analyze from SEC data alone? The company index of 2026-12-22 runs FinLens's own parsers over SEC's bulk `companyfacts.zip` (published 2026-12-19), statement data sets and 10-K pages for the companies in SEC's ticker list: **10,314 tickers belonging to 7,935 companies** (some companies list several share classes).

| Coverage | Companies | Share | What FinLens gets from SEC |
| :--- | ---: | ---: | :--- |
| **Full** | 2,493 | 31.4% | A 10-K for a fiscal year ending within the last 18 months, at least 3 fiscal years, TTM revenue and net income, and all 8 core inputs: revenue, operating income, net income, operating cash flow, capex, equity, cash, total debt |
| **Partial** | 2,341 | 29.5% | Current 10-K data, but at least one core input or the TTM is missing, so some ratios or the DCF stay blank |
| **Stale** | 181 | 2.3% | 10-K data exists, but the latest fiscal year ended before 2025-06-22 |
| **None** | 2,920 | 36.8% | No 10-K financial statements FinLens can read |

- **Why Partial** (a company can miss several): no capex 1,402, no TTM 1,236, no operating income 1,076 (banks such as `JPM` and `BAC`, drugmakers such as `PFE`, `LLY`, `JNJ`), no revenue 1,021, no cash 416, fewer than 3 years 350, no operating cash flow 149, no net income 125, no equity 93, no total debt 23.
- **Why None**: 977 have no XBRL financial data on SEC at all (`SPY` and other funds, OTC foreign ADRs); 757 are foreign issuers reporting US GAAP on 20-F/40-F (`ASML`, `SONY`, `BABA`) and 410 report IFRS (`TSM`, `SAP`), while FinLens reads only 10-K/10-Q; 410 have US GAAP facts but no 10-K annual yet (new listings with only 10-Qs, funds filing N-CSR, foreign issuers filing 6-K); 366 carry no US GAAP figures, only filing-fee, closed-end-fund or SPAC tags.
- **Field coverage** in the latest 10-K of the 4,834 current filers (Full + Partial): total debt 99.5%, equity 98.1%, net income 97.4%, operating cash flow 96.9%, cash 91.4%, revenue 78.9%, operating income 77.7%, capex 71.0%. Total debt is zero at 1,001 companies with positive equity: their balance sheet prints no debt line.
- Of the 15 benchmark companies, 13 are Full; `LLY` and `JNJ` are Partial (no operating-income line).
- Every import recalculates coverage. Query `/api/companies/categories` for the installed index.

## Data and privacy

FinLens has no accounts and stores everything locally. These are the outside services it calls:

| Service | When | What is sent |
| :--- | :--- | :--- |
| SEC EDGAR | Scheduled or manual market updates, single-company snapshots, filing indexing, analysis, report refresh, dataset rebuild and source check | Ticker lookups and filing downloads, with your `SEC_USER_AGENT`; rate-limited to 8 requests per second by default |
| Nasdaq | Scheduled or manual market updates; source check | One bulk stock screener request for sectors, industries and market caps; daily closing prices of the 15 benchmark companies and `SPY` |
| US Treasury | Source check | One request for the year's daily yields |
| Yahoo Finance via `yfinance` | Market data, price charts and on-demand analyst estimates | Ticker symbols |
| FRED | When `FRED_API_KEY` is set | A request for the 10-year Treasury series |
| LLM provider (DeepSeek by default) | Analysis, comparison, manual report refresh and evaluations | Prompts containing the question, computed figures, and retrieved filing text |
| Hugging Face | First use of the local embedding model (`EMBEDDING_PROVIDER=local`, the default) | A one-time download of `BAAI/bge-small-en-v1.5` by `fastembed` into `~/.cache/fastembed`; embedding then runs on your machine |
| Embedding API | Only with `EMBEDDING_PROVIDER=openai` | Filing text chunks and search queries, to `EMBEDDING_BASE_URL` |

- PostgreSQL listens on `127.0.0.1:5433` only. It holds the company snapshot, filing chunks, the run archive, and LLM call records. Call records keep model, token counts, latency, cost, and status; prompt text is not logged.
- The API has no authentication. `finlens serve` binds to `127.0.0.1` by default; do not expose it on a public interface. It answers only requests addressed to `localhost`, `127.0.0.1`, `[::1]` or the `--host` it was started with, and refuses a `POST` from a browser origin other than itself and the local dev ports 5173 and 3000, so a page on another site cannot call it, even through a domain pointed at this machine.
- `.env` is git-ignored. The unit tests use recorded fixtures and make no network calls.

## Status

As of 2026-12-22:

| Area | State | Evidence |
| :--- | :--- | :--- |
| CLI and REST/SSE API | Implemented | Offline unit tests; PostgreSQL integration tests; live `snapshot`, `ingest`, `analyze`, `compare` and API runs on 2026-12-15 |
| Offline quality gate | Passing | GitHub Actions on every push to `main`: ruff, format check, mypy, pytest |
| Benchmark | Run 2026-12-18 | [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md) |
| Benchmark source check | Run 2026-12-15 | [`evals/results/source_check.md`](evals/results/source_check.md) |
| SEC coverage | Counted 2026-12-22 | [SEC data coverage](#sec-data-coverage) |
| Company discovery and screening | Implemented | Local bulk import and PostgreSQL API integration tests |
| Market and report updates | Implemented | Live market import and single-company snapshot, simulated scheduled checks and PostgreSQL report refresh with replayed model responses |
| Company charts, filing browser and forecasts | Implemented | NVDA live snapshot, prices and consensus, PostgreSQL filing search, offline valuation and verification tests |
| Web UI | Company screener (with 16-metric numeric filters and thin-base outlier presets), company page (overview charts with daily zoom/keyboard inspection, DCF forecasts, the local filing browser and its reports), reports pages (start, live progress, reader with sources and figures, history) and status page | 61 Vitest unit tests; unit test of the API serving a built client; driven in Chromium (`ego-browser`) against the local 7,938-company index, live NVDA snapshot/prices/consensus and 349 indexed NVDA filing excerpts on 2026-12-19; the forecasts of NVDA, KO, TSLA, JPM and AMZN driven in headless Chrome on live data, with every value per share equal to the API's, on 2026-12-19; six real reports started from the page and read in headless Chrome on 2026-12-22 (`KO` and its rewrite, `V` against `MA`, `JPM`, `NVDA` against `AMD` and `AVGO`, `TSLA`), all verified, in 83 to 153 seconds and for $0.005 to $0.012 each, indexing included; a seventh stopped midway |
| Packaged release | None | Run from source |

## Roadmap

**Web UI.** `web/` holds all planned pages: the screener, the company page, the reports and the status page. Next: a few days of use on real research, which decides what changes.

**Benchmark run on the current rules.** The published run of 2026-12-18 was checked and scored by earlier rules. They misread a figure in front of a bracket in a peer comparison, did not know `deficit` as a word for a negative amount, and scored a beta written as `1.34x` as a miss. Replaying the recorded reports on the current code turns three correct drafts from sent back to passed, among them the last draft of Q075, and gives `tools_parallel` 213 of 213 values. A new run (about $0.90 of model usage) replaces the published numbers.

**Deferred collaboration and hosting work.** FinLens runs locally for a single user. Neither of the following areas is implemented.

- **Accounts and collaboration.** Define identity, roles, permissions and workspace boundaries before adding shared watchlists, report comments, investment theses and versioned valuation assumptions. A user should only see and edit research allowed by their workspace membership.
- **Shared job execution and cost controls.** Persist task status and retry keys across restarts and processes, coordinate cancellation and recovery, and enforce user and workspace budgets, rate limits and concurrency limits before submitting paid calls. Current jobs and keys remain in one process.

**Later: more data sources.** A live probe of the 15 benchmark companies on 2026-12-10 checked what each candidate source actually returns:

| Source | Today | What the probe found | Assessment |
| :--- | :--- | :--- | :--- |
| Earnings press releases (8-K exhibits) | Partial: only the main document of the latest 8-K is indexed | For 10 of 15 companies the latest 8-K was not an earnings release; all 15 earnings 8-Ks carry the press release as an exhibit, and `NVDA` also attaches CFO commentary | First to add: free, official, same SEC pipeline |
| Earnings call transcripts | Not available | SEC does not publish transcripts; free sources are scarce | Requires a data vendor, most of them paid |
| News | Not used | 10 headlines per company, no article text | Low value; 8-K filings already serve as official company news |
| Intraday prices | Daily bars only | 1-minute bars for the last 5 trading days, 390 per day | Real-time latency not verified: the probe ran after the close |
| Foreign issuers on 20-F / 40-F | Not supported (1,167 companies) | SEC has IFRS data for `TSM`, but only through FY2024 and with no quarterly data | Needs 20-F parsing and IFRS tag mapping |
| Listings outside the US (Taiwan, Hong Kong) | Not supported | Yahoo has daily prices; SEC has nothing | Close to a separate project; not planned |

**Parser gaps found in the same probe**: companies without an `OperatingIncomeLoss` line (banks, `LLY`, `JNJ`) get no operating income; total liabilities is blank when the `Liabilities` tag is absent (`AMD`, `AMZN`, `WMT`, `LLY`).

## Development

<details>
<summary>Quality gate, benchmark, and dataset commands</summary>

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

Benchmark inputs are committed under `evals/dataset/`: a frozen data snapshot of the 15 companies (`eval_snapshot_15.json`) and the 100 golden questions (`sp500_golden_100.jsonl`).

```bash
# All three modes over 100 questions require LLM_API_KEY. Allow about 20 minutes and $1.10.
uv run finlens eval --modes baseline,tools_parallel,full_verified --limit 100
```

Only a run of all three modes over every question replaces `evals/results/latest_ablation.*`. A run with fewer modes or a lower `--limit` is written to `partial_ablation.*` beside it, which git ignores.

Two flags update the dataset before the run, and the full benchmark still runs afterwards:

- `--refresh-dataset` recomputes the expected answers offline from the frozen snapshot. Use it after changing a formula.
- `--rebuild-dataset` refetches live SEC and market data and rewrites both dataset files, for a new point in time. It stops and keeps the old files if a price history comes back empty. Run `finlens check-sources` afterwards (about 2 minutes, free).

</details>

### Web client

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

## Engineering Standards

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
└── cli/               # Typer CLI commands
```

`tests/unit/test_architecture_boundaries.py` enforces the first two rules; the third is checked in review:

- `domain/` never imports `providers`, `storage`, `rag`, `agents`, `api`, `cli`, or any network, database or LLM SDK (`httpx`, `requests`, `psycopg`, `yfinance`, `openai`, `langchain`, `langgraph`).
- `providers/` and `storage/` may import `domain/` and `config.py`, never `agents/`, `api/` or `cli/`.
- `api/` and `cli/` only compose; business logic lives in `domain/` or `agents/`.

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

## Known limitations

- **US filers only.** FinLens reads 10-K and 10-Q filings; foreign issuers on 20-F or 40-F and companies listed only outside the US are not supported. See [SEC data coverage](#sec-data-coverage) for how many companies that leaves.
- **A company that moved to a new SEC registrant starts over.** After a holding-company reorganization, SEC files new reports under a new number and leaves the history under the old one, which FinLens does not follow. `XOM` (ExxonMobil Holdings Corp) has no 10-K under its number as of 2026-12-22, so it is listed without financials and its report can cite the latest 10-Q and 8-K only.
- **Live report market data is unofficial.** Prices, beta inputs, and market cap come from `yfinance`, which wraps Yahoo Finance endpoints that can change or rate-limit without notice.
- **The verifier checks numbers and citations, not judgment.** A fully verified report can still draw a weak conclusion from correct figures, or rank companies wrongly: a comparison of 2026-12-22 says that `NVDA` leads on every margin line, next to the correct FCF margins of 41.11% for `NVDA` and 42.50% for `AVGO`.
- **The prose check reads dollar amounts, percentages (`%` or the word percent) and multiples (`x` or `×`).** A bare ratio in a sentence, such as a beta, is checked only when the report also lists it as a structured claim. A dollar figure must be within 1% of the verified value, so `$3.0 trillion` for $3.04 trillion is reported as unbacked. A percentage or multiple must round to the digits it prints (`0.24x` for 0.2438, `18%` for 17.79%): `61.24%` does not pass for 61.27%. A 95% or 99% figure is exempt only as a confidence level, in a sentence or table row about tail risk (“95% one-day historical VaR”, “1-day CVaR, 95%”), and so is “the worst 5% of days”. One with a single significant digit (`6%`, `1x`) fits too many figures and has to come within 1% of the value, or 0.1 percentage points; two decimals are enough again (`0.09x` for 0.091). A ratio of one amount to another may be written in percent (“73.49% of net income” for an FCF-to-net-income ratio of 0.7349). What a report derives itself is reported as unbacked: a threshold (“margins above 20%”), a multiple of two figures (“earnings grew roughly 2.7x faster”) and a coarser rounding (`0.1x`). So is a percentage or a price quoted from a filing table whose column prints it without the sign. A negative figure given as a magnitude needs a direction word the check knows (“below”, “loss”, “decline”, “shortfall”, “outflow”, “deficit” and their like). A difference given in percentage points is not checked unless the report lists it.
- **A peer comparison is checked company by company, by ticker.** Each figure is checked against the company that its clause, heading or table label names. A company name without its ticker (“Visa” for `V`) is not recognized, and a figure assigned to no company must hold for every company compared. Where a sentence can be read two ways, a figure may be backed by either company: after a contrast that names none (“71.07% versus 49.52%”, which can also set two figures of one company side by side), in the clauses right after a named contrast or a verb such as “exceeds”, and in a list closed by “respectively”. A bracket is read for the company named right after it (“2.12% (CVaR 3.14%) for MA”), and a ticker alone in a bracket owns the figure before it (“22.63% (V)”). The reading follows the structure of a sentence, not its meaning: a company named in passing (“for GOOGL, the deficit to META is …”, “GOOGL is roughly twice META's size at $402.84B”) becomes the subject of what follows. The figures of such a report are right and it is sent back all the same; a rewrite usually passes, and a report misread on its last revision ends flagged. The check establishes the company, not the metric or the period: a figure passes when it equals any verified figure of that company, so a swapped pair goes unnoticed when each number happens to equal another metric of the wrong company.
- **Only the latest annual debt is reconciled with the printed balance sheet.** Earlier years and interim quarters use available standard tags. Q4 uses the fiscal year-end balance. FinLens adds up the lines that the latest 10-K prints as debt, under standard or own tags: long-term debt plus everything due within a year, commercial paper, short-term borrowings and floor plans included. Leases count only where the company's own debt line includes them. Repurchase agreements and federal funds do not count, unless the company files them under a debt tag (`CB`) or prints them inside its total of borrowings (`FRME`).
  - Of 150 companies picked at random and compared with their balance sheet by eye on 2026-12-15, 148 matched. `FRME` was higher for the reason above, and `LAC` came out 31% low because of a wording that the rules now cover. The roughly 150 larger companies whose printed total is more than 3% away from the tagged one were read as well, because a rare error does not show up in a random sample.
  - Debt inside another line is invisible unless a standard tag gives its amount. Where such a tag exists and the sheet prints no debt, the total stays blank (`GEV`, `EXPD`); 23 of the 4,834 current filers are blank.
  - A standard debt tag always counts, whatever the line is called: `UWMC` includes loans it may have to buy back from Ginnie Mae, and `KMPR` includes policyholder obligations.
  - If the filing's page cannot be fetched, or the index is built offline, the total adds up standard tags and can be off: `TSLA` comes out 21% too low that way.
- **Capex stays blank when standard tags do not give all of it.** A tag for one kind of purchase, such as machinery or capital improvements, counts only when it is the company's only one; at property companies capital improvements never do, because they leave out the buildings bought. Companies that file capex under a tag of their own (`COP`, `PSX`, `D`) or net of sales (`CFG`, `MTB`) stay blank.
- **A year split by a bankruptcy is read wrong.** `WW` and `XBP` left bankruptcy in 2025 and reported a new opening balance sheet at that date. FinLens takes that date for the year end: equity and debt are those of mid-2025, and the year's revenue, profit and cash flow stay blank.
- **Revenue can be off when a company tags it twice.** Some companies file both `Revenues` and revenue from customer contracts, which leaves out premiums, interest, rent and membership fees. FinLens takes the figure that adds up with the costs and profit of the newest fiscal year, else the larger one, and reads every period by that tag. On 2026-12-15 no large error was left in the 120 cases where the income statement prints only one of the two; `PPL` (1.4%) and `D` (0.1%) are slightly high. Where the statement prints neither figure, the choice is unchecked.
- **Filings are indexed whole, with three gaps.** The cover page and the table of contents are left out, and so is anything past 1,000,000 characters of cleaned text (the longest 10-K among the 15 benchmark companies has 516,000). In a 10-Q, Part I and Part II reuse item numbers, so `Item1` holds both the financial statements and legal proceedings. A chunk is at most 320 words of whole sentences; 4.4% of chunks, mostly statement tables, are longer than the 512 tokens the embedding model reads, so their vector covers the first part only while keyword search covers all of it.
- **The first report on a company waits for indexing.** Its latest 10-K, 10-Q and 8-K come to 320 to 510 chunks at the seven large companies counted (`NVDA`, `AMD`, `KO`, `V`, `MA`, `TSLA`, `AVGO`) and to 1,028 at `JPM`, and the local embedding model handles 12 to 14 chunks per second on an Apple M4 laptop, so indexing takes about half a minute, and took 85 seconds for `JPM` on 2026-12-22. Low Power Mode is slower. `finlens ingest TICKER` does it ahead of time; later reports reuse the index until a newer filing appears. They reuse it as stored, so an index built before a change to the chunker stays until `finlens ingest TICKER` rebuilds it.
- **Benchmark results are one run.** Model output varies, so verifier repair and flag counts change between runs.
- **Split restatement relies on SEC cross-filing overlap.** `domain/splits.py` infers stock splits and stock dividends from periods that two 10-K or 10-Q filings both print, and tags the restated figures with `(split_adj:...)` in `source_tags`. EPS decides: where net income stands still, a share count counts as split only when EPS moved the opposite way, which keeps unit corrections and recounts out. Without usable EPS, only a plain split ratio counts, never a factor of 1,000.
  - Checked on 2026-12-19 against Yahoo's split history for 600 companies picked at random: of the 247 whose filings restate a share count, 205 agree on every filing date since June 2021. The rest are mostly micro-caps with several reverse splits in a row, reverse mergers, and splits that Yahoo does not list.
  - A split that took effect only days ago leaves the SEC history on the old basis until the first 10-Q or 10-K after it arrives (`derive_dcf_inputs` already uses live share counts from Yahoo).
  - A share count that a company tagged in thousands by mistake is shown as filed (`WT` for FY2021 and FY2022, `EVI` from FY2023 on).
- **Banks and insurers are recognized by Yahoo's sector alone.** When Yahoo withholds quote details, the sector is missing: such a company can then get a DCF, with a note that the check was not possible. The share count falls back to the last 10-K at the same time, also with a note, so values differ slightly from a run with full quotes (`NVDA` $93.56 instead of $95.56 a share on 2026-12-19).
- **The DCF is a simple one, and cautious.** It discounts free cash flow, which is what remains after interest, at a cost of equity (the output calls it WACC, but no cost of debt enters), and then subtracts the debt: for a company with much debt the interest counts twice and the value comes out low. Cash and debt are those of the last fiscal year end, the price is today's, and the rate rests on one year of daily beta, kept between 7% and 14.5%. Growth is at most 18% a year, so a value far below the price is common: on 2026-12-19 `KO`, `NVDA`, `AAPL`, `MSFT`, `WMT`, `INTC` and `TSLA` came out 21% to 95% below. The reverse DCF shows the growth that the price assumes.
- **Multiples use the common definitions in their short form.** Enterprise value is market cap plus debt less cash, without minority interests and preferred stock, and P/E uses net income before preferred dividends, which matters at large banks.
- **Quarter-over-quarter growth compares quarters as they are.** Some fiscal calendars have unequal ones: at `COST` three quarters have 12 weeks and the fourth has 16 or 17, so revenue seems to jump and fall. Year over year is not affected.
- **A ticker's kind is not known.** Preferred shares, notes and warrants of a company (`JPM-PC`, `GOOGN`) are looked up like its shares, and their market cap and multiples are meaningless. The company page says when a ticker is not the main one.
- **A ratio over a base close to zero is shown as computed.** Sorted by ROE on 2026-12-19, the screener starts with 20,223%, 11,530% and 4,306%, from companies whose equity is tiny beside their net income. Nothing caps or hides such values; the web screener offers a one-click transparent preset that applies visible, editable numeric filters (such as minimum revenue, minimum market cap and an editable ratio cap).
- **Screening uses a point-in-time snapshot.** The daily scheduler runs inside `finlens serve`. Nasdaq classifications and market caps are incomplete and can differ from live Yahoo Finance data used by individual reports.

## License

No license has been chosen yet. Until a `LICENSE` file is added, the code is published for reading and evaluation, and default copyright applies.
