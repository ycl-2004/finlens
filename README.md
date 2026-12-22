<h1 align="center">FinLens</h1>

<p align="center">
  <strong>AI stock research on SEC filings, with the math done in code and the numbers checked before you read them.</strong>
</p>

<p align="center">
  <a href="https://github.com/ycl-2004/finlens/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/ycl-2004/finlens/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Web client: React 19 and TypeScript" src="https://img.shields.io/badge/web-React%2019%20%C2%B7%20TypeScript-111111?logo=react&logoColor=white">
  <img alt="Data: SEC EDGAR and XBRL" src="https://img.shields.io/badge/data-SEC%20EDGAR%20%C2%B7%20XBRL-111111">
  <img alt="Status: source only" src="https://img.shields.io/badge/status-source%20only-111111">
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a>
  ·
  <a href="#features">Features</a>
  ·
  <a href="#how-it-works">How it works</a>
  ·
  <a href="#benchmark">Benchmark</a>
  ·
  <a href="#faq">FAQ</a>
  ·
  <a href="#documentation">Documentation</a>
</p>

<p align="center">
  <img src="docs/assets/report.png" alt="A FinLens report on Tesla, marked Verified with 100% of figures and citations backed. Citation 1 is selected, and the passage of Tesla's 10-K that it refers to is open beside the text." width="900">
</p>

<p align="center">
  <sub>A report on Tesla. Click a citation, and the passage of the 10-K it refers to opens beside the text.</sub>
</p>

Ask a question about a US-listed company, such as *"How dependent is Tesla on automotive revenue?"*, and FinLens writes an equity research report with citations. Language models plan the work and write the text. The arithmetic is not left to them: financial ratios, the DCF valuation and the risk statistics are computed in Python from SEC EDGAR and market data. A rule-based verifier then compares the report's figures with those results and with the filing text, sends mistakes back for a rewrite, and flags what it still cannot confirm.

Around the reports there is a stock screener for the companies in the SEC's ticker list, a research page for each company and a DCF calculator. These three use no language model. FinLens runs on your own computer as a web app, a command line and a REST API.

> [!NOTE]
> FinLens is source only: there is no packaged release and no hosted demo. It is built for one person on one machine, and it is an engineering project, not investment advice.

## Quick start

### 1. Get a company's figures

