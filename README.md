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

FinLens is a multi-agent system that answers questions about US-listed companies: fundamentals, valuation, risk, peer comparison, and what the filings say. Language models plan the work and write the report, but they never do the arithmetic. Ratios, a 5-year DCF, and risk statistics come from deterministic Python over SEC EDGAR XBRL data, and a rule-based verifier checks every figure and citation in the report against those results before it is returned.

It is built for developers and analysts who want LLM-written analysis they can audit: each figure carries its source, identifier, date, and formula, and anything the verifier cannot confirm is flagged rather than passed through.

> [!NOTE]
> FinLens is source only: there is no packaged release, hosted demo, or web UI yet. It runs locally as a CLI and a REST/SSE API. It is an engineering project, not investment advice.

## Quick start

The offline quality gate needs no API keys and no database:

```bash
git clone https://github.com/ycl-2004/finlens.git
cd finlens
uv sync --extra dev
uv run pytest tests/unit
```

Live analysis needs credentials in `.env` and a local PostgreSQL:

```bash
cp .env.example .env        # set SEC_USER_AGENT and LLM_API_KEY
docker compose up -d        # PostgreSQL 16 + pgvector on 127.0.0.1:5433
uv run finlens db-init

uv run finlens snapshot NVDA          # SEC + market data and computed metrics, no LLM
uv run finlens ingest NVDA            # index recent 10-K / 10-Q / 8-K text for retrieval
uv run finlens analyze NVDA           # full multi-agent report with verification
uv run finlens compare NVDA AMD       # verified peer comparison, 2 to 4 tickers
uv run finlens serve                  # REST + SSE API, docs at http://127.0.0.1:8000/docs
```

### Requirements

