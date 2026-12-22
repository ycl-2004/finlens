"""FinLens CLI: snapshots, filing ingestion, agent analysis, evals, the API server, and DB setup."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Annotated, Any

import httpx
import psycopg
import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from finlens.config import configure_logging, get_settings
from finlens.domain.history import ReportRequest
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.tickers import canonical_ticker
from finlens.domain.valuation import (
    compute_dcf_valuation,
    compute_valuation_multiples,
    derive_dcf_inputs,
)
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.storage.db import DatabaseManager

app = typer.Typer(
    name="finlens",
    help="FinLens — Verifiable US Equity Financial Analysis CLI.",
    no_args_is_help=True,
)
console = Console()
logger = logging.getLogger(__name__)


@app.command("db-init")
def db_init() -> None:
    """Initialize PostgreSQL + pgvector extensions and FinLens tables."""
    settings = get_settings()
    db = DatabaseManager(settings.database_url, embedding_dim=settings.embedding_dim)
    db.init_schema()
    console.print(f"[green]Initialized FinLens schema at[/green] {db.redacted_url}")


@app.command("refresh-companies")
def refresh_companies(
    source_dir: Annotated[
        Path | None,
        typer.Option(
            file_okay=False,
            exists=True,
            help="Reuse companyfacts.zip, company_tickers.json, nasdaq.json and SEC's statement "
            "data sets (2026q3.zip, ...) in this directory.",
        ),
    ] = None,
) -> None:
    """Rebuild the local stock screener from bulk files without analysis or LLM calls."""
    from finlens.agents.catalog import refresh_catalog
    from finlens.domain.screener import CompanyFilters
    from finlens.storage.company_repo import CompanyRepository

    settings = get_settings()
    repository = CompanyRepository(DatabaseManager(settings.database_url))
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    result = refresh_catalog(repository, sec, source_dir=source_dir, progress=console.print)
    if result == "busy":
        console.print("Another company refresh is already running.")
        raise typer.Exit(code=1)
    counts = repository.categories(CompanyFilters())
    console.print(
        f"{result.capitalize()} {counts.total:,} companies and {counts.ticker_count:,} tickers."
    )


def _run_live(job: Coroutine[Any, Any, None], ticker: str) -> None:
    """Run a command that reads live sources; an unreachable one ends in a message, not a trace."""
    try:
        asyncio.run(job)
    except (ConnectionError, TimeoutError, httpx.HTTPError) as exc:
        reason = str(exc) or type(exc).__name__
        console.print(f"[red]Could not fetch the data for {ticker.upper()}:[/red] {reason}")
        raise typer.Exit(code=1) from exc


async def _run_snapshot(ticker: str, years: int) -> None:
    ticker = canonical_ticker(ticker)
    settings = get_settings()
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    market = YFinanceMarketProvider()
    fred = FredMacroProvider(api_key=settings.fred_api_key)

    (identity, statements, quarterly_statements), snapshot, spy_bars, rf = await asyncio.gather(
        sec.fetch_all_statements(ticker, years=years, quarters=8),
        market.fetch_market_snapshot(ticker, period="1y"),
        market.fetch_price_bars("SPY", period="1y"),
        fred.fetch_risk_free_rate(),
    )

    if not statements:
        console.print(f"[red]No annual SEC XBRL statements found for {identity.ticker}.[/red]")
        raise typer.Exit(code=1)

    latest = statements[-1]
    ratios = compute_financial_ratios(statements)
    ttm = (
        compute_ttm_and_quarterly_metrics(quarterly_statements, latest_annual_end=latest.period_end)
        if quarterly_statements
        else None
    )
    # Same inputs as the report ledger, so both show the same multiples and DCF
    multiples = compute_valuation_multiples(latest, snapshot, ttm=ttm, risk_free_rate=rf.rate)
    risk = compute_risk_metrics(
        ticker=identity.ticker,
        bars=snapshot.bars,
        benchmark_bars=spy_bars,
        risk_free_rate=rf.rate,
    )

    console.print(
        f"\n[bold cyan]{identity.company_name} ({identity.ticker})[/bold cyan] "
        f"| CIK {identity.cik} | Latest FY{latest.fiscal_year} (ended {latest.period_end})"
    )
    price = "n/a" if snapshot.current_price is None else f"${snapshot.current_price:.2f}"
    console.print(
        f"Price: [bold]{price}[/bold] | "
        f"10Y Treasury ({rf.provenance.identifier}): [bold]{rf.rate * 100:.2f}%[/bold]\n"
    )

    table = Table(title="Deterministic Fundamentals, Multiples & Risk Metrics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right", style="bold")
    table.add_column("Unit")
    table.add_column("Provenance", style="dim")

    all_metrics = {**ratios.metrics, **multiples, **risk.metrics}
    for key, mv in all_metrics.items():
        if mv.unit == "USD":
            formatted = f"${mv.value / 1e9:,.2f}B" if abs(mv.value) >= 1e9 else f"${mv.value:,.2f}"
        elif mv.unit == "pct":
            formatted = f"{mv.value:.2f}%"
        elif mv.unit == "multiple":
            formatted = f"{mv.value:.2f}x"
        else:
            formatted = f"{mv.value:.3f}"
        table.add_row(key, formatted, mv.unit, mv.provenance.identifier)

    console.print(table)

    plan = derive_dcf_inputs(
        ticker=identity.ticker,
        latest=latest,
        market=snapshot,
        risk_free_rate=rf.rate,
        beta=risk.beta,
        ratios=ratios,
        ttm=ttm,
    )
    if plan.inputs is not None:
        assert (
            plan.inputs.fcf_growth_rate is not None and plan.inputs.terminal_growth_rate is not None
        )
        dcf = compute_dcf_valuation(plan.inputs)
        upside_str = f" ({dcf.upside_pct:+.1f}%)" if dcf.upside_pct is not None else ""
        console.print(
            f"\n[bold]Illustrative 5Y DCF[/bold] ({plan.inputs.fcf_growth_rate * 100:.1f}% FCF growth, "
            f"{plan.inputs.wacc * 100:.2f}% WACC, {plan.inputs.terminal_growth_rate * 100:.1f}% TGR): "
            f"Implied Share Price [bold green]${dcf.implied_share_price:.2f}[/bold green]{upside_str} "
            f"| Grid cells: {len(dcf.sensitivity_grid)}"
        )

    if ttm is not None and ttm.metrics:
        q_table = Table(
            title=f"Recent Quarterly & TTM Summary ({', '.join(ttm.quarters_included) or 'Partial'})"
        )
        q_table.add_column("Metric", style="cyan")
        q_table.add_column("Value", justify="right", style="bold")
        q_table.add_column("Period")
        q_table.add_column("Provenance", style="dim")
        for key, mv in ttm.metrics.items():
            if mv.unit == "USD":
                formatted = (
                    f"${mv.value / 1e9:,.2f}B" if abs(mv.value) >= 1e9 else f"${mv.value:,.2f}"
                )
            elif mv.unit == "pct":
                formatted = f"{mv.value:.2f}%"
            else:
                formatted = f"{mv.value:.3f}"
            q_table.add_row(key, formatted, mv.period, mv.provenance.identifier)
        console.print("")
        console.print(q_table)

    notes = [*ratios.warnings, *(ttm.warnings if ttm else []), *risk.warnings, *plan.notes]
    if notes:
        console.print("\n[yellow]Notes[/yellow]")
        for note in notes:
            console.print(f"[yellow]- {note}[/yellow]")


@app.command("snapshot")
def snapshot(
    ticker: str = typer.Argument(..., help="US equity ticker symbol, e.g. NVDA or AAPL."),
    years: int = typer.Option(5, "--years", "-y", min=1, max=10, help="Fiscal years to fetch."),
) -> None:
    """Run a live deterministic financial snapshot using SEC XBRL, yfinance, and FRED."""
    _run_live(_run_snapshot(ticker, years), ticker)


async def _run_ingest(ticker: str) -> None:
    from finlens.agents.nodes.filing_rag import ingest_latest_filings
    from finlens.providers.sec_filings import SecFilingTextProvider
    from finlens.rag.embeddings import create_embedding_provider
    from finlens.rag.retriever import HybridFilingRetriever
    from finlens.storage.filing_repo import FilingRepository

    settings = get_settings()
    provider = SecFilingTextProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    db = DatabaseManager(settings.database_url, embedding_dim=settings.embedding_dim)
    embedder = create_embedding_provider(settings)
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=FilingRepository(db))
    try:
        identity, doc_count, count = await ingest_latest_filings(
            ticker, retriever=retriever, filing_provider=provider
        )
    except psycopg.Error as exc:
        console.print(f"[red]Filing index write failed; nothing was stored:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if count == 0:
        console.print(
            f"[red]No filing text was indexed for {identity.ticker} "
            f"({doc_count} filing(s) downloaded); the stored index is unchanged.[/red]"
        )
        raise typer.Exit(code=1)
    console.print(
        f"[green]Ingested {count} SEC filing chunks[/green] for "
        f"[bold]{identity.company_name} ({identity.ticker})[/bold] from {doc_count} filing(s); "
        "older filings of the same forms were replaced."
    )


@app.command("ingest")
def ingest(
    ticker: str = typer.Argument(
        ..., help="US equity ticker symbol to ingest 10-K/10-Q/8-K filings."
    ),
) -> None:
    """Download, section-chunk, embed, and index recent SEC filings for hybrid RAG."""
    _run_live(_run_ingest(ticker), ticker)


def _validated(build: Callable[[], ReportRequest], usage: str) -> ReportRequest:
    """Apply the API's request validation (ticker form, 2 to 4 distinct peers) to CLI arguments."""
    try:
        return build()
    except ValidationError as exc:
        details = "; ".join(err["msg"] for err in exc.errors())
        console.print(f"[red]{usage}[/red] ({details})")
        raise typer.Exit(code=1) from exc


