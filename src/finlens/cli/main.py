"""FinLens CLI entrypoints for Phase 1 deterministic snapshots and DB management."""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console
from rich.table import Table

from finlens.config import get_settings
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.schemas import DCFInputs
from finlens.domain.valuation import compute_dcf_valuation, compute_valuation_multiples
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


@app.command("db-init")
def db_init() -> None:
    """Initialize PostgreSQL + pgvector extensions and FinLens tables."""
    settings = get_settings()
    db = DatabaseManager(settings.database_url, embedding_dim=settings.embedding_dim)
    db.init_schema()
    console.print(f"[green]Initialized FinLens schema at[/green] {settings.database_url}")


async def _run_snapshot(ticker: str, years: int) -> None:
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
    multiples = compute_valuation_multiples(latest, snapshot)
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
    console.print(
        f"Price: [bold]${snapshot.current_price or 0:.2f}[/bold] | "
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

    # Optional illustrative DCF when positive FCF & diluted shares exist
    base_fcf = latest.free_cash_flow
    shares = latest.diluted_shares or snapshot.shares_outstanding
    if base_fcf is not None and base_fcf > 0 and shares is not None and shares > 0:
        beta_val = risk.beta if risk.beta is not None else 1.1
        # Illustrative CAPM cost of equity proxy (rf + beta * 5.0% ERP) clamped to [7%, 15%]
        wacc = min(max(rf.rate + beta_val * 0.05, 0.07), 0.15)
        dcf = compute_dcf_valuation(
            DCFInputs(
                ticker=identity.ticker,
                as_of_date=snapshot.as_of_date,
                base_fcf=base_fcf,
                fcf_growth_rate=0.10,
                wacc=round(wacc, 4),
                terminal_growth_rate=0.025,
                cash_and_equivalents=latest.cash_and_equivalents or 0.0,
                total_debt=latest.total_debt or 0.0,
                diluted_shares=shares,
                current_price=snapshot.current_price,
            )
        )
        upside_str = f" ({dcf.upside_pct:+.1f}%)" if dcf.upside_pct is not None else ""
        console.print(
            f"\n[bold]Illustrative 5Y DCF[/bold] (10% FCF growth, {wacc * 100:.2f}% WACC, 2.5% TGR): "
            f"Implied Share Price [bold green]${dcf.implied_share_price:.2f}[/bold green]{upside_str} "
            f"| Grid cells: {len(dcf.sensitivity_grid)}"
        )

    if quarterly_statements:
        ttm = compute_ttm_and_quarterly_metrics(quarterly_statements)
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


@app.command("snapshot")
def snapshot(
    ticker: str = typer.Argument(..., help="US equity ticker symbol, e.g. NVDA or AAPL."),
    years: int = typer.Option(5, "--years", "-y", min=1, max=10, help="Fiscal years to fetch."),
) -> None:
    """Run a live Phase 1 deterministic financial snapshot using SEC XBRL, yfinance, and FRED."""
    asyncio.run(_run_snapshot(ticker, years))