This step needs [uv](https://docs.astral.sh/uv/), which also installs Python 3.12 if you do not have it. It needs no API key and no database.

```bash
git clone https://github.com/ycl-2004/finlens.git
cd finlens
cp .env.example .env
# The SEC asks for a contact: put your email in SEC_USER_AGENT in .env
uv run finlens snapshot NVDA
```

The command prints about 70 figures, each with the place it comes from. An excerpt from 2026-12-22:

| Metric | Value | Source |
| :--- | ---: | :--- |
| `revenue_usd` | $215.94B | `CIK0001045810:Revenues:FY2026` |
| `gross_margin_pct` | 71.07% | `computed:NVDA:gross_margin_pct:FY2026` |
| `ttm_free_cash_flow_usd` | $148.72B | `computed:NVDA:ttm_free_cash_flow_usd:TTM_FY2027Q3` |
| `beta` | 2.489 | `computed:NVDA:beta_vs_SPY:2026-12-21` |

### 2. Open the web app

This step adds Docker, for the database, and [Node.js](https://nodejs.org) 24, or 22 from 22.22 on, to build the pages.

```bash
docker compose up -d --wait               # PostgreSQL 16 + pgvector, on 127.0.0.1:5433
uv run finlens db-init
(cd web && npm ci && npm run build)
uv run finlens serve                      # http://127.0.0.1:8000
```

On its first start FinLens builds the company index that the screener searches. That is a download of about 1.7 GB and takes 9 to 12 minutes, or longer in spring, when most annual reports are new. You can already open any company by its ticker while it runs.

### 3. Write a report

Reports need a language model. Set `LLM_API_KEY` in `.env` ([DeepSeek](https://platform.deepseek.com) by default), restart `finlens serve` and start a report on the Reports page, or use the command line:

```bash
uv run finlens analyze TSLA -q "How dependent is Tesla on automotive revenue?"
uv run finlens compare NVDA AMD AVGO
```

Six reports written from the web app on 2026-12-22 took 83 to 153 seconds each and cost an estimated $0.013 to $0.042 at DeepSeek's peak prices. The first report on a company is the slowest, because FinLens downloads and indexes its latest filings first.

## Why FinLens

A language model writes a convincing paragraph about a company whether or not its numbers are right. FinLens is built so that you can check them.

- **The math is done in code.** Ratios, valuations and risk statistics come from tested Python functions, and a CI test keeps that code free of network, database and model imports. A figure that the model works out by itself has nothing behind it, so the verifier sends it back or flags it.
- **Every number has a source.** Each computed figure records where it comes from (for SEC data the company, the XBRL tag and the period), its date and its formula.
- **Missing stays missing.** A value that a company does not report is left blank with a note instead of counting as zero, and a default that stands in for a missing input is named. Only debt can be read as zero: when a balance sheet prints no debt line and no other figure of the filing shows debt.
- **Reports are checked, not trusted.** The verifier uses rules, not a second model, so it costs nothing to run and judges the same text the same way every time.

In a [benchmark](#benchmark) of 100 questions, the same model got 8% of the requested figures right with filing search alone, and all of them with FinLens's tools.

## Features

### Screen US stocks

Search 7,935 companies by ticker or name and filter them by sector, industry, data coverage and 16 financial metrics such as P/E, revenue growth, margins, ROE and debt to equity. The figures come from the companies' 10-K and 10-Q filings and are stored on your machine; market values and sectors come from Nasdaq.

<img src="docs/assets/screener.png" alt="The screener: 7,935 companies sorted by market cap, with sector, data coverage, P/E, revenue, growth, margins, ROE and debt to equity in columns." width="900">

### Research a company

Five years and eight quarters of revenue, profit and cash flow, trailing twelve months, valuation multiples, the price against SPY, and risk: volatility, beta, value at risk, drawdown, Sharpe and Sortino. Select a figure to see its source and formula. The Filings tab searches the text of the latest 10-K, 10-Q and 8-K after `finlens ingest TICKER` or a first report has indexed them.

<img src="docs/assets/company.png" alt="The company page of NVIDIA: price, market cap, revenue, P/E, EV/EBITDA and beta on top, a one-year chart against SPY with drawdown, and a table of risk figures." width="900">

### Test a valuation

A five-year discounted cash flow (DCF) model with bear, base and bull cases side by side. Change growth, the discount rate or the horizon and it recalculates. The reverse DCF turns the question around and shows the growth that today's price assumes.

<img src="docs/assets/forecasts.png" alt="The Forecasts tab of NVIDIA: the price of $141.44 assumes free cash flow growth of 28.6% a year. Below it are bear, base and bull scenarios with editable assumptions and a sensitivity table." width="900">

### Get a report you can check

Ask about one company or compare up to four. The finished report shows whether it passed the check, how recent its data is, and which figures were left unconfirmed. Beside the text you can read the excerpt behind each citation, every figure next to the computed one, and the steps each agent took. Reports are saved, can be regenerated at the same address, and export to Markdown.

<sub>All pictures were taken from the running app with live data on 2026-12-22. The interface is in English; the notes that explain finance terms on hover are in Chinese.</sub>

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

1. **Plan.** A planner agent reads the question, and three workers run in parallel. They call deterministic tools and do not ask the model for numbers.
2. **Retrieve.** Filing text is split by section and searched by meaning (vectors) and by keyword, and the two rankings are merged. This is the retrieval-augmented generation (RAG) part.
3. **Write.** The synthesizer writes the report from those results and cites filing passages by ID.
4. **Verify.** Each structured claim must match the computed value, each figure the verifier recognizes in the text must match a computed value or the filing, and each citation must point to a passage that was really retrieved. On a mismatch the report goes back, up to two times. What still fails is marked in the report.

The stack is Python 3.12, [LangGraph](https://github.com/langchain-ai/langgraph), FastAPI, Pydantic and PostgreSQL with [pgvector](https://github.com/pgvector/pgvector) behind a React and TypeScript client. Embeddings run locally. The [architecture notes](docs/architecture.md) have the details, tolerances included.

## Benchmark

100 questions about 15 large US companies, answered by `deepseek-flash` on 2026-12-22 in three setups:

| Setup | Requested figures correct | Claims without support | Reports verified |
| :--- | :---: | :---: | :---: |
| Model with filing search only | 8.45% | 11.23% | not checked |
| Plus FinLens's financial tools | 100% | 0.10% | not checked |
| Plus the verifier (the default) | **100%** (213 of 213) | **0.00%** | **99 of 100** |

Of the 99 verified reports, 82 passed at once and 17 after a rewrite. In a separate offline test the verifier caught 40 of 40 errors planted on purpose.

Two limits matter when you read these numbers. The first setup has no access to computed figures, so it shows what the tools add, not how good the model is. And the expected answers come from the same data the system reads: a [separate check](evals/results/source_check.md) against the printed filings found 916 of 920 statement figures in agreement and explains the rest.

[Method, all results and what they do not show →](docs/benchmark.md)

## Command line and API

| Command | What it does |
| :--- | :--- |
| `finlens snapshot TICKER` | Print the computed figures and the DCF; no model, no database |
| `finlens serve` | Start the web app and the API, with a daily market update |
| `finlens analyze TICKER [-q QUESTION]` | Write a report on one company and verify it; `--no-verify` skips the check |
| `finlens compare T1 T2 [T3 T4]` | The same for a comparison of 2 to 4 companies |
| `finlens ingest TICKER` | Index a company's recent filings ahead of its first report |
| `finlens refresh-companies` | Update the company index without the server |
| `finlens db-init` | Create or update the database schema |
| `finlens eval` | Run the benchmark: about 20 minutes and $1.50 of model usage, or $3 in DeepSeek's peak hours |
| `finlens check-sources` | Compare the benchmark data with the printed filings and rewrite `evals/results/source_check.md` |
| `finlens openapi FILE` | Write the API contract as OpenAPI JSON |
| `finlens mcp` | Serve the figures, the filing search and the draft check to an AI agent over MCP; no model call |

Put `uv run` in front of each command and run it from the repository root. What the web app shows is also available over REST, with live progress as Server-Sent Events:

```bash
# Technology companies with a P/E below 20 and a gross margin above 60%
curl "http://127.0.0.1:8000/api/companies?sector=Technology&filter=pe_ratio:lt:20&filter=gross_margin_pct:gt:60"

# Statements, prices, metrics and DCF cases of one company
curl -X POST "http://127.0.0.1:8000/api/companies/NVDA/snapshot"
```

The [API reference](docs/api.md) covers every route; the running server has interactive documentation at `/docs`.

### Use it from an AI agent

`finlens mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server: an agent such as Claude Code starts it and calls its ten tools to look up a company's figures, statement history, prices and DCF, to screen the company index, to search filings and to read saved reports. No tool calls a language model, so none costs anything. Register it once, with the path of this repository:

```bash
claude mcp add --transport stdio finlens -- uv run --directory /path/to/finlens finlens mcp
```

The tool `verify_draft` checks a text the agent wrote itself: every dollar amount, percentage and multiple has to equal a figure FinLens computed for that company, and every cited filing excerpt has to exist. The same check is `POST /api/drafts/check` for a program that speaks HTTP instead. [Tools, results and limits →](docs/api.md#mcp-server)

## Data and privacy

FinLens has no accounts. Reports, filings and the company index stay in a PostgreSQL database that listens only on your machine. It calls these outside services:

| Service | Used for | What is sent |
| :--- | :--- | :--- |
| SEC EDGAR | Financial statements and filing text | Ticker lookups and downloads, with your `SEC_USER_AGENT` |
| Yahoo Finance (`yfinance`) | Prices, quotes, analyst estimates | Ticker symbols |
| Nasdaq | Sectors, industries, market values | One bulk request per market update; ticker symbols in `check-sources` |
| FRED | 10-year Treasury yield, only with a `FRED_API_KEY`; a fixed, labeled 4.25% otherwise | A request for that series |
| Your model provider | Reports and the benchmark | Your question, computed figures and filing excerpts |
| Hugging Face | One download of the local embedding model | A file request |
| US Treasury | `check-sources` only | A request for the year's yields |
| Embedding API | Only with `EMBEDDING_PROVIDER=openai` | Filing text and search queries |

Keep `finlens serve` on its default address, `127.0.0.1`: the API has no login. Your keys stay in `.env`, which git ignores, and the text of prompts is not logged.

## FAQ

<details>
<summary><strong>Which companies are covered?</strong></summary>

Companies that file 10-K and 10-Q reports with the SEC. Of the 7,935 companies in the SEC's ticker list, 2,493 have every input FinLens needs, 2,341 have most of them, and 181 have only old annual figures. The other 2,920 have no annual statements it can read: funds, new listings, and foreign companies such as `TSM` or `ASML` that file other forms. [Coverage in detail →](docs/data-coverage.md)

</details>

<details>
<summary><strong>Can I use OpenAI or a local model instead of DeepSeek?</strong></summary>

Set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_FAST_MODEL` and `LLM_STRONG_MODEL` in `.env` to an API that is compatible with OpenAI's and supports JSON output. All published results use DeepSeek; other providers have not been tested. Some models may refuse the parameters FinLens sends, and the cost shown for a model without a price in the code is a rough guess.

</details>

<details>
<summary><strong>Does "Verified" mean the report is right?</strong></summary>

No. It means that each figure the verifier recognizes equals a computed figure of that company or one printed in the retrieved filings, and that each citation points to a passage that was really retrieved. It does not check that the figure is the right metric for the sentence, that the passage supports the sentence, or that the conclusion is sound. The [known limitations](docs/limitations.md) say what is checked and what is not.

</details>

<details>
<summary><strong>Why is the DCF value so far below the price?</strong></summary>

The model is simple and cautious. Its automatic case caps growth at 18% a year and keeps the discount rate between 7% and 14.5%, so large companies often come out well below their price. Read it as a way to test assumptions, and use the reverse DCF to see what the price assumes.

</details>

<details>
<summary><strong>Which language are the reports in?</strong></summary>

English, whatever language you ask in, because the verifier reads English text.

</details>

## Documentation

| Document | Contents |
| :--- | :--- |
| [Architecture](docs/architecture.md) | Layers, report workflow, verification rules, market updates |
| [API reference](docs/api.md) | Routes, screening queries, forecasting, the draft check, the MCP server, refresh and retention |
| [Benchmark](docs/benchmark.md) | Method, results, source check, how to run it |
| [Data coverage](docs/data-coverage.md) | What SEC data gives for which companies, candidate sources |
| [Known limitations](docs/limitations.md) | What is approximate, unchecked or missing |
| [Development](docs/development.md) | Tests, web client, engineering standards, status and evidence |
| [ADR 001](docs/adr/001-deterministic-domain.md) | Why the financial code is kept free of I/O and models |

## Project layout

```text
src/finlens/
├── domain/       # Ratios, DCF, risk, verifier: pure Python, no I/O, no model
├── providers/    # SEC EDGAR, Nasdaq, Yahoo Finance, FRED
├── storage/      # PostgreSQL + pgvector
├── rag/          # Filing search
├── agents/       # LangGraph workflow, report runs, market updates
├── evals/        # Benchmark, source check, planted-error tests
├── api/          # FastAPI
├── mcp/          # MCP server for AI agents
└── cli/          # Command line
web/              # React client
tests/            # Offline unit tests, PostgreSQL integration tests
evals/            # Benchmark questions, frozen data and results
```

To work on the code, start with the [development guide](docs/development.md). The unit tests run offline:

```bash
uv sync --extra dev
uv run pytest tests/unit
```

## Roadmap

All planned pages of the web app are in place. The next step is using it for real research, which will decide what changes. Two areas are deferred and not implemented:

- **Accounts and collaboration.** Identity, roles and workspaces have to come before shared watchlists, comments or investment theses.
- **Hosting for several users.** Running jobs and retry keys live in one process today. They would have to survive restarts and be shared between processes, with budgets and rate limits in front of every paid call.

## Known limitations

- **US filers only.** Foreign issuers on 20-F or 40-F and companies listed only abroad are not supported.
- **The verifier checks numbers and citations, not judgment.** Read a report's conclusions critically.
- **Prices are unofficial.** They come from Yahoo Finance through `yfinance`, which can change or limit requests without notice.
- **The DCF is simplified.** Financial companies, which include payment networks such as Visa, get none, and neither do companies with negative free cash flow or without debt or cash figures.
- **Screening data is a daily snapshot.** It updates while `finlens serve` is running, or with `finlens refresh-companies`.

The [full list](docs/limitations.md) explains the edge cases in debt, capex, revenue, stock splits and the text check.

## License

No license has been chosen yet. Until a `LICENSE` file is added, the code is published for reading and evaluation, and default copyright applies.
