"""Async SEC EDGAR XBRL provider with fair-access rate limiting and GAAP tag normalization."""

from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

import httpx

from finlens.domain.schemas import AnnualFinancialStatement, CompanyIdentity

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# Ordered US-GAAP fallback chains: (field_name, expected_unit, is_flow_metric, tag_priority_list)
_GAAP_TAG_SPECS: tuple[tuple[str, str, bool, tuple[str, ...]], ...] = (
    (
        "revenue",
        "USD",
        True,
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
        ),
    ),
    ("gross_profit", "USD", True, ("GrossProfit",)),
    ("operating_income", "USD", True, ("OperatingIncomeLoss",)),
    ("net_income", "USD", True, ("NetIncomeLoss", "ProfitLoss")),
    (
        "operating_cash_flow",
        "USD",
        True,
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
    ),
    (
        "capex",
        "USD",
        True,
        (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
    ),
    ("total_assets", "USD", False, ("Assets",)),
    ("total_liabilities", "USD", False, ("Liabilities",)),
    (
        "shareholders_equity",
        "USD",
        False,
        (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    ),
    (
        "cash_and_equivalents",
        "USD",
        False,
        (
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsAndShortTermInvestments",
        ),
    ),
    (
        "total_debt",
        "USD",
        False,
        (
            "LongTermDebt",
            "LongTermDebtNoncurrent",
            "LongTermDebtAndCapitalLeaseObligations",
        ),
    ),
    ("diluted_shares", "shares", True, ("WeightedAverageNumberOfDilutedSharesOutstanding",)),
    ("eps_diluted", "USD/shares", True, ("EarningsPerShareDiluted",)),
    (
        "depreciation_and_amortization",
        "USD",
        True,
        (
            "DepreciationDepletionAndAmortization",
            "DepreciationAndAmortization",
            "Depreciation",
        ),
    ),
)


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _is_full_year_fact(item: dict[str, Any], *, is_flow: bool) -> bool:
    form = str(item.get("form", ""))
    if form not in {"10-K", "10-K/A"}:
        return False

    end_dt = _parse_iso_date(item.get("end"))
    if end_dt is None:
        return False

    if not is_flow:
        # Balance sheet instant fact filed on a 10-K
        return str(item.get("fp", "")) in {"FY", ""}

    start_dt = _parse_iso_date(item.get("start"))
    if start_dt is not None:
        duration_days = (end_dt - start_dt).days
        return 330 <= duration_days <= 390

    return str(item.get("fp", "")) == "FY"


def _fiscal_year_from_fact(item: dict[str, Any]) -> int | None:
    end_dt = _parse_iso_date(item.get("end"))
    if end_dt is not None:
        # Handle January fiscal year ends (e.g., NVDA FY2025 ended 2025-01-26)
        return end_dt.year
    fy = item.get("fy")
    if isinstance(fy, int):
        return fy
    return None


def parse_companyfacts_to_annual_statements(
    *,
    ticker: str,
    cik: str,
    payload: dict[str, Any],
    years: int = 5,
) -> list[AnnualFinancialStatement]:
    """Normalize SEC EDGAR `companyfacts` JSON into sorted annual US-GAAP statements."""
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    if not isinstance(us_gaap, dict):
        return []

    # Per fiscal year bucket: field -> (filed_date, period_end, value, tag_name)
    by_year: dict[int, dict[str, tuple[date, date, float, str]]] = {}

    for field_name, expected_unit, is_flow, tag_chain in _GAAP_TAG_SPECS:
        for tag in tag_chain:
            tag_obj = us_gaap.get(tag)
            if not isinstance(tag_obj, dict):
                continue
            units_map = tag_obj.get("units", {})
            if not isinstance(units_map, dict):
                continue
            entries = units_map.get(expected_unit, [])
            if not isinstance(entries, list):
                continue

            for item in entries:
                if not isinstance(item, dict) or not _is_full_year_fact(item, is_flow=is_flow):
                    continue
                fy = _fiscal_year_from_fact(item)
                val = item.get("val")
                filed_dt = _parse_iso_date(item.get("filed"))
                end_dt = _parse_iso_date(item.get("end"))
                if (
                    fy is None
                    or not isinstance(val, int | float)
                    or filed_dt is None
                    or end_dt is None
                ):
                    continue

                year_bucket = by_year.setdefault(fy, {})
                existing = year_bucket.get(field_name)
                # Prefer earlier-priority tag if already populated for this FY,
                # or newer filing date for the same tag (e.g., restatement/10-K/A).
                if existing is None or (existing[3] == tag and filed_dt > existing[0]):
                    year_bucket[field_name] = (filed_dt, end_dt, float(val), tag)

    statements: list[AnnualFinancialStatement] = []
    for fy in sorted(by_year.keys()):
        bucket = by_year[fy]
        # Skip sparse years without at least revenue or assets
        if "revenue" not in bucket and "total_assets" not in bucket:
            continue

        latest_filed = max(entry[0] for entry in bucket.values())
        period_end = (
            bucket["revenue"][1]
            if "revenue" in bucket
            else max(entry[1] for entry in bucket.values())
        )

        values: dict[str, float | None] = {}
        source_tags: dict[str, str] = {}
        for field_name, _, _, _ in _GAAP_TAG_SPECS:
            if field_name in bucket:
                values[field_name] = bucket[field_name][2]
                source_tags[field_name] = bucket[field_name][3]
            else:
                values[field_name] = None

        fcf: float | None = None
        ocf = values.get("operating_cash_flow")
        capex = values.get("capex")
        if ocf is not None and capex is not None:
            fcf = ocf - abs(capex)

        statements.append(
            AnnualFinancialStatement(
                ticker=ticker.upper(),
                cik=cik,
                fiscal_year=fy,
                period_end=period_end,
                filed_date=latest_filed,
                revenue=values.get("revenue"),
                gross_profit=values.get("gross_profit"),
                operating_income=values.get("operating_income"),
                net_income=values.get("net_income"),
                operating_cash_flow=ocf,
                capex=capex,
                free_cash_flow=fcf,
                total_assets=values.get("total_assets"),
                total_liabilities=values.get("total_liabilities"),
                shareholders_equity=values.get("shareholders_equity"),
                cash_and_equivalents=values.get("cash_and_equivalents"),
                total_debt=values.get("total_debt"),
                diluted_shares=values.get("diluted_shares"),
                eps_diluted=values.get("eps_diluted"),
                depreciation_and_amortization=values.get("depreciation_and_amortization"),
                source_tags=source_tags,
            )
        )

    return statements[-years:] if years > 0 else statements


class SecEdgarProvider:
    """Async SEC EDGAR client enforcing fair-access rate limiting and User-Agent headers."""

    def __init__(
        self,
        *,
        user_agent: str,
        rate_limit_rps: float = 8.0,
        timeout_seconds: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC EDGAR requires a non-empty User-Agent header.")
        self._user_agent = user_agent.strip()
        self._min_interval = 1.0 / max(rate_limit_rps, 0.5)
        self._last_request_ts = 0.0
        self._rate_lock = asyncio.Lock()
        self._timeout = timeout_seconds
        self._external_client = client
        self._ticker_cache: dict[str, CompanyIdentity] | None = None

    async def _throttle(self) -> None:
        async with self._rate_lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_request_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_ts = time.monotonic()

    async def _get_json(self, url: str) -> dict[str, Any]:
        await self._throttle()
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
        }
        if self._external_client is not None:
            resp = await self._external_client.get(url, headers=headers, timeout=self._timeout)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data

        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return data

    async def _load_ticker_map(self) -> dict[str, CompanyIdentity]:
        if self._ticker_cache is not None:
            return self._ticker_cache

        raw = await self._get_json(SEC_TICKERS_URL)
        mapping: dict[str, CompanyIdentity] = {}
        for item in raw.values():
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker", "")).strip().upper()
            cik_raw = item.get("cik_str")
            title = str(item.get("title", "")).strip()
            if not ticker or cik_raw is None or not title:
                continue
            cik = str(int(cik_raw)).zfill(10)
            mapping[ticker] = CompanyIdentity(ticker=ticker, cik=cik, company_name=title)

        self._ticker_cache = mapping
        return mapping

    async def resolve_company(self, ticker: str) -> CompanyIdentity:
        """Resolve a US equity ticker symbol into its canonical 10-digit SEC CIK and title."""
        norm = ticker.strip().upper().replace(".", "-")
        mapping = await self._load_ticker_map()
        if norm in mapping:
            return mapping[norm]
        alt = ticker.strip().upper()
        if alt in mapping:
            return mapping[alt]
        raise KeyError(f"Ticker '{ticker}' was not found in SEC EDGAR company_tickers.json.")

    async def fetch_companyfacts_raw(self, cik: str) -> dict[str, Any]:
        """Download raw SEC XBRL companyfacts JSON for a 10-digit CIK."""
        padded = cik.zfill(10)
        return await self._get_json(SEC_COMPANYFACTS_URL.format(cik=padded))

    async def fetch_annual_statements(
        self, ticker: str, *, years: int = 5
    ) -> tuple[CompanyIdentity, list[AnnualFinancialStatement]]:
        """Resolve ticker and return normalized annual US-GAAP statements from SEC XBRL."""
        identity = await self.resolve_company(ticker)
        raw = await self.fetch_companyfacts_raw(identity.cik)
        statements = parse_companyfacts_to_annual_statements(
            ticker=identity.ticker,
            cik=identity.cik,
            payload=raw,
            years=years,
        )
        return identity, statements
