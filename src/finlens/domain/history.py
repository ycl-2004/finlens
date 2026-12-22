"""Shared query contract for archived and in-process run history."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from finlens.domain.schemas import AnalysisMode, VerificationStatus
from finlens.domain.tickers import Ticker


@dataclass(frozen=True)
class RunPage:
    items: list[dict[str, Any]]
    total: int
    source: Literal["postgres", "memory"]


class RunQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: Ticker | None = None
    mode: AnalysisMode | None = None
    verification_status: VerificationStatus | Literal["unknown"] | None = None
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=2_147_483_647)

    def in_memory(self, rows: Iterable[dict[str, Any]]) -> RunPage:
        """Apply the same exact-match filters, ordering and pagination as PostgreSQL."""
        matches = [
            row
            for row in rows
            if (self.ticker is None or self.ticker in row["tickers"])
            and (self.mode is None or self.mode == row["mode"])
            and (
                self.verification_status is None
                or self.verification_status == row["verification_status"]
            )
        ]

        def sort_key(row: dict[str, Any]) -> tuple[datetime, str]:
            raw = row.get("created_at")
            created = datetime.fromisoformat(raw) if raw else datetime.min
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            return created, row["run_id"]

        matches.sort(key=sort_key, reverse=True)
        return RunPage(matches[self.offset : self.offset + self.limit], len(matches), "memory")


class ReportRequest(BaseModel):
    """Validated inputs for both new analysis and refreshing archived reports."""

    model_config = ConfigDict(extra="forbid")

    tickers: list[Ticker] = Field(min_length=1, max_length=4)
    query: str = Field(min_length=1)
    mode: AnalysisMode
    enable_verifier: bool

    @model_validator(mode="after")
    def _check_group(self) -> Self:
        if len(set(self.tickers)) != len(self.tickers):
            raise ValueError("Tickers must be distinct.")
        if (self.mode == "peer_compare") != (len(self.tickers) > 1):
            raise ValueError("The ticker count does not match the analysis mode.")
        return self

    @classmethod
    def from_archive(cls, payload: dict[str, Any]) -> Self:
        report = payload.get("report") or {}
        plan = payload.get("plan") or {}
        if not report:
            raise ValueError("No completed report to refresh.")
        status = (report.get("verification") or {}).get("status")
        return cls.model_validate(
            {
                "tickers": report.get("tickers") or plan.get("tickers"),
                "mode": report.get("mode") or plan.get("mode"),
                "query": payload.get("query"),
                "enable_verifier": payload.get("enable_verifier", status != "skipped"),
            }
        )


class RefreshRejectedError(RuntimeError):
    """A refreshed report could not safely replace its predecessor."""


class ReportPeriods(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reported_fy_end: date | None
    reported_quarter_end: date | None
    last_price_date: date | None

    @classmethod
    def read(cls, payload: dict[str, Any], ticker: str) -> Self:
        def latest(series: str, key: str) -> date | None:
            rows = (payload.get(series) or {}).get(ticker, [])
            return max((date.fromisoformat(row[key]) for row in rows if row.get(key)), default=None)

        return cls(
            reported_fy_end=latest("annual_history", "period_end"),
            reported_quarter_end=latest("quarterly_history", "period_end"),
            last_price_date=latest("price_series", "date"),
        )


class CompanyFreshness(ReportPeriods):
    ticker: Ticker
    catalog_fy_end: date | None

    @model_validator(mode="after")
    def _drop_superseded_quarter(self) -> Self:
        """Quarters that end before the latest fiscal year back no figure of a saved report.
        Their date would say that the data stops there."""
        quarter, year = self.reported_quarter_end, self.reported_fy_end
        if quarter and year and quarter < year:
            self.reported_quarter_end = None
        return self

    @computed_field
    def newer_annual_available(self) -> bool | None:
        if self.reported_fy_end is None or self.catalog_fy_end is None:
            return None
        return self.catalog_fy_end > self.reported_fy_end


class ReportFreshness(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    report_updated_at: datetime | None
    catalog_as_of_date: date
    companies: list[CompanyFreshness]


def _filing_tickers(payload: dict[str, Any]) -> set[str]:
    # Older archives can have flat rows instead of a nested RetrievedChunk.
    return {
        str(row.get("chunk", row).get("ticker", "")).upper()
        for row in payload.get("retrieved_chunks") or []
    } - {""}


def has_quote(metrics: Mapping[str, object], ticker: str) -> bool:
    """A live price was fetched for the company. Without one its market multiples and DCF are
    absent, and no error is recorded: the filings alone still make a snapshot."""
    return f"{ticker}:current_price_usd" in metrics


def validate_replacement(prior: dict[str, Any], payload: dict[str, Any]) -> None:
    """Reject mismatched inputs, incomplete results and upstream data regressions."""
    spec = ReportRequest.from_archive(prior)
    if payload["run_id"] != prior["run_id"] or ReportRequest.from_archive(payload) != spec:
        raise RefreshRejectedError("Refreshed report inputs did not match the original.")
    status = payload["report"]["verification"]["status"]
    if (
        payload["errors"]
        or status != ("verified" if spec.enable_verifier else "skipped")
        or (prior.get("retrieved_chunks") and not payload.get("retrieved_chunks"))
        or _filing_tickers(prior) - _filing_tickers(payload)
    ):
        raise RefreshRejectedError(
            "Incomplete or flagged analysis. The previous report was retained."
        )
    for ticker in spec.tickers:
        if has_quote(prior.get("ground_truth_metrics", {}), ticker) and not has_quote(
            payload.get("ground_truth_metrics", {}), ticker
        ):
            raise RefreshRejectedError(f"Missing quote for {ticker}. Previous report retained.")
        old = ReportPeriods.read(prior, ticker)
        new = ReportPeriods.read(payload, ticker)
        for previous, current in (
            (old.reported_fy_end, new.reported_fy_end),
            (old.reported_quarter_end, new.reported_quarter_end),
            (old.last_price_date, new.last_price_date),
        ):
            if previous and (current is None or current < previous):
                raise RefreshRejectedError(
                    f"Missing or older data for {ticker}. Previous report retained."
                )