async def _run_agent_workflow(spec: ReportRequest) -> None:
    from finlens.api.deps import build_runtime, serialize_run_state

    runtime = build_runtime()
    state = await runtime.orchestrator.run(
        query=spec.query,
        tickers=spec.tickers,
        mode=spec.mode,
        enable_verifier=spec.enable_verifier,
    )
    report = state.get("final_report")
    if report is None:
        console.print("[red]Analysis failed to produce a report.[/red]")
        raise typer.Exit(code=1)
    archived = await runtime.save_run(serialize_run_state(state))

    badge = (
        "[bold green]VERIFIED[/bold green]"
        if report.verification.status == "verified"
        else f"[bold yellow]{report.verification.status.upper()}[/bold yellow]"
    )
    console.print(
        f"\n[bold cyan]FinLens Report ({', '.join(report.tickers)})[/bold cyan] | "
        f"Status: {badge} | Revisions: {report.revision_count} | "
        f"Numeric: {report.verification.numeric_pass_rate * 100:.0f}% | "
        f"Citations: {report.verification.citation_pass_rate * 100:.0f}%\n"
    )
    console.print(report.report_markdown)
    console.print(f"\n[dim]{report.disclaimer}[/dim]")
    if archived:
        console.print(f"[dim]Run saved: GET /api/runs/{state['run_id']}[/dim]")
    else:
        console.print("[yellow]Run not saved: the analysis_runs table is unreachable.[/yellow]")


