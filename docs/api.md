# API reference

[← README](../README.md)

`uv run finlens serve` starts the API on `http://127.0.0.1:8000`. Interactive documentation is at `/docs`, and `uv run finlens openapi FILE` writes the contract as OpenAPI JSON.

- [Routes](#routes)
- [Company search and screening](api.md#company-search-and-screening)
- [Company research without a report](#company-research-without-a-report)
- [Forecasting](#forecasting)
- [Checking a draft](#checking-a-draft)
- [MCP server](#mcp-server)
- [Refresh and retention](#refresh-and-retention)
- [Access](#access)

## Routes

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
| `POST /api/drafts/check` | Check the figures and citations of a text written elsewhere, without a model call |
| `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/stream` | List, open, and replay archived runs; a replay sends the saved `trace` events, then `report`, `result` and `done` |
| `GET /api/runs/active`, `GET /api/runs/{run_id}/status` | Recover running jobs and inspect progress, completion or failure |
| `GET /api/runs/{run_id}/freshness` | Compare each company's latest annual period in the report with the local screener |
| `POST /api/runs/{run_id}/refresh` | Manually regenerate the report with the original inputs and keep only its latest successful version |
| `POST /api/runs/{run_id}/cancel` | Cancel a running analysis or refresh before saving starts |
| `GET /api/runs/{run_id}/export` | Download the saved report as Markdown |
| `GET /api/llmops/metrics`, `GET /api/llmops/evals` | LLM call totals and the latest benchmark summary |
| `GET /api/llmops/report-estimate` | What one verified report costs and how long it takes, from the latest full benchmark |
| `GET /health` | That the process answers, and what a report needs: `database_reachable`, `company_index_published`, `company_index_checked_at`, `model_key_configured`, `sec_user_agent_placeholder`. It can take about 3 seconds when the database does not answer |

## Company search and screening

Run `uv run finlens db-init` to initialize or update the schema, then `uv run finlens serve`. The server imports a missing snapshot on startup. The bulk importer reads the [SEC ticker directory](https://www.sec.gov/files/company_tickers.json), [SEC bulk company facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), the last four published quarters of [SEC's Financial Statement Data Sets](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets) for the balance sheets as printed, the 10-K pages of companies whose debt those leave open, and the [Nasdaq stock screener](https://www.nasdaq.com/market-activity/stocks/screener). It processes one issuer at a time and publishes the results atomically. An unexpected error in one company's files leaves that company without financials and the others in the index; once more than 1% of the companies have had one, the import stops. A failed import leaves the previous snapshot readable. Until the first snapshot is ready, search returns HTTP 503. Check `GET /api/companies/refresh/status` for progress.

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

## Company research without a report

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

## Forecasting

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

## Checking a draft

`POST /api/drafts/check` applies the verifier's rules to a text that FinLens did not write: an agent's answer, a note, a translation of a report. It calls no model.

```http
POST /api/drafts/check
{"draft": "NVDA FY2026 revenue was $215.94B at a gross margin of 71.07%.", "tickers": ["NVDA"]}
```

`tickers` names 1 to 4 companies and `draft` holds up to 100,000 characters. The figures are FinLens's own: the request cannot supply them. An unknown ticker returns HTTP 404, and HTTP 503 means that a data source did not answer or that the draft cites filing excerpts while the database is down.

| Field | Meaning |
| :--- | :--- |
| `status` | `backed`: every figure and citation read was matched. `unbacked`: at least one was not. `nothing_checked`: the text holds no figure the check can read and no citation. `no_data`: none of the companies has figures |
| `figures_checked`, `unbacked_figures` | The dollar amounts, percentages and multiples read in the text, and one line for each that equals no figure of its company |
| `unread_numbers` | Numbers that look like an amount or a ratio but carry no `$`, `%`, `x` or a word for them (`315.94 billion`, `2.489`, `六成`). Nothing checked them |
| `citations_checked`, `unbacked_citations` | The `[chunk_id]` citations in the text, and those that name no stored filing excerpt |
| `tickers_without_data` | Companies for which no figure could be computed |
| `data_errors` | Sources that failed, such as a missing live quote. A figure they would have backed is reported as unbacked |

- **What a figure is compared with.** The latest fiscal year, the trailing twelve months, the valuation multiples, the DCF and the risk measures of the company, as `POST /api/companies/{ticker}/snapshot` returns them, and the text of the excerpts the draft cites. The rounding rules are those of a report's prose check.
- **Earlier periods.** An amount or margin of an earlier year or quarter backs a figure only where its sentence, its table row or the header row of its table names that fiscal year (`FY2024`, `fiscal 2024`, `FY24`, `2024 财年`), and for a quarter's figure the quarter too (`Q3`, `third quarter`, `第三季度`). A company has about 300 such figures: compared with all of them at once, a wrong amount printed like `$31.4B` equalled one of them in 12% to 24% of 2,000 random cases at each of three companies.
- **Which figures.** A snapshot at most an hour old is reused, so that a text written from figures fetched a few minutes ago is not held against a quote that has moved since. A snapshot fetched without a live quote is not reused.
- **What `backed` does not say.** That a figure is the right metric or the right period for its sentence, or that the conclusion follows. [Known limitations](limitations.md) lists the chance of a wrong figure passing.

## MCP server

`uv run finlens mcp` serves the same data to an AI agent over the [Model Context Protocol](https://modelcontextprotocol.io), on stdin and stdout: the agent's client starts the command, so no port is opened and nothing runs while no agent is connected. For Claude Code:

```bash
claude mcp add --transport stdio finlens -- uv run --directory /path/to/finlens finlens mcp
```

The command reads `.env` from the directory it is started in, which `--directory` sets. It logs to stderr and calls no language model.

| Tool | Returns | Needs |
| :--- | :--- | :--- |
| `company_snapshot` | Some 70 to 80 current figures of one company, each with unit, period, source identifier, date and formula | SEC, Yahoo, FRED |
| `financial_history` | Up to 5 fiscal years or 8 quarters of statement amounts and margins with their XBRL tags; `fields` narrows the columns | SEC |
| `price_history` | Adjusted closes sampled evenly over a window, with drawdown and the return against SPY, and the day of the deepest drawdown | Yahoo |
| `value_dcf` | The base, bear and bull DCF, or one case with the caller's `wacc`, `fcf_growth_rate` or `terminal_growth_rate`; the sensitivity table and the growth today's price assumes | SEC, Yahoo, FRED |
| `screen_companies` | Rows of the company index filtered and sorted as `GET /api/companies` does, with the matches counted by sector | Database |
| `search_filings` | Passages of the latest 10-K, 10-Q and 8-K matching a query, each with its `chunk_id` | Database, SEC |
| `read_filing_excerpts` | The stored text of up to 10 excerpts by `chunk_id` | Database |
| `verify_draft` | The result of [checking a draft](#checking-a-draft) | SEC, Yahoo, FRED; the database for citations |
| `list_reports`, `read_report` | Saved reports, and one report's text with what its check found | Database |

- **Size.** For `NVDA` a snapshot is about 15 KB of JSON and five years of statements about 9 KB, against some 90 KB for the web client's snapshot of the same company.
- **One fetch per company.** The tools about one company share a snapshot for five minutes, so a snapshot, its history and its valuation cost one round of requests. `fetched_at` says when it was taken.
- **Failures.** A tool answers with an error the agent can read: an unknown ticker, an argument out of range, a data source that did not answer, or the database being down, with the commands that start it. The tools that need no database work without Docker.
- **Filing search.** The first search of a company downloads and indexes its filings, as the first report does. It needs the database: without one, every session would download them again.
- **The company index** is not updated by this command. `finlens serve` updates it daily and `finlens refresh-companies` on request.
- **Reports** are not written by any tool: that takes `finlens analyze`, `finlens compare` or the web app.

## Refresh and retention

**Market data.** While `finlens serve` is running, the scheduler checks the market every day at 10:00 UTC (18:00 in Taipei). Set `MARKET_REFRESH_HOUR_UTC` to an integer from 0 through 23 to change the hour. The next startup catches up once if a check was missed. After a failed scheduled update the scheduler waits 30 minutes, then 1, 2, 4, 8 and 16 hours, and from then on a day, until an update succeeds; a restart forgets the count and tries at once. The schedule covers the company directory, classifications, market caps and screening metrics. It never generates a report.

Use `POST /api/companies/refresh` or `uv run finlens refresh-companies` for an immediate check. The API returns HTTP 202 and a `Location` to poll. An import downloads about 1.7 GB into temporary storage, reads from the filings themselves the 10-K balance sheets that the data sets cannot settle (639 companies in under 3 minutes on 2026-12-15), and publishes one snapshot in PostgreSQL. If both directories match, the SEC confirms its archive is unchanged and the index was computed by the installed code, only `checked_at` advances. A change to the code in `domain/` or in the SEC parsers, comments aside, makes the next check recompute the index, and `finlens serve` runs that check at startup. The snapshot's `as_of_date` remains the collection date. In spring most 10-Ks are newer than the latest data set, so reading the filings can take up to 20 minutes (estimated from that run; running analyses share the limit of 8 requests per second). A second request in the same process joins active work. A competing process receives a `busy` outcome.

**Single company.** Call `POST /api/companies/NVDA/snapshot` to update charts and indicators from SEC, Yahoo and the configured rate source. An SEC request that times out, loses its connection or is answered with 429 or a 5xx status is sent up to three times, waiting as long as SEC's `Retry-After` asks, at most 30 seconds, or else 1 and then 2 seconds. This leaves the screener and report archive untouched. Concurrent requests for the same symbol share one fetch. Display `errors` and `worker_notes` alongside partial data. A quote outage leaves available SEC financials visible. The Yahoo adapter pauses new requests for 60 seconds after a timeout or explicit rate limit. When a valuation is available, send `dcf_results.NVDA.inputs` to `POST /api/valuation/dcf` for local recalculation.

**Reports.** New analysis and manual regeneration can incur model charges. Before any model call, a request that names a ticker missing from the company index is refused with HTTP 422, and one that arrives while the database is down or not initialised with HTTP 503. A report that is not ready for saving within `REPORT_TIME_LIMIT_SECONDS` (900 by default) fails with a message that says so; the command line has no such limit. When none of the companies has any data, the writer model is not called and the report is saved as flagged, with the failing sources named. Use this sequence for report pages.

1. Start a new analysis with `POST /api/analyze?background=true` or `POST /api/compare?background=true`. Both default to waiting for a result. A background request returns HTTP 202, a `run_id` and a status URL in `Location`.
2. Subscribe to `GET /api/runs/{run_id}/stream` or poll the status URL. Streaming a running job delivers its traces from the beginning. Closing the stream leaves the job running. After a page reload, `GET /api/runs/active` returns jobs in progress. A saved report can be reopened, replayed and exported without model calls.
3. Use `GET /api/runs/{run_id}/freshness` to check `newer_annual_available` per company. A null value means one or both fiscal periods are unavailable. The comparison covers annual period ends only. The report’s latest quarter end (`reported_quarter_end`, null when the quarters stop before the latest fiscal year), last trading day and the screener collection date are shown separately. Quarterly filings, amendments and price changes require a separate data check.
4. On an explicit user request, call `POST /api/runs/{run_id}/refresh`. This runs in the background by default. Add `?background=false` to wait. It preserves ticker order, question, analysis mode and verifier setting. The prior report stays readable until publication succeeds. Cancellation, worker errors, failed verification, loss of all retrieved excerpts for any previously covered issuer or a regression in annual, quarterly or price dates preserve the previous result. Provider calls already submitted may still be billed.
5. A successful refresh replaces the report and its trace together under the same `run_id`. `created_at` is the latest successful publication, `first_created_at` records the original date and `refresh_count` counts replacements. `revision_count` counts verifier revisions within a single analysis. Starting a separate analysis creates a separate report, even for the same ticker. LLM usage records remain available for cost accounting.

For network retries, reuse the same `Idempotency-Key` header on analysis, comparison or report refresh. The API retains every retry key attached to an identical active request and returns HTTP 409 if a retained key is reused for conflicting inputs. Job progress and keys are local to one API process, with the latest attempt per report and a target of 50 recent entries. A restart clears in-progress jobs and keys. Completed reports with `archived=true` survive in PostgreSQL. A new report with `archived=false` is only available from the bounded in-memory cache. Manual refresh checks the archive first and restores a memory-only report if the database has recovered.

## Access

The API has no authentication. `finlens serve` binds to `127.0.0.1` by default; do not expose it on a public interface. It answers only requests addressed to `localhost`, `127.0.0.1`, `[::1]` or the `--host` it was started with, and refuses a `POST` from a browser origin other than itself and the local dev ports 5173 and 3000, so a page on another site cannot call it, even through a domain pointed at this machine.
