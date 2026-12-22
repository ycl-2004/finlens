"""What the tools return: a company's figures with where each comes from, cut down from the
web client's payloads to what fits an agent's context. Nothing here computes a figure."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from finlens.agents.state import FinLensState
from finlens.api.archive import ReportRun, Timestamp
from finlens.domain.charts import (
    AnnualPoint,
    PriceHistory,
    PricePeriod,
    PricePoint,
    QuarterlyPoint,
    statement_period,
)
from finlens.domain.schemas import (
    AnalysisMode,
    DCFInputs,
    DCFResult,
    DCFSensitivityCell,
    DCFSkip,
    EquityResearchReport,
    FilingChunk,
    FilingType,
    MetricUnit,
    MetricValue,
    ReverseDCFResult,
    VerificationResult,
)
from finlens.domain.screener import SCREEN_METRICS, CompanyPage, Coverage

Frequency = Literal["annual", "quarterly"]

# Left out of a statement row: who it is about, and the amounts repeated in billions
_ROW_KEYS = frozenset({"ticker", "cik", "fiscal_year", "fiscal_quarter", "period_end"})
_ROW_KEYS |= {"filed_date", "is_derived_q4", "source_tags", "revenue_b", "net_income_b", "fcf_b"}
STATEMENT_FIELDS = tuple(
    name
    for name in (AnnualPoint.model_fields | QuarterlyPoint.model_fields)
    if name not in _ROW_KEYS
)


class _View(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Figure(_View):
    value: float
    unit: MetricUnit
    period: str
    source: str  # the provenance identifier: an SEC tag and period, a quote, or computed:...
    as_of: date
    formula: str | None = None


def _figure(metric: MetricValue) -> Figure:
    return Figure(
        value=metric.value,
        unit=metric.unit,
        period=metric.period,
        source=metric.provenance.identifier,
        as_of=metric.provenance.as_of_date,
        formula=metric.provenance.formula,
    )


class CompanySnapshot(_View):
    ticker: str
    fetched_at: datetime
    figures: dict[str, Figure]
    dcf_not_applicable: DCFSkip | None  # why `figures` holds no DCF value
    notes: list[str]
    errors: list[str]  # sources that failed: the figures they feed are absent


def company_snapshot(ticker: str, state: FinLensState, fetched_at: datetime) -> CompanySnapshot:
    seed = state.get("forecasts", {}).get(ticker)
    return CompanySnapshot(
        ticker=ticker,
        fetched_at=fetched_at,
        figures={m.name: _figure(m) for m in state.get("ground_truth_metrics", {}).values()},
        dcf_not_applicable=seed.skip if seed else None,
        notes=[*state.get("worker_notes", []), *(seed.notes if seed else [])],
        errors=list(state.get("errors", [])),
    )


class StatementRow(_View):
    period: str
    period_end: date
    filed_date: date
    derived_q4: bool  # a fourth quarter computed as the year less its first three quarters
    values: dict[str, float | None]
    sec_tags: dict[str, str]  # the XBRL tag each amount was read from


class FinancialHistory(_View):
    ticker: str
    frequency: Frequency
    rows: list[StatementRow]  # oldest first


def financial_history(
    ticker: str,
    frequency: Frequency,
    rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
    limit: int,
) -> FinancialHistory:
    return FinancialHistory(
        ticker=ticker,
        frequency=frequency,
        rows=[
            StatementRow(
                period=statement_period(row),
                period_end=row["period_end"],
                filed_date=row["filed_date"],
                derived_q4=bool(row.get("is_derived_q4")),
                values={name: row.get(name) for name in fields},
                sec_tags={name: tag for name, tag in row["source_tags"].items() if name in fields},
            )
            for row in rows[-limit:]
        ],
    )


class Prices(_View):
    ticker: str
    period: PricePeriod
    source: str
    benchmark: str
    base_date: date | None  # where stock_index and spy_index are 100
    trading_days: int
    trough: PricePoint | None  # the day of the deepest drawdown
    points: list[PricePoint]  # evenly spaced days, the first and the last included
    warnings: list[str]


def prices(history: PriceHistory, max_points: int) -> Prices:
    days = history.points
    step = max(1, -(-(len(days) - 1) // max(1, max_points - 1)))  # ceiling division
    picked = sorted({*range(0, len(days), step), len(days) - 1} - {-1})
    return Prices(
        ticker=history.ticker,
        period=history.period,
        source=history.source,
        benchmark=history.benchmark,
        base_date=history.base_date,
        trading_days=len(days),
        trough=min(days, key=lambda day: day.drawdown_pct, default=None),
        points=[days[i] for i in picked],
        warnings=history.warnings,
    )


class DcfCase(_View):
    inputs: DCFInputs
    implied_share_price: float
    upside_pct: float | None
    enterprise_value: float
    equity_value: float
    projected_fcfs: list[float]


def _dcf_case(result: DCFResult) -> DcfCase:
    return DcfCase(
        inputs=result.inputs,
        implied_share_price=result.implied_share_price,
        upside_pct=result.upside_pct,
        enterprise_value=result.enterprise_value,
        equity_value=result.equity_value,
        projected_fcfs=result.projected_fcfs,
    )


class DcfValuation(_View):
    ticker: str
    cases: dict[str, DcfCase]  # base, bear and bull, or the one case the caller set
    sensitivity: list[DCFSensitivityCell]  # of the first case
    implied_growth_rate: float | None  # the constant FCF growth today's price assumes
    implied_growth_warning: str | None
    notes: list[str]


def dcf_valuation(
    ticker: str,
    results: Mapping[str, DCFResult],
    implied: ReverseDCFResult | None,
    notes: Sequence[str],
) -> DcfValuation:
    first = next(iter(results.values()))
    return DcfValuation(
        ticker=ticker,
        cases={name: _dcf_case(result) for name, result in results.items()},
        sensitivity=first.sensitivity_grid,
        implied_growth_rate=implied.implied_growth_rate if implied else None,
        implied_growth_warning=implied.warning if implied else None,
        notes=list(notes),
    )


class ScreenRow(_View):
    ticker: str
    company_name: str
    sector: str | None
    industry: str | None
    coverage: Coverage
    metrics: dict[str, float | None]


class Screen(_View):
    total: int
    offset: int
    as_of: date
    sectors: dict[str, int]  # the matches counted by sector, before `limit` and `offset`
    units: dict[str, MetricUnit]
    rows: list[ScreenRow]


def screen(page: CompanyPage, sectors: Mapping[str, int], metrics: Sequence[str]) -> Screen:
    return Screen(
        total=page.total,
        offset=page.offset,
        as_of=page.as_of_date,
        sectors=dict(sectors),
        units={name: SCREEN_METRICS[name] for name in metrics},
        rows=[
            ScreenRow(
                ticker=item.matched_ticker or item.ticker,
                company_name=item.company_name,
                sector=item.sector,
                industry=item.industry,
                coverage=item.coverage,
                metrics={name: item.metrics.get(name) for name in metrics},
            )
            for item in page.items
        ],
    )


class Excerpt(_View):
    chunk_id: str
    ticker: str
    filing_type: FilingType
    filing_date: date
    section: str
    text: str


def excerpt(chunk: FilingChunk) -> Excerpt:
    return Excerpt(
        chunk_id=chunk.chunk_id,
        ticker=chunk.ticker,
        filing_type=chunk.filing_type,
        filing_date=chunk.filing_date,
        section=chunk.section,
        text=chunk.content,
    )


class Excerpts(_View):
    excerpts: list[Excerpt]
    missing: list[str]  # ids asked for that the filing index does not hold


class SavedReport(_View):
    run_id: str
    created_at: Timestamp | None
    query: str
    mode: AnalysisMode
    tickers: list[str]
    as_of: date
    verification: VerificationResult
    executive_summary: str
    report_markdown: str
    disclaimer: str


def saved_report(run: ReportRun, report: EquityResearchReport) -> SavedReport:
    return SavedReport(
        run_id=run.run_id,
        created_at=run.created_at,
        query=run.query,
        mode=report.mode,
        tickers=report.tickers,
        as_of=report.as_of_date,
        verification=report.verification,
        executive_summary=report.executive_summary,
        report_markdown=report.report_markdown,
        disclaimer=report.disclaimer,
    )