@app.command("analyze")
def analyze(
    ticker: str = typer.Argument(..., help="US equity ticker symbol, e.g. NVDA."),
    query: str = typer.Option("", "--query", "-q", help="Optional custom analysis question."),
    verify: bool = typer.Option(True, "--verify/--no-verify", help="Enable Dual-Layer Verifier."),
) -> None:
    """Run the full parallel LangGraph Multi-Agent + Verifier analysis for one US equity."""
    from finlens.api.routes.analyze import AnalyzeRequest

    spec = _validated(
        lambda: AnalyzeRequest(ticker=ticker, query=query, enable_verifier=verify).spec(),
        "Provide one US ticker, e.g. finlens analyze NVDA.",
    )
    asyncio.run(_run_agent_workflow(spec))


@app.command("compare")
def compare(
    tickers: Annotated[list[str], typer.Argument(help="Two to four US tickers, e.g. NVDA AMD.")],
    query: str = typer.Option("", "--query", "-q", help="Optional comparison focus."),
    verify: bool = typer.Option(True, "--verify/--no-verify", help="Enable Dual-Layer Verifier."),
) -> None:
    """Run a verified side-by-side peer comparison across 2 to 4 US equities."""
    from finlens.api.routes.analyze import CompareRequest

    spec = _validated(
        lambda: CompareRequest(tickers=tickers, query=query, enable_verifier=verify).spec(),
        "Provide 2 to 4 distinct US tickers, e.g. finlens compare NVDA AMD.",
    )
    asyncio.run(_run_agent_workflow(spec))


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", help="Bind port."),
    web_dist: Annotated[
        Path, typer.Option("--web-dist", help="Built web client to serve, when it exists.")
    ] = Path("web/dist"),
) -> None:
    """Start the FinLens FastAPI REST + SSE server, and the web client once it is built."""
    import uvicorn

    from finlens.api.app import create_app

    settings = get_settings()
    configure_logging(settings.log_level)
    for warning in settings.setup_warnings():
        logger.warning(warning)

    application = create_app(schedule_market=True, extra_hosts=[host], web_dist=web_dist)
    # Without a log config of its own, uvicorn's lines go through the handler set up above
    uvicorn.run(application, host=host, port=port, log_config=None)