| Requirement | Used for | Notes |
| :--- | :--- | :--- |
| Python 3.12 and [uv](https://docs.astral.sh/uv/) | Everything | `requires-python = ">=3.12,<3.13"` |
| `SEC_USER_AGENT` | All SEC calls | SEC requires an app name and a contact email, for example `FinLens you@example.com` |
| `LLM_API_KEY` | `analyze`, `compare`, `eval`, API analysis routes | Defaults to DeepSeek (`deepseek-flash`) through its OpenAI-compatible API; any compatible endpoint works via `LLM_BASE_URL` |
| Docker | `db-init`, `ingest`, `analyze`, `compare`, `serve` | `snapshot` and `eval` run without the database |
| `FRED_API_KEY` (optional) | 10-year Treasury rate for the DCF | Without it, FinLens uses a fixed 4.25% rate and labels it as a fallback in the output |

Embeddings run locally with `BAAI/bge-small-en-v1.5` (384 dimensions), so no embedding API key is needed.

## Why FinLens

- **No arithmetic by the model.** Ratios, DCF valuations, sensitivity grids, volatility, VaR, drawdown, beta, and Sharpe are computed in `src/finlens/domain/`, which a CI test keeps free of network, database, and LLM imports.
- **Every number has a source.** Each reported figure carries a provenance record: source, identifier (for SEC data, the company's CIK, XBRL tag, and period), as-of date, and formula.
- **Missing stays missing.** An absent value is `None` with a warning, never `0`. When a default stands in for a missing input, such as beta 1.1 in the WACC, the output says so.
- **Claims are checked, not trusted.** The verifier compares every numeric claim with the computed results and every citation with the retrieved filing chunks. It costs nothing to run and sends the report back for revision when something does not match.

## Features

**Fundamentals from SEC XBRL.** Five fiscal years of 10-K data, eight standalone quarters from 10-Q filings (six- and nine-month cash flows are de-accumulated, Q4 is derived from the annual figure), and trailing twelve months.

**Valuation.** A 5-year DCF with WACC built from the FRED 10-year rate and market beta, plus a 5 × 5 WACC × terminal-growth sensitivity grid. `POST /api/valuation/dcf` recalculates the grid without an LLM call, for interactive use.

**Risk.** Annualized volatility, 95% historical and parametric VaR, maximum drawdown, beta against `SPY` on date-aligned returns, and the Sharpe ratio.

**Filing search.** Recent 10-K, 10-Q, and 8-K text is split by section and indexed in PostgreSQL with both vector (HNSW) and full-text (GIN) indexes. Retrieval merges the two rankings with reciprocal rank fusion (k = 60).

**Run archive and observability.** Every analysis run, from the CLI or the API, is stored and can be listed, reopened, or replayed as a stream. Each LLM call is logged with model, token counts, latency, and estimated cost.

### CLI

| Command | What it does |
| :--- | :--- |
| `finlens db-init` | Create the database schema and indexes |
| `finlens snapshot TICKER` | Fetch SEC and market data and print the computed metrics; no LLM |
| `finlens ingest TICKER` | Download and index recent filing text |
| `finlens analyze TICKER [-q QUESTION]` | Run the multi-agent analysis with verification (`--no-verify` to skip) |
| `finlens compare T1 T2 [T3 T4]` | Verified side-by-side comparison of 2 to 4 tickers |
| `finlens serve` | Start the API on `127.0.0.1:8000` |
| `finlens eval` | Run the ablation benchmark described below |

### API

| Route | Purpose |
| :--- | :--- |
| `POST /api/analyze`, `POST /api/analyze/stream` | Single-ticker analysis; the stream variant sends each agent step as a Server-Sent Event |
| `POST /api/compare`, `POST /api/compare/stream` | Peer comparison, 2 to 4 tickers |
| `POST /api/valuation/dcf` | Recompute the DCF and sensitivity grid from given inputs |
| `GET /api/runs`, `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/stream` | List, open, and replay archived runs |
| `GET /api/llmops/metrics`, `GET /api/llmops/evals` | LLM call totals and the latest benchmark summary |
| `GET /health` | Health check |

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner]
    P --> F[Fundamentals<br/>SEC XBRL]
    P --> R[Filing search<br/>pgvector + BM25]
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
3. The verifier checks two layers. Structured claims must match the computed value within 0.5% (0.05 percentage points for percentages), with unit normalization such as USD vs USD billions. Figures in the prose must match either the verified results or the retrieved filing text, read at its table's declared scale. Citations must point to chunks that were actually retrieved.
4. On a mismatch, the report goes back to the synthesizer, up to two times. Whatever still fails is marked as unverified in the final report.

More detail: [`docs/architecture.md`](docs/architecture.md) and [`docs/adr/001-deterministic-domain.md`](docs/adr/001-deterministic-domain.md).

## Benchmark

100 ground-truth questions across 15 S&P 500 companies (`NVDA`, `AMD`, `AAPL`, `MSFT`, `GOOGL`, `META`, `AMZN`, `AVGO`, `COST`, `WMT`, `LLY`, `JNJ`, `V`, `MA`, `CRM`), answered from a frozen snapshot of SEC, `yfinance`, and FRED data. Retrieval runs in memory with the same hybrid ranking as the database. Model: `deepseek-flash`. Run on 2026-12-10.

| Mode | Numerical accuracy | Numeric hallucination | Citation ID validity | Filing keyword recall | Run success | P95 latency | Verifier repairs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `baseline`: retrieval only, no XBRL or risk tools | **5.97%** | 95.24% | 100.00% | 44.44% | 100.00% | 4,318 ms | 0 |
| `tools_parallel`: + XBRL and risk tools, parallel graph | **100.00%** | 0.08% | 100.00% | 93.33% | 100.00% | 43,984 ms | 0 |
| `full_verified`: + verifier loop | **100.00%** | 0.00% | 100.00% | 91.11% | 100.00% | 59,576 ms | **31** (97 verified, 3 flagged) |

- **By category** (`full_verified` vs `baseline`): fundamentals and TTM (40 questions) 100.00% vs 10.98%; quant risk (25) 100.00% vs 0.00%; peer comparison (20) 100.00% vs 4.35%; filing recall (15) 91.11% vs 44.44%.
- **Filing keyword recall** counts how many of each filing question's three theme keywords the report mentions. All three modes see whole retrieved chunks; `full_verified` makes more revisions because its reports quote more filing figures.
- **Adversarial verifier suite**: the verifier catches 40 of 40 injected errors with no LLM calls, in under 0.1 ms per case: 10 numeric drifts of 1% to 15%, 8 unit or scale errors, 6 sign flips, 8 figures that appear only in prose, 6 fabricated citations, and 2 empty-claim evasions. It runs offline from `src/finlens/evals/adversarial_verifier.py`.
- **Cost**: a full three-mode run takes about 15 minutes and $0.84 in `deepseek-flash` calls.
- Full report, including every failed graph run and each verifier finding behind a flag: [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md).

## SEC data coverage

How many US-listed companies can FinLens analyze from SEC data alone? FinLens's own parsers were run offline over SEC's bulk `companyfacts.zip` (published 2026-12-10) for every entry in SEC's ticker list: **10,338 tickers belonging to 7,953 companies** (some companies list several share classes).

| Coverage | Companies | Share | What FinLens gets from SEC |
| :--- | ---: | ---: | :--- |
| **Full** | 1,448 | 18.2% | A 10-K for a fiscal year ending within the last 18 months, at least 3 fiscal years, TTM revenue and net income, and all 8 core inputs: revenue, operating income, net income, operating cash flow, capex, equity, cash, total debt |
| **Partial** | 3,393 | 42.7% | Current 10-K data, but at least one core input or the TTM is missing, so some ratios or the DCF stay blank |
| **Stale** | 184 | 2.3% | 10-K data exists, but the latest fiscal year ended before 2025-06-11 |
| **None** | 2,928 | 36.8% | No 10-K financial statements FinLens can read |

- **Why Partial** (a company can miss several): no total-debt figure 2,293 (764 of them miss nothing else: FinLens cannot tell a debt-free company from debt filed under a tag it does not read, and never treats unknown debt as zero), no capex 1,498, no TTM 1,135, no operating income 1,079 (banks such as `JPM` and `BAC`, drugmakers such as `PFE`, `LLY`, `JNJ`), no revenue 1,030, no cash 999.
- **Why None**: 977 have no XBRL financial data on SEC at all (`SPY` and other funds, OTC foreign ADRs); 760 are foreign issuers reporting US GAAP on 20-F/40-F (`ASML`, `SONY`, `BABA`) and 411 report IFRS (`TSM`, `SAP`), while FinLens reads only 10-K/10-Q; 404 have US GAAP facts but no 10-K annual yet (new listings with only 10-Qs, funds filing N-CSR, foreign issuers filing 6-K); 376 carry no US GAAP figures, only filing-fee, closed-end-fund or SPAC tags.
- **Field coverage** in the latest 10-K of the 4,841 current filers (Full + Partial): equity 98.1%, net income 97.4%, operating cash flow 96.9%, cash 79.4%, revenue 78.7%, operating income 77.7%, capex 69.1%, total debt 52.6%.
- Of the 15 benchmark companies, 13 are Full; `LLY` and `JNJ` are Partial (no operating-income line; `LLY` files capex under a tag FinLens does not read).
- Market data comes from `yfinance` and is not part of this count.

## Data and privacy

FinLens has no accounts and stores everything locally. These are the outside services it calls:

| Service | When | What is sent |
| :--- | :--- | :--- |
| SEC EDGAR | `snapshot`, `ingest`, `analyze`, `compare`, dataset rebuild | Ticker lookups and filing downloads, with your `SEC_USER_AGENT`; rate-limited to 8 requests per second by default |
| Yahoo Finance via `yfinance` | Market data | Ticker symbols |
| FRED | When `FRED_API_KEY` is set | A request for the 10-year Treasury series |
| LLM provider (DeepSeek by default) | `analyze`, `compare`, `eval` | Prompts containing the question, computed figures, and retrieved filing text |

- PostgreSQL listens on `127.0.0.1:5433` only. It holds filing chunks, the run archive, and LLM call records. Call records keep model, token counts, latency, cost, and status; prompt text is not logged.
- The API has no authentication. `finlens serve` binds to `127.0.0.1` by default; do not expose it on a public interface.
- `.env` is git-ignored. The unit tests use recorded fixtures and make no network calls.

## Status

As of 2026-12-11:

| Area | State | Evidence |
| :--- | :--- | :--- |
| CLI and REST/SSE API | Implemented | Offline unit tests; live runs behind the benchmark |
| Offline quality gate | Passing | GitHub Actions on every push to `main`: ruff, format check, mypy, pytest |
| Benchmark | Run 2026-12-10 | [`evals/results/latest_ablation.md`](evals/results/latest_ablation.md) |
| SEC coverage census | Run 2026-12-10 | [SEC data coverage](#sec-data-coverage) |
| Web UI | Not started | Next item on the roadmap |
| Packaged release | None | Run from source |

## Roadmap

**Next: web UI.** A front end over the existing API: streamed analysis, the run archive and replay, and interactive DCF sliders backed by `POST /api/valuation/dcf`.

**Later: more data sources.** A live probe of the 15 benchmark companies on 2026-12-10 checked what each candidate source actually returns:

| Source | Today | What the probe found | Assessment |
| :--- | :--- | :--- | :--- |
| Earnings press releases (8-K exhibits) | Partial: only the main document of the latest 8-K is indexed | For 10 of 15 companies the latest 8-K was not an earnings release; all 15 earnings 8-Ks carry the press release as an exhibit, and `NVDA` also attaches CFO commentary | First to add: free, official, same SEC pipeline |
| Analyst consensus | Not used | `yfinance` returned target price, rating distribution, and current-quarter EPS estimate for all 15 | Easy to add; unofficial endpoint, current values only, no history |
| Earnings call transcripts | Not available | SEC does not publish transcripts; free sources are scarce | Requires a data vendor, most of them paid |
| News | Not used | 10 headlines per company, no article text | Low value; 8-K filings already serve as official company news |
| Intraday prices | Daily bars only | 1-minute bars for the last 5 trading days, 390 per day | Real-time latency not verified: the probe ran after the close |
| Foreign issuers on 20-F / 40-F | Not supported (1,171 companies) | SEC has IFRS data for `TSM`, but only through FY2024 and with no quarterly data | Needs 20-F parsing and IFRS tag mapping |
| Listings outside the US (Taiwan, Hong Kong) | Not supported | Yahoo has daily prices; SEC has nothing | Close to a separate project; not planned |

**Parser gaps found in the same probe**: capex filed as `PaymentsToAcquireOtherPropertyPlantAndEquipment` (`LLY`) is not read; companies without an `OperatingIncomeLoss` line (banks, `LLY`, `JNJ`) get no operating income; total liabilities is blank when the `Liabilities` tag is absent (`AMD`, `AMZN`, `WMT`, `LLY`); quarterly depreciation and amortization is not fetched; quarterly gross profit is not derived from revenue minus cost of revenue, as it is for annual data.

## Development

<details>
<summary>Quality gate, benchmark, and dataset commands</summary>

The same four steps run in CI on every push to `main` and on pull requests:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest tests/unit -v
```

Benchmark inputs are committed under `evals/dataset/`: a frozen data snapshot of the 15 companies (`eval_snapshot_15.json`) and the 100 golden questions (`sp500_golden_100.jsonl`).

```bash
# All three modes, 100 questions: needs LLM_API_KEY, about 15 minutes and $0.84
uv run finlens eval --modes baseline,tools_parallel,full_verified --limit 100
```

Two flags update the dataset before the run, and the full benchmark still runs afterwards:

- `--refresh-dataset` recomputes the expected answers offline from the frozen snapshot. Use it after changing a formula.
- `--rebuild-dataset` refetches live SEC and market data and rewrites both dataset files, for a new point in time.

</details>

## Engineering Standards

### Layout and dependency direction

```text
src/finlens/
├── config.py          # Typed Pydantic Settings (env loading)
├── domain/            # Pure Python only: schemas, ratios, DCF valuation, risk, safe_expr, verifier, tickers
├── providers/         # External I/O adapters behind Protocols (SEC EDGAR, yfinance, FRED)
├── storage/           # PostgreSQL + pgvector persistence (filings, LLMOps calls, run archive)
├── rag/               # Hybrid pgvector + BM25 + RRF retrieval
├── agents/            # LangGraph multi-agent orchestration + Verifier node
├── evals/             # Golden dataset builder, 3-way ablation runner, adversarial verifier suite
├── api/               # FastAPI REST + SSE routes
└── cli/               # Typer CLI commands
```

`tests/unit/test_architecture_boundaries.py` enforces:

- `domain/` never imports `providers`, `storage`, `rag`, `agents`, `api`, `cli`, or any network, database or LLM SDK (`httpx`, `requests`, `psycopg`, `yfinance`, `openai`, `langchain`, `langgraph`).
- `providers/` and `storage/` may import `domain/` and `config.py`, never `agents/` or `api/`.
- `api/` and `cli/` only compose; business logic lives in `domain/` or `agents/`.

### Numeric integrity

- **Zero LLM arithmetic**: ratios, DCF valuations, sensitivity grids, volatility, VaR, drawdown, Beta and Sharpe are computed in `domain/`.
- **Explicit provenance**: every reported figure carries a `Provenance` record (`source`, `identifier`, `as_of_date`, optional `formula`) naming where that exact value came from.
- **No silent fallbacks**: a missing value is `None` with a warning, never `0.0`; a default used in place of a missing input (such as beta 1.1 in the DCF WACC) is stated in the ledger.
- **Strict contracts**: Pydantic v2 models use `ConfigDict(extra="forbid")` and explicit units (`USD`, `USD_M`, `USD_B`, `ratio`, `pct`, `shares`, `multiple`, `days`).

### Before every commit

- The offline quality gate passes: `ruff check`, `ruff format --check`, `mypy src tests`, `pytest tests/unit`.
- `tests/unit/` stays deterministic and offline, using recorded fixtures in `tests/fixtures/`.
- Conventional Commits (`feat(domain): ...`, `fix(rag): ...`, `test(unit): ...`, `chore(ci): ...`).
- Never commit `.env`, API keys, or scratch artifacts.

## Known limitations

- **US filers only.** FinLens reads 10-K and 10-Q filings; foreign issuers on 20-F or 40-F and companies listed only outside the US are not supported. See [SEC data coverage](#sec-data-coverage) for how many companies that leaves.
- **Market data is unofficial.** Prices, beta inputs, and market cap come from `yfinance`, which wraps Yahoo Finance endpoints that can change or rate-limit without notice.
- **The verifier checks numbers and citations, not judgment.** A fully verified report can still draw a weak conclusion from correct figures.
- **Benchmark results are one run.** Model output varies, so verifier repair and flag counts change between runs.
- **The coverage census was a one-off offline run.** Its script is not part of the repository yet.

## License

No license has been chosen yet. Until a `LICENSE` file is added, the code is published for reading and evaluation, and default copyright applies.