@app.command("mcp")
def mcp() -> None:
    """Serve FinLens's data, filing search and draft check to an agent over stdio (MCP).

    The client starts this command and talks to it over stdin and stdout, so it prints nothing.
    No tool calls a model.
    """
    from finlens.api.deps import build_runtime
    from finlens.mcp.server import build_server

    settings = get_settings()
    configure_logging(settings.log_level)  # stderr: stdout carries the protocol
    for warning in settings.setup_warnings(writes_reports=False):
        logger.warning(warning)
    build_server(build_runtime(settings=settings)).run("stdio")


@app.command("openapi")
def openapi(
    output: Annotated[Path, typer.Argument(help="File to write the OpenAPI JSON to.")],
) -> None:
    """Write the API contract. The web client generates its types from it."""
    from finlens.api.app import api_contract

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(api_contract(), indent=2) + "\n", encoding="utf-8")
    console.print(f"[green]Wrote the API contract[/green] to {output}")


@app.command("check-sources")
def check_sources() -> None:
    """Compare the benchmark's frozen figures with the printed filings and Nasdaq. No LLM calls."""
    import json
    from pathlib import Path

    from finlens.evals.build_dataset import EVAL_SNAPSHOT_PATH
    from finlens.evals.source_check import SOURCE_CHECK_PATH, check_snapshot, render_source_check
    from finlens.providers.sec_edgar import SecEdgarProvider

    settings = get_settings()
    root = Path(__file__).resolve().parents[3]
    snapshot = json.loads((root / EVAL_SNAPSHOT_PATH).read_bytes())
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent, rate_limit_rps=settings.sec_rate_limit_rps
    )
    results = asyncio.run(check_snapshot(snapshot, sec))
    report = render_source_check(snapshot["snapshot_date"], results)
    (root / SOURCE_CHECK_PATH).write_text(report, encoding="utf-8")
    agreed, differ = (sum(r.agrees is outcome for r in results) for outcome in (True, False))
    console.print(f"{agreed:,} figures agree and {differ} differ. See {SOURCE_CHECK_PATH}.")


@app.command("eval")
def run_eval(
    modes: str = typer.Option(
        "baseline,tools_parallel,full_verified",
        "--modes",
        help="Comma-separated ablation modes.",
    ),
    limit: int = typer.Option(100, "--limit", min=1, max=200, help="Number of questions to run."),
    concurrency: int = typer.Option(8, "--concurrency", "-c", min=1, max=20),
    rebuild_dataset: bool = typer.Option(
        False, "--rebuild-dataset", help="Refetch live SEC/market data and regenerate dataset."
    ),
    refresh_dataset: bool = typer.Option(
        False,
        "--refresh-dataset",
        help="Offline: recompute expected values from the frozen snapshot (after a formula change).",
    ),
) -> None:
    """Run the reproducible 100-question S&P 500 3-way ablation benchmark."""
    from pathlib import Path
    from typing import cast

    from finlens.evals.build_dataset import (
        EVAL_DATASET_PATH,
        EVAL_SNAPSHOT_PATH,
        build_live_dataset_and_snapshot,
        write_dataset_from_snapshot,
    )
    from finlens.evals.run_eval import run_ablation_suite
    from finlens.evals.schemas import EvalMode

    valid_modes = {"baseline", "tools_parallel", "full_verified"}
    parsed_modes: list[EvalMode] = []
    for m in [x.strip() for x in modes.split(",") if x.strip()]:
        if m not in valid_modes:
            console.print(f"[red]Invalid mode '{m}'. Choose from {sorted(valid_modes)}.[/red]")
            raise typer.Exit(code=1)
        parsed_modes.append(cast(EvalMode, m))
    if not parsed_modes:
        console.print(f"[red]No mode given. Choose from {sorted(valid_modes)}.[/red]")
        raise typer.Exit(code=1)

    root = Path.cwd()
    dataset_path = root / EVAL_DATASET_PATH
    snapshot_path = root / EVAL_SNAPSHOT_PATH
    output_dir = root / "evals" / "results"

    # Never rebuild implicitly: a rebuild needs the network and rewrites the committed golden dataset
    missing = [p for p in (dataset_path, snapshot_path) if not p.exists()]
    if missing and not rebuild_dataset:
        console.print(
            "[red]Missing frozen eval input(s): "
            f"{', '.join(str(p.relative_to(root)) for p in missing)}. "
            "Pass --rebuild-dataset to rebuild them from live SEC + market data "
            "(this rewrites the golden dataset).[/red]"
        )
        raise typer.Exit(code=1)

    if refresh_dataset and not rebuild_dataset:
        write_dataset_from_snapshot(snapshot_path=snapshot_path, dataset_path=dataset_path)
        console.print(f"[cyan]Recomputed expected values in {EVAL_DATASET_PATH}.[/cyan]")

    async def _exec() -> None:
        if rebuild_dataset:
            console.print(
                "[cyan]Building 100-question S&P 500 dataset from live SEC + market data...[/cyan]"
            )
            await build_live_dataset_and_snapshot(
                dataset_path=dataset_path, snapshot_path=snapshot_path
            )
        report = await run_ablation_suite(
            dataset_path=dataset_path,
            snapshot_path=snapshot_path,
            output_dir=output_dir,
            modes=tuple(parsed_modes),
            limit=limit,
            concurrency=concurrency,
        )
        # The suite prints where it saved: `latest_ablation.*` for a full run, else `partial_ablation.*`
        console.print(
            f"\nQuestions: {report.question_count} | Parallel speedup: {report.parallel_speedup_x:.2f}x"
        )

    asyncio.run(_exec())
